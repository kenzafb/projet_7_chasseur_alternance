"""
scripts/construire_communes.py
==============================
Construit shared/referentiels/communes.json.gz, la table lue par
shared/geo.py pour les distances (D220) : centre de chaque commune et
arrondissement municipal, communes de chaque code postal, centre de chaque
département. Lancé à la main, jamais par l'application ; réseau.

Sources, toutes sous Licence Ouverte / Open Licence 2.0 (Etalab) :
  - centres des communes : « Communes et villes de France » (Ville de rêve,
    data.gouv.fr), colonnes code_insee, dep_code, latitude_centre,
    longitude_centre (centroïde du territoire communal) ;
  - codes postaux : « Base officielle des codes postaux » (La Poste,
    data.gouv.fr), colonnes Code_commune_INSEE et Code_postal ;
  - arrondissements municipaux de Paris, Lyon et Marseille (absents du
    premier fichier) : centre donné par l'API Adresse (Base Adresse
    Nationale), une requête par arrondissement (45).
Centre d'un département : moyenne des centres de ses communes. Noms des
communes d'Île-de-France et des départements (normalisés : minuscules, sans
accents ni tirets), pour situer le lieu écrit des offres Jooble et des
logiciels de recrutement (D223, D224).

    venv/bin/python scripts/construire_communes.py
    venv/bin/python scripts/construire_communes.py --communes communes.csv --codes-postaux cp.csv
"""

import argparse
import csv
import gzip
import io
import json
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import requests

RACINE = Path(__file__).resolve().parent.parent
SORTIE = RACINE / "shared" / "referentiels" / "communes.json.gz"

URL_COMMUNES = "https://www.data.gouv.fr/api/1/datasets/r/c63fd0b1-7987-46f6-b779-8b3ed889090c"
URL_CODES_POSTAUX = "https://www.data.gouv.fr/api/1/datasets/r/008a2dda-2c60-4b63-b910-998f6f818089"
URL_ADRESSE = "https://api-adresse.data.gouv.fr/search/"
# Arrondissements municipaux : Paris 75101-75120, Marseille 13201-13216, Lyon 69381-69389
ARRONDISSEMENTS = ([f"751{n:02d}" for n in range(1, 21)] + [f"132{n:02d}" for n in range(1, 17)]
                   + [f"6938{n}" for n in range(1, 10)])
VILLES_ARRONDISSEMENTS = {"75": "Paris", "13": "Marseille", "69": "Lyon"}


def _texte(chemin: str | None, url: str, encodage: str) -> str:
    if chemin:
        return Path(chemin).read_bytes().decode(encodage)
    r = requests.get(url, timeout=120)
    r.raise_for_status()
    return r.content.decode(encodage)


DEPTS_IDF = {"75", "77", "78", "91", "92", "93", "94", "95"}


