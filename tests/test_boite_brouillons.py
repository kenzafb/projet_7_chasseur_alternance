"""D267 : brouillons de réponse dans Gmail au relevé, dans le fil du mail
reçu (In-Reply-To, References), jamais envoyés, jamais deux pour le même
mail ; boîte en lecture seule pour tout le reste ; libellés par mode.
Faux serveur IMAP, fausse IA, SMTP simulé : rien de vrai ne part."""

from email import message_from_bytes as _lire
from email.policy import default

import pytest

from boite import brouillons, lancement
from boite.imap import Ecriture, ErreurImap
from boite.libelles import libelle
from database import boite_db
from database.connexion import SessionLocal
from database.models import ReponseMail
from tests.faux_imap import BROUILLONS
from tests.test_boite import boite, entreprise, mail  # noqa: F401  (fixture)

POSITIVE = "Pouvons-nous convenir d'un entretien jeudi ?"
ECRITURES = ("STORE", "UID STORE", "EXPUNGE", "MOVE", "UID MOVE", "COPY", "UID COPY", "DELETE", "CREATE", "SELECT")


@pytest.fixture
def actifs(monkeypatch):
    monkeypatch.setenv("BOITE_BROUILLONS_GMAIL", "true")
    monkeypatch.delenv("BOITE_LIBELLES_GMAIL", raising=False)


def relever(uid, serveur):
    return lancement.relever_et_appliquer(uid, fabrique=serveur.fabrique, journal=lambda *_: None)


def brouillons_gmail(serveur):
    return [_lire(b["octets"], policy=default) for b in serveur.dossiers[BROUILLONS]]


def _reponse_positive(uid, serveur, nom="Delta", adresse="jobs@delta.fr"):
    _, ids = entreprise(uid, nom, [adresse])
    octets = mail(adresse, "Re: candidature", POSITIVE, repond_a=ids["stage"])
    serveur.ajouter(octets)
    return _lire(octets)["Message-ID"]


def test_brouillon_depose_au_releve_dans_le_fil(boite, actifs, smtp_simule):
    uid, serveur, _ = boite
    recu = _reponse_positive(uid, serveur)
    r = relever(uid, serveur)
    assert r["brouillons"]["deposes"] == 1 and not r["alertes"]
    (b,) = brouillons_gmail(serveur)
    assert b["In-Reply-To"] == recu and b["References"] == recu
    assert b["To"] == "jobs@delta.fr" and b["Subject"] == "Re: candidature"
    assert "Avec plaisir pour un entretien" in b.get_content()
    assert "\\Draft" in serveur.dossiers[BROUILLONS][0]["drapeaux"]
    (rep,) = boite_db.lire_reponses(uid)
    assert rep["brouillon_gmail_le"]
    # boîte en lecture seule pour tout le reste : APPEND est la seule écriture ; aucun envoi
    assert "APPEND" in serveur.noms() and not set(ECRITURES) & set(serveur.noms())
    assert smtp_simule.messages == []


def test_jamais_deux_brouillons_pour_le_meme_mail(boite, actifs):
    uid, serveur, _ = boite
    _reponse_positive(uid, serveur)
    relever(uid, serveur)
    serveur.commandes.clear()
    r = relever(uid, serveur)
    assert len(serveur.dossiers[BROUILLONS]) == 1 and r["brouillons"]["deposes"] == 0
    assert "APPEND" not in serveur.noms()
    assert len(serveur.dossiers[BROUILLONS]) == 1


def test_depot_fait_mais_pas_note_retrouve_dans_gmail(boite, actifs):
    """APPEND passé, base pas écrite (coupure) : le brouillon est retrouvé, pas redéposé."""
    uid, serveur, _ = boite
    _reponse_positive(uid, serveur)
    relever(uid, serveur)
    with SessionLocal() as db:
        db.query(ReponseMail).update({"brouillon_gmail_le": None})
        db.commit()
    r = relever(uid, serveur)
    assert r["brouillons"] == {"deposes": 0, "deja_dans_gmail": 1, "dossier": BROUILLONS}
    assert len(serveur.dossiers[BROUILLONS]) == 1
    assert boite_db.lire_reponses(uid)[0]["brouillon_gmail_le"]


def test_coupe_par_defaut_aucune_ecriture(boite, monkeypatch):
    monkeypatch.delenv("BOITE_BROUILLONS_GMAIL", raising=False)
    uid, serveur, _ = boite
    _reponse_positive(uid, serveur)
    r = relever(uid, serveur)
    assert r["brouillons"] is None and serveur.dossiers[BROUILLONS] == [] and "APPEND" not in serveur.noms()
    assert boite_db.lire_reponses(uid)[0]["brouillon_gmail_le"] == ""


def test_pas_de_brouillon_pour_un_refus(boite, actifs):
    uid, serveur, _ = boite
    _, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"])
    serveur.ajouter(mail("rh@gamma.fr", "Re", "Nous ne donnerons pas suite à votre candidature.", repond_a=ids["stage"]))
    r = relever(uid, serveur)
    assert r["brouillons"]["deposes"] == 0 and serveur.dossiers[BROUILLONS] == []
    assert "APPEND" not in serveur.noms()


def test_deja_repondu_pas_de_brouillon(boite, actifs):
    uid, serveur, _ = boite
    _reponse_positive(uid, serveur)
    from boite.releve import relever as lire
    boite_db.appliquer(uid, lire(uid, fabrique=serveur.fabrique)["decisions"])
    with SessionLocal() as db:
        db.query(ReponseMail).update({"etat": "repondue"})
        db.commit()
    assert boite_db.brouillons_a_deposer(uid) == []


