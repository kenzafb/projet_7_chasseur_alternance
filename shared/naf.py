"""
shared/naf.py
=============
Codes NAF cherchés sur Sirene pour un profil (SPEC_SOURCES section 4.1).

- Domaines avec une correspondance (shared/referentiels/correspondance_naf.json,
  fichier de données versionné) : secteurs cœurs, toutes tailles, et
  secteurs transverses, seulement pour les unités légales de 250 salariés
  et plus.
- Grand domaine (une lettre) : jamais par la correspondance de ses domaines,
  toujours par les secteurs choisis (D227) ; en job, aussi par ses
  divisions de shared/referentiels/naf_job.txt, avec les exclusions du job
  (D259).
- Profil « indifférent », ou domaine sans correspondance : secteurs choisis
  directement dans le profil (divisions NAF à deux chiffres, les mêmes que
  le filtre « secteur de l'employeur » de France Travail), toutes leurs
  sous-classes, mêmes tailles que les cœurs.
- Exclusions systématiques (supports juridiques 68.32B, 41.10D, 66.19A,
  sans salarié), quelle que soit l'origine du code.
- « Tous les secteurs » (case du profil, non cochée par défaut, phase 6b) :
  toutes les activités, exclusions comprises, cherchées après les autres
  groupes ; sans domaine ni secteur ni cette case, Sirene n'est pas
  interrogé et le profil comme la page Spontanées le disent avant tout
  lancement.

Chaque code existe en NAF rév. 2 et en NAF 2025 (table officielle de
l'INSEE, docs/referentiels/insee/correspondance_naf_rev2_naf2025.csv) ; la
nomenclature employée suit shared.config.nomenclature_naf.
"""

import csv
import json
from functools import lru_cache
from pathlib import Path

from shared import referentiels
from shared.config import BASE_DIR, nomenclature_naf
from shared.domaines import domaines_du_profil, est_grand_domaine, normaliser_domaines

FICHIER = Path(__file__).resolve().parent / "referentiels" / "correspondance_naf.json"
TABLE_INSEE = BASE_DIR / "docs" / "referentiels" / "insee" / "correspondance_naf_rev2_naf2025.csv"


