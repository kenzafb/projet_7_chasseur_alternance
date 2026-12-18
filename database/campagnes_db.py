"""
database/campagnes_db.py
========================
Campagnes automatiques (D213) : une ligne par lancement, avec son bilan par
mode et son journal, relus dans l'interface.
"""

from database.connexion import SessionLocal
from database.dates import JOUR_HEURE, depuis_base, en_texte, fuseau_affichage, maintenant_affichage, maintenant_utc
from database.models import Campagne


def interrompre_restees(user_id: int) -> list[dict]:
    """Campagnes restées « en cours » (processus tué, PC éteint ou redémarré
    en pleine campagne) : passées « interrompue » et rendues pour être
    signalées (D226) : {debut (heure d'affichage), derniere (dernière ligne
    du journal), bilan}. L'appelant tient le verrou de la campagne."""
    db = SessionLocal()
    try:
        restees = db.query(Campagne).filter_by(user_id=user_id, etat="en_cours").order_by(Campagne.id).all()
        out = [{"debut": depuis_base(c.debut).astimezone(fuseau_affichage()) if c.debut else None,
                "derniere": ((c.journal or "").strip().splitlines() or [""])[-1], "bilan": c.bilan or {}}
               for c in restees]
        for c in restees:
            c.etat, c.fin = "interrompue", maintenant_utc()
        db.commit()
        return out
    finally:
        db.close()


def ouvrir(user_id: int) -> int:
    """Nouvelle campagne « en cours ». Celles restées en cours (processus tué)
    passent « interrompue » : l'appelant tient le verrou de la campagne."""
    db = SessionLocal()
    try:
        db.query(Campagne).filter_by(user_id=user_id, etat="en_cours").update(
            {"etat": "interrompue", "fin": maintenant_utc()})
        c = Campagne(user_id=user_id, debut=maintenant_utc(), etat="en_cours", bilan={}, journal="")
        db.add(c)
        db.commit()
        return c.id
    finally:
        db.close()


def noter(campagne_id: int, message: str):
    """Ajoute une ligne au journal, sans relire ce qui y est déjà."""
    ligne = f"{maintenant_affichage().strftime('%H:%M:%S')} {message}\n"
    db = SessionLocal()
    try:
        db.query(Campagne).filter_by(id=campagne_id).update(
            {Campagne.journal: Campagne.journal + ligne}, synchronize_session=False)
        db.commit()
    finally:
        db.close()


def enregistrer_bilan(campagne_id: int, bilan: dict, etat: str | None = None):
    """Bilan par mode ; etat : fin de la campagne."""
    valeurs = {"bilan": bilan}
    if etat:
        valeurs.update(etat=etat, fin=maintenant_utc())
    db = SessionLocal()
    try:
        db.query(Campagne).filter_by(id=campagne_id).update(valeurs)
        db.commit()
    finally:
        db.close()


def derniere(user_id: int) -> dict | None:
    db = SessionLocal()
    try:
        c = db.query(Campagne).filter_by(user_id=user_id).order_by(Campagne.id.desc()).first()
        return None if c is None else {
            "debut": en_texte(c.debut, JOUR_HEURE), "fin": en_texte(c.fin, JOUR_HEURE) if c.fin else "",
            "etat": c.etat, "bilan": c.bilan or {}, "journal": c.journal or ""}
    finally:
        db.close()


def rendements(user_id: int, nuits: int = 5) -> dict[str, tuple[int, int]]:
    """Rendement mesuré par mode sur les `nuits` dernières campagnes finies
    (D277) : {mode: (adresses trouvées, minutes de recherche)}, cumulés. Les
    campagnes en cours ou interrompues ne comptent pas."""
    db = SessionLocal()
    try:
        faites = (db.query(Campagne).filter(Campagne.user_id == user_id, Campagne.etat.in_(("terminee", "arretee")))
                  .order_by(Campagne.id.desc()).limit(nuits).all())
        out: dict[str, tuple[int, int]] = {}
        for c in faites:
            for mode, b in (c.bilan or {}).items():
                if isinstance(b, dict) and isinstance(b.get("duree_min"), int) and b["duree_min"] > 0:
                    t, d = out.get(mode, (0, 0))
                    out[mode] = (t + int(b.get("emails_trouves") or 0), d + b["duree_min"])
        return out
    finally:
        db.close()
