"""Candidatures faites ailleurs (D269) : accusés et suites repérés par l'objet,
triés par le tri du relevé, proposés dans « À traiter » ; date de départ ;
libellé « Chasseur/À rattacher » ; rien n'est créé sans confirmation ;
réponses suivantes rattachées ; « J'ai postulé » sur une offre et une
entreprise, avec lien. Faux serveur IMAP, fausse IA, base de test."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from boite import externes
from boite.imap import utf7_imap
from boite.lancement import relever_et_appliquer
from database import externes_db
from database.connexion import SessionLocal
from database.models import (Entreprise, EntrepriseMode, Envoi, HistoriqueStatut, PropositionExterne, ReponseMail,
                             User)
from tests.faux_imap import RECEPTION
from tests.test_boite import IL_Y_A_10J, IL_Y_A_2J, MAINTENANT, MOI, PERSO, boite, entreprise, mail  # noqa: F401

REFUS = "Bonjour,\nAprès étude, nous ne donnerons pas suite à votre candidature.\nCordialement"
ACCUSE = "Bonjour,\nNous avons bien reçu votre candidature et revenons vers vous rapidement."
A_RATTACHER = utf7_imap(externes.A_RATTACHER)


def depart(uid, quand):
    with SessionLocal() as db:
        db.get(User, uid).externes_depuis = quand
        db.commit()


def propositions(uid):
    with SessionLocal() as db:
        return db.scalars(select(PropositionExterne).where(PropositionExterne.user_id == uid)
                          .order_by(PropositionExterne.recu_le)).all()


def reperer(uid, serveur, **k):
    return externes.reperer(uid, fabrique=serveur.fabrique, maintenant=MAINTENANT, **k)


@pytest.fixture
def b(boite):   # noqa: F811
    uid, serveur, ia = boite
    depart(uid, MAINTENANT - timedelta(days=30))
    return uid, serveur, ia


def test_accuse_et_refus_proposes_avec_statut_du_tri_rien_n_est_cree(b):
    uid, serveur, ia = b
    serveur.ajouter(mail("OHana via JOIN <noreply@join.com>", "Merci pour votre candidature chez OHana Entreprise", ACCUSE))
    serveur.ajouter(mail("INSERM <noreply@softy.pro>",
                         "INSERM : Votre candidature au poste de Apprentissage Gestionnaire applicatif - H/F", REFUS))
    avant = {u: serveur.drapeaux(u) for u in serveur.uids()}
    r = reperer(uid, serveur)
    assert (r["proposees"], r["accuses"], r["alertes"]) == (2, 2, [])
    assert {u: serveur.drapeaux(u) for u in serveur.uids()} == avant          # drapeaux intacts
    inserm, ohana = sorted(propositions(uid), key=lambda p: p.entreprise)
    assert (inserm.entreprise, inserm.poste, inserm.mode, inserm.plateforme) == (
        "INSERM", "Apprentissage Gestionnaire applicatif", "alternance", "Softy")
    assert (inserm.categorie, inserm.statut_propose, inserm.justification) == ("refus", "refus", "nous ne donnerons pas suite")
    assert (ohana.entreprise, ohana.statut_propose, ohana.etat) == ("OHana Entreprise", "envoye", "a_traiter")
    with SessionLocal() as db:   # rien de créé avant confirmation
        assert db.scalars(select(EntrepriseMode)).all() == [] and db.scalars(select(ReponseMail)).all() == []
    assert reperer(uid, serveur)["proposees"] == 0                           # jamais deux fois


def test_exclusions_date_de_depart_et_mails_rattaches(b):
    uid, serveur, _ = b
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"])
    for de, objet, corps, quand in [
        ("rh@gamma.fr", "Votre candidature", REFUS, IL_Y_A_2J),                       # rattaché par le relevé
        ("x@recruitmail.com", "Confirmez votre adresse e-mail pour votre candidature", "Cliquez", IL_Y_A_2J),
        ("alertes@indeed.com", "Alerte emploi : nouvelles offres pour votre candidature", "Offres", IL_Y_A_2J),
        ("l.finta@gmail.com", "votre candidature en BUT2 info a l'IUT", "Bulletin", IL_Y_A_2J),
        ("acme@acme.fr", "Re: Votre candidature", "Réponse", IL_Y_A_2J),
        (MOI, "Votre candidature", "moi", IL_Y_A_2J),
        ("rh@ancienne.fr", "Votre candidature", REFUS, MAINTENANT - timedelta(days=60)),  # avant le départ
        ("ami@gmail.com", "Samedi", PERSO, IL_Y_A_2J),
    ]:
        serveur.ajouter(mail(de, objet, corps, quand=quand))
    assert reperer(uid, serveur)["proposees"] == 0
    depart(uid, MAINTENANT - timedelta(days=90))
    (p,) = (reperer(uid, serveur), propositions(uid))[1]
    assert (p.expediteur, p.entreprise) == ("rh@ancienne.fr", "ancienne")


def test_date_de_depart_posee_au_premier_releve(boite):   # noqa: F811
    uid, serveur, _ = boite
    depart(uid, None)
    serveur.ajouter(mail("rh@acme.fr", "Votre candidature", REFUS))
    assert reperer(uid, serveur)["proposees"] == 0
    with SessionLocal() as db:
        assert db.get(User, uid).externes_depuis is not None


def test_confirmer_cree_la_candidature_rattache_le_mail_et_le_suivi(b):
    uid, serveur, _ = b
    serveur.ajouter(mail("Eiffage via Workday <noreply@myworkday.com>",
                         "Votre candidature pour le poste Alternance - Informaticien regional F/H au sein d'Eiffage", REFUS))
    reperer(uid, serveur)
    (p,) = propositions(uid)
    client = serveur.client
    vue = client.get("/api/externes").json()
    assert [x["id"] for x in vue["propositions"]] == [p.id] and vue["propositions"][0]["justification"]
    r = client.post("/api/externes/confirmer", json={"id": p.id, "entreprise": "Eiffage", "poste": "Informaticien régional",
                                                     "mode_candidature": "stage", "statut": "refus"}).json()
    assert r["ok"] and r["cree"] and r["statut"] == "refus"
    with SessionLocal() as db:
        m = db.scalars(select(EntrepriseMode)).one()
        assert (m.mode, m.mail_envoye, m.mail_destinataires, m.mail_note, m.plateforme, m.poste) == (
            "stage", True, [], externes_db.NOTE_EXTERNE, "Workday", "Informaticien régional")
        rep = db.scalars(select(ReponseMail)).one()
        assert (rep.entreprise_id, rep.mode, rep.message_id) == (m.entreprise_id, "stage", p.message_id)
        (h,) = db.scalars(select(HistoriqueStatut)).all()
        assert (h.ancien, h.nouveau, h.source) == ("envoye", "refus", "manuel")
    client.mode = "stage"
    (ligne,) = client.get("/api/suivi").json()
    assert (ligne["entreprise"], ligne["poste"], ligne["statut"], ligne["contact"]) == (
        "Eiffage", "Informaticien régional", "refus", "Workday")
    assert client.get("/api/externes").json()["propositions"] == []
    assert client.post("/api/externes/confirmer", json={"id": p.id, "entreprise": "X",
                                                        "mode_candidature": "stage"}).status_code == 400


def test_reponse_suivante_meme_plateforme_et_meme_entreprise_rattachee(b):
    uid, serveur, ia = b
    serveur.ajouter(mail("INSERM <noreply@softy.pro>", "INSERM : Votre candidature au poste de Gestionnaire", ACCUSE,
                         quand=IL_Y_A_10J))
    reperer(uid, serveur)
    (p,) = propositions(uid)
    externes_db.confirmer(uid, p.id, entreprise="INSERM", mode="stage")
    # Même plateforme : autre entreprise (pas rattachée), même entreprise (rattachée)
    serveur.ajouter(mail("CNRS <noreply@softy.pro>", "CNRS : point sur le poste", "Bonjour, une question.", quand=IL_Y_A_2J))
    serveur.ajouter(mail("INSERM <noreply@softy.pro>", "INSERM : point sur le poste", REFUS, quand=IL_Y_A_2J))
    r = relever_et_appliquer(uid, journal=lambda *_: None, fabrique=serveur.fabrique, maintenant=MAINTENANT)
    (d,) = r["decisions"]
    assert (d["par"], d["objet"], d["categorie"], d["statut_apres"]) == ("externe", "INSERM : point sur le poste",
                                                                          "refus", "refus")


def test_ignorer_ne_cree_rien_et_ne_repropose_pas(b):
    uid, serveur, _ = b
    serveur.ajouter(mail("rh@acme.fr", "Accuse de reception de votre candidature", ACCUSE))
    reperer(uid, serveur)
    (p,) = propositions(uid)
    assert serveur.client.post("/api/externes/ignorer", json={"id": p.id}).json()["ok"]
    assert serveur.client.post("/api/externes/ignorer", json={"id": p.id}).status_code == 404
    assert reperer(uid, serveur)["proposees"] == 0
    with SessionLocal() as db:
        assert db.scalars(select(Entreprise)).all() == []


def test_libelle_a_rattacher_propose_quelle_que_soit_la_date_puis_retire(b):
    uid, serveur, _ = b
    vieux = MAINTENANT - timedelta(days=200)
    u1 = serveur.ajouter(mail("Paul <paul@delta.fr>", "Re: Candidature alternance DevOps", REFUS, quand=vieux),
                         libelles=[A_RATTACHER])
    u2 = serveur.ajouter(mail(MOI, "Candidature alternance DevOps", "Bonjour, je vous écris...", a="rh@zeta.fr",
                              quand=vieux), libelles=[A_RATTACHER])
    r = reperer(uid, serveur)
    assert (r["proposees"], r["a_rattacher"]) == (2, 2)
    delta, zeta = sorted(propositions(uid), key=lambda p: p.expediteur != "paul@delta.fr")
    assert (delta.origine, delta.statut_propose, delta.entreprise) == ("a_rattacher", "refus", "delta")
    assert (zeta.type_mail, zeta.destinataires, zeta.entreprise, zeta.statut_propose) == (
        "envoye", ["rh@zeta.fr"], "zeta", "envoye")
    eid, _ = entreprise(uid, "Delta", ["paul@delta.fr"], quand=vieux)
    externes_db.confirmer(uid, delta.id, entreprise_id=eid, mode="stage", statut="refus")   # rattacher à l'existante
    externes_db.confirmer(uid, zeta.id, entreprise="Zeta", mode="job")                      # créer : envoi d'archive
    with SessionLocal() as db:
        assert db.scalars(select(ReponseMail.entreprise_id)).all() == [eid]
        (v,) = db.scalars(select(Envoi).where(Envoi.origine == "archive")).all()
        assert (v.mode, v.destinataires, v.message_id) == ("job", ["rh@zeta.fr"], zeta.message_id)
    assert externes.retirer_libelles(uid, fabrique=serveur.fabrique)["retires"] == 2
    libelles = {m["uid"]: m["libelles"] for m in serveur.dossiers[RECEPTION]}
    assert all(A_RATTACHER not in libelles.get(u, []) for u in (u1, u2))
    assert any("STORE" in c for c in serveur.noms()) and not any("EXPUNGE" in c for c in serveur.noms())
    assert externes_db.libelles_a_retirer(uid) == []
    assert all(serveur.drapeaux(u) == set() for u in (u1, u2))


def test_relance_jamais_proposee_pour_une_candidature_externe(b):
    uid, serveur, _ = b
    from boite import relances
    serveur.ajouter(mail("rh@acme.fr", "Votre candidature", ACCUSE, quand=MAINTENANT - timedelta(days=20)))
    reperer(uid, serveur)
    (p,) = propositions(uid)
    externes_db.confirmer(uid, p.id, entreprise="Acme", mode="stage")
    assert relances.eligibles(uid, maintenant=MAINTENANT) == []


def test_j_ai_postule_sur_une_entreprise_avec_lien(boite):   # noqa: F811
    uid, serveur, _ = boite
    from database.entreprises_db import ajouter_entreprises
    ajouter_entreprises(uid, [{"siret": "S1", "nom": "Omega"}], mode="stage")
    with SessionLocal() as db:
        eid = db.scalars(select(Entreprise.id)).one()
    client = serveur.client
    client.mode = "stage"
    assert client.post("/api/spontanees/postule", json={"id": eid, "lien": "javascript:alert(1)"}).status_code == 400
    r = client.post("/api/spontanees/postule", json={"id": eid, "date": "2026-12-01", "lien": "https://omega.fr/jobs/1"})
    assert r.json() == {"ok": True, "date": "2026-12-01"}
    assert client.post("/api/spontanees/postule", json={"id": eid}).status_code == 404      # déjà envoyée
    with SessionLocal() as db:
        m = db.scalars(select(EntrepriseMode)).one()
        assert (m.mail_envoye, m.mail_destinataires, m.mail_note, m.lien_candidature, m.statut_suivi) == (
            True, [], externes_db.NOTE_SITE, "https://omega.fr/jobs/1", "envoye")


def test_j_ai_postule_sur_une_offre_avec_lien(boite):   # noqa: F811
    uid, serveur, _ = boite
    from database.candidatures_db import ajouter_candidature, lire_candidature
    ajouter_candidature(uid, {"id": "O1", "titre": "Dev", "entreprise": "Acme", "lien": "https://ft.fr/o1",
                              "statut": "nouveau"}, mode="stage")
    client = serveur.client
    client.mode = "stage"
    assert client.post("/api/offre/postuler", json={"id": "O1", "lien": "ftp://x"}).status_code == 400
    assert client.post("/api/offre/postuler", json={"id": "O1", "lien": "https://acme.fr/candidature/7"}).json()["ok"]
    assert lire_candidature(uid, "O1", mode="stage")["lien_candidature"] == "https://acme.fr/candidature/7"
    assert client.post("/api/offre/postuler", json={"id": "O1", "annuler": True}).json()["ok"]
    assert lire_candidature(uid, "O1", mode="stage")["lien_candidature"] == ""


def test_date_de_depart_reglable(boite):   # noqa: F811
    uid, serveur, _ = boite
    client = serveur.client
    assert client.post("/api/externes/depuis", json={"date": "2999-01-01"}).status_code == 400
    assert client.post("/api/externes/depuis", json={"date": "2026-11-01"}).json()["depuis"] == "2026-11-01"
    assert client.get("/api/externes").json()["depuis"] == "2026-11-01"


def test_mesure_lecture_seule(b):
    uid, serveur, _ = b
    from scripts import mesurer_confirmations
    serveur.ajouter(mail("rh@acme.fr", "Votre candidature", REFUS, quand=MAINTENANT - timedelta(days=200)))
    serveur.ajouter(mail("x@recruitmail.com", "Confirmez votre adresse e-mail", "Cliquez"))
    avant = {u: serveur.drapeaux(u) for u in serveur.uids()}
    m = mesurer_confirmations.mesurer(uid, 365, fabrique=serveur.fabrique)
    assert m["drapeaux_inchanges"] and {u: serveur.drapeaux(u) for u in serveur.uids()} == avant
    (p,) = [l for l in m["lignes"] if l["statut"] == "propose"]
    assert (p["entreprise"], p["statut_propose"]) == ("acme", "refus")
    assert propositions(uid) == []                                           # rien d'écrit


def test_mail_d_essai_libelle_a_rattacher_jamais_propose(b):
    """D278 : un mail d'essai de l'application, même libellé « À rattacher », n'est pas proposé."""
    uid, serveur, _ = b
    serveur.ajouter(mail(MOI, "[TEST → rh@zeta.fr] Candidature", "Essai.", a=MOI,
                         entetes={"X-Chasseur-Essai": "1"}), libelles=[A_RATTACHER])
    serveur.ajouter(mail(MOI, "Candidature alternance", "Bonjour, je vous écris...", a="rh@zeta.fr"),
                    libelles=[A_RATTACHER])
    assert reperer(uid, serveur)["proposees"] == 1
    (p,) = propositions(uid)
    assert p.destinataires == ["rh@zeta.fr"]