@lru_cache(maxsize=1)
def correspondance() -> dict:
    return json.loads(FICHIER.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def table_insee() -> dict[str, tuple[str, ...]]:
    """Code NAF rév. 2 -> codes NAF 2025 de la table officielle (toutes cibles)."""
    table = {}
    with open(TABLE_INSEE, encoding="utf-8") as f:
        for ligne in csv.DictReader(f):
            table.setdefault(ligne["naf_rev2"], [])
            if ligne["naf_2025"] not in table[ligne["naf_rev2"]]:
                table[ligne["naf_rev2"]].append(ligne["naf_2025"])
    return {k: tuple(v) for k, v in table.items()}


@lru_cache(maxsize=1)
def table_inverse() -> dict[str, tuple[str, ...]]:
    """Code NAF 2025 -> codes NAF rév. 2 dont il est une cible."""
    inverse = {}
    for rev2, cibles in table_insee().items():
        for c in cibles:
            inverse.setdefault(c, [])
            if rev2 not in inverse[c]:
                inverse[c].append(rev2)
    return {k: tuple(v) for k, v in inverse.items()}


def normaliser_code(code) -> str:
    """« 6201Z » (La Bonne Alternance) ou « 62.01z » -> « 62.01Z »."""
    code = str(code or "").strip().upper().replace(" ", "")
    if len(code) == 5 and "." not in code:
        code = f"{code[:2]}.{code[2:]}"
    return code


def deux_codes(*codes) -> dict:
    """{naf_rev2, naf_2025} d'une entreprise d'après les codes connus, quelle
    que soit leur nomenclature : les deux nomenclatures n'ont aucun code en
    commun, un code se classe donc par la table de l'INSEE. Un code absent
    est déduit de l'autre seulement si la table n'en donne qu'un ; sinon il
    reste vide (correspondance multiple : seule l'API sait)."""
    rev2 = naf2025 = ""
    for code in map(normaliser_code, codes):
        if code in table_insee() and not rev2:
            rev2 = code
        elif code in table_inverse() and not naf2025:
            naf2025 = code
    if rev2 and not naf2025 and len(table_insee()[rev2]) == 1:
        naf2025 = table_insee()[rev2][0]
    if naf2025 and not rev2 and len(table_inverse()[naf2025]) == 1:
        rev2 = table_inverse()[naf2025][0]
    return {"naf_rev2": rev2, "naf_2025": naf2025}


# ─── Mode job (D259) ──────────────────────────────────────────────────────────
FICHIER_JOB = Path(__file__).resolve().parent / "referentiels" / "naf_job.txt"


@lru_cache(maxsize=1)
def _naf_job() -> dict:
    """{grands_domaines: {lettre: [divisions]}, exclus: [codes ou divisions]}
    de shared/referentiels/naf_job.txt."""
    out, section = {"grands_domaines": {}, "exclus": []}, None
    for ligne in FICHIER_JOB.read_text(encoding="utf-8").splitlines():
        ligne = ligne.split("#", 1)[0].strip()
        if not ligne:
            continue
        if ligne.startswith("[") and ligne.endswith("]"):
            section = ligne[1:-1]
        elif section == "grands_domaines" and "=" in ligne:
            lettre, divisions = ligne.split("=", 1)
            out["grands_domaines"][lettre.strip()] = divisions.split()
        elif section == "exclus":
            out["exclus"] += ligne.split()
    return out


def coeurs_non_choisis(domaines) -> set[str]:
    """Codes cœurs (deux nomenclatures) des domaines de la correspondance que
    le profil n'a pas choisis eux-mêmes (« M18 » informatique, D227) : une
    source par grand domaine (La Bonne Boîte, D262) ne les apporte pas."""
    choisis = set(normaliser_domaines(domaines))
    return {c for d, entree in correspondance()["domaines"].items() if d not in choisis
            for e in entree["coeurs"] for nom in ("NAFRev2", "NAF2025") for c in _codes(e, nom)}


def divisions_grands_domaines(domaines) -> list[str]:
    """Divisions NAF des grands domaines du profil job (« D » -> « 47 »)."""
    table = _naf_job()["grands_domaines"]
    return _uniques(d for code in normaliser_domaines(domaines) if est_grand_domaine(code)
                    for d in table.get(code, []))


def exclus_job(nomenclature: str) -> set[str]:
    """Codes jamais cherchés en job (D259), dans la nomenclature demandée.
    NAF 2025 : cibles de la même classe que le code rév. 2, ou cible unique
    (10.13A -> 10.13G et 10.13H, pas 10.89Y)."""
    rev2 = set()
    for x in _naf_job()["exclus"]:
        rev2 |= {c for c in table_insee() if c.startswith(f"{x}.")} if len(x) == 2 else {x}
    if nomenclature == "NAFRev2":
        return rev2
    return {c for code in rev2 for c in table_insee().get(code, ())
            if c[:5] == code[:5] or len(table_insee()[code]) == 1}


def _codes(entree: dict, nomenclature: str) -> list[str]:
    return [entree["naf_rev2"]] if nomenclature == "NAFRev2" else list(entree["retenus_2025"])


def exclusions(nomenclature: str) -> set[str]:
    return {c for e in correspondance()["exclusions"] for c in _codes(e, nomenclature)}


def codes_division(division: str, nomenclature: str) -> list[str]:
    """Sous-classes d'une division NAF rév. 2 (« 62 »), dans la nomenclature
    demandée. En NAF 2025, cibles officielles de ces sous-classes ; une
    cible hors de la division n'est gardée que si l'ancien code n'a qu'une
    cible (D57 : 68.20A vers 55.90Y, hébergement, est écartée)."""
    rev2 = [c for c in table_insee() if c.startswith(f"{division}.")]
    if nomenclature == "NAFRev2":
        return rev2
    return list(dict.fromkeys(c for code in rev2 for c in table_insee()[code]
                              if c.startswith(f"{division}.") or len(table_insee()[code]) == 1))


def domaines_couverts() -> set[str]:
    return set(correspondance()["domaines"])


def _domaines_cherches(code: str) -> list[str]:
    """Domaines d'un code du profil qui ont une correspondance : seulement un
    domaine choisi lui-même (« M18 »). Un grand domaine (« M », Support à
    l'entreprise) n'apporte pas les cœurs de ses domaines : le profil job qui
    cochait « M » cherchait l'informatique et remplissait la limite avant ses
    secteurs (D227). Il est cherché par les secteurs choisis."""
    return [code] if not est_grand_domaine(code) and code in domaines_couverts() else []


def domaines_sans_correspondance(codes) -> list[str]:
    """Codes du profil cherchés par les secteurs choisis : un domaine sans
    entrée dans la correspondance, ou un grand domaine (D227)."""
    return [c for c in normaliser_domaines(codes) if not _domaines_cherches(c)]


def _uniques(codes) -> list[str]:
    return list(dict.fromkeys(codes))


def secteurs_sirene(domaines, secteurs=(), nomenclature: str | None = None, job: bool = False) -> dict:
    """Codes à chercher : {nomenclature, coeurs, transverses, secteurs,
    sans_correspondance, secteurs_requis}. secteurs (divisions) ne servent
    que pour un profil indifférent ou un domaine sans correspondance.
    job (D259) : les grands domaines apportent leurs divisions
    (naf_job.txt), cherchées comme les secteurs choisis, et les codes exclus
    du job ne sont jamais cherchés."""
    nomenclature = nomenclature or nomenclature_naf()
    exclus = exclusions(nomenclature) | (exclus_job(nomenclature) if job else set())
    domaines = normaliser_domaines(domaines)
    table = correspondance()["domaines"]
    coeurs, transverses = [], []
    for code in domaines:
        for d in _domaines_cherches(code):
            coeurs += [c for e in table[d]["coeurs"] for c in _codes(e, nomenclature)]
            transverses += [c for e in table[d]["transverses"] for c in _codes(e, nomenclature)]
    manquants = domaines_sans_correspondance(domaines)
    requis = not domaines or bool(manquants)
    divisions = [d for d in (secteurs or []) if requis]
    if job:
        divisions = _uniques(divisions + divisions_grands_domaines(domaines))
    par_secteurs = [c for d in divisions for c in codes_division(d, nomenclature)]
    coeurs = [c for c in _uniques(coeurs) if c not in exclus]
    par_secteurs = [c for c in _uniques(par_secteurs) if c not in exclus and c not in coeurs]
    # Un code déjà cherché toutes tailles n'a pas à l'être pour les grandes seulement
    transverses = [c for c in _uniques(transverses) if c not in exclus and c not in coeurs + par_secteurs]
    return {"nomenclature": nomenclature, "coeurs": coeurs, "transverses": transverses,
            "secteurs": par_secteurs, "divisions": divisions, "sans_correspondance": manquants,
            "secteurs_requis": requis}


def _libelle(code: str) -> str:
    libelles = {g["code"]: g["libelle"] for g in referentiels.local("grands_domaines")}
    libelles.update({d["code"]: d["libelle"] for d in referentiels.france_travail("domaines")})
    return f"{libelles.get(code, code)} ({code})"


# Volume montré à côté de la case « tous les secteurs » : sièges actifs
# d'Île-de-France sans filtre d'activité, mesurés par
# scripts/verifier_sirene.py --tous-secteurs le 9 octobre 2026
# (scripts/verifications/insee/verification_tous_secteurs.json)
VOLUME_TOUS_SECTEURS = ("382 663 entreprises en Île-de-France hors « sans salarié », dont 67 755 à partir "
                        "de 10 salariés ; mesure Sirene du 9 octobre 2026")

MESSAGE_RIEN_A_CHERCHER = ("Aucun domaine, aucun secteur et « tous les secteurs » non cochée : « Trouver des "
                           "entreprises » ne cherchera rien sur Sirene. Choisis des domaines ou des secteurs "
                           "d'entreprise dans ton profil (Ce que tu cherches), ou coche « tous les secteurs ».")


def avertissement_sirene(domaines, secteurs=(), tous_secteurs=False) -> str:
    """Message pour l'interface (profil, page Spontanées, lancement de
    « Récupérer »), vide si rien à dire."""
    domaines = normaliser_domaines(domaines)
    manquants = domaines_sans_correspondance(domaines)
    if tous_secteurs:
        return ""
    if not domaines and not secteurs:
        return MESSAGE_RIEN_A_CHERCHER
    if manquants and not secteurs:
        return (f"Domaines sans correspondance NAF pour Sirene : {', '.join(map(_libelle, manquants))} ; "
                "choisis des secteurs d'entreprise dans le profil, ou coche « tous les secteurs », "
                "pour les y chercher.")
    if manquants:
        return (f"Domaines sans correspondance NAF pour Sirene : {', '.join(map(_libelle, manquants))} ; "
                "cherchés par les secteurs d'entreprise choisis.")
    return ""


def sirene_pour_profil(profil: dict) -> dict:
    """Ce que « Récupérer » cherchera sur Sirene pour ce profil, sans appel
    réseau : {avertissement, rien_a_chercher, tous_secteurs}."""
    from shared.criteres import normaliser_recherche
    from shared.domaines import domaines_du_profil
    rech = normaliser_recherche((profil or {}).get("recherche") or {})
    domaines, secteurs = domaines_du_profil(profil or {}), rech.get("secteurs") or []
    tous = bool(rech.get("tous_secteurs"))
    codes = secteurs_sirene(domaines, secteurs)
    rien = not (tous or codes["coeurs"] or codes["secteurs"] or codes["transverses"])
    return {"avertissement": avertissement_sirene(domaines, secteurs, tous), "rien_a_chercher": rien,
            "tous_secteurs": tous}


# ─── Origine d'une entreprise à contacter (D190) ──────────────────────────────
# Pourquoi elle est là, déduit à la lecture : sources (LBA, Sirene), code NAF
# de l'entreprise (rév. 2 et 2025) comparé aux secteurs du profil actuel.
ORIGINE_LBA = ("lba", "La Bonne Alternance, recrute des alternants dans ton métier")
ORIGINE_LBB = ("lbb", "La Bonne Boîte, susceptible de recruter dans tes domaines")
ORIGINE_SECTEUR = ("secteur", "Secteur choisi dans ton profil")
ORIGINE_TOUS = ("tous", "Tous les secteurs")
ORIGINE_SIRENE = ("sirene", "Sirene, hors des secteurs actuels de ton profil")


def codes_par_origine(profil: dict) -> dict:
    """{code NAF (les deux nomenclatures): (clé, texte)} pour les domaines et
    secteurs du profil : cœurs (« Informatique »), transverses (« Grande
    entreprise, service informatique interne »), secteurs choisis."""
    from shared.criteres import normaliser_recherche
    rech = normaliser_recherche((profil or {}).get("recherche") or {})
    domaines = normaliser_domaines(domaines_du_profil(profil or {}))
    table = correspondance()["domaines"]
    out: dict[str, tuple[str, str]] = {}
    for code in domaines:
        for d in _domaines_cherches(code):
            libelle = table[d].get("libelle_court") or _libelle(d)
            for nomenclature in ("NAFRev2", "NAF2025"):
                for e in table[d]["coeurs"]:
                    for c in _codes(e, nomenclature):
                        out.setdefault(c, ("coeur", libelle))
                for e in table[d]["transverses"]:
                    for c in _codes(e, nomenclature):
                        out.setdefault(c, ("transverse", f"Grande entreprise, service {libelle.lower()} interne"))
    for nomenclature in ("NAFRev2", "NAF2025"):
        for c in secteurs_sirene(domaines, rech.get("secteurs") or [], nomenclature)["secteurs"]:
            out.setdefault(c, ORIGINE_SECTEUR)
    out["_tous"] = ORIGINE_TOUS if rech.get("tous_secteurs") else ORIGINE_SIRENE
    return out


def origines(sources, naf_rev2: str, naf_2025: str, codes: dict) -> list[dict]:
    """[{cle, texte}] d'une entreprise : LBA, puis son origine Sirene
    (codes : codes_par_origine du profil)."""
    out = []
    if "lba" in (sources or []):
        out.append(ORIGINE_LBA)
    if "lbb" in (sources or []):
        out.append(ORIGINE_LBB)
    if "sirene" in (sources or []):
        out.append(codes.get(naf_2025 or "") or codes.get(naf_rev2 or "") or codes.get("_tous", ORIGINE_SIRENE))
    return [{"cle": cle, "texte": texte} for cle, texte in out]
