"""Suivi des réponses (D235 à D240) : dates en UTC, actions tirées des
réponses, adresse non destinée, relances, statistiques, activation.
Faux serveur IMAP, fausse IA, base de test ; aucun accès réseau."""

import json
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from boite import actions, lancement, relances
from database import boite_db
from database.connexion import SessionLocal
from database.models import Entreprise, EntrepriseMode, Envoi, EtatAdresse, HistoriqueStatut, Relance, ReponseMail
from shared import config
from shared.jours_ouvres import ecoules, paques
from tests.test_boite import IL_Y_A_2J, MAINTENANT, MOI, bounce, entreprise, faire, mail, statut
from tests.test_boite import boite  # noqa: F401  (fixture)

IL_Y_A_20J = MAINTENANT - timedelta(days=20)
REQUISITIONS = "Ce service traite uniquement les réquisitions judiciaires des opérateurs."


class IASuivi:
    """Fausse IA : tri, adresse non destinée, brouillons ; note les consignes."""

    def __init__(self, faux):
        self.recus = []
        faux.panne = self

    def __call__(self, corps):
        from tests.conftest import reponse_chat
        texte = corps["messages"][-1]["content"]
        self.recus.append(texte)
        if "Classe-la" in texte:
            if "réquisitions" in texte:
                return reponse_chat(json.dumps({"categorie": "autre", "phrase": REQUISITIONS}))
            if "ne donnerons pas suite" in texte:
                return reponse_chat(json.dumps({"categorie": "refus", "phrase": "nous ne donnerons pas suite"}))
            if "recrutement@" in texte:
                return reponse_chat(json.dumps({"categorie": "redirection", "phrase": "Merci d'écrire à recrutement@gamma.fr"}))
            if "convenir d'un entretien" in texte:   # « entretien » seul figure dans la consigne même
                return reponse_chat(json.dumps({"categorie": "positive", "phrase": "Pouvons-nous convenir d'un entretien jeudi ?"}))
            if "inventée" in texte:
                return reponse_chat(json.dumps({"categorie": "positive", "phrase": "Une phrase absente du mail reçu"}))
            return reponse_chat(json.dumps({"categorie": "autre", "phrase": "Merci pour votre message"}))
        if "n'est PAS faite pour recevoir" in texte:
            if "réquisitions" in texte:
                return reponse_chat(json.dumps({"non_destinee": True, "phrase": REQUISITIONS}))
            if "INVENTE" in texte:
                return reponse_chat(json.dumps({"non_destinee": True, "phrase": "Une phrase absente du mail entier"}))
            return reponse_chat(json.dumps({"non_destinee": False, "phrase": ""}))
        if "Écris la réponse" in texte:
            return reponse_chat(json.dumps({"texte": "Bonjour,\n\nMerci, avec plaisir.\n\nCordialement,\nAlice Martin"}))
        return None


@pytest.fixture
def suivi(boite, ia):  # noqa: F811
    uid, serveur, _ = boite
    return uid, serveur, IASuivi(ia)


def _reponses(uid):
    with SessionLocal() as db:
        return db.scalars(select(ReponseMail).where(ReponseMail.user_id == uid).order_by(ReponseMail.id)).all()


def _etat(uid, adresse):
    with SessionLocal() as db:
        e = db.scalars(select(EtatAdresse).where(EtatAdresse.user_id == uid, EtatAdresse.email == adresse)).first()
        return e.etat if e else None


def _validation(eid):
    with SessionLocal() as db:
        return (db.get(Entreprise, eid).extra or {}).get("validation_emails") or {}


# ─── D235 : dates de réception en UTC ─────────────────────────────────────────
def test_date_de_reception_stockee_en_utc(suivi):
    uid, serveur, _ = suivi
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"])
    heure_paris = datetime(2026, 11, 30, 10, 0, tzinfo=timezone(timedelta(hours=1)))
    serveur.ajouter(mail("rh@gamma.fr", "Re", "Bonjour, nous ne donnerons pas suite.", repond_a=ids["stage"],
                         quand=heure_paris))
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    (r,) = _reponses(uid)
    with SessionLocal() as db:   # valeur brute en base : 09:00 UTC, pas 10:00
        brut = db.execute(select(ReponseMail.recu_le)).scalar_one()
    assert brut.replace(tzinfo=None) == datetime(2026, 11, 30, 9, 0)
    assert boite_db.lire_reponses(uid)[0]["recu_le"] == "2026-11-30T10:00:00+01:00"   # ISO, heure de Paris (D282)


def test_verdict_de_reprise_des_dates():
    from scripts.reprendre_reponses import verdict_date
    d = datetime(2026, 11, 30, 10, 0, tzinfo=timezone(timedelta(hours=1)))
    assert verdict_date("2026-11-30 10:00:00.000000", d) == {"etat": "a_corriger", "apres": "2026-11-30 09:00:00"}
    assert verdict_date("2026-11-30 09:00:00.000000", d)["etat"] == "juste"
    assert verdict_date("2026-11-30 07:00:00", d)["etat"] == "incoherente"
    assert verdict_date("2026-11-30 07:00:00", None)["etat"] == "sans_date"


