"""
scripts/planificateur.py
========================
Planificateur interne du conteneur (D272, shared/planificateur.py) : relevé
de la boîte toutes les heures pour chaque compte configuré, l'un après
l'autre ; campagne désactivée par défaut (PLANIFICATEUR_CAMPAGNE=HH:MM).

    python scripts/planificateur.py

Lancé par scripts/demarrer.py planificateur (service « planificateur » de
compose). SIGTERM ou Ctrl+C : le traitement en cours reçoit SIGTERM (arrêt
propre de la campagne, D213), puis le planificateur s'arrête.
"""

import signal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.planificateur import Planificateur  # noqa: E402


def main() -> int:
    planificateur = Planificateur()

    def arreter(*_):
        planificateur.arreter()
    signal.signal(signal.SIGTERM, arreter)
    signal.signal(signal.SIGINT, arreter)
    planificateur.boucle()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
