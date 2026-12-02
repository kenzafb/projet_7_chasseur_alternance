"""Temps de trajet en transports par PRIM (D256) : jeton jamais affiché,
désactivé sans jeton, arrivée à 9 h un mardi ordinaire, cache par couple
départ et arrivée (jamais une erreur ni un quota atteint), plafond du jour,
jamais bloquant, affichage seulement (aucune note). Aucun appel réseau."""

import json
import socket
import types
from datetime import date, datetime, timedelta, timezone

import pytest
import requests

from database.candidatures_db import ajouter_candidature
from database.connexion import SessionLocal
from database.entreprises_db import ajouter_entreprises
from database.models import Candidature, Profil, Trajet
from shared import quotas, trajets

JETON = "jeton-secret-0123456789"
DOMICILE = {"latitude": 48.85661, "longitude": 2.35222, "precision": "exact", "libelle": "chez moi"}
BUREAU = {"latitude": 48.89123, "longitude": 2.23846, "precision": "exact"}


@pytest.fixture(autouse=True)
def sans_reseau(monkeypatch):
    def interdit(*a, **k):
        raise AssertionError("appel réseau")
    monkeypatch.setattr(socket, "create_connection", interdit)
    monkeypatch.setattr(socket.socket, "connect", interdit)


def reponse(statut=200, corps=None, texte=None):
    r = requests.Response()
    r.status_code = statut
    r._content = (texte if texte is not None else json.dumps(corps or {})).encode()
    return r


def journee(minutes, transferts, type_="best", pied=False):
    sections = [{"type": "street_network", "mode": "walking"}] + ([] if pied else [{"type": "public_transport"}])
    return {"type": type_, "duration": minutes * 60, "nb_transfers": transferts, "sections": sections}


class FauxPrim:
    def __init__(self):
        self.appels = []
        self.file = []
        self.defaut = reponse(corps={"journeys": [journee(40, 2, "fastest"), journee(34.5, 1)]})

    def __call__(self, url, params, entetes, delai):
        self.appels.append({"url": url, "params": params, "entetes": entetes})
        r = self.file.pop(0) if self.file else self.defaut
        if isinstance(r, BaseException):
            raise r
        return r


@pytest.fixture
def prim(monkeypatch):
    faux = FauxPrim()
    monkeypatch.setattr(trajets, "_obtenir", faux)
    monkeypatch.setenv("PRIM_API_KEY", JETON)
    return faux


@pytest.fixture
def alice(utilisateur):
    client, uid = utilisateur("a@test.fr", prenom="Alice")
    client.post("/api/profil?mode=stage", json={"prenom": "Alice"})
    with SessionLocal() as db:
        p = db.query(Profil).filter_by(user_id=uid, mode="stage").one()
        p.recherche = {**(p.recherche or {}), "points_depart": {"domicile": DOMICILE}}
        db.commit()
    return client, uid


def _calc(uid, **k):
    return trajets.Calculateur(uid, DOMICILE, aujourd_hui=date(2026, 12, 2), dormir=lambda s: None, **k)


# ─── Mardi ordinaire ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("apres, attendu", [
    (date(2026, 12, 2), date(2026, 12, 8)),
    (date(2026, 12, 8), date(2026, 12, 15)),                  # strictement après
    (date(2026, 12, 16), date(2027, 1, 12)),                  # pas entre le 20 décembre et le 5 janvier
    (date(2026, 7, 8), date(2026, 7, 21)),                    # 14 juillet férié
    (date(2026, 7, 29), date(2026, 9, 1)),                    # pas en août
])
def test_mardi_ordinaire(apres, attendu):
    assert trajets.mardi_ordinaire(apres) == attendu and attendu.weekday() == 1


# ─── Appel ───────────────────────────────────────────────────────────────────

def test_requete_et_lecture(prim, alice):
    _, uid = alice
    r = _calc(uid).calculer(BUREAU)
    assert r == {"minutes": 35, "correspondances": 1, "a_pied": False}          # « best », minute entamée
    (a,) = prim.appels
    assert a["url"] == "https://prim.iledefrance-mobilites.fr/marketplace/v2/navitia/journeys"
    assert a["params"] == {"from": "2.3522;48.8566", "to": "2.2385;48.8912", "datetime": "20261208T0900",
                           "datetime_represents": "arrival"}
    assert a["entetes"]["apikey"] == JETON and JETON not in json.dumps(a["params"]) + a["url"]
    assert trajets.lire(uid, DOMICILE, [BUREAU]) == [{"minutes": 35, "correspondances": 1, "a_pied": False,
                                                      "approx": False, "texte": "35 min, 1 correspondance"}]


