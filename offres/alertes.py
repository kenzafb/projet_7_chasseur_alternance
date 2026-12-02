"""
offres/alertes.py
=================
Alerte des offres de la campagne (D249) : UN message Telegram groupé par
campagne avec les NOUVELLES offres éligibles au-dessus du seuil de chaque
mode (profil, « Notifier les offres à partir de » : Très bien, Bien, Moyen,
Désactivé ; défaut Bien). Titre, entreprise, catégorie, lieu, distance (si
connue), source, lien ; triées par note puis distance ; au plus
LIGNES_MAX lignes. Jamais deux fois la même offre (candidatures.notifiee_le).
Rien n'est envoyé ni postulé.

Une offre pas encore analysée attend la campagne suivante. Une offre
analysée sous le seuil, inéligible ou archivée est marquée vue : baisser le
seuil plus tard ne fait pas revenir les anciennes.
"""

from database.candidatures_db import NON_ANALYSEE, candidature_vers_dict
from database.connexion import SessionLocal
from database.dates import maintenant_utc
from database.models import Candidature
from database.profil_db import lire_profil
from shared import geo
from shared.fiche_offre import categorie_de_la_note
from shared.reglages import note_minimale_notifiee

LIGNES_MAX = 15


def preparer(user_id: int, modes) -> dict:
    """{"offres": [à notifier, triées], "vues": [ids marqués vus sans message]}."""
    db = SessionLocal()
    try:
        a_dire, vues = [], []
        for mode in modes:
            profil = lire_profil(user_id, mode=mode)
            seuil = note_minimale_notifiee(profil)
            points = geo.points_du_profil(profil)
            lignes = (db.query(Candidature).filter(Candidature.user_id == user_id, Candidature.mode == mode,
                                                   Candidature.notifiee_le.is_(None),
                                                   Candidature.verdict != NON_ANALYSEE).all())
            for c in lignes:
                if seuil is None or not c.eligible or c.score is None or c.score < seuil or c.statut == "archive":
                    vues.append(c.id)
                    continue
                d = candidature_vers_dict(c)
                dist = geo.distances(d.get("lieu_geo"), points)
                a_dire.append({"id": c.id, "mode": mode, "titre": c.titre or "?", "entreprise": c.entreprise or "",
                               "score": c.score, "categorie": categorie_de_la_note(c.score), "lieu": c.lieu or "",
                               "km": dist["km"] if dist else None, "distance": dist["texte"] if dist else "",
                               "source": c.source or "", "lien": d.get("lien") or ""})
        a_dire.sort(key=lambda o: (-o["score"], o["km"] is None, o["km"] or 0))
        return {"offres": a_dire, "vues": vues}
    finally:
        db.close()


def texte(offres: list[dict]) -> str:
    """Message groupé (vide sans offre) ; jamais la description de l'offre."""
    if not offres:
        return ""
    n = len(offres)
    lignes = [f"🎯 {n} nouvelle{'s' if n > 1 else ''} offre{'s' if n > 1 else ''} à regarder"]
    for o in offres[:LIGNES_MAX]:
        details = " · ".join(x for x in (o["categorie"], o["lieu"], o["distance"], o["source"]) if x)
        lignes.append(f"• {o['titre']} — {o['entreprise'] or '?'} ({o['mode']})\n  {details}"
                      + (f"\n  {o['lien']}" if o["lien"] else ""))
    if n > LIGNES_MAX:
        lignes.append(f"… et {n - LIGNES_MAX} autre{'s' if n - LIGNES_MAX > 1 else ''} dans l'onglet Offres.")
    lignes.append("Rien n'est envoyé ni postulé : tout se décide dans l'onglet Offres.")
    return "\n".join(lignes)


def marquer(ids) -> int:
    """Offres marquées notifiées (ou vues) maintenant."""
    ids = list(ids)
    if not ids:
        return 0
    db = SessionLocal()
    try:
        n = (db.query(Candidature).filter(Candidature.id.in_(ids), Candidature.notifiee_le.is_(None))
               .update({Candidature.notifiee_le: maintenant_utc()}, synchronize_session=False))
        db.commit()
        return n
    finally:
        db.close()


def notifier(user_id: int, modes, envoyer, log=print) -> int:
    """Prépare, envoie par envoyer(texte) (vrai si parti), marque. Les
    offres du message ne sont marquées que si le message est parti (sinon,
    à la campagne suivante). Retourne le nombre d'offres notifiées."""
    p = preparer(user_id, modes)
    marquer(p["vues"])
    if not p["offres"]:
        log("Offres : aucune nouvelle offre au-dessus du seuil, pas d'alerte.")
        return 0
    if not envoyer(texte(p["offres"])):
        log(f"Offres : alerte non partie, {len(p['offres'])} offre(s) gardée(s) pour la campagne suivante.")
        return 0
    marquer(o["id"] for o in p["offres"])
    log(f"Offres : alerte envoyée, {len(p['offres'])} offre(s).")
    return len(p["offres"])
