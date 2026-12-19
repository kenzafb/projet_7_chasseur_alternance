"""
boite/a_faire.py
================
Actions à faire (D280) : l'application dit quoi faire, la personne agit dans
Gmail, l'application constate. La personne ne confirme rien dans l'application.

Une réponse rattachée porte au plus UNE action, d'un seul type :
  - répondre : brouillon prêt dans Gmail, dans le fil ;
  - écrire à une autre adresse : celle que donne le mail, brouillon prêt
    (la candidature, dans le fil) ;
  - postuler sur un site : le lien (ou le site carrières) que donne le mail ;
  - vérifier : l'IA n'est pas sûre (mail à trier).
Stockée dans reponses.actions (colonne JSON existante, pas de migration),
un seul élément : {"type", "valeur", "faite", "etat" (ouverte, fermee),
"ouverte_le", "fermee_le", "fermee_par", "mails" (Message-ID qui l'ont
ouverte), "fil" (identifiant Gmail de la conversation, pour l'ouvrir)}.
Les listes d'avant D280 (liens, adresses, site cité, « faite » cochée)
sont converties au relevé suivant.

Fermeture constatée à chaque relevé ; un seul clic la ferme : « J'ai postulé »
d'une action « postuler » (D287, annulable juste après) :
  - La personne a répondu dans le fil après le mail reçu (« Envoyés » :
    In-Reply-To ou References qui le cite), ou écrit à l'adresse indiquée
    (« Envoyés » : TO cette adresse, depuis l'ouverture) ;
  - postuler : un accusé de réception de l'entreprise arrive après ;
  - La personne a archivé le mail dans Gmail (boite/libelles.py : le mail « À
    faire » vu dans la boîte de réception n'y est plus, et ce n'est pas
    l'application qui l'en a sorti).
Un nouveau mail de l'entreprise qui n'apporte pas sa propre action (et
n'est ni un refus, ni un accusé, ni automatique) rouvre l'action fermée la
plus récente de l'entreprise : une action ouverte sur ce nouveau mail.
"""
from __future__ import annotations

from datetime import datetime, timezone

REPONDRE, ECRIRE, POSTULER, VERIFIER = "repondre", "ecrire", "postuler", "verifier"
TYPES = {REPONDRE: "Répondre", ECRIRE: "Écrire à une autre adresse", POSTULER: "Postuler sur le site",
         VERIFIER: "Vérifier"}
DETAILS = {REPONDRE: "brouillon prêt dans Gmail", ECRIRE: "brouillon prêt dans Gmail",
           POSTULER: "", VERIFIER: "l'IA n'est pas sûre"}
AVEC_BROUILLON = (REPONDRE, ECRIRE)     # brouillon déposé dans Gmail au relevé (D280), jamais envoyé
# Brouillon de réponse refusé (contenu interdit, invention, D291) ou IA en panne : l'action reste
SANS_BROUILLON = "Pas de brouillon : réponds toi-même"


def sans_brouillon(type_: str, brouillon: str) -> bool:
    """Action « répondre » sans brouillon proposé (refusé ou non rédigé)."""
    return type_ == REPONDRE and not (brouillon or "").strip()
OUVERTE, FERMEE = "ouverte", "fermee"
PAR_REPONSE, PAR_ADRESSE, PAR_ACCUSE, PAR_ARCHIVE, PAR_MAIN = "reponse", "adresse", "accuse", "archive", "main"
PAR_SANS_OBJET = "sans_objet"     # jugée sans objet au passage des libellés (D280)
PAR_LIBELLE = "libelle"           # libellé « À faire » retiré par la personne dans Gmail (D280)
PAR_BOUTON = "bouton"             # « J'ai postulé » dans l'application (D287), action « postuler » seulement
FERMETURES = {PAR_REPONSE: "tu as répondu dans le fil", PAR_ADRESSE: "tu as écrit à l'adresse indiquée",
              PAR_ACCUSE: "accusé de réception reçu", PAR_ARCHIVE: "tu as archivé le mail dans Gmail",
              PAR_MAIN: "noté à la main (avant D280)", PAR_SANS_OBJET: "jugée sans objet au passage des libellés",
              PAR_LIBELLE: "tu as retiré le libellé « À faire » dans Gmail",
              PAR_BOUTON: "tu as dit avoir postulé"}
_ANCIENS = ("lien", "adresse", "site")
_A_REPONDRE = ("positive", "demande_infos")


def _iso(quand) -> str:
    if quand is None:
        return ""
    if isinstance(quand, str):
        return quand
    if quand.tzinfo is None:
        quand = quand.replace(tzinfo=timezone.utc)
    return quand.astimezone(timezone.utc).isoformat()


def date(iso: str) -> datetime | None:
    if not iso:
        return None
    d = datetime.fromisoformat(iso)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def nouvelle(type_: str, valeur: str, message_id: str, quand, etat: str = OUVERTE, par: str = "") -> dict:
    return {"type": type_, "valeur": valeur or "", "faite": etat == FERMEE, "etat": etat,
            "ouverte_le": _iso(quand), "fermee_le": _iso(quand) if etat == FERMEE else "", "fermee_par": par,
            "mails": [message_id] if message_id else [], "fil": ""}


