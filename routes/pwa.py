"""
routes/pwa.py
=============
Application installable (automatisation) : manifeste et service worker,
publics (le navigateur les lit avant toute connexion) et servis à la racine
pour que la portée du service worker soit tout le site. Rien de privé dedans.
"""

from fastapi import APIRouter
from fastapi.responses import FileResponse

from shared.config import STATIC_DIR

router = APIRouter()
SANS_CACHE = {"Cache-Control": "no-cache"}   # une nouvelle version est prise au chargement suivant


@router.get("/sw.js", include_in_schema=False)
def service_worker():
    return FileResponse(STATIC_DIR / "pwa" / "sw.js", media_type="text/javascript", headers=SANS_CACHE)


@router.get("/manifest.webmanifest", include_in_schema=False)
def manifeste():
    return FileResponse(STATIC_DIR / "pwa" / "manifest.webmanifest", media_type="application/manifest+json",
                        headers=SANS_CACHE)
