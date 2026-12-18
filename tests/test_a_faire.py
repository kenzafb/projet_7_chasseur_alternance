"""D280 : une action par réponse, d'un seul type, fermée par ce que Kenza fait
dans Gmail (réponse dans le fil, mail à l'adresse indiquée, accusé après
« postuler »), rouverte par un nouveau mail de l'entreprise. Faux IMAP."""

from email.message import EmailMessage
from email.utils import format_datetime, make_msgid

from boite import a_faire
from boite.imap import Lecture
from boite.lancement import relever_et_appliquer
from database import boite_db
from database.connexion import SessionLocal
from database.models import ReponseMail
from shared.compte_envoi import _compte_complet
from tests.faux_imap import ENVOYES
from tests.test_boite import IL_Y_A_2J, MAINTENANT, MOI, boite, entreprise, mail  # noqa: F401
from tests.test_boite_suivi import suivi  # noqa: F401


def _envoye(serveur, a, *, repond_a=None, quand=MAINTENANT):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Date"] = MOI, a, "Re: candidature", format_datetime(quand)
    m["Message-ID"] = make_msgid(domain="gmail.com")
    if repond_a:
        m["In-Reply-To"] = m["References"] = repond_a
    m.set_content("Bonjour, merci.")
    serveur.ajouter(m.as_bytes(), ENVOYES)


def _actions(uid):
    with SessionLocal() as db:
        return {r.message_id: a_faire.action(r) for r in db.query(ReponseMail).filter_by(user_id=uid)}


def _constater(uid, serveur):
    with Lecture(_compte_complet(uid), serveur.fabrique) as lecture:
        return a_faire.constater(uid, lecture, MAINTENANT, journal=lambda *_: None)


def _relever(uid, serveur):
    return relever_et_appliquer(uid, fabrique=serveur.fabrique, journal=lambda *_: None)


def test_un_type_par_action():
    t = a_faire.type_pour
    assert t("humaine", "positive", "traitee", []) == ("repondre", "")
    assert t("humaine", "redirection", "traitee", [{"type": "adresse", "valeur": "rh@x.fr"},
                                                  {"type": "lien", "valeur": "https://x.fr/jobs"}]) == ("ecrire", "rh@x.fr")
    assert t("automatique", "", "traitee", [{"type": "lien", "valeur": "https://x.fr/jobs"}]) == (
        "postuler", "https://x.fr/jobs")
    assert t("humaine", "refus", "traitee", [{"type": "lien", "valeur": "https://x.fr/jobs"}]) is None
    assert t("humaine", "accuse", "traitee", []) is None and t("bounce", "", "traitee", []) is None
    assert t("humaine", "positive", "a_trier", []) == ("verifier", "")
    assert t("automatique", "", "traitee", []) is None


def test_reponse_de_kenza_dans_le_fil_apres_coup(suivi):
    """La cause des « répondues » manquées : la réponse faite après le premier relevé est vue."""
    uid, serveur, _ = suivi
    _, ids = entreprise(uid, "Delta", ["rh@delta.fr"])
    recu = mail("rh@delta.fr", "Re", "Pouvons-nous convenir d'un entretien jeudi ?", repond_a=ids["stage"])
    serveur.ajouter(recu)
    _relever(uid, serveur)
    (mid, a), = _actions(uid).items()
    assert (a["type"], a["etat"]) == ("repondre", "ouverte")
    assert _constater(uid, serveur)["fermees"] == {}
    _envoye(serveur, "rh@delta.fr", repond_a=mid)
    assert _constater(uid, serveur)["fermees"] == {"reponse": 1}
    a = _actions(uid)[mid]
    assert (a["etat"], a["fermee_par"]) == ("fermee", "reponse")
    with SessionLocal() as db:
        assert db.query(ReponseMail).filter_by(message_id=mid).one().etat == "repondue"


def test_ecrit_a_l_adresse_indiquee(suivi):
    uid, serveur, _ = suivi
    _, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"])
    serveur.ajouter(mail("rh@gamma.fr", "Re", "Merci d'écrire à recrutement@gamma.fr", repond_a=ids["stage"]))
    _relever(uid, serveur)
    (mid, a), = _actions(uid).items()
    assert (a["type"], a["valeur"]) == ("ecrire", "recrutement@gamma.fr")
    _envoye(serveur, "autre@gamma.fr")
    assert _constater(uid, serveur)["fermees"] == {}
    _envoye(serveur, "recrutement@gamma.fr")
    assert _constater(uid, serveur)["fermees"] == {"adresse": 1}
    from database.dedup_db import lire_emails_contactes
    assert "recrutement@gamma.fr" in lire_emails_contactes(uid, "stage")


