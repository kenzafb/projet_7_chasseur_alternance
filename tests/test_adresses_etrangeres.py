"""Adresses d'un autre pays, d'une autre région ou d'une autre langue
(D261) : noms de pays et régions, mots collés, jamais retenues même seules ;
listage en lecture seule des adresses concernées."""

import json
import sqlite3

import pytest

from scripts import lister_adresses_etrangeres as L
from shared.destinataire import RAISON_ETRANGERE, choisir, etrangere
from shared.validation_emails import regles
from spontanees.envoi import adresses_nouvelles


@pytest.mark.parametrize("adresse", [
    "jobs.zambia@ipsos.com", "career.mena@ipsos.com", "careersanz@ipsos.com", "jobsuk@x.com", "ukjobs@x.com",
    "talent.dach@x.com", "recrutement.apac@x.com", "jobs-emea@x.com", "careers.latam@x.com", "rh.nordics@x.com",
    "careers.germany@x.com", "emploi.maroc@x.com", "contact.suisse@almond.eu", "jobs.africa@x.com",
    "info@x.it", "serviceclient@orangebusiness.sn", "contact@digitalcook.ae", "jobs-us@x.com", "sales-us@x.com",
    "kontakt@x.de", "contacto@x.com", "contact-uk@x.com",
])
def test_etrangeres(adresse):
    assert etrangere(adresse)


@pytest.mark.parametrize("adresse", [
    "jobs@x.com", "recrutement@x.com", "rh@x.fr", "stage-it@x.com", "recrutement-it@x.com", "contact-us@x.com",
    "join-us@x.com", "joinus@x.com", "tell.us@x.com", "cm-sales@proofpoint.com", "sa.contact@digitalcook.com",
    "023cc7bc3e074196999eb2168e3f9ca4@all4it.com", "jobs.zambia@ipsos.fr", "careers.france@x.com",
    "jordan.martin@x.com", "maurice.dupont@x.com", "contact@x.co", "jobs@x.io",
])
def test_pas_etrangeres(adresse):
    assert not etrangere(adresse)


def test_liste_figee_sans_prenoms_ni_extensions_generiques():
    r = regles()
    assert not {"jordan", "chad", "georgia", "maurice", "israel"} & r["pays_etrangers"]
    assert not {"co", "io", "ai", "me", "tv", "eu", "fr"} & (r["pays_etrangers"] | r["extensions_etrangeres"])
    assert {"zambia", "anz", "emea", "apac", "latam", "dach", "nordics", "africa", "allemagne", "germany"} <= \
        r["pays_etrangers"]
    assert "it" in r["extensions_etrangeres"] and "it" not in r["pays_etrangers"]


def test_jamais_retenue_meme_seule():
    # Ipsos, 3 décembre : jobs.zambia@ choisie, seule de rang recrutement
    c = choisir(["jobs.zambia@ipsos.com", "careersanz@ipsos.com"])
    assert c["adresse"] is None and c["secours"] == []
    assert c["ecartees"] == [("jobs.zambia@ipsos.com", RAISON_ETRANGERE), ("careersanz@ipsos.com", RAISON_ETRANGERE)]
    c = choisir(["jobs.zambia@ipsos.com", "contact@ipsos.com"])
    assert c["adresse"] == "contact@ipsos.com" and c["secours"] == []        # jamais en secours non plus


def test_exceptions_donnee_confirmee_ou_choisie_a_la_main():
    assert choisir(["jobs.uk@x.com"], donnees=["jobs.uk@x.com"])["adresse"] == "jobs.uk@x.com"
    assert choisir(["jobs.uk@x.com"], confirmees=["jobs.uk@x.com"])["adresse"] == "jobs.uk@x.com"
    assert choisir(["jobs.uk@x.com", "rh@x.com"], choisie="jobs.uk@x.com")["adresse"] == "jobs.uk@x.com"


def test_l_envoi_ne_vise_jamais_une_adresse_etrangere_seule():
    e = {"emails_trouves": ["jobs.zambia@ipsos.com"], "_extra": {}, "validation_emails": {}}
    assert adresses_nouvelles(e, set()) == []
    e["emails_trouves"].append("rh@ipsos.com")
    assert adresses_nouvelles(e, set()) == ["rh@ipsos.com"]


@pytest.fixture
def base_etr(tmp_path):
    chemin = tmp_path / "b.db"
    cx = sqlite3.connect(chemin)
    cx.executescript("""
        CREATE TABLE entreprises (id INTEGER PRIMARY KEY, user_id INTEGER, nom_commercial TEXT, emails_trouves JSON,
                                  extra JSON);
        CREATE TABLE entreprises_modes (entreprise_id INTEGER, mode TEXT, mail_envoye BOOLEAN);
        CREATE TABLE envois (user_id INTEGER, entreprise_id INTEGER, mode TEXT, destinataires JSON, envoye_le TEXT);
        CREATE TABLE emails_contactes (user_id INTEGER, email TEXT, mode TEXT, contacte_le TEXT);
    """)
    lignes = [(1, "IPSOS", ["jobs.zambia@ipsos.com", "careersanz@ipsos.com"], True),
              (2, "SEULE", ["contact-uk@seule.com"], False),          # gardée avant (seule), plus maintenant
              (3, "FRANCE", ["rh@france.fr"], False)]
    for eid, nom, emails, envoye in lignes:
        cx.execute("INSERT INTO entreprises VALUES (?, 1, ?, ?, '{}')", (eid, nom, json.dumps(emails)))
        cx.execute("INSERT INTO entreprises_modes VALUES (?, 'stage', ?)", (eid, int(envoye)))
    cx.execute("INSERT INTO envois VALUES (1, 1, 'stage', '[\"jobs.zambia@ipsos.com\"]', '2026-12-03 08:00:00')")
    cx.execute("INSERT INTO emails_contactes VALUES (1, 'info-italia@g.com', 'stage', '2026-11-26 09:00:00')")
    cx.execute("INSERT INTO emails_contactes VALUES (1, 'jobs.zambia@ipsos.com', 'stage', '2026-12-03 08:00:00')")
    cx.commit()
    cx.close()
    return chemin


def test_listage_en_lecture_seule(base_etr, capsys):
    avant = base_etr.read_bytes()
    assert L.main(["--base", str(base_etr)]) == 0
    sortie = capsys.readouterr().out
    assert base_etr.read_bytes() == avant
    assert "étrangères : 3, dont 2 que la règle d'avant ne voyait pas" in sortie
    assert "careersanz@ipsos.com (IPSOS)" in sortie
    assert "SEULE (stage) : contact-uk@seule.com -> aucun destinataire" in sortie and "1 entreprise(s)" in sortie
    assert "jobs.zambia@ipsos.com : IPSOS (stage), envoyée le 2026-12-03 ; non vue par la règle d'avant" in sortie
    assert "info-italia@g.com : (stage), contactée le 2026-11-26" in sortie
    assert sortie.count("jobs.zambia@ipsos.com :") == 1                     # une fois, par son envoi
