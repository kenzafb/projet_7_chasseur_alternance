"""D279 : mails « a pu partir ». Message-ID fixé avant l'envoi, cherché dans
« Envoyés » au retour de la connexion : trouvé, noté envoyé ; absent à deux
contrôles espacés, remis dans la file ; contrôle impossible, rien ne change.
À la main : « Il est parti » et « Renvoyer »."""

import smtplib
from datetime import UTC, datetime, timedelta

import pytest

import database.boite_db as envoi_db
import spontanees.envoi as envoi
from database.connexion import SessionLocal
from database.dedup_db import lire_emails_contactes
from database.entreprises_db import ajouter_entreprises, lire_entreprises, sauvegarder_enrichissement
from database.models import CompteurEnvoi, Envoi
from shared import incertains as I
from shared import programmation as P
from tests.conftest import _FausseConnexion, compte_verifie
from tests.faux_imap import ENVOYES, FauxServeurImap


@pytest.fixture
def envoyeur(utilisateur, smtp_simule, monkeypatch):
    client, user_id = utilisateur("e@test.fr", prenom="Eve")
    mdp = compte_verifie(smtp_simule, user_id, "eve@gmail.com")
    ajouter_entreprises(user_id, [{"siret": f"S{i}", "nom": f"Ent {i}"} for i in range(2)])
    liste = lire_entreprises(user_id)
    for i, e in enumerate(liste):
        e["emails_trouves"] = [f"rh{i}@ent{i}.fr"]
    sauvegarder_enrichissement(user_id, liste)
    monkeypatch.setattr(envoi, "PAUSE_ENTRE_MAILS", (0, 0))
    return client, user_id, smtp_simule, mdp


def _coupe_la_premiere_remise(monkeypatch):
    envoi_vrai, coupe = _FausseConnexion.send_message, [1]

    def remise(self, message, from_addr, to_addrs):
        if coupe[0]:
            coupe[0] -= 1
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
        return envoi_vrai(self, message, from_addr, to_addrs)
    monkeypatch.setattr(_FausseConnexion, "send_message", remise)


def _compteur(user_id) -> int:
    with SessionLocal() as db:
        return sum(c.nombre for c in db.query(CompteurEnvoi).filter_by(user_id=user_id))


def _incertain(envoyeur, monkeypatch):
    """Un envoi réel dont la remise est coupée : l'entreprise 0 a pu recevoir le mail."""
    _, user_id, serveur, _ = envoyeur
    _coupe_la_premiere_remise(monkeypatch)
    premiere = envoi.pretes(user_id, "alternance")[0]
    r = envoi.main(user_id, log_fn=lambda m: None, autorises={premiere["id"]: premiere["adresses"]})
    assert r["incertains"] == 1 and serveur.messages == []
    (i,) = I.lister(user_id)
    return i


class Controle:
    """Verification avec une horloge, une connexion et un dossier « Envoyés » simulés."""

    def __init__(self, i, trouves=(), en_ligne=True):
        self.trouves = None if trouves is None else set(trouves)
        self.connecte, self.journal, self.appels = en_ligne, [], []
        self.v = I.Verification(chercher=self.chercher, en_ligne=lambda: self.connecte, journal=self.journal.append)
        self.i, self.quand = i, i.le
        self.v.tour(self.quand, [i.user_id])          # tour de la tentative : la connexion est vue

    def chercher(self, uid, ids):
        self.appels.append(self.quand)
        if self.trouves is None:
            raise ConnectionError("pas de réseau")
        return {m for m in ids if m in self.trouves}

    def minutes(self, n):
        for _ in range(n):
            self.quand += timedelta(minutes=1)
            self.v.tour(self.quand, [self.i.user_id])


