"""Règle de D280 : la boîte Gmail est aussi la boîte personnelle. Le Chasseur
ne libelle, n'archive, ne dépose de brouillon et ne notifie que pour un mail
lié à une candidature par un critère vérifiable par le code (fil, adresse
contactée, domaine contacté avec un vocabulaire de candidature) ; jamais sur
l'avis de l'IA seul. Dans le doute, le mail reste intact dans la boîte de
réception. Relevé complet, libellés et brouillons activés ; faux IMAP, fausse IA."""

from email import message_from_bytes

import pytest

from boite.lancement import relever_et_appliquer
from database.connexion import SessionLocal
from database.models import ReponseMail
from shared import evenements
from tests.faux_imap import BROUILLONS, RECEPTION
from tests.test_boite import boite, entreprise, mail  # noqa: F401

INBOX = "\\Inbox"


@pytest.fixture
def actifs(monkeypatch):
    monkeypatch.setenv("BOITE_LIBELLES_GMAIL", "true")
    monkeypatch.setenv("BOITE_BROUILLONS_GMAIL", "true")


def _avec(octets: bytes, **entetes) -> bytes:
    m = message_from_bytes(octets)
    for k, v in entetes.items():
        m[k.replace("_", "-")] = v
    return m.as_bytes()


def _etat(serveur, uid):
    m = next(x for x in serveur.dossiers[RECEPTION] if x["uid"] == uid)
    return list(m["libelles"]), set(m["drapeaux"])


def _relever(uid, serveur):
    notifs = []
    r = relever_et_appliquer(uid, fabrique=serveur.fabrique, journal=lambda *_: None)
    evenements.actions(uid, notifier=lambda u, n: notifs.append(n))
    return r, notifs


def _intact(serveur, uid, avant):
    assert _etat(serveur, uid) == avant
    stores = [a for c, a in serveur.commandes if c == "UID STORE"]
    assert all(str(uid) not in a.split(" ")[0].split(",") for a in stores)


CAS = {
    "mail personnel": ("ami@exemple.fr", "Samedi", "On se voit samedi ? https://exemple.fr/photos", {}),
    "newsletter d'une adresse contactée": ("contact@delta.fr", "Les nouveautés de décembre",
                                           "Découvrez nos offres : https://delta.fr/promo",
                                           {"List_Unsubscribe": "<mailto:stop@delta.fr>"}),
    "facture d'un domaine contacté (opérateur)": ("facture@delta.fr", "Votre facture de décembre",
                                                  "Votre facture est disponible : https://delta.fr/espace", {}),
    "mail de l'IUT": ("scolarite@iut.exemple.fr", "Convention de stage",
                      "Pensez à déposer votre convention de stage : https://iut.exemple.fr/stage", {}),
    "banque d'un domaine contacté": ("conseiller@delta.fr", "Votre rendez-vous",
                                     "Votre relevé est en ligne, rendez-vous mardi : https://delta.fr/compte", {}),
}


@pytest.mark.parametrize("cas", list(CAS))
def test_mail_sans_lien_verifiable_reste_intact(boite, actifs, ia, cas):  # noqa: F811
    uid, serveur, _ = boite
    entreprise(uid, "Delta", ["contact@delta.fr", "recrutement@delta.fr"])
    de, sujet, corps, entetes = CAS[cas]
    u = serveur.ajouter(_avec(mail(de, sujet, corps), **entetes), libelles=[INBOX])
    avant = _etat(serveur, u)
    r, notifs = _relever(uid, serveur)
    with SessionLocal() as db:
        assert db.query(ReponseMail).count() == 0                     # ni gardé, ni action
    _intact(serveur, u, avant)                                        # ni libellé, ni archivé, ni lu
    assert serveur.dossiers[BROUILLONS] == [] and notifs == []        # ni brouillon, ni notification
    assert not any(corps[:20] in ia.textes(i) for i in range(len(ia.appels)))   # jamais montré à l'IA
    assert not r["alertes"]


def test_domaine_contacte_avec_contexte_de_candidature_garde(boite, actifs, ia):  # noqa: F811
    uid, serveur, _ = boite
    entreprise(uid, "Delta", ["recrutement@delta.fr"])
    from datetime import timedelta

    from database.dates import maintenant_utc
    serveur.ajouter(mail("rh@delta.fr", "Votre candidature", "Pouvons-nous convenir d'un entretien jeudi ?",
                         quand=maintenant_utc() - timedelta(hours=1)), libelles=[INBOX])
    _, notifs = _relever(uid, serveur)
    with SessionLocal() as db:
        assert db.query(ReponseMail).count() == 1
    assert len(notifs) == 1 and "Delta" in notifs[0].texte
    assert any("entretien" in ia.textes(i) for i in range(len(ia.appels)))    # le texte est bien lu ici


def test_fil_suffit_meme_pour_un_envoi_de_masse(boite, actifs):  # noqa: F811
    """Le fil (Message-ID de ma candidature cité) est le critère le plus sûr : toujours retenu."""
    uid, serveur, _ = boite
    _, ids = entreprise(uid, "Delta", ["recrutement@delta.fr"])
    serveur.ajouter(_avec(mail("noreply@ats.exemple.com", "Re: candidature", "Merci, bien reçu.",
                               repond_a=ids["stage"]), List_Id="<ats.exemple.com>"), libelles=[INBOX])
    _relever(uid, serveur)
    with SessionLocal() as db:
        assert db.query(ReponseMail).count() == 1


def test_avis_de_l_ia_seul_ne_rattache_jamais(boite, actifs, ia):  # noqa: F811
    """Un mail qui parle d'une candidature, d'un expéditeur jamais contacté, n'est
    même pas lu : l'IA ne le voit pas et il reste intact."""
    uid, serveur, _ = boite
    entreprise(uid, "Delta", ["recrutement@delta.fr"])
    u = serveur.ajouter(mail("rh@autre.fr", "Votre candidature", "Pouvons-nous convenir d'un entretien ?"),
                        libelles=[INBOX])
    avant = _etat(serveur, u)
    _relever(uid, serveur)
    _intact(serveur, u, avant)
    assert (RECEPTION, u) not in serveur.lus
    assert not any("entretien" in ia.textes(i) for i in range(len(ia.appels)))


def test_lien_verifiable_unitaire():
    from email.message import EmailMessage

    from boite.rattachement import lien_verifiable
    m = EmailMessage()
    assert lien_verifiable({"par": "message_id"}, m, "", "") == ""
    assert lien_verifiable({"par": "adresse"}, m, "Re", "Merci") == ""
    assert lien_verifiable({"par": "domaine"}, m, "Facture", "Votre facture") != ""
    assert lien_verifiable({"par": "domaine"}, m, "Re: stage", "") == ""
    assert lien_verifiable({"par": "externe"}, m, "Votre relevé", "") != ""
    m["Precedence"] = "bulk"                                             # réponses automatiques d'Exchange
    assert lien_verifiable({"par": "adresse"}, m, "Absence", "") == ""
    m["List-Unsubscribe"] = "<mailto:x@y.fr>"
    assert lien_verifiable({"par": "adresse"}, m, "Candidature", "") == "lettre d'information"
