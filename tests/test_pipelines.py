"""Pipelines par utilisateur : états, logs et arrêt isolés, un seul pipeline
de chaque type à la fois par utilisateur, logs bornés. Les vrais pipelines
(France Travail, LBA, scraper) sont remplacés par des faux qui attendent."""

import json
import threading
import time

import pytest

import spontanees.recherche_emails
from shared.pipelines import Pipelines, RECHERCHE
from tests.conftest import logs_texte, en_parallele
from routes import commun
import routes.offres as routes_offres


def attendre(condition, delai=5.0):
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if condition():
            return True
        time.sleep(0.01)
    raise AssertionError("condition jamais remplie")


@pytest.fixture
def a_et_b(utilisateur):
    client_a, id_a = utilisateur("a@test.fr", prenom="Alice", nom="A")
    client_b, id_b = utilisateur("b@test.fr", prenom="Bob", nom="B")
    # Une entreprise à scraper chacun : sans elle, le scraper refuse de démarrer
    from database.entreprises_db import ajouter_entreprises
    for uid in (id_a, id_b):
        ajouter_entreprises(uid, [{"siret": "S1", "nom": "ACME"}])
    return client_a, id_a, client_b, id_b


@pytest.fixture
def faux_travaux(monkeypatch):
    """Faux pipelines : écrivent un log à leur nom puis attendent `liberer`
    (ou leur événement d'arrêt). `demarres` : user_id -> Event."""
    liberer = threading.Event()
    demarres = {}
    arretes = set()

    def fausse_recherche(user_id, profil, on_offre=None, mode="alternance", **_):
        commun.pipelines.log(user_id, f"recherche de {user_id}")
        demarres.setdefault(("recherche", user_id), threading.Event()).set()
        liberer.wait(5)

    def faux_scraper(user_id, stop_event=None, log_fn=print, on_progress=None, **_):
        log_fn(f"scraper de {user_id}")
        on_progress(10, f"progression de {user_id}")
        demarres.setdefault(("scraper", user_id), threading.Event()).set()
        fin = time.monotonic() + 5
        while time.monotonic() < fin and not liberer.is_set():
            if stop_event.is_set():
                arretes.add(user_id)
                return
            time.sleep(0.01)

    monkeypatch.setattr(routes_offres, "lancer_recherche", fausse_recherche)
    monkeypatch.setattr(routes_offres, "rechercher_lba", lambda profil, log=print: {"offres": [], "entreprises": [], "requetes": 0})
    monkeypatch.setattr(spontanees.recherche_emails, "main", faux_scraper)
    yield liberer, demarres, arretes
    # Laisser finir les threads AVANT que les faux soient retirés : sinon un
    # thread attardé appellerait le vrai LBA une fois les barrières levées.
    liberer.set()
    attendre(lambda: not any(e["en_cours"] for etats in commun.pipelines._etats.values()
                             for e in etats.values()))


def _demarre(demarres, cle):
    attendre(lambda: cle in demarres)


def test_deux_recherches_en_parallele_isolees(a_et_b, faux_travaux):
    client_a, id_a, client_b, id_b = a_et_b
    liberer, demarres, _ = faux_travaux

    assert client_a.post("/api/recherche").status_code == 200
    assert client_b.post("/api/recherche").status_code == 200
    _demarre(demarres, ("recherche", id_a))
    _demarre(demarres, ("recherche", id_b))

    # Chacun voit son état et ses logs, pas ceux de l'autre
    assert client_a.get("/api/statut_pipelines").json()["recherche"]["en_cours"] is True
    assert client_b.get("/api/statut_pipelines").json()["recherche"]["en_cours"] is True
    logs_a = [l["msg"] for l in json.loads(logs_texte(client_a))]
    logs_b = [l["msg"] for l in json.loads(logs_texte(client_b))]
    assert f"recherche de {id_a}" in logs_a and f"recherche de {id_b}" not in logs_a
    assert f"recherche de {id_b}" in logs_b and f"recherche de {id_a}" not in logs_b

    # Une seule recherche à la fois par utilisateur
    r = client_a.post("/api/recherche")
    assert r.status_code == 400 and "déjà en cours" in r.json()["erreur"]

    liberer.set()
    attendre(lambda: not client_a.get("/api/statut_pipelines").json()["recherche"]["en_cours"])
    attendre(lambda: not client_b.get("/api/statut_pipelines").json()["recherche"]["en_cours"])
    assert client_a.get("/api/statut_pipelines").json()["recherche"]["message"] == "Terminé !"
    assert client_a.post("/api/recherche").status_code == 200   # de nouveau permis


