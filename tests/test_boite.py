"""Boîte de réception (D229) : lecture seule, rattachement sans IA, tri,
statuts protégés, données personnelles jamais lues ni gardées. Faux serveur
IMAP (vrai protocole par paire de sockets), fausse IA, base de test."""

import json
from datetime import timedelta
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid

import pytest
from sqlalchemy import select

from boite import imap as imap_mod
from boite import mail as mail_mod
from boite.imap import CommandeInterdite, Lecture
from boite.releve import relever
from database import boite_db
from database.connexion import SessionLocal
from database.dates import maintenant_utc
from database.entreprises_db import ajouter_entreprises, modifier_statut_suivi
from database.models import Entreprise, EntrepriseMode, EtatAdresse, HistoriqueStatut, ReponseMail
from shared import config
from tests.conftest import compte_verifie, reponse_chat
from tests.faux_imap import ENVOYES, FauxServeurImap

MOI = "moi@gmail.com"
MAINTENANT = maintenant_utc()
IL_Y_A_10J = MAINTENANT - timedelta(days=10)
IL_Y_A_2J = MAINTENANT - timedelta(days=2)
PERSO = "Coucou, on se voit samedi pour l'anniversaire de Léa ?"


# ─── Fabrique de mails ────────────────────────────────────────────────────────
def mail(de, sujet, corps, *, a=MOI, quand=IL_Y_A_2J, repond_a=None, entetes=None) -> bytes:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = de, a, sujet
    m["Date"] = format_datetime(quand)
    m["Message-ID"] = make_msgid(domain=de.split("@")[-1].strip(">"))
    if repond_a:
        m["In-Reply-To"] = m["References"] = repond_a
    for k, v in (entetes or {}).items():
        m[k] = v
    m.set_content(corps)
    return m.as_bytes()


def bounce(adresse, code, origine_id, quand=IL_Y_A_2J) -> bytes:
    action = "failed" if code.startswith("5") else "delayed"
    return (f"From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>\r\nTo: {MOI}\r\n"
            f"Subject: Delivery Status Notification\r\nDate: {format_datetime(quand)}\r\n"
            f"Message-ID: {make_msgid(domain='googlemail.com')}\r\nMIME-Version: 1.0\r\n"
            'Content-Type: multipart/report; report-type=delivery-status; boundary="B"\r\n\r\n'
            "--B\r\nContent-Type: text/plain\r\n\r\nL'adresse est introuvable.\r\n"
            "--B\r\nContent-Type: message/delivery-status\r\n\r\nReporting-MTA: dns; googlemail.com\r\n\r\n"
            f"Final-Recipient: rfc822; {adresse}\r\nAction: {action}\r\nStatus: {code}\r\n\r\n"
            f"--B\r\nContent-Type: text/rfc822-headers\r\n\r\nMessage-ID: {origine_id}\r\nTo: {adresse}\r\n\r\n"
            "--B--\r\n").encode()


# ─── Données ──────────────────────────────────────────────────────────────────
def entreprise(user_id, nom, adresses, modes=("stage",), quand=IL_Y_A_10J, statut="envoye") -> tuple[int, dict]:
    """Entreprise envoyée dans `modes` ; retourne (id, {mode: Message-ID})."""
    ajouter_entreprises(user_id, [{"siret": nom, "nom": nom}], mode=modes[0])
    with SessionLocal() as db:
        e = db.scalars(select(Entreprise).where(Entreprise.user_id == user_id, Entreprise.nom_commercial == nom)).one()
        e.emails_trouves = list(adresses)
        ids = {}
        for mode in modes:
            m = next((x for x in e.modes if x.mode == mode), None)
            if m is None:
                m = EntrepriseMode(user_id=user_id, mode=mode)
                e.modes.append(m)
            m.mail_envoye, m.mail_envoye_le, m.mail_destinataires, m.statut_suivi = True, quand, list(adresses), statut
            ids[mode] = make_msgid(domain="gmail.com")
        db.commit()
        eid = e.id
    for mode, mid in ids.items():
        boite_db.enregistrer_envoi(user_id, eid, mode, mid, adresses, quand)
    return eid, ids


def statut(user_id, eid, mode="stage"):
    with SessionLocal() as db:
        return db.scalars(select(EntrepriseMode.statut_suivi).where(
            EntrepriseMode.entreprise_id == eid, EntrepriseMode.mode == mode)).one()


class IA:
    """Réponses de la fausse IA selon la consigne : tri d'après le texte du
    mail, brouillon fixe. Note les textes reçus."""

    def __init__(self, faux, brouillon="Bonjour,\n\nAvec plaisir pour un entretien. Je reste disponible.\n\nCordialement,\nAlice Martin"):
        self.recus = []
        self.brouillon = brouillon
        faux.panne = self

    def __call__(self, corps):
        texte = corps["messages"][-1]["content"]
        self.recus.append(texte)
        if "Classe-la" in texte:
            if "ne donnerons pas suite" in texte:
                return reponse_chat(json.dumps({"categorie": "refus", "phrase": "nous ne donnerons pas suite"}))
            if "entretien" in texte:
                return reponse_chat(json.dumps({"categorie": "positive", "phrase": "Pouvons-nous convenir d'un entretien jeudi ?"}))
            if "inventée" in texte:
                return reponse_chat(json.dumps({"categorie": "positive", "phrase": "Une phrase qui n'existe pas dans le mail"}))
            return reponse_chat(json.dumps({"categorie": "autre", "phrase": "Merci pour votre message"}))
        if "Écris la réponse" in texte:
            return reponse_chat(json.dumps({"texte": self.brouillon}))
        return None


