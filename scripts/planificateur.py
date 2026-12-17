"""
scripts/planificateur.py
========================
Planificateur unique (D272, D274, shared/planificateur.py) : un tour par
minute ; relevé de la boîte de chaque compte toutes les heures, recherche de
la nuit et envoi programmé selon Paramètres, notifications.

    python scripts/planificateur.py

Conteneur : lancé par scripts/demarrer.py planificateur (service
« planificateur » de compose). Portable : chasseur-planificateur.service
(deploy/systemd). SIGTERM ou Ctrl+C : le traitement en cours reçoit SIGTERM
(arrêt propre de la campagne, D213), puis le planificateur s'arrête.

Codes de sortie : 0 arrêté, 1 refus (anciennes variables PLANIFICATEUR_CAMPAGNE*).
"""

import signal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.planificateur import Planificateur, variables_refusees  # noqa: E402


def main() -> int:
    if anciennes := variables_refusees():
        print(f"❌ {', '.join(anciennes)} : n'existe plus. La campagne planifiée est remplacée par l'envoi "
              "programmé, réglé pour chaque mode dans Paramètres (D274). Retire ces lignes du .env, puis relance.",
              file=sys.stderr, flush=True)
        return 1
    planificateur = Planificateur()

    def arreter(*_):
        planificateur.arreter()
    signal.signal(signal.SIGTERM, arreter)
    signal.signal(signal.SIGINT, arreter)
    planificateur.boucle()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
