"""
scripts/anciens_noms.py
=======================
Anciens noms des entreprises déjà en base (D285). Pour chaque entreprise
dont le nom d'établissement diffère de la raison sociale actuelle (hors
ponctuation), l'historique Sirene du SIREN (une requête, seul le SIREN est
envoyé) dit si ce nom est une ancienne raison sociale. Affiche les noms qui
changent et ceux qui restent, avec la raison. Lecture seule par défaut.

À lancer par l'humain (clé INSEE_API_KEY du .env) :

    venv/bin/python scripts/anciens_noms.py --contactees    # contactées ou prêtes seulement
    venv/bin/python scripts/anciens_noms.py                 # toute la base
    venv/bin/python scripts/anciens_noms.py --contactees --appliquer   # après validation et sauvegarde

--contactees (D288) : les seules entreprises déjà contactées (un envoi,
tous modes) ou prêtes à envoyer (liste « Prêtes à envoyer » de chaque mode,
lue dans la base de l'application) ; avec --base, les contactées seulement.
Rythme : une requête toutes les 2 s (limite Sirene de 30 par minute), une
nouvelle tentative après un refus pour quota ; la durée est annoncée avant.

--appliquer : sauvegarde de la base d'abord, puis extra.anciens_noms écrit
en une transaction à la fin (liste vide si aucun : pas redemandé). Seul
l'affichage en dépend ; le nom en base (nom_commercial) ne change pas.
--base : autre base, en lecture seule (une copie, par exemple).
Codes de sortie : 0 fait, 1 erreur (clé absente, API injoignable).
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.append(str(Path(__file__).resolve().parent))


def raison(entreprise: dict, anciens: list[str]) -> tuple[str, str]:
    """(nom montré, pourquoi) avec ces anciens noms."""
    from spontanees.noms_entreprise import abreviation, noms_montres
    etablissement = entreprise["nom_commercial"]
    actuelle = entreprise["extra"].get("denomination") or entreprise["extra"].get("nom") or ""
    nom, ancien = noms_montres({**entreprise, "extra": {**entreprise["extra"], "anciens_noms": anciens}})
    if ancien:
        return nom, "ancienne raison sociale du SIREN"
    if abreviation(actuelle, etablissement):
        return nom, "la raison sociale abrège ce nom"
    return nom, "pas un ancien nom du SIREN (enseigne, marque ou filiale)"


def contactees(db) -> set[int]:
    """Entreprises qui ont au moins un envoi (tous modes, archive comprise)."""
    from database.models import Envoi
    return {i for (i,) in db.query(Envoi.entreprise_id).distinct() if i}


def pretes(utilisateurs) -> set[int]:
    """Entreprises de la liste « Prêtes à envoyer » de chaque mode (lecture)."""
    from shared.modes import MODES
    from spontanees.envoi import pretes as liste
    return {e["id"] for u in utilisateurs for m in MODES for e in liste(u, m)}


def duree(n: int) -> str:
    from spontanees import parametres_sirene as P
    minutes = round(n * P.PAUSE_UNE_A_UNE_S / 60)
    return "moins d'une minute" if minutes < 1 else f"{minutes} min"


def main(argv=None) -> int:
    analyse = argparse.ArgumentParser(description="Anciens noms d'après Sirene (lecture seule par défaut)")
    analyse.add_argument("--utilisateur", type=int, help="un seul compte (tous par défaut)")
    analyse.add_argument("--base", help="URL SQLite lue en lecture seule (défaut : DATABASE_URL)")
    analyse.add_argument("--appliquer", action="store_true", help="écrire (après validation, base sauvegardée)")
    analyse.add_argument("--contactees", action="store_true",
                         help="seulement les entreprises contactées ou prêtes à envoyer")
    args = analyse.parse_args(argv)
    if args.appliquer and args.base:
        analyse.error("--appliquer écrit dans la base de l'application : pas avec --base")

    from audit_commun import session_lecture
    from database.models import Entreprise
    from spontanees import parametres_sirene as P
    from spontanees.noms_entreprise import a_verifier, anciens_noms_sirene
    from spontanees.recuperation import _cle
    cle = _cle()
    if not cle:
        print("INSEE_API_KEY absente du .env : rien à demander.")
        return 1

    with session_lecture(args.base) as db:
        q = db.query(Entreprise)
        if args.utilisateur:
            q = q.filter(Entreprise.user_id == args.utilisateur)
        entreprises = [{"id": e.id, "user_id": e.user_id, "siren": e.siren or "",
                        "nom_commercial": (e.nom_commercial or "").strip(), "extra": dict(e.extra or {})}
                       for e in q.order_by(Entreprise.id)]
        if args.contactees:
            gardees = contactees(db) | (set() if args.base else pretes({e["user_id"] for e in entreprises}))
            entreprises = [e for e in entreprises if e["id"] in gardees]
    a_lire = [e for e in entreprises if e["siren"] and a_verifier(e)]
    quoi = "contactées ou prêtes" if args.contactees else "en base"
    print(f"{len(a_lire)} entreprise(s) dont le nom d'établissement diffère de la raison sociale, "
          f"sur {len(entreprises)} {quoi} ; une requête Sirene chacune, environ "
          f"{duree(len(a_lire))} (une toutes les {P.PAUSE_UNE_A_UNE_S:g} s).")

    resultats, sans_reponse = {}, 0
    for i, e in enumerate(a_lire):
        if i:
            time.sleep(P.PAUSE_UNE_A_UNE_S)
        anciens = anciens_noms_sirene(e["siren"], cle)
        if anciens is None:
            sans_reponse += 1
            continue
        resultats[e["id"]] = anciens

    changent, restent = [], []
    for e in a_lire:
        if e["id"] not in resultats:
            continue
        nom, pourquoi = raison(e, resultats[e["id"]])
        (changent if nom != e["nom_commercial"] else restent).append((e, nom, pourquoi))
    print(f"\nNoms qui changent ({len(changent)}) :")
    for e, nom, _ in changent:
        print(f"  - {e['nom_commercial']} → {nom} (SIREN {e['siren']})")
    print(f"\nNoms gardés ({len(restent)}) :")
    for e, _, pourquoi in restent:
        actuelle = e["extra"].get("denomination") or e["extra"].get("nom")
        print(f"  - {e['nom_commercial']} (raison sociale {actuelle}) : {pourquoi}")
    if sans_reponse:
        print(f"\n{sans_reponse} SIREN sans réponse de Sirene : rien noté pour eux, relancer plus tard.")

    if not args.appliquer:
        print("\nLecture seule : --appliquer seulement après validation.")
        return 1 if sans_reponse == len(a_lire) and a_lire else 0

    from sqlalchemy.orm.attributes import flag_modified
    from database.connexion import SessionLocal
    from shared.sauvegardes import sauvegarder_base
    print(f"\nBase sauvegardée : {sauvegarder_base(etiquette='anciens_noms')}")
    with SessionLocal() as db:
        for e in db.query(Entreprise).filter(Entreprise.id.in_(list(resultats))):
            e.extra = {**(e.extra or {}), "anciens_noms": resultats[e.id]}
            flag_modified(e, "extra")
        db.commit()
    print(f"{len(resultats)} entreprise(s) notée(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