@pytest.fixture
def boite(utilisateur, smtp_simule, ia):
    client, uid = utilisateur("a@test.fr", prenom="Alice", nom="Martin")
    from database.profil_db import sauvegarder_profil
    sauvegarder_profil(uid, {"prenom": "Alice", "nom": "Martin", "competences": ["Python"]}, mode="stage")
    compte_verifie(smtp_simule, uid, MOI)
    serveur = FauxServeurImap(MOI, f"mdp-de-{MOI}")
    serveur.client = client   # client connecté de l'utilisateur (suivi des candidatures)
    return uid, serveur, IA(ia)


def faire(uid, serveur, **k):
    return relever(uid, fabrique=serveur.fabrique, **k)


# ─── Lecture seule ────────────────────────────────────────────────────────────
def test_lecture_seule_examine_peek_et_rien_d_autre(boite):
    uid, serveur, _ = boite
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"])
    u = serveur.ajouter(mail("RH <rh@gamma.fr>", "Re: candidature", "Bonjour, nous ne donnerons pas suite.",
                             repond_a=ids["stage"]))
    r = faire(uid, serveur)
    assert len(r["decisions"]) == 1 and not r["alertes"]
    noms = set(serveur.noms())
    assert noms <= {"CAPABILITY", "LOGIN", "LIST", "EXAMINE", "UID SEARCH", "UID FETCH", "LOGOUT"}
    assert "SELECT" not in noms and "UID STORE" not in noms and "APPEND" not in noms
    fetchs = [a for c, a in serveur.commandes if c == "UID FETCH"]
    assert all("BODY[" not in a.upper().replace("BODY.PEEK[", "") for a in fetchs)
    assert all("X-GM-LABELS" not in a.upper() for a in fetchs)
    assert serveur.drapeaux(u) == set()          # toujours non lu


def test_la_garde_refuse_toute_ecriture_avant_le_serveur(boite):
    uid, serveur, _ = boite
    lecture = Lecture({"identifiant": MOI, "mot_de_passe": f"mdp-de-{MOI}"}, serveur.fabrique)
    with lecture:
        lecture.examiner("INBOX")
        for elements in ("(BODY[])", "(RFC822)", "(UID X-GM-LABELS)", "(BODY[TEXT])"):
            with pytest.raises(CommandeInterdite):
                lecture._fetch([1], elements)
        for commande in ("STORE", "COPY", "MOVE", "EXPUNGE", "APPEND", "SELECT"):
            with pytest.raises(CommandeInterdite):
                lecture._verifier(commande)
    assert not any(c in ("UID STORE", "SELECT", "APPEND") for c in serveur.noms())


def test_drapeau_change_malgre_peek_alerte_et_remise_en_etat(boite):
    uid, serveur, _ = boite
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"])
    serveur.marque_lu_au_peek = True               # serveur fautif
    non_lu = serveur.ajouter(mail("rh@gamma.fr", "Re: candidature", "nous ne donnerons pas suite", repond_a=ids["stage"]))
    deja_lu = serveur.ajouter(mail("rh@gamma.fr", "Autre", "Merci pour votre message"), drapeaux={"\\Seen"})
    r = faire(uid, serveur)
    assert any("ALERTE" in a for a in r["alertes"]) and any("remis comme avant" in a for a in r["alertes"])
    assert serveur.drapeaux(non_lu) == set() and serveur.drapeaux(deja_lu) == {"\\Seen"}
    stores = [a for c, a in serveur.commandes if c == "UID STORE"]
    assert stores and all("\\Seen" in a and "-FLAGS" in a for a in stores)


# ─── Données personnelles ─────────────────────────────────────────────────────
def test_mail_personnel_jamais_lu_ni_garde_ni_envoye_a_l_ia(boite, capsys):
    uid, serveur, ia = boite
    entreprise(uid, "Gamma", ["rh@gamma.fr"])
    perso = serveur.ajouter(mail("Léa <lea.amie@gmail.com>", "Anniversaire", PERSO))
    pub = serveur.ajouter(mail("promo@boutique.fr", "Soldes -50 %", "Profitez des soldes",
                               entetes={"List-Unsubscribe": "<mailto:x@boutique.fr>"}))
    r = faire(uid, serveur, journal=print)
    assert r["decisions"] == []
    # Recherche côté serveur : ni leurs en-têtes ni leur corps ne sont partis
    for u in (perso, pub):
        assert all(x[1] != u for x in serveur.entetes_lus | serveur.lus)
    assert not any(PERSO[:20] in t or "lea.amie" in t for t in ia.recus)
    sortie = capsys.readouterr().out
    assert "lea.amie" not in sortie and "Anniversaire" not in sortie and "boutique" not in sortie
    boite_db.appliquer(uid, r["decisions"])
    with SessionLocal() as db:
        assert db.scalars(select(ReponseMail)).all() == []


