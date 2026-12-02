"""Adresse de recrutement donnée par l'entreprise dans une réponse (D247) :
proposée UNE fois à la campagne suivante, mention « adresse donnée par
l'entreprise » dans la liste Telegram à valider, mail en réponse au fil de la
candidature (In-Reply-To) avec une phrase d'introduction ; jamais après un
refus. Faux SMTP, faux Telegram, fausse horloge, base de test."""

from email.utils import make_msgid

from sqlalchemy import select

import spontanees.envoi as envoi
from database import boite_db
from database.connexion import SessionLocal
from database.models import EntrepriseMode, Envoi, EtatAdresse, ReponseMail
from tests.test_boite import IL_Y_A_10J, entreprise
from tests.test_campagne import FausseHorloge, lancer, monde, une_fois  # noqa: F401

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


def test_reponse_pose_l_adresse_une_fois_jamais_apres_un_refus(monde):
    eid, _ = entreprise(monde.uid, "Mc2i", ["contact@mc2i.fr"])
    assert reponse(monde.uid, eid)["proposees_au_fil"] == 1
    m = mode_de(monde.uid, eid)
    assert m.adresse_donnee == DONNEE and m.adresse_donnee_reponse_id and m.adresse_donnee_envoyee_le is None
    assert reponse(monde.uid, eid, adresse="jobs@mc2i.fr")["proposees_au_fil"] == 0     # une seule fois
    refus, _ = entreprise(monde.uid, "Refus", ["rh@refus.fr"])
    assert reponse(monde.uid, refus, categorie="refus", adresse="recrutement@refus.fr")["proposees_au_fil"] == 0
    auto, _ = entreprise(monde.uid, "Auto", ["rh@auto.fr"])                              # réponse automatique : oui
    assert reponse(monde.uid, auto, categorie="", type_="automatique", adresse="jobs@auto.fr")["proposees_au_fil"] == 1
    fait, _ = entreprise(monde.uid, "Fait", ["rh@fait.fr"])                              # action déjà cochée « faite »
    assert reponse(monde.uid, fait, adresse="jobs@fait.fr", faite=True)["proposees_au_fil"] == 0
    with SessionLocal() as db:
        db.add(EtatAdresse(user_id=monde.uid, email="rh@invalide.fr", etat="invalide"))
        db.commit()
    inv, _ = entreprise(monde.uid, "Inv", ["rh@inv.fr"])
    assert reponse(monde.uid, inv, adresse="rh@invalide.fr")["proposees_au_fil"] == 0


def test_campagne_propose_puis_envoie_au_fil_une_seule_fois(monde):
    eid, ids = entreprise(monde.uid, "Mc2i", ["contact@mc2i.fr"])
    reponse(monde.uid, eid)
    assert [(p["nom"], p["adresses"], p["raison"]) for p in envoi.pretes(monde.uid, "stage")] == [
        ("Mc2i", [DONNEE], "adresse donnée par l'entreprise")]
    b = lancer(monde, une_fois("Envoyer"))
    assert monde.telegram.a_dit(f"Mc2i : {DONNEE} (adresse donnée par l'entreprise)")
    assert b["stage"]["envoyes"] == 1
    ((_, _, vers, message),) = monde.smtp.messages
    assert vers == [DONNEE]
    assert message["In-Reply-To"] == ids["stage"] == message["References"]          # dans le fil de la candidature
    corps = message.get_body(("plain",)).get_content()
    assert "Suite à votre réponse, je vous transmets ma candidature." in corps
    m = mode_de(monde.uid, eid)
    assert m.adresse_donnee_envoyee_le is not None and DONNEE in m.mail_destinataires
    assert m.statut_suivi == "envoye" and m.mail_envoye_le.date() == IL_Y_A_10J.date()   # date du 1er envoi gardée
    with SessionLocal() as db:   # noté comme un envoi : une réponse s'y rattachera
        assert db.query(Envoi).filter_by(user_id=monde.uid, entreprise_id=eid, origine="adresse_donnee").count() == 1
    assert envoi.pretes(monde.uid, "stage") == []                                    # plus jamais proposée
    assert lancer(monde, une_fois("Envoyer"))["stage"].get("envoyes", 0) == 0 and len(monde.smtp.messages) == 1