def test_message_id_note_avant_l_envoi_et_entreprise_hors_de_la_file(envoyeur, monkeypatch):
    _, user_id, serveur, _ = envoyeur
    i = _incertain(envoyeur, monkeypatch)
    assert i.message_id.startswith("<") and i.destinataires == ["rh0@ent0.fr"] and not i.essai
    assert [p["id"] for p in envoi.pretes(user_id, "alternance")] != [i.entreprise_id]
    assert i.entreprise_id not in {p["id"] for p in envoi.pretes(user_id, "alternance")}
    envoi.main(user_id, log_fn=lambda m: None)                       # jamais deux fois
    assert [m[2] for m in serveur.messages] == [["rh1@ent1.fr"]]


def test_retrouve_dans_envoyes_note_envoye(envoyeur, monkeypatch):
    _, user_id, _, _ = envoyeur
    i = _incertain(envoyeur, monkeypatch)
    c = Controle(i, trouves={i.message_id})
    c.minutes(4)
    assert c.appels == []                                            # quelques minutes d'abord
    c.minutes(1)
    assert len(c.appels) == 1 and I.lister(user_id) == []
    e = next(e for e in lire_entreprises(user_id) if e["_id"] == i.entreprise_id)
    assert e["mail_envoye"] and e["mail_destinataires"] == ["rh0@ent0.fr"]
    with SessionLocal() as db:
        assert db.query(Envoi).filter_by(message_id=i.message_id).one().origine == "application"
    assert _compteur(user_id) == 1 and "retrouvée" in c.journal[-1]


def test_absent_a_deux_controles_remis_dans_la_file(envoyeur, monkeypatch):
    _, user_id, serveur, _ = envoyeur
    i = _incertain(envoyeur, monkeypatch)
    assert "rh0@ent0.fr" in lire_emails_contactes(user_id, "alternance") and _compteur(user_id) == 1
    c = Controle(i)
    c.minutes(5)
    assert len(c.appels) == 1 and len(I.lister(user_id)) == 1      # un contrôle : il attend
    c.minutes(14)
    assert len(c.appels) == 1                                        # espacés de 15 min
    c.minutes(1)
    assert len(c.appels) == 2 and I.lister(user_id) == []
    assert "rh0@ent0.fr" not in lire_emails_contactes(user_id, "alternance") and _compteur(user_id) == 0
    assert i.entreprise_id in {p["id"] for p in envoi.pretes(user_id, "alternance")}
    envoi.main(user_id, log_fn=lambda m: None)
    assert sorted(m[2][0] for m in serveur.messages) == ["rh0@ent0.fr", "rh1@ent1.fr"]   # chacune une fois


def test_controle_impossible_ou_hors_ligne_rien_ne_change(envoyeur, monkeypatch):
    _, user_id, _, _ = envoyeur
    i = _incertain(envoyeur, monkeypatch)
    c = Controle(i, trouves=None)
    c.minutes(60)
    assert len(c.appels) == 4 and len(I.lister(user_id)) == 1      # jamais compté absent
    assert "impossible" in c.journal[-1]
    c.trouves, c.connecte = set(), False
    c.minutes(30)
    assert len(c.appels) == 4                                        # hors ligne : pas de contrôle
    c.connecte = True
    c.minutes(5)                                                     # retour vu au premier tour, à +91 min
    assert len(c.appels) == 4                                        # quelques minutes après le retour
    c.minutes(1)
    assert len(c.appels) == 5 and len(I.lister(user_id)) == 1


def test_recherche_imap_en_lecture_seule(envoyeur, monkeypatch):
    _, user_id, _, mdp = envoyeur
    i = _incertain(envoyeur, monkeypatch)
    imap = FauxServeurImap("eve@gmail.com", mdp)
    assert I.chercher_dans_envoyes(user_id, [i.message_id], imap.fabrique) == set()
    imap.ajouter(f"Message-ID: {i.message_id}\r\nSubject: Candidature\r\n\r\nBonjour".encode(), ENVOYES)
    assert I.chercher_dans_envoyes(user_id, [i.message_id], imap.fabrique) == {i.message_id}
    assert {"EXAMINE", "UID SEARCH"} <= set(imap.noms())
    assert not {"SELECT", "UID STORE", "APPEND", "UID MOVE"} & set(imap.noms())


