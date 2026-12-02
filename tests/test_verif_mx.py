"""Vérification DNS avant envoi (D252) : MX, ou à défaut A/AAAA (RFC 5321) ;
NXDOMAIN, MX nul (RFC 7505) ou rien : adresse invalide, raison affichée ;
panne DNS : jamais invalide ; cache 30 jours par domaine ; jamais de test
SMTP. Faux résolveur (tests/conftest.py, dns_mx), faux SMTP."""

from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import dns.exception
import dns.name
import dns.resolver
import pytest

import spontanees.envoi as envoyeur
from database.connexion import SessionLocal
from database.dates import maintenant_utc
from database.entreprises_db import lire_entreprises, sauvegarder_enrichissement
from database.models import DomaineMx, EtatAdresse
from shared import verif_mx as V
from shared.destinataire import RAISON_SECOURS
from tests.conftest import compte_verifie
from tests.test_envoyeur import entreprises

NUL = SimpleNamespace(preference=0, exchange=dns.name.root)


@pytest.fixture(autouse=True)
def sans_pause(monkeypatch):
    monkeypatch.setattr(envoyeur, "PAUSE_ENTRE_MAILS", (0, 0))


# ─── Règles ───────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("reglage, etat, raison", [
    ({}, V.VALIDE, ""),                                                               # MX
    ({"MX": ("ok", [NUL])}, V.INVALIDE, V.MX_NUL),                                    # RFC 7505
    ({"MX": ("nxdomain", None)}, V.INVALIDE, V.DOMAINE_INEXISTANT),
    ({"MX": ("vide", None), "A": ("ok", ["1.2.3.4"])}, V.VALIDE, ""),                  # RFC 5321 : A
    ({"MX": ("vide", None), "AAAA": ("ok", ["::1"])}, V.VALIDE, ""),                   # ... ou AAAA
    ({"*": ("vide", None)}, V.INVALIDE, V.SANS_MX),
    ({"MX": ("panne", "délai dépassé")}, V.INCONNU, ""),                               # jamais invalide
    ({"MX": ("vide", None), "A": ("panne", "délai dépassé")}, V.INCONNU, ""),
    ({"MX": ("vide", None), "AAAA": ("panne", "SERVFAIL")}, V.INCONNU, ""),
])
def test_regles(dns_mx, reglage, etat, raison):
    dns_mx.domaines["acme.fr"] = reglage
    v = V.interroger("acme.fr")
    assert (v["etat"], v["raison"]) == (etat, raison)


def test_mx_nul_parmi_d_autres_mx_reste_valide(dns_mx):
    dns_mx.domaines["acme.fr"] = {"MX": ("ok", [NUL, SimpleNamespace(preference=10, exchange="mx.acme.fr.")])}
    assert V.interroger("acme.fr")["etat"] == V.VALIDE


def test_domaine_incomplet_invalide_sans_question(dns_mx):
    assert V.verifier_adresse("rh@localhost", cache=False)["raison"] == V.DOMAINE_INEXISTANT
    assert dns_mx.questions == []


@pytest.mark.parametrize("exception, attendu", [
    (dns.resolver.NXDOMAIN(), "nxdomain"), (dns.resolver.NoAnswer(), "vide"),
    (dns.resolver.LifetimeTimeout(timeout=5.0, errors=[]), "panne"), (dns.resolver.NoNameservers(), "panne"),
    (dns.resolver.NoResolverConfiguration(), "panne"), (OSError("réseau"), "panne"),
    (dns.exception.DNSException("autre"), "panne"),
])
def test_erreurs_de_dnspython_traduites(dns_mx, monkeypatch, exception, attendu):
    def resoudre(self, *a, **k):
        raise exception
    monkeypatch.setattr(dns.resolver.Resolver, "__init__", lambda self, *a, **k: None)
    monkeypatch.setattr(dns.resolver.Resolver, "resolve", resoudre)
    assert dns_mx.vrai("acme.fr", "MX")[0] == attendu


def test_jamais_de_smtp_dans_la_verification():
    source = Path(V.__file__).read_text(encoding="utf-8")
    assert "smtplib" not in source and "socket" not in source and "RCPT" not in source.replace("RCPT TO)", "")


