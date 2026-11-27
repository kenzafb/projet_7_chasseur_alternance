"""
shared/sources_offres.py
========================
Règles communes aux sources d'offres ajoutées après France Travail et La
Bonne Alternance : Jooble (D223) et les logiciels de recrutement des
entreprises (D224). Sans réseau.

  - sources cochées dans le profil de chaque mode (recherche.sources) ;
  - offre du mode (stage, job, alternance) d'après son titre et son texte ;
  - lieu écrit situé en Île-de-France, sinon offre écartée ;
  - doublon d'une offre France Travail du mode : même titre, même
    entreprise, même ville (normalisés) ;
  - sites d'emploi qui interdisent l'extraction, jamais lus.
"""

import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from shared import geo

SOURCES_OPTIONNELLES = {
    "jooble": "Jooble",
    "ats": "Sites carrières des entreprises (Lever, Greenhouse, SmartRecruiters, Ashby, Workable, Recruitee)",
}
FICHIER_INTERDITS = Path(__file__).resolve().parent / "referentiels" / "sites_emploi_interdits.txt"


def sources_du_profil(profil: dict) -> set[str]:
    """Sources optionnelles cochées dans le profil du mode (aucune par défaut)."""
    return {s for s in ((profil or {}).get("recherche") or {}).get("sources") or [] if s in SOURCES_OPTIONNELLES}


def normaliser_sources(valeur) -> list[str]:
    return sorted({s for s in (valeur if isinstance(valeur, (list, tuple)) else []) if s in SOURCES_OPTIONNELLES})


@lru_cache(maxsize=1)
def domaines_interdits() -> frozenset:
    lignes = FICHIER_INTERDITS.read_text(encoding="utf-8").splitlines()
    return frozenset(l.strip().lower() for l in lignes if l.strip() and not l.startswith("#"))


def site_interdit(url: str) -> bool:
    """Le domaine de l'URL (ou un domaine parent) est un site d'emploi qui interdit l'extraction."""
    hote = urlparse(url or "").netloc.lower().split(":")[0].removeprefix("www.")
    return any(hote == d or hote.endswith("." + d) for d in domaines_interdits())


# ─── Offre du mode ────────────────────────────────────────────────────────────
MOTS_DU_MODE = {
    "stage": re.compile(r"\b(stages?|stagiaires?|intern(ship)?s?|internat)\b", re.I),
    "alternance": re.compile(r"\b(alternan(ce|t|te)s?|apprenti(e|ssage)?s?|work[- ]study|contrat pro(fessionnalisation)?)\b", re.I),
    "job": re.compile(r"\b(temps partiel|mi[- ]temps|part[- ]time|[ée]tudiants?|student|job|week[- ]end|weekend|"
                      r"saisonni(er|ère)s?|extra|vacataire|heures? par semaine|\d{1,2} ?h ?/ ?semaine)\b", re.I),
}
# En job, dans le texte (le titre et le type ont la liste entière) : tournures nettes seulement
JOB_DANS_LE_TEXTE = re.compile(r"\b(temps partiel|mi[- ]temps|part[- ]time|jobs? [ée]tudiants?|contrat [ée]tudiant|"
                               r"\d{1,2} ?h(eures)? ?(/|par) ?semaine)\b", re.I)
# En job : un stage ou une alternance n'est pas un job étudiant
EXCLUS_DU_JOB = re.compile(r"\b(stages?|stagiaires?|intern(ship)?|alternan(ce|t|te)|apprenti(ssage)?)\b", re.I)


def offre_du_mode(titre: str, texte: str, type_contrat: str, mode: str) -> bool:
    """Stage : stage, stagiaire, intern dans le titre ou le type de contrat ;
    alternance : alternance, apprentissage ; job : temps partiel, étudiant,
    week-end... dans le titre ou le type, ou une tournure nette dans le texte
    (temps partiel, job étudiant, 20 h/semaine), et ni stage ni alternance
    dans le titre."""
    motif = MOTS_DU_MODE.get(mode)
    if motif is None:
        return False
    tete = f"{titre or ''} {type_contrat or ''}"
    if mode == "job":
        return not EXCLUS_DU_JOB.search(titre or "") and bool(motif.search(tete) or JOB_DANS_LE_TEXTE.search(texte or ""))
    return bool(motif.search(tete))


