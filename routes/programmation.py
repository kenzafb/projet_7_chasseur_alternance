"""
routes/programmation.py
=======================
Envoi programmé du mode (D274, shared/programmation.py) : réglages dans
Paramètres, liste du jour à valider ou à annuler dans Spontanées.
"""

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from auth.securite import utilisateur_requis
from database.models import User
from routes.commun import mode_requis, routeur_prive
from shared import programmation

router = routeur_prive()


class Reglages(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actif: bool | None = None
    objectif: int | None = None
    debut: str | None = Field(None, max_length=5)
    fin: str | None = Field(None, max_length=5)
    jours: list[int] | None = Field(None, max_length=7)
    prevenir: bool | None = None
    seuil_offres: int | None = None


class Validation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Sélection cochée dans « Prêtes » ; None : les premières, jusqu'à l'objectif
    ids: list[int] | None = Field(None, max_length=500)


@router.get("/api/programmation")
def api_programmation(user: User = Depends(utilisateur_requis), mode: str = Depends(mode_requis)):
    return programmation.resume(user.id, mode)


@router.post("/api/programmation")
def api_programmation_enregistrer(body: Reglages, user: User = Depends(utilisateur_requis),
                                  mode: str = Depends(mode_requis)):
    programmation.enregistrer(user.id, mode, body.model_dump(exclude_none=True))
    return programmation.resume(user.id, mode)


@router.post("/api/programmation/valider")
def api_programmation_valider(body: Validation | None = None, user: User = Depends(utilisateur_requis),
                              mode: str = Depends(mode_requis)):
    programmation.Programmation().valider(user.id, mode, programmation.maintenant(), body.ids if body else None)
    return programmation.resume(user.id, mode)


@router.post("/api/programmation/annuler")
def api_programmation_annuler(user: User = Depends(utilisateur_requis), mode: str = Depends(mode_requis)):
    programmation.Programmation().annuler(user.id, mode, programmation.maintenant())
    return programmation.resume(user.id, mode)
