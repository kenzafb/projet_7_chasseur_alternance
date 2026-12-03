"""
scripts/mesurer_trajets.py
==========================
Mesure en LECTURE SEULE des temps de trajet PRIM (D256) : quelques offres
éligibles et entreprises de la base, depuis le domicile du profil, arrivée
à 9 h un mardi ordinaire. Rien n'est écrit : ni cache, ni compteur de
quota, ni base (ouverte en mode=ro). Le jeton n'est jamais affiché, ni
l'adresse du domicile.

    CHASSEUR_ENV_FILE=.env venv/bin/python scripts/mesurer_trajets.py --utilisateur 1 [--modes alternance,stage] [--nombre 10]
"""

import argparse
import os
import statistics
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
NOMBRE_MAX = 30


def main(argv=None, sortie=print) -> int:
    analyse = argparse.ArgumentParser(description="Temps de trajet PRIM, lecture seule")
    analyse.add_argument("--utilisateur", type=int, required=True)
    analyse.add_argument("--modes", default="alternance,stage,job")
    analyse.add_argument("--nombre", type=int, default=10)
    analyse.add_argument("--base", default=str(RACINE / "data" / "chasseur_v2.db"))
    args = analyse.parse_args(argv)
    if not os.environ.get("DATABASE_URL"):
        os.environ["DATABASE_URL"] = f"sqlite:///file:{Path(args.base).resolve()}?mode=ro&uri=true"
    from database.connexion import SessionLocal
    from database.entreprises_db import lieu_de_l_entreprise
    from database.models import Candidature, Entreprise, EntrepriseMode
    from database.profil_db import lire_profil
    from shared import trajets
    from shared.geo import APPROX, haversine_km, lieu_enregistre, points_du_profil

    if not trajets.actif():
        sortie("Jeton PRIM absent (PRIM_API_KEY) : rien à mesurer.")
        return 1
    modes = [m for m in args.modes.split(",") if m]
    domicile = next((points_du_profil(lire_profil(args.utilisateur, mode=m)).get("domicile") for m in modes
                     if points_du_profil(lire_profil(args.utilisateur, mode=m)).get("domicile")), None)
    if not domicile:
        sortie("Pas d'adresse de domicile dans le profil.")
        return 1
    cibles = []
    with SessionLocal() as db:
        for o in (db.query(Candidature).filter(Candidature.user_id == args.utilisateur, Candidature.mode.in_(modes),
                                               Candidature.eligible.is_(True), Candidature.statut != "archive")
                  .order_by(Candidature.date_trouvee.desc())):
            lieu = lieu_enregistre({"latitude": o.latitude, "longitude": o.longitude,
                                    "precision_lieu": o.precision_lieu, "lieu": o.lieu})
            cibles.append((f"offre « {(o.titre or '')[:40]} » ({(o.entreprise or '')[:30]})", lieu))
        for e, m in (db.query(Entreprise, EntrepriseMode).join(EntrepriseMode, EntrepriseMode.entreprise_id == Entreprise.id)
                     .filter(Entreprise.user_id == args.utilisateur, EntrepriseMode.mode.in_(modes))
                     .order_by(EntrepriseMode.mail_envoye, EntrepriseMode.id)):
            cibles.append((f"entreprise {(e.nom_commercial or '')[:40]} ({m.mode})", lieu_de_l_entreprise(e)))
    vus, choisies = set(), []
    for nom, lieu in cibles:
        c = trajets.cle(lieu)
        if c and c not in vus and lieu.get("precision") != APPROX:
            vus.add(c)
            choisies.append((nom, lieu))
    # Moitié offres, moitié entreprises quand les deux existent
    n = max(1, min(args.nombre, NOMBRE_MAX))
    offres = [x for x in choisies if x[0].startswith("offre")]
    entreprises = [x for x in choisies if not x[0].startswith("offre")]
    choisies = (offres[: n // 2] + entreprises)[:n] if offres else entreprises[:n]
    calc = trajets.Calculateur(args.utilisateur, domicile, compter=False)
    sortie(f"Mardi de référence : {calc.jour:%d/%m/%Y}, arrivée à 9 h ; {len(choisies)} trajets demandés.")
    minutes = []
    for nom, lieu in choisies:
        r = calc.calculer(lieu, ecrire=False)
        km = haversine_km(domicile, lieu)
        precision = "adresse" if lieu.get("precision") == "exact" else "centre de la commune"
        if calc.arret:
            sortie(f"Arrêt : {calc.arret}.")
            break
        if r is None:
            sortie(f"- {nom} : échec de l'appel ({km:.0f} km, {precision})")
            continue
        r["approx"] = lieu.get("precision") != "exact"
        if r["minutes"] is not None:
            minutes.append(r["minutes"])
        sortie(f"- {nom} : {trajets.texte(r)} ({km:.0f} km à vol d'oiseau, {precision})")
    if minutes:
        sortie(f"Durées : médiane {statistics.median(minutes):.0f} min, de {min(minutes)} à {max(minutes)} min "
               f"({len(minutes)} trajets). Appels : {calc.appels}, en échec : {calc.echecs}.")
    sortie("Lecture seule : rien n'est écrit (ni cache, ni quota, ni base).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
