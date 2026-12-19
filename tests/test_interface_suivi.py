"""D266 : interface-suivi. Onglet Réponses fondu dans le suivi, « Actualiser
la boîte » en arrière-plan, « Lancer une recherche » (la campagne, sans
envoi) et « Envoyer la sélection » dans Spontanées, routes
inutiles retirées, documentation de l'API en mode développement seulement.
Rien de vrai ne part : SMTP simulé, boîte simulée."""

import time

import pytest

import spontanees.envoi as envoi
from boite.imap import ErreurImap
from database import campagnes_db
from routes import commun
from shared.pipelines import BOITE
from shared.verrous import CAMPAGNE, Verrou, nom_pipeline
from spontanees import campagne as C
from spontanees import campagne_interface
from tests.test_campagne import FausseHorloge, entreprises, lancer, monde  # noqa: F401  (fixture)

MODE = "stage"


def attendre(condition, delai=5.0):
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if condition():
            return True
        time.sleep(0.01)
    raise AssertionError("condition jamais remplie")


@pytest.fixture(autouse=True)
def campagnes_oubliees(monkeypatch):
    """Registre des recherches lancées depuis l'interface, vide à chaque test."""
    monkeypatch.setattr(campagne_interface, "_campagnes", {})


@pytest.fixture
def sans_pause(monkeypatch):
    monkeypatch.setattr(envoi, "PAUSE_ENTRE_MAILS", (0, 0))


# ─── La campagne en validation « interface » : préparation seule ─────────────
def test_validation_interface_prepare_sans_rien_envoyer(monde, monkeypatch):
    def jamais(*_a, **_k):
        raise AssertionError("aucun compte d'envoi n'est exigé pour chercher")
    monkeypatch.setattr(C.envoi, "verifier_avant_envoi", jamais)
    from database.entreprises_db import ajouter_entreprises
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    bilan = lancer(monde, validation="interface")
    assert monde.smtp.messages == []
    assert bilan[MODE]["pretes"] == 3 and bilan[MODE]["validation"] == "à valider dans l'interface"
    assert len(envoi.pretes(monde.uid, MODE)) == 3
    c = campagnes_db.derniere(monde.uid)
    assert c["etat"] == "terminee" and "Rien n'est envoyé : la liste reste dans « Prêtes »." in c["journal"]


def test_validation_interface_acceptee_dans_les_reglages():
    assert C.Reglages(validation="interface").verifier().validation == "interface"


# ─── « Lancer une recherche » depuis Spontanées ──────────────────────────────
@pytest.fixture
def depuis_l_interface(monde, monkeypatch):
    """La route construit la campagne comme en vrai, mais à la fausse horloge du monde."""
    from dataclasses import replace

    def fabriquer(user_id, modes, cible):
        reglages = replace(C.Reglages(cible=cible), validation="interface")
        monde.campagne = C.Campagne(user_id, modes, reglages, horloge=monde.horloge)
        return monde.campagne
    monkeypatch.setattr(campagne_interface, "_fabriquer", fabriquer)
    from database.entreprises_db import ajouter_entreprises
    ajouter_entreprises(monde.uid, entreprises(2), MODE)
    monde.client.mode = MODE
    return monde


def _finie(client):
    attendre(lambda: not client.get("/api/spontanees/campagne").json()["en_cours"])
    return client.get("/api/spontanees/campagne").json()


def test_lancer_une_recherche_remplit_pretes(depuis_l_interface):
    m = depuis_l_interface
    r = m.client.post("/api/spontanees/campagne/lancer", json={"modes": [MODE], "cible": 2})
    assert r.status_code == 200 and r.json()["modes"] == [MODE]
    etat = _finie(m.client)
    assert etat["erreur"] is None and etat["texte"]                      # avancement : texte de la campagne
    d = etat["derniere"]
    assert d["etat"] == "terminee" and d["debut"]
    assert d["resultat"][0].startswith("stage : ") and "2 prêtes" in d["resultat"][0]
    assert m.smtp.messages == []                                         # rien n'est envoyé
    stats = m.client.get("/api/spontanees/stats").json()
    assert [p["nom"] for p in stats["pretes"]] == ["Ent0", "Ent1"] and stats["a_envoyer"] == 2