def test_mail_d_un_domaine_contacte_mais_hors_fenetre_ecarte(boite):
    uid, serveur, ia = boite
    entreprise(uid, "Vieille", ["rh@vieille.fr"], quand=MAINTENANT - timedelta(days=200))
    serveur.ajouter(mail("rh@vieille.fr", "Newsletter", "Bonjour"))
    r = faire(uid, serveur, depuis_jours=30)
    assert r["decisions"] == [] and ia.recus == []


# ─── Bounces ──────────────────────────────────────────────────────────────────
def test_bounce_definitif_invalide_l_adresse_et_sans_contact(boite):
    uid, serveur, ia = boite
    eid, ids = entreprise(uid, "Acme", ["rh@acme.fr"])
    serveur.ajouter(bounce("rh@acme.fr", "5.1.1", ids["stage"]))
    r = faire(uid, serveur)
    (d,) = r["decisions"]
    assert (d["type"], d["code_bounce"], d["raison_bounce"], d["invalider"]) == ("bounce", "5.1.1", "inexistante", True)
    assert d["statut_apres"] == "bounce" and ia.recus == []
    bilan = boite_db.appliquer(uid, r["decisions"])
    assert bilan["invalidees"] == 1 and bilan["sans_contact"] == ["Acme"]
    assert boite_db.adresses_invalides(uid) == {"rh@acme.fr"}
    assert statut(uid, eid) == "bounce"


def test_echec_temporaire_et_boite_pleine_seulement_notes(boite):
    uid, serveur, _ = boite
    eid, ids = entreprise(uid, "Acme", ["rh@acme.fr"])
    eid2, ids2 = entreprise(uid, "Beta", ["contact@beta.fr"])
    serveur.ajouter(bounce("rh@acme.fr", "4.4.1", ids["stage"]))
    serveur.ajouter(bounce("contact@beta.fr", "5.2.2", ids2["stage"]))
    r = faire(uid, serveur)
    assert [d["invalider"] for d in r["decisions"]] == [False, False]
    boite_db.appliquer(uid, r["decisions"])
    assert boite_db.adresses_invalides(uid) == set()
    assert statut(uid, eid) == "envoye" and statut(uid, eid2) == "envoye"


def test_bounce_d_un_mail_personnel_lu_mais_jamais_garde(boite):
    uid, serveur, _ = boite
    entreprise(uid, "Acme", ["rh@acme.fr"])
    serveur.ajouter(bounce("ami@perso.fr", "5.1.1", "<perso-123@gmail.com>"))
    r = faire(uid, serveur)
    assert r["decisions"] == [] and r["compteurs"]["non_rattaches"] == 1


def test_adresse_invalide_jamais_reutilisee_par_l_envoi(boite, smtp_simule):
    uid, serveur, _ = boite
    import spontanees.envoi as envoyeur
    eid, ids = entreprise(uid, "Acme", ["rh@acme.fr"])
    serveur.ajouter(bounce("rh@acme.fr", "5.1.1", ids["stage"]))
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    # Même adresse, autre mode : jamais visée
    with SessionLocal() as db:
        e = db.get(Entreprise, eid)
        e.modes.append(EntrepriseMode(user_id=uid, mode="job"))
        e.extra = {**(e.extra or {}), "validation_emails": {"rh@acme.fr": "manuelle"}}
        db.commit()
    envoyeur.PAUSE_ENTRE_MAILS = (0, 0)
    assert envoyeur.main(uid, limite=5, mode="job")["envoyes"] == 0
    assert not smtp_simule.messages
    assert statut(uid, eid, "job") in ("envoye", None) and not _envoyee(eid, "job")


def _envoyee(eid, mode):
    with SessionLocal() as db:
        return db.scalars(select(EntrepriseMode.mail_envoye).where(
            EntrepriseMode.entreprise_id == eid, EntrepriseMode.mode == mode)).one()


# ─── Réponses automatiques et humaines ────────────────────────────────────────
def test_absence_notee_sans_changer_le_statut_ni_l_ia(boite):
    uid, serveur, ia = boite
    eid, ids = entreprise(uid, "Beta", ["rh@beta.fr"])
    serveur.ajouter(mail("rh@beta.fr", "Absence du bureau", "Je suis absente jusqu'au 5.",
                         repond_a=ids["stage"], entetes={"Auto-Submitted": "auto-replied"}))
    r = faire(uid, serveur)
    (d,) = r["decisions"]
    assert d["type"] == "automatique" and not d.get("statut_vise") and ia.recus == []
    boite_db.appliquer(uid, r["decisions"])
    assert statut(uid, eid) == "envoye"


def test_refus_rattache_par_message_id_puis_statut_et_historique(boite):
    uid, serveur, ia = boite
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"])
    serveur.ajouter(mail("RH <rh@gamma.fr>", "Re: candidature",
                         "Bonjour,\nnous ne donnerons pas suite à votre candidature.\n\n> Mon mail cité", repond_a=ids["stage"]))
    r = faire(uid, serveur)
    (d,) = r["decisions"]
    assert (d["par"], d["mode"], d["categorie"], d["statut_apres"], d["brouillon"]) == ("message_id", "stage", "refus", "refus", "")
    assert "Mon mail cité" not in d["texte"]
    assert boite_db.appliquer(uid, r["decisions"])["statuts"] == 1
    assert statut(uid, eid) == "refus"
    with SessionLocal() as db:
        (h,) = db.scalars(select(HistoriqueStatut)).all()
        assert (h.ancien, h.nouveau, h.source) == ("envoye", "refus", "boite")


