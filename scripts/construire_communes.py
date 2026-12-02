"""
scripts/construire_communes.py
==============================
Construit shared/referentiels/communes.json.gz, la table lue par
shared/geo.py pour les distances (D220) : centre de chaque commune et
arrondissement municipal, communes de chaque code postal, centre de chaque
département, noms des communes d'Île-de-France et des départements. Lancé à
la main, jamais par l'application ; réseau (3 requêtes).

Source (D245) : API Découpage administratif (geo.api.gouv.fr, Etalab,
Licence Ouverte 2.0), tenue à jour d'après le Code officiel géographique de
l'INSEE : nom, centre, département et codes postaux de chaque commune
(Saint-Denis 93066 sous son nom depuis la fusion avec Pierrefitte au
1er janvier 2025) ; arrondissements municipaux de Paris, Lyon et Marseille
avec leur centre ; noms des départements. Remplace « Communes et villes de
France » (nom périmé de 93066, 5 communes sans centre) et la base des
codes postaux de La Poste.

Noms d'Île-de-France : {nom normalisé: [codes INSEE]} ; un nom porté par
plusieurs communes (Blandy 77 et 91, Marolles-en-Brie 77 et 94...) garde
tous ses codes : shared/geo.py les départage par le département écrit.
Anciens noms (fusions, changements de nom depuis 2000 : Pierrefitte-sur-
Seine, Évry, Courcouronnes...) : fichier des mouvements des communes du Code
officiel géographique (INSEE, Licence Ouverte 2.0), chaque ancien nom mené
à la commune actuelle ; jamais à la place d'un nom actuel.

    venv/bin/python scripts/construire_communes.py
    venv/bin/python scripts/construire_communes.py --communes c.json --arrondissements a.json --departements d.json \
        --mouvements v_mvt_commune_2026.csv
"""

import argparse
import csv
import gzip
import io
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import requests

RACINE = Path(__file__).resolve().parent.parent
SORTIE = RACINE / "shared" / "referentiels" / "communes.json.gz"

URL_API = "https://geo.api.gouv.fr"
CHAMPS = "code,nom,centre,codeDepartement,codesPostaux"
URL_COMMUNES = f"{URL_API}/communes?fields={CHAMPS}&format=json"
URL_ARRONDISSEMENTS = f"{URL_API}/communes?type=arrondissement-municipal&fields={CHAMPS}&format=json"
URL_DEPARTEMENTS = f"{URL_API}/departements?fields=code,nom"
# Code officiel géographique, millésime 2026 : événements survenus aux communes depuis 1943
URL_MOUVEMENTS = "https://www.insee.fr/fr/statistiques/fichier/8740222/v_mvt_commune_2026.csv"
MOUVEMENTS_DEPUIS = "2000-01-01"
ENTETES = {"User-Agent": "Chasseur/1.0 (outil personnel de recherche d'emploi; python-requests)"}
DEPTS_IDF = {"75", "77", "78", "91", "92", "93", "94", "95"}
# Villes à arrondissements : un code postal d'arrondissement vise l'arrondissement, pas la ville
VILLES_A_ARRONDISSEMENTS = {"75056", "13055", "69123"}


