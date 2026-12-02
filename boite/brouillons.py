"""
boite/brouillons.py
===================
Brouillon de réponse déposé dans le dossier Brouillons de Gmail (IMAP
APPEND, D227). C'est une écriture dans la boîte : refusée tant que
BOITE_BROUILLONS_GMAIL n'est pas activé à la main. Le brouillon n'est
jamais envoyé : il attend dans Gmail, en réponse au mail reçu (In-Reply-To,
References).
"""

from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from boite.imap import Ecriture
from shared.erreurs import ErreurUtilisateur
from shared.smtp import _une_ligne


def construire(compte: dict, reponse: dict) -> bytes:
    if not (reponse.get("brouillon") or "").strip():
        raise ErreurUtilisateur("Brouillon vide : rien à déposer.")
    msg = EmailMessage()
    adresse = compte["adresse"]
    msg["From"] = Address(display_name=_une_ligne(compte.get("nom_affiche")), addr_spec=adresse)
    msg["To"] = reponse["expediteur"]
    objet = _une_ligne(reponse.get("objet") or "")
    msg["Subject"] = objet if objet.lower().startswith("re:") else f"Re: {objet}".strip()
    msg["Date"] = formatdate(usegmt=True)
    msg["Message-ID"] = make_msgid(domain=adresse.rsplit("@", 1)[-1])
    if reponse.get("message_id", "").startswith("<") and "@chasseur>" not in reponse["message_id"]:
        msg["In-Reply-To"] = reponse["message_id"]
        msg["References"] = reponse["message_id"]
    msg.set_content(reponse["brouillon"])
    return msg.as_bytes()


def deposer(user_id: int, reponse_id: int, fabrique=None) -> str:
    """Dépose le brouillon ; retourne le dossier. CommandeInterdite si le
    réglage est coupé, ErreurUtilisateur si rien à déposer."""
    from boite.imap import CommandeInterdite
    from database.boite_db import lire_reponse
    from shared import config
    from shared.compte_envoi import _compte_complet
    if not config.brouillons_gmail_actifs():   # avant toute connexion
        raise CommandeInterdite("Brouillons Gmail désactivés : réglage BOITE_BROUILLONS_GMAIL absent ou faux.")
    reponse = lire_reponse(user_id, reponse_id)
    if reponse is None:
        raise ErreurUtilisateur("Réponse introuvable.")
    compte = _compte_complet(user_id)
    with Ecriture(compte, fabrique) as ecriture:
        return ecriture.deposer_brouillon(construire(compte, reponse))