def test_a_pied_et_aucun_trajet(prim, alice):
    _, uid = alice
    prim.file = [reponse(corps={"journeys": [journee(12, 0, "non_pt_walk", pied=True)]}),
                 reponse(404, {"error": {"id": "no_solution", "message": "no solution"}})]
    calc = _calc(uid)
    proche = {"latitude": 48.86, "longitude": 2.35, "precision": "commune"}
    calc.calculer(proche)
    calc.calculer(BUREAU)
    assert [t["texte"] for t in trajets.lire(uid, DOMICILE, [proche, BUREAU])] == [
        "≈ 12 min à pied", "pas de trajet en transports"]                        # « aucun trajet » : un résultat


@pytest.mark.parametrize("panne", [
    reponse(500, texte="erreur"), reponse(200, texte="pas du json"), reponse(200, {"journeys": []}),
    reponse(404, {"error": {"id": "date_out_of_bounds"}}), requests.ConnectionError("hors ligne"),
])
def test_erreur_jamais_en_cache(prim, alice, panne):
    _, uid = alice
    prim.file = [panne]
    calc = _calc(uid)
    assert calc.calculer(BUREAU) is None and calc.echecs == 1 and not calc.arret
    assert trajets.lire(uid, DOMICILE, [BUREAU]) == [None]
    assert calc.calculer(BUREAU)["minutes"] == 35                                # redemandé ensuite


@pytest.mark.parametrize("statut, raison", [(429, "quota PRIM atteint"), (401, "jeton PRIM refusé"),
                                            (403, "jeton PRIM refusé")])
def test_quota_ou_jeton_refuse_arrete_sans_cache(prim, alice, statut, raison, caplog):
    _, uid = alice
    prim.file = [reponse(statut, {"message": f"apikey {JETON} invalide"})]
    calc = _calc(uid)
    assert calc.calculer(BUREAU) is None and calc.arret.startswith(raison)
    assert calc.calculer({"latitude": 48.8, "longitude": 2.3, "precision": "exact"}) is None
    assert len(prim.appels) == 1                                                  # plus d'appel après l'arrêt
    assert trajets.lire(uid, DOMICILE, [BUREAU]) == [None]
    assert quotas.etat("prim")["epuise"] is (statut == 429)
    assert JETON not in caplog.text and JETON not in calc.arret


def test_plafond_du_jour(prim, alice, monkeypatch):
    _, uid = alice
    monkeypatch.setenv("PRIM_PLAFOND_JOUR", "2")
    calc = _calc(uid)
    for i in range(4):
        calc.calculer({"latitude": 48.8 + i / 100, "longitude": 2.3, "precision": "exact"})
    assert len(prim.appels) == 2 and calc.arret == "plafond du jour atteint"


def test_espacement_des_appels(prim, alice):
    _, uid = alice
    pauses = []
    calc = trajets.Calculateur(uid, DOMICILE, aujourd_hui=date(2026, 12, 2), dormir=pauses.append,
                               horloge=lambda: 100.0)
    for i in range(3):
        calc.calculer({"latitude": 48.8 + i / 100, "longitude": 2.3, "precision": "exact"})
    assert pauses == [0.25, 0.25]


def test_cache_perime_apres_90_jours(prim, alice):
    _, uid = alice
    _calc(uid).calculer(BUREAU)
    with SessionLocal() as db:
        db.query(Trajet).update({"calcule_le": datetime.now(timezone.utc) - timedelta(days=91)})
        db.commit()
    assert trajets.lire(uid, DOMICILE, [BUREAU]) == [None]


# ─── Sans jeton : désactivé ──────────────────────────────────────────────────

def test_sans_jeton_rien(alice, monkeypatch):
    _, uid = alice
    faux = FauxPrim()
    monkeypatch.setattr(trajets, "_obtenir", faux)
    logs = []
    assert trajets.calculer_manquants(uid, ["stage"], logs.append) == {"calcules": 0, "echecs": 0, "restants": 0,
                                                                       "arret": ""}
    assert faux.appels == [] and logs == [] and not trajets.actif()


# ─── Ce qu'il reste à calculer, étape de la campagne ─────────────────────────

def _offre(uid, ref, lat, lon, precision="exact", **colonnes):
    ajouter_candidature(uid, {"id": ref, "titre": ref, "entreprise": "E", "lien": "", "statut": "nouveau"}, mode="stage")
    with SessionLocal() as db:
        db.query(Candidature).filter_by(user_id=uid, ref_offre=ref).update(
            {"latitude": lat, "longitude": lon, "precision_lieu": precision, **colonnes})
        db.commit()