def test_reprise_corrige_les_dates_et_ne_touche_pas_une_date_changee_depuis(suivi):
    from scripts.reprendre_reponses import appliquer_plan
    uid, serveur, _ = suivi
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"])
    eid2, ids2 = entreprise(uid, "Beta", ["rh@beta.fr"])
    serveur.ajouter(mail("rh@gamma.fr", "Re", "nous ne donnerons pas suite", repond_a=ids["stage"]))
    serveur.ajouter(mail("rh@beta.fr", "Re", "nous ne donnerons pas suite", repond_a=ids2["stage"]))
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    r1, r2 = _reponses(uid)
    plan = {"dates": [{"id": r1.id, "avant": r1.recu_le.isoformat(sep=" "), "apres": "2026-11-30 09:00:00"},
                      {"id": r2.id, "avant": "2001-01-01 00:00:00", "apres": "2026-11-30 09:00:00"}],
            "actions": [], "non_destinees": []}
    bilan = appliquer_plan(uid, plan)
    assert (bilan["dates"], bilan["dates_changees_depuis"]) == (1, 1)
    n1, n2 = _reponses(uid)
    assert n1.recu_le.replace(tzinfo=None) == datetime(2026, 11, 30, 9, 0) and n2.recu_le == r2.recu_le


def test_relecture_mboxrd_aux_octets_exacts(tmp_path):
    from boite import sauvegarde
    from scripts.nettoyer_boite_alternance import ecrire_mboxrd
    mails = [b"Message-ID: <a@x>\r\n\r\nFrom here\r\n>From there\r\nfin", b"Message-ID: <b@x>\n\nLF\n"]
    chemin = tmp_path / "s.mbox"
    with open(chemin, "wb") as f:
        for m in mails:
            ecrire_mboxrd(f, m)
    assert list(sauvegarde.messages(chemin)) == mails
    assert sauvegarde.par_message_id([chemin], {"<b@x>"}) == {"<b@x>": mails[1]}


# ─── D236 : actions tirées des réponses ───────────────────────────────────────
def test_extraction_des_liens_et_adresses_de_recrutement():
    texte = ("Postulez sur https://infomil.gestmax.fr/search ou https://grnh.se/caf001603us. "
             "Voir aussi www.devoteam.com/join-us/ et https://jobs.acme.fr/?utm_source=mail&id=3.\n"
             "Notre blog https://acme.fr/blog/job-dating-2026 et https://www.linkedin.com/company/acme, "
             "désinscription https://acme.fr/careers/unsubscribe.\n"
             "Écrivez à recrutement@mc2i.fr (pas à noreply-jobs@mc2i.fr ni contact@mc2i.fr) ; "
             "moi@gmail.com ; rh@deja.fr ; https://track.fr/?to=jobs@acme.fr")
    a = actions.extraire(texte, deja_visees=["rh@deja.fr"], mon_adresse=MOI)
    assert [(x["type"], x["valeur"]) for x in a] == [
        ("lien", "https://infomil.gestmax.fr/search"), ("lien", "https://grnh.se/caf001603us"),
        ("lien", "https://www.devoteam.com/join-us/"), ("lien", "https://jobs.acme.fr/?id=3"),
        ("adresse", "recrutement@mc2i.fr")]
    assert all(x["faite"] is False for x in a)


def test_site_carrieres_cite_sans_lien():
    a = actions.extraire("Please apply through our careers page.", site="www.colt.net")
    assert a == [{"type": "site", "valeur": "https://www.colt.net", "faite": False}]
    assert actions.extraire("Merci, bonne journée.", site="colt.net") == []


def test_reponse_automatique_adresse_donnee_devient_la_prochaine_visee_sans_envoi(suivi, smtp_simule):
    uid, serveur, ia = suivi
    eid, ids = entreprise(uid, "Mc2i", ["contact@mc2i.fr"])
    serveur.ajouter(mail("contact@mc2i.fr", "Réponse automatique", "Merci. Pour postuler : recrutement@mc2i.fr "
                         "et https://www.mc2i.fr/carrieres", repond_a=ids["stage"],
                         entetes={"Auto-Submitted": "auto-replied"}))
    r = faire(uid, serveur)
    (d,) = r["decisions"]
    assert d["type"] == "automatique" and ia.recus == []   # automatique : jamais d'IA
    assert [(a["type"], a["valeur"]) for a in d["actions"]] == [("lien", "https://www.mc2i.fr/carrieres"),
                                                                ("adresse", "recrutement@mc2i.fr")]
    envoyes = len(smtp_simule.messages)
    assert boite_db.appliquer(uid, r["decisions"])["adresses_donnees"] == 1
    assert len(smtp_simule.messages) == envoyes                  # rien n'est envoyé
    assert statut(uid, eid) == "envoye"
    from database.entreprises_db import lire_entreprises
    from spontanees.envoi import choix_destinataire
    e = next(x for x in lire_entreprises(uid, mode="stage") if x["_id"] == eid)
    choix = choix_destinataire(e)
    assert (choix["adresse"], choix["rang"]) == ("recrutement@mc2i.fr", "donnee")


