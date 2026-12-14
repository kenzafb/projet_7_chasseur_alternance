"""
scripts/demarrer.py
===================
Point d'entrée du conteneur (D272). Deux rôles, un par service de compose :

    python scripts/demarrer.py app            # application web
    python scripts/demarrer.py planificateur  # relevé horaire, campagne (désactivée par défaut)

Pour les deux :
  - umask 077 : tout fichier créé (base, sauvegardes, pièces jointes, PDF)
    n'est lisible que par l'utilisateur du conteneur ;
  - DATA_DIR et le dossier des sauvegardes : créés au besoin, droits 700,
    refus clair s'ils ne sont pas à l'utilisateur du conteneur.

Rôle app seulement : si la base n'est pas à la dernière migration,
sauvegarde protégée (« avant_migration », jamais supprimée par la rotation),
puis `alembic upgrade head` ; enfin uvicorn, un seul processus, sans
rechargement (les états des traitements sont en mémoire, shared/pipelines.py).
Le planificateur ne migre jamais : il attend que la base soit à jour
(scripts/planificateur.py).

Codes de sortie : 1 dossier inutilisable ou rôle inconnu.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared import config  # noqa: E402

RACINE = Path(__file__).resolve().parent.parent
PORT = os.getenv("PORT", "5002")


class DossierInutilisable(Exception):
    pass


def preparer_dossier(dossier: Path) -> None:
    """Crée le dossier, droits 700 ; DossierInutilisable s'il n'est pas à nous."""
    try:
        dossier.mkdir(parents=True, exist_ok=True)
    except PermissionError as e:
        raise DossierInutilisable(f"{dossier} : impossible de le créer ({e}).") from e
    if dossier.stat().st_uid != os.geteuid():
        raise DossierInutilisable(
            f"{dossier} appartient à l'utilisateur {dossier.stat().st_uid}, pas à celui du conteneur "
            f"({os.geteuid()}) : voir docs/HEBERGEMENT.md, « Droits des volumes ».")
    os.chmod(dossier, 0o700)
    if not os.access(dossier, os.W_OK | os.X_OK):
        raise DossierInutilisable(f"{dossier} : pas d'écriture possible.")


def migrer_avec_sauvegarde(journal=print) -> Path | None:
    """Base à la dernière migration ; sauvegarde protégée avant, si la base
    existe déjà et qu'une migration est à faire. Retourne la sauvegarde."""
    from database.schema import migrer, revision_courante, revision_tete
    from shared.sauvegardes import chemin_sqlite, sauvegarder_base
    tete = revision_tete()
    base = chemin_sqlite()
    sauvegarde = None
    if base is not None and base.exists() and base.stat().st_size > 0:
        courante = revision_courante(config.DATABASE_URL)
        if courante == tete:
            journal(f"Base à jour (migration {tete}).")
            return None
        sauvegarde = sauvegarder_base(etiquette=f"migration_{courante or 'aucune'}")
        journal(f"Sauvegarde avant migration {courante} → {tete} : {sauvegarde}")
    else:
        journal("Base absente : création.")
    migrer(config.DATABASE_URL)
    journal(f"Base migrée (migration {tete}).")
    return sauvegarde


def commande(role: str) -> list[str]:
    if role == "app":
        return [sys.executable, "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", PORT,
                "--workers", "1"]
    if role == "planificateur":
        return [sys.executable, str(RACINE / "scripts" / "planificateur.py")]
    raise ValueError(role)


def main(argv=None, executer=os.execv) -> int:
    argv = sys.argv[1:] if argv is None else argv
    role = argv[0] if argv else ""
    if role not in ("app", "planificateur"):
        print("Usage : demarrer.py app|planificateur", file=sys.stderr)
        return 1
    os.umask(0o077)
    try:
        for dossier in dict.fromkeys((config.DATA_DIR, config.dossier_sauvegardes())):
            preparer_dossier(dossier)
    except DossierInutilisable as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1
    if role == "app":
        migrer_avec_sauvegarde()
    cmd = commande(role)
    os.chdir(RACINE)
    executer(cmd[0], cmd)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