def nom_normalise(nom: str) -> str:
    """« Boulogne-Billancourt » -> « boulogne billancourt » ; « L'Haÿ-les-Roses » -> « l hay les roses »."""
    import re
    import unicodedata
    t = unicodedata.normalize("NFKD", nom or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def noms(texte: str) -> tuple[dict, dict]:
    """({nom normalisé: code INSEE} des communes d'Île-de-France, {nom normalisé: département})."""
    communes, departements = {}, {}
    for ligne in csv.DictReader(io.StringIO(texte)):
        departements[nom_normalise(ligne["dep_nom"])] = ligne["dep_code"]
        if ligne["dep_code"] in DEPTS_IDF and ligne.get("typecom") == "COM":
            communes.setdefault(nom_normalise(ligne["nom_standard"]), ligne["code_insee"])
    return communes, departements


def centres_des_communes(texte: str) -> dict[str, tuple[float, float, str]]:
    """{code INSEE: (latitude, longitude, département)} des communes qui ont un centre."""
    out = {}
    for ligne in csv.DictReader(io.StringIO(texte)):
        try:
            lat, lon = float(ligne["latitude_centre"]), float(ligne["longitude_centre"])
        except (KeyError, ValueError):
            continue
        out[ligne["code_insee"]] = (round(lat, 4), round(lon, 4), ligne["dep_code"])
    return out


def codes_postaux(texte: str) -> dict[str, set[str]]:
    """{code postal: {codes INSEE}} de la base de La Poste (séparateur « ; »)."""
    lignes = texte.splitlines()
    out = defaultdict(set)
    for ligne in csv.reader(lignes[1:], delimiter=";"):
        if len(ligne) >= 3 and ligne[0].strip() and ligne[2].strip():
            out[ligne[2].strip()].add(ligne[0].strip())
    return out


def centre_arrondissement(code: str) -> tuple[float, float] | None:
    ville = VILLES_ARRONDISSEMENTS[code[:2]]
    r = requests.get(URL_ADRESSE, params={"q": ville, "type": "municipality", "citycode": code, "limit": 1},
                     timeout=20)
    r.raise_for_status()
    for f in r.json().get("features") or []:
        if (f.get("properties") or {}).get("citycode") == code:
            lon, lat = f["geometry"]["coordinates"]
            return round(lat, 4), round(lon, 4)
    return None


def construire(communes: dict, cp: dict, arrondissements: dict, noms_idf=None, noms_deps=None) -> dict:
    centres = {code: [lat, lon, dep] for code, (lat, lon, dep) in communes.items()}
    for code, (lat, lon) in arrondissements.items():
        centres[code] = [lat, lon, code[:2]]
    par_dep = defaultdict(list)
    for code, (lat, lon, dep) in communes.items():
        par_dep[dep].append((lat, lon))
    departements = {dep: [round(sum(p[0] for p in pts) / len(pts), 4), round(sum(p[1] for p in pts) / len(pts), 4)]
                    for dep, pts in sorted(par_dep.items())}
    postaux = {c: sorted(codes & centres.keys()) for c, codes in sorted(cp.items()) if codes & centres.keys()}
    return {
        "construit_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": ["Communes et villes de France (Ville de rêve, data.gouv.fr), Licence Ouverte 2.0",
                    "Base officielle des codes postaux (La Poste, data.gouv.fr), Licence Ouverte 2.0",
                    "API Adresse, Base Adresse Nationale (arrondissements municipaux), Licence Ouverte 2.0"],
        "communes": centres,
        "codes_postaux": postaux,
        "departements": departements,
        "noms_idf": {**(noms_idf or {}),
                     **{f"paris {int(c[3:])}{'er' if c == '75101' else 'e'}": c for c in arrondissements if c.startswith("751")}},
        "noms_departements": noms_deps or {},
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--communes", help="CSV des communes déjà téléchargé")
    ap.add_argument("--codes-postaux", help="CSV de La Poste déjà téléchargé")
    ap.add_argument("--arrondissements-de-la-table", action="store_true",
                    help="centres des arrondissements repris de la table actuelle, sans l'API Adresse")
    args = ap.parse_args(argv)
    texte_communes = _texte(args.communes, URL_COMMUNES, "utf-8")
    communes = centres_des_communes(texte_communes)
    noms_idf, noms_deps = noms(texte_communes)
    cp = codes_postaux(_texte(args.codes_postaux, URL_CODES_POSTAUX, "latin-1"))
    arrondissements = {}
    if args.arrondissements_de_la_table:
        # Centres des arrondissements repris de la table déjà construite (sans réseau)
        ancienne = json.loads(gzip.decompress(SORTIE.read_bytes()))["communes"]
        arrondissements = {c: tuple(ancienne[c][:2]) for c in ARRONDISSEMENTS}
    for code in [] if arrondissements else ARRONDISSEMENTS:
        if (c := centre_arrondissement(code)) is None:
            print(f"Arrondissement {code} introuvable dans l'API Adresse", file=sys.stderr)
            return 1
        arrondissements[code] = c
        time.sleep(0.2)
    table = construire(communes, cp, arrondissements, noms_idf, noms_deps)
    SORTIE.write_bytes(gzip.compress(json.dumps(table, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0))
    print(f"{len(table['communes'])} communes et arrondissements, {len(table['codes_postaux'])} codes postaux, "
          f"{len(table['departements'])} départements -> {SORTIE.relative_to(RACINE)} "
          f"({SORTIE.stat().st_size // 1024} Ko)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
