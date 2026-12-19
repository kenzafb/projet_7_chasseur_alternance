"""D280 : une action par réponse, d'un seul type, fermée par ce que Kenza fait
dans Gmail (réponse dans le fil, mail à l'adresse indiquée, accusé après
« postuler »), rouverte par un nouveau mail de l'entreprise. Faux IMAP."""

from email.message import EmailMessage
from datetime import timedelta
from email.utils import format_datetime, make_msgid

from boite import a_faire
from boite.imap import Lecture
from boite.lancement import relever_et_appliquer
from database import boite_db
from database.connexion import SessionLocal
from database.models import ReponseMail
from shared.compte_envoi import _compte_complet
from pathlib import Path

from shared import config
from tests.faux_imap import ENVOYES
from tests.test_boite import IL_Y_A_2J, MAINTENANT, MOI, boite, entreprise, mail  # noqa: F401
from tests.test_boite_suivi import suivi  # noqa: F401

RACINE = Path(__file__).resolve().parent.parent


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
    assert l["appli"] == "googlegmail://"           # D287 : l'appli sur sa boîte, sans viser de conversation
    l = a_faire.liens_gmail("ada@gmail.com", "", "<abc@x.fr>")                # conversation pas encore lue
    assert l["web"].endswith("#search/rfc822msgid:abc%40x.fr") and l["appli"] == "googlegmail://"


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
    assert "message_id" not in a
    # D287 : expéditeur et texte gardé, pour « Lire le mail » (échappé dans la page)
    assert a["expediteur"] == "jobs@delta.fr" and "entretien jeudi" in a["texte"]
    client.mode = "job"
    assert client.get("/api/actions").json()["actions"] == []
    assert len(client.get("/api/actions", params={"tous_modes": "true"}).json()["actions"]) == 1
    page = client.get("/stage").text
    assert 'id="a-faire"' in page and 'data-suivi-panneau="a_faire"' in page and "data-a-faire-groupes" in page


def test_lien_des_notifications_mene_a_la_liste():
    from pathlib import Path
    app = (Path(__file__).resolve().parent.parent / "static/js/app.js").read_text(encoding="utf-8")
    # D282 : l'ancre ouvre la page Candidatures sur l'onglet « À faire »
    assert '"a-faire"].includes(ancre) ? "candidatures"' in app and 'location.hash === "#a-faire"' in app
    assert 'onglet: versAFaire ? "a_faire"' in app


# ─── Accusés des plateformes de recrutement (D280) ────────────────────────────
def _postuler(uid, nom, quand=IL_Y_A_2J):
    eid, _ = entreprise(uid, nom, [f"rh@{nom.lower().replace(' ', '')}.fr"])
    mid = make_msgid(domain="x.fr")
    with SessionLocal() as db:
        db.add(ReponseMail(user_id=uid, message_id=mid, entreprise_id=eid, mode="stage", recu_le=quand,
                           type="automatique", etat="traitee", notifiee_le=quand,
                           actions=[a_faire.nouvelle("postuler", "https://jobs.x.fr", mid, quand)]))
        db.commit()
    return mid


def _accuse_plateforme(uid, *, entreprise="", poste="", objet="Votre candidature", quand=MAINTENANT):
    from database.models import PropositionExterne
    with SessionLocal() as db:
        db.add(PropositionExterne(user_id=uid, message_id=make_msgid(domain="ats.fr"), origine="accuse",
                                  recu_le=quand, expediteur="noreply@ats.fr", nom_expediteur="Plateforme",
                                  objet=objet, plateforme="ats", entreprise=entreprise, poste=poste,
                                  type_mail="automatique"))
        db.commit()


def test_accuse_d_une_plateforme_par_le_nom_ou_l_intitule(suivi):
    uid, serveur, _ = suivi
    infomil = _postuler(uid, "Infomil")
    balmain = _postuler(uid, "Balmain")
    autre = _postuler(uid, "Gamma")
    _accuse_plateforme(uid, entreprise="INFOMIL")                       # nom extrait de l'objet
    _accuse_plateforme(uid, poste="Stage développeur web - Balmain")     # nom dans l'intitulé du poste
    _constater(uid, serveur)
    a = _actions(uid)
    assert a[infomil]["fermee_par"] == "accuse" and a[balmain]["fermee_par"] == "accuse"
    assert a[autre]["etat"] == "ouverte"