def test_boutons_il_est_parti_et_renvoyer(envoyeur, monkeypatch):
    client, user_id, _, _ = envoyeur
    i = _incertain(envoyeur, monkeypatch)
    r = client.get("/api/incertains", params={"mode": "alternance"}).json()["incertains"]
    assert [(x["entreprise_id"], x["controle"], x["essai"]) for x in r] == [(i.entreprise_id, True, False)]
    assert client.post("/api/incertains/parti", params={"mode": "alternance"},
                       json={"entreprise_id": i.entreprise_id}).json() == {"incertains": []}
    assert next(e for e in lire_entreprises(user_id) if e["_id"] == i.entreprise_id)["mail_envoye"]
    r = client.post("/api/incertains/renvoyer", params={"mode": "alternance"}, json={"entreprise_id": i.entreprise_id})
    assert r.status_code == 400 and "plus à vérifier" in r.json()["erreur"]


def test_renvoyer_a_la_main(envoyeur, monkeypatch):
    client, user_id, _, _ = envoyeur
    i = _incertain(envoyeur, monkeypatch)
    client.post("/api/incertains/renvoyer", params={"mode": "alternance"}, json={"entreprise_id": i.entreprise_id})
    assert I.lister(user_id) == [] and envoi_db.envois_incertains(user_id) == []
    assert i.entreprise_id in {p["id"] for p in envoi.pretes(user_id, "alternance")}


def test_envoi_programme_d_essai_retrouve_ou_remis(envoyeur):
    """Mail d'essai programmé : seulement dans la liste du jour. Remis : il redevient
    un mail validé qui reste, et la journée terminée du jour reprend."""
    _, user_id, _, _ = envoyeur
    quand = datetime(2026, 12, 18, 11, 0, tzinfo=UTC)
    jour = P.jour_local(quand)
    eid = envoi.pretes(user_id, "alternance")[0]["id"]
    j = P.ouvrir(user_id, "alternance", jour, etat="terminee")
    item = {"id": eid, "adresses": ["rh0@ent0.fr"], "valide": True, "essai": True, "issue": "incertain",
            "le": (quand - timedelta(hours=1)).isoformat(), "message_id": "<1.2.3@gmail.com>"}
    P.maj(j.id, liste=[item], faits=[eid])
    (i,) = I.lister(user_id)
    assert i.essai and i.nom == "Ent 0" and i.jour == jour
    I.remettre(i, quand)
    j = P.journee(user_id, "alternance", jour)
    assert j.etat == "validee" and [x["id"] for x in j.restants] == [eid] and "issue" not in j.liste[0]
    assert eid in {p["id"] for p in envoi.pretes(user_id, "alternance")}
    P.maj(j.id, liste=[item], faits=[eid], etat="terminee")
    I.confirmer(I.lister(user_id)[0])
    j = P.journee(user_id, "alternance", jour)
    assert j.liste[0]["issue"] == "envoye" and j.envoyes == 1 and I.lister(user_id) == []
    assert not next(e for e in lire_entreprises(user_id) if e["_id"] == eid)["mail_envoye"]   # essai : rien en base


def test_programmation_garde_le_message_id(envoyeur, monkeypatch):
    """L'envoi programmé note le Message-ID dans l'élément de la liste du jour."""
    _, user_id, _, _ = envoyeur
    _coupe_la_premiere_remise(monkeypatch)
    quand = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
    jour = P.jour_local(quand)
    p0 = envoi.pretes(user_id, "alternance")[0]
    j = P.ouvrir(user_id, "alternance", jour, etat="validee")
    P.maj(j.id, liste=[{"id": p0["id"], "adresses": p0["adresses"], "valide": True, "essai": False}])
    prog = P.Programmation(en_ligne=lambda: True, notifier=lambda *a: None, journal=lambda t: None)
    assert prog._envoyer(P.journee(user_id, "alternance", jour), quand + timedelta(hours=8), quand) == "fait"
    x = P.journee(user_id, "alternance", jour).liste[0]
    (i,) = I.lister(user_id)
    assert x["issue"] == "incertain" and x["message_id"] == i.message_id and i.jour == jour and not i.essai
