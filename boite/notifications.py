"""
boite/notifications.py
======================
Telegram (D227) : message immédiat pour une réponse positive (entretien),
bilan des autres pour le message de fin de campagne. Jamais le texte du
mail : l'entreprise, le mode, la catégorie et la phrase qui la justifie.

Pas encore branché dans la campagne ni dans le minuteur : activé après
validation de la mesure sur la vraie boîte.
"""

from boite.tri import LIBELLES
from shared.telegram import ErreurTelegram

MODES = {"alternance": "alternance", "stage": "stage", "job": "job"}


def _court(texte: str, n: int = 200) -> str:
    t = " ".join((texte or "").split())
    return t if len(t) <= n else t[:n - 1] + "…"


def immediates(decisions: list[dict]) -> list[str]:
    """Un message par réponse positive rattachée à une seule candidature."""
    return [f"🎉 Réponse positive : {d.get('nom') or '?'} ({MODES.get(d['mode'], d['mode'])})\n"
            f"« {_court(d['justification'])} »\nBrouillon de réponse dans l'onglet Réponses."
            for d in decisions if d.get("categorie") == "positive" and d.get("mode") and d.get("etat") != "a_trier"]


def bilan(decisions: list[dict]) -> str:
    """Ligne du bilan de fin de campagne ; vide sans réponse nouvelle."""
    if not decisions:
        return ""
    compte = {}
    for d in decisions:
        if d["type"] == "humaine" and d.get("categorie") != "positive":
            cle = "à trier à la main" if d["etat"] == "a_trier" else LIBELLES.get(d["categorie"], "autre")
        elif d["type"] != "humaine":
            cle = {"bounce": "bounce", "automatique": "réponse automatique"}[d["type"]]
        else:
            cle = "positive"
        compte[cle] = compte.get(cle, 0) + 1
    return "📬 Boîte : " + ", ".join(f"{n} {k}" for k, n in sorted(compte.items()))


def envoyer_immediates(decisions: list[dict], telegram) -> int:
    envoyes = 0
    for texte in immediates(decisions):
        try:
            telegram.envoyer(texte)
            envoyes += 1
        except ErreurTelegram:
            pass
    return envoyes