def test_accuse_apres_postuler_puis_nouveau_mail_rouvre(suivi):
    uid, serveur, _ = suivi
    eid, ids = entreprise(uid, "Act", ["rh@act.fr"])
    serveur.ajouter(mail("rh@act.fr", "Auto", "Postulez sur https://jobs.act.fr", repond_a=ids["stage"],
                         quand=IL_Y_A_2J, entetes={"Auto-Submitted": "auto-replied"}))
    _relever(uid, serveur)
    (premier,) = _actions(uid)
    assert _actions(uid)[premier]["type"] == "postuler"
    serveur.ajouter(mail("noreply@act.fr", "Candidature reçue", "Nous avons bien reçu votre candidature.",
                         a=MOI, repond_a=ids["stage"], quand=MAINTENANT,
                         entetes={"Auto-Submitted": "auto-generated"}))
    _relever(uid, serveur)
    assert _actions(uid)[premier]["fermee_par"] == "accuse"
    serveur.ajouter(mail("rh@act.fr", "Re", "Bonjour. Merci pour votre message.", repond_a=ids["stage"],
                         quand=MAINTENANT))
    _relever(uid, serveur)
    nouveaux = [a for m, a in _actions(uid).items() if a and m != premier and a["etat"] == "ouverte"]
    assert [(a["type"], a.get("rouverte")) for a in nouveaux] == [("postuler", True)]


def test_anciennes_actions_converties_sans_renotifier(suivi):
    uid, serveur, _ = suivi
    eid, _ = entreprise(uid, "Old", ["rh@old.fr"])
    with SessionLocal() as db:
        db.add(ReponseMail(user_id=uid, message_id="<old@old.fr>", entreprise_id=eid, mode="stage",
                           recu_le=IL_Y_A_2J, type="automatique", etat="traitee",
                           actions=[{"type": "lien", "valeur": "https://old.fr/jobs", "faite": False}]))
        db.add(ReponseMail(user_id=uid, message_id="<fait@old.fr>", entreprise_id=eid, mode="stage",
                           recu_le=IL_Y_A_2J, type="automatique", etat="traitee",
                           actions=[{"type": "lien", "valeur": "https://old.fr/jobs", "faite": True}]))
        db.commit()
    assert boite_db.convertir_actions(uid) == 2
    a = _actions(uid)
    assert (a["<old@old.fr>"]["type"], a["<old@old.fr>"]["etat"]) == ("postuler", "ouverte")
    assert (a["<fait@old.fr>"]["etat"], a["<fait@old.fr>"]["fermee_par"]) == ("fermee", "main")
    with SessionLocal() as db:
        assert all(r.notifiee_le for r in db.query(ReponseMail).filter_by(user_id=uid))
    assert boite_db.convertir_actions(uid) == 0
    assert [x["entreprise"] for x in boite_db.actions_ouvertes(uid, "stage")] == ["Old"]


# ─── Liste « À faire » et « Ouvrir dans Gmail » ───────────────────────────────
def test_liens_gmail():
    l = a_faire.liens_gmail("ada@gmail.com", "18c2f0a1b2", "<abc@x.fr>")
    assert l["web"] == "https://mail.google.com/mail/?authuser=ada%40gmail.com#all/18c2f0a1b2"
    assert l["appli"] == "googlegmail:///cv=18c2f0a1b2/accountId=1&create-new-tab"
    l = a_faire.liens_gmail("ada@gmail.com", "", "<abc@x.fr>")                # conversation pas encore lue
    assert l["web"].endswith("#search/rfc822msgid:abc%40x.fr") and l["appli"] == ""


def test_liste_a_faire_une_ligne_par_action_sans_rien_a_confirmer(boite):
    uid, serveur, _ = boite
    eid, ids = entreprise(uid, "Delta", ["jobs@delta.fr"])
    serveur.ajouter(mail("jobs@delta.fr", "Re", "Pouvons-nous convenir d'un entretien jeudi ?", repond_a=ids["stage"]))
    _relever(uid, serveur)
    client = serveur.client
    client.mode = "stage"
    (a,) = client.get("/api/actions").json()["actions"]
    assert (a["libelle"], a["entreprise"]) == ("Répondre", "Delta")
    assert a["gmail"]["web"].startswith("https://mail.google.com/mail/?authuser=")
    assert "message_id" not in a and "texte" not in a
    client.mode = "job"
    assert client.get("/api/actions").json()["actions"] == []
    assert len(client.get("/api/actions", params={"tous_modes": "true"}).json()["actions"]) == 1
    page = client.get("/stage").text
    assert 'id="a-faire"' in page and 'data-list="a-faire"' in page


def test_lien_des_notifications_mene_a_la_liste():
    from pathlib import Path
    app = (Path(__file__).resolve().parent.parent / "static/js/app.js").read_text(encoding="utf-8")
    assert '"a-faire"].includes(ancre) ? "candidatures"' in app and 'getElementById("a-faire")' in app
