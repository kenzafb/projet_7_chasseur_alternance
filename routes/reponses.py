"""
routes/reponses.py
==================
Réponses (D229), affichées dans le suivi des candidatures (D266) : réponses rattachées aux candidatures spontanées,
filtres par catégorie et par mode, brouillons seulement dans Gmail (D280), annulation d'un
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


@router.post("/api/reponses/annuler")
def api_reponses_annuler(body: ReponseId, user: User = Depends(utilisateur_requis),
        _mode: str = Depends(mode_requis)):
    from database.boite_db import annuler
    return annuler(user.id, body.id)


@router.post("/api/reponses/rattacher")
def api_reponses_rattacher(body: Rattachement, user: User = Depends(utilisateur_requis),
        _mode: str = Depends(mode_requis)):
    from database.boite_db import rattacher_a_la_main
    if body.mode_candidature not in MODES or not rattacher_a_la_main(user.id, body.id, body.entreprise_id,
                                                                     body.mode_candidature):
        return JSONResponse({"erreur": "Réponse ou candidature introuvable"}, status_code=404)
    return {"ok": True}


# ─── Liste « À faire » (D280) ─────────────────────────────────────────────────
def nombre_a_faire(user_id: int, mode: str) -> int:
    """Nombre de l'onglet « À faire » du suivi (candidatures.js, nombreAFaire) :
    actions ouvertes du mode et candidatures faites ailleurs à traiter."""
    from database.boite_db import actions_ouvertes
    from database.externes_db import lire_propositions
    return len(actions_ouvertes(user_id, mode)) + len(lire_propositions(user_id)["propositions"])


@router.get("/api/actions")
def api_actions(user: User = Depends(utilisateur_requis), mode: str = Depends(mode_requis),
                tous_modes: bool = Query(False)):
    """Une ligne par action ouverte et ses liens vers Gmail ; rien à confirmer ici."""
    from boite.a_faire import liens_gmail
    from database.boite_db import actions_ouvertes
    from database.compte_envoi_db import lire_compte
    adresse = (lire_compte(user.id) or {}).get("adresse", "")
    lignes = actions_ouvertes(user.id, None if tous_modes else mode)
    return {"actions": [{**{k: a[k] for k in ("id", "type", "libelle", "detail", "valeur", "entreprise", "mode",
                                               "entreprise_id", "recu_le", "objet", "justification", "candidats",
                                               "categorie", "raison", "expediteur", "texte", "sans_brouillon")},
                         "gmail": liens_gmail(adresse, a["fil"], a["message_id"])} for a in lignes]}


# ─── « J'ai postulé » (D287) ─────────────────────────────────────────────────
def _ranger_maintenant(user_id: int) -> bool:
    """Range tout de suite le mail sous son libellé (« À faire » retiré, celui
    du mode posé), si le rangement Gmail est activé et qu'aucun relevé ne
    tourne ; sinon, ou sans connexion à Gmail, le relevé suivant le fait."""
    from boite.imap import ErreurImap
    from boite.libelles import ranger_au_fil_de_l_eau
    from shared.erreurs import ErreurUtilisateur
    from shared.pipelines import BOITE
    from shared.verrous import Verrou, nom_pipeline
    if not config.libelles_gmail_actifs():
        return False
    verrou = Verrou(nom_pipeline(BOITE, user_id))
    if not verrou.prendre():
        return False
    try:
        return ranger_au_fil_de_l_eau(user_id) is not None
    except (ErreurImap, ErreurUtilisateur, OSError):
        return False
    finally:
        verrou.liberer()


def _apres(user_id: int, range_: bool, quoi: str) -> dict:
    return {"ok": True, "range": range_,
            "message": quoi + (" Gmail est à jour." if range_ else " Gmail sera rangé au prochain relevé.")}


@router.get("/api/actions/{reponse_id}/texte")
def api_action_texte(reponse_id: int, user: User = Depends(utilisateur_requis), _mode: str = Depends(mode_requis)):
    """« Lire le mail » (D288) : texte en base, sinon lu dans Gmail à la demande
    (lecture seule, jamais marqué lu, jamais enregistré)."""
    from boite.lire_mail import texte_du_mail
    from shared.erreurs import ErreurUtilisateur
    try:
        return texte_du_mail(user.id, reponse_id)
    except ErreurUtilisateur as e:
        return JSONResponse({"erreur": str(e)}, status_code=404 if "introuvable" in str(e) else 502)


@router.post("/api/actions/postule")
async def api_actions_postule(body: ReponseId, user: User = Depends(utilisateur_requis),
                              _mode: str = Depends(mode_requis)):
    from fastapi.concurrency import run_in_threadpool
    from database.boite_db import postule
    from database.dates import maintenant_utc
    if not postule(user.id, body.id, maintenant_utc()):
        return JSONResponse({"erreur": "Plus rien à faire pour ce mail."}, status_code=404)
    return _apres(user.id, await run_in_threadpool(_ranger_maintenant, user.id), "C'est noté : action fermée.")


@router.post("/api/actions/postule/annuler")
async def api_actions_postule_annuler(body: ReponseId, user: User = Depends(utilisateur_requis),
                                      _mode: str = Depends(mode_requis)):
    from fastapi.concurrency import run_in_threadpool
    from database.boite_db import annuler_postule
    if not annuler_postule(user.id, body.id):
        return JSONResponse({"erreur": "Rien à annuler."}, status_code=404)
    return _apres(user.id, await run_in_threadpool(_ranger_maintenant, user.id), "Annulé : l'action est de nouveau à faire.")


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
    """Avancement du relevé de l'utilisateur, puis son résumé ; heure de la dernière lecture."""
    from boite import derniere_lecture
    from routes import commun
    from shared.pipelines import BOITE
    # lecture : dernière lecture de la boîte, par le planificateur ou ce bouton (D282)
    return {**commun.pipelines.etat(BOITE, user.id), "lecture": derniere_lecture.lire(user.id)}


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
