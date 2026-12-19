"""
routes/notifications.py
=======================
Notifications push (automatisation), page Paramètres, communes aux trois
modes : clé publique VAPID, abonnement de l'appareil, liste des appareils
et retrait, notification d'essai, types coupés.

L'abonnement vient du navigateur (PushManager.subscribe, après un toucher :
obligatoire sur iOS, dans l'application installée sur l'écran d'accueil).
"""

import re
from datetime import timezone

from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from auth.securite import utilisateur_requis
from database.connexion import SessionLocal
from database.models import AbonnementPush, User
from routes.commun import routeur_prive
from shared import notifications, push
from shared.erreurs import ErreurUtilisateur

router = routeur_prive()


class Cles(BaseModel):
    model_config = ConfigDict(extra="ignore")
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


class Abonnement(BaseModel):
    model_config = ConfigDict(extra="ignore")
    endpoint: str = Field(max_length=2000)
    keys: Cles
    installee: bool = False      # ouverte depuis l'écran d'accueil


class Types(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actifs: dict[str, bool]


def nom_appareil(agent: str, installee: bool = False) -> str:
    """« iPhone, Safari », « Mac, Chrome »... d'après l'en-tête User-Agent."""
    agent = agent or ""
    for motif, nom in ((r"iPhone", "iPhone"), (r"iPad", "iPad"), (r"Android", "Android"),
                       (r"Macintosh|Mac OS X", "Mac"), (r"Windows", "Windows"), (r"Linux", "Linux")):
        if re.search(motif, agent):
            appareil = nom
            break
    else:
        appareil = "Appareil"
    for motif, nom in ((r"Edg/", "Edge"), (r"Firefox/|FxiOS", "Firefox"), (r"Chrome/|CriOS", "Chrome"),
                       (r"Safari/", "Safari")):
        if re.search(motif, agent):
            appareil += f", {nom}"
            break
    return appareil + (" (application installée)" if installee else "")


def _iso(d):
    return d.replace(tzinfo=timezone.utc).isoformat() if d and d.tzinfo is None else (d.isoformat() if d else None)


@router.get("/api/notifications")
def api_notifications(user: User = Depends(utilisateur_requis)):
    try:
        cle, indisponible = push.cle_vapid().publique, None
    except push.PushIndisponible as e:
        from shared.messages_serveur import NOTIFICATIONS_INDISPONIBLES, pour
        cle, indisponible = None, pour(user, str(e), NOTIFICATIONS_INDISPONIBLES)
    coupes = set(user.notifications_coupees or [])
    db = SessionLocal()
    try:
        appareils = [{"id": a.id, "appareil": a.appareil, "cree_le": _iso(a.cree_le),
                      "utilise_le": _iso(a.utilise_le), "dernier_code": a.dernier_code}
                     for a in db.query(AbonnementPush).filter_by(user_id=user.id).order_by(AbonnementPush.id)]
    finally:
        db.close()
    return {"cle_publique": cle, "indisponible": indisponible, "appareils": appareils,
            "types": [{"cle": k, "libelle": v, "actif": k not in coupes} for k, v in notifications.TYPES.items()]}


@router.post("/api/notifications/abonnement")
def api_notifications_abonnement(body: Abonnement, request: Request, user: User = Depends(utilisateur_requis)):
    """Abonne cet appareil. Le même appareil (même adresse) déjà abonné, même
    par un autre compte, passe à ce compte : jamais deux lignes."""
    if not push.adresse_permise(body.endpoint):
        raise ErreurUtilisateur("Adresse d'abonnement refusée : service de notifications inconnu.")
    try:
        if len(push.deb64(body.keys.p256dh)) != 65 or len(push.deb64(body.keys.auth)) != 16:
            raise ValueError
    except ValueError:
        raise ErreurUtilisateur("Clés d'abonnement illisibles.") from None
    appareil = nom_appareil(request.headers.get("user-agent", ""), body.installee)
    db = SessionLocal()
    try:
        a = db.query(AbonnementPush).filter_by(endpoint=body.endpoint).first()
        if a is None:
            a = AbonnementPush(endpoint=body.endpoint)
            db.add(a)
        a.user_id, a.p256dh, a.auth, a.appareil = user.id, body.keys.p256dh, body.keys.auth, appareil
        db.commit()
        return {"ok": True, "id": a.id, "appareil": appareil}
    finally:
        db.close()


@router.post("/api/notifications/appareils/{abonnement_id}/retirer")
def api_notifications_retirer(abonnement_id: int, user: User = Depends(utilisateur_requis)):
    db = SessionLocal()
    try:
        n = db.query(AbonnementPush).filter_by(id=abonnement_id, user_id=user.id).delete()
        db.commit()
    finally:
        db.close()
    if not n:
        raise ErreurUtilisateur("Appareil introuvable.")
    return {"ok": True}


@router.post("/api/notifications/essai")
async def api_notifications_essai(user: User = Depends(utilisateur_requis)):
    """Notification d'essai vers tous les appareils du compte."""
    notification = notifications.Notification(
        notifications.ESSAI, "Chasseur", "Notification d'essai : elle arrive bien sur cet appareil.",
        url="/", etiquette="essai")
    try:
        bilan = await run_in_threadpool(notifications.notifier, user.id, notification)
    except push.PushIndisponible as e:
        from shared.messages_serveur import NOTIFICATIONS_INDISPONIBLES, pour
        raise ErreurUtilisateur(pour(user, str(e), NOTIFICATIONS_INDISPONIBLES)) from None
    if not bilan.envoyees and not bilan.echecs and not bilan.retires:
        raise ErreurUtilisateur("Aucun appareil abonné : active d'abord les notifications sur cet appareil.")
    return {"envoyees": bilan.envoyees, "echecs": bilan.echecs, "retires": bilan.retires}


@router.post("/api/notifications/types")
def api_notifications_types(body: Types, user: User = Depends(utilisateur_requis)):
    inconnus = set(body.actifs) - set(notifications.TYPES)
    if inconnus:
        raise ErreurUtilisateur(f"Type de notification inconnu : {', '.join(sorted(inconnus))}.")
    db = SessionLocal()
    try:
        u = db.get(User, user.id)
        coupes = set(u.notifications_coupees or [])
        for cle, actif in body.actifs.items():
            (coupes.discard if actif else coupes.add)(cle)
        u.notifications_coupees = sorted(coupes)
        db.commit()
        return {"coupes": u.notifications_coupees}
    finally:
        db.close()