def test_entretien_brouillon_controle_et_typographie(boite):
    uid, serveur, ia = boite
    eid, ids = entreprise(uid, "Delta", ["jobs@delta.fr"])
    serveur.ajouter(mail("jobs@delta.fr", "Re: candidature",
                         "Bonjour, votre profil nous intéresse. Pouvons-nous convenir d'un entretien jeudi ?",
                         repond_a=ids["stage"]))
    (d,) = faire(uid, serveur)["decisions"]
    assert (d["categorie"], d["statut_apres"]) == ("positive", "entretien")
    assert d["brouillon"].startswith("Bonjour,") and "Alice Martin" in d["brouillon"], d["brouillon_note"]
    assert d["brouillon_note"] == ""


def test_brouillon_qui_invente_est_refuse(boite):
    uid, serveur, ia = boite
    ia.brouillon = "Bonjour,\nJe maîtrise Kubernetes et je suis disponible.\nAlice Martin"
    eid, ids = entreprise(uid, "Delta", ["jobs@delta.fr"])
    serveur.ajouter(mail("jobs@delta.fr", "Re", "Pouvons-nous convenir d'un entretien jeudi ?", repond_a=ids["stage"]))
    (d,) = faire(uid, serveur)["decisions"]
    assert d["brouillon"] == "" and "Kubernetes" in d["brouillon_note"]


def test_justification_absente_du_mail_a_trier(boite):
    uid, serveur, _ = boite
    eid, ids = entreprise(uid, "Eps", ["rh@eps.fr"])
    serveur.ajouter(mail("rh@eps.fr", "Re", "Une réponse inventée par personne.", repond_a=ids["stage"]))
    r = faire(uid, serveur)
    (d,) = r["decisions"]
    assert d["etat"] == "a_trier" and "justification" in d["raison_a_trier"]
    boite_db.appliquer(uid, r["decisions"])
    assert statut(uid, eid) == "envoye"


def test_ia_en_panne_a_trier(boite, ia):
    uid, serveur, _ = boite
    import httpx
    ia.panne = lambda corps: httpx.Response(500, json={"error": "panne"})
    eid, ids = entreprise(uid, "Eps", ["rh@eps.fr"])
    serveur.ajouter(mail("rh@eps.fr", "Re", "nous ne donnerons pas suite", repond_a=ids["stage"]))
    (d,) = faire(uid, serveur)["decisions"]
    assert d["etat"] == "a_trier" and d["categorie"] == ""


# ─── Modes et ambiguïtés ──────────────────────────────────────────────────────
def test_message_id_donne_le_mode_meme_si_l_entreprise_est_dans_deux_modes(boite):
    uid, serveur, _ = boite
    eid, ids = entreprise(uid, "Zeta", ["rh@zeta.fr"], modes=("stage", "job"))
    serveur.ajouter(mail("rh@zeta.fr", "Re", "nous ne donnerons pas suite", repond_a=ids["job"]))
    r = faire(uid, serveur)
    (d,) = r["decisions"]
    assert (d["mode"], d["etat"]) == ("job", "traitee")
    boite_db.appliquer(uid, r["decisions"])
    assert statut(uid, eid, "job") == "refus" and statut(uid, eid, "stage") == "envoye"


def test_domaine_contacte_dans_deux_modes_a_trier_avec_les_candidates(boite):
    uid, serveur, _ = boite
    eid, _ = entreprise(uid, "Zeta", ["rh@zeta.fr"], modes=("stage", "job"))
    serveur.ajouter(mail("directeur@zeta.fr", "Votre candidature", "nous ne donnerons pas suite"))
    r = faire(uid, serveur)
    (d,) = r["decisions"]
    assert d["etat"] == "a_trier" and d["mode"] == "" and {c["mode"] for c in d["candidats"]} == {"stage", "job"}
    boite_db.appliquer(uid, r["decisions"])
    assert statut(uid, eid, "job") == "envoye" and statut(uid, eid, "stage") == "envoye"
    (rep,) = boite_db.lire_reponses(uid, "stage")
    assert boite_db.rattacher_a_la_main(uid, rep["id"], eid, "job")
    assert boite_db.lire_reponses(uid, "job")[0]["mode"] == "job"


def test_domaine_grand_public_seule_l_adresse_exacte(boite):
    uid, serveur, _ = boite
    entreprise(uid, "Artisan", ["artisan.dupont@gmail.com"])
    serveur.ajouter(mail("quelquun@gmail.com", "Salut", PERSO))
    serveur.ajouter(mail("artisan.dupont@gmail.com", "Re", "nous ne donnerons pas suite"))
    r = faire(uid, serveur)
    assert [d["expediteur"] for d in r["decisions"]] == ["artisan.dupont@gmail.com"]


# ─── Statuts protégés, recul, relancée, annulation ────────────────────────────
def test_statut_pose_a_la_main_jamais_ecrase(boite):
    uid, serveur, _ = boite
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"])
    assert modifier_statut_suivi(uid, eid, "entretien", "stage")
    serveur.ajouter(mail("rh@gamma.fr", "Re", "nous ne donnerons pas suite", repond_a=ids["stage"]))
    r = faire(uid, serveur)
    boite_db.appliquer(uid, r["decisions"])
    assert statut(uid, eid) == "entretien"
    (rep,) = boite_db.lire_reponses(uid, "stage")
    assert rep["etat"] == "a_trier" and "protégé" in rep["raison_a_trier"]