def test_actions_dans_l_onglet_reponses_et_cochees(suivi):
    uid, serveur, _ = suivi
    eid, ids = entreprise(uid, "Delta", ["contact@delta.fr"])
    serveur.ajouter(mail("contact@delta.fr", "Re", "Merci de postuler sur https://jobs.delta.fr",
                         repond_a=ids["stage"], entetes={"Auto-Submitted": "auto-replied"}))
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    client = serveur.client
    client.mode = "stage"
    (rep,) = client.get("/api/reponses", params={"categorie": "actions"}).json()["reponses"]
    # D280 : une seule action, d'un seul type, ouverte ; les liens relevés sont gardés
    assert (rep["action"]["type"], rep["action"]["valeur"], rep["action"]["etat"]) == (
        "postuler", "https://jobs.delta.fr", "ouverte")
    assert rep["actions"][0]["extraites"] == [{"type": "lien", "valeur": "https://jobs.delta.fr", "faite": False}]
    # Liste « À faire » : la candidature de l'action, pour ouvrir son détail (D282)
    (a,) = client.get("/api/actions").json()["actions"]
    assert (a["entreprise_id"], a["entreprise"], a["valeur"]) == (eid, "Delta", "https://jobs.delta.fr")
    assert a["recu_le"].startswith("20") and "T" in a["recu_le"] and a["candidats"] == []
    # Plus de case « fait » (D282) : l'action se ferme dans Gmail, jamais par un clic ici
    assert client.post("/api/reponses/action", json={"id": rep["id"], "index": 0, "faite": True}).status_code in (404, 405)
    assert not hasattr(boite_db, "marquer_action")


# ─── D237 : adresse non destinée ──────────────────────────────────────────────
def test_adresse_non_destinee_invalidee_et_jamais_confirmee(suivi):
    uid, serveur, _ = suivi
    eid, ids = entreprise(uid, "La Poste", ["dsa@poste.fr"])
    serveur.ajouter(mail("agent@poste.fr", "Re", f"Bonjour, {REQUISITIONS} Cordialement", repond_a=ids["stage"]))
    (d,) = faire(uid, serveur)["decisions"]
    assert d["categorie"] == "autre" and d["non_destinee"] == REQUISITIONS
    assert (d["adresse"], d["invalider"], d["adresse_confirmee"]) == ("dsa@poste.fr", True, "")
    bilan = boite_db.appliquer(uid, [d])
    assert (bilan["invalidees"], bilan["confirmees"]) == (1, 0)
    assert _etat(uid, "dsa@poste.fr") == "invalide"
    from database.boite_db import adresses_invalides
    assert "dsa@poste.fr" in adresses_invalides(uid)   # l'envoi ne la vise plus (D229)
    rep = boite_db.lire_reponses(uid)[0]
    assert rep["annulable"]
    assert boite_db.annuler(uid, rep["id"])["ok"] and _etat(uid, "dsa@poste.fr") is None


def test_phrase_absente_rien_n_est_invalide(suivi):
    uid, serveur, _ = suivi
    eid, ids = entreprise(uid, "Omega", ["info@omega.fr"])
    serveur.ajouter(mail("info@omega.fr", "Re", "Bonjour, INVENTE. Merci pour votre message.", repond_a=ids["stage"]))
    (d,) = faire(uid, serveur)["decisions"]
    assert not d["non_destinee"] and not d["invalider"]


def test_reponse_humaine_confirme_l_adresse_mais_pas_autre(suivi):
    uid, serveur, _ = suivi
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"])
    eid2, ids2 = entreprise(uid, "Beta", ["info@beta.fr"])
    serveur.ajouter(mail("rh@gamma.fr", "Re", "Bonjour, nous ne donnerons pas suite.", repond_a=ids["stage"]))
    serveur.ajouter(mail("info@beta.fr", "Re", "Bonjour. Merci pour votre message.", repond_a=ids2["stage"]))
    assert boite_db.appliquer(uid, faire(uid, serveur)["decisions"])["confirmees"] == 1
    assert _etat(uid, "rh@gamma.fr") == "valide_confirmee" and _validation(eid) == {"rh@gamma.fr": "confirmee"}
    assert _etat(uid, "info@beta.fr") is None


def test_reprise_retire_la_confirmation_de_l_archive(suivi):
    from scripts.reprendre_reponses import appliquer_plan
    uid, serveur, _ = suivi
    eid, ids = entreprise(uid, "La Poste", ["dsa@poste.fr", "contact@poste.fr"])
    serveur.ajouter(mail("agent@poste.fr", "Re", "Bonjour, nous ne donnerons pas suite.", repond_a=ids["stage"]))
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    (r,) = _reponses(uid)
    with SessionLocal() as db:   # confirmée à tort, comme par l'archive (D232)
        db.add(EtatAdresse(user_id=uid, email="dsa@poste.fr", etat="valide_confirmee", reponse_id=r.id,
                           note_le=MAINTENANT))
        e = db.get(Entreprise, eid)
        e.extra = {**(e.extra or {}), "validation_emails": {"dsa@poste.fr": "confirmee"}}
        db.commit()
    bilan = appliquer_plan(uid, {"dates": [], "actions": [], "non_destinees": [
        {"id": r.id, "entreprise_id": eid, "adresse": "dsa@poste.fr", "etat_avant": "valide_confirmee"}]})
    assert (bilan["invalidees"], bilan["confirmations_retirees"]) == (1, 1)
    assert _etat(uid, "dsa@poste.fr") == "invalide" and "dsa@poste.fr" not in _validation(eid)


def test_adresse_visee_citee_ou_indeterminable():
    from boite.rattachement import adresse_visee
    assert adresse_visee("x@acme.fr", ["rh@acme.fr", "dsa@acme.fr"], "Votre mail à dsa@acme.fr") == "dsa@acme.fr"
    assert adresse_visee("x@acme.fr", ["rh@acme.fr", "dsa@acme.fr"], "rh@acme.fr et dsa@acme.fr") is None
    assert adresse_visee("rh@acme.fr", ["rh@acme.fr", "dsa@acme.fr"], "") == "rh@acme.fr"


