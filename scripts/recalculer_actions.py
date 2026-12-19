"""
scripts/recalculer_actions.py
=============================
Actions « répondre » ouvertes d'une redirection, recalculées avec les règles
du jour (un lien pour postuler mal reconnu autrefois, par exemple
« offres-demploi » ou « espace candidat ») : elles deviennent « postuler »
ou « écrire à une autre adresse ». Lecture seule par défaut.
    venv/bin/python scripts/recalculer_actions.py --utilisateur 1              # ce qui changerait
    venv/bin/python scripts/recalculer_actions.py --utilisateur 1 --appliquer  # après validation
Un brouillon de réponse déjà déposé dans Gmail est signalé, jamais supprimé :
à supprimer à la main dans les Brouillons de Gmail s'il ne sert plus.
Jamais le texte ni l'objet d'un mail. Codes de sortie : 0 fait, 1 erreur.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main(argv=None) -> int:
    analyse = argparse.ArgumentParser(description="Actions « répondre » recalculées (lecture seule par défaut)")
    analyse.add_argument("--utilisateur", type=int, required=True)
    analyse.add_argument("--appliquer", action="store_true", help="écrire le nouveau type (après validation)")
    args = analyse.parse_args(argv)
    from boite.a_faire import TYPES
    from database.boite_db import recalculer_actions
    from shared.compte_envoi import _compte_complet
    from shared.erreurs import ErreurUtilisateur
    try:
        mon_adresse = (_compte_complet(args.utilisateur).get("adresse") or "").lower()
    except ErreurUtilisateur:  # pas de compte d'envoi : sans exclusion de ma propre adresse
        mon_adresse = ""
    changes = recalculer_actions(args.utilisateur, mon_adresse, appliquer=args.appliquer)
    for c in changes:
        print(f"  - réponse n° {c['reponse_id']} : {TYPES[c['avant']]} → {TYPES[c['apres']]}"
              + (" ; un brouillon de réponse est dans Gmail, devenu inutile (à supprimer à la main)"
                 if c["brouillon_gmail"] else ""))
    print(f"{len(changes)} action(s) " + ("changée(s)." if args.appliquer else
                                          "à changer. Lecture seule : --appliquer seulement après validation."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
