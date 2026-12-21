"""
shared/notifications.py
=======================
Notifications du Chasseur (automatisation) : liste prête, rappel à mi-plage
si elle attend encore, envoi terminé, réponse qui demande une action, offre au-dessus
du seuil. Chaque type se coupe dans Paramètres (users.notifications_coupees).

Canaux interchangeables : une notification passe par chaque canal de
CANAUX. Seul le push (Web Push, shared/push.py) existe ; un canal mail
pourra s'ajouter avec la même méthode `envoyer`.

Le texte ne contient rien de sensible : ni contenu de mail, ni nom de
personne ; « 12 entreprises prêtes en stage », pas plus. Il s'affiche sur
l'écran verrouillé et passe par les serveurs d'Apple (chiffré de bout en
bout, mais pas les métadonnées).
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from database.connexion import SessionLocal
from database.models import AbonnementPush, User
from shared import push
from shared.journal import journaliser

TYPES = {
    "liste_prete": "Liste prête à valider",
    "rappel": "Rappel si la liste attend encore (mi-plage)",
    "envoi_termine": "Envoi terminé",
    "reponse_action": "Actions à faire (nouvelles, rappel de 18 h)",
    "offre_seuil": "Offre au-dessus du seuil",
}
ESSAI = "essai"      # jamais coupé : c'est la personne qui le demande


@dataclass
class Notification:
    type: str
    titre: str
    texte: str
    url: str = "/"           # page ouverte par un toucher (chemin du Chasseur)
    etiquette: str = ""      # même étiquette : la nouvelle remplace l'ancienne sur l'appareil

    def donnees(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v}


@dataclass
class Bilan:
    envoyees: int = 0
    echecs: list[str] = field(default_factory=list)
    retires: int = 0          # abonnements expirés supprimés
    sans_reponse: int = 0     # service de push jamais joint (connexion coupée, D292)

    @property
    def sans_reseau(self) -> bool:
        """Rien n'est parti, et au moins un appareil n'a pas pu être joint."""
        return not self.envoyees and self.sans_reponse > 0


class CanalPush:
    nom = "push"

    def __init__(self, poster=None):
        self.poster = poster

    def envoyer(self, user_id: int, notification: Notification, bilan: Bilan, *, abonnement_id: int | None = None):
        cle = push.cle_vapid()                 # PushIndisponible : configuration à faire
        db = SessionLocal()
        try:
            requete = db.query(AbonnementPush).filter_by(user_id=user_id)
            if abonnement_id is not None:
                requete = requete.filter_by(id=abonnement_id)
            for a in requete.all():
                r = push.envoyer({"endpoint": a.endpoint, "p256dh": a.p256dh, "auth": a.auth},
                                 notification.donnees(), cle, poster=self.poster)
                if r.expire:
                    db.delete(a)
                    bilan.retires += 1
                    continue
                a.dernier_code = r.code
                if r.ok:
                    a.utilise_le = datetime.now(timezone.utc)
                    bilan.envoyees += 1
                else:
                    bilan.sans_reponse += not r.code
                    bilan.echecs.append(f"{a.appareil or 'appareil'} : {r.code or 'pas de réponse'} {r.detail}".strip())
            db.commit()
        finally:
            db.close()


CANAUX = [CanalPush()]


def types_coupes(user_id: int) -> set[str]:
    db = SessionLocal()
    try:
        user = db.get(User, user_id)
        return set(user.notifications_coupees or []) if user else set(TYPES)
    finally:
        db.close()


def notifier(user_id: int, notification: Notification, canaux=None, **options) -> Bilan:
    """Envoie la notification par chaque canal, sauf type coupé par la
    personne. Ne lève jamais pour un échec d'envoi (noté au journal) ;
    PushIndisponible remonte pour l'essai seulement."""
    bilan = Bilan()
    if notification.type != ESSAI and notification.type in types_coupes(user_id):
        return bilan
    for canal in CANAUX if canaux is None else canaux:
        try:
            canal.envoyer(user_id, notification, bilan, **options)
        except push.PushIndisponible:
            if notification.type == ESSAI:
                raise
            journaliser(f"🔕 Notification « {notification.type} » non envoyée : clés VAPID absentes.")
        except Exception as e:      # une notification ne doit jamais arrêter un traitement
            bilan.echecs.append(f"{canal.nom} : {type(e).__name__}")
    if bilan.echecs:
        journaliser(f"🔕 Notification « {notification.type} » : {len(bilan.echecs)} échec(s) : "
                    + " ; ".join(bilan.echecs))
    return bilan
