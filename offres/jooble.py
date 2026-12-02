"""
offres/jooble.py
================
Offres de Jooble par son API officielle (D223) : POST {JOOBLE_URL}{clé}
avec keywords, location, page, ResultOnPage ; réponse totalCount et jobs
(title, location, snippet, salary, source, type, link, company, updated, id).

  - Quota : 100 requêtes par jour et par clé (offre gratuite, remise à zéro
    à minuit UTC, 429 au-delà) ; l'application en fait au plus
    JOOBLE_PLAFOND_JOUR (80), comptées dans shared/quotas.py avant chaque
    appel, application et campagne confondues. Un 429 arrête la recherche
    jusqu'à minuit UTC ; un 403 (clé refusée) l'arrête aussi.
  - Le texte reçu n'est qu'un extrait (snippet) : l'offre porte la marque
    « Description partielle ». Le lien mène à une page de jooble.org, que le
    Chasseur ne lit jamais (conditions de Jooble, article 4m : aucun accès
    automatique au site) ; il s'ouvre seulement dans le navigateur.
  - La clé est dans l'adresse de l'API : l'adresse n'est jamais journalisée.
  - Requête (D243) : hôte jooble.org (fr.jooble.org répond 403 à l'API),
    POST JSON avec Content-Type et Accept explicites, User-Agent honnête
    qui dit ce qu'est le client (ENTETES).
"""

from urllib.parse import urlsplit

import requests

from database.dates import instant_depuis_api
from shared import config, quotas
from shared.journal import journaliser
from shared.liens import lien_http
from shared.marques import DESCRIPTION_PARTIELLE
from shared.offres import generer_id
from shared.sources_offres import html_en_texte, localiser_offre, offre_du_mode

SOURCE = "jooble"
LIBELLE = "Jooble"
LIEU_RECHERCHE = "Paris"   # défaut d'appeler ; la recherche suit config.jooble_lieux() (D246)
RESULTATS_PAR_PAGE = 20
DELAI_S = 20
# Requêtes au plus par mode et par recherche, tous lieux et mots-clés confondus,
# dans la limite du plafond du jour (D246)
REQUETES_PAR_RECHERCHE = 3
ENTETES = {"User-Agent": "Chasseur/1.0 (outil personnel de recherche d'emploi; python-requests)",
           "Content-Type": "application/json", "Accept": "application/json"}

MOTS_CLES_PAR_MODE = {
    "stage": ["stage informatique", "stage développeur", "stage administrateur systèmes réseaux"],
    "job": ["job étudiant", "temps partiel étudiant"],
    "alternance": ["alternance informatique", "alternance développeur"],
}


class QuotaJooble(Exception):
    """Plus de requête possible aujourd'hui (plafond local ou 429)."""


class CleRefusee(Exception):
    pass


def mots_cles(profil: dict, mode: str) -> list[str]:
    """Mots-clés du profil (recherche.mots_cles_sources, séparés par des
    virgules, 5 au plus), sinon ceux du mode."""
    saisis = str(((profil or {}).get("recherche") or {}).get("mots_cles_sources") or "")
    propres = [" ".join(m.split())[:80] for m in saisis.split(",") if m.strip()]
    return propres[:5] or MOTS_CLES_PAR_MODE.get(mode, [])


def appeler(mots: str, page: int, session=None, lieu: str = LIEU_RECHERCHE) -> dict:
    """Une requête comptée ; QuotaJooble ou CleRefusee si elle ne peut pas
    ou ne doit plus être faite ; requests.RequestException si Jooble ne répond pas."""
    cle = config.jooble_cle()
    if not cle:
        raise CleRefusee("JOOBLE_API_KEY manquante dans .env")
    if not quotas.prendre(SOURCE, config.jooble_plafond_jour()):
        raise QuotaJooble(f"plafond du jour atteint ({config.jooble_plafond_jour()} requêtes, remis à zéro "
                          "à minuit UTC)")
    url = config.jooble_url()
    r = (session or requests).post(url + cle, timeout=DELAI_S, headers=ENTETES,
                                   json={"keywords": mots, "location": lieu, "page": page,
                                         "ResultOnPage": RESULTATS_PAR_PAGE})
    if r.status_code == 429:
        quotas.noter_epuise(SOURCE)
        raise QuotaJooble("Jooble a répondu 429 (limite quotidienne de la clé atteinte), plus de requête "
                          "avant minuit UTC")
    if r.status_code == 403:
        hote = urlsplit(url).hostname or "?"
        conseil = (" ; JOOBLE_URL vise " + hote + ", qui refuse l'API : laisse JOOBLE_URL vide (https://jooble.org/api/)"
                   if hote != "jooble.org" else "")
        raise CleRefusee(f"Jooble a refusé la requête (403 sur {hote}){conseil}")
    r.raise_for_status()
    return r.json()


