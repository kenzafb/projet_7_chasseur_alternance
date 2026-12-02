"""
boite/lancement.py
==================
Relevé complet de la boîte (D240), le même partout : scripts/boite.py
--appliquer (à la main ou par le minuteur chasseur-boite, toutes les
heures) et le début de chaque campagne.

  1. relevé en lecture seule (boite.releve) ;
  2. s'il y a du nouveau : sauvegarde de la base, puis écriture en une
     transaction (boite_db.appliquer) ;
  3. relances proposées (D238), jamais envoyées ;
  4. Telegram : un message pour une réponse positive ou un entretien, pour
     une action à faire (lien, adresse donnée), pour une relance proposée.
     Jamais le texte d'un mail.
"""

import sqlite3
from datetime import datetime
from pathlib import Path

from shared import config
from shared.erreurs import ErreurUtilisateur

VERROU_BOITE = "boite_{}"


def chemin_sqlite() -> Path | None:
    url = config.DATABASE_URL
    return Path(url.removeprefix("sqlite:///")) if url.startswith("sqlite:///") else None


def sauvegarder_base(dossier: Path | None = None, etiquette: str = "boite") -> Path:
    """Copie cohérente de la base SQLite (API de sauvegarde de SQLite)."""
    source = chemin_sqlite()
    if source is None:
        raise ErreurUtilisateur("Sauvegarde prévue pour SQLite seulement : --appliquer refusé.")
    dossier = dossier or config.DATA_DIR / "sauvegardes"
    dossier.mkdir(parents=True, exist_ok=True)
    cible = dossier / f"{source.stem}_avant_{etiquette}_{datetime.now():%Y%m%d-%H%M%S}.db"
    src, dst = sqlite3.connect(source), sqlite3.connect(cible)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return cible


def messages_actions(decisions: list[dict]) -> list[str]:
    """Un message par réponse rattachée qui donne une action à faire."""
    out = []
    for d in decisions:
        acts = [a for a in d.get("actions") or [] if not a.get("faite")]
        if not acts or not d.get("entreprise_id"):
            continue
        lignes = []
        for a in acts:
            if a["type"] == "adresse":
                lignes.append(f"✉️ adresse de recrutement donnée : {a['valeur']} (visée au prochain envoi, rien n'est envoyé)")
            elif a["type"] == "lien":
                lignes.append(f"🔗 site carrières : {a['valeur']}")
            else:
                lignes.append("🔗 site carrières cité sans lien" + (f" : voir {a['valeur']}" if a["valeur"] else ""))
        out.append(f"📌 À faire pour {d.get('nom') or '?'} ({d.get('mode')}) :\n" + "\n".join(lignes))
    return out


def notifier(user_id: int, decisions: list[dict], telegram, journal=print) -> int:
    """Réponses positives et entretiens, actions à faire, relances proposées."""
    from boite import relances
    from boite.notifications import immediates
    from shared.telegram import ErreurTelegram
    n = 0
    for texte in immediates(decisions) + messages_actions(decisions):
        try:
            telegram.envoyer(texte)
            n += 1
        except ErreurTelegram as e:
            journal(f"⚠️  Telegram : {e}")
            return n
    return n + relances.notifier(user_id, telegram)


def relever_et_appliquer(user_id: int, *, telegram=None, journal=print, fabrique=None, avec_ia: bool = True,
                         depuis_jours: int | None = None, maintenant=None) -> dict:
    """Relevé, écriture, relances proposées, Telegram. Retourne
    {"decisions", "bilan", "sauvegarde", "relances", "alertes"}. Lève
    ErreurImap ou ErreurUtilisateur (boîte injoignable, compte absent)."""
    from boite import relances
    from boite.releve import relever
    from database import boite_db
    resultat = relever(user_id, fabrique=fabrique, depuis_jours=depuis_jours, avec_ia=avec_ia, journal=journal,
                       maintenant=maintenant)
    decisions = resultat["decisions"]
    sortie = {"decisions": decisions, "bilan": None, "sauvegarde": None, "relances": [],
              "alertes": resultat["alertes"]}
    if decisions:
        sortie["sauvegarde"] = sauvegarder_base()
        sortie["bilan"] = boite_db.appliquer(user_id, decisions)
    sortie["relances"] = relances.proposer(user_id, maintenant=maintenant, avec_ia=avec_ia, journal=journal)
    if telegram is not None:
        notifier(user_id, decisions, telegram, journal)
    return sortie


def au_debut_de_campagne(user_id: int, telegram, journal) -> str:
    """Relevé au lancement d'une campagne : jamais bloquant. Retourne une
    ligne de bilan pour le journal ("" si rien)."""
    from boite.imap import ErreurImap
    from shared.verrous import Verrou
    verrou = Verrou(VERROU_BOITE.format(user_id))
    if not verrou.prendre():
        return "Boîte : relevé déjà en cours ailleurs, pas de relevé en début de campagne."
    try:
        r = relever_et_appliquer(user_id, telegram=telegram, journal=journal)
    except (ErreurImap, ErreurUtilisateur, OSError) as e:
        return f"Boîte : relevé impossible ({e}) ; la campagne continue."
    except Exception as e:   # compte d'envoi illisible, IA, base... : jamais bloquant
        return f"Boîte : relevé impossible ({type(e).__name__}) ; la campagne continue."
    finally:
        verrou.liberer()
    b = r["bilan"] or {}
    return (f"Boîte : {len(r['decisions'])} nouveau(x) mail(s) rattaché(s), {b.get('statuts', 0)} statut(s) changé(s), "
            f"{len(r['relances'])} relance(s) proposée(s).")
