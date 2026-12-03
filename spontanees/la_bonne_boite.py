"""
spontanees/la_bonne_boite.py
============================
La Bonne Boîte v2 de France Travail (D262) : entreprises susceptibles de
recruter dans les grands domaines du profil, par département, triées par
potentiel d'embauche. Source des candidatures spontanées du job, avant
Sirene.

- Jeton OAuth à part (scope SCOPE), mêmes identifiants FT_CLIENT_ID et
  FT_CLIENT_SECRET que les offres ; abonnement à l'API dans l'application
  francetravail.io.
- GET URL_RECHERCHE : granddomain (lettre ROME, répété), domain (code de
  domaine), department_number, page, page_size (100 au plus) ; réponse
  {hits, items, params, resolved_params}, chaque item : siret,
  company_name, naf, headcount_min, headcount_max, department_number,
  postcode, hiring_potential... Ni adresse email (seulement « yes »), ni
  catégorie juridique.
- Chaque SIRET reçu est relu dans Sirene (requête « siret:(...) ») : mêmes
  données que les entreprises de Sirene et mêmes filtres à la réception
  (copropriétés, administrations, sans salarié, codes NAF exclus du job,
  établissement fermé), département vérifié sur le code postal.
- 2 requêtes par seconde par application (en-têtes X-Ratelimit) : PAUSE_S
  entre deux appels, une seconde tentative après un 429. Une erreur ne
  bloque jamais : Sirene prend la suite.
"""

import os
import time

import requests

from shared.domaines import est_grand_domaine, normaliser_domaines
from shared.journal import journaliser
from spontanees import parametres_sirene as P

URL_JETON = "https://entreprise.francetravail.fr/connexion/oauth2/access_token?realm=/partenaire"
URL_RECHERCHE = "https://api.francetravail.io/partenaire/labonneboite/v2/recherche"
SCOPE = "search office api_labonneboitev2"
PAR_PAGE = 100
PAGES_MAX = 5                    # par département et par lancement
PAUSE_S = 0.6                    # 2 requêtes par seconde par application
ATTENTE_429_S = 2

_jeton = {"valeur": None, "expire": 0.0}


class ErreurLBB(Exception):
    pass


def jeton() -> str:
    if time.time() < _jeton["expire"]:
        return _jeton["valeur"]
    try:
        r = requests.post(URL_JETON, data={"grant_type": "client_credentials", "client_id": os.getenv("FT_CLIENT_ID"),
                                           "client_secret": os.getenv("FT_CLIENT_SECRET"), "scope": SCOPE},
                          timeout=15)
    except requests.RequestException as e:
        raise ErreurLBB(f"France Travail injoignable ({type(e).__name__})") from None
    if r.status_code != 200:
        try:
            code = str((r.json() or {}).get("error") or "")[:40]
        except ValueError:
            code = ""
        raise ErreurLBB(f"jeton refusé ({r.status_code}{', ' + code if code else ''}) : abonnement à "
                        "La Bonne Boîte v2 dans l'application francetravail.io ?")
    data = r.json()
    _jeton["valeur"], _jeton["expire"] = data["access_token"], time.time() + int(data.get("expires_in", 600)) - 60
    return _jeton["valeur"]


def parametres(profil_domaines) -> dict:
    """Critères de recherche du profil : grands domaines (lettres) et domaines."""
    domaines = normaliser_domaines(profil_domaines)
    out = {}
    if lettres := [d for d in domaines if est_grand_domaine(d)]:
        out["granddomain"] = lettres
    if autres := [d for d in domaines if not est_grand_domaine(d)]:
        out["domain"] = autres
    return out


def page(criteres: dict, departement: str, numero: int) -> tuple[int, list[dict]]:
    """(total annoncé, entreprises) d'une page."""
    params = {**criteres, "department_number": departement, "page": numero, "page_size": PAR_PAGE}
    for essai in (1, 2):
        time.sleep(PAUSE_S)
        try:
            r = requests.get(URL_RECHERCHE, params=params, timeout=30,
                             headers={"Authorization": f"Bearer {jeton()}", "Accept": "application/json"})
        except requests.RequestException as e:
            raise ErreurLBB(f"La Bonne Boîte injoignable ({type(e).__name__})") from None
        if r.status_code == 429 and essai == 1:
            time.sleep(ATTENTE_429_S)
            continue
        break
    if r.status_code in (401, 403):
        raise ErreurLBB(f"accès refusé ({r.status_code}) : abonnement à La Bonne Boîte v2 ?")
    if r.status_code != 200:
        raise ErreurLBB(f"réponse {r.status_code}")
    try:
        corps = r.json()
    except ValueError:
        raise ErreurLBB("réponse illisible") from None
    return int(corps.get("hits") or 0), list(corps.get("items") or [])


