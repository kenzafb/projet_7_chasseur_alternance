"""
shared/quotas.py
================
Appels comptés par jour (UTC) et par source, partagés entre l'application
et la campagne automatique (D223) : un fichier JSON par source dans
config.QUOTAS_DIR, lu et écrit sous flock. Un appel n'est fait que si le
compteur a pu être augmenté sans dépasser le plafond ; une source qui
répond « quota atteint » (429) est notée épuisée jusqu'à minuit UTC.
"""

import fcntl
import json
from datetime import datetime, timezone

from shared import config


def jour_utc() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _chemin(source: str):
    config.QUOTAS_DIR.mkdir(parents=True, exist_ok=True)
    return config.QUOTAS_DIR / f"{source}.json"


def _modifier(source: str, changer):
    """Lit l'état du jour sous verrou, applique changer(etat) -> résultat, réécrit."""
    with open(_chemin(source), "a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        try:
            etat = json.loads(f.read() or "{}")
        except ValueError:
            etat = {}
        if etat.get("jour") != jour_utc():
            etat = {"jour": jour_utc(), "appels": 0, "epuise": False}
        resultat = changer(etat)
        f.seek(0)
        f.truncate()
        f.write(json.dumps(etat))
        return resultat


def prendre(source: str, plafond: int) -> bool:
    """Compte un appel s'il reste de la place aujourd'hui ; False sinon (rien n'est compté)."""
    def changer(etat):
        if etat["epuise"] or etat["appels"] >= plafond:
            return False
        etat["appels"] += 1
        return True
    return _modifier(source, changer)


def noter_epuise(source: str):
    """La source a répondu « quota atteint » : plus d'appel avant minuit UTC."""
    _modifier(source, lambda etat: etat.update(epuise=True))


def etat(source: str) -> dict:
    """{"jour", "appels", "epuise"} du jour (sans rien compter)."""
    return _modifier(source, lambda e: dict(e))
