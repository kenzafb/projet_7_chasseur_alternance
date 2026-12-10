"""
routes/reponses.py
==================
Réponses (D229), affichées dans le suivi des candidatures (D266) : réponses rattachées aux candidatures spontanées,
filtres par catégorie et par mode, brouillon modifiable, annulation d'un
changement, rattachement à la main d'une réponse à trier, dépôt du
brouillon dans Gmail (coupé par défaut).
"""

from fastapi import Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from auth.securite import utilisateur_requis
from database.models import User
from routes.commun import mode_requis, routeur_prive
from shared import config
from shared.modes import MODES

router = routeur_prive()

CATEGORIES = ("positive", "refus", "demande_infos", "redirection", "accuse", "autre", "a_trier", "bounce", "automatique",
              "actions")


class ReponseId(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int


class Brouillon(ReponseId):
    texte: str = Field(max_length=8000)


class ActionFaite(ReponseId):
    index: int = Field(ge=0, le=50)
    faite: bool


class Rattachement(ReponseId):
    entreprise_id: int
    mode_candidature: str = Field(max_length=20)


@router.get("/api/reponses")
def api_reponses(user: User = Depends(utilisateur_requis), mode: str = Depends(mode_requis),
                 categorie: str | None = Query(None), tous_modes: bool = Query(False)):
    if categorie not in (None, "", *CATEGORIES):
        return JSONResponse({"erreur": "Catégorie inconnue"}, status_code=400)
    from database.boite_db import lire_reponses
    return {"reponses": lire_reponses(user.id, None if tous_modes else mode, categorie or None),
            "brouillons_gmail": config.brouillons_gmail_actifs()}


@router.post("/api/reponses/brouillon")
def api_reponses_brouillon(body: Brouillon, user: User = Depends(utilisateur_requis),
        _mode: str = Depends(mode_requis)):
    from database.boite_db import modifier_brouillon
    if not modifier_brouillon(user.id, body.id, body.texte):
        return JSONResponse({"erreur": "Réponse introuvable"}, status_code=404)
    return {"ok": True}


@router.post("/api/reponses/annuler")
def api_reponses_annuler(body: ReponseId, user: User = Depends(utilisateur_requis),
        _mode: str = Depends(mode_requis)):
    from database.boite_db import annuler
    return annuler(user.id, body.id)


@router.post("/api/reponses/action")
def api_reponses_action(body: ActionFaite, user: User = Depends(utilisateur_requis),
        _mode: str = Depends(mode_requis)):
    from database.boite_db import marquer_action
    if not marquer_action(user.id, body.id, body.index, body.faite):
        return JSONResponse({"erreur": "Action introuvable"}, status_code=404)
    return {"ok": True}


@router.post("/api/reponses/rattacher")
def api_reponses_rattacher(body: Rattachement, user: User = Depends(utilisateur_requis),
        _mode: str = Depends(mode_requis)):
    from database.boite_db import rattacher_a_la_main
    if body.mode_candidature not in MODES or not rattacher_a_la_main(user.id, body.id, body.entreprise_id,
                                                                     body.mode_candidature):
        return JSONResponse({"erreur": "Réponse ou candidature introuvable"}, status_code=404)
    return {"ok": True}


@router.post("/api/reponses/brouillon_gmail")
def api_reponses_brouillon_gmail(body: ReponseId, user: User = Depends(utilisateur_requis),
        _mode: str = Depends(mode_requis)):
    from boite.brouillons import deposer
    from boite.imap import CommandeInterdite, ErreurImap
    from shared.erreurs import ErreurUtilisateur
    try:
        dossier = deposer(user.id, body.id)
    except CommandeInterdite as e:
        return JSONResponse({"erreur": str(e)}, status_code=403)
    except (ErreurImap, ErreurUtilisateur) as e:
        return JSONResponse({"erreur": str(e)}, status_code=400)
    return {"ok": True, "dossier": dossier}


# ─── Relances (D238) ──────────────────────────────────────────────────────────
@router.get("/api/relances")
def api_relances(user: User = Depends(utilisateur_requis), mode: str = Depends(mode_requis),
                 tous_modes: bool = Query(False)):
    from boite.relances import lire
    return {"relances": lire(user.id, None if tous_modes else mode), "jours": config.RELANCE_JOURS}


@router.post("/api/relances/brouillon")
def api_relances_brouillon(body: Brouillon, user: User = Depends(utilisateur_requis),
        _mode: str = Depends(mode_requis)):
    from boite.relances import modifier
    if not modifier(user.id, body.id, body.texte):
        return JSONResponse({"erreur": "Relance introuvable ou déjà traitée"}, status_code=404)
    return {"ok": True}


@router.post("/api/relances/ignorer")
def api_relances_ignorer(body: ReponseId, user: User = Depends(utilisateur_requis),
        _mode: str = Depends(mode_requis)):
    from boite.relances import ignorer
    if not ignorer(user.id, body.id):
        return JSONResponse({"erreur": "Relance introuvable ou déjà traitée"}, status_code=404)
    return {"ok": True}


@router.post("/api/relances/envoyer")
def api_relances_envoyer(body: Brouillon, user: User = Depends(utilisateur_requis),
        _mode: str = Depends(mode_requis)):
    """Le seul chemin qui envoie une relance : un clic dans l'interface."""
    from boite.relances import envoyer
    from shared import smtp
    from shared.erreurs import ErreurUtilisateur
    try:
        return envoyer(user.id, body.id, body.texte)
    except ErreurUtilisateur as e:
        return JSONResponse({"erreur": str(e)}, status_code=400)
    except smtp.ErreurSmtp as e:
        return JSONResponse({"erreur": f"Relance non envoyée : {e}"}, status_code=502)


# ─── Statistiques (D239) ──────────────────────────────────────────────────────
@router.get("/api/statistiques")
def api_statistiques(user: User = Depends(utilisateur_requis), _mode: str = Depends(mode_requis),
                     depuis: str | None = Query(None, max_length=10), jusqua: str | None = Query(None, max_length=10)):
    from datetime import date
    from database.statistiques_db import statistiques
    try:
        debut = date.fromisoformat(depuis) if depuis else None
        fin = date.fromisoformat(jusqua) if jusqua else None
    except ValueError:
        return JSONResponse({"erreur": "Date invalide (AAAA-MM-JJ)"}, status_code=400)
    return statistiques(user.id, debut, fin)


# ─── « Actualiser la boîte » (D266) : relevé complet en arrière-plan ─────────
@router.post("/api/boite/actualiser")
def api_boite_actualiser(user: User = Depends(utilisateur_requis)):
    """Relevé, tri, écriture, relances proposées, libellés : pour CET
    utilisateur, dans un fil. 400 si une campagne, un relevé ou un envoi tourne."""
    from boite.actualisation import lancer
    from routes import commun
    lancer(user.id, commun.pipelines)
    return {"status": "démarré"}


@router.get("/api/boite/etat")
def api_boite_etat(user: User = Depends(utilisateur_requis)):
    """Avancement du relevé de l'utilisateur, puis son résumé."""
    from routes import commun
    from shared.pipelines import BOITE
    return commun.pipelines.etat(BOITE, user.id)


# ─── Candidatures faites ailleurs (D269) ──────────────────────────────────────
class ConfirmationExterne(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int
    mode_candidature: str = Field(max_length=20)
    entreprise: str = Field("", max_length=300)
    poste: str = Field("", max_length=300)
    statut: str = Field("", max_length=30)
    entreprise_id: int | None = None          # rattacher à une candidature existante
    lien: str = Field("", max_length=2000)


class DateDepart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date: str = Field(max_length=10)           # AAAA-MM-JJ


@router.get("/api/externes")
def api_externes(user: User = Depends(utilisateur_requis)):
    """Propositions à confirmer ou ignorer, candidatures existantes, date de départ des accusés."""
    from database.dates import en_texte
    from database.externes_db import lire_propositions
    from database.models import User as U
    from database.connexion import SessionLocal
    with SessionLocal() as db:
        depuis = db.get(U, user.id).externes_depuis
    return {**lire_propositions(user.id), "depuis": en_texte(depuis, "%Y-%m-%d") if depuis else ""}


@router.post("/api/externes/confirmer")
def api_externes_confirmer(body: ConfirmationExterne, user: User = Depends(utilisateur_requis)):
    from database.externes_db import confirmer
    try:
        r = confirmer(user.id, body.id, entreprise=body.entreprise, poste=body.poste, mode=body.mode_candidature,
                      statut=body.statut, entreprise_id=body.entreprise_id, lien=body.lien)
    except ValueError as e:
        return JSONResponse({"erreur": str(e)}, status_code=400)
    return {"ok": True, **r}


@router.post("/api/externes/ignorer")
def api_externes_ignorer(body: ReponseId, user: User = Depends(utilisateur_requis)):
    from database.externes_db import ignorer
    if not ignorer(user.id, body.id):
        return JSONResponse({"erreur": "Proposition introuvable ou déjà traitée"}, status_code=404)
    return {"ok": True}


@router.post("/api/externes/depuis")
def api_externes_depuis(body: DateDepart, user: User = Depends(utilisateur_requis)):
    """Date de départ des accusés proposés (jour de Paris, jamais dans le futur)."""
    from datetime import datetime, time
    from database.connexion import SessionLocal
    from database.dates import fuseau_affichage, maintenant_affichage
    from database.models import User as U
    from shared.erreurs import ErreurUtilisateur
    from shared.stage import lire_date
    jour = lire_date(body.date, "Date de départ")
    if jour is None or jour > maintenant_affichage().date():
        raise ErreurUtilisateur("Date de départ invalide ou dans le futur.")
    with SessionLocal() as db:
        db.get(U, user.id).externes_depuis = datetime.combine(jour, time(0), tzinfo=fuseau_affichage())
        db.commit()
    return {"ok": True, "depuis": jour.isoformat()}
