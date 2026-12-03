"""
shared/telegram.py
==================
Messages et boutons de la campagne automatique par l'API Bot de Telegram
(D213) : sendMessage, getUpdates, answerCallbackQuery, editMessageReplyMarkup,
editMessageText (avancement, D226). Aucun modèle d'IA, aucun serveur à
ouvrir (interrogation longue).

Un clic ou une commande (/etat, /aide, D226) n'est accepté que si son auteur
ET la conversation sont TELEGRAM_CHAT_ID (conversation privée) ; tout autre
est ignoré. Trop de requêtes (429) : ErreurTelegram.attendre_s dit combien
de secondes attendre, comme Telegram le demande. Le jeton du
bot est dans l'URL de l'API : aucune erreur de requests n'est relayée telle
quelle. Texte brut (pas de mise en forme) : un nom d'entreprise ne peut rien
y injecter.
"""

import os
from dataclasses import dataclass

import requests

from shared.journal import journaliser

LONGUEUR_MAX = 4000      # 4096 acceptés par Telegram
DELAI = 15               # secondes, en plus de l'attente de getUpdates


class ErreurTelegram(Exception):
    """Message sûr : ni jeton, ni URL. attendre_s : délai demandé par
    Telegram (429, trop de requêtes), sinon 0."""

    def __init__(self, message: str, attendre_s: float = 0):
        super().__init__(message)
        self.attendre_s = attendre_s


@dataclass
class Clic:
    id: str
    donnee: str
    message_id: int | None = None


@dataclass
class Commande:
    nom: str                 # « etat », sans barre ni @nom_du_bot


def _poster(url: str, charge: dict, delai: float):
    """Seul accès réseau du module (remplacé dans les tests)."""
    return requests.post(url, json=charge, timeout=delai)


def decouper(texte: str) -> list[str]:
    """Texte en morceaux de LONGUEUR_MAX au plus, coupés entre deux lignes."""
    morceaux, actuel = [], ""
    for ligne in texte.split("\n"):
        ligne = ligne[:LONGUEUR_MAX]
        if actuel and len(actuel) + 1 + len(ligne) > LONGUEUR_MAX:
            morceaux.append(actuel)
            actuel = ligne
        else:
            actuel = f"{actuel}\n{ligne}" if actuel else ligne
    return [*morceaux, actuel]