def type_pour(type_mail: str, categorie: str, etat: str, extraites) -> tuple[str, str] | None:
    """(type, valeur) de l'action d'un mail, ou None. extraites : liens,
    adresses et site cité relevés par boite/actions.py."""
    if type_mail == "bounce":
        return None
    if etat == "a_trier":
        return VERIFIER, ""
    if type_mail == "humaine" and categorie in ("refus", "accuse"):
        return None
    if type_mail == "humaine" and categorie in _A_REPONDRE:
        return REPONDRE, ""
    extraites = [a for a in extraites or [] if a.get("type") in _ANCIENS]
    adresse = next((a["valeur"] for a in extraites if a["type"] == "adresse" and a.get("valeur")), "")
    if adresse:
        return ECRIRE, adresse
    lien = next((a for a in extraites if a["type"] in ("lien", "site")), None)
    if lien is not None:
        return POSTULER, lien.get("valeur") or ""
    if type_mail == "humaine" and categorie == "redirection":
        return REPONDRE, ""            # redirection sans lien ni adresse : brouillon de réponse
    return None


def de_la_decision(d: dict, quand) -> list[dict]:
    """reponses.actions d'un mail que le relevé vient de rattacher. Déjà
    répondu (vu dans « Envoyés ») : l'action est notée fermée tout de suite.
    Les liens et adresses relevés sont gardés (« extraites ») : un
    rattachement à la main recalcule l'action."""
    extraites = [a for a in d.get("actions") or [] if a.get("type") in _ANCIENS]
    t = type_pour(d.get("type", ""), d.get("categorie", ""), d.get("etat", ""), extraites)
    if t is None:
        return [{"type": "", "etat": "", "faite": True, "extraites": extraites}] if extraites else []
    if d.get("etat") == "repondue":
        a = nouvelle(*t, d.get("message_id", ""), d.get("recu_le") or quand, FERMEE, PAR_REPONSE)
    else:
        a = nouvelle(*t, d.get("message_id", ""), d.get("recu_le") or quand)
    return [{**a, "extraites": extraites}]


def extraites(r) -> list[dict]:
    actions = (r.get("actions") if isinstance(r, dict) else r.actions) or []
    if actions and "etat" in actions[0]:
        return list(actions[0].get("extraites") or [])
    return [a for a in actions if a.get("type") in _ANCIENS]


ARCHIVE = "archive"     # état d'un mail de l'archive de l'alternance (D232) : jamais d'action (D288)


def action(r) -> dict | None:
    """L'action d'une réponse (ligne de reponses ou dict), au format D280,
    convertie si elle date d'avant (sans rien écrire). Aucune pour un mail
    de l'archive (D232) : ni liste « À faire », ni notification, ni rappel,
    ni libellé « À faire », même si une action y a été écrite (D288)."""
    actions = (r.get("actions") if isinstance(r, dict) else r.actions) or []
    get = r.get if isinstance(r, dict) else (lambda k, d=None: getattr(r, k, d))
    if get("etat") == ARCHIVE:
        return None
    if actions and "etat" in actions[0]:
        return dict(actions[0]) if actions[0]["etat"] else None
    t = type_pour(get("type", ""), get("categorie", ""), get("etat", ""), actions)
    if t is None:
        return None
    recu = get("recu_le")
    if get("etat") == "repondue":
        return nouvelle(*t, get("message_id", ""), recu, FERMEE, PAR_REPONSE)
    anciennes = [a for a in actions if a.get("type") in _ANCIENS]
    if anciennes and all(a.get("faite") for a in anciennes):
        return nouvelle(*t, get("message_id", ""), recu, FERMEE, PAR_MAIN)
    return nouvelle(*t, get("message_id", ""), recu)


def ouverte(r) -> bool:
    a = action(r)
    return bool(a) and a["etat"] == OUVERTE


def fermer(a: dict, par: str, quand) -> dict:
    return {**{k: v for k, v in a.items() if k != REMETTRE}, "etat": FERMEE, "faite": True, "fermee_par": par,
            "fermee_le": _iso(quand)}


REMETTRE = "remettre"   # « Annuler » (D288) : le mail revient où il était, boîte de réception comprise


def rouvrir_apres_bouton(a: dict) -> dict:
    """« Annuler » juste après « J'ai postulé » (D287) : la même action,
    rouverte ; si le rangement l'avait déjà sorti de la boîte de réception,
    il y revient avec « À faire » au rangement suivant (D288, boite/libelles.py)."""
    return {**{k: v for k, v in a.items() if k not in ("faite", "fermee_par", "fermee_le")}, "etat": OUVERTE,
            REMETTRE: True}


def rouvrir(a: dict, message_id: str, quand) -> dict:
    """Copie ouverte d'une action fermée, pour un nouveau mail de l'entreprise."""
    return {**nouvelle(a["type"], a.get("valeur", ""), message_id, quand), "rouverte": True}


