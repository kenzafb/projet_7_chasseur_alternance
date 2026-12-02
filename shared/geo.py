"""
shared/geo.py
=============
Distances des offres et des entreprises aux points de départ du profil
(domicile, école), à vol d'oiseau (D220). Sans réseau : la table des
communes est versionnée (shared/referentiels/communes.json.gz, construite
par scripts/construire_communes.py, sources sous Licence Ouverte 2.0).

Un lieu est {"latitude", "longitude", "precision"} :
  - « exact » : coordonnées données par la source (offre France Travail,
    La Bonne Alternance) ;
  - « commune » : centre de la commune (code INSEE, ou code postal d'une
    seule commune) ;
  - « approx » : centre du département, ou d'une des communes d'un code
    postal partagé ; la distance est affichée « ≈ ».
Aucune règle d'éligibilité ne dépend de ce module.
"""

import gzip
import json
import math
import re
from functools import lru_cache
from pathlib import Path

FICHIER = Path(__file__).resolve().parent / "referentiels" / "communes.json.gz"
RAYON_TERRE_KM = 6371.0
EXACT, COMMUNE, APPROX = "exact", "commune", "approx"
PRECISIONS = (EXACT, COMMUNE, APPROX)
# Rayon proposé dans le profil, en km (filtre « Moins de N km »)
RAYONS_KM = (5, 10, 15, 20, 30, 50)


@lru_cache(maxsize=1)
def table() -> dict:
    return json.loads(gzip.decompress(FICHIER.read_bytes()))


def _lieu(lat, lon, precision: str) -> dict | None:
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None
    return {"latitude": round(lat, 5), "longitude": round(lon, 5), "precision": precision}


def lieu_exact(lat, lon) -> dict | None:
    return _lieu(lat, lon, EXACT)


def centre_commune(code_insee) -> dict | None:
    c = table()["communes"].get(str(code_insee or "").strip().upper())
    return _lieu(c[0], c[1], COMMUNE) if c else None


def centre_departement(dep) -> dict | None:
    dep = str(dep or "").strip().upper()
    c = table()["departements"].get(dep) or table()["departements"].get(dep.zfill(2))
    return _lieu(c[0], c[1], APPROX) if c else None


def centre_code_postal(cp) -> dict | None:
    """Commune du code postal ; partagé entre plusieurs communes : la
    première, en « approx » ; inconnu : le département."""
    cp = re.sub(r"\D", "", str(cp or ""))
    if len(cp) != 5:
        return None
    codes = table()["codes_postaux"].get(cp) or []
    if len(codes) == 1:
        return centre_commune(codes[0])
    if codes:
        c = table()["communes"][codes[0]]
        return _lieu(c[0], c[1], APPROX)
    return centre_departement(cp[:3] if cp.startswith("97") else cp[:2])


def departement_du_libelle(libelle: str) -> str:
    """« 92 - Nanterre » -> « 92 » ; « 2A - Ajaccio » -> « 2A » ; sinon ""."""
    m = re.match(r"\s*(\d{2,3}|2[AB])\s*-", libelle or "", re.I)
    return m.group(1).upper() if m else ""


def lieu_offre_france_travail(offre: dict) -> dict | None:
    """lieuTravail de l'API : latitude et longitude, sinon commune, code
    postal, puis département du libellé."""
    lt = offre.get("lieuTravail") or {}
    return (lieu_exact(lt.get("latitude"), lt.get("longitude"))
            or centre_commune(lt.get("commune"))
            or centre_code_postal(lt.get("codePostal"))
            or centre_departement(departement_du_libelle(lt.get("libelle") or "")))


def lieu_geopoint(coordinates) -> dict | None:
    """workplace.location.geopoint.coordinates de LBA : [longitude, latitude]."""
    if isinstance(coordinates, (list, tuple)) and len(coordinates) == 2:
        return lieu_exact(coordinates[1], coordinates[0])
    return None


def lieu_depuis_texte(texte: str) -> dict | None:
    """Lieu affiché d'une offre déjà en base (avant D220) : code postal
    écrit dans l'adresse (« 99 RUE X 75004 PARIS »), sinon département du
    libellé France Travail (« 92 - Nanterre »)."""
    m = re.search(r"\b(\d{5})\b", texte or "")
    return (centre_code_postal(m.group(1)) if m else None) or centre_departement(departement_du_libelle(texte))


def lieu_enregistre(d: dict) -> dict | None:
    """Lieu d'une offre en base : ses coordonnées, sinon d'après son lieu affiché."""
    if d.get("latitude") is not None and d.get("longitude") is not None:
        return _lieu(d["latitude"], d["longitude"], d.get("precision_lieu") or EXACT)
    return lieu_depuis_texte(d.get("lieu") or "")


def colonnes(lieu: dict | None) -> dict:
    """Colonnes latitude, longitude, precision_lieu d'une offre."""
    if not lieu:
        return {"latitude": None, "longitude": None, "precision_lieu": ""}
    return {"latitude": lieu["latitude"], "longitude": lieu["longitude"], "precision_lieu": lieu["precision"]}


def lieu_entreprise(code_commune="", code_postal="", departement="") -> dict | None:
    return centre_commune(code_commune) or centre_code_postal(code_postal) or centre_departement(departement)