def test_a_calculer_et_campagne(prim, alice):
    _, uid = alice
    _offre(uid, "O1", 48.89123, 2.23846)
    _offre(uid, "O2", 48.89124, 2.23847)                                         # même point arrondi : une fois
    _offre(uid, "O3", 48.70, 2.10, eligible=False)
    _offre(uid, "O4", 48.71, 2.11, statut="archive")
    _offre(uid, "O5", 48.72, 2.12, precision="approx")                           # centre de département : non
    ajouter_entreprises(uid, [{"siret": "11111111100011", "nom": "Acme",
                               "geo": {"latitude": 48.80, "longitude": 2.40, "precision": "exact"}}], mode="stage")
    domicile, manquants = trajets.a_calculer(uid, ["stage"])
    assert domicile == DOMICILE and [trajets.cle(x) for x in manquants] == ["48.8912,2.2385", "48.8000,2.4000"]
    logs = []
    bilan = trajets.calculer_manquants(uid, ["stage"], logs.append, dormir=lambda s: None)
    assert bilan == {"calcules": 2, "echecs": 0, "restants": 0, "arret": ""} and len(prim.appels) == 2
    assert logs == ["Trajets : 2 calculés, 0 en échec"]
    assert trajets.a_calculer(uid, ["stage"])[1] == []                           # en cache : plus rien
    trajets.calculer_manquants(uid, ["stage"], logs.append)
    assert len(prim.appels) == 2


def test_duree_bornee_et_reste_pour_la_prochaine_fois(prim, alice):
    _, uid = alice
    for i in range(3):
        _offre(uid, f"O{i}", 48.80 + i / 100, 2.30)
    temps = iter([0, 0, 0, 5, 5, 5, 99, 99, 99, 99])
    bilan = trajets.calculer_manquants(uid, ["stage"], fin=10, horloge=lambda: next(temps), dormir=lambda s: None)
    assert bilan["calcules"] >= 1 and bilan["restants"] == 3 - bilan["calcules"]


def test_jamais_bloquant(prim, alice, monkeypatch):
    _, uid = alice
    monkeypatch.setattr(trajets, "a_calculer", lambda *a: 1 / 0)
    logs = []
    assert trajets.calculer_manquants(uid, ["stage"], logs.append)["arret"] == "erreur ZeroDivisionError"
    from spontanees import campagne
    monkeypatch.setattr(trajets, "calculer_manquants", lambda *a, **k: 1 / 0)
    faux = types.SimpleNamespace(arret=False, hors_ligne=False, user_id=uid, modes=["stage"], log=logs.append)
    campagne.Campagne._trajets(faux)                                              # ne lève pas
    assert logs[-1] == "❌ Trajets : ZeroDivisionError ; la campagne continue"


# ─── Affichage (cache seulement, jamais d'appel depuis une page) ─────────────

def test_affichage_offres_et_spontanees(prim, alice):
    client, uid = alice
    _offre(uid, "O1", 48.89123, 2.23846)
    ajouter_entreprises(uid, [{"siret": "11111111100011", "nom": "Acme",
                               "geo": {"latitude": 48.80, "longitude": 2.40, "precision": "exact"}}], mode="stage")
    (o,) = client.get("/api/candidatures?mode=stage").json()
    assert o["trajet"] is None and prim.appels == []                             # rien en cache : rien calculé
    trajets.calculer_manquants(uid, ["stage"], dormir=lambda s: None)
    (o,) = client.get("/api/candidatures?mode=stage").json()
    assert o["trajet"]["texte"] == "35 min, 1 correspondance" and "score" not in o["trajet"]
    stats = client.get("/api/spontanees/stats?mode=stage").json()
    (e,) = stats["prochaines"]
    assert e["trajet"]["texte"] == "35 min, 1 correspondance"
    assert len(prim.appels) == 2


# ─── Mesure en lecture seule ─────────────────────────────────────────────────

def test_mesure_n_ecrit_rien(prim, alice, monkeypatch):
    _, uid = alice
    _offre(uid, "O1", 48.89123, 2.23846)
    from database.connexion import engine
    monkeypatch.setenv("DATABASE_URL", str(engine.url))
    from scripts import mesurer_trajets
    lignes = []
    assert mesurer_trajets.main(["--utilisateur", str(uid), "--modes", "stage"], sortie=lignes.append) == 0
    texte = "\n".join(lignes)
    assert "35 min, 1 correspondance" in texte and JETON not in texte and "chez moi" not in texte
    with SessionLocal() as db:
        assert db.query(Trajet).count() == 0
    assert quotas.etat("prim")["appels"] == 0
