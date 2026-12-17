"""
shared/evenements.py
====================
Notifications tirées de la base (D274), appelées par le planificateur après
chaque relevé de la boîte et chaque recherche de la nuit :

- **réponse qui demande une action** (boite.a_traiter.demande_action) :
  regroupées, une notification par heure au plus et par compte ;
- **offre au-dessus du seuil** du mode (Paramètres, envoi programmé :
  9 très bonnes, 5 correctes ou mieux), regroupées par mode.

Chaque élément n'est signalé qu'une fois (notifiee_le), et seulement s'il
est récent (RECENT) : rien d'ancien ne ressort au premier lancement. Un type
coupé dans Paramètres est quand même marqué : le rallumer ne réveille pas
le passé. Le texte reste neutre : jamais le contenu d'un mail ni le nom
d'une entreprise.
"""

from datetime import UTC, datetime, timedelta

RECENT = timedelta(days=2)
UNE_HEURE = timedelta(hours=1)


def _utc(d: datetime | None) -> datetime | None:
    if d is not None and d.tzinfo is None:
        return d.replace(tzinfo=UTC)
    return d


def _notifier(user_id, notif):
    from shared.notifications import notifier
    notifier(user_id, notif)


def reponses(user_id: int, maintenant: datetime | None = None, notifier=_notifier) -> int:
    """Réponses récentes qui demandent une action, pas encore signalées :
    une notification groupée, au plus une par heure. Retourne le nombre signalé."""
    from boite.a_traiter import demande_action
    from database.connexion import SessionLocal
    from database.models import ReponseMail
    from shared.notifications import Notification
    maintenant = (maintenant or datetime.now(UTC)).astimezone(UTC)   # SQLite : comparaisons en UTC
    with SessionLocal() as db:
        derniere = db.query(ReponseMail.notifiee_le).filter(ReponseMail.user_id == user_id,
                                                            ReponseMail.notifiee_le.isnot(None)) \
            .order_by(ReponseMail.notifiee_le.desc()).first()
        if derniere and maintenant - _utc(derniere[0]) < UNE_HEURE:
            return 0
        nouvelles = [r for r in db.query(ReponseMail).filter(ReponseMail.user_id == user_id,
                                                              ReponseMail.notifiee_le.is_(None),
                                                              ReponseMail.recu_le >= maintenant - RECENT)
                     if demande_action(r)]
        if not nouvelles:
            return 0
        modes = {r.mode for r in nouvelles if r.mode}
        for r in nouvelles:
            r.notifiee_le = maintenant
        db.commit()
    n = len(nouvelles)
    page = next(iter(modes)) if len(modes) == 1 else "stage"
    notifier(user_id, Notification("reponse_action", "Chasseur",
                                   "1 réponse demande une action." if n == 1 else f"{n} réponses demandent une action.",
                                   f"/{page}#candidatures", etiquette="reponse_action"))
    return n


def offres(user_id: int, maintenant: datetime | None = None, notifier=_notifier) -> dict[str, int]:
    """Offres récentes notées au moins au seuil de leur mode, pas encore
    signalées : une notification par mode. Retourne {mode: nombre}."""
    from database.connexion import SessionLocal
    from database.models import Candidature
    from shared import programmation
    from shared.notifications import Notification
    maintenant = (maintenant or datetime.now(UTC)).astimezone(UTC)   # SQLite : comparaisons en UTC
    signalees: dict[str, int] = {}
    with SessionLocal() as db:
        lignes = db.query(Candidature).filter(Candidature.user_id == user_id, Candidature.notifiee_le.is_(None),
                                              Candidature.date_trouvee >= maintenant - RECENT,
                                              Candidature.score > 0).all()
        seuils: dict[str, int] = {}
        for c in lignes:
            if c.mode not in seuils:
                seuils[c.mode] = programmation.lire(user_id, c.mode)["seuil_offres"]
            if (c.score or 0) >= seuils[c.mode] and c.statut != "archive":
                signalees[c.mode] = signalees.get(c.mode, 0) + 1
                c.notifiee_le = maintenant
        db.commit()
    for mode, n in signalees.items():
        qualite = "très bonne" if programmation.lire(user_id, mode)["seuil_offres"] >= 9 else "bonne"
        texte = (f"1 nouvelle offre {qualite} en {mode}." if n == 1
                 else f"{n} nouvelles offres {qualite}s en {mode}.")
        notifier(user_id, Notification("offre_seuil", "Chasseur", texte, f"/{mode}#offres",
                                       etiquette=f"offre_seuil-{mode}"))
    return signalees