# ─── D238 : relances ──────────────────────────────────────────────────────────
def _relances(uid):
    """Relances notées en base, les plus récentes d'abord (l'ancienne lecture du suivi, retirée en D282)."""
    with SessionLocal() as db:
        return [{"id": r.id, "etat": r.etat, "brouillon": r.brouillon, "brouillon_note": r.brouillon_note,
                 "objet": r.objet} for r in db.query(Relance).filter_by(user_id=uid).order_by(Relance.propose_le.desc())]


def test_jours_ouvres():
    assert paques(2026) == date(2026, 4, 5) and paques(2027) == date(2027, 3, 28)
    assert ecoules(date(2026, 11, 25), date(2026, 12, 9)) == 10
    assert ecoules(date(2026, 12, 24), date(2027, 1, 4)) == 5   # 25/12 et 1/1 fériés, week-ends


def test_relance_proposee_apres_dix_jours_ouvres_avec_le_texte_fixe(suivi):
    uid, _, _ = suivi
    eid, _ = entreprise(uid, "Gamma", ["rh@gamma.fr"], quand=IL_Y_A_20J)
    entreprise(uid, "Recente", ["rh@recente.fr"], quand=IL_Y_A_2J)
    (n,) = relances.proposer(uid)
    assert (n["entreprise_id"], n["destinataire"]) == (eid, "rh@gamma.fr")
    (r,) = _relances(uid)
    assert r["etat"] == "proposee" and r["brouillon"].startswith("Bonjour,") and "Alice Martin" in r["brouillon"]
    assert "Je me permets de revenir vers vous" in r["brouillon"] and r["brouillon_note"] == ""   # texte fixe (D285)
    assert "Gamma" not in r["brouillon"] and "Gamma" not in r["objet"]     # jamais le nom de l'entreprise
    assert r["objet"].startswith("Re: ") or r["objet"].startswith("Relance")
    assert relances.proposer(uid) == []        # une seule par entreprise


def test_relance_sans_ia(suivi):
    """D285 : plus de rédaction par l'IA, aucun appel pour une relance."""
    uid, _, ia = suivi
    entreprise(uid, "Gamma", ["rh@gamma.fr"], quand=IL_Y_A_20J)
    avant = len(ia.recus)
    relances.proposer(uid)
    assert len(ia.recus) == avant and _relances(uid)[0]["brouillon"]


@pytest.mark.parametrize("cas", ["refus", "redirection", "bounce", "humaine", "statut", "historique", "invalide"])
def test_pas_de_relance(suivi, cas):
    uid, serveur, _ = suivi
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"], quand=IL_Y_A_20J)
    corps = {"refus": "nous ne donnerons pas suite", "redirection": "Merci d'écrire à recrutement@gamma.fr",
             "humaine": "Bonjour. Merci pour votre message."}
    if cas in corps:
        serveur.ajouter(mail("rh@gamma.fr", "Re", corps[cas], repond_a=ids["stage"], quand=IL_Y_A_2J))
        boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    elif cas == "bounce":
        serveur.ajouter(bounce("rh@gamma.fr", "4.2.2", ids["stage"]))   # même temporaire : pas de relance
        boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    with SessionLocal() as db:
        m = db.scalars(select(EntrepriseMode).where(EntrepriseMode.entreprise_id == eid)).one()
        if cas == "statut":
            m.statut_suivi = "entretien"
        if cas == "historique":
            m.historique = True
        if cas == "invalide":
            db.add(EtatAdresse(user_id=uid, email="rh@gamma.fr", etat="invalide", note_le=MAINTENANT))
        db.commit()
    assert relances.eligibles(uid) == []


def test_une_relance_par_entreprise_tous_modes(suivi):
    uid, _, _ = suivi
    entreprise(uid, "Gamma", ["rh@gamma.fr"], modes=("stage", "job"), quand=IL_Y_A_20J)
    assert len(relances.proposer(uid)) == 1
    with SessionLocal() as db:
        assert db.query(Relance).count() == 1


def test_relance_envoyee_seulement_sur_clic_dans_le_fil(suivi, smtp_simule):
    uid, serveur, _ = suivi
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"], quand=IL_Y_A_20J)
    avant = len(smtp_simule.messages)
    lancement.relever_et_appliquer(uid, fabrique=serveur.fabrique, journal=lambda *_: None)
    assert len(smtp_simule.messages) == avant               # le relevé propose, n'envoie jamais
    (r,) = _relances(uid)
    res = relances.envoyer(uid, r["id"], "Bonjour,\nma relance.\nAlice Martin")   # par l'envoi programmé (D280)
    assert "rh@gamma.fr" in res["message"]
    (_, _, vers, msg) = smtp_simule.messages[-1]
    assert vers == ["rh@gamma.fr"] and msg["In-Reply-To"] == ids["stage"] and "ma relance" in msg.get_content()
    assert statut(uid, eid) == "relancee"
    with SessionLocal() as db:
        assert db.scalars(select(Envoi.origine).where(Envoi.message_id == msg["Message-ID"])).one() == "relance"
        assert db.scalars(select(HistoriqueStatut.source)).all()[-1] == "relance"
    from shared.erreurs import ErreurUtilisateur
    with pytest.raises(ErreurUtilisateur):
        relances.envoyer(uid, r["id"], "x")                  # déjà envoyée : jamais deux
    assert len(smtp_simule.messages) == avant + 1