def test_accuse_qui_peut_correspondre_a_plusieurs_actions_n_en_ferme_aucune(suivi):
    uid, serveur, _ = suivi
    un = _postuler(uid, "Delta")
    deux = _postuler(uid, "Delta Conseil")
    _accuse_plateforme(uid, entreprise="Delta")
    _accuse_plateforme(uid, entreprise="Gamma")
    _accuse_plateforme(uid, entreprise="Delta", quand=IL_Y_A_2J - timedelta(days=1))   # avant : jamais
    _constater(uid, serveur)
    a = _actions(uid)
    assert a[un]["etat"] == a[deux]["etat"] == "ouverte"


def test_accuse_rattache_ambigu_entre_deux_actions_de_la_meme_entreprise(suivi):
    uid, serveur, _ = suivi
    eid, _ = entreprise(uid, "Delta", ["rh@delta.fr"])
    mids = []
    with SessionLocal() as db:
        for k in range(2):
            mid = make_msgid(domain="delta.fr")
            mids.append(mid)
            db.add(ReponseMail(user_id=uid, message_id=mid, entreprise_id=eid, mode="stage", recu_le=IL_Y_A_2J,
                               type="automatique", etat="traitee", notifiee_le=IL_Y_A_2J,
                               actions=[a_faire.nouvelle("postuler", f"https://jobs{k}.delta.fr", mid, IL_Y_A_2J)]))
        db.add(ReponseMail(user_id=uid, message_id="<acc@delta.fr>", entreprise_id=eid, mode="stage",
                           recu_le=MAINTENANT, type="automatique", objet="Accusé de réception de votre candidature",
                           etat="traitee", actions=[]))
        db.commit()
    _constater(uid, serveur)
    assert all(_actions(uid)[m]["etat"] == "ouverte" for m in mids)


def test_reponse_automatique_qui_n_est_pas_un_accuse_ne_ferme_pas(suivi):
    uid, serveur, _ = suivi
    eid, _ = entreprise(uid, "Delta", ["rh@delta.fr"])
    mid = _postuler(uid, "Epsilon")
    with SessionLocal() as db:
        r = db.query(ReponseMail).filter_by(message_id=mid).one()
        db.add(ReponseMail(user_id=uid, message_id="<abs@eps.fr>", entreprise_id=r.entreprise_id, mode="stage",
                           recu_le=MAINTENANT, type="automatique", objet="Absence du bureau", etat="traitee",
                           actions=[]))
        db.commit()
    _constater(uid, serveur)
    assert _actions(uid)[mid]["etat"] == "ouverte"


TEXTE_ESPACE = ("Merci pour votre candidature. Vous pouvez vous rendre directement sur notre site : "
                "https://www.exemple-editeur.fr/fr/travailler-chez-exemple/offres-demploi-et-de-stage/ "
                "Vous y trouverez l'espace candidat, que nous vous invitons à créer.")


def test_lien_offres_demploi_et_espace_candidat_donnent_postuler():
    from boite import actions as A
    ex = A.extraire(TEXTE_ESPACE)
    assert [x["type"] for x in ex] == ["lien"] and "offres-demploi" in ex[0]["valeur"]
    assert a_faire.type_pour("humaine", "redirection", "traitee", ex)[0] == a_faire.POSTULER
    sans_lien = A.extraire("Créez votre espace candidat sur notre site.", site="https://exemple-editeur.fr")
    assert [x["type"] for x in sans_lien] == ["site"]
    assert A.extraire("Un article : https://blog.exemple.fr/offres-de-noel") == []      # pas un lien pour postuler


