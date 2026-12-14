"""
shared/sauvegardes.py
=====================
Sauvegardes de la base SQLite faites par l'application (D272) : avant
l'écriture d'un relevé (boite/lancement.py), avant une migration
(scripts/demarrer.py), avant une restauration (scripts/restaurer_base.py).

Dossier : config.dossier_sauvegardes() (SAUVEGARDES_DIR, un volume à part
dans le conteneur). Nom : <base>_avant_<etiquette>_<AAAAMMJJ-HHMMSS>.db.

Rotation, après chaque sauvegarde du dossier par défaut : les
config.SAUVEGARDES_GARDEES dernières sont gardées ; les sauvegardes
protégées (avant migration, avant restauration) ne sont jamais supprimées
et ne comptent pas dans ce nombre. Une sauvegarde faite dans un autre
dossier (une copie à la main) n'est jamais touchée.
"""

import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path

from shared import config
from shared.erreurs import ErreurUtilisateur

# Étiquettes dont la sauvegarde n'est jamais supprimée par la rotation
PROTEGEES = ("migration", "restauration")
_NOM = re.compile(r"_avant_(?P<etiquette>.+)_(?P<date>\d{8}-\d{6})(?:-\d+)?\.db$")


def chemin_sqlite() -> Path | None:
    url = config.DATABASE_URL
    return Path(url.removeprefix("sqlite:///")) if url.startswith("sqlite:///") else None


def protegee(nom: str) -> bool:
    """Sauvegarde avant migration ou restauration (jamais supprimée) ?"""
    m = _NOM.search(nom)
    return bool(m) and any(m["etiquette"] == e or m["etiquette"].startswith(e + "_") for e in PROTEGEES)


def sauvegarder_base(dossier: Path | None = None, etiquette: str = "boite", source: Path | None = None) -> Path:
    """Copie cohérente de la base SQLite (API de sauvegarde de SQLite), lisible
    par son seul propriétaire (0600). Dans le dossier par défaut, rotation
    ensuite."""
    source = source or chemin_sqlite()
    if source is None:
        raise ErreurUtilisateur("Sauvegarde prévue pour SQLite seulement : --appliquer refusé.")
    par_defaut = dossier is None
    dossier = dossier or config.dossier_sauvegardes()
    dossier.mkdir(parents=True, exist_ok=True)
    horodatage = f"{datetime.now():%Y%m%d-%H%M%S}"
    cible = dossier / f"{source.stem}_avant_{etiquette}_{horodatage}.db"
    n = 1
    while cible.exists():   # deux sauvegardes dans la même seconde : jamais écrasée
        cible = dossier / f"{source.stem}_avant_{etiquette}_{horodatage}-{n}.db"
        n += 1
    # Créée en 0600 avant que SQLite ne l'ouvre : jamais lisible par d'autres
    os.close(os.open(cible, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    src, dst = sqlite3.connect(source), sqlite3.connect(cible)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    if par_defaut:
        tourner(dossier)
    return cible


def tourner(dossier: Path | None = None, garder: int | None = None) -> list[Path]:
    """Supprime les sauvegardes non protégées au-delà des `garder` plus
    récentes (date du nom, puis du fichier). Retourne les fichiers supprimés."""
    dossier = dossier or config.dossier_sauvegardes()
    garder = config.SAUVEGARDES_GARDEES if garder is None else garder
    if not dossier.is_dir():
        return []
    candidates = [f for f in dossier.glob("*.db") if f.is_file() and _NOM.search(f.name) and not protegee(f.name)]
    candidates.sort(key=lambda f: (_NOM.search(f.name)["date"], f.stat().st_mtime_ns, f.name), reverse=True)
    supprimees = []
    for f in candidates[garder:]:
        f.unlink(missing_ok=True)
        supprimees.append(f)
    return supprimees
