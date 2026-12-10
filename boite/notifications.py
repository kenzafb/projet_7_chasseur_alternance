"""
boite/notifications.py
======================
Telegram (D229, D242). À chaque relevé (minuteur, début de campagne) : UN
message groupé pour les nouveaux mails qui demandent une action de ma part
(réponse positive ou entretien, demande d'informations, « à répondre »,
redirection, action à faire, « à trier à la main ») et les relances
proposées ; jamais pour un bounce, un refus ou une réponse automatique sans
action ; jamais deux fois pour le même mail (reponses.notifiee_le). Jamais
le texte du mail : l'entreprise, le mode, la catégorie et l'action.

Branché (D240) : relevé au début de chaque campagne et par le minuteur
chasseur-boite (boite/lancement.py).
"""

from boite.tri import LIBELLES
from shared.telegram import ErreurTelegram

MODES = {"alternance": "alternance", "stage": "stage", "job": "job"}


def _court(texte: str, n: int = 200) -> str:
    t = " ".join((texte or "").split())
    return t if len(t) <= n else t[:n - 1] + "…"


def immediates(decisions: list[dict]) -> list[str]:
    """Un message par réponse positive rattachée à une seule candidature."""
    return [f"🎉 Réponse positive ou entretien : {d.get('nom') or '?'} ({MODES.get(d['mode'], d['mode'])})\n"
            f"« {_court(d['justification'])} »\nBrouillon de réponse dans Candidatures, « À traiter »."
            for d in decisions if d.get("mode") and d.get("etat") != "a_trier"
            and (d.get("categorie") == "positive" or d.get("statut_apres") == "entretien")]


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


# ─── Message groupé du relevé (D242) ──────────────────────────────────────────
ACTIONS_PAR_CATEGORIE = {"positive": "répondre pour convenir d'un moment", "demande_infos": "répondre à la demande",
                         "redirection": "suivre la redirection"}


def _actions_restantes(r) -> list[dict]:
    return [a for a in r.actions or [] if not a.get("faite")]


def demande_action(r) -> bool:
    """La réponse (ligne de reponses) demande-t-elle quelque chose de moi ?"""
    if r.type == "bounce" or (r.type == "humaine" and r.categorie == "refus"):
        return False
    if r.etat == "a_trier":
        return True
    if r.etat == "repondue":
        return bool(_actions_restantes(r))
    if r.type == "humaine" and (r.categorie in ACTIONS_PAR_CATEGORIE or r.statut_apres in ("a_repondre", "entretien")):
        return True
    return bool(_actions_restantes(r))


def ligne(r, nom: str) -> str:
    """« Entreprise (mode) : catégorie → action », sans le texte du mail."""
    categorie, quoi = categorie_et_actions(r)
    qui = f"{nom or '?'} ({r.mode})" if r.mode else "Candidature à choisir"
    return f"• {qui} : {categorie} → {' ; '.join(quoi)}"


def categorie_et_actions(r) -> tuple[str, list[str]]:
    """(catégorie lisible, actions à faire) d'une réponse : sert au message
    groupé et à l'export du suivi (D253)."""
    if r.etat == "a_trier":
        categorie, quoi = "à trier à la main", ["choisir la candidature ou la catégorie"]
    else:
        categorie = "réponse automatique" if r.type == "automatique" else LIBELLES.get(r.categorie, "autre")
        quoi = []
        if r.type == "humaine" and r.categorie in ACTIONS_PAR_CATEGORIE:
            quoi.append(ACTIONS_PAR_CATEGORIE[r.categorie] + (" (brouillon prêt)" if r.brouillon else ""))
        elif r.statut_apres == "a_repondre":
            quoi.append("à répondre")
    for a in _actions_restantes(r):
        if a["type"] == "adresse":
            quoi.append(f"adresse de recrutement donnée : {a['valeur']}")
        elif a["type"] == "lien":
            quoi.append(f"site carrières : {a['valeur']}")
        else:
            quoi.append("site carrières cité sans lien" + (f" ({a['valeur']})" if a["valeur"] else ""))
    return categorie, quoi


def notifier_releve(user_id: int, telegram, journal=print) -> int:
    """Envoie le message groupé (rien s'il n'y a rien à dire). Les réponses
    sans action sont marquées vues tout de suite ; celles du message et les
    relances, seulement une fois le message parti (sinon, au relevé suivant).
    Retourne le nombre de lignes envoyées."""
    from database.connexion import SessionLocal
    from database.dates import depuis_base, fuseau_affichage, maintenant_utc
    from database.models import Entreprise, EntrepriseMode, Relance, ReponseMail
    db = SessionLocal()
    try:
        nouvelles = (db.query(ReponseMail).filter(ReponseMail.user_id == user_id, ReponseMail.notifiee_le.is_(None))
                       .order_by(ReponseMail.recu_le).all())
        maintenant = maintenant_utc()
        a_dire = []
        for r in nouvelles:
            if demande_action(r):
                a_dire.append(r)
            else:
                r.notifiee_le = maintenant
        db.commit()
        relances = (db.query(Relance).filter(Relance.user_id == user_id, Relance.etat == "proposee",
                                             Relance.notifiee_le.is_(None)).all())
        if not a_dire and not relances:
            return 0
        ids = {r.entreprise_id for r in a_dire if r.entreprise_id} | {x.entreprise_id for x in relances}
        noms = {e.id: e.nom_commercial or "" for e in db.query(Entreprise).filter(Entreprise.id.in_(ids))} if ids else {}
        lignes = [ligne(r, noms.get(r.entreprise_id, "")) for r in a_dire]
        for x in relances:
            m = db.query(EntrepriseMode).filter_by(entreprise_id=x.entreprise_id, mode=x.mode).first()
            quand = (f", candidature du {depuis_base(m.mail_envoye_le).astimezone(fuseau_affichage()):%d/%m}"
                     if m and m.mail_envoye_le else "")
            lignes.append(f"• {noms.get(x.entreprise_id) or '?'} ({x.mode}) : sans réponse{quand} → relance proposée")
        n = len(lignes)
        texte = (f"📬 Boîte : {n} nouveauté{'s' if n > 1 else ''} demande{'nt' if n > 1 else ''} ton action\n"
                 + "\n".join(lignes) + "\nTout est dans Candidatures, « À traiter » ; rien ne part sans ton clic.")
        try:
            telegram.envoyer(texte)
        except ErreurTelegram as e:
            journal(f"⚠️  Telegram : {e} (nouvel essai au prochain relevé)")
            return 0
        for r in a_dire:
            r.notifiee_le = maintenant
        for x in relances:
            x.notifiee_le = maintenant
        db.commit()
        return n
    finally:
        db.close()
