"""Un seul destinataire par entreprise et par envoi (D228) : recrutement,
puis contact général français, puis autre adresse validée ; variantes
d'autres pays et adresses qui ne servent pas à recruter écartées ; les
autres en secours, visées seulement après une adresse invalide ; choix à
la main dans l'interface ; adresse et raison dans la campagne."""

import pytest

import shared.validation_emails as ve
import spontanees.envoi as envoyeur
from database.dedup_db import lire_emails_contactes
from database.entreprises_db import lire_entreprises, modifier_statut_suivi, sauvegarder_enrichissement
from shared.destinataire import RAISON_SECOURS, choisir, etrangere, rang
from tests.conftest import compte_verifie
from tests.test_envoyeur import entreprises


@pytest.fixture(autouse=True)
def sans_pause(monkeypatch):
    monkeypatch.setattr(envoyeur, "PAUSE_ENTRE_MAILS", (0, 0))


# ─── Choix sans IA ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("valides, attendue, raison", [
    (["contact@acme.fr", "rh@acme.fr", "info@acme.fr"], "rh@acme.fr", "adresse de recrutement"),
    (["contact@acme.com", "jobs@acme.com"], "jobs@acme.com", "adresse de recrutement"),
    (["careers@bull.com"], "careers@bull.com", "adresse de recrutement"),
    (["stage-alternance@aubay.com", "contact@aubay.com"], "stage-alternance@aubay.com", "adresse de recrutement"),
    (["hello@deliveroo.fr", "website@deliveroo.fr"], "hello@deliveroo.fr", "contact général en français"),
    # Contentsquare : contact-fr d'abord, variantes étrangères écartées
    (["contact-us@cs.com", "contact-uk@cs.com", "contact-ita@cs.com", "contact-fr@cs.com"], "contact-fr@cs.com",
     "contact général"),
    (["website@deepki.com"], "website@deepki.com", "seule adresse validée hors recrutement et contact général"),
])
def test_priorite(valides, attendue, raison):
    c = choisir(valides)
    assert c["adresse"] == attendue and c["raison"].startswith(raison)
    assert attendue not in c["secours"] and len(c["secours"]) + len(c["ecartees"]) == len(valides) - 1


def test_variantes_etrangeres_ecartees_si_une_francaise_existe():
    # Generix : filiales roumaine, italienne, Benelux ; contact@ gardé
    c = choisir(["contact_romania@g.com", "contact@g.com", "info@g.com", "info-italia@g.com", "benelux@g.com"])
    assert c["adresse"] == "contact@g.com" and c["secours"] == ["info@g.com"]
    assert {a for a, _ in c["ecartees"]} == {"contact_romania@g.com", "info-italia@g.com", "benelux@g.com"}
    # Doctolib : kontakt@doctolib.de écartée devant contact@doctolib.fr
    assert choisir(["kontakt@doctolib.de", "contact@doctolib.fr"])["adresse"] == "contact@doctolib.fr"
    # Seulement des variantes étrangères : aucune retenue (D261)
    c = choisir(["contact-uk@x.com", "contacto@x.com"])
    assert c["adresse"] is None and {a for a, _ in c["ecartees"]} == {"contact-uk@x.com", "contacto@x.com"}


@pytest.mark.parametrize("adresse, etr", [
    ("contact-uk@x.com", True), ("sales-us@x.com", True), ("contacto@x.es", True), ("kontakt@x.com", True),
    ("info@x.de", True), ("contact-ch@x.com", True), ("contact-my@x.com", True), ("contact-nl@x.com", True),
    ("contact@x.com", False), ("contact-fr@x.com", False), ("contact@x.fr", False), ("rh.paris@x.com", False),
])
def test_etrangere(adresse, etr):
    assert etrangere(adresse) is etr


def test_choix_a_la_main_passe_avant():
    c = choisir(["rh@acme.fr", "contact@acme.fr"], choisie="contact@acme.fr")
    assert (c["adresse"], c["raison"], c["secours"]) == ("contact@acme.fr", "choisie à la main", ["rh@acme.fr"])
    assert choisir(["rh@acme.fr"], choisie="partie@acme.fr")["adresse"] == "rh@acme.fr"   # plus validée


def test_rangs():
    assert rang("recrutement.paris@x.fr") == rang("talent-acquisition@x.fr") == "recrutement"
    assert rang("info@x.fr") == rang("bonjour@x.fr") == "generique"
    assert rang("contactless@x.fr") == "autre"


# ─── Adresses qui ne servent pas à recruter, où qu'elles soient ───────────────
@pytest.mark.parametrize("email", [
    "marketing@x.fr", "equipecommunication@x.fr", "corporate-communications@x.com", "presse@x.fr",
    "partners@x.com", "partenaires@x.fr", "sales@x.com", "salesteam@x.com", "sales-mena@x.com", "ventes@x.fr",
    "commercial@x.fr", "service.commercial@x.fr", "supportpro@x.eu", "support@x.fr", "service-clients@x.fr",
    "serviceclient@x.fr", "service.clients@x.com", "zendesk-box@x.com", "helpdesk@x.fr", "devrelations@x.com",
    "investor-relations@x.com", "invest@x.fr", "mydata@x.com", "dpd@x.de",
])
def test_exclusions_d228(email):
    assert ve.classer(email, email.split("@")[1], verifie=True) == (ve.ECARTE, "adresse qui ne sert pas à candidater")


