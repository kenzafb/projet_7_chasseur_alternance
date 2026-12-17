"""
database/schema.py
==================
Création et mise à jour du schéma par Alembic, depuis Python.
Équivaut à `alembic upgrade head` lancé à la racine du projet.
"""

from alembic import command
from alembic.config import Config

from shared.config import BASE_DIR


def config_alembic(database_url: str | None = None) -> Config:
    """Config Alembic du projet. database_url : base visée (défaut : DATABASE_URL)."""
    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.attributes["configurer_logs"] = False
    if database_url:
        cfg.attributes["database_url"] = database_url
    return cfg


def migrer(database_url: str | None = None):
    """alembic upgrade head sur la base visée."""
    command.upgrade(config_alembic(database_url), "head")


def revision_tete() -> str:
    """Dernière migration du dépôt (alembic heads)."""
    from alembic.script import ScriptDirectory
    return ScriptDirectory.from_config(config_alembic()).get_current_head()


def revision_courante(database_url: str | None = None) -> str | None:
    """Migration où en est la base (None : base vide ou jamais migrée)."""
    from alembic.runtime.migration import MigrationContext

    from database.connexion import creer_moteur
    from shared.config import DATABASE_URL
    moteur = creer_moteur(database_url or DATABASE_URL)
    try:
        with moteur.connect() as connexion:
            return MigrationContext.configure(connexion).get_current_revision()
    finally:
        moteur.dispose()
