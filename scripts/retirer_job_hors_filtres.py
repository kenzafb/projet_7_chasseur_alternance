"""
scripts/retirer_job_hors_filtres.py
===================================
Retire de la file job les entreprises déjà en base qui tomberaient sous les
filtres Sirene du job (D259, D260) : syndicat de copropriété (catégorie
juridique 91…), administration publique (catégorie juridique 7…) ou sans
salarié (taille « 0 », tranches NN et 00).

Jamais touchées :
  - une entreprise contactée dans un mode (mail_envoye) ;
  - une entreprise dont une adresse est dans emails_contactes ;
  - une entreprise avec un suivi de réponse ou une adresse donnée ;
  - les autres modes : seule la ligne entreprises_modes du job est retirée ;
    l'entreprise elle-même n'est supprimée que si elle n'est dans aucun
    autre mode.

Par défaut, LECTURE SEULE (SQLite mode=ro) : plan et nombres. --appliquer
écrit en une seule transaction (tout ou rien), avec les mêmes conditions
revérifiées au moment d'écrire ; refusé si la base a changé depuis le plan.

    venv/bin/python scripts/retirer_job_hors_filtres.py
    venv/bin/python scripts/retirer_job_hors_filtres.py --appliquer
"""

import argparse
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "data" / "chasseur_v2.db"
# Comme shared/modes.py (job) : syndicats de copropriété, administrations publiques
CATEGORIES_EXCLUES = {"91": "syndicat de copropriété", "7": "administration publique"}
TAILLE_SANS_SALARIE = "0"             # NN et 00 (spontanees/recuperation.TRANCHES_EFFECTIF)


def raison(extra: dict) -> str:
    cj = str(extra.get("categorie_juridique") or "")
    for prefixe, libelle in CATEGORIES_EXCLUES.items():
        if cj.startswith(prefixe):
            return f"{libelle} ({cj})"
    if str(extra.get("taille") or "") == TAILLE_SANS_SALARIE:
        return "sans salarié"
    return ""


def a_retirer(cx, user_id: int) -> list[tuple]:
    """(entreprise_id, nom, raison, seule_dans_job) des entreprises du job
    hors filtres, jamais contactées."""
    lignes = cx.execute("""
        SELECT e.id, e.nom_commercial, e.extra, e.emails_trouves,
               (SELECT COUNT(*) FROM entreprises_modes a WHERE a.entreprise_id = e.id AND a.mode != 'job')
        FROM entreprises_modes m JOIN entreprises e ON e.id = m.entreprise_id
        WHERE m.mode = 'job' AND m.user_id = ? AND e.user_id = ?
          AND NOT EXISTS (SELECT 1 FROM entreprises_modes c WHERE c.entreprise_id = e.id
                          AND (c.mail_envoye = 1 OR c.mail_envoye_le IS NOT NULL
                               OR c.adresse_donnee IS NOT NULL OR c.historique = 1))
        ORDER BY e.id""", (user_id, user_id)).fetchall()
    contactes = {r[0].lower() for r in cx.execute("SELECT email FROM emails_contactes WHERE user_id = ?",
                                                  (user_id,))}
    out = []
    for eid, nom, extra, emails, autres in lignes:
        r = raison(json.loads(extra or "{}"))
        if r and not {a.lower() for a in json.loads(emails or "[]")} & contactes:
            out.append((eid, nom, r, autres == 0))
    return out


def appliquer(base: Path, user_id: int, attendu: list[int]) -> dict:
    cx = sqlite3.connect(base, timeout=30)
    try:
        cx.execute("PRAGMA foreign_keys = ON")
        cx.execute("BEGIN IMMEDIATE")
        liste = a_retirer(cx, user_id)
        if [r[0] for r in liste] != attendu:
            cx.rollback()
            return {"ecrit": False, "raison": "la base a changé depuis le plan : relancer sans --appliquer"}
        supprimees = 0
        for eid, _, _, seule in liste:
            cx.execute("DELETE FROM entreprises_modes WHERE entreprise_id = ? AND mode = 'job' AND user_id = ?",
                       (eid, user_id))
            if seule:
                cx.execute("DELETE FROM entreprises WHERE id = ? AND user_id = ?", (eid, user_id))
                supprimees += 1
        cx.commit()
        return {"ecrit": True, "retirees_du_job": len(liste), "entreprises_supprimees": supprimees}
    finally:
        cx.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", type=Path, default=BASE)
    ap.add_argument("--user", type=int, default=1)
    ap.add_argument("--detail", action="store_true", help="une ligne par entreprise")
    ap.add_argument("--appliquer", action="store_true", help="écrit en base (sinon lecture seule)")
    args = ap.parse_args(argv)
    cx = sqlite3.connect(f"file:{args.base}?mode=ro", uri=True)
    try:
        total = cx.execute("SELECT COUNT(*) FROM entreprises_modes WHERE mode = 'job' AND user_id = ?",
                           (args.user,)).fetchone()[0]
        liste = a_retirer(cx, args.user)
    finally:
        cx.close()
    par_raison = Counter(r[2].split(" (")[0] for r in liste)
    print(f"File job : {total} entreprise(s) ; à retirer : {len(liste)} "
          f"({', '.join(f'{n} {k}' for k, n in par_raison.most_common()) or 'aucune'}), jamais contactées")
    print(f"  dont {sum(1 for r in liste if r[3])} supprimée(s) (dans le job seulement), "
          f"{sum(1 for r in liste if not r[3])} gardée(s) dans un autre mode")
    if args.detail:
        for eid, nom, r, seule in liste:
            print(f"  {eid} {nom or '(sans nom)'} : {r}{'' if seule else ' (gardée dans un autre mode)'}")
    if not args.appliquer:
        print("Lecture seule : rien n'est écrit (--appliquer pour écrire).")
        return 0
    print(appliquer(args.base, args.user, [r[0] for r in liste]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