# ─── Cache ────────────────────────────────────────────────────────────────────
def test_cache_30_jours_et_panne_jamais_gardee(dns_mx):
    t0 = maintenant_utc()
    dns_mx.domaines["morte.fr"] = {"MX": ("nxdomain", None)}
    assert V.verifier_domaine("morte.fr", maintenant=t0)["etat"] == V.INVALIDE
    dns_mx.domaines["morte.fr"] = {}                                         # réparé entre-temps
    assert V.verifier_domaine("morte.fr", maintenant=t0 + timedelta(days=29))["etat"] == V.INVALIDE
    assert len(dns_mx.questions) == 1
    assert V.verifier_domaine("morte.fr", maintenant=t0 + timedelta(days=31))["etat"] == V.VALIDE
    dns_mx.domaines["lent.fr"] = {"MX": ("panne", "délai dépassé")}
    V.verifier_domaine("lent.fr", maintenant=t0)
    V.verifier_domaine("lent.fr", maintenant=t0)
    assert dns_mx.questions.count(("lent.fr", "MX")) == 2
    with SessionLocal() as db:
        assert {d.domaine for d in db.query(DomaineMx)} == {"morte.fr"}


def test_mesure_sans_cache_n_ecrit_rien(dns_mx):
    V.verifier_domaine("acme.fr", cache=False)
    with SessionLocal() as db:
        assert db.query(DomaineMx).count() == 0


# ─── Avant l'envoi ────────────────────────────────────────────────────────────
@pytest.fixture
def alice(utilisateur, smtp_simule):
    client, user_id = utilisateur("a@test.fr", prenom="Alice")
    compte_verifie(smtp_simule, user_id, "alice@gmail.com")
    entreprises(user_id, 1)
    liste = lire_entreprises(user_id)
    liste[0].update(emails_trouves=["rh@morte.fr", "contact@itr.com"], emails_douteux=[])
    sauvegarder_enrichissement(user_id, liste)
    return client, user_id, liste[0]["_id"]


def _etat(user_id, email):
    with SessionLocal() as db:
        e = db.query(EtatAdresse).filter_by(user_id=user_id, email=email).first()
        return (e.etat, e.code, e.raison) if e else None


def test_domaine_inexistant_invalide_note_et_secours_vise(alice, smtp_simule, dns_mx):
    _, user_id, ident = alice
    dns_mx.domaines["morte.fr"] = {"MX": ("nxdomain", None)}
    logs = []
    assert envoyeur.main(user_id, limite=10, log_fn=logs.append)["envoyes"] == 1
    assert [to for _, _, to, _ in smtp_simule.messages] == [["contact@itr.com"]]   # jamais morte.fr
    assert _etat(user_id, "rh@morte.fr") == ("invalide", V.CODE, V.DOMAINE_INEXISTANT)
    assert any("rh@morte.fr : domaine inexistant (DNS) → adresse invalide" in x for x in logs)
    assert any(RAISON_SECOURS in x for x in logs)
    assert lire_entreprises(user_id)[0]["mail_destinataires"] == ["contact@itr.com"]


def test_panne_dns_l_adresse_part_comme_avant(alice, smtp_simule, dns_mx):
    _, user_id, _ = alice
    dns_mx.domaines["morte.fr"] = {"*": ("panne", "délai dépassé")}
    logs = []
    assert envoyeur.main(user_id, limite=10, log_fn=logs.append)["envoyes"] == 1
    assert [to for _, _, to, _ in smtp_simule.messages] == [["rh@morte.fr"]]
    assert _etat(user_id, "rh@morte.fr") is None
    assert any("domaine non vérifié, l'adresse reste visée" in x for x in logs)


def test_toutes_les_adresses_sans_courrier_rien_et_pas_marquee(alice, smtp_simule, dns_mx):
    _, user_id, _ = alice
    dns_mx.domaines["morte.fr"] = {"MX": ("ok", [NUL])}
    dns_mx.domaines["itr.com"] = {"*": ("vide", None)}
    assert envoyeur.main(user_id, limite=10)["envoyes"] == 0 and smtp_simule.messages == []
    assert not lire_entreprises(user_id)[0]["mail_envoye"]
    assert _etat(user_id, "contact@itr.com") == ("invalide", V.CODE, V.SANS_MX)