def test_echec_du_depot_jamais_bloquant_et_pas_note(boite, actifs, monkeypatch):
    uid, serveur, _ = boite
    _reponse_positive(uid, serveur)

    def en_panne(self, message):
        raise ErreurImap("APPEND refusé")
    vrai = Ecriture.deposer_brouillon
    monkeypatch.setattr(Ecriture, "deposer_brouillon", en_panne)
    r = relever(uid, serveur)
    assert len(r["decisions"]) == 1 and r["brouillons"] is None
    assert any("Brouillons Gmail non déposés" in a and "APPEND refusé" in a for a in r["alertes"])
    assert boite_db.lire_reponses(uid)[0]["brouillon_gmail_le"] == ""     # nouvel essai au prochain relevé
    monkeypatch.setattr(Ecriture, "deposer_brouillon", vrai)
    assert relever(uid, serveur)["brouillons"]["deposes"] == 1


def test_brouillons_d_un_autre_jamais_deposes(boite, actifs, utilisateur):
    uid, serveur, _ = boite
    _reponse_positive(uid, serveur)
    _, autre = utilisateur("b@test.fr", prenom="Bob")
    assert boite_db.brouillons_a_deposer(autre) == []
    relever(uid, serveur)
    assert boite_db.brouillons_a_deposer(autre) == []


def test_resume_de_l_actualisation():
    from boite.actualisation import resume
    lignes = resume({"decisions": [], "bilan": None, "relances": [], "alertes": [], "rangement": None,
                     "brouillons": {"deposes": 2, "deja_dans_gmail": 0, "dossier": BROUILLONS}})
    assert "Gmail : 2 brouillon(s) déposé(s), à relire et envoyer toi-même" in lignes


@pytest.mark.parametrize("mode, attendu", [("stage", "Chasseur/Stage/Refus"), ("job", "Chasseur/Job/Refus"),
                                           ("alternance", "Chasseur/Alternance/Refus"), ("", "Chasseur/À trier")])
def test_libelles_par_mode(mode, attendu):
    assert libelle(mode, "Refus") == attendu


# ─── D280 : brouillon « écrire à une autre adresse », plus d'édition ──────────
def _redirection(uid, adresse="recrutement@delta.fr", type_="humaine"):
    from email.utils import make_msgid

    from tests.test_boite import IL_Y_A_10J
    eid, _ = entreprise(uid, "Delta", ["jobs@delta.fr"])
    mid = make_msgid(domain="delta.fr")
    boite_db.appliquer(uid, [{"message_id": mid, "recu_le": IL_Y_A_10J, "entreprise_id": eid, "mode": "stage",
                              "type": type_, "categorie": "redirection" if type_ == "humaine" else "",
                              "etat": "traitee", "expediteur": "jobs@delta.fr", "objet": "Re: candidature",
                              "actions": [{"type": "adresse", "valeur": adresse, "faite": False}]}])
    return mid


@pytest.mark.parametrize("type_", ["humaine", "automatique"])
def test_brouillon_ecrire_candidature_a_l_adresse_dans_le_fil(boite, actifs, smtp_simule, monkeypatch, type_):
    import spontanees.envoi as envoi
    uid, serveur, _ = boite
    recu = _redirection(uid, type_=type_)
    r = brouillons.deposer_en_attente(uid, fabrique=serveur.fabrique)
    assert (r["deposes"], r["impossibles"]) == (0, 1)                   # profil incomplet : rien, sans bloquer
    monkeypatch.setattr(envoi, "objet_et_corps", lambda profil, mode: ("Candidature de stage", "Bonjour,"))
    r = brouillons.deposer_en_attente(uid, fabrique=serveur.fabrique)
    assert r["deposes"] == 1
    (b,) = brouillons_gmail(serveur)
    assert b["To"] == "recrutement@delta.fr" and b["In-Reply-To"] == recu
    assert b["Subject"] == "Candidature de stage" and b.get_content().startswith("Bonjour,")
    assert smtp_simule.messages == []                                  # jamais envoyé
    assert brouillons.deposer_en_attente(uid, fabrique=serveur.fabrique)["deposes"] == 0   # jamais deux
    assert boite_db.actions_ouvertes(uid)[0]["detail"] == "brouillon prêt dans Gmail"


def test_action_fermee_pas_de_brouillon(boite, actifs):
    uid, serveur, _ = boite
    _redirection(uid)
    (rep,) = boite_db.lire_reponses(uid)
    from datetime import datetime, timezone
    from boite import a_faire
    with SessionLocal() as db:            # fermée dans Gmail (l'ancienne case « fait » est retirée, D282)
        r = db.get(ReponseMail, rep["id"])
        r.actions = [{**a_faire.fermer(a_faire.action(r), a_faire.PAR_ARCHIVE, datetime.now(timezone.utc)),
                      "extraites": a_faire.extraites(r)}]
        db.commit()
    assert boite_db.brouillons_a_deposer(uid) == []


def test_plus_d_edition_ni_de_depot_dans_l_application(boite):
    uid, serveur, _ = boite
    client = serveur.client
    client.mode = "stage"
    for route in ("/api/reponses/brouillon", "/api/reponses/brouillon_gmail"):
        assert client.post(route, json={"id": 1, "texte": "x"}).status_code in (404, 405)
    assert not hasattr(brouillons, "deposer")