def _cv(uid, nom="CV Alice Martin", mode="stage"):
    from database.profil_db import ajouter_piece_jointe
    from shared import config
    dossier = config.UPLOADS_DIR / f"user_{uid}"
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / f"{nom}.pdf").write_bytes(b"%PDF-1.4 cv")
    ajouter_piece_jointe(uid, nom, f"user_{uid}/{nom}.pdf", mode=mode)


def test_relance_avec_le_cv_du_mode_dans_le_fil(suivi, smtp_simule):
    """D288 : le CV du profil du mode est joint (pas la lettre de
    recommandation), et la relance part dans la conversation d'origine."""
    uid, _, _ = suivi
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"], quand=IL_Y_A_20J)
    _cv(uid, "Lettre de recommandation")
    _cv(uid)
    _cv(uid, "CV job", mode="job")
    (n,) = relances.proposer(uid)
    with SessionLocal() as db:
        texte = db.get(Relance, n["id"]).brouillon
    assert "CV en pièce jointe" in texte
    relances.envoyer(uid, n["id"], texte)
    (_, _, vers, msg) = smtp_simule.messages[-1]
    pieces = [(p.get_filename(), p.get_content()) for p in msg.iter_attachments()]
    assert pieces == [("CV_Alice_Martin.pdf", b"%PDF-1.4 cv")]
    assert msg["In-Reply-To"] == msg["References"] == ids["stage"]


def test_relance_qui_annonce_le_cv_sans_cv_ne_part_pas(suivi, smtp_simule):
    uid, _, _ = suivi
    entreprise(uid, "Gamma", ["rh@gamma.fr"], quand=IL_Y_A_20J)
    (n,) = relances.proposer(uid)
    with SessionLocal() as db:
        texte = db.get(Relance, n["id"]).brouillon
    avant = len(smtp_simule.messages)
    from shared.erreurs import ErreurUtilisateur
    with pytest.raises(ErreurUtilisateur, match="aucun CV"):
        relances.envoyer(uid, n["id"], texte)
    assert len(smtp_simule.messages) == avant
    assert _relances(uid)[0]["etat"] == "proposee"


def test_relance_annulee_si_reponse_recue_entre_temps(suivi, smtp_simule):
    uid, serveur, _ = suivi
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"], quand=IL_Y_A_20J)
    (n,) = relances.proposer(uid)
    serveur.ajouter(mail("rh@gamma.fr", "Re", "nous ne donnerons pas suite", repond_a=ids["stage"]))
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    avant = len(smtp_simule.messages)
    from shared.erreurs import ErreurUtilisateur
    with pytest.raises(ErreurUtilisateur, match="statut|refus"):
        relances.envoyer(uid, n["id"], "Bonjour")
    assert len(smtp_simule.messages) == avant


def test_relance_en_mode_test_vers_moi_et_rien_n_est_note(suivi, smtp_simule):
    from database import compte_envoi_db
    uid, _, _ = suivi
    eid, _ = entreprise(uid, "Gamma", ["rh@gamma.fr"], quand=IL_Y_A_20J)
    (n,) = relances.proposer(uid)
    compte_envoi_db.definir_mode_test(uid, True)
    r = relances.envoyer(uid, n["id"], "Bonjour, relance.")
    (_, _, vers, msg) = smtp_simule.messages[-1]
    assert vers == [MOI] and msg["Subject"].startswith("[TEST → rh@gamma.fr]") and "rien n'est noté" in r["message"]
    assert statut(uid, eid) == "envoye" and _relances(uid)[0]["etat"] == "proposee"


def test_plus_de_relance_depuis_le_suivi(suivi):
    """D282 : la relance se valide dans la liste de l'envoi programmé ; ne
    pas la cocher suffit. Plus de lecture, d'édition, d'écart ni d'envoi ici."""
    uid, serveur, _ = suivi
    entreprise(uid, "Gamma", ["rh@gamma.fr"], quand=IL_Y_A_20J)
    (n,) = relances.proposer(uid)
    client = serveur.client
    client.mode = "stage"
    assert client.get("/api/relances").status_code == 404
    for route in ("/api/relances/brouillon", "/api/relances/ignorer", "/api/relances/envoyer"):
        assert client.post(route, json={"id": n["id"], "texte": "x"}).status_code in (404, 405), route
    assert _relances(uid)[0]["etat"] == "proposee"
    assert not any(hasattr(relances, f) for f in ("lire", "modifier", "ignorer"))


def test_a_relancer_affiche_apres_les_jours_ouvres(suivi, monkeypatch):
    from database.entreprises_db import lire_entreprises_envoyees
    uid, _, _ = suivi
    entreprise(uid, "Gamma", ["rh@gamma.fr"], quand=IL_Y_A_20J)
    entreprise(uid, "Beta", ["rh@beta.fr"], quand=MAINTENANT - timedelta(days=8))
    statuts = {e["nom"]: e["statut_suivi"] for e in lire_entreprises_envoyees(uid, "stage")}
    assert statuts == {"Gamma": "a_relancer", "Beta": "envoye"}   # 8 jours calendaires < 10 jours ouvrés
    monkeypatch.setattr(config, "RELANCE_JOURS", 3)
    assert {e["statut_suivi"] for e in lire_entreprises_envoyees(uid, "stage")} == {"a_relancer"}