def test_relancee_avance_automatiquement(boite):
    uid, serveur, _ = boite
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"], statut="relancee")
    serveur.ajouter(mail("rh@gamma.fr", "Re", "nous ne donnerons pas suite", repond_a=ids["stage"]))
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    assert statut(uid, eid) == "refus"


def test_a_repondre_pose_par_la_boite_avance_mais_ne_recule_pas(boite):
    uid, _, _ = boite
    eid, _ = entreprise(uid, "Gamma", ["rh@gamma.fr"], statut="a_repondre")
    with SessionLocal() as db:
        # a_repondre sans trace de la boîte : posé à la main, protégé
        assert boite_db.decider_statut(db, uid, eid, "stage", "refus")["apres"] == ""
        db.add(HistoriqueStatut(user_id=uid, entreprise_id=eid, mode="stage", ancien="envoye", nouveau="a_repondre",
                                source="boite"))
        db.flush()
        assert boite_db.decider_statut(db, uid, eid, "stage", "entretien")["apres"] == "entretien"
        assert boite_db.decider_statut(db, uid, eid, "stage", "refus")["apres"] == "refus"
        assert boite_db.decider_statut(db, uid, eid, "stage", "bounce")["apres"] == ""
        m = db.scalars(select(EntrepriseMode).where(EntrepriseMode.entreprise_id == eid)).one()
        m.statut_suivi = "entretien"
        db.add(HistoriqueStatut(user_id=uid, entreprise_id=eid, mode="stage", ancien="a_repondre", nouveau="entretien",
                                source="boite"))
        db.flush()
        # Entretien ne redevient pas refusée sans moi
        assert boite_db.decider_statut(db, uid, eid, "stage", "refus")["apres"] == ""
        db.rollback()


def test_annuler_remet_statut_et_adresse(boite):
    uid, serveur, _ = boite
    eid, ids = entreprise(uid, "Acme", ["rh@acme.fr"])
    serveur.ajouter(bounce("rh@acme.fr", "5.1.1", ids["stage"]))
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    (rep,) = boite_db.lire_reponses(uid, "stage")
    assert boite_db.annuler(uid, rep["id"])["ok"]
    assert statut(uid, eid) == "envoye" and boite_db.adresses_invalides(uid) == set()
    with SessionLocal() as db:
        sources = [h.source for h in db.scalars(select(HistoriqueStatut).order_by(HistoriqueStatut.id))]
    assert sources == ["boite", "annulation"]


def test_reponse_deja_faite_repondue_sans_brouillon_ni_statut(boite):
    uid, serveur, _ = boite
    eid, ids = entreprise(uid, "Delta", ["jobs@delta.fr"])
    brut = mail("jobs@delta.fr", "Re", "Pouvons-nous convenir d'un entretien jeudi ?", repond_a=ids["stage"])
    serveur.ajouter(brut)
    rid = mail_mod.message_id(mail_mod.lire(brut))
    serveur.ajouter(mail(MOI, "Re: Re", "Avec plaisir", a="jobs@delta.fr", repond_a=rid, quand=MAINTENANT), dossier=ENVOYES)
    r = faire(uid, serveur)
    (d,) = r["decisions"]
    assert (d["etat"], d["categorie"], d["brouillon"], d.get("statut_apres")) == ("repondue", "positive", "", "")
    boite_db.appliquer(uid, r["decisions"])
    assert statut(uid, eid) == "envoye"


def test_deux_releves_ne_notent_qu_une_fois(boite):
    uid, serveur, _ = boite
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"])
    serveur.ajouter(mail("rh@gamma.fr", "Re", "nous ne donnerons pas suite", repond_a=ids["stage"]))
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    r = faire(uid, serveur)
    assert r["decisions"] == [] and r["compteurs"]["deja_notes"] == 1


# ─── Script : lecture seule par défaut, --appliquer avec sauvegarde ───────────
def test_script_lecture_seule_n_ecrit_rien_puis_appliquer(boite, monkeypatch, tmp_path, capsys):
    uid, serveur, _ = boite
    from scripts import boite as script
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"])
    serveur.ajouter(mail("rh@gamma.fr", "Re", "nous ne donnerons pas suite", repond_a=ids["stage"]))
    assert script.main(["--utilisateur", str(uid)], fabrique=serveur.fabrique) == 0
    sortie = capsys.readouterr().out
    assert "Gamma [stage]" in sortie and "statut envoye → refus" in sortie and "rien n'est écrit" in sortie
    assert statut(uid, eid) == "envoye" and boite_db.lire_reponses(uid) == []
    assert script.main(["--utilisateur", str(uid), "--appliquer"], fabrique=serveur.fabrique) == 0
    assert statut(uid, eid) == "refus"
    assert list((tmp_path / "data" / "sauvegardes").glob("*.db"))


def test_script_appliquer_refuse_pendant_une_campagne(boite, monkeypatch, tmp_path):
    uid, serveur, _ = boite
    from scripts import boite as script
    from shared.verrous import CAMPAGNE, Verrou
    v = Verrou(CAMPAGNE)
    assert v.prendre()
    try:
        assert script.main(["--utilisateur", str(uid), "--appliquer"], fabrique=serveur.fabrique) == 3
    finally:
        v.liberer()
    assert serveur.commandes == []


