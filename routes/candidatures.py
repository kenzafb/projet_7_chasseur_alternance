"""
routes/candidatures.py
======================
Tableau Candidatures du mode (D107) : offres postulées et entreprises
contactées, statut de suivi.
"""

from typing import Literal

from fastapi import Depends
from fastapi import Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from auth.securite import utilisateur_requis
from database.models import User
from routes.commun import mode_requis, routeur_prive

router = routeur_prive()


# ─── Suivi unique des candidatures : offres postulées et spontanées (D107) ────
class StatutSuivi(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["offre", "spontanee"]
    id: str = Field(min_length=1, max_length=64)
    statut: str = Field(min_length=1, max_length=30)


@router.get("/api/suivi")
def api_suivi(user: User = Depends(utilisateur_requis), mode: str = Depends(mode_requis)):
    """Toutes les candidatures du mode, les plus récentes d'abord."""
    from database.suivi_db import lire_suivi
    return lire_suivi(user.id, mode)


@router.get("/api/suivi/export")
def api_suivi_export(user: User = Depends(utilisateur_requis), mode: str = Depends(mode_requis),
                     format: Literal["csv", "xlsx"] = Query("csv"), tous_modes: bool = Query(False)):
    """Export du suivi (D253) : candidatures et réponses du mode, ou de tous
    les modes, en CSV (UTF-8, « ; ») ou XLSX. Lecture seule."""
    from database import export_suivi as ex
    lignes = ex.lignes(user.id, ex.MODES if tous_modes else (mode,))
    portee = "tous_modes" if tous_modes else mode
    if format == "xlsx":
        contenu = ex.en_xlsx(lignes, titre="Suivi " + ("tous modes" if tous_modes else mode))
        type_ = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        contenu, type_ = ex.en_csv(lignes), "text/csv; charset=utf-8"
    return Response(contenu, media_type=type_, headers={
        "Content-Disposition": f'attachment; filename="{ex.nom_de_fichier(portee, format)}"',
        "Cache-Control": "no-store"})


@router.post("/api/suivi/statut")
def api_suivi_statut(body: StatutSuivi, user: User = Depends(utilisateur_requis), mode: str = Depends(mode_requis)):
    from database.suivi_db import modifier_statut
    if not modifier_statut(user.id, mode, body.type, body.id, body.statut):
        return JSONResponse({"erreur": "Candidature introuvable, ou statut impossible pour ce type"}, status_code=404)
    return {"ok": True}