class Lectures:
    """Pages déjà lues d'un lancement, relues dans Sirene : une passe suivante
    (autres tailles, D264) les reprend sans les redemander ni les recompter."""
    def __init__(self):
        self.pages = {}            # (département, numéro) -> (annoncées, items, infos Sirene)
        self.ecartees = set()      # SIRET écartés (département, domaine non choisi)
        self.recues = 0


def _lire(criteres, dept, numero, collecte, entreprises, lectures, ecarter_infos):
    cle = (dept, numero)
    if cle not in lectures.pages:
        total, items = page(criteres, dept, numero)
        lectures.recues += len(items)
        sirets = [str(i.get("siret") or "") for i in items]
        sirets = [s for s in dict.fromkeys(sirets) if len(s) == 14 and s.isdigit() and s not in entreprises]
        infos = {}
        if sirets:
            collecte.siret_par_siren = {}        # un lot à la fois : les SIREN déjà pris sont vus ici
            collecte.recuperer(f"{P.FILTRE_ETABLISSEMENT} AND etatAdministratifUniteLegale:A AND "
                               f"siret:({' OR '.join(sirets)})", infos)
        for s, e in infos.items():
            if not e.get("_deja_en_base") and ((ecarter_infos(e) if ecarter_infos else "")
                                               or e.get("departement") != dept):
                lectures.ecartees.add(s)
        lectures.pages[cle] = (total, items, infos)
    return lectures.pages[cle]


def collecter(profil_domaines, departements, collecte, entreprises: dict, plafond, stop_event=None,
              log=journaliser, ecarter_infos=None, garder=None, nom="La Bonne Boîte", lectures=None) -> int:
    """Ajoute à entreprises (SIRET -> infos Sirene, dans l'ordre de La Bonne
    Boîte) au plus plafond - len(entreprises) nouvelles entreprises, une part
    égale par département. collecte : spontanees.recuperation.Collecte (relecture
    Sirene, mêmes filtres que Sirene) ; ecarter_infos(infos) -> raison ou "" ;
    garder(infos) -> bool : tailles de cette passe (D264) ; lectures : pages
    déjà lues par une passe précédente. Retourne le nombre ajouté."""
    criteres = parametres(profil_domaines)
    if not criteres:
        log("ℹ️  La Bonne Boîte : aucun domaine dans le profil, non interrogée")
        return 0
    lectures = lectures if lectures is not None else Lectures()
    avant = (lectures.recues, len(lectures.ecartees) + collecte.ecartees, collecte.fermes)
    ajoutees = 0
    sirens_pris = {e.get("siren") for e in entreprises.values() if e.get("siren")}
    departements = list(departements)
    for k, dept in enumerate(departements):
        if plafond is not None and len(entreprises) >= plafond:
            break
        part = None if plafond is None else -(-(plafond - len(entreprises)) // (len(departements) - k))
        prises, total = 0, None
        for numero in range(1, PAGES_MAX + 1):
            if (stop_event and stop_event.is_set()) or (part is not None and prises >= part):
                break
            total, items, infos = _lire(criteres, dept, numero, collecte, entreprises, lectures, ecarter_infos)
            potentiel = {str(i.get("siret")): i.get("hiring_potential") for i in items}
            for i in items:
                s = str(i.get("siret") or "")
                e = infos.get(s)
                if (e is None or s in entreprises or s in lectures.ecartees or e.get("_deja_en_base")
                        or e.get("siren") in sirens_pris or (garder and not garder(e))):
                    continue
                if part is not None and prises >= part:
                    break
                e["_sources"] = ["lbb"]
                if potentiel.get(s) is not None:
                    e["la_bonne_boite"] = {"potentiel": round(float(potentiel[s]), 1)}
                entreprises[s] = e
                sirens_pris.add(e.get("siren"))
                prises += 1
            if len(items) < PAR_PAGE:
                break
        ajoutees += prises
        log(f"  {nom}, {dept} : {total or 0} entreprises annoncées, {prises} nouvelles")
    log(f"🏢 {nom} : {ajoutees} nouvelles entreprises ; {lectures.recues - avant[0]} reçues, écartées : "
        f"{len(lectures.ecartees) + collecte.ecartees - avant[1]} (copropriété, administration, sans salarié, "
        f"code NAF exclu, domaine non choisi, autre département), {collecte.fermes - avant[2]} fermées, "
        f"{len(collecte.sirens_vus)} déjà en base")
    return ajoutees
