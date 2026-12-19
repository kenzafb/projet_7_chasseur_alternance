"""
boite/lire_mail.py
==================
« Lire le mail » (D288) : le texte d'un mail reçu, lu dans Gmail au moment
où la personne l'ouvre, quand la base n'en garde pas (mail automatique,
repris d'avant, D287). Lecture seule : EXAMINE du dossier « Tous les
messages », recherche par Message-ID, BODY.PEEK (jamais marqué lu) ; le
texte est rendu à la page et jamais enregistré. Rien ne change à ce qui
est conservé.
"""
from __future__ import annotations

from boite import mail
from boite.imap import ErreurImap, Lecture
from shared.erreurs import ErreurUtilisateur

INJOIGNABLE = "Gmail ne répond pas : le texte n'a pas pu être lu. Réessaie dans un moment, ou ouvre Gmail."


def texte_du_mail(user_id: int, reponse_id: int, *, fabrique=None) -> dict:
    """{"texte", "source"} : celui de la base ("base"), sinon lu dans Gmail
    ("gmail"). ErreurUtilisateur avec un message clair sinon."""
    from boite.libelles import _retrouver, vrai_message_id
    from database.boite_db import ligne_reponse
    from shared.compte_envoi import _compte_complet
    r = ligne_reponse(user_id, reponse_id)
    if r is None:
        raise ErreurUtilisateur("Mail introuvable.")
    if r["texte"]:
        return {"texte": r["texte"], "source": "base"}
    if not vrai_message_id(r["message_id"]):
        raise ErreurUtilisateur("Ce mail n'a pas d'identifiant : lis-le dans Gmail.")
    try:
        compte = _compte_complet(user_id)
    except ErreurUtilisateur:
        raise ErreurUtilisateur("Gmail n'est pas connecté (Paramètres) : lis le mail dans Gmail.") from None
    try:
        with Lecture(compte, fabrique) as lecture:
            dossier = lecture.dossiers_speciaux().get("\\All")
            if not dossier:
                raise ErreurUtilisateur("Dossier « Tous les messages » introuvable dans Gmail : lis le mail dans Gmail.")
            lecture.examiner(dossier)
            uids = _retrouver(lecture, [r["message_id"]]).get(r["message_id"], [])
            if not uids:
                raise ErreurUtilisateur("Ce mail n'est plus dans Gmail (supprimé ?).")
            octets = lecture.messages(uids[:1]).get(uids[0], b"")
    except (ErreurImap, OSError):
        raise ErreurUtilisateur(INJOIGNABLE) from None
    texte = mail.texte(mail.lire(octets)) if octets else ""
    if not texte:
        raise ErreurUtilisateur("Ce mail n'a pas de texte lisible (image ou pièce jointe seulement) : ouvre-le dans Gmail.")
    return {"texte": texte, "source": "gmail"}