# ─── D239 : statistiques ──────────────────────────────────────────────────────
def test_statistiques_par_mode_total_et_periode(suivi):
    from database.statistiques_db import statistiques, texte
    uid, serveur, _ = suivi
    _, a = entreprise(uid, "A", ["rh@a.fr"])
    _, b = entreprise(uid, "B", ["rh@b.fr"])
    _, c = entreprise(uid, "C", ["rh@c.fr"])
    entreprise(uid, "D", ["rh@d.fr"])
    entreprise(uid, "J", ["rh@j.fr"], modes=("job",))
    serveur.ajouter(mail("rh@a.fr", "Re", "nous ne donnerons pas suite", repond_a=a["stage"]))
    serveur.ajouter(bounce("rh@b.fr", "5.1.1", b["stage"]))
    serveur.ajouter(mail("rh@c.fr", "Absence", "Absente", repond_a=c["stage"], entetes={"Auto-Submitted": "auto-replied"}))
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    s = statistiques(uid)
    st = s["modes"]["stage"]
    assert (st["contactees"], st["bounces"], st["automatiques"], st["humaines"], st["refus"]) == (4, 1, 1, 1, 1)
    assert st["taux_reponse"] == 33.3 and s["modes"]["job"]["contactees"] == 1 and s["total"]["contactees"] == 5
    assert s["total"]["taux_reponse"] == 25.0
    demain = (MAINTENANT + timedelta(days=1)).date()
    assert statistiques(uid, debut=demain)["total"]["contactees"] == 0
    t = texte(s, ["stage"])
    assert t.startswith("📊 Statistiques du ") and "stage : " in t and "job : " not in t and "Total : " in t
    client = serveur.client
    client.mode = "stage"
    assert client.get("/api/statistiques").json()["total"]["contactees"] == 5
    assert client.get("/api/statistiques", params={"depuis": "2026-13-45"}).status_code == 400


# ─── D240 : activation ────────────────────────────────────────────────────────
def a_faire(uid) -> dict:
    """{entreprise : (catégorie, actions)} des réponses qui demandent une action
    (boite/a_traiter, D242 : export du suivi et « À traiter »)."""
    from boite.a_traiter import categorie_et_actions, demande_action
    from database.models import Entreprise
    with SessionLocal() as db:
        noms = {e.id: e.nom_commercial for e in db.query(Entreprise)}
        return {noms.get(r.entreprise_id, "?"): categorie_et_actions(r)
                for r in db.query(ReponseMail).filter_by(user_id=uid) if demande_action(r)}


def test_releve_complet_actions_et_relance_une_fois(suivi):
    uid, serveur, _ = suivi
    _, a = entreprise(uid, "Delta", ["jobs@delta.fr"])
    _, b = entreprise(uid, "Mc2i", ["contact@mc2i.fr"])
    entreprise(uid, "Vieille", ["rh@vieille.fr"], quand=IL_Y_A_20J)
    serveur.ajouter(mail("jobs@delta.fr", "Re", "Secret. Pouvons-nous convenir d'un entretien jeudi ?", repond_a=a["stage"]))
    serveur.ajouter(mail("contact@mc2i.fr", "Auto", "Écrivez à recrutement@mc2i.fr", repond_a=b["stage"],
                         entetes={"Auto-Submitted": "auto-replied"}))
    r = lancement.relever_et_appliquer(uid, fabrique=serveur.fabrique, journal=lambda *_: None)
    # Sauvegarde de la base faite (du nouveau), dans le DATA_DIR du test, jamais dans data/ (D241)
    assert r["sauvegarde"].exists() and r["sauvegarde"].is_relative_to(config.DATA_DIR)
    assert not r["sauvegarde"].is_relative_to(config.BASE_DIR / "data")
    faire = a_faire(uid)
    assert faire["Delta"] == ("positive ou entretien", ["Répondre : brouillon prêt dans Gmail"])
    assert faire["Mc2i"] == ("réponse automatique", ["Écrire à une autre adresse : recrutement@mc2i.fr"])
    assert len(r["relances"]) == 1
    r2 = lancement.relever_et_appliquer(uid, fabrique=serveur.fabrique, journal=lambda *_: None)
    assert r2["decisions"] == [] and r2["relances"] == []    # rien de neuf : ni réponse, ni relance déjà proposée


def test_script_boite_lecture_seule_montre_les_relances(suivi, capsys):
    from scripts import boite as script
    uid, serveur, _ = suivi
    entreprise(uid, "Gamma", ["rh@gamma.fr"], quand=IL_Y_A_20J)
    assert script.main(["--utilisateur", str(uid)], fabrique=serveur.fabrique) == 0
    sortie = capsys.readouterr().out
    assert "1 relance(s) qui seraient proposées" in sortie and "Gamma [stage] → rh@gamma.fr" in sortie
    assert _relances(uid) == []    # lecture seule : rien d'écrit


def test_campagne_releve_au_debut_sans_jamais_bloquer(monkeypatch, utilisateur):
    from spontanees import campagne as C
    _, uid = utilisateur("c@test.fr")
    c = C.Campagne(uid, ["stage"], C.Reglages(cible=1))
    journal = []
    monkeypatch.setattr(c, "log", journal.append)
    appels = []
    monkeypatch.setattr(lancement, "au_debut_de_campagne", lambda u, j: appels.append(u) or "Boîte : 0 nouveau")
    c._relever_boite()
    assert appels == [uid] and journal[-1] == "Boîte : 0 nouveau"

    def panne(*_a):
        raise RuntimeError("imap")
    monkeypatch.setattr(lancement, "au_debut_de_campagne", panne)
    c._relever_boite()
    assert "relevé impossible (RuntimeError)" in journal[-1]