# ─── Envoi : Message-ID noté ──────────────────────────────────────────────────
def test_envoi_note_le_message_id_sauf_en_mode_test(utilisateur, smtp_simule):
    import spontanees.envoi as envoyeur
    from database.entreprises_db import lire_entreprises, sauvegarder_enrichissement
    from database.models import Envoi
    envoyeur.PAUSE_ENTRE_MAILS = (0, 0)
    _, uid = utilisateur("a@test.fr", prenom="A", nom="B")
    compte_verifie(smtp_simule, uid, MOI)
    ajouter_entreprises(uid, [{"siret": "S1", "nom": "Un"}])
    liste = lire_entreprises(uid)
    liste[0]["emails_trouves"] = ["rh@un.fr"]
    sauvegarder_enrichissement(uid, liste)
    assert envoyeur.main(uid, limite=5)["envoyes"] == 1
    with SessionLocal() as db:
        (v,) = db.scalars(select(Envoi)).all()
    envoye = smtp_simule.messages[-1][-1]
    assert v.message_id == envoye["Message-ID"] and v.destinataires == ["rh@un.fr"] and v.mode == "alternance"


def test_envoi_en_mode_test_ne_note_rien(utilisateur, smtp_simule):
    import spontanees.envoi as envoyeur
    from database.entreprises_db import lire_entreprises, sauvegarder_enrichissement
    from database.models import Envoi
    envoyeur.PAUSE_ENTRE_MAILS = (0, 0)
    _, uid = utilisateur("a@test.fr", prenom="A", nom="B")
    compte_verifie(smtp_simule, uid, MOI, mode_test=True)
    ajouter_entreprises(uid, [{"siret": "S1", "nom": "Un"}])
    liste = lire_entreprises(uid)
    liste[0]["emails_trouves"] = ["rh@un.fr"]
    sauvegarder_enrichissement(uid, liste)
    envoyeur.main(uid, limite=5)
    with SessionLocal() as db:
        assert db.scalars(select(Envoi)).all() == []
    assert smtp_simule.messages[-1][-1]["X-Chasseur-Essai"] == "1"      # marqueur d'essai (D278)


def test_mail_d_essai_jamais_lu_comme_une_reponse(boite):
    """D278 : un mail portant le marqueur d'essai est laissé de côté par le relevé, même
    s'il semble répondre à une candidature ; un mail de l'entreprise à côté est traité."""
    uid, serveur, ia = boite
    eid, ids = entreprise(uid, "Delta", ["rh@delta.fr"])
    serveur.ajouter(mail("rh@delta.fr", "[TEST → rh@delta.fr] Candidature", "Essai.", repond_a=ids["stage"],
                         entetes={"X-Chasseur-Essai": "1"}))
    serveur.ajouter(mail("rh@delta.fr", "Re: candidature", "Nous ne donnerons pas suite.", repond_a=ids["stage"]))
    r = faire(uid, serveur)
    (d,) = r["decisions"]
    assert d["categorie"] == "refus" and r["compteurs"]["essais"] == 1
    assert not any("Essai." in t for t in ia.recus)                   # jamais envoyé à l'IA


def test_envoi_reel_sans_marqueur_d_essai(utilisateur, smtp_simule):
    import spontanees.envoi as envoyeur
    from database.entreprises_db import lire_entreprises, sauvegarder_enrichissement
    envoyeur.PAUSE_ENTRE_MAILS = (0, 0)
    _, uid = utilisateur("a@test.fr", prenom="A", nom="B")
    compte_verifie(smtp_simule, uid, MOI)
    ajouter_entreprises(uid, [{"siret": "S1", "nom": "Un"}])
    liste = lire_entreprises(uid)
    liste[0]["emails_trouves"] = ["rh@un.fr"]
    sauvegarder_enrichissement(uid, liste)
    envoyeur.main(uid, limite=5)
    assert smtp_simule.messages[-1][-1]["X-Chasseur-Essai"] is None


# ─── Brouillon Gmail, interface ───────────────────────────────────────────────
def test_brouillon_gmail_coupe_par_defaut_puis_append(boite, monkeypatch):
    uid, serveur, _ = boite
    from boite import brouillons
    eid, ids = entreprise(uid, "Delta", ["jobs@delta.fr"])
    serveur.ajouter(mail("jobs@delta.fr", "Re", "Pouvons-nous convenir d'un entretien jeudi ?", repond_a=ids["stage"]))
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    (rep,) = boite_db.lire_reponses(uid)
    serveur.commandes.clear()
    with pytest.raises(CommandeInterdite):
        brouillons.deposer(uid, rep["id"], fabrique=serveur.fabrique)
    assert serveur.commandes == []                 # aucune connexion
    monkeypatch.setenv("BOITE_BROUILLONS_GMAIL", "true")
    brouillons.deposer(uid, rep["id"], fabrique=serveur.fabrique)
    assert "APPEND" in serveur.noms() and "UID STORE" not in serveur.noms()
    from tests.faux_imap import BROUILLONS
    (b,) = serveur.dossiers[BROUILLONS]
    assert b"In-Reply-To" in b["octets"] and "\\Draft" in b["drapeaux"]