def test_recalculer_une_redirection_mal_classee(boite):  # noqa: F811
    """« Répondre » d'autrefois devenu « postuler » ; lecture seule d'abord ; brouillon Gmail signalé."""
    from database.dates import maintenant_utc
    from scripts import recalculer_actions as script
    uid, _, _ = boite
    eid, _ = entreprise(uid, "Exemple", ["rh@exemple-editeur.fr"])
    with SessionLocal() as db:
        r = ReponseMail(user_id=uid, message_id="<r@exemple-editeur.fr>", entreprise_id=eid, mode="stage",
                        recu_le=IL_Y_A_2J, expediteur="com@exemple-editeur.fr", type="humaine",
                        categorie="redirection", texte=TEXTE_ESPACE, brouillon_gmail_le=maintenant_utc())
        r.actions = [{**a_faire.nouvelle(a_faire.REPONDRE, "", r.message_id, IL_Y_A_2J), "extraites": []}]
        db.add(r)
        db.commit()
        rid, avant = r.id, a_faire.action(r)
    assert script.main(["--utilisateur", str(uid)]) == 0
    with SessionLocal() as db:
        assert a_faire.action(db.get(ReponseMail, rid))["type"] == a_faire.REPONDRE         # rien d'écrit
    (c,) = boite_db.recalculer_actions(uid)
    assert (c["avant"], c["apres"], c["brouillon_gmail"]) == ("repondre", "postuler", True)
    boite_db.recalculer_actions(uid, appliquer=True)
    with SessionLocal() as db:
        a = a_faire.action(db.get(ReponseMail, rid))
    assert (a["type"], a["etat"], a["ouverte_le"]) == ("postuler", "ouverte", avant["ouverte_le"])
    assert "offres-demploi" in a["valeur"]
    assert boite_db.recalculer_actions(uid) == []


# ─── « J'ai postulé » (D287) ─────────────────────────────────────────────────
def _action_postuler(uid, serveur):
    eid, ids = entreprise(uid, "Echo", ["rh@echo.fr"])
    serveur.ajouter(mail("rh@echo.fr", "Auto", "Postulez sur https://jobs.echo.fr", repond_a=ids["stage"],
                         quand=IL_Y_A_2J, entetes={"Auto-Submitted": "auto-replied"}))
    _relever(uid, serveur)
    serveur.client.mode = "stage"
    (a,) = serveur.client.get("/api/actions").json()["actions"]
    assert a["type"] == "postuler"
    return a


def test_jai_postule_ferme_puis_annuler_rouvre(boite, monkeypatch):
    uid, serveur, _ = boite
    monkeypatch.setattr(config, "libelles_gmail_actifs", lambda: False)     # rangement au prochain relevé
    a = _action_postuler(uid, serveur)
    r = serveur.client.post("/api/actions/postule", json={"id": a["id"]}).json()
    assert r == {"ok": True, "range": False, "message": "C'est noté : action fermée. Gmail sera rangé au prochain relevé."}
    assert serveur.client.get("/api/actions").json()["actions"] == []
    with SessionLocal() as db:
        x = a_faire.action(db.get(ReponseMail, a["id"]))
    assert (x["etat"], x["fermee_par"]) == ("fermee", "bouton")
    assert a_faire.FERMETURES["bouton"] == "tu as dit avoir postulé"
    # Une seconde fois : plus rien à faire
    assert serveur.client.post("/api/actions/postule", json={"id": a["id"]}).status_code == 404
    # Annuler : l'action revient, sans trace de fermeture
    r = serveur.client.post("/api/actions/postule/annuler", json={"id": a["id"]}).json()
    assert r["ok"] and r["message"].startswith("Annulé : l'action est de nouveau à faire.")
    (b,) = serveur.client.get("/api/actions").json()["actions"]
    assert b["id"] == a["id"]
    with SessionLocal() as db:
        x = a_faire.action(db.get(ReponseMail, a["id"]))
    assert x["etat"] == "ouverte" and "fermee_par" not in x and "fermee_le" not in x
    assert serveur.client.post("/api/actions/postule/annuler", json={"id": a["id"]}).status_code == 404


def test_jai_postule_seulement_pour_postuler_et_pour_soi(boite, utilisateur):
    uid, serveur, _ = boite
    eid, ids = entreprise(uid, "Delta", ["jobs@delta.fr"])
    serveur.ajouter(mail("jobs@delta.fr", "Re", "Pouvons-nous convenir d'un entretien jeudi ?", repond_a=ids["stage"]))
    _relever(uid, serveur)
    serveur.client.mode = "stage"
    (a,) = serveur.client.get("/api/actions").json()["actions"]
    assert a["type"] == "repondre"
    assert serveur.client.post("/api/actions/postule", json={"id": a["id"]}).status_code == 404
    autre, _ = utilisateur("b@test.fr")
    assert autre.post("/api/actions/postule", json={"id": a["id"]}).status_code == 404


