"""
scripts/libelles_gmail.py
=========================
Rangement Gmail des mails du Chasseur (D250) : libellé
Chasseur/<Mode>/<Catégorie> sur chaque mail rattaché (réponses, bounces,
réponses automatiques, mes envois de candidature), puis archivage (libellé
Boîte de réception retiré).

    venv/bin/python scripts/libelles_gmail.py --utilisateur 1              # lecture seule : la liste
    venv/bin/python scripts/libelles_gmail.py --utilisateur 1 --appliquer  # range

Lecture seule par défaut (EXAMINE, FETCH X-GM-LABELS) : pour chaque mail,
date, entreprise, mode, libellé posé, archivé oui ou non (et pourquoi),
puis les mails écartés et pourquoi. Jamais le texte ni l'objet d'un mail ;
jamais un mail non rattaché (il n'est pas cherché).

--appliquer : X-GM-LABELS seulement (UID STORE .SILENT), \\Seen relevé avant
et après, aucun changement toléré ; jamais de suppression, de Corbeille ni
d'EXPUNGE. Étoilé, important ou libellé personnel : libellé ajouté, reste
dans la boîte de réception. Refusé si un relevé tourne (verrou de la boîte).
Annulation : scripts/annuler_libelles_gmail.py.

Le relevé horaire range ensuite les nouveaux mails si BOITE_LIBELLES_GMAIL=true.

Codes de sortie : 0 fait, 1 refus ou erreur, 3 verrou occupé.
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from boite.imap import ErreurImap  # noqa: E402
from boite.lancement import VERROU_BOITE  # noqa: E402
from shared.erreurs import ErreurUtilisateur  # noqa: E402
from shared.verrous import Verrou  # noqa: E402


def ligne(m: dict) -> str:
    quand = m["date"].strftime("%Y-%m-%d") if m.get("date") else "?"
    archive = "archivé : oui" if m["archive"] else f"archivé : non ({m['garde'] or 'pas dans la boîte de réception'})"
    quoi = "déjà posé" if not m["ajouter"] else "posé"
    remplace = [x for x in m["retirer"] if x != "\\Inbox"]
    return (f"  - {quand} · {m['entreprise'] or '?'} · {m['mode'] or 'sans mode'} · {m['sens']} · "
            f"{m['libelle']} ({quoi}{', remplace ' + ', '.join(remplace) if remplace else ''}) · {archive}")


def main(argv=None, fabrique=None) -> int:
    analyse = argparse.ArgumentParser(description="Rangement Gmail des mails du Chasseur (lecture seule par défaut)")
    analyse.add_argument("--utilisateur", type=int, required=True)
    analyse.add_argument("--appliquer", action="store_true", help="poser les libellés et archiver")
    args = analyse.parse_args(argv)
    from boite import libelles

    verrou = Verrou(VERROU_BOITE.format(args.utilisateur))
    if args.appliquer and not verrou.prendre():
        print("❌ Un relevé de la boîte tourne : --appliquer refusé (relance après sa fin).", file=sys.stderr)
        return 3
    try:
        try:
            plan = libelles.planifier(args.utilisateur, fabrique=fabrique)
        except (ErreurImap, ErreurUtilisateur) as e:
            print(f"❌ {e}", file=sys.stderr)
            return 1
        traites = [m for m in plan["mails"] if not m["exclu"]]
        exclus = [m for m in plan["mails"] if m["exclu"]]
        print(f"{len(traites)} mail(s) rattaché(s) retrouvé(s) dans « Tous les messages » :")
        for m in sorted(traites, key=lambda x: (x["date"] is None, x["date"])):
            print(ligne(m))
        print(f"{len(exclus)} mail(s) écarté(s), rien n'y est fait :")
        for raison, n in Counter(m["exclu"] for m in exclus).most_common():
            print(f"  - {raison} : {n}")
        print("Par libellé : " + ", ".join(f"{k} {n}" for k, n in sorted(Counter(m["libelle"] for m in traites).items())))
        a_faire = sum(1 for m in traites if m["ajouter"] or m["retirer"])
        print(f"À faire : {a_faire} mail(s) à changer, dont {sum(m['archive'] for m in traites)} à archiver ; "
              f"{sum(1 for m in traites if m['garde'])} gardé(s) dans la boîte de réception.")
        if not args.appliquer:
            print("Lecture seule : rien n'est changé. Relance avec --appliquer pour ranger.")
            return 0
        try:
            r = libelles.appliquer(args.utilisateur, plan, fabrique=fabrique, journal=print)
        except (ErreurImap, ErreurUtilisateur) as e:
            print(f"❌ {e}", file=sys.stderr)
            return 1
        if r["crees"]:
            print(f"Libellés créés : {', '.join(r['crees'])}")
        for uid, raison in r["ecartes"].items():
            print(f"  - écarté au dernier moment (uid {uid}) : {raison}")
        print(f"Fait : {r['ranges']} mail(s) rangé(s), {r['archives']} archivé(s), "
              f"{r['gardes']} gardé(s) dans la boîte de réception ; drapeaux « lu » inchangés.")
        return 0
    finally:
        if args.appliquer:
            verrou.liberer()


if __name__ == "__main__":
    raise SystemExit(main())