def test_onglet_reponses_filtres_brouillon_et_annuler(boite):
    uid, serveur, _ = boite
    eid, ids = entreprise(uid, "Delta", ["jobs@delta.fr"])
    serveur.ajouter(mail("jobs@delta.fr", "Re", "Pouvons-nous convenir d'un entretien jeudi ?", repond_a=ids["stage"]))
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    client = serveur.client
    client.mode = "stage"
    r = client.get("/api/reponses", params={"categorie": "positive"}).json()
    (rep,) = r["reponses"]
    assert rep["entreprise"] == "Delta" and r["brouillons_gmail"] is False
    assert client.get("/api/reponses", params={"categorie": "refus"}).json()["reponses"] == []
    client.mode = "job"
    assert client.get("/api/reponses").json()["reponses"] == []
    assert len(client.get("/api/reponses", params={"tous_modes": "true"}).json()["reponses"]) == 1
    assert client.post("/api/reponses/brouillon", json={"id": rep["id"], "texte": "Modifié"}).json()["ok"]
    assert client.post("/api/reponses/brouillon_gmail", json={"id": rep["id"]}).status_code == 403
    assert client.post("/api/reponses/annuler", json={"id": rep["id"]}).json()["ok"]
    assert statut(uid, eid) == "envoye"


# ─── Analyse des mails (sans réseau) ──────────────────────────────────────────
@pytest.mark.parametrize("code,raison,definitif", [
    ("5.1.1", "inexistante", True), ("5.1.2", "domaine_introuvable", True), ("5.4.4", "domaine_introuvable", True),
    ("5.2.2", "boite_pleine", False), ("4.2.2", "boite_pleine", False), ("4.4.1", "autre", False), ("", "inconnue", False)])
def test_codes_de_bounce(code, raison, definitif):
    assert mail_mod.raison_du_code(code) == raison and mail_mod.definitif(code) is definitif


def test_types_de_mail():
    lire = lambda **e: mail_mod.lire(mail("x@y.fr", e.pop("sujet", "Re"), "t", entetes=e))  # noqa: E731
    assert mail_mod.type_de(lire(**{"Auto-Submitted": "auto-replied"})) == "automatique"
    assert mail_mod.type_de(lire(**{"X-Autoreply": "yes"})) == "automatique"
    assert mail_mod.type_de(lire(**{"Precedence": "auto_reply"})) == "automatique"
    assert mail_mod.type_de(lire(sujet="Absence du bureau")) == "automatique"
    assert mail_mod.type_de(lire(**{"X-Failed-Recipients": "a@b.fr"})) == "bounce"
    assert mail_mod.type_de(lire(sujet="Re: votre candidature")) == "humaine"


# ─── Mesure (scripts/mesurer_boite.py) ────────────────────────────────────────
def test_mesure_copie_la_base_sans_toucher_l_originale_et_justesse(tmp_path, capsys):
    import sqlite3
    from scripts import mesurer_boite
    base = tmp_path / "data" / "b.db"
    base.parent.mkdir()
    cx = sqlite3.connect(base)
    cx.execute("CREATE TABLE t (x)")
    cx.commit()
    cx.close()
    avant = base.stat().st_mtime_ns, base.read_bytes()
    copie = mesurer_boite.copier_base(base, tmp_path / "mesure")
    assert copie.parent == tmp_path / "mesure" and (base.stat().st_mtime_ns, base.read_bytes()) == avant
    fichier = tmp_path / "m.csv"
    fichier.write_text("n,date,expediteur,entreprise,mode,type,rattache_par,categorie_proposee,etat,annotation\n"
                       "1,d,a@x.fr,X,stage,humaine,message_id,refus,traitee,refus\n"
                       "2,d,b@y.fr,Y,stage,humaine,domaine,positive,traitee,demande_infos\n"
                       "3,d,c@z.fr,Z,job,bounce,adresse,bounce,traitee,bounce\n"
                       "4,d,d@w.fr,W,job,humaine,domaine,autre,a_trier,\n", encoding="utf-8")
    assert mesurer_boite.main(["justesse", str(fichier)]) == 0
    sortie = capsys.readouterr().out
    assert "Tri juste : 2/3" in sortie and "annoté demande_infos, proposé positive : 1" in sortie


# ─── Bounce définitif et secours (D228, D229) ─────────────────────────────────
def _dates_du_stage(uid):
    """Le mail du stage cite les dates du profil : sans elles, rien ne part."""
    from database.profil_db import lire_profil, sauvegarder_profil
    sauvegarder_profil(uid, {**lire_profil(uid, mode="stage"), "date_debut": "2027-03-01", "date_fin": "2027-08-31"},
                       mode="stage")


def _avec_secours(uid, nom, envoyee, secours):
    """Entreprise envoyée à `envoyee` seulement, avec d'autres adresses validées."""
    eid, ids = entreprise(uid, nom, [envoyee])
    with SessionLocal() as db:
        e = db.get(Entreprise, eid)
        e.emails_trouves = [envoyee, *secours]
        db.commit()
    return eid, ids


