"""
boite/derniere_lecture.py
=========================
Dernière lecture de la boîte d'un compte (D282), pour la ligne « Boîte lue
à 14 h 15 » du suivi : notée à chaque relevé complet (planificateur, bouton
« Actualiser », début de campagne), réussi ou non.

Un petit fichier JSON par compte dans DATA_DIR/boite, comme les quotas et
les verrous (pas de migration) : {"lue_le": instant ISO de la dernière
lecture réussie, "essai_le": instant ISO du dernier essai, "erreur": texte
court si ce dernier essai a échoué, sinon ""}. Écrit d'un coup (fichier
temporaire puis renommage) : jamais lu à moitié.
"""

import json
import os
from datetime import datetime
from pathlib import Path

from shared import config


def _chemin(user_id: int) -> Path:
    return Path(config.DATA_DIR) / "boite" / f"lecture_{int(user_id)}.json"


def lire(user_id: int) -> dict:
    """{"lue_le", "essai_le", "erreur"} ; chaînes vides si rien n'est noté."""
    vide = {"lue_le": "", "essai_le": "", "erreur": ""}
    try:
        d = json.loads(_chemin(user_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return vide
    return {k: str(d.get(k) or "") for k in vide} if isinstance(d, dict) else vide


def noter(user_id: int, quand: datetime, erreur: str = "") -> None:
    """Note un relevé fini à cet instant (avec fuseau) : réussi si erreur est vide."""
    d = lire(user_id)
    d["essai_le"] = quand.isoformat()
    d["erreur"] = " ".join(str(erreur).split())[:200]
    if not erreur:
        d["lue_le"] = d["essai_le"]
    chemin = _chemin(user_id)
    try:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        temporaire = chemin.with_suffix(".tmp")
        temporaire.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(temporaire, chemin)
    except OSError:
        pass        # jamais bloquant : la ligne du suivi dira seulement moins
