"""
routes/documentation.py
=======================
Documentation de l'API : en mode développement seulement (CHASSEUR_DEV=true),
et réservée aux utilisateurs connectés. Sinon : 404, comme une route absente.
"""

from fastapi import HTTPException, Request
from fastapi.openapi.docs import get_swagger_ui_html

from routes.commun import routeur_prive
from shared import config

router = routeur_prive()


def _exiger_mode_dev():
    if not config.mode_dev():
        raise HTTPException(status_code=404)


# ─── Documentation de l'API (développement, connecté uniquement) ─────────────
@router.get("/openapi.json", include_in_schema=False)
def openapi_json(request: Request):
    _exiger_mode_dev()
    return request.app.openapi()


@router.get("/docs", include_in_schema=False)
def docs(request: Request):
    _exiger_mode_dev()
    return get_swagger_ui_html(openapi_url="/openapi.json", title=request.app.title + " : API")
