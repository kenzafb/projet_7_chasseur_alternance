"""
scripts/corriger_job_secteurs.py
================================
Corrections en base après la campagne du 02/12/2026 (D227) :

  1. mode job : retire les entreprises ajoutées le 02/12 par la recherche
     Sirene qui prenait les cœurs informatique du grand domaine « M ».
     Seulement celles du mode job, sans autre mode (le stage n'est jamais
     touché), jamais envoyées, dont aucune adresse n'est dans
     emails_contactes ; la ligne entreprises_modes puis l'entreprise ;
  2. Doctolib (et toute entreprise passée en --siren) : site doctolib.de
     pris dans Wikidata avant doctolib.fr ; site vérifié, adresses et
     traces du passage du scraper effacés, « traitée » remise à faux :
     la campagne la repasse, .fr d'abord. Jamais une entreprise contactée.

Les adresses à mot écarté (datenschutz@...) et les nominatives validées par
l'IA sont couvertes à la lecture (shared/validation_emails), sans écriture ;
pour les retirer de la base : scripts/revalider_emails_en_base.py.

Par défaut, LECTURE SEULE (SQLite mode=ro) : liste et nombres. --appliquer
écrit en une seule transaction (tout ou rien), avec les mêmes conditions
revérifiées au moment d'écrire.

    venv/bin/python scripts/corriger_job_secteurs.py
    venv/bin/python scripts/corriger_job_secteurs.py --appliquer
"""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "data" / "chasseur_v2.db"
JOUR = "2026-12-02"
SIRENS_DEFAUT = ("794598813",)            # DOCTOLIB
CLES_SCRAPER = ("site_verifie", "essais_site", "url_scrapee", "source_recherche", "page_carrieres",
                "formulaires_contact", "validation_emails", "emails_ecartes_ia", "meilleur_contact",
                "emails_douteux", "emails_non_valides", "contextes_emails", "denomination")


def entreprises_job(cx, user_id: int, jour: str) -> list[tuple]:
    """(entreprise_id, nom, siren, emails) : job seul, ajoutées ce jour, rien d'envoyé."""
    lignes = cx.execute("""
        SELECT e.id, e.nom_commercial, e.siren, e.emails_trouves
        FROM entreprises_modes m JOIN entreprises e ON e.id = m.entreprise_id
        WHERE m.mode = 'job' AND m.user_id = ? AND date(m.selectionnee_le) = ? AND m.mail_envoye = 0
          AND NOT EXISTS (SELECT 1 FROM entreprises_modes a WHERE a.entreprise_id = e.id AND a.mode != 'job')
        ORDER BY e.id""", (user_id, jour)).fetchall()
    contactes = {r[0].lower() for r in cx.execute("SELECT email FROM emails_contactes WHERE user_id = ?", (user_id,))}
    return [r for r in lignes if not {a.lower() for a in json.loads(r[3] or "[]")} & contactes]


def entreprises_a_repasser(cx, user_id: int, sirens) -> list[tuple]:
    """(id, nom, site, emails) des SIREN donnés, jamais contactées."""
    marques = ",".join("?" * len(sirens))
    return cx.execute(f"""
        SELECT e.id, e.nom_commercial, e.site_web, e.emails_trouves FROM entreprises e
        WHERE e.user_id = ? AND e.siren IN ({marques})
          AND NOT EXISTS (SELECT 1 FROM entreprises_modes m WHERE m.entreprise_id = e.id AND m.mail_envoye = 1)
        ORDER BY e.id""", (user_id, *sirens)).fetchall()


def appliquer(base: Path, user_id: int, jour: str, sirens, attendu_job: list[int], attendu_rep: list[int]) -> dict:
    cx = sqlite3.connect(base, timeout=30)
    try:
        cx.execute("PRAGMA foreign_keys = ON")
        cx.execute("BEGIN IMMEDIATE")
        job = [r[0] for r in entreprises_job(cx, user_id, jour)]
        rep = [r[0] for r in entreprises_a_repasser(cx, user_id, sirens)]
        if job != attendu_job or rep != attendu_rep:
            cx.rollback()
            return {"ecrit": False, "raison": "la base a changé depuis la lecture : relancer"}
        for eid in job:
            cx.execute("DELETE FROM entreprises_modes WHERE entreprise_id = ? AND mode = 'job'", (eid,))
            cx.execute("DELETE FROM entreprises WHERE id = ?", (eid,))
        for eid in rep:
            extra = json.loads(cx.execute("SELECT extra FROM entreprises WHERE id = ?", (eid,)).fetchone()[0] or "{}")
            extra = {k: v for k, v in extra.items() if k not in CLES_SCRAPER}
            cx.execute("UPDATE entreprises SET site_web = NULL, emails_trouves = '[]', traite = 0, extra = ? "
                       "WHERE id = ?", (json.dumps(extra, ensure_ascii=False), eid))
        cx.commit()
        return {"ecrit": True, "job_retirees": len(job), "repassees": len(rep)}
    finally:
        cx.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", type=Path, default=BASE)
    ap.add_argument("--user", type=int, default=1)
    ap.add_argument("--jour", default=JOUR)
    ap.add_argument("--siren", action="append", help="SIREN à repasser (défaut : Doctolib)")
    ap.add_argument("--appliquer", action="store_true", help="écrit en base (sinon lecture seule)")
    args = ap.parse_args(argv)
    sirens = tuple(args.siren or SIRENS_DEFAUT)
    cx = sqlite3.connect(f"file:{args.base}?mode=ro", uri=True)
    job = entreprises_job(cx, args.user, args.jour)
    rep = entreprises_a_repasser(cx, args.user, sirens)
    cx.close()
    print(f"Mode job, ajoutées le {args.jour}, job seul, rien d'envoyé : {len(job)} entreprise(s) à retirer")
    for eid, nom, siren, emails in job:
        print(f"  {eid} {nom or '(sans nom)'} {siren} {json.loads(emails or '[]')}")
    print(f"À repasser (site et adresses effacés) : {len(rep)}")
    for eid, nom, site, emails in rep:
        print(f"  {eid} {nom} {site} {json.loads(emails or '[]')}")
    if not args.appliquer:
        print("Lecture seule : rien n'est écrit (--appliquer pour écrire).")
        return 0
    print(appliquer(args.base, args.user, args.jour, sirens, [r[0] for r in job], [r[0] for r in rep]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