def raison_du_rejet(job: dict, mode: str) -> str:
    """"" si l'offre est gardée ; sinon « mode », « lieu : … » ou les deux (D244)."""
    titre = " ".join(str(job.get("title") or "").split())
    if not titre:
        return "sans titre"
    extrait = html_en_texte(str(job.get("snippet") or ""))
    raisons = []
    if not offre_du_mode(titre, extrait, str(job.get("type") or ""), mode):
        raisons.append(f"mode : ni le titre, ni le type, ni l'extrait ne disent « {mode} »")
    _, pourquoi = localiser_offre(str(job.get("location") or ""), titre, extrait)
    if pourquoi:
        raisons.append(f"lieu : {pourquoi}")
    return " ; ".join(raisons)


def normaliser(job: dict, mode: str, exiger_lieu: bool = True) -> dict | None:
    """Offre au format des candidatures ; None hors Île-de-France, hors du
    mode ou sans titre. Mode lu dans le titre, le type et l'extrait ; lieu
    dans le champ location, ou, s'il ne dit que « France », dans le titre
    puis l'extrait (D244). exiger_lieu=False : sans le filtre du lieu
    (scripts/rejouer_jooble.py, jugement indicatif seulement)."""
    titre = " ".join(str(job.get("title") or "").split())
    if not titre:
        return None
    extrait = html_en_texte(str(job.get("snippet") or ""))
    type_contrat = str(job.get("type") or "")
    if not offre_du_mode(titre, extrait, type_contrat, mode):
        return None
    lieu, _ = localiser_offre(str(job.get("location") or ""), titre, extrait)
    if lieu is None:
        if exiger_lieu:
            return None
        lieu = {"lieu": str(job.get("location") or "")[:200], "zone": "", "latitude": None, "longitude": None,
                "precision_lieu": ""}
    lignes = [extrait]
    if type_contrat:
        lignes.append(f"Type de contrat : {type_contrat}")
    if job.get("salary"):
        lignes.append(f"Salaire : {job['salary']}")
    if job.get("source"):
        lignes.append(f"Annonce publiée sur : {job['source']} (via Jooble)")
    return {
        "id":           generer_id(f"jooble_{job.get('id') or job.get('link') or titre}"),
        "titre":        titre[:300],
        "entreprise":   " ".join(str(job.get("company") or "").split())[:300] or "Inconnue",
        **lieu,
        "domaine":      "Non analysé",
        "lien":         lien_http(job.get("link")),   # ouvert dans le navigateur seulement, jamais lu
        "source":       LIBELLE,
        "description":  "\n".join(l for l in lignes if l),
        "date_trouvee": instant_depuis_api(job.get("updated")),
        "score":        0,
        "lettre":       "",
        "statut":       "nouveau",
        "marques":      [DESCRIPTION_PARTIELLE],
    }


def rechercher(profil: dict, mode: str, max_requetes: int = REQUETES_PAR_RECHERCHE, log=journaliser,
               session=None, lieux: list[str] | None = None) -> dict:
    """Offres du mode en Île-de-France : {"offres", "requetes", "recues",
    "hors_mode_ou_lieu", "lieux", "arret" (raison d'un arrêt avant la fin, "")}.
    Chaque lieu (config.jooble_lieux(), défaut Paris) avec chaque mot-clé,
    au plus max_requetes en tout ; même filtre que scripts/mesurer_jooble.py
    (normaliser : mode et lieu, D244)."""
    lieux = lieux or config.jooble_lieux()
    bilan = {"offres": [], "requetes": 0, "recues": 0, "hors_mode_ou_lieu": 0, "lieux": lieux, "arret": ""}
    vus = set()
    for lieu, mots in [(lieu, mots) for lieu in lieux for mots in mots_cles(profil, mode)]:
        page = 1
        while bilan["requetes"] < max_requetes:
            try:
                donnees = appeler(mots, page, session=session, lieu=lieu)
            except (QuotaJooble, CleRefusee) as e:
                bilan["arret"] = str(e)
                log(f"  ⚠️  Jooble : {e}")
                return bilan
            except (requests.RequestException, ValueError) as e:
                bilan["requetes"] += 1
                bilan["arret"] = f"Jooble injoignable ou réponse illisible ({type(e).__name__})"
                log(f"  ⚠️  {bilan['arret']}")
                return bilan
            bilan["requetes"] += 1
            jobs = donnees.get("jobs") or []
            bilan["recues"] += len(jobs)
            for job in jobs:
                offre = normaliser(job, mode)
                if offre is None:
                    bilan["hors_mode_ou_lieu"] += 1
                elif offre["id"] not in vus:
                    vus.add(offre["id"])
                    bilan["offres"].append(offre)
            if len(jobs) < RESULTATS_PAR_PAGE:
                break
            page += 1
    return bilan