def test_campagne_releve_sans_reseau_continue(utilisateur):
    _, uid = utilisateur("d@test.fr")
    ligne = lancement.au_debut_de_campagne(uid, lambda *_: None)
    assert "relevé impossible" in ligne


def test_message_de_fin_avec_les_statistiques(monkeypatch, utilisateur):
    from spontanees import campagne as C
    _, uid = utilisateur("e@test.fr")
    c = C.Campagne(uid, ["stage"], C.Reglages(cible=1))
    textes = []
    monkeypatch.setattr(c, "notifier", textes.append)
    c._fin()
    assert textes[-1].startswith("🏁 Campagne terminée.") and "📊 Statistiques du" in textes[-1]


# ─── Reprise de bout en bout (plan en lecture seule, puis écriture) ───────────
def test_reprise_plan_depuis_la_boite_puis_la_sauvegarde(suivi, tmp_path):
    import hashlib

    from boite.lancement import chemin_sqlite
    from scripts.nettoyer_boite_alternance import ecrire_mboxrd
    from scripts.reprendre_reponses import appliquer_plan, construire_plan
    from shared.compte_envoi import _compte_complet
    uid, serveur, _ = suivi
    eid, ids = entreprise(uid, "Mc2i", ["contact@mc2i.fr"])
    paris = datetime(2026, 11, 30, 10, 0, tzinfo=timezone(timedelta(hours=1)))
    brut = mail("contact@mc2i.fr", "Auto", "Écrivez à recrutement@mc2i.fr", repond_a=ids["stage"], quand=paris,
                entetes={"Auto-Submitted": "auto-replied"})
    u = serveur.ajouter(brut)
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    with SessionLocal() as db:   # comme avant D235 : heure de l'expéditeur, actions pas encore relevées
        r = db.scalars(select(ReponseMail)).one()
        r.recu_le, r.actions = datetime(2026, 11, 30, 10, 0), []
        db.commit()
    with SessionLocal() as db:
        e = db.get(Entreprise, eid)
        e.extra, e.emails_trouves = {}, ["contact@mc2i.fr"]
        db.commit()
    plan = construire_plan(chemin_sqlite(), uid, _compte_complet(uid), [], serveur.fabrique)
    assert plan["sources"]["boite"] == 1 and plan["seen_changes"] == 0 and serveur.drapeaux(u) == set()
    assert set(plan["commandes"]) <= {"CAPABILITY", "LOGIN", "LIST", "EXAMINE", "SEARCH", "FETCH", "LOGOUT"}
    assert plan["dates_resume"]["a_corriger"] == 1 and plan["dates"][0]["apres"] == "2026-11-30 09:00:00"
    assert plan["actions"][0]["actions"] == [{"type": "adresse", "valeur": "recrutement@mc2i.fr", "faite": False}]

    # Même chose depuis la sauvegarde du nettoyage (le mail n'est plus dans la boîte), SHA-256 vérifié
    mbox = tmp_path / "boite_alternance_x.mbox"
    with open(mbox, "wb") as f:
        ecrire_mboxrd(f, brut)
    (r,) = _reponses(uid)
    mbox.with_suffix(".manifeste.json").write_text(json.dumps(
        [{"message_id": r.message_id, "sha256": hashlib.sha256(brut).hexdigest()}]))
    serveur.dossiers = {k: [] for k in serveur.dossiers}
    plan2 = construire_plan(chemin_sqlite(), uid, _compte_complet(uid), [str(mbox)], serveur.fabrique)
    assert plan2["sources"]["sauvegarde"] == 1 and plan2["dates"] == plan["dates"]
    bilan = appliquer_plan(uid, plan2)
    assert (bilan["dates"], bilan["actions"], bilan["adresses_donnees"]) == (1, 1, 1)
    assert _validation(eid) == {"recrutement@mc2i.fr": "donnee"}

    mbox.with_suffix(".manifeste.json").write_text(json.dumps([{"message_id": r.message_id, "sha256": "0" * 64}]))
    with pytest.raises(SystemExit, match="manifeste"):
        construire_plan(chemin_sqlite(), uid, _compte_complet(uid), [str(mbox)], serveur.fabrique)


# ─── D241 : lien coupé au bon endroit ─────────────────────────────────────────
def test_lien_colle_au_mot_suivant_coupe_par_la_partie_html():
    texte = "Postulez ici https://jobs.fiducial.fr/Nous rejoindre, ou https://sonos.wd1.myworkdayjobs.com/Sonos merci"
    html = mail_mod_html('Postulez ici <a href="x">https://jobs.fiducial.fr/</a><br />Nous rejoindre, '
                         'ou https://sonos.wd1.myworkdayjobs.com/Sonos merci')
    assert [a["valeur"] for a in actions.extraire(texte, html=html)] == [
        "https://jobs.fiducial.fr/", "https://sonos.wd1.myworkdayjobs.com/Sonos"]   # l'URL juste n'est pas coupée
    assert [a["valeur"] for a in actions.extraire(texte)][0] == "https://jobs.fiducial.fr/Nous"   # sans HTML : inchangé


def mail_mod_html(html: str) -> str:
    from email.message import EmailMessage

    from boite import mail as mail_mod
    m = EmailMessage()
    m.set_content("texte")
    m.add_alternative(html, subtype="html")
    return mail_mod.texte_html(m)


