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
from shared import incertains, programmation
from shared.erreurs import ErreurUtilisateur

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


class Tranche(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entreprise_id: int


class Validation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Sélection cochée dans « Prêtes » ; None : les premières, jusqu'à l'objectif
    ids: list[int] | None = Field(None, max_length=500)
    # Relances cochées (D280) : jamais d'office, 10 par jour au plus
    relances: list[int] | None = Field(None, max_length=50)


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
    programmation.Programmation().valider(user.id, mode, programmation.maintenant(), body.ids if body else None,
                                          body.relances if body else None)
    return programmation.resume(user.id, mode)


@router.post("/api/programmation/annuler")
def api_programmation_annuler(user: User = Depends(utilisateur_requis), mode: str = Depends(mode_requis)):
    programmation.Programmation().annuler(user.id, mode, programmation.maintenant())
    return programmation.resume(user.id, mode)


# ─── Mails qui ont pu partir (D279) ───────────────────────────────────────────
def _incertains(user_id: int, mode: str) -> dict:
    return {"incertains": [i.vers_dict() for i in incertains.lister(user_id, mode)]}


def _un(user_id: int, mode: str, entreprise_id: int) -> incertains.Incertain:
    i = incertains.trouver(user_id, mode, entreprise_id)
    if i is None:
        raise ErreurUtilisateur("Ce mail n'est plus à vérifier : la page va se mettre à jour.")
    return i


@router.get("/api/incertains")
def api_incertains(user: User = Depends(utilisateur_requis), mode: str = Depends(mode_requis)):
    return _incertains(user.id, mode)


@router.post("/api/incertains/parti")
def api_incertain_parti(body: Tranche, user: User = Depends(utilisateur_requis), mode: str = Depends(mode_requis)):
    incertains.confirmer(_un(user.id, mode, body.entreprise_id))
    return _incertains(user.id, mode)


@router.post("/api/incertains/renvoyer")
def api_incertain_renvoyer(body: Tranche, user: User = Depends(utilisateur_requis),
                           mode: str = Depends(mode_requis)):
    incertains.remettre(_un(user.id, mode, body.entreprise_id), programmation.maintenant())
    return _incertains(user.id, mode)