def test_campagne_adresse_approuvee_invalide_secours_non_approuve_rien(alice, smtp_simule, dns_mx):
    _, user_id, ident = alice
    dns_mx.domaines["morte.fr"] = {"MX": ("nxdomain", None)}
    logs = []
    assert envoyeur.main(user_id, limite=10, autorises={ident: ["rh@morte.fr"]}, log_fn=logs.append)["envoyes"] == 0
    assert smtp_simule.messages == [] and any("adresse approuvée invalide (DNS)" in x for x in logs)


def test_mode_test_rien_n_est_note(utilisateur, smtp_simule, dns_mx):
    _, user_id = utilisateur("b@test.fr", prenom="Bob")
    compte_verifie(smtp_simule, user_id, "bob@gmail.com", mode_test=True)
    entreprises(user_id, 1)
    liste = lire_entreprises(user_id)
    liste[0].update(emails_trouves=["rh@morte.fr", "contact@itr.com"], emails_douteux=[])
    sauvegarder_enrichissement(user_id, liste)
    dns_mx.domaines["morte.fr"] = {"MX": ("nxdomain", None)}
    assert envoyeur.main(user_id, limite=10)["envoyes"] == 1
    assert "contact@itr.com" in smtp_simule.messages[0][3]["Subject"]
    assert _etat(user_id, "rh@morte.fr") is None


def test_resume_de_campagne_ne_propose_que_des_adresses_verifiees(alice, dns_mx):
    _, user_id, ident = alice
    dns_mx.domaines["morte.fr"] = {"MX": ("nxdomain", None)}
    assert envoyeur.pretes(user_id, "alternance")[0]["adresses"] == ["rh@morte.fr"]   # sans DNS
    (p,) = envoyeur.pretes_verifiees(user_id, "alternance", log=lambda m: None)
    assert p["adresses"] == ["contact@itr.com"] and p["raison"] == RAISON_SECOURS
    (p,) = envoyeur.pretes_verifiees(user_id, "alternance", log=lambda m: None)
    assert dns_mx.questions.count(("morte.fr", "MX")) == 1                          # cache


def test_interface_montre_la_raison(alice, dns_mx):
    client, user_id, ident = alice
    dns_mx.domaines["morte.fr"] = {"MX": ("nxdomain", None)}
    envoyeur.pretes_verifiees(user_id, "alternance", log=lambda m: None)
    d = next(p for p in client.get("/api/spontanees/stats").json()["prochaines"] if p["id"] == ident)["destinataire"]
    assert d["adresse"] == "contact@itr.com" and d["invalides"] == ["rh@morte.fr"]
    assert d["raisons_invalides"] == {"rh@morte.fr": "domaine inexistant (DNS)"}
    js = Path("static/js/spontanees.js").read_text(encoding="utf-8")
    assert "avecRaisons(d.invalides, d.raisons_invalides)" in js


def test_relance_refusee_si_le_domaine_ne_recoit_plus_de_courrier(utilisateur, smtp_simule, dns_mx):
    from boite import relances
    from database.models import Relance
    from shared.erreurs import ErreurUtilisateur
    from tests.test_boite import entreprise
    _, user_id = utilisateur("c@test.fr", prenom="Chloé")
    compte_verifie(smtp_simule, user_id, "chloe@gmail.com")
    eid, _ = entreprise(user_id, "Gamma", ["rh@gamma.fr"], quand=maintenant_utc() - timedelta(days=20))
    (n,) = relances.proposer(user_id, avec_ia=False)
    dns_mx.domaines["gamma.fr"] = {"MX": ("nxdomain", None)}
    avant = len(smtp_simule.messages)
    with pytest.raises(ErreurUtilisateur, match="rh@gamma.fr, domaine inexistant"):
        relances.envoyer(user_id, n["id"], "Bonjour")
    assert len(smtp_simule.messages) == avant
    assert _etat(user_id, "rh@gamma.fr") == ("invalide", V.CODE, V.DOMAINE_INEXISTANT)
    with SessionLocal() as db:
        assert db.query(Relance).one().etat == "proposee"
