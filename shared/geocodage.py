"""
shared/geocodage.py
===================
Points de départ du profil (domicile, école) situés par l'API Adresse de
l'État, une seule fois : à l'enregistrement d'une adresse nouvelle ou
modifiée (D220). Une adresse inchangée n'est jamais redemandée ; une
adresse vidée retire son point.
"""

import requests

from shared import config
from shared.erreurs import ErreurUtilisateur
from shared.geo import LIBELLES_POINTS

DELAI_S = 10
# Score de l'API Adresse au-dessous duquel le résultat n'est pas retenu
SCORE_MINIMUM = 0.4
LONGUEUR_MAX = 200
ENTETES = {"User-Agent": "Chasseur/1.0 (outil personnel de recherche d'emploi; python-requests)"}
NOMS = {"domicile": "Ton adresse", "ecole": "L'adresse de ton école"}


def geocoder(adresse: str) -> dict:
    """{"saisie", "libelle", "latitude", "longitude", "code_commune",
    "precision": "exact"} ; ErreurUtilisateur si l'adresse n'est pas reconnue
    ou si le service ne répond pas."""
    try:
        r = requests.get(config.geocodage_url(), params={"q": adresse, "limit": 1},
                         headers=ENTETES, timeout=DELAI_S)
    except requests.RequestException:
        raise ErreurUtilisateur("Le service d'adresses ne répond pas : réessaie d'enregistrer dans un moment.") from None
    if r.status_code != 200:
        raise ErreurUtilisateur(f"Le service d'adresses a refusé la demande ({r.status_code}) : réessaie plus tard.")
    try:
        features = r.json().get("features") or []
    except ValueError:
        features = []
    for f in features:
        props = f.get("properties") or {}
        coords = (f.get("geometry") or {}).get("coordinates") or []
        if len(coords) == 2 and float(props.get("score") or 0) >= SCORE_MINIMUM:
            return {"saisie": adresse, "libelle": str(props.get("label") or "")[:200],
                    "latitude": round(float(coords[1]), 5), "longitude": round(float(coords[0]), 5),
                    "code_commune": str(props.get("citycode") or ""), "precision": "exact"}
    raise ErreurUtilisateur(f"Adresse non reconnue : « {adresse} ». Précise le numéro, la rue et la ville.")


def points_depart(ancienne: dict, nouvelle: dict) -> dict:
    """points_depart de la recherche enregistrée : repris de l'ancienne
    recherche pour une adresse inchangée, situé à nouveau sinon. Une adresse
    absente de la nouvelle recherche garde son point (formulaire partiel)."""
    anciens = (ancienne or {}).get("points_depart") or {}
    out = {}
    for nom in LIBELLES_POINTS:
        cle = f"adresse_{nom}"
        if cle not in nouvelle:
            if anciens.get(nom):
                out[nom] = anciens[nom]
            continue
        saisie = " ".join(str(nouvelle.get(cle) or "").split())[:LONGUEUR_MAX]
        if not saisie:
            continue
        if (anciens.get(nom) or {}).get("saisie") == saisie:
            out[nom] = anciens[nom]
            continue
        try:
            out[nom] = geocoder(saisie)
        except ErreurUtilisateur as e:
            raise ErreurUtilisateur(f"{NOMS[nom]} : {e}") from None
    return out