def test_recherche_refusee_si_une_campagne_tourne(depuis_l_interface):
    verrou = Verrou(CAMPAGNE)
    assert verrou.prendre()
    try:
        r = depuis_l_interface.client.post("/api/spontanees/campagne/lancer", json={"modes": [MODE]})
        assert r.status_code == 400 and "Une campagne tourne déjà" in r.json()["erreur"]
    finally:
        verrou.liberer()


def test_recherche_deja_lancee_refusee_puis_arretee(depuis_l_interface, monkeypatch):
    m = depuis_l_interface
    tenue = __import__("threading").Event()
    vraie = C.Campagne._deroule

    def lente(self):
        tenue.wait(5)
        vraie(self)
    monkeypatch.setattr(C.Campagne, "_deroule", lente)
    assert m.client.post("/api/spontanees/campagne/lancer", json={"modes": [MODE]}).status_code == 200
    r = m.client.post("/api/spontanees/campagne/lancer", json={"modes": [MODE]})
    assert r.status_code == 400 and r.json()["erreur"] == "Ta recherche tourne déjà."
    assert m.client.get("/api/spontanees/campagne").json()["en_cours"] is True
    assert m.client.post("/api/spontanees/campagne/arreter").json()["en_cours"] is True
    tenue.set()
    assert _finie(m.client)["derniere"]["etat"] == "arretee"
    assert m.smtp.messages == []


@pytest.mark.parametrize("corps, code", [({"modes": []}, 422), ({"modes": ["peche"]}, 400),
                                          ({"modes": [MODE], "cible": 0}, 422), ({"modes": [MODE], "cible": 101}, 422),
                                          ({"modes": [MODE], "inconnu": 1}, 422)])
def test_recherche_corps_refuse(utilisateur, corps, code):
    client, _ = utilisateur("a@test.fr", prenom="Ada")
    assert client.post("/api/spontanees/campagne/lancer", json=corps).status_code == code


def test_recherche_d_un_autre_ni_vue_ni_arretee(depuis_l_interface, utilisateur, monkeypatch):
    m = depuis_l_interface
    tenue = __import__("threading").Event()
    vraie = C.Campagne._deroule
    monkeypatch.setattr(C.Campagne, "_deroule", lambda self: (tenue.wait(5), vraie(self)))
    assert m.client.post("/api/spontanees/campagne/lancer", json={"modes": [MODE]}).status_code == 200
    autre, _ = utilisateur("b@test.fr", prenom="Bob")
    assert autre.get("/api/spontanees/campagne").json() == {"en_cours": False, "texte": "", "erreur": None,
                                                            "derniere": None}
    assert autre.post("/api/spontanees/campagne/arreter").json()["en_cours"] is False
    assert m.campagne.arret is False
    tenue.set()
    assert _finie(m.client)["derniere"]["etat"] == "terminee"


# ─── « Envoyer la sélection » ────────────────────────────────────────────────
def _pretes(monde, n=3):
    from database.entreprises_db import ajouter_entreprises
    ajouter_entreprises(monde.uid, entreprises(n), MODE)
    lancer(monde, validation="interface", cible=n)
    monde.client.mode = MODE
    return envoi.pretes(monde.uid, MODE)


def _envoi_fini(monde):
    attendre(lambda: not commun.pipelines.etat("spontanees", monde.uid)["en_cours"])


def test_envoyer_la_selection_seulement(monde, sans_pause):
    pretes = _pretes(monde)
    choisie = pretes[1]
    r = monde.client.post("/api/spontanees/envoyer", json={"ids": [choisie["id"]]})
    assert r.status_code == 200, r.text
    assert r.json()["selection"] == 1 and r.json()["limite"] == 1
    _envoi_fini(monde)
    assert [to for _, _, to, _ in monde.smtp.messages] == [choisie["adresses"]]
    assert [p["id"] for p in envoi.pretes(monde.uid, MODE)] == [pretes[0]["id"], pretes[2]["id"]]


