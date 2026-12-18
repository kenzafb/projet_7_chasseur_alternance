"""D277 : verrou IA commun à l'application, au planificateur, à la campagne
et au relevé. Entre processus (flock), rendu si son processus plante ;
attente longue pour un traitement de fond, courte pour une page de
l'interface, qui répond alors un message clair (jamais de page bloquée)."""

import signal
import subprocess
import sys
import threading
import time

import pytest

import shared.ia as ia_mod
from shared import config
from shared.ia import IAOccupee, appeler_ia, attente_verrou

TENIR = ("import fcntl, sys, time\n"
         "f = open(sys.argv[1], 'a')\n"
         "fcntl.flock(f, fcntl.LOCK_EX)\n"
         "print('pris', flush=True)\n"
         "time.sleep(float(sys.argv[2]))\n")


@pytest.fixture
def autre_processus():
    """Lance un autre processus qui tient le verrou « ia » pendant `duree` s."""
    lances = []

    def lancer(duree=30.0):
        config.VERROUS_DIR.mkdir(parents=True, exist_ok=True)
        p = subprocess.Popen([sys.executable, "-c", TENIR, str(config.VERROUS_DIR / "ia.lock"), str(duree)],
                             stdout=subprocess.PIPE, text=True)
        assert p.stdout.readline().strip() == "pris"
        lances.append(p)
        return p

    yield lancer
    for p in lances:
        if p.poll() is None:
            p.kill()
        p.wait()


MESSAGES = [{"role": "user", "content": "Bonjour"}]


def test_libre_l_appel_passe(ia):
    assert appeler_ia(MESSAGES, usage="lettre") and len(ia.appels) == 1


def test_tenu_par_un_autre_processus_ia_occupee(ia, autre_processus):
    autre_processus()
    debut = time.monotonic()
    with attente_verrou(0.3), pytest.raises(IAOccupee) as exc:
        appeler_ia(MESSAGES, usage="lettre")
    assert time.monotonic() - debut < 3 and ia.appels == []           # rien n'est envoyé à l'IA
    assert "occupée" in str(exc.value) and "réessaie" in str(exc.value)


def test_un_traitement_de_fond_attend_son_tour(ia, autre_processus):
    autre_processus(duree=0.8)
    debut = time.monotonic()
    with attente_verrou(20):
        assert appeler_ia(MESSAGES, usage="lettre")
    assert 0.5 < time.monotonic() - debut < 10 and len(ia.appels) == 1


def test_processus_plante_verrou_rendu(ia, autre_processus):
    p = autre_processus()
    p.send_signal(signal.SIGKILL)
    p.wait()
    with attente_verrou(2):
        assert appeler_ia(MESSAGES, usage="lettre") and len(ia.appels) == 1


def test_verrou_rendu_apres_l_appel_et_apres_une_erreur(ia):
    from shared.verrous import Verrou
    appeler_ia(MESSAGES, usage="lettre")
    v = Verrou("ia")
    assert v.prendre()
    v.liberer()
    ia.reponse = None
    import httpx
    ia.file = [httpx.Response(404, json={"error": "model not found"})]
    with pytest.raises(ia_mod.ErreurIABloquante):
        appeler_ia(MESSAGES, usage="lettre", tentatives=1)
    assert v.prendre() and not ia_mod.verrou.locked()
    v.liberer()


def test_un_fil_qui_attend_ne_bloque_pas_les_pages(ia):
    """Un pipeline du même processus tient le verrou : une page n'attend que son délai."""
    tenu, fin = threading.Event(), threading.Event()

    def pipeline():
        with ia_mod.verrou:
            tenu.set()
            fin.wait(10)

    t = threading.Thread(target=pipeline)
    t.start()
    tenu.wait(5)
    try:
        debut = time.monotonic()
        with attente_verrou(0.3), pytest.raises(IAOccupee):
            appeler_ia(MESSAGES, usage="lettre")
        assert time.monotonic() - debut < 3
    finally:
        fin.set()
        t.join()


def test_attentes_par_defaut_et_fil_de_fond(monkeypatch):
    monkeypatch.setitem(ia_mod._attente, "defaut", ia_mod.ATTENTE_INTERFACE_S)
    assert ia_mod.attente_actuelle() == ia_mod.ATTENTE_INTERFACE_S
    vu = []
    t = threading.Thread(target=ia_mod.en_fond(lambda: vu.append(ia_mod.attente_actuelle())))
    t.start()
    t.join()
    assert vu == [ia_mod.ATTENTE_FOND_S] and ia_mod.attente_actuelle() == ia_mod.ATTENTE_INTERFACE_S


def test_l_application_attend_peu(monkeypatch):
    import main  # noqa: F401  (l'application règle l'attente de ses pages)
    assert ia_mod._attente["defaut"] == ia_mod.ATTENTE_INTERFACE_S <= 10


def test_page_message_clair_si_occupee(utilisateur, ia, autre_processus, monkeypatch):
    from database.candidatures_db import ajouter_candidature
    from tests.test_contenus import LETTRE_TYPE, PROFIL
    client, uid = utilisateur("a@test.fr", prenom="Alice")
    client.post("/api/profil", json={**PROFIL, "lettre_type": LETTRE_TYPE})
    ajouter_candidature(uid, {"id": "R1", "titre": "Dev", "entreprise": "ACME"})
    monkeypatch.setitem(ia_mod._attente, "defaut", 0.3)
    autre_processus()
    debut = time.monotonic()
    r = client.post("/api/lettre/paragraphe", json={"id": "R1"})
    assert r.status_code == 503 and r.json()["ia_occupee"] is True and "occupée" in r.json()["erreur"]
    assert time.monotonic() - debut < 5


def test_pipelines_de_l_interface_lances_en_fond():
    from pathlib import Path
    racine = Path(__file__).resolve().parent.parent
    for f in ("routes/analyse.py", "routes/spontanees.py", "routes/offres.py"):
        texte = (racine / f).read_text(encoding="utf-8")
        assert "threading.Thread(target=en_fond(lancer)" in texte and "target=lancer," not in texte, f