class Telegram:
    def __init__(self, jeton: str, chat_id: str):
        self._jeton, self.chat_id = jeton, str(chat_id)
        self._suivant = None      # prochain update_id à lire
        self._commandes: list[Commande] = []   # lues avec les clics, pas encore prises

    def _appeler(self, methode: str, charge: dict, attente: float = 0):
        try:
            r = _poster(f"https://api.telegram.org/bot{self._jeton}/{methode}", charge, DELAI + attente)
            corps = r.json()
        except (requests.RequestException, ValueError) as e:
            raise ErreurTelegram(f"Telegram injoignable ({methode} : {type(e).__name__})") from None
        if not (isinstance(corps, dict) and corps.get("ok")):
            detail = str((corps or {}).get("description") if isinstance(corps, dict) else "")[:120]
            attendre = 0
            if isinstance(corps, dict) and corps.get("error_code") == 429:
                try:
                    attendre = float((corps.get("parameters") or {}).get("retry_after") or 5)
                except (TypeError, ValueError):
                    attendre = 5
            raise ErreurTelegram(f"Telegram refuse {methode} : {detail.replace(self._jeton, '***')}", attendre)
        return corps.get("result")

    def envoyer(self, texte: str, boutons=None, silencieux: bool = False) -> int:
        """Envoie le texte (en plusieurs messages s'il est long) ; boutons, une
        ligne de [(texte, donnée)], sous le dernier. Retourne son identifiant.
        silencieux : sans sonnerie (disable_notification, heures calmes D258)."""
        morceaux = decouper(texte)
        resultat = None
        for i, morceau in enumerate(morceaux):
            charge = {"chat_id": self.chat_id, "text": morceau, "disable_web_page_preview": True}
            if silencieux:
                charge["disable_notification"] = True
            if boutons and i == len(morceaux) - 1:
                charge["reply_markup"] = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in boutons]]}
            resultat = self._appeler("sendMessage", charge)
        return int((resultat or {}).get("message_id") or 0)

    def clics(self, attente: int = 0) -> list[Clic]:
        """Clics reçus depuis le dernier appel, de la bonne personne seulement ;
        les commandes lues en même temps attendent prendre_commandes().
        attente : secondes d'interrogation longue."""
        charge = {"timeout": attente, "allowed_updates": ["callback_query", "message"]}
        if self._suivant is not None:
            charge["offset"] = self._suivant
        out = []
        for maj in self._appeler("getUpdates", charge, attente) or []:
            self._suivant = int(maj["update_id"]) + 1
            if (m := maj.get("message")) is not None:
                if commande := self._commande(m):
                    self._commandes.append(commande)
                continue
            q = maj.get("callback_query")
            if not q:
                continue
            auteur = str((q.get("from") or {}).get("id") or "")
            chat = str(((q.get("message") or {}).get("chat") or {}).get("id") or "")
            if auteur != self.chat_id or chat != self.chat_id:
                journaliser("[Telegram] Clic ignoré : il ne vient pas de TELEGRAM_CHAT_ID.")
                continue
            out.append(Clic(str(q.get("id") or ""), str(q.get("data") or ""),
                            (q.get("message") or {}).get("message_id")))
        return out

    def _commande(self, message: dict) -> Commande | None:
        """« /etat » ou « /etat@nom_du_bot » de TELEGRAM_CHAT_ID ; None sinon."""
        texte = str(message.get("text") or "").strip()
        if not texte.startswith("/"):
            return None
        auteur = str((message.get("from") or {}).get("id") or "")
        chat = str((message.get("chat") or {}).get("id") or "")
        if auteur != self.chat_id or chat != self.chat_id:
            journaliser("[Telegram] Commande ignorée : elle ne vient pas de TELEGRAM_CHAT_ID.")
            return None
        return Commande(texte[1:].split()[0].split("@")[0].lower()[:32])

    def prendre_commandes(self) -> list[Commande]:
        commandes, self._commandes = self._commandes, []
        return commandes

    def confirmer_lecture(self):
        """Dit à Telegram que les clics lus le sont : ils ne reviendront pas au
        prochain lancement (avant une extinction)."""
        if self._suivant is not None:
            self._appeler("getUpdates", {"timeout": 0, "offset": self._suivant, "limit": 1,
                                         "allowed_updates": ["callback_query", "message"]})

    def accuser(self, clic: Clic, texte: str = ""):
        self._appeler("answerCallbackQuery", {"callback_query_id": clic.id, "text": texte[:190]})

    def modifier(self, message_id: int, texte: str):
        """Remplace le texte d'un message déjà envoyé (sans boutons). Le même
        texte qu'avant n'est pas une erreur."""
        try:
            self._appeler("editMessageText", {"chat_id": self.chat_id, "message_id": message_id,
                                              "text": decouper(texte)[0], "disable_web_page_preview": True})
        except ErreurTelegram as e:
            if "not modified" not in str(e):
                raise

    def retirer_boutons(self, message_id: int):
        self._appeler("editMessageReplyMarkup", {"chat_id": self.chat_id, "message_id": message_id,
                                                 "reply_markup": {"inline_keyboard": []}})


def depuis_env() -> Telegram | None:
    """Client d'après TELEGRAM_BOT_TOKEN et TELEGRAM_CHAT_ID ; None si l'une
    manque. ErreurTelegram si l'identifiant n'est pas celui d'une personne."""
    jeton, chat = (os.getenv(v, "").strip() for v in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"))
    if not (jeton and chat):
        return None
    if not (chat.isascii() and chat.isdigit()):
        raise ErreurTelegram("TELEGRAM_CHAT_ID doit être ton identifiant personnel (un nombre positif), pas un groupe.")
    return Telegram(jeton, chat)