def test_releve_coupe_le_lien_d_un_mail_texte_et_html(suivi):
    from email.message import EmailMessage
    from email.utils import format_datetime, make_msgid
    uid, serveur, _ = suivi
    eid, ids = entreprise(uid, "Fiducial", ["contact@fiducial.fr"])
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Date"] = "contact@fiducial.fr", MOI, "Re", format_datetime(IL_Y_A_2J)
    m["Message-ID"], m["In-Reply-To"] = make_msgid(domain="fiducial.fr"), ids["stage"]
    m["Auto-Submitted"] = "auto-replied"
    m.set_content("Candidatez sur https://jobs.fiducial.fr/Nous rejoindre")
    m.add_alternative('<p>Candidatez sur https://jobs.fiducial.fr/<br/>Nous rejoindre</p>', subtype="html")
    serveur.ajouter(m.as_bytes())
    (d,) = faire(uid, serveur)["decisions"]
    assert d["actions"] == [{"type": "lien", "valeur": "https://jobs.fiducial.fr/", "faite": False}]


def test_reprise_corrige_un_lien_deja_en_base_en_gardant_fait(suivi):
    from scripts.reprendre_reponses import appliquer_plan
    uid, serveur, _ = suivi
    eid, ids = entreprise(uid, "Fiducial", ["contact@fiducial.fr"])
    serveur.ajouter(mail("contact@fiducial.fr", "Re", "Bonjour", repond_a=ids["stage"],
                         entetes={"Auto-Submitted": "auto-replied"}))
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    (r,) = _reponses(uid)
    with SessionLocal() as db:
        db.get(ReponseMail, r.id).actions = [{"type": "lien", "valeur": "https://jobs.fiducial.fr/Nous", "faite": True}]
        db.commit()
    plan = {"dates": [], "actions": [], "non_destinees": [], "liens_corriges": [
        {"id": r.id, "index": 0, "avant": "https://jobs.fiducial.fr/Nous", "apres": "https://jobs.fiducial.fr/"},
        {"id": r.id, "index": 0, "avant": "https://autre.fr/x", "apres": "https://autre.fr/"}]}   # changé depuis : rien
    assert appliquer_plan(uid, plan)["liens_corriges"] == 1
    (r,) = _reponses(uid)
    assert r.actions == [{"type": "lien", "valeur": "https://jobs.fiducial.fr/", "faite": True}]


# ─── D242 : ce qui demande une action (« À traiter », export du suivi) ─────────
def test_ce_qui_demande_une_action_seulement(suivi):
    uid, serveur, _ = suivi
    noms = {"Pos": "Pouvons-nous convenir d'un entretien jeudi ?", "Ref": "nous ne donnerons pas suite",
            "Red": "Merci d'écrire à recrutement@gamma.fr", "Aut": "Bonjour. Merci pour votre message."}
    ids = {n: entreprise(uid, n, [f"rh@{n.lower()}.fr"])[1] for n in [*noms, "Abs", "Act", "Bnc", "Inv"]}
    for n, corps in noms.items():
        serveur.ajouter(mail(f"rh@{n.lower()}.fr", "Re", corps, repond_a=ids[n]["stage"]))
    serveur.ajouter(mail("rh@abs.fr", "Absence", "Absente.", repond_a=ids["Abs"]["stage"],
                         entetes={"Auto-Submitted": "auto-replied"}))
    serveur.ajouter(mail("rh@act.fr", "Auto", "Postulez sur https://jobs.act.fr", repond_a=ids["Act"]["stage"],
                         entetes={"Auto-Submitted": "auto-replied"}))
    serveur.ajouter(bounce("rh@bnc.fr", "5.1.1", ids["Bnc"]["stage"]))
    serveur.ajouter(mail("rh@inv.fr", "Re", "Une phrase inventée par l'IA ici", repond_a=ids["Inv"]["stage"]))
    lancement.relever_et_appliquer(uid, fabrique=serveur.fabrique, journal=lambda *_: None)
    faire = a_faire(uid)
    assert faire["Red"] == ("redirection", ["Écrire à une autre adresse : recrutement@gamma.fr"])
    assert faire["Act"] == ("réponse automatique", ["Postuler sur le site : https://jobs.act.fr"])
    assert "Pos" in faire and not {"Ref", "Abs", "Bnc", "Aut"} & set(faire)


def test_a_trier_demande_une_action(suivi):
    uid, serveur, ia = suivi
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"])
    ia.__class__ = type("IAEnPanne", (IASuivi,), {"__call__": lambda self, corps: __import__("httpx").Response(500)})
    serveur.ajouter(mail("rh@gamma.fr", "Re", "Bonjour, une question.", repond_a=ids["stage"]))
    lancement.relever_et_appliquer(uid, fabrique=serveur.fabrique, journal=lambda *_: None)
    assert a_faire(uid)["Gamma"] == ("à trier à la main", ["Vérifier : l'IA n'est pas sûre"])


def test_plus_de_minuteur_le_planificateur_releve():
    """D274 : plus de chasseur-boite.timer ; le planificateur relève toutes les heures (D267)."""
    from pathlib import Path
    systemd = Path(config.BASE_DIR) / "deploy/systemd"
    assert not list(systemd.glob("*.timer"))
    assert "scripts/planificateur.py" in (systemd / "chasseur-planificateur.service").read_text()
