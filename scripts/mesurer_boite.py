"""
scripts/mesurer_boite.py
========================
Mesure du tri de la boîte (D229) sur la vraie boîte, en lecture seule.

1. Relevé : la base est COPIÉE (fichiers recopiés octet par octet, jamais
   ouverts dans data/) vers --dossier, puis le relevé tourne sur cette
   copie et sur la boîte (EXAMINE, BODY.PEEK). Sortie : un CSV, une ligne par
   mail rattaché : date, expéditeur, entreprise, mode, type, rattaché par,
   catégorie proposée, état ; colonne « annotation » vide, à remplir. Jamais
   le texte ni l'objet du mail ; jamais un mail non rattaché (un nombre).

       venv/bin/python scripts/mesurer_boite.py releve --utilisateur 1 \\
           --base ~/Bureau/workspace/chasseur/data/chasseur_v2.db --env ~/Bureau/workspace/chasseur/.env \\
           --dossier ~/mesure_boite

2. Justesse : une fois la colonne annotation remplie (positive, refus,
   demande_infos, redirection, accuse, autre, automatique, bounce, ou « hors » pour
   un mail rattaché à tort) :

       venv/bin/python scripts/mesurer_boite.py justesse ~/mesure_boite/mesure.csv
"""

import argparse
import csv
import os
import shutil
import sqlite3
import sys
from collections import Counter
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
COLONNES = ["n", "date", "expediteur", "entreprise", "mode", "type", "rattache_par", "categorie_proposee", "etat",
            "annotation"]


def copier_base(source: Path, dossier: Path, essais: int = 3) -> Path:
    """Copie de la base (et de son journal WAL) par lecture seule des
    fichiers, puis vérification d'intégrité sur la copie ; recommence si
    une écriture a eu lieu pendant la copie."""
    dossier.mkdir(parents=True, exist_ok=True)
    cible = dossier / "copie.db"
    for _ in range(essais):
        for suffixe in ("", "-wal"):
            dst = Path(str(cible) + suffixe)
            dst.unlink(missing_ok=True)
            src = Path(str(source) + suffixe)
            if src.exists():
                shutil.copyfile(src, dst)
        Path(str(cible) + "-shm").unlink(missing_ok=True)
        cx = sqlite3.connect(cible)
        try:
            if cx.execute("PRAGMA integrity_check").fetchone()[0] == "ok":
                cx.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                return cible
        finally:
            cx.close()
    raise SystemExit("❌ Copie de la base incohérente après plusieurs essais (écritures en cours ?).")


def releve(args) -> int:
    dossier = Path(args.dossier).expanduser().resolve()
    base = Path(args.base).expanduser().resolve()
    if dossier == base.parent or dossier.is_relative_to(base.parent):
        raise SystemExit("❌ --dossier doit être hors du dossier de la base.")
    copie = copier_base(base, dossier)
    os.environ["CHASSEUR_ENV_FILE"] = str(Path(args.env).expanduser())
    os.environ["DATABASE_URL"] = f"sqlite:///{copie}"
    sys.path.insert(0, str(RACINE))
    from boite.releve import relever
    r = relever(args.utilisateur, depuis_jours=args.jours, avec_ia=True)
    for a in r["alertes"]:
        print(f"⚠️  {a}")
    sortie = dossier / "mesure.csv"
    with open(sortie, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLONNES)
        w.writeheader()
        for i, d in enumerate(sorted(r["decisions"], key=lambda x: x["recu_le"]), 1):
            w.writerow({"n": i, "date": d["recu_le"].strftime("%Y-%m-%d %H:%M"), "expediteur": d["expediteur"],
                        "entreprise": d["nom"] or " | ".join(c["nom"] for c in d["candidats"]),
                        "mode": d["mode"] or "?", "type": d["type"], "rattache_par": d["par"],
                        "categorie_proposee": d["categorie"] or d["type"], "etat": d["etat"], "annotation": ""})
    c = r["compteurs"]
    print(f"{c['rattaches']} mail(s) rattaché(s) dans {sortie} ; {c['non_rattaches']} écarté(s) sans être gardé(s).")
    print(f"Commandes IMAP envoyées : {sorted(set(r['commandes']))}")
    return 0


def justesse(args) -> int:
    with open(args.csv, encoding="utf-8") as f:
        lignes = [l for l in csv.DictReader(f) if (l.get("annotation") or "").strip()]
    if not lignes:
        raise SystemExit("❌ Aucune ligne annotée.")
    bonnes = sum(l["categorie_proposee"] == l["annotation"].strip() for l in lignes)
    hors = sum(l["annotation"].strip() == "hors" for l in lignes)
    a_trier = sum(l["etat"] == "a_trier" for l in lignes)
    print(f"Lignes annotées : {len(lignes)}")
    print(f"Tri juste : {bonnes}/{len(lignes)} ({100 * bonnes / len(lignes):.1f} %)")
    print(f"Rattachés à tort (« hors ») : {hors} ; laissés à trier à la main : {a_trier}")
    erreurs = Counter((l["annotation"].strip(), l["categorie_proposee"]) for l in lignes
                      if l["categorie_proposee"] != l["annotation"].strip())
    for (vrai, propose), n in erreurs.most_common():
        print(f"  annoté {vrai}, proposé {propose} : {n}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sous = p.add_subparsers(dest="action", required=True)
    r = sous.add_parser("releve")
    r.add_argument("--utilisateur", type=int, required=True)
    r.add_argument("--base", required=True)
    r.add_argument("--env", required=True)
    r.add_argument("--dossier", required=True)
    r.add_argument("--jours", type=int, default=90)
    j = sous.add_parser("justesse")
    j.add_argument("csv")
    args = p.parse_args(argv)
    return releve(args) if args.action == "releve" else justesse(args)


if __name__ == "__main__":
    raise SystemExit(main())
