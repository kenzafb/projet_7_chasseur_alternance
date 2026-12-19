"""
shared/messages_serveur.py
==========================
Ce qui ne marche pas sur le serveur, dit à un compte ordinaire sans nom de
variable ni de script (D286) : ce qui ne marche pas, et quoi faire.
L'administratrice garde le message technique, qui dit quoi régler.
"""

ENVOI_INDISPONIBLE = "L'envoi de mails n'est pas encore réglé sur ce serveur : rien ne peut partir pour l'instant."
NOTIFICATIONS_INDISPONIBLES = "Les notifications ne sont pas encore réglées sur ce serveur."
PREVENIR = " Préviens l'administratrice ; ton profil et tes réglages restent enregistrés."


def pour(user, technique: str, simple: str) -> str:
    """Le message technique pour l'administratrice, sinon le message simple
    suivi de quoi faire."""
    if not technique:
        return ""
    return technique if getattr(user, "administrateur", False) else simple + PREVENIR
