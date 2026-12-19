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


# ─── Nom à montrer et à écrire (D285) ─────────────────────────────────────────
# Formes juridiques et mots vides retirés pour comparer un nom à un domaine
_VIDES = {"SA", "SAS", "SASU", "SARL", "EURL", "SNC", "SCOP", "SE", "GIE", "ET", "DE", "DU", "DES", "LA", "LE",
          "LES", "L", "D", "GROUPE", "GROUP", "FRANCE"}


def _plat(texte: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9]+", " ", t).strip()


def _compact(nom: str) -> str:
    return "".join(m for m in _plat(nom).split() if m not in _VIDES)


def _libelle_domaine(domaine: str) -> str:
    hote = re.sub(r"^(www\d?|fr|en)\.", "", (domaine or "").lower().split("://")[-1].split("/")[0])
    parties = hote.split(".")
    return _compact(parties[-2] if len(parties) >= 2 else parties[0])


def _accord(nom: str, libelle: str) -> int:
    """Accord d'un nom avec le libellé du domaine : 3 identique, 2 le nom
    commence par le libellé, 1 le libellé commence par le nom, 0 sinon."""
    c = _compact(nom)
    if len(c) < 3 or len(libelle) < 3:
        return 0
    if c == libelle:
        return 3
    if c.startswith(libelle):
        return 2
    return 1 if libelle.startswith(c) else 0


def _champs(entreprise) -> tuple[str, dict, list]:
    if isinstance(entreprise, dict):
        extra = entreprise.get("_extra") or entreprise.get("extra") or {}
        return entreprise.get("nom_commercial") or "", extra, entreprise.get("sources") or []
    return entreprise.nom_commercial or "", entreprise.extra or {}, entreprise.sources or []


def raison_sociale(entreprise) -> str:
    """Raison sociale actuelle (dénomination de l'unité légale) si connue."""
    _, extra, _ = _champs(entreprise)
    return (extra.get("denomination") or extra.get("nom") or "").strip()


def nom_retenu(entreprise) -> tuple[str, str]:
    """(nom, d'où il vient) : le nom à montrer et à écrire dans un mail (D285).
    1. la marque du site vérifié : parmi les noms connus (raison sociale,
       enseigne, dénominations usuelles, sigle), celui qui s'accorde avec le
       domaine du site vérifié (contentsquare.com : CONTENT SQUARE, jamais
       WEBALLWIN), ou qui reprend le nom lu dans son titre ;
    2. sinon l'enseigne actuelle (nom commercial de l'établissement) ;
    3. sinon la raison sociale.
    Sirene ne date pas les dénominations usuelles : un ancien nom n'est
    reconnu que s'il est contredit par le site vérifié."""
    commercial, extra, _ = _champs(entreprise)
    sociale = raison_sociale(entreprise)
    connus = list(dict.fromkeys(n.strip() for n in (sociale, commercial, *(extra.get("autres_noms") or []))
                                if n and n.strip()))
    site = extra.get("site_verifie") or {}
    if site.get("verifie") and connus:
        libelle = _libelle_domaine(site.get("domaine") or site.get("url") or "")
        # À accord égal, le plus court (BULL plutôt que BULL SAS), puis l'ordre : raison sociale, enseigne
        notes = [(_accord(n, libelle), -len(_plat(n)), -i, n) for i, n in enumerate(connus)]
        meilleur = max(notes)
        if meilleur[0]:
            return meilleur[3], "site"
        lu = _compact(" ".join(re.findall(r"«\s*([^»]+?)\s*»", site.get("detail") or "")))
        for n in connus:
            if lu and len(_compact(n)) >= 3 and (_compact(n) in lu or lu in _compact(n)):
                return n, "site"
    if commercial.strip():
        return commercial.strip(), "enseigne"
    return (sociale or "?"), "raison_sociale"