# ─── Constat ──────────────────────────────────────────────────────────────────
def a_constater(user_id: int) -> list:
    """Réponses du compte dont l'action est ouverte (format D280 ou ancien)."""
    from database.connexion import SessionLocal
    from database.models import ReponseMail
    with SessionLocal() as db:
        lignes = db.query(ReponseMail).filter_by(user_id=user_id).all()
        for r in lignes:
            db.expunge(r)
    return [r for r in lignes if ouverte(r)]


def _correspond(accuse: dict, r, nom: str, depuis) -> bool:
    """L'accusé peut-il être celui de cette action « postuler » ? Reçu après
    l'ouverture ; rattaché à la même entreprise, ou, venu d'une plateforme,
    le nom de l'entreprise dans le nom extrait, l'intitulé du poste,
    l'objet ou l'expéditeur."""
    from database.externes_db import cle_nom, memes_noms
    if accuse["recu"] is None or accuse["recu"] <= depuis:
        return False
    if accuse["entreprise_id"] is not None:
        return accuse["entreprise_id"] == r.entreprise_id
    cle = cle_nom(nom)
    return bool(nom) and (memes_noms(accuse.get("entreprise", ""), nom)
                          or (len(cle) >= 4 and any(cle in cle_nom(t) for t in accuse["textes"])))


def _postuler_par_accuse(user_id: int, postuler: dict, quand) -> set[int]:
    """Réponses dont l'action « postuler » est fermée par un accusé : un
    accusé qui peut correspondre à plusieurs actions n'en ferme aucune."""
    from database import boite_db
    if not postuler:
        return set()
    noms = boite_db.noms_entreprises(user_id, {r.entreprise_id for r, _ in postuler.values()})
    fermees = set()
    for accuse in boite_db.accuses_recus(user_id):
        possibles = [rid for rid, (r, a) in postuler.items()
                     if _correspond(accuse, r, noms.get(r.entreprise_id, ""), date(a["ouverte_le"]) or quand)]
        if len(possibles) == 1:
            fermees.add(possibles[0])
    return fermees


def constater(user_id: int, lecture, quand, journal=print) -> dict:
    """Ferme les actions faites (réponse, écrit à l'adresse, accusé), avec
    une connexion de lecture déjà ouverte (« Envoyés » en lecture seule).
    Convertit au passage les actions d'avant D280. Retourne
    {"fermees": {par: n}, "converties": n}."""
    from boite.imap import chaine, date_imap, ou
    from database import boite_db
    bilan = {"fermees": {}, "converties": boite_db.convertir_actions(user_id)}
    ouvertes = a_constater(user_id)
    if not ouvertes:
        return bilan
    envoyes = lecture.dossiers_speciaux().get("\\Sent")
    if not envoyes:
        journal("Dossier « Envoyés » introuvable : actions non constatées.")
        return bilan
    lecture.examiner(envoyes)
    postuler = {r.id: (r, action(r)) for r in ouvertes if action(r)["type"] == POSTULER}
    par_accuse = _postuler_par_accuse(user_id, postuler, quand)
    for r in ouvertes:
        a = action(r)
        depuis = date(a["ouverte_le"]) or quand
        par = ""
        mails = [m for m in a.get("mails") or [r.message_id] if m and m.startswith("<")]
        # Écrire : l'adresse d'abord (le brouillon déposé est aussi dans le fil, D280)
        if a["type"] == ECRIRE and a.get("valeur") and lecture.chercher(
                "SINCE", date_imap(depuis), "TO", chaine(a["valeur"])):
            par = PAR_ADRESSE
        elif mails and lecture.chercher("SINCE", date_imap(depuis), ou(
                [f"HEADER In-Reply-To {chaine(m)}" for m in mails] + [f"HEADER References {chaine(m)}" for m in mails])):
            par = PAR_REPONSE
        elif a["type"] == POSTULER and r.id in par_accuse:
            par = PAR_ACCUSE
        if par:
            boite_db.fermer_action(user_id, r.id, par, quand, adresse=a.get("valeur") if par == PAR_ADRESSE else "")
            bilan["fermees"][par] = bilan["fermees"].get(par, 0) + 1
    return bilan


# ─── Ouvrir dans Gmail (D280) ─────────────────────────────────────────────────
def liens_gmail(adresse: str, fil: str, message_id: str) -> dict:
    """{"web", "appli"} : la conversation dans Gmail sur le web (ordinateur,
    et repli sur iPhone), par son identifiant (X-GM-THRID en hexadécimal),
    sinon par une recherche du Message-ID ; l'appli Gmail d'iPhone, ouverte
    sur sa boîte (schéma googlegmail://)."""
    from urllib.parse import quote
    compte = f"?authuser={quote(adresse)}" if adresse else ""
    if fil:
        web = f"https://mail.google.com/mail/{compte}#all/{fil}"
    else:
        web = f"https://mail.google.com/mail/{compte}#search/" + quote(f"rfc822msgid:{message_id.strip('<>')}", safe=":")
    # iPhone (D287) : l'appli s'ouvre sur sa boîte, sans viser de conversation ;
    # viser un fil échouait (lien refusé, puis la boîte quand même)
    return {"web": web, "appli": "googlegmail://"}

