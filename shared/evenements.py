"""
shared/evenements.py
====================
Notifications tirées de la base (D274), appelées par le planificateur après
chaque relevé de la boîte et chaque recherche de la nuit :

- **nouvelles actions** (D280, boite/a_faire.py) : une seule notification
  après le relevé, seulement s'il y en a de nouvelles, avec leur type et le
  nom des entreprises ; un rappel à 18 h s'il en reste d'ouvertes (rappel) ;
- **offre au-dessus du seuil** du mode (Paramètres, envoi programmé :
  9 très bonnes, 5 correctes ou mieux), regroupées par mode.

Aux heures calmes (22 h à 7 h, D278) le planificateur ne les appelle pas :
ce qui arrive la nuit part dans la notification regroupée de 7 h (matin).
Chaque élément n'est signalé qu'une fois (notifiee_le), et seulement s'il
est récent (RECENT) : rien d'ancien ne ressort au premier lancement. Un type
coupé dans Paramètres est quand même marqué : le rallumer ne réveille pas
le passé. Jamais le contenu d'un mail ; le nom des entreprises seulement
pour les actions (D280, chiffré de bout en bout par Web Push).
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
    return notifier(user_id, notif)


class RappelNonParti(Exception):
    """Aucun appareil joint, faute de réseau : à refaire (D292)."""


A_FAIRE = "a-faire"           # ancre de la liste « À faire » (D280)
NOMS_MAX = 4                  # entreprises citées par type, puis « et n autres »


def _texte_actions(actions: list[dict]) -> str:
    """« Répondre : Delta, Gamma. Postuler sur le site : Beta. »"""
    from boite.a_faire import TYPES
    parties = []
    for t, libelle in TYPES.items():
        noms = list(dict.fromkeys(a["entreprise"] or "?" for a in actions if a["type"] == t))
        if noms:
            reste = len(noms) - NOMS_MAX
            parties.append(f"{libelle} : {', '.join(noms[:NOMS_MAX])}" + (f" et {reste} autre(s)" if reste > 0 else ""))
    return ". ".join(parties) + "."


def _page(actions: list[dict]) -> str:
    modes = {a["mode"] for a in actions if a["mode"]}
    return f"/{next(iter(modes)) if len(modes) == 1 else 'stage'}#{A_FAIRE}"


def actions(user_id: int, maintenant: datetime | None = None, notifier=_notifier) -> int:
    """Actions nouvelles depuis la dernière notification (D280) : une seule
    notification, avec leur type et les entreprises. Retourne leur nombre."""
    from database import boite_db
    from database.connexion import SessionLocal
    from database.models import ReponseMail
    from shared.notifications import Notification
    maintenant = (maintenant or datetime.now(UTC)).astimezone(UTC)   # SQLite : comparaisons en UTC
    nouvelles = [a for a in boite_db.actions_ouvertes(user_id) if not a["notifiee"]]
    with SessionLocal() as db:
        lignes = {r.id: r for r in db.query(ReponseMail).filter(ReponseMail.user_id == user_id,
                                                                 ReponseMail.notifiee_le.is_(None))}
        nouvelles = [a for a in nouvelles if a["id"] in lignes and _utc(lignes[a["id"]].recu_le) >= maintenant - RECENT]
        for r in lignes.values():       # vues : rien d'ancien ne ressortira (y compris sans action)
            if _utc(r.recu_le) >= maintenant - RECENT:
                r.notifiee_le = maintenant
        db.commit()
    if not nouvelles:
        return 0
    n = len(nouvelles)
    notifier(user_id, Notification("reponse_action", "1 action à faire" if n == 1 else f"{n} actions à faire",
                                   _texte_actions(nouvelles), _page(nouvelles), etiquette="reponse_action"))
    return n


reponses = actions        # ancien nom, appelé par le planificateur


def rappel(user_id: int, notifier=_notifier) -> int:
    """Rappel de 18 h (D280) : les actions encore ouvertes, s'il en reste.
    Lève RappelNonParti si aucun appareil n'a pu être joint faute de réseau :
    le planificateur le refait quand la connexion revient (D292)."""
    from database import boite_db
    from shared.notifications import Notification
    ouvertes = boite_db.actions_ouvertes(user_id)
    if not ouvertes:
        return 0
    n = len(ouvertes)
    bilan = notifier(user_id, Notification("reponse_action", "Encore 1 action à faire" if n == 1
                                           else f"Encore {n} actions à faire", _texte_actions(ouvertes),
                                           _page(ouvertes), etiquette="rappel_actions"))
    if getattr(bilan, "sans_reseau", False):
        raise RappelNonParti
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
        notifier(user_id, Notification("offre_seuil", "Nouvelle offre" if n == 1 else "Nouvelles offres", texte,
                                       f"/{mode}#offres",
                                       etiquette=f"offre_seuil-{mode}"))
    return signalees


def matin(user_id: int, quand: datetime | None = None, lignes=(), notifier=_notifier) -> int:
    """Notification regroupée de 7 h (D278), à la fin des heures calmes : ce
    qui a attendu la nuit (listes à valider, réponses, offres) en une seule.
    lignes : [(type, texte, url)] de l'envoi programmé. Un type coupé dans
    Paramètres n'y figure pas. Retourne le nombre de lignes envoyées."""
    from shared.notifications import Notification, types_coupes
    recues: list[tuple[str, str, str]] = list(lignes)

    def garder(_uid, n):
        recues.append((n.type, n.texte, n.url))
    actions(user_id, quand, notifier=garder)
    offres(user_id, quand, notifier=garder)
    coupes = types_coupes(user_id)
    recues = [x for x in recues if x[0] not in coupes]
    if not recues:
        return 0
    titre = "Liste à valider" if all(t == "liste_prete" for t, _, _ in recues) else "Pendant la nuit"
    notifier(user_id, Notification("regroupee", titre, " ".join(t for _, t, _ in recues), recues[0][2],
                                   etiquette="regroupee"))
    return len(recues)