def test_selection_sans_entreprise_prete_refusee(monde, utilisateur):
    _pretes(monde)
    autre, autre_id = utilisateur("b@test.fr", prenom="Bob")
    from database.entreprises_db import ajouter_entreprises, lire_entreprises
    ajouter_entreprises(autre_id, entreprises(1, "Bob"), MODE)
    id_de_bob = lire_entreprises(autre_id, MODE)[0]["_id"]
    for ids in ([], [999999], [id_de_bob]):              # rien, inconnue, celle d'un autre
        r = monde.client.post("/api/spontanees/envoyer", json={"ids": ids})
        assert r.status_code == 400 and "aucune entreprise cochée" in r.json()["erreur"]
    assert monde.smtp.messages == []


def test_sans_selection_l_envoi_reste_celui_d_avant(monde, sans_pause):
    _pretes(monde, 2)
    r = monde.client.post("/api/spontanees/envoyer", json={"limite": 5})
    assert r.status_code == 200, r.text
    _envoi_fini(monde)
    assert len(monde.smtp.messages) == 2


# ─── « Actualiser la boîte » ─────────────────────────────────────────────────
@pytest.fixture
def releve(monkeypatch):
    """Relevé complet simulé : note ses appels, signale ses étapes, rend un bilan."""
    appels = []
    sortie = {"decisions": [{"x": 1}, {"x": 2}], "bilan": {"statuts": 1, "invalidees": 0, "a_renvoyer": [],
                                                          "sans_contact": []},
              "sauvegarde": None, "relances": [{"id": 9}], "alertes": ["Rangement Gmail non fait"], "rangement": None}

    def faux(user_id, *, journal=print, fabrique=None, avec_ia=True, etape=None, **_):
        appels.append({"user_id": user_id})
        etape("Lecture de la boîte (rien n'y est modifié)")
        journal("Boîte : 3 mail(s) correspondant aux critères")
        if isinstance(sortie, Exception):
            raise sortie
        return sortie
    monkeypatch.setattr("boite.lancement.relever_et_appliquer", faux)
    return appels


def _boite_finie(client):
    attendre(lambda: not client.get("/api/boite/etat").json()["en_cours"])
    return client.get("/api/boite/etat").json()


def test_actualiser_la_boite_resume(utilisateur, releve):
    client, uid = utilisateur("a@test.fr", prenom="Ada")
    assert client.post("/api/boite/actualiser").json() == {"status": "démarré"}
    etat = _boite_finie(client)
    assert releve == [{"user_id": uid}]                                 # pour lui seul
    assert etat["erreur"] is None and etat["fini_le"] and etat["etape"] is None
    assert etat["resume"][:3] == ["2 nouveau(x) mail(s) rattaché(s) à une candidature",
                                  "1 statut(s) changé(s), 0 adresse(s) invalidée(s)",
                                  "1 relance(s) proposée(s), à valider dans la liste de l'envoi programmé (rien n'est envoyé)"]
    assert etat["resume"][-1] == "⚠️ Rangement Gmail non fait"
    # les verrous sont rendus : un second relevé peut partir
    assert Verrou(nom_pipeline(BOITE, uid)).prendre() and Verrou(nom_pipeline("spontanees", uid)).prendre()


def test_actualiser_la_boite_erreur_dite(utilisateur, monkeypatch):
    def injoignable(*_a, etape=None, **_k):
        raise ErreurImap("Boîte imap.gmail.com injoignable")
    monkeypatch.setattr("boite.lancement.relever_et_appliquer", injoignable)
    client, _ = utilisateur("a@test.fr", prenom="Ada")
    client.post("/api/boite/actualiser")
    etat = _boite_finie(client)
    assert etat["erreur"] == "Boîte imap.gmail.com injoignable" and etat["resume"] is None


@pytest.mark.parametrize("verrou, texte", [(CAMPAGNE, "Une campagne tourne"),
                                           ("spontanees_{}", "Une recherche ou un envoi de candidatures tourne"),
                                           ("boite_{}", "Relevé de la boîte déjà en cours")])
