"""Adresse de recrutement donnée par l'entreprise dans une réponse : depuis
D280, une action « écrire à une autre adresse » (brouillon dans Gmail),
plus jamais un envoi de l'application (D247 retiré). Faux SMTP, fausse
horloge, base de test."""

from email.utils import make_msgid

from sqlalchemy import select

import spontanees.envoi as envoi
from boite import a_faire
from database import boite_db
from database.connexion import SessionLocal
from database.models import EntrepriseMode, ReponseMail
from tests.test_boite import IL_Y_A_10J, entreprise
from tests.test_campagne import FausseHorloge, lancer, monde  # noqa: F401

DONNEE = "recrutement@mc2i.fr"


def reponse(uid, eid, mode="stage", categorie="redirection", type_="humaine", adresse=DONNEE, faite=False):
    """Réponse rattachée qui donne `adresse`, écrite comme le ferait le relevé."""
    d = {"message_id": make_msgid(domain="mc2i.fr"), "recu_le": IL_Y_A_10J, "entreprise_id": eid, "mode": mode,
         "type": type_, "categorie": categorie, "etat": "traitee", "expediteur": "contact@mc2i.fr",
         "actions": [{"type": "adresse", "valeur": adresse, "faite": faite}]}
    return boite_db.appliquer(uid, [d])


def mode_de(uid, eid, mode="stage"):
    with SessionLocal() as db:
        m = db.scalars(select(EntrepriseMode).where(EntrepriseMode.entreprise_id == eid, EntrepriseMode.mode == mode)).one()
        db.expunge(m)
        return m


def _action(uid, eid):
    with SessionLocal() as db:
        r = db.query(ReponseMail).filter_by(user_id=uid, entreprise_id=eid).one()
        return a_faire.action(r)


def test_adresse_donnee_devient_une_action_ecrire_jamais_un_envoi(monde):
    """D280 : l'adresse donnée n'est plus jamais envoyée par l'application (D247
    retiré) ; l'action « écrire à une autre adresse » laisse un brouillon dans Gmail."""
    eid, _ = entreprise(monde.uid, "Mc2i", ["contact@mc2i.fr"])
    assert reponse(monde.uid, eid)["proposees_au_fil"] == 0
    a = _action(monde.uid, eid)
    assert (a["type"], a["valeur"], a["etat"]) == ("ecrire", DONNEE, "ouverte")
    assert mode_de(monde.uid, eid).adresse_donnee is None and envoi.pretes(monde.uid, "stage") == []
    assert lancer(monde, validation="auto")["stage"].get("envoyes", 0) == 0 and monde.smtp.messages == []
    refus, _ = entreprise(monde.uid, "Refus", ["rh@refus.fr"])
    reponse(monde.uid, refus, categorie="refus", adresse="recrutement@refus.fr")
    assert _action(monde.uid, refus) is None                                       # jamais après un refus
    auto, _ = entreprise(monde.uid, "Auto", ["rh@auto.fr"])
    reponse(monde.uid, auto, categorie="", type_="automatique", adresse="jobs@auto.fr")
    assert _action(monde.uid, auto)["type"] == "ecrire"


def test_ancienne_proposition_jamais_envoyee(monde):
    """Une adresse donnée proposée avant D280 (adresse_donnee posée) ne part plus."""
    eid, _ = entreprise(monde.uid, "Mc2i", ["contact@mc2i.fr"])
    reponse(monde.uid, eid)
    with SessionLocal() as db:
        m = db.scalars(select(EntrepriseMode).where(EntrepriseMode.entreprise_id == eid)).one()
        m.adresse_donnee = DONNEE
        db.commit()
    assert envoi.pretes(monde.uid, "stage") == []
    envoi.main(monde.uid, mode="stage", pause=(0, 0))
    assert monde.smtp.messages == []


def test_intro_apres_la_formule_d_appel():
    assert envoi.avec_intro("Madame, Monsieur,\n\nJe suis étudiant.") == (
        "Madame, Monsieur,\n\nSuite à votre réponse, je vous transmets ma candidature.\nJe suis étudiant.")
    assert envoi.avec_intro("Je suis étudiant.").startswith("Suite à votre réponse, je vous transmets ma candidature.\n\n")


def test_reponse_rattachee_a_la_main_recalcule_l_action(monde):
    eid, _ = entreprise(monde.uid, "Mc2i", ["contact@mc2i.fr"])
    d = {"message_id": make_msgid(domain="mc2i.fr"), "recu_le": IL_Y_A_10J, "entreprise_id": None, "mode": "",
         "type": "humaine", "categorie": "redirection", "etat": "a_trier", "expediteur": "contact@mc2i.fr",
         "candidats": [{"entreprise_id": eid, "mode": "stage"}],
         "actions": [{"type": "adresse", "valeur": DONNEE, "faite": False}]}
    boite_db.appliquer(monde.uid, [d])
    with SessionLocal() as db:
        rid = db.query(ReponseMail.id).filter_by(user_id=monde.uid).scalar()
    assert _action(monde.uid, None)["type"] == "verifier"
    assert boite_db.rattacher_a_la_main(monde.uid, rid, eid, "stage")
    a = _action(monde.uid, eid)
    assert (a["type"], a["valeur"]) == ("ecrire", DONNEE)


def test_ancienne_case_fait_ferme_et_rouvre(monde):
    eid, _ = entreprise(monde.uid, "Mc2i", ["contact@mc2i.fr"])
    reponse(monde.uid, eid)
    with SessionLocal() as db:
        rid = db.query(ReponseMail.id).filter_by(user_id=monde.uid, entreprise_id=eid).scalar()
    assert boite_db.marquer_action(monde.uid, rid, 0, True)
    assert (_action(monde.uid, eid)["etat"], _action(monde.uid, eid)["fermee_par"]) == ("fermee", "main")
    assert boite_db.marquer_action(monde.uid, rid, 0, False) and _action(monde.uid, eid)["etat"] == "ouverte"
    assert not boite_db.marquer_action(monde.uid, rid, 1, True)