def test_bounce_definitif_pose_bounce_et_rend_prete_au_secours(boite, smtp_simule):
    import spontanees.envoi as envoyeur
    from shared.destinataire import RAISON_SECOURS
    uid, serveur, _ = boite
    _dates_du_stage(uid)
    eid, ids = _avec_secours(uid, "Acme", "rh@acme.fr", ["contact@acme.fr", "contact-uk@acme.com"])
    serveur.ajouter(bounce("rh@acme.fr", "5.1.1", ids["stage"]))
    # Lecture seule : ce qu'elle ferait, rien d'écrit
    (d,) = faire(uid, serveur)["decisions"]
    assert (d["statut_avant"], d["statut_apres"], d["secours_vise"]) == ("envoye", "bounce", "contact@acme.fr")
    from scripts.boite import ligne
    assert "prête à renvoyer à contact@acme.fr" in ligne(d)
    assert statut(uid, eid) == "envoye" and boite_db.adresses_invalides(uid) == set()
    assert envoyeur.pretes(uid, "stage") == []
    # Écrit : statut « bounce », adresse invalidée, prête pour le secours ; la boîte n'envoie rien
    bilan = boite_db.appliquer(uid, [d])
    assert bilan["a_renvoyer"] == ["Acme → contact@acme.fr"] and bilan["sans_contact"] == []
    assert statut(uid, eid) == "bounce" and smtp_simule.messages == []
    (p,) = envoyeur.pretes(uid, "stage")
    assert (p["id"], p["adresses"], p["raison"]) == (eid, ["contact@acme.fr"], RAISON_SECOURS)
    v = envoyeur.visees_apres_invalides(uid, "stage")[eid]
    assert (v["envoyee"], v["adresse"], v["invalides"]) == (True, "contact@acme.fr", ["rh@acme.fr"])
    # L'envoi (pas la boîte) vise le secours, une seule adresse
    assert envoyeur.main(uid, limite=10, mode="stage")["envoyes"] == 1
    assert [to for _, _, to, _ in smtp_simule.messages] == [["contact@acme.fr"]]
    assert statut(uid, eid) == "envoye"


def test_bounce_definitif_sans_secours_sans_contact(boite, smtp_simule):
    import spontanees.envoi as envoyeur
    uid, serveur, _ = boite
    _dates_du_stage(uid)
    eid, ids = _avec_secours(uid, "Solo", "rh@solo.fr", ["contact-uk@solo.com"])   # variante étrangère seulement
    serveur.ajouter(bounce("rh@solo.fr", "5.1.1", ids["stage"]))
    (d,) = faire(uid, serveur)["decisions"]
    assert d["secours_vise"] == ""
    bilan = boite_db.appliquer(uid, [d])
    assert bilan["sans_contact"] == ["Solo"] and bilan["a_renvoyer"] == []
    assert statut(uid, eid) == "bounce" and envoyeur.pretes(uid, "stage") == []
    assert envoyeur.main(uid, limite=10, mode="stage")["envoyes"] == 0 and smtp_simule.messages == []


def test_bounce_sur_un_statut_protege_ne_rend_pas_prete(boite, smtp_simule):
    import spontanees.envoi as envoyeur
    uid, serveur, _ = boite
    eid, ids = _avec_secours(uid, "Prise", "rh@prise.fr", ["contact@prise.fr"])
    with SessionLocal() as db:
        modifier_statut_suivi(uid, eid, "entretien", "stage")
    serveur.ajouter(bounce("rh@prise.fr", "5.1.1", ids["stage"]))
    (d,) = faire(uid, serveur)["decisions"]
    assert not d.get("statut_apres") and "secours_vise" not in d
    boite_db.appliquer(uid, [d])
    assert statut(uid, eid) == "entretien" and envoyeur.pretes(uid, "stage") == []


def test_interface_montre_le_secours_quand_l_adresse_retenue_est_invalide(boite):
    from shared.destinataire import RAISON_SECOURS
    uid, serveur, _ = boite
    client = serveur.client
    ajouter_entreprises(uid, [{"siret": "Neuve", "nom": "Neuve"}], mode="stage")
    with SessionLocal() as db:
        e = db.scalars(select(Entreprise).where(Entreprise.user_id == uid, Entreprise.nom_commercial == "Neuve")).one()
        e.emails_trouves = ["rh@neuve.fr", "contact@neuve.fr", "info@neuve.fr"]
        db.add(EtatAdresse(user_id=uid, email="rh@neuve.fr", etat="invalide", code="5.1.1", raison="inexistante"))
        db.commit()
        eid = e.id
    (p,) = [x for x in client.get("/api/spontanees/stats?mode=stage").json()["prochaines"] if x["id"] == eid]
    d = p["destinataire"]
    assert p["email"] == "contact@neuve.fr" and d["adresse"] == "contact@neuve.fr" and d["raison"] == RAISON_SECOURS
    assert d["invalides"] == ["rh@neuve.fr"] and "rh@neuve.fr" not in d["secours"] and not d["toutes_invalides"]
    # Bounce posé : listée à part, prête à renvoyer au secours
    eid2, _ = _avec_secours(uid, "Vue", "rh@vue.fr", ["contact@vue.fr"])
    with SessionLocal() as db:
        db.add(EtatAdresse(user_id=uid, email="rh@vue.fr", etat="invalide", code="5.1.1", raison="inexistante"))
        db.commit()
    modifier_statut_suivi(uid, eid2, "bounce", "stage")
    stats = client.get("/api/spontanees/stats?mode=stage").json()
    assert [(r["id"], r["adresse"], r["invalides"]) for r in stats["a_renvoyer"]] == [(eid2, "contact@vue.fr", ["rh@vue.fr"])]
    assert stats["a_envoyer"] == 2