def test_actualiser_la_boite_refuse_si_occupe(utilisateur, releve, verrou, texte):
    client, uid = utilisateur("a@test.fr", prenom="Ada")
    tenu = Verrou(verrou.format(uid))
    assert tenu.prendre()
    try:
        r = client.post("/api/boite/actualiser")
        assert r.status_code == 400 and texte in r.json()["erreur"]
    finally:
        tenu.liberer()
    assert releve == []
    if verrou == "boite_{}":           # le verrou d'envoi pris au passage est rendu
        assert Verrou(nom_pipeline("spontanees", uid)).prendre()


def test_boite_d_un_autre_jamais_vue(utilisateur, releve):
    a, _ = utilisateur("a@test.fr", prenom="Ada")
    b, _ = utilisateur("b@test.fr", prenom="Bob")
    a.post("/api/boite/actualiser")
    _boite_finie(a)
    assert b.get("/api/boite/etat").json()["resume"] is None


def test_relever_et_appliquer_signale_ses_etapes(utilisateur, monkeypatch):
    _, uid = utilisateur("a@test.fr", prenom="Ada")
    monkeypatch.setattr("boite.releve.relever", lambda *a, **k: {"decisions": [], "alertes": []})
    monkeypatch.setattr("boite.relances.proposer", lambda *a, **k: [])
    monkeypatch.setattr("boite.libelles.ranger_au_fil_de_l_eau", lambda *a, **k: None)
    monkeypatch.setattr("boite.externes.reperer", lambda *a, **k: {"proposees": 0, "alertes": []})
    monkeypatch.setattr("boite.externes.retirer_libelles", lambda *a, **k: {"retires": 0, "notes": 0})
    from boite.lancement import relever_et_appliquer
    etapes = []
    relever_et_appliquer(uid, journal=lambda m: None, etape=etapes.append)
    assert etapes == ["Lecture de la boîte (rien n'y est modifié)",
                      "Actions faites dans Gmail (« Envoyés » en lecture seule)",
                      "Relances proposées (brouillons, rien n'est envoyé)",
                      "Candidatures faites ailleurs (accusés, libellé « À rattacher »)"]


# ─── Pages et routes ─────────────────────────────────────────────────────────
def test_page_sans_onglet_reponses_avec_les_nouveaux_blocs(utilisateur):
    client, _ = utilisateur("a@test.fr", prenom="Ada")
    page = client.get("/stage").text
    assert 'href="#reponses"' not in page and 'data-page-content="reponses"' not in page
    for morceau in ("data-boite-actualiser", "data-suivi-categorie", "data-a-traiter", "data-rep-stats-bloc",
                    "data-campagne-lancer", "data-campagne-mode", "data-tout-cocher", "Envoyer la sélection"):
        assert morceau in page, morceau
    assert "Dernière campagne automatique" not in page
    assert "/static/js/reponses.js" not in page and "/static/js/suivi_reponses.js" in page


@pytest.mark.parametrize("methode, chemin", [("get", "/api/logs"), ("post", "/api/archiver")])
def test_routes_retirees(utilisateur, methode, chemin):
    client, _ = utilisateur("a@test.fr", prenom="Ada")
    assert getattr(client, methode)(chemin, **({"json": {"id": "X"}} if methode == "post" else {})).status_code in (404, 405)


@pytest.mark.parametrize("chemin", ["/docs", "/openapi.json"])
def test_documentation_en_mode_dev_seulement(utilisateur, client, monkeypatch, chemin):
    connecte, _ = utilisateur("a@test.fr", prenom="Ada")
    monkeypatch.delenv("CHASSEUR_DEV", raising=False)
    assert connecte.get(chemin).status_code == 404
    monkeypatch.setenv("CHASSEUR_DEV", "true")
    assert connecte.get(chemin).status_code == 200
    assert client.get(chemin, follow_redirects=False).status_code in (303, 401)   # jamais sans session
