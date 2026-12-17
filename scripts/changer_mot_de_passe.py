"""
scripts/changer_mot_de_passe.py
===============================
Mot de passe oublié de l'administratrice (ou de quelqu'un qui le demande) :
le nouveau mot de passe est choisi au clavier, pas tiré au hasard comme par
scripts/reinitialiser_mot_de_passe.py (D123).

    venv/bin/python scripts/changer_mot_de_passe.py prenom@exemple.fr

Le mot de passe est demandé deux fois, sans écho (getpass) : jamais en
argument, donc jamais dans l'historique du shell ni dans la liste des
processus. Mêmes règles qu'à l'inscription (12 caractères au moins, pas un
mot de passe courant), même hachage que l'application.

Avant d'écrire : sauvegarde de la base (API de sauvegarde de SQLite) dans
~/sauvegardes_chasseur, ou --dossier-sauvegarde (conteneur : un dossier de
l'hôte monté, docs/HEBERGEMENT.md). Ensuite : mot de passe changé, drapeau
« temporaire » retiré, toutes les sessions ouvertes fermées (D122).

Le compteur d'échecs de connexion (D134) est dans la mémoire de
l'application : un script à part ne peut pas l'atteindre. Relancer
l'application le remet à zéro (sinon, il se vide seul en 15 minutes).

Codes de sortie : 0 fait, 1 compte introuvable, mots de passe différents
ou refusés, abandon.
"""

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from auth.securite import FENETRE_S, hacher_mot_de_passe, verifier_nouveau_mot_de_passe  # noqa: E402
from database.connexion import SessionLocal  # noqa: E402
from database.models import User  # noqa: E402
from shared.sauvegardes import chemin_sqlite, sauvegarder_base  # noqa: E402

ESSAIS = 3
DOSSIER_SAUVEGARDE = Path.home() / "sauvegardes_chasseur"


def demander(email: str, saisir=getpass.getpass, afficher=print) -> str | None:
    """Nouveau mot de passe saisi deux fois et accepté ; None après ESSAIS ratés."""
    for _ in range(ESSAIS):
        premier = saisir(f"Nouveau mot de passe pour {email} : ")
        if erreur := verifier_nouveau_mot_de_passe(premier):
            afficher(erreur)
            continue
        if saisir("Le même, une seconde fois : ") != premier:
            afficher("Les deux saisies diffèrent.")
            continue
        return premier
    return None


def main(argv=None, saisir=getpass.getpass, afficher=print) -> int:
    analyse = argparse.ArgumentParser(description="Changer le mot de passe d'un compte (saisi au clavier).")
    analyse.add_argument("email", help="email de connexion du compte")
    analyse.add_argument("--dossier-sauvegarde", type=Path, default=DOSSIER_SAUVEGARDE,
                         help=f"où sauvegarder la base avant d'écrire (défaut : {DOSSIER_SAUVEGARDE})")
    args = analyse.parse_args(argv)
    email = args.email.strip().lower()
    base = chemin_sqlite()
    if base is None or not base.is_file():
        # Jamais de base vide créée par erreur (mauvais DATABASE_URL ou DATA_DIR)
        afficher(f"Base introuvable ({base or 'autre que SQLite'}) : rien n'a changé.")
        return 1
    afficher(f"Base : {base}")
    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=email).first()
        if user is None:
            afficher(f"Aucun compte avec l'email {email} : rien n'a changé.")
            return 1
        try:
            mot_de_passe = demander(email, saisir, afficher)
        except (KeyboardInterrupt, EOFError):
            afficher("\nAbandon : rien n'a changé.")
            return 1
        if mot_de_passe is None:
            afficher("Abandon : rien n'a changé.")
            return 1
        args.dossier_sauvegarde.mkdir(mode=0o700, parents=True, exist_ok=True)
        sauvegarde = sauvegarder_base(dossier=args.dossier_sauvegarde, etiquette="mot_de_passe")
        afficher(f"Base sauvegardée : {sauvegarde}")
        user.mot_de_passe_hash = hacher_mot_de_passe(mot_de_passe)
        user.mot_de_passe_temporaire = False
        db.commit()
    finally:
        db.close()
    afficher(f"Mot de passe de {email} changé ; ses sessions ouvertes sont fermées.")
    afficher(f"Si la connexion dit « Trop d'essais » : relancer l'application (compteur en mémoire), "
             f"ou attendre {FENETRE_S // 60} min.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
