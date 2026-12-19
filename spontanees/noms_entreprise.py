"""
spontanees/noms_entreprise.py
=============================
Autres noms d'une entreprise pour retrouver son site (D167) : sigle,
dénominations usuelles et enseignes de Sirene. Lus à la récupération Sirene
(spontanees/recuperation.extraire_infos) ; pour une entreprise qui ne les a
pas (déjà en base, ou venue de LBA), demandés une fois à l'API publique
Recherche d'entreprises (recherche-entreprises.api.gouv.fr, données Sirene,
sans clé), puis gardés dans extra.autres_noms. Seul le SIREN est envoyé.
"""

import re

import requests

URL = "https://recherche-entreprises.api.gouv.fr/search"
DELAI_S = 10


def depuis_sirene(ul: dict, periode: dict | None) -> list[str]:
    """Autres noms d'un établissement de l'API Sirene (unité légale, période courante)."""
    periode = periode or {}
    noms = [ul.get("sigleUniteLegale"), *(ul.get(f"denominationUsuelle{i}UniteLegale") for i in (1, 2, 3)),
            *(periode.get(f"enseigne{i}Etablissement") for i in (1, 2, 3)),
            periode.get("denominationUsuelleEtablissement")]
    return list(dict.fromkeys(str(n).strip() for n in noms if n and str(n).strip()))


def depuis_annuaire(siren: str, http=None) -> list[str] | None:
    """Autres noms d'après l'API Recherche d'entreprises, None si elle ne répond pas."""
    fiche = fiche_annuaire(siren, http)
    return None if fiche is None else fiche["noms"]


def fiche_annuaire(siren: str, http=None) -> dict | None:
    """{noms, siege: {code_postal, voie}} d'après l'API Recherche d'entreprises
    (un appel), None si elle ne répond pas."""
    siren = re.sub(r"\D", "", siren or "")
    if len(siren) != 9:
        return {"noms": [], "siege": {}, "denomination": ""}
    http = http or requests
    try:
        r = http.get(URL, params={"q": siren, "page": 1, "per_page": 1}, timeout=DELAI_S)
        resultats = r.json().get("results") or [] if r.status_code == 200 else None
    except (requests.RequestException, ValueError, AttributeError):
        return None
    if resultats is None:
        return None
    e = next((x for x in resultats if x.get("siren") == siren), None)
    if not e:
        return {"noms": [], "siege": {}, "denomination": ""}
    siege = e.get("siege") or {}
    noms = [e.get("sigle"), siege.get("nom_commercial"), *(siege.get("liste_enseignes") or [])]
    # nom_complet : « RAISON SOCIALE (DÉNOMINATION USUELLE) »
    noms += re.findall(r"\(([^)]+)\)", e.get("nom_complet") or "")
    voie = " ".join(str(siege.get(k) or "") for k in ("type_voie", "libelle_voie")).strip()
    # Dénomination de l'unité légale (D192) : affichée avant l'enseigne
    denomination = str(e.get("nom_raison_sociale") or re.sub(r"\s*\([^)]*\)\s*$", "", e.get("nom_complet") or "")).strip()
    return {"noms": list(dict.fromkeys(str(n).strip() for n in noms if n and str(n).strip())),
            "siege": {"code_postal": str(siege.get("code_postal") or ""), "voie": voie},
            "denomination": denomination}


def denomination_connue(entreprise: dict) -> str:
    """Dénomination de l'unité légale déjà connue : demandée à l'annuaire
    (extra.denomination), ou le nom Sirene (denominationUniteLegale)."""
    extra = entreprise.get("_extra") or {}
    if d := entreprise.get("denomination") or extra.get("denomination"):
        return d
    return (extra.get("nom") or "") if "sirene" in (entreprise.get("sources") or []) else ""


def completer(entreprise: dict) -> list[str]:
    """Autres noms et dénomination de l'unité légale (D192), demandés à
    l'annuaire s'il en manque un ; mis dans entreprise["autres_noms"] et
    entreprise["denomination"] (sauvegardés dans extra par le scraper)."""
    deja = entreprise.get("autres_noms")
    if deja is None:
        deja = (entreprise.get("_extra") or {}).get("autres_noms")
    denomination = denomination_connue(entreprise)
    if deja is not None and denomination:
        entreprise["autres_noms"], entreprise["denomination"] = list(deja), denomination
        return entreprise["autres_noms"]
    siren = entreprise.get("siren") or str((entreprise.get("_extra") or {}).get("siret") or "")[:9]
    fiche = fiche_annuaire(siren)
    if deja is not None:
        entreprise["autres_noms"] = list(deja)
    if fiche is not None:
        if deja is None:
            entreprise["autres_noms"] = fiche["noms"]
        if fiche.get("denomination"):
            entreprise["denomination"] = fiche["denomination"]
        if fiche["siege"].get("code_postal"):
            entreprise["adresse_siege"] = fiche["siege"]      # preuve par l'adresse (D173)
    return entreprise.get("autres_noms") or []