def test_a_ne_peut_pas_arreter_b(a_et_b, faux_travaux):
    client_a, id_a, client_b, id_b = a_et_b
    liberer, demarres, arretes = faux_travaux

    assert client_a.post("/api/spontanees/scraper").status_code == 200
    assert client_b.post("/api/spontanees/scraper").status_code == 200
    _demarre(demarres, ("scraper", id_a))
    _demarre(demarres, ("scraper", id_b))
    assert client_a.post("/api/spontanees/scraper").status_code == 400
    assert client_a.post("/api/spontanees/fetch").status_code == 400   # même type : spontanées

    assert client_a.post("/api/spontanees/stop").json() == {"ok": True, "en_cours": True}
    attendre(lambda: id_a in arretes)
    attendre(lambda: not client_a.get("/api/statut_pipelines").json()["spontanees"]["en_cours"])
    assert client_a.get("/api/statut_pipelines").json()["spontanees"]["message"] == "Arrêté — données sauvegardées"

    # B tourne toujours, avec son propre message, et n'a pas vu l'arrêt de A
    etat_b = client_b.get("/api/statut_pipelines").json()["spontanees"]
    assert etat_b["en_cours"] is True and etat_b["message"] == f"progression de {id_b}"
    assert id_b not in arretes
    assert client_b.get("/api/spontanees/stats").json()["en_cours"] is True
    assert client_a.get("/api/spontanees/stats").json()["en_cours"] is False
    logs_b = [l["msg"] for l in json.loads(logs_texte(client_b))]
    assert not any("Arrêt demandé" in m for m in logs_b)
    assert not any(str(id_a) in m for m in logs_b if "scraper de" in m)

    liberer.set()
    attendre(lambda: not client_b.get("/api/statut_pipelines").json()["spontanees"]["en_cours"])
    assert id_b not in arretes


def test_arret_sans_pipeline_en_cours(a_et_b):
    client_a, _, _, _ = a_et_b
    assert client_a.post("/api/spontanees/stop").json() == {"ok": True, "en_cours": False}
    assert client_a.get("/api/statut_pipelines").json()["spontanees"]["message"] == "Prêt"


def test_recherche_et_spontanees_peuvent_tourner_ensemble(a_et_b, faux_travaux):
    client_a, id_a, _, _ = a_et_b
    _, demarres, _ = faux_travaux
    assert client_a.post("/api/recherche").status_code == 200
    assert client_a.post("/api/spontanees/scraper").status_code == 200
    _demarre(demarres, ("recherche", id_a))
    _demarre(demarres, ("scraper", id_a))


def test_logs_bornes_par_utilisateur():
    p = Pipelines(logs_max=3)
    for i in range(5):
        p.log(1, f"a{i}")
    p.log(2, "b0")
    assert [l["msg"] for l in p.logs(1)] == ["a2", "a3", "a4"]
    assert [l["msg"] for l in p.logs(2)] == ["b0"]
    assert p.logs(3) == []


def test_demarrage_atomique():
    """Vingt demandes simultanées pour le même utilisateur : une seule passe."""
    p = Pipelines()
    acceptes = []
    assert en_parallele(lambda: acceptes.append(p.demarrer(RECHERCHE, 1)), 20) == []
    assert acceptes.count(True) == 1
    assert p.demarrer(RECHERCHE, 2) is True   # un autre utilisateur peut démarrer