def test_refus_apres_coup_ou_adresse_deja_contactee_rien_ne_part(monde):
    eid, _ = entreprise(monde.uid, "Mc2i", ["contact@mc2i.fr"])
    reponse(monde.uid, eid)
    with SessionLocal() as db:
        db.scalars(select(EntrepriseMode).where(EntrepriseMode.entreprise_id == eid)).one().statut_suivi = "refus"
        db.commit()
    assert envoi.pretes(monde.uid, "stage") == []
    autre, _ = entreprise(monde.uid, "Autre", ["contact@autre.fr"])
    reponse(monde.uid, autre, adresse="contact@autre.fr")             # c'est l'adresse déjà écrite
    assert mode_de(monde.uid, autre).adresse_donnee is None


def test_mode_test_ne_note_rien(monde):
    from database import compte_envoi_db
    eid, _ = entreprise(monde.uid, "Mc2i", ["contact@mc2i.fr"])
    reponse(monde.uid, eid)
    compte_envoi_db.definir_mode_test(monde.uid, True)
    envoi.main(monde.uid, mode="stage", pause=(0, 0))
    ((_, _, vers, message),) = monde.smtp.messages
    assert vers == ["ada@gmail.com"] and "Suite à votre réponse" in message.get_body(("plain",)).get_content()
    assert mode_de(monde.uid, eid).adresse_donnee_envoyee_le is None


def test_intro_apres_la_formule_d_appel():
    assert envoi.avec_intro("Madame, Monsieur,\n\nJe suis étudiant.") == (
        "Madame, Monsieur,\n\nSuite à votre réponse, je vous transmets ma candidature.\nJe suis étudiant.")
    assert envoi.avec_intro("Je suis étudiant.").startswith("Suite à votre réponse, je vous transmets ma candidature.\n\n")


def test_reponse_rattachee_a_la_main_pose_aussi_l_adresse(monde):
    eid, _ = entreprise(monde.uid, "Mc2i", ["contact@mc2i.fr"])
    d = {"message_id": make_msgid(domain="mc2i.fr"), "recu_le": IL_Y_A_10J, "entreprise_id": None, "mode": "",
         "type": "humaine", "categorie": "redirection", "etat": "a_trier", "expediteur": "contact@mc2i.fr",
         "candidats": [{"entreprise_id": eid, "mode": "stage"}],
         "actions": [{"type": "adresse", "valeur": DONNEE, "faite": False}]}
    boite_db.appliquer(monde.uid, [d])
    with SessionLocal() as db:
        rid = db.query(ReponseMail.id).filter_by(user_id=monde.uid).scalar()
    assert boite_db.rattacher_a_la_main(monde.uid, rid, eid, "stage")
    assert mode_de(monde.uid, eid).adresse_donnee == DONNEE


# ─── D248 : action « adresse » cochée faite après coup ─────────────────────────
def _id_reponse(uid, eid):
    with SessionLocal() as db:
        return db.query(ReponseMail.id).filter_by(user_id=uid, entreprise_id=eid).scalar()


def test_cocher_fait_retire_la_proposition_decocher_la_remet(monde):
    eid, _ = entreprise(monde.uid, "Mc2i", ["contact@mc2i.fr"])
    reponse(monde.uid, eid)
    rid = _id_reponse(monde.uid, eid)
    assert boite_db.marquer_action(monde.uid, rid, 0, True)
    assert mode_de(monde.uid, eid).adresse_donnee is None and envoi.pretes(monde.uid, "stage") == []
    assert lancer(monde, une_fois("Envoyer"))["stage"].get("envoyes", 0) == 0 and monde.smtp.messages == []
    assert boite_db.marquer_action(monde.uid, rid, 0, False)                # décochée : reproposée
    assert [p["raison"] for p in envoi.pretes(monde.uid, "stage")] == ["adresse donnée par l'entreprise"]


def test_cocher_fait_apres_l_envoi_ne_change_rien(monde):
    eid, _ = entreprise(monde.uid, "Mc2i", ["contact@mc2i.fr"])
    reponse(monde.uid, eid)
    lancer(monde, une_fois("Envoyer"))
    assert boite_db.marquer_action(monde.uid, _id_reponse(monde.uid, eid), 0, True)
    m = mode_de(monde.uid, eid)
    assert m.adresse_donnee == DONNEE and m.adresse_donnee_envoyee_le is not None   # trace de l'envoi gardée
    assert boite_db.marquer_action(monde.uid, _id_reponse(monde.uid, eid), 0, False)
    assert envoi.pretes(monde.uid, "stage") == []                                  # jamais deux fois
