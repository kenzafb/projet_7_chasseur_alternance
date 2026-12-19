"""
scripts/passer_libelles.py
==========================
Passage aux libellés de D280 : « Chasseur/À faire » (actions ouvertes,
gardées dans la boîte de réception) et un libellé par mode
(« Chasseur/Stage », « Chasseur/Job »...) pour tout le reste, sorti de la
boîte de réception. Les anciens libellés de catégorie
(« Chasseur/Stage/Refus », « Chasseur/À trier »...) sont retirés, y compris
des mails qui les portent sans être rattachés (doubles libellés,
candidatures d'avant le Message-ID noté) : ceux-là prennent le libellé du
mode et ne bougent pas.
    venv/bin/python scripts/passer_libelles.py --utilisateur 1              # lecture seule : la liste et les volumes
    venv/bin/python scripts/passer_libelles.py --utilisateur 1 --volumes    # lecture seule : les volumes seuls
    venv/bin/python scripts/passer_libelles.py --utilisateur 1 --revenir 11,12  # lecture seule : avec ce choix
    venv/bin/python scripts/passer_libelles.py --utilisateur 1 --revenir 11,12 --appliquer  # après validation
Mails « À faire » que l'application avait sortis de la boîte de réception
avant D280 : jamais remis tout seuls. --revenir nomme (numéros de réponse
de la liste) ceux dont l'action est encore utile : ils reviennent dans la
boîte de réception ; les autres ont leur action fermée, jugée sans objet,
et restent dehors. --revenir aucun : aucun ne revient. Sans --revenir, ils
sont listés « à choisir » et rien ne leur est fait.
Mails non rattachés qui portent un ancien libellé : touchés seulement s'ils
sont dans la conversation d'un mail rattaché, jamais déplacés.
Lecture seule par défaut (EXAMINE, SEARCH, FETCH X-GM-LABELS X-GM-THRID).
--appliquer : X-GM-LABELS seulement, comme le rangement (D250) ; jamais de
suppression d'un mail, d'un brouillon ni d'un libellé ; les anciens
libellés vides restent, à supprimer dans Gmail si on veut. Refusé si un
relevé tourne. Jamais le texte ni l'objet d'un mail.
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


def _avant(m: dict) -> str:
    from boite.libelles import ancien_libelle
    from boite.imap import libelle_du_chasseur
    vieux = sorted(x for x in m["libelles_avant"] if libelle_du_chasseur(x) and x != m["libelle"]
                   and (ancien_libelle(x) or x.endswith("/À faire") or x.count("/") == 1))
    return " + ".join(vieux) or ("aucun" if m["ajouter"] else m["libelle"])


def _boite(m: dict) -> str:
    if m.get("remettre"):
        return "remis dans la boîte de réception (choisi, sorti par l'application)"
    if m.get("fermer") == "sans_objet":
        return "reste dehors, action jugée sans objet (fermée)"
    if m.get("a_choisir"):
        return f"à choisir (--revenir), réponse n° {m['reponse_id']}"
    if m.get("archive"):
        return "sorti de la boîte de réception"
    if m.get("garde"):
        return f"reste dans la boîte de réception ({m['garde']})"
    if m.get("etat") == "a_faire_hors":
        return "hors de la boîte de réception, laissé (jamais archivé par l'application)"
    return "inchangé"


def ligne(m: dict) -> str:
    quand = m["date"].strftime("%Y-%m-%d") if m.get("date") else "?"
    return (f"  - {quand} · {m['entreprise'] or '?'} · {m['mode'] or 'sans mode'} · {m['sens']} · "
            f"{_avant(m)} → {m['libelle']} · {_boite(m)}")


def volumes(traites: list[dict]) -> list[str]:
    out = ["Par passage (ancien → nouveau) :"]
    out += [f"  - {a} → {n} : {k}" for (a, n), k in sorted(Counter((_avant(m), m["libelle"]) for m in traites).items())]
    out.append("Boîte de réception : " + ", ".join(f"{k} : {n}" for k, n in sorted(Counter(_boite(m) for m in traites).items())))
    out.append(f"À changer : {sum(1 for m in traites if m['ajouter'] or m['retirer'])} mail(s), dont "
               f"{sum(1 for m in traites if m.get('orphelin'))} non rattaché(s) (ancien libellé seulement).")
    return out


def main(argv=None, fabrique=None) -> int:
    analyse = argparse.ArgumentParser(description="Passage aux libellés D280 (lecture seule par défaut)")
    analyse.add_argument("--utilisateur", type=int, required=True)
    analyse.add_argument("--volumes", action="store_true", help="les volumes seuls, sans la liste")
    analyse.add_argument("--revenir", default=None,
                         help="numéros de réponse dont le mail revient dans la boîte de réception, ou « aucun »")
    analyse.add_argument("--appliquer", action="store_true", help="changer les libellés (après validation)")
    args = analyse.parse_args(argv)
    from boite import libelles
    verrou = Verrou(VERROU_BOITE.format(args.utilisateur))
    if args.appliquer and not verrou.prendre():
        print("❌ Un relevé de la boîte tourne : --appliquer refusé (relance après sa fin).", file=sys.stderr)
        return 3
    try:
        try:
            revenir = None if args.revenir is None else (
                set() if args.revenir.strip().lower() == "aucun"
                else {int(x) for x in args.revenir.replace(" ", "").split(",") if x})
            plan = libelles.planifier(args.utilisateur, fabrique=fabrique, passage=True, revenir=revenir)
        except (ErreurImap, ErreurUtilisateur, ValueError) as e:
            print(f"❌ {e}", file=sys.stderr)
            if isinstance(e, ErreurImap):
                print("Lecture seulement : rien n'a été écrit, ni dans Gmail ni en base. Relance la même commande.",
                      file=sys.stderr)
            return 1
        traites = [m for m in plan["mails"] if not m["exclu"]]
        exclus = [m for m in plan["mails"] if m["exclu"]]
        if not args.volumes:
            print(f"{len(traites)} mail(s) :")
            for m in sorted(traites, key=lambda x: (x["date"] is None, x["date"] or 0)):
                print(ligne(m))
        print(f"{len(traites)} mail(s) retrouvé(s), {len(exclus)} écarté(s) : "
              + (", ".join(f"{r} {n}" for r, n in Counter(m["exclu"] for m in exclus).most_common()) or "aucun"))
        for x in volumes(traites):
            print(x)
        if not args.appliquer:
            print("Lecture seule : rien n'est changé. --appliquer seulement après validation.")
            return 0
        try:
            r = libelles.appliquer(args.utilisateur, plan, fabrique=fabrique, journal=print)
        except libelles.Coupure as e:
            f = e.sortie
            print(f"❌ Coupure : {e}", file=sys.stderr)
            print(f"Avant la coupure : {f['ranges']} mail(s) traité(s) et noté(s), dont {f['archives']} sorti(s) "
                  f"de la boîte de réception et {f['remis']} revenu(s) dedans ; {f['fermees']} action(s) fermée(s). "
                  "La base suit Gmail lot par lot : relance la même commande, elle reprend sans risque.",
                  file=sys.stderr)
            return 1
        except (ErreurImap, ErreurUtilisateur) as e:
            print(f"❌ {e}", file=sys.stderr)
            print("Rien n'a été écrit dans Gmail : relance la même commande.", file=sys.stderr)
            return 1
        print(f"Fait : {r['ranges']} mail(s) changé(s), {r['archives']} sorti(s) de la boîte de réception, "
              f"{r['remis']} revenu(s) dedans, {r['fermees']} action(s) fermée(s) ; drapeaux « lu » inchangés, "
              "rien de supprimé.")
        return 0
    finally:
        if args.appliquer:
            verrou.liberer()


if __name__ == "__main__":
    raise SystemExit(main())
