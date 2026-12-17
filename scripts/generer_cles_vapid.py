"""
scripts/generer_cles_vapid.py
=============================
Clés VAPID des notifications push (automatisation) : à lancer une fois,
puis copier les deux lignes affichées dans .env (jamais dans le dépôt).

    venv/bin/python scripts/generer_cles_vapid.py

Changer de clés désabonne tous les appareils : chacun devra réactiver les
notifications dans Paramètres. Sur la tour, reprendre les mêmes clés que le
portable pour garder les abonnements.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.push import generer_cles  # noqa: E402


def main() -> int:
    privee, publique = generer_cles()
    print("# Notifications push : à copier dans .env")
    print(f"VAPID_CLE_PRIVEE={privee}")
    print(f"VAPID_CLE_PUBLIQUE={publique}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