def test_jai_postule_range_tout_de_suite_si_possible(boite, monkeypatch):
    """Rangement Gmail activé : le mail quitte « À faire » pour le libellé du
    mode dès le clic ; un relevé en cours ou Gmail injoignable : au suivant."""
    from boite import libelles
    from routes import reponses
    uid, serveur, _ = boite
    a = _action_postuler(uid, serveur)
    appels = []
    monkeypatch.setattr(config, "libelles_gmail_actifs", lambda: True)
    monkeypatch.setattr(libelles, "ranger_au_fil_de_l_eau", lambda u, **_: appels.append(u) or {"ranges": 1})
    r = serveur.client.post("/api/actions/postule", json={"id": a["id"]}).json()
    assert r["range"] is True and r["message"].endswith("Gmail est à jour.") and appels == [uid]

    def injoignable(u, **_):
        from boite.imap import ErreurImap
        raise ErreurImap("connexion refusée")
    monkeypatch.setattr(libelles, "ranger_au_fil_de_l_eau", injoignable)
    r = serveur.client.post("/api/actions/postule/annuler", json={"id": a["id"]}).json()
    assert r["ok"] and r["range"] is False
    assert reponses._ranger_maintenant(uid) is False


def test_page_jai_postule_et_lire_le_mail():
    c = (RACINE / "static" / "js" / "candidatures.js").read_text(encoding="utf-8")
    assert "data-jai-postule=" in c and ">J'ai postulé</button>" in c and "data-annuler-postule=" in c
    assert "Dans Gmail, ouvre le libellé Chasseur/À faire." in c and "Copier l'objet" in c
    assert "<summary>Lire le mail</summary>" in c and "${esc(a.texte)}" in c
    # D288 : pas en base, lu dans Gmail à l'ouverture, affiché par textContent (jamais en HTML)
    assert 'data-lire-gmail="${esc(a.id)}"' in c and "api.texteMail(details.dataset.lireGmail)" in c
    assert "p.textContent = texte;" in c and "Le texte de ce mail n'est pas gardé" not in c


# ─── Archive de l'alternance (D232) : jamais d'action (D288) ─────────────────
def test_mail_de_l_archive_ni_action_ni_notification_ni_rappel_ni_brouillon(boite):
    """Des actions avaient été écrites sur les réponses de l'archive à la
    conversion D280 : elles ne comptent plus nulle part, sans rien changer en base."""
    from boite.libelles import mails_rattaches
    from shared import evenements
    uid, _, _ = boite
    eid, _ = entreprise(uid, "Ancienne", ["rh@ancienne.fr"])
    with SessionLocal() as db:
        for i, (t, typ) in enumerate((("repondre", "humaine"), ("postuler", "automatique"), ("ecrire", "humaine"))):
            mid = make_msgid(domain="ancienne.fr")
            db.add(ReponseMail(user_id=uid, message_id=mid, entreprise_id=eid, mode="alternance", recu_le=IL_Y_A_2J,
                               type=typ, etat="archive", categorie="positive", brouillon="Bonjour" if i == 0 else "",
                               actions=[a_faire.nouvelle(t, "rh2@ancienne.fr" if t == "ecrire" else "", mid,
                                                         IL_Y_A_2J)]))
        db.commit()
    assert boite_db.actions_ouvertes(uid) == [] and boite_db.actions_ouvertes(uid, "alternance") == []
    envoyees = []
    assert evenements.rappel(uid, notifier=lambda u, n: envoyees.append(n)) == 0
    assert evenements.actions(uid, maintenant=MAINTENANT, notifier=lambda u, n: envoyees.append(n)) == 0
    assert envoyees == [] and boite_db.brouillons_a_deposer(uid) == []
    assert {m["libelle"] for m in mails_rattaches(uid) if m["reponse_id"]} == {"Chasseur/Alternance"}
    with SessionLocal() as db:                                              # rien d'écrit
        assert all(r.actions[0]["etat"] == "ouverte" for r in db.query(ReponseMail).filter_by(etat="archive"))
