"""
scripts/campagne.py
===================
Campagne automatique d'entreprises à contacter (D213, docs/CAMPAGNE.md) :
recherche d'emails, puis liste laissée dans « Prêtes » (validation
interface, défaut) ou envoi (auto), mode par mode. Peut tourner pendant
que l'application est ouverte. Pas de lancement automatique (D268) : le
planificateur du conteneur pourra l'appeler, désactivé par défaut.

    venv/bin/python scripts/campagne.py --utilisateur 1 --modes stage,job --cible 30

Envoi programmé (D274) : le planificateur la lance la nuit avec
--preparation (rien n'est envoyé, la liste reste dans « Prêtes »),
--cibles stage=30,job=20 (objectif de chaque mode) et --fin-recherche HH:MM
(début de la plage d'envoi).

Réglages : CAMPAGNE_* du .env. Ctrl+C ou SIGTERM : arrêt
propre, ce qui est fait est déjà en base.

Codes de sortie : 0 fait, 1 refus (réglage, utilisateur), 3 une campagne
tourne déjà.
"""

import argparse
from dataclasses import replace
import signal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database.connexion import SessionLocal
from database.models import User
from shared.erreurs import ErreurUtilisateur
from shared.modes import verifier_mode
from spontanees.campagne import Campagne, CampagneEnCours, reglages_env


def lire_cibles(texte: str, modes: list[str]) -> tuple:
    """« stage=30,job=20 » -> (("stage", 30), ("job", 20)) ; ErreurUtilisateur sinon."""
    cibles = []
    for morceau in filter(None, (m.strip() for m in (texte or "").split(","))):
        mode, _, nombre = morceau.partition("=")
        mode = mode.strip()
        if mode not in modes or not nombre.strip().isdigit() or int(nombre) < 1:
            raise ErreurUtilisateur(f"--cibles : « {morceau} » ; attendu mode=nombre, mode parmi {','.join(modes)}.")
        cibles.append((mode, int(nombre)))
    return tuple(cibles)


def preparer(args) -> Campagne:
    """Campagne prête à lancer ; ErreurUtilisateur sinon."""
    modes = list(dict.fromkeys(m.strip() for m in args.modes.split(",") if m.strip()))
    if not modes:
        raise ErreurUtilisateur("Aucun mode : --modes stage,job")
    for mode in modes:
        verifier_mode(mode)
    reglages = reglages_env(args.cible)
    changes = {"cibles": lire_cibles(getattr(args, "cibles", ""), modes)}
    if getattr(args, "preparation", False):
        changes["validation"] = "interface"     # préparation seule : rien n'est envoyé
    if getattr(args, "fin_recherche", ""):
        changes["heure_fin_recherche"] = args.fin_recherche
    reglages = replace(reglages, **changes).verifier()
    db = SessionLocal()
    try:
        if db.get(User, args.utilisateur) is None:
            raise ErreurUtilisateur(f"Utilisateur {args.utilisateur} inconnu.")
    finally:
        db.close()
    return Campagne(args.utilisateur, modes, reglages)


def main(argv=None) -> int:
    analyse = argparse.ArgumentParser(description="Campagne automatique d'entreprises à contacter")
    analyse.add_argument("--utilisateur", type=int, required=True)
    analyse.add_argument("--modes", default="stage,job", help="dans l'ordre, séparés par des virgules")
    analyse.add_argument("--cible", type=int, default=30, help="entreprises prêtes par mode")
    analyse.add_argument("--cibles", default="", help="objectif propre à un mode : stage=30,job=20")
    analyse.add_argument("--fin-recherche", default="", help="HH:MM : fin de toute recherche (sinon le .env)")
    analyse.add_argument("--preparation", action="store_true", help="préparation seule : rien n'est envoyé")
    args = analyse.parse_args(argv)
    try:
        campagne = preparer(args)
    except ErreurUtilisateur as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1

    def arreter(*_):
        campagne.arret = True
    signal.signal(signal.SIGTERM, arreter)
    signal.signal(signal.SIGINT, arreter)
    try:
        campagne.executer()
    except CampagneEnCours as e:
        print(f"❌ {e}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
