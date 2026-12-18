"""
boite/brouillons.py
===================
Brouillon de réponse déposé dans le dossier Brouillons de Gmail (IMAP
APPEND, D229, D267), dans le fil du mail reçu (In-Reply-To, References).
C'est la seule écriture de ce module dans la boîte, refusée tant que
BOITE_BROUILLONS_GMAIL n'est pas activé. Le brouillon n'est jamais envoyé :
il attend dans Gmail, à relire.

Jamais deux brouillons pour le même mail (D267) :
  - en base : reponses.brouillon_gmail_le, posé après le dépôt ; un mail
    déjà servi n'est plus jamais déposé, même si le brouillon a été envoyé,
    modifié ou supprimé dans Gmail depuis ;
  - dans Gmail : avant chaque dépôt, recherche en lecture seule (EXAMINE,
    SEARCH HEADER In-Reply-To) dans les Brouillons ; trouvé (dépôt fait mais
    pas noté en base, brouillon écrit à la main) : noté, rien de déposé.

Automatique au relevé, et seulement là (D280 : plus de dépôt ni
d'édition dans l'application) : chaque action ouverte qui en appelle un,
  - répondre : le texte proposé par le tri, à l'expéditeur ;
  - écrire à une autre adresse : la candidature du mode (objet, texte et
    pièces jointes du profil) à l'adresse donnée, dans le fil du mail reçu.
"""

from datetime import datetime, timezone
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from boite.imap import Ecriture, Lecture, chaine
from shared.erreurs import ErreurUtilisateur
from shared.smtp import _une_ligne


def _rien(*_a, **_k):
    pass


def dans_un_fil(message_id: str) -> bool:
    """Vrai Message-ID d'un mail reçu (pas un identifiant fabriqué par le Chasseur)."""
    return (message_id or "").startswith("<") and "@chasseur>" not in message_id


def construire_candidature(compte: dict, reponse: dict, profil: dict) -> bytes:
    """Brouillon « écrire à une autre adresse » : la candidature du mode,
    pièces jointes comprises, à l'adresse donnée, dans le fil du mail reçu."""
    from shared.smtp import construire_message
    from spontanees.envoi import charger_pieces_jointes, objet_et_corps
    objet, corps = objet_et_corps(profil, reponse["mode"])       # ErreurUtilisateur : balise vide
    pieces = charger_pieces_jointes(profil.get("pieces_jointes", []), log_fn=_rien)
    msg = construire_message(compte, [reponse["adresse_action"]], objet, corps, pieces)
    if dans_un_fil(reponse.get("message_id", "")):
        msg["In-Reply-To"] = msg["References"] = reponse["message_id"]
    return msg.as_bytes()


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
    if dans_un_fil(reponse.get("message_id", "")):
        msg["In-Reply-To"] = reponse["message_id"]
        msg["References"] = reponse["message_id"]
    msg.set_content(reponse["brouillon"])
    return msg.as_bytes()


def deja_dans_gmail(lecture: Lecture, dossier: str, message_id: str) -> bool:
    """Un brouillon de la boîte répond-il déjà à ce mail ? (lecture seule)"""
    if not dans_un_fil(message_id):
        return False
    lecture.examiner(dossier)
    return bool(lecture.chercher(f"HEADER In-Reply-To {chaine(message_id)}"))


def _noter(user_id: int, reponse_id: int):
    from database.boite_db import noter_brouillon_gmail
    noter_brouillon_gmail(user_id, reponse_id, datetime.now(timezone.utc))


def _deposer_liste(user_id: int, reponses: list[dict], fabrique=None, journal=_rien) -> dict:
    """{"deposes", "deja_dans_gmail", "dossier"} : une connexion de lecture
    (brouillons existants) et une d'écriture (APPEND) pour toute la liste."""
    from boite.imap import CommandeInterdite, ErreurImap
    from shared import config
    from shared.compte_envoi import _compte_complet
    if not config.brouillons_gmail_actifs():   # avant toute connexion
        raise CommandeInterdite("Brouillons Gmail désactivés : réglage BOITE_BROUILLONS_GMAIL absent ou faux.")
    bilan = {"deposes": 0, "deja_dans_gmail": 0, "dossier": ""}
    if not reponses:
        return bilan
    compte = _compte_complet(user_id)
    with Lecture(compte, fabrique) as lecture, Ecriture(compte, fabrique) as ecriture:
        dossier = lecture.dossiers_speciaux().get("\\Drafts")
        if not dossier:
            raise ErreurImap("Dossier des brouillons introuvable sur le serveur.")
        bilan["dossier"] = dossier.strip('"')
        from database.profil_db import lire_profil
        for r in reponses:
            qui = r.get("entreprise") or r["expediteur"]
            if deja_dans_gmail(lecture, dossier, r["message_id"]):
                _noter(user_id, r["id"])
                bilan["deja_dans_gmail"] += 1
                journal(f"  ✉️  brouillon déjà dans Gmail : {qui} (noté, rien de déposé)")
                continue
            if r.get("type_action") == "ecrire":
                try:
                    message = construire_candidature(compte, r, lire_profil(user_id, mode=r["mode"]))
                except ErreurUtilisateur as e:
                    bilan.setdefault("impossibles", 0)
                    bilan["impossibles"] += 1
                    journal(f"  ⚠️  brouillon de candidature impossible pour {qui} : {e}")
                    continue
            else:
                message = construire(compte, r)
            ecriture.deposer_brouillon(message)
            _noter(user_id, r["id"])
            bilan["deposes"] += 1
            journal(f"  ✉️  brouillon déposé dans Gmail : {qui}")
    return bilan


def deposer_en_attente(user_id: int, fabrique=None, journal=_rien) -> dict:
    """Relevé : brouillons des réponses qui en appellent une, pas encore
    déposés. {"deposes", "deja_dans_gmail", "dossier"}."""
    from database.boite_db import brouillons_a_deposer
    return _deposer_liste(user_id, brouillons_a_deposer(user_id), fabrique, journal)