# ─── Lieu ─────────────────────────────────────────────────────────────────────
DEPTS_IDF = {"75", "77", "78", "91", "92", "93", "94", "95"}


def localiser(texte_lieu: str) -> dict | None:
    """Offre en Île-de-France : {"lieu" (libellé « 92 - Nanterre » lu par
    shared.offres.detecter_zone), "zone", colonnes latitude, longitude,
    precision_lieu} ; hors Île-de-France ou illisible : None."""
    from shared.offres import detecter_zone, ZONE_IDF_NON_PRECISE
    s = geo.situer_texte(texte_lieu)
    if not s or (s["departement"] not in DEPTS_IDF and s["departement"] != "IDF"):
        return None
    if s["departement"] == "IDF":
        return {"lieu": texte_lieu.strip()[:200], "zone": ZONE_IDF_NON_PRECISE, **geo.colonnes(None)}
    propre = " ".join(re.sub(r"\((\d{2,3}|2[AB])\)", " ", texte_lieu).split()).strip(" ,-")
    libelle = f"{s['departement']} - {propre}"[:200]
    return {"lieu": libelle, "zone": detecter_zone(libelle), **geo.colonnes(s["lieu"])}


# ─── Doublons de France Travail ───────────────────────────────────────────────
SUFFIXES_TITRE = re.compile(r"\(?\b[hf]\s*/\s*[hf](\s*/\s*[xn])?\b\)?|\(?\bf/h\b\)?|\bcdi\b|\bcdd\b|"
                            r"\bstage\b|\bstagiaire\b|\balternance\b", re.I)
FORMES_SOCIALES = re.compile(r"\b(sas|sasu|sa|sarl|eurl|sci|snc|group|groupe|france)\b")


def _titre(t: str) -> str:
    return " ".join(geo.nom_normalise(SUFFIXES_TITRE.sub(" ", t or "")).split())


def _entreprise(e: str) -> str:
    return " ".join(FORMES_SOCIALES.sub(" ", geo.nom_normalise(e or "")).split())


def _ville(lieu: str) -> str:
    """Ville d'un lieu (« 75 - Paris 10e », « Paris (75) », « Nanterre ») :
    nom normalisé, arrondissements de Paris, Lyon et Marseille ramenés à la ville."""
    texte = re.sub(r"^\s*(\d{2,3}|2[AB])\s*-\s*", "", lieu or "")
    s = geo.situer_texte(texte)
    nom = s["nom"] if s and s["nom"] else geo.nom_normalise(texte.split(",")[0])
    return re.sub(r"^(paris|lyon|marseille) \d+(e|er)$", r"\1", nom)


def cle_doublon(titre: str, entreprise: str, lieu: str) -> tuple | None:
    """(titre, entreprise, ville) normalisés ; None si l'un manque (jamais un doublon)."""
    from shared.offres import entreprise_connue
    t, e, v = _titre(titre), _entreprise(entreprise), _ville(lieu)
    if not (t and e and v) or not entreprise_connue({"entreprise": entreprise}):
        return None
    return t, e, v


def cles_france_travail(offres_en_base: list[dict]) -> set[tuple]:
    """Clés des offres France Travail déjà en base pour le mode."""
    return {c for o in offres_en_base if o.get("source") == "France Travail"
            and (c := cle_doublon(o.get("titre"), o.get("entreprise"), o.get("lieu")))}


def html_en_texte(html: str) -> str:
    """Texte d'une description HTML (paragraphes et listes en lignes)."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for bloc in soup.find_all(["p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section"]):
        bloc.insert_before("\n")
        bloc.append("\n")
    lignes = [" ".join(l.split()) for l in soup.get_text("").splitlines()]
    return "\n".join(l for l in lignes if l)
