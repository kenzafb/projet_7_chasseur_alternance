"""
scripts/annuler_libelles_gmail.py
=================================
Annule le rangement Gmail (D250) : retire les libellés Chasseur/... de tous
les mails qui en portent, et remet dans la boîte de réception les seuls
mails que le rangement en a sortis (noté en base). Puis oublie le rangement
en base. Les libellés vides restent dans Gmail (rien n'est supprimé).

    venv/bin/python scripts/annuler_libelles_gmail.py --utilisateur 1              # lecture seule
    venv/bin/python scripts/annuler_libelles_gmail.py --utilisateur 1 --appliquer

Pense à couper BOITE_LIBELLES_GMAIL avant : sinon le relevé horaire suivant
range de nouveau. X-GM-LABELS seulement, \\Seen inchangé ; jamais de
suppression, de Corbeille ni d'EXPUNGE.

Codes de sortie : 0 fait, 1 refus ou erreur, 3 verrou occupé.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from boite.imap import ErreurImap  # noqa: E402
from boite.lancement import VERROU_BOITE  # noqa: E402
from shared import config  # noqa: E402
from shared.erreurs import ErreurUtilisateur  # noqa: E402
from shared.verrous import Verrou  # noqa: E402


def main(argv=None, fabrique=None) -> int:
    analyse = argparse.ArgumentParser(description="Annule le rangement Gmail (lecture seule par défaut)")
    analyse.add_argument("--utilisateur", type=int, required=True)
    analyse.add_argument("--appliquer", action="store_true", help="retirer les libellés, remettre dans la boîte")
    args = analyse.parse_args(argv)
    from boite import libelles

    verrou = Verrou(VERROU_BOITE.format(args.utilisateur))
    if args.appliquer and not verrou.prendre():
        print("❌ Un relevé de la boîte tourne : --appliquer refusé (relance après sa fin).", file=sys.stderr)
        return 3
    try:
        if config.libelles_gmail_actifs():
            print("⚠️  BOITE_LIBELLES_GMAIL est activé : le relevé horaire suivant rangera de nouveau.")
        try:
            plan = libelles.planifier_annulation(args.utilisateur, fabrique=fabrique)
        except (ErreurImap, ErreurUtilisateur) as e:
            print(f"❌ {e}", file=sys.stderr)
            return 1
        mails = plan["mails"]
        print(f"Libellés du Chasseur dans Gmail : {', '.join(plan['libelles']) or 'aucun'}")
        print(f"{len(mails)} mail(s) : {sum(1 for m in mails if m['retirer'])} perdront leur libellé Chasseur, "
              f"{sum(m['remettre'] for m in mails)} reviendront dans la boîte de réception.")
        if not args.appliquer:
            print("Lecture seule : rien n'est changé. Relance avec --appliquer pour annuler.")
            return 0
        try:
            r = libelles.annuler(args.utilisateur, plan, fabrique=fabrique)
        except (ErreurImap, ErreurUtilisateur) as e:
            print(f"❌ {e}", file=sys.stderr)
            return 1
        for uid, raison in r["ecartes"].items():
            print(f"  - écarté (uid {uid}) : {raison}")
        print(f"Fait : {r['retires']} mail(s) changé(s), {r['remis']} remis dans la boîte de réception ; "
              "drapeaux « lu » inchangés ; rangement oublié en base.")
        return 0
    finally:
        if args.appliquer:
            verrou.liberer()


if __name__ == "__main__":
    raise SystemExit(main())