def haversine_km(a: dict, b: dict) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a["latitude"], a["longitude"], b["latitude"], b["longitude"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * RAYON_TERRE_KM * math.asin(min(1.0, math.sqrt(h)))


def texte_distance(km: float, approx: bool) -> str:
    """« 6 km », « ≈ 12 km », « moins de 1 km »."""
    if km < 1:
        return "≈ 1 km" if approx else "moins de 1 km"
    return f"{'≈ ' if approx else ''}{round(km)} km"


LIBELLES_POINTS = {"domicile": "de chez toi", "ecole": "de ton école"}


def distances(lieu: dict | None, points: dict) -> dict | None:
    """Distance d'un lieu au plus proche des points de départ ({"domicile":
    lieu, "ecole": lieu}) : {"km", "approx", "texte", "depuis", "detail"}
    (detail : chaque point), ou None sans lieu ou sans point."""
    if not lieu:
        return None
    detail = []
    for nom in ("domicile", "ecole"):
        p = points.get(nom)
        if p and p.get("latitude") is not None:
            km = haversine_km(lieu, p)
            approx = lieu.get("precision") == APPROX
            detail.append({"depuis": nom, "km": round(km, 1), "approx": approx,
                           "texte": f"{texte_distance(km, approx)} {LIBELLES_POINTS[nom]}"})
    if not detail:
        return None
    proche = min(detail, key=lambda d: d["km"])
    return {"km": proche["km"], "approx": proche["approx"], "texte": texte_distance(proche["km"], proche["approx"]),
            "depuis": proche["depuis"], "detail": detail}


def points_du_profil(profil: dict) -> dict:
    """Points de départ géocodés du profil (recherche.points_depart)."""
    pts = ((profil or {}).get("recherche") or {}).get("points_depart") or {}
    return {k: v for k, v in pts.items() if k in LIBELLES_POINTS and isinstance(v, dict)
            and v.get("latitude") is not None}


def rayon_du_profil(profil: dict) -> int | None:
    r = ((profil or {}).get("recherche") or {}).get("rayon_km")
    return r if r in RAYONS_KM else None


# ─── Lieu écrit en toutes lettres (Jooble, logiciels de recrutement : D223, D224) ──
def nom_normalise(nom: str) -> str:
    """« Boulogne-Billancourt » -> « boulogne billancourt » (même règle que scripts/construire_communes.py)."""
    import unicodedata
    t = unicodedata.normalize("NFKD", nom or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


REGION_IDF = {"ile de france", "idf", "region parisienne", "paris region", "greater paris", "grand paris"}
PAYS = {"france", "fr"}


def situer_texte(texte: str) -> dict | None:
    """Lieu écrit (« Nanterre (92) », « Paris 10e », « Levallois-Perret,
    Île-de-France, France », « Hauts-de-Seine ») : {"departement",
    "commune" (code INSEE ou ""), "nom", "lieu" (coordonnées)} ; région
    Île-de-France seule : departement "IDF" ; illisible : None. Seules les
    communes d'Île-de-France sont reconnues par leur nom, anciens noms
    compris (« Pierrefitte-sur-Seine » : Saint-Denis, D245) ; un numéro de
    département entre parenthèses l'emporte et départage les homonymes ;
    nom porté par plusieurs communes sans département écrit : departement
    "IDF", sans centre."""
    if not texte:
        return None
    m = re.search(r"\((\d{2,3}|2[AB])\)", texte)
    dep_ecrit = m.group(1) if m else ""
    morceaux = [nom_normalise(x) for x in re.split(r"[,;/|•·]| - ", re.sub(r"\([^)]*\)", " ", texte))]
    noms_idf, noms_deps = table()["noms_idf"], table()["noms_departements"]
    for nom in [x for x in morceaux if x and x not in PAYS]:
        nom = re.sub(r"\b(\d{1,2}) ?(e|eme|er|ème)\b", r"\1e", nom.removesuffix(" arrondissement"))
        nom = nom.replace("paris 1e", "paris 1er")
        # Homonymes (Blandy 77 et 91...) : départagés par le département écrit ; sinon Île-de-France
        # sans commune ni centre, jamais une commune choisie au hasard (D245)
        codes = [c for c in noms_idf.get(nom) or []
                 if not dep_ecrit or table()["communes"].get(c, [0, 0, ""])[2] == dep_ecrit]
        if len(codes) > 1:
            return {"departement": "IDF", "commune": "", "nom": nom, "lieu": None}
        if codes:
            code = codes[0]
            lieu = centre_commune(code)
            if code == "75056":          # Paris sans arrondissement : centre de Paris, « ≈ »
                lieu = {**lieu, "precision": APPROX}
            return {"departement": table()["communes"][code][2], "commune": code, "nom": nom, "lieu": lieu}
        if nom in noms_deps:
            dep = noms_deps[nom]
            return {"departement": dep, "commune": "", "nom": nom, "lieu": centre_departement(dep)}
        if nom in REGION_IDF:
            return {"departement": "IDF", "commune": "", "nom": nom, "lieu": None}
    if dep_ecrit:
        return {"departement": dep_ecrit, "commune": "", "nom": "", "lieu": centre_departement(dep_ecrit)}
    return None