# ─── Nom montré (D285) : le nom d'établissement, sauf un ancien nom ──────────
# Une entreprise est montrée sous son nom d'établissement (enseigne ou nom
# commercial, sinon la raison sociale). Ce nom n'est remplacé que s'il est
# une ancienne raison sociale du même SIREN, d'après l'historique Sirene
# (extra.anciens_noms) : WEBALLWIN devient CONTENT SQUARE. Une filiale ou
# une marque garde son nom, même si son site est celui du groupe (HAPSIS
# reste HAPSIS, pas WAVESTONE). Jamais une abréviation à la place d'un nom
# complet, ni un changement de simple ponctuation. L'ancien nom reste
# visible dans le détail et trouvé par la recherche.
_VIDES = {"SA", "SAS", "SASU", "SARL", "EURL", "SNC", "SCOP", "SE", "GIE", "ET", "DE", "DU", "DES", "LA", "LE",
          "LES", "L", "D", "AU", "AUX", "EN", "POUR", "SUR"}


def _compact(nom: str) -> str:
    """Lettres et chiffres seulement, sans accents, en capitales."""
    import unicodedata
    texte = unicodedata.normalize("NFKD", nom or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z0-9]", "", texte.upper())


def _initiales(nom: str) -> str:
    import unicodedata
    texte = unicodedata.normalize("NFKD", nom or "").encode("ascii", "ignore").decode().upper()
    return "".join(m[0] for m in re.findall(r"[A-Z0-9]+", texte) if m not in _VIDES)


def _mots(nom: str) -> set[str]:
    import unicodedata
    texte = unicodedata.normalize("NFKD", nom or "").encode("ascii", "ignore").decode().upper()
    return set(re.findall(r"[A-Z0-9]+", texte))


def abreviation(court: str, long: str) -> bool:
    """court abrège long : ses initiales (ACSP pour ASSOCIATION CREATION
    SERVICES PARIS), ou au plus la moitié de ses lettres, prises dans l'ordre
    (SCALIAN DS). Un nom fait de mots entiers du long n'en est pas une
    abréviation (SEWAN pour SEWAN ENTREPRISE)."""
    c, n = _compact(court), _compact(long)
    if not c or len(c) >= len(n):
        return False
    if c == _initiales(long):
        return True
    if _mots(court) <= _mots(long):
        return False
    reste = iter(n)
    return len(c) * 2 <= len(n) and all(x in reste for x in c)


def _champs_nom(entreprise) -> tuple[str, dict]:
    if isinstance(entreprise, dict):
        extra = entreprise.get("_extra") or entreprise.get("extra") or {}
        return (entreprise.get("nom_commercial") or "").strip(), extra
    return (entreprise.nom_commercial or "").strip(), entreprise.extra or {}


def noms_montres(entreprise) -> tuple[str, str]:
    """(nom montré, ancien nom remplacé ou "") d'une entreprise (modèle, ou
    dict avec nom_commercial et _extra ou extra)."""
    etablissement, extra = _champs_nom(entreprise)
    actuelle = str(extra.get("denomination") or extra.get("nom") or "").strip()
    etablissement = etablissement or actuelle
    anciens = {_compact(n) for n in extra.get("anciens_noms") or [] if n}
    if (actuelle and _compact(etablissement) in anciens and _compact(etablissement) != _compact(actuelle)
            and not abreviation(actuelle, etablissement)):
        return actuelle, etablissement
    return etablissement, ""


def nom_montre(entreprise) -> str:
    return noms_montres(entreprise)[0]


def anciens_noms_sirene(siren: str, cle: str, http=None) -> list[str] | None:
    """Anciennes raisons sociales d'un SIREN, d'après ses périodes Sirene
    (dénominations des périodes closes, autres que l'actuelle) ; None si
    l'API ne répond pas. Seul le SIREN est envoyé."""
    from spontanees import parametres_sirene as P
    siren = re.sub(r"\D", "", siren or "")
    if len(siren) != 9 or not cle:
        return None
    import time
    http = http or requests
    try:
        for essai in (1, 2):
            r = http.get(P.URL_SIREN.format(siren=siren), headers={P.ENTETE_CLE: cle, "Accept": "application/json"},
                         timeout=DELAI_S)
            if r.status_code != 429 or essai == 2:
                break
            time.sleep(P.ATTENTE_429_S)      # trop de requêtes : une reprise, comme la recherche
        if r.status_code == 404:
            return []
        if r.status_code != 200:
            return None
        periodes = (r.json().get("uniteLegale") or {}).get("periodesUniteLegale") or []
    except (requests.RequestException, ValueError, AttributeError):
        return None
    actuelle = next((p.get("denominationUniteLegale") for p in periodes if p.get("dateFin") is None), "") or ""
    anciens = [str(p.get("denominationUniteLegale") or "").strip() for p in periodes if p.get("dateFin") is not None]
    return list(dict.fromkeys(n for n in anciens if n and _compact(n) != _compact(actuelle)))


def a_verifier(entreprise) -> bool:
    """Le nom d'établissement diffère de la raison sociale actuelle (hors
    ponctuation) : son historique Sirene dit s'il est un ancien nom."""
    etablissement, extra = _champs_nom(entreprise)
    actuelle = str(extra.get("denomination") or extra.get("nom") or "").strip()
    return bool(etablissement and actuelle and _compact(etablissement) != _compact(actuelle))
