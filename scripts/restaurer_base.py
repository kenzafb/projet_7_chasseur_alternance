"""
scripts/restaurer_base.py
=========================
Remet une sauvegarde de la base à la place de la base actuelle (D272,
docs/HEBERGEMENT.md, « Restaurer une sauvegarde »).

    python scripts/restaurer_base.py /sauvegardes/chasseur_v2_avant_boite_20261214-140001.db
    python scripts/restaurer_base.py FICHIER --appliquer

Sans --appliquer : vérifie la sauvegarde (intégrité SQLite, migration,
nombre de comptes) et dit ce qui serait fait, sans rien écrire.

La sauvegarde est ouverte en lecture seule immuable (mode=ro&immutable=1) :
une base en mode WAL se lit alors aussi sur un montage en lecture seule
(:ro), où SQLite ne peut pas créer son fichier -shm. Un journal -wal non
vide à côté d'elle serait ignoré : refus dans ce cas.

Avec --appliquer, application et planificateur arrêtés :
  1. refus si un verrou est tenu (relevé, campagne, envoi en cours) ;
  2. sauvegarde protégée de la base actuelle (« avant_restauration », jamais
     supprimée par la rotation) ;
  3. copie de la sauvegarde dans la base (API de sauvegarde de SQLite).
Au démarrage suivant, l'application migre la base si la sauvegarde est
plus ancienne que le code (avec une sauvegarde avant migration).

Codes de sortie : 0 fait (ou lecture seule), 1 refus ou sauvegarde invalide.
"""

import argparse
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.sauvegardes import chemin_sqlite, sauvegarder_base  # noqa: E402
from shared.verrous import occupes  # noqa: E402


class SauvegardeInvalide(Exception):
    pass


def ouvrir_lecture(fichier: Path) -> sqlite3.Connection:
    """Connexion en lecture seule immuable : rien n'est écrit à côté du
    fichier (ni -shm ni -wal), même pour une base en mode WAL."""
    wal = fichier.with_name(fichier.name + "-wal")
    if wal.exists() and wal.stat().st_size > 0:
        raise SauvegardeInvalide(
            f"{fichier} : journal {wal.name} non vidé à côté, il serait ignoré. Refaire la copie "
            "par l'API de sauvegarde de SQLite (docs/HEBERGEMENT.md).")
    return sqlite3.connect(fichier.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)


def nombre_comptes(con: sqlite3.Connection) -> int | None:
    try:
        return con.execute("SELECT count(*) FROM users").fetchone()[0]
    except sqlite3.OperationalError:
        return None


def verifier(fichier: Path) -> str | None:
    """Migration de la sauvegarde (None si inconnue) ; SauvegardeInvalide si
    le fichier n'est pas une base SQLite intègre."""
    if not fichier.is_file():
        raise SauvegardeInvalide(f"{fichier} : fichier absent ou illisible.")
    try:
        con = ouvrir_lecture(fichier)
        try:
            resultat = con.execute("PRAGMA integrity_check").fetchone()[0]
            if resultat != "ok":
                raise SauvegardeInvalide(f"{fichier} : base abîmée ({resultat}).")
            try:
                ligne = con.execute("SELECT version_num FROM alembic_version").fetchone()
            except sqlite3.OperationalError:
                ligne = None
            return ligne[0] if ligne else None
        finally:
            con.close()
    except sqlite3.DatabaseError as e:
        raise SauvegardeInvalide(f"{fichier} : pas une base SQLite ({e}).") from e


def restaurer(fichier: Path, base: Path, journal=print) -> Path | None:
    """Sauvegarde protégée de la base actuelle (si elle existe), puis copie.
    Retourne la sauvegarde de la base actuelle."""
    avant = sauvegarder_base(etiquette="restauration") if base.exists() else None
    if avant:
        journal(f"Base actuelle sauvegardée : {avant}")
    base.parent.mkdir(parents=True, exist_ok=True)
    src, dst = ouvrir_lecture(fichier), sqlite3.connect(base)
    try:
        src.backup(dst)
        comptes = nombre_comptes(dst)
    finally:
        dst.close()
        src.close()
    base.chmod(0o600)
    journal(f"Base remplacée par {fichier} ({comptes if comptes is not None else '?'} compte(s)).")
    return avant


def main(argv=None) -> int:
    analyse = argparse.ArgumentParser(description="Restaurer une sauvegarde de la base (lecture seule par défaut)")
    analyse.add_argument("fichier", type=Path)
    analyse.add_argument("--appliquer", action="store_true", help="remplacer la base (après sauvegarde)")
    args = analyse.parse_args(argv)
    base = chemin_sqlite()
    if base is None:
        print("❌ Restauration prévue pour SQLite seulement.", file=sys.stderr)
        return 1
    try:
        revision = verifier(args.fichier)
    except SauvegardeInvalide as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1
    if args.fichier.resolve() == base.resolve():
        print("❌ C'est la base actuelle.", file=sys.stderr)
        return 1
    con = ouvrir_lecture(args.fichier)
    try:
        comptes = nombre_comptes(con)
    finally:
        con.close()
    print(f"Sauvegarde intègre, migration {revision or 'inconnue'}, "
          f"{comptes if comptes is not None else '?'} compte(s) ; base visée : {base}")
    if not args.appliquer:
        print("Lecture seule : rien n'est écrit. Relance avec --appliquer, application et planificateur arrêtés.")
        return 0
    if tenus := occupes():
        print(f"❌ Traitement en cours ({', '.join(tenus)}) : arrête l'application et le planificateur d'abord.",
              file=sys.stderr)
        return 1
    restaurer(args.fichier, base)
    print("Fait. Au démarrage, l'application migrera la base si besoin.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