@pytest.mark.parametrize("email", ["contact@x.fr", "rh@x.fr", "recrutement@x.fr", "info@x.fr", "hello@x.fr",
                                   "accueil@x.fr", "jobs@x.com", "careers@x.com", "talent@x.com"])
def test_adresses_utiles_gardees(email):
    assert ve.classer(email, email.split("@")[1], verifie=True)[0] == ve.VALIDE


# ─── Envoi : une adresse, les autres en secours ───────────────────────────────
@pytest.fixture
def alice(utilisateur, smtp_simule):
    client, user_id = utilisateur("a@test.fr", prenom="Alice")
    compte_verifie(smtp_simule, user_id, "alice@gmail.com")
    entreprises(user_id, 1)
    liste = lire_entreprises(user_id)
    liste[0].update(emails_trouves=["contact-uk@itr.com", "contact@itr.com", "rh@itr.com", "info@itr.com"],
                    emails_douteux=[])
    sauvegarder_enrichissement(user_id, liste)
    return client, user_id, liste[0]["_id"]


def test_un_seul_destinataire_et_sa_raison(alice, smtp_simule):
    _, user_id, _ = alice
    logs = []
    assert envoyeur.pretes(user_id, "alternance") == [
        {"id": alice[2], "nom": "Ent 0", "ville": "", "adresses": ["rh@itr.com"], "raison": "adresse de recrutement",
         "secours": ["contact@itr.com", "info@itr.com"]}]
    assert envoyeur.main(user_id, limite=10, log_fn=logs.append)["envoyes"] == 1
    assert [to for _, _, to, _ in smtp_simule.messages] == [["rh@itr.com"]]
    assert lire_emails_contactes(user_id, "alternance") == {"rh@itr.com"}
    assert any("→ rh@itr.com (adresse de recrutement)" in l for l in logs)
    e = lire_entreprises(user_id)[0]
    assert e["mail_destinataires"] == ["rh@itr.com"] and len(e["emails_trouves"]) == 4    # secours gardés
    # Rien de plus tant que l'adresse n'est pas revenue invalide
    assert envoyeur.main(user_id, limite=10)["envoyes"] == 0


def test_secours_apres_une_adresse_invalide(alice, smtp_simule):
    _, user_id, ident = alice
    envoyeur.main(user_id, limite=10)
    assert modifier_statut_suivi(user_id, ident, "bounce", "alternance")
    assert envoyeur.pretes(user_id, "alternance")[0]["adresses"] == ["contact@itr.com"]
    logs = []
    assert envoyeur.main(user_id, limite=10, log_fn=logs.append)["envoyes"] == 1
    assert [to for _, _, to, _ in smtp_simule.messages][-1] == ["contact@itr.com"]
    assert any(RAISON_SECOURS in l for l in logs)
    e = lire_entreprises(user_id)[0]
    assert e["mail_destinataires"] == ["rh@itr.com", "contact@itr.com"] and e["statut_suivi"] == "envoye"
    assert e["mail_note"] == RAISON_SECOURS
    # Deuxième bounce : info@, puis plus rien (contact-uk@ reste écartée)
    modifier_statut_suivi(user_id, ident, "bounce", "alternance")
    envoyeur.main(user_id, limite=10)
    modifier_statut_suivi(user_id, ident, "bounce", "alternance")
    assert envoyeur.main(user_id, limite=10)["envoyes"] == 0
    assert [to for _, _, to, _ in smtp_simule.messages] == [["rh@itr.com"], ["contact@itr.com"], ["info@itr.com"]]


def test_campagne_n_envoie_que_l_adresse_approuvee(alice, smtp_simule):
    _, user_id, ident = alice
    assert envoyeur.main(user_id, limite=10, autorises={ident: ["contact@itr.com"]})["envoyes"] == 0
    assert envoyeur.main(user_id, limite=10, autorises={ident: ["rh@itr.com"]})["envoyes"] == 1


def test_ligne_de_campagne_avec_la_raison():
    from spontanees.campagne import Attente, Campagne
    attente = Attente("stage", [{"id": 1, "nom": "I-TRACING", "adresses": ["rh@i-tracing.com"],
                                 "raison": "adresse de recrutement"}], False)
    assert Campagne._lignes(None, attente) == "1. I-TRACING : rh@i-tracing.com (adresse de recrutement)"