def nom_normalise(nom: str) -> str:
    """« Boulogne-Billancourt » -> « boulogne billancourt » ; « L'Haÿ-les-Roses » -> « l hay les roses »."""
    import re
    import unicodedata
    t = unicodedata.normalize("NFKD", nom or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def _json(chemin: str | None, url: str) -> list[dict]:
    if chemin:
        return json.loads(Path(chemin).read_text(encoding="utf-8"))
    r = requests.get(url, timeout=120, headers=ENTETES)
    r.raise_for_status()
    return r.json()


def _centre(x: dict) -> tuple[float, float] | None:
    try:
        lon, lat = (x.get("centre") or {})["coordinates"]
        return round(float(lat), 4), round(float(lon), 4)
    except (KeyError, TypeError, ValueError):
        return None


def _csv(chemin: str | None, url: str) -> str:
    if chemin:
        return Path(chemin).read_text(encoding="utf-8")
    r = requests.get(url, timeout=120, headers=ENTETES)
    r.raise_for_status()
    return r.content.decode("utf-8")


def anciens_noms(mouvements: str, actuelles: set[str]) -> dict[str, set[str]]:
    """{nom normalisé d'avant: {codes des communes actuelles}} des événements
    depuis MOUVEMENTS_DEPUIS (fusion, changement de nom, rétablissement...)."""
    suivant = defaultdict(set)   # code d'avant -> codes de commune d'après
    noms = defaultdict(set)      # nom d'avant -> codes d'avant
    for x in csv.DictReader(io.StringIO(mouvements)):
        if x["DATE_EFF"] < MOUVEMENTS_DEPUIS or x["TYPECOM_AV"] not in ("COM", "COMD", "COMA"):
            continue
        noms[nom_normalise(x["LIBELLE_AV"])].add(x["COM_AV"])
        if x["TYPECOM_AP"] == "COM":
            suivant[x["COM_AV"]].add(x["COM_AP"])

    def actuelles_de(code, vus=()):
        if code in actuelles:
            return {code}
        return set().union(*(actuelles_de(c, (*vus, code)) for c in suivant[code] - {code, *vus})) if suivant[code] else set()
    out = {}
    for nom, codes in noms.items():
        trouves = set().union(*(actuelles_de(c) for c in codes))
        if trouves:
            out[nom] = trouves
    return out


def construire(communes: list[dict], arrondissements: list[dict], departements: list[dict],
               mouvements: str = "") -> dict:
    """Table de shared/geo.py ; lève ValueError si une commune n'a ni centre ni département."""
    centres, postaux, noms_idf, sans = {}, defaultdict(set), defaultdict(list), []
    for x in communes + arrondissements:
        c, dep = _centre(x), x.get("codeDepartement") or ""
        if c is None or not dep:
            sans.append(x.get("code"))
            continue
        centres[x["code"]] = [c[0], c[1], dep]
        for cp in x.get("codesPostaux") or []:
            postaux[cp].add(x["code"])
    if sans:
        raise ValueError(f"{len(sans)} commune(s) sans centre ou sans département : {sans[:10]}")
    for x in communes:
        if x["codeDepartement"] in DEPTS_IDF:
            noms_idf[nom_normalise(x["nom"])].append(x["code"])
    actuels = set(noms_idf)
    alias = 0
    for nom, codes in anciens_noms(mouvements, {x["code"] for x in communes}).items() if mouvements else ():
        codes = sorted(c for c in codes if c[:2] in DEPTS_IDF)
        if codes and nom not in actuels:
            noms_idf[nom] = codes
            alias += 1
    for x in arrondissements:
        if x["code"].startswith("751"):
            n = int(x["code"][3:])
            noms_idf[f"paris {n}{'er' if n == 1 else 'e'}"].append(x["code"])
    codes_arr = {x["code"] for x in arrondissements}
    for codes in postaux.values():
        if codes & codes_arr:          # « 75010 » : le 10e arrondissement, pas le centre de Paris
            codes -= VILLES_A_ARRONDISSEMENTS
    par_dep = defaultdict(list)
    for x in communes:
        par_dep[x["codeDepartement"]].append(centres[x["code"]][:2])
    return {
        "construit_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": ["API Découpage administratif (geo.api.gouv.fr, Etalab, d'après le Code officiel "
                    "géographique de l'INSEE), Licence Ouverte 2.0",
                    "Code officiel géographique 2026, événements survenus aux communes (INSEE), Licence Ouverte 2.0"],
        "communes": dict(sorted(centres.items())),
        "codes_postaux": {cp: sorted(codes) for cp, codes in sorted(postaux.items())},
        "departements": {dep: [round(sum(p[0] for p in pts) / len(pts), 4), round(sum(p[1] for p in pts) / len(pts), 4)]
                         for dep, pts in sorted(par_dep.items())},
        "noms_idf": {nom: sorted(codes) for nom, codes in sorted(noms_idf.items())},
        "noms_departements": {nom_normalise(d["nom"]): d["code"] for d in departements},
        "anciens_noms_idf": alias,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--communes", help="réponse JSON déjà téléchargée de " + URL_COMMUNES)
    ap.add_argument("--arrondissements", help="réponse JSON déjà téléchargée de " + URL_ARRONDISSEMENTS)
    ap.add_argument("--departements", help="réponse JSON déjà téléchargée de " + URL_DEPARTEMENTS)
    ap.add_argument("--mouvements", help="v_mvt_commune déjà téléchargé de " + URL_MOUVEMENTS)
    ap.add_argument("--sortie", default=str(SORTIE))
    args = ap.parse_args(argv)
    table = construire(_json(args.communes, URL_COMMUNES), _json(args.arrondissements, URL_ARRONDISSEMENTS),
                       _json(args.departements, URL_DEPARTEMENTS), _csv(args.mouvements, URL_MOUVEMENTS))
    sortie = Path(args.sortie)
    sortie.write_bytes(gzip.compress(json.dumps(table, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0))
    idf = sum(1 for v in table["communes"].values() if v[2] in DEPTS_IDF)
    print(f"{len(table['communes'])} communes et arrondissements (dont {idf} en Île-de-France), "
          f"{len(table['codes_postaux'])} codes postaux, {len(table['departements'])} départements, "
          f"{sum(len(v) > 1 for v in table['noms_idf'].values())} noms portés par plusieurs communes d'Île-de-France, "
          f"{table['anciens_noms_idf']} anciens noms d'Île-de-France "
          f"-> {sortie} ({sortie.stat().st_size // 1024} Ko)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