# ─── Interface : adresse retenue, raison, autre choix ─────────────────────────
def test_interface_montre_et_change_le_destinataire(alice, smtp_simule):
    client, user_id, ident = alice
    ligne = next(p for p in client.get("/api/spontanees/stats").json()["prochaines"] if p["id"] == ident)
    d = ligne["destinataire"]
    assert ligne["email"] == d["adresse"] == "rh@itr.com" and d["raison"] == "adresse de recrutement"
    assert d["secours"] == ["contact@itr.com", "info@itr.com"] and not d["manuel"]
    assert d["ecartees"] == [{"adresse": "contact-uk@itr.com", "raison": "adresse d'un autre pays ou d'une autre langue, jamais retenue"}]
    assert client.post("/api/spontanees/destinataire", json={"id": ident, "adresse": "info@itr.com"}).json() == {"ok": True}
    d = next(p for p in client.get("/api/spontanees/stats").json()["prochaines"] if p["id"] == ident)["destinataire"]
    assert (d["adresse"], d["raison"], d["manuel"]) == ("info@itr.com", "choisie à la main", True)
    assert envoyeur.main(user_id, limite=10)["envoyes"] == 1
    assert [to for _, _, to, _ in smtp_simule.messages] == [["info@itr.com"]]


def test_choix_refuse_hors_des_adresses_validees(alice, utilisateur):
    client, user_id, ident = alice
    r = client.post("/api/spontanees/destinataire", json={"id": ident, "adresse": "pirate@ailleurs.fr"})
    assert r.status_code == 404
    autre, _ = utilisateur("b@test.fr", prenom="Bob")
    assert autre.post("/api/spontanees/destinataire", json={"id": ident, "adresse": "info@itr.com"}).status_code == 404
    # Adresse vide : retour au choix automatique
    client.post("/api/spontanees/destinataire", json={"id": ident, "adresse": "info@itr.com"})
    client.post("/api/spontanees/destinataire", json={"id": ident, "adresse": ""})
    assert envoyeur.pretes(user_id, "alternance")[0]["adresses"] == ["rh@itr.com"]


def test_filiales_lointaines_et_adresses_techniques():
    c = choisir(["careers.hk@cc.com", "careers.au@cc.com", "careers@cc.com"])
    assert c["adresse"] == "careers@cc.com" and len(c["ecartees"]) == 2
    for email in ("wmaster@itlink.fr", "dsa@lapostemobile.fr", "dsa-info@bouyguestelecom.fr"):
        assert ve.mot_ecarte(email)


def test_mesure_en_lecture_seule(tmp_path):
    import json
    import sqlite3
    from scripts import mesurer_une_adresse as M
    base = tmp_path / "b.db"
    cx = sqlite3.connect(base)
    cx.executescript("""
        CREATE TABLE entreprises (id INTEGER PRIMARY KEY, nom_commercial TEXT, emails_trouves JSON, extra JSON);
        CREATE TABLE entreprises_modes (id INTEGER PRIMARY KEY, entreprise_id INT, mode TEXT, mail_envoye BOOLEAN,
            historique BOOLEAN, mail_destinataires JSON);""")
    cx.execute("INSERT INTO entreprises VALUES (1, 'I-TRACING', ?, '{}')",
               (json.dumps(["infos-fr@i.com", "infos-my@i.com", "marketing@i.com", "rh@i.com"]),))
    cx.execute("INSERT INTO entreprises_modes VALUES (1, 1, 'stage', 0, 0, '[]')")
    cx.commit()
    cx.close()
    avant = base.read_bytes()
    r = M.mesurer(base)
    assert base.read_bytes() == avant
    assert r["par_mode"]["stage"]["adresses_avant"] == 4 and r["par_mode"]["stage"]["adresses_apres"] == 1
    assert {x["adresse"] for x in r["exclues"]} == {"marketing@i.com", "infos-my@i.com"}
    assert r["plusieurs_adresses"][0]["retenue"] == "rh@i.com"


# ─── Avec la boîte de réception (D229) : adresse invalidée par un bounce définitif
def _invalider(user_id, email):
    from database.connexion import SessionLocal
    from database.models import EtatAdresse
    with SessionLocal() as db:
        db.add(EtatAdresse(user_id=user_id, email=email, etat="invalide", code="5.1.1", raison="adresse inconnue"))
        db.commit()


def test_adresse_retenue_invalidee_passe_au_secours(alice, smtp_simule):
    """rh@ invalidée (bounce définitif, autre candidature) : contact@ est visée,
    jamais rh@, et l'entreprise n'est pas marquée « déjà contactée »."""
    _, user_id, ident = alice
    _invalider(user_id, "rh@itr.com")
    (p,) = envoyeur.pretes(user_id, "alternance")
    assert p["adresses"] == ["contact@itr.com"] and p["raison"] == RAISON_SECOURS
    assert envoyeur.compter_a_envoyer(user_id, "alternance") == 1
    assert envoyeur.main(user_id, limite=10)["envoyes"] == 1
    assert [to for _, _, to, _ in smtp_simule.messages] == [["contact@itr.com"]]
    assert lire_entreprises(user_id)[0]["mail_destinataires"] == ["contact@itr.com"]


def test_toutes_adresses_invalidees_rien_et_pas_marquee(alice, smtp_simule):
    _, user_id, _ = alice
    for a in ("rh@itr.com", "contact@itr.com", "info@itr.com"):
        _invalider(user_id, a)
    assert envoyeur.pretes(user_id, "alternance") == []
    assert envoyeur.main(user_id, limite=10)["envoyes"] == 0 and smtp_simule.messages == []
    assert not lire_entreprises(user_id)[0]["mail_envoye"]
