"""Distance au domicile et à l'école (D220) : table des communes, lieu des
offres et des entreprises, géocodage du profil, tri et filtre côté API."""

import re

import pytest
import requests

import offres.france_travail as ft
import offres.la_bonne_alternance as lba
from database.candidatures_db import ajouter_candidature, lire_candidature
from database.entreprises_db import ajouter_entreprises, ajouter_entreprises_lba, calculer_stats
from database.profil_db import lire_profil
from shared import geo, geocodage
from shared.erreurs import ErreurUtilisateur
from tests.faux_france_travail import offre as offre_ft
from tests.faux_lba import entreprise as entreprise_lba

NANTERRE = {"latitude": 48.896, "longitude": 2.207, "precision": "commune"}


class FauxGeocodage:
    """Remplace requests.get de shared.geocodage : {adresse: (lon, lat, score)}."""

    def __init__(self, adresses=None, statut=200, panne=False):
        self.adresses, self.statut, self.panne, self.demandes = adresses or {}, statut, panne, []

    def __call__(self, url, params=None, headers=None, timeout=None):
        self.demandes.append(params["q"])
        if self.panne:
            raise requests.ConnectionError("injoignable")
        trouve = self.adresses.get(params["q"])
        features = [] if trouve is None else [{
            "geometry": {"type": "Point", "coordinates": [trouve[0], trouve[1]]},
            "properties": {"label": f"Libellé {params['q']}", "score": trouve[2], "citycode": "75110"}}]

        class R:
            status_code = self.statut

            @staticmethod
            def json():
                return {"features": features}
        return R()


@pytest.fixture
def faux_geocodage(monkeypatch):
    def poser(**kw):
        faux = FauxGeocodage(**kw)
        monkeypatch.setattr(geocodage.requests, "get", faux)
        return faux
    return poser


# ─── Table des communes et calcul ─────────────────────────────────────────────
def test_table_communes_arrondissements_et_codes_postaux():
    assert geo.centre_commune("75110")["precision"] == "commune"          # Paris 10e
    assert geo.centre_commune("69381") and geo.centre_commune("13201")   # Lyon, Marseille
    assert geo.centre_code_postal("75010") == geo.centre_commune("75110")
    assert geo.centre_code_postal("95000")["precision"] == "approx"      # code postal partagé
    assert geo.centre_departement("92")["precision"] == "approx"
    assert geo.centre_commune("99999") is None and geo.centre_code_postal("abc") is None


def test_haversine_et_texte():
    paris = geo.centre_commune("75056")
    assert 9 < geo.haversine_km(paris, NANTERRE) < 12
    assert geo.haversine_km(paris, paris) == 0
    assert geo.texte_distance(6.4, False) == "6 km"
    assert geo.texte_distance(12.2, True) == "≈ 12 km"
    assert geo.texte_distance(0.4, False) == "moins de 1 km"


def test_distance_au_plus_proche_des_points():
    points = {"domicile": geo.centre_commune("75056"), "ecole": NANTERRE}
    d = geo.distances(geo.centre_commune("92050"), points)
    assert d["depuis"] == "ecole" and d["km"] < 1 and len(d["detail"]) == 2
    assert d["detail"][0]["texte"].endswith("de chez toi")
    assert geo.distances(None, points) is None and geo.distances(NANTERRE, {}) is None


def test_lieu_offre_france_travail_par_ordre_de_preference():
    exact = {"lieuTravail": {"libelle": "92 - Nanterre", "latitude": 48.89, "longitude": 2.2, "commune": "92050"}}
    assert geo.lieu_offre_france_travail(exact) == {"latitude": 48.89, "longitude": 2.2, "precision": "exact"}
    commune = {"lieuTravail": {"libelle": "92 - Nanterre", "commune": "92050"}}
    assert geo.lieu_offre_france_travail(commune) == geo.centre_commune("92050")
    cp = {"lieuTravail": {"libelle": "75 - Paris 10e", "codePostal": "75010"}}
    assert geo.lieu_offre_france_travail(cp) == geo.centre_commune("75110")
    dep = {"lieuTravail": {"libelle": "93 - Seine-Saint-Denis"}}
    assert geo.lieu_offre_france_travail(dep)["precision"] == "approx"
    assert geo.lieu_offre_france_travail({"lieuTravail": {"libelle": "Ile-de-France"}}) is None
    # Coordonnées nulles ou absurdes : ignorées
    nul = {"lieuTravail": {"libelle": "92 - Nanterre", "latitude": 0, "longitude": 0, "commune": "92050"}}
    assert geo.lieu_offre_france_travail(nul)["precision"] == "commune"


def test_offre_france_travail_normalisee_avec_son_lieu():
    o = offre_ft(1, dept="92")
    o["lieuTravail"].update({"commune": "92050"})
    n = ft._normaliser_une(o)
    assert (n["precision_lieu"], n["latitude"]) == ("commune", geo.centre_commune("92050")["latitude"])   # centre du référentiel (D245)
    o["lieuTravail"].update({"latitude": 48.9, "longitude": 2.21})
    assert ft._normaliser_une(o)["precision_lieu"] == "exact"


def test_offre_enregistree_puis_lue_avec_son_lieu(utilisateur):
    _, uid = utilisateur("geo@test.fr")
    o = offre_ft(2, dept="92")
    o["lieuTravail"].update({"latitude": 48.9, "longitude": 2.21})
    ajouter_candidature(uid, ft._normaliser_une(o))
    c = lire_candidature(uid, ft._normaliser_une(o)["id"])
    assert c["lieu_geo"] == {"latitude": 48.9, "longitude": 2.21, "precision": "exact"}


def test_offre_ancienne_sans_coordonnees_lue_au_departement(utilisateur):
    _, uid = utilisateur("ancienne@test.fr")
    ajouter_candidature(uid, {"id": "X1", "titre": "T", "lieu": "94 - Créteil"})
    assert lire_candidature(uid, "X1")["lieu_geo"]["precision"] == "approx"
    ajouter_candidature(uid, {"id": "X2", "titre": "T", "lieu": "99 RUE DE LA VERRERIE 75004 PARIS"})
    assert lire_candidature(uid, "X2")["lieu_geo"] == geo.centre_commune("75104")


def test_lba_geopoint_exact():
    n = lba.normaliser_entreprise(entreprise_lba(1))
    assert n["geo"] == geo.centre_commune("75112")    # sans geopoint : code postal 75012 de l'adresse
    brut = entreprise_lba(2)
    brut["workplace"]["location"]["geopoint"] = {"type": "Point", "coordinates": [2.35, 48.85]}
    assert lba.normaliser_entreprise(brut)["geo"] == {"latitude": 48.85, "longitude": 2.35, "precision": "exact"}


# ─── Géocodage du profil ──────────────────────────────────────────────────────
def _profil(client, **rech):
    return client.post("/api/profil", params={"mode": "stage"}, json={"recherche": rech})


def test_adresse_geocodee_une_seule_fois(utilisateur, faux_geocodage):
    client, uid = utilisateur("adr@test.fr")
    faux = faux_geocodage(adresses={"1 rue A Paris": (2.36, 48.87, 0.9)})
    assert _profil(client, adresse_domicile="1 rue A Paris", rayon_km="10").json() == {"ok": True}
    rech = lire_profil(uid, mode="stage")["recherche"]
    assert rech["points_depart"]["domicile"]["latitude"] == 48.87 and rech["rayon_km"] == 10
    # Même adresse (espaces en plus) : pas de nouvelle demande
    assert _profil(client, adresse_domicile="  1 rue A   Paris ", rayon_km="10").json() == {"ok": True}
    assert faux.demandes == ["1 rue A Paris"]
    # Adresse vidée : point retiré
    _profil(client, adresse_domicile="")
    assert "points_depart" not in lire_profil(uid, mode="stage")["recherche"]


def test_adresse_inconnue_refusee_rien_ecrit(utilisateur, faux_geocodage):
    client, uid = utilisateur("inc@test.fr")
    faux_geocodage(adresses={"vague": (2.3, 48.8, 0.2)})
    r = _profil(client, adresse_ecole="vague", rayon_km="10")
    assert r.status_code == 400 and "L'adresse de ton école" in r.json()["erreur"]
    assert lire_profil(uid, mode="stage") == {} or "rayon_km" not in lire_profil(uid, mode="stage")["recherche"]


def test_service_injoignable_message_clair(faux_geocodage):
    faux_geocodage(panne=True)
    with pytest.raises(ErreurUtilisateur, match="ne répond pas"):
        geocodage.geocoder("1 rue A")
    faux_geocodage(statut=503)
    with pytest.raises(ErreurUtilisateur, match="503"):
        geocodage.geocoder("1 rue A")


def test_points_gardes_si_le_formulaire_ne_les_envoie_pas(utilisateur, faux_geocodage):
    client, uid = utilisateur("garde@test.fr")
    faux = faux_geocodage(adresses={"2 rue B": (2.2, 48.9, 0.8)})
    _profil(client, adresse_ecole="2 rue B")
    _profil(client, rayon_km="5")                  # recherche sans les adresses
    assert lire_profil(uid, mode="stage")["recherche"]["points_depart"]["ecole"]["libelle"] == "Libellé 2 rue B"
    assert faux.demandes == ["2 rue B"]


def test_rayon_hors_liste_retire():
    from shared.criteres import normaliser_recherche
    assert "rayon_km" not in normaliser_recherche({"rayon_km": "7"})
    assert normaliser_recherche({"rayon_km": "20"})["rayon_km"] == 20


# ─── API : distance des offres et des entreprises ─────────────────────────────
def test_api_offres_et_reglage_distance(utilisateur, faux_geocodage):
    client, uid = utilisateur("api@test.fr")
    faux_geocodage(adresses={"Nanterre": (2.207, 48.896, 0.9)})
    _profil(client, adresse_domicile="Nanterre", rayon_km="10")
    o = offre_ft(3, dept="92")
    o["lieuTravail"].update({"commune": "92050"})
    ajouter_candidature(uid, ft._normaliser_une(o), mode="stage")
    ajouter_candidature(uid, {"id": "SANS", "titre": "T", "lieu": "Ile-de-France"}, mode="stage")
    offres = {x["id"]: x for x in client.get("/api/candidatures", params={"mode": "stage"}).json()}
    proche = offres[ft._normaliser_une(o)["id"]]["distance"]
    assert proche["texte"] == "moins de 1 km" and proche["depuis"] == "domicile"
    assert offres["SANS"]["distance"] is None and "lieu_geo" not in offres["SANS"]
    reglage = client.get("/api/distance", params={"mode": "stage"}).json()
    assert reglage == {"rayon_km": 10, "points": {"domicile": "Libellé Nanterre"}}
    # Autre mode : ses propres réglages
    assert client.get("/api/distance", params={"mode": "job"}).json() == {"rayon_km": None, "points": {}}


def test_api_offres_sans_point_de_depart(utilisateur):
    client, uid = utilisateur("sanspoint@test.fr")
    ajouter_candidature(uid, {"id": "A", "titre": "T", "lieu": "92 - Nanterre"}, mode="stage")
    assert client.get("/api/candidatures", params={"mode": "stage"}).json()[0]["distance"] is None


def test_entreprises_avec_distance(utilisateur, faux_geocodage):
    client, uid = utilisateur("ent@test.fr")
    faux_geocodage(adresses={"Nanterre": (2.207, 48.896, 0.9)})
    _profil(client, adresse_domicile="Nanterre")
    ajouter_entreprises(uid, [{"nom": "Sirene SA", "siret": "12345678900011", "siren": "123456789",
                               "ville": "NANTERRE", "code_postal": "92000", "departement": "92",
                               "code_commune": "92050", "geo": geo.centre_commune("92050")},
                              {"nom": "Ancienne", "siret": "98765432100011", "siren": "987654321",
                               "ville": "CRETEIL", "code_postal": "94000", "departement": "94"}], mode="stage")
    brut = entreprise_lba(5, cp="75012")
    brut["workplace"]["location"]["geopoint"] = {"coordinates": [2.39, 48.84]}
    ajouter_entreprises_lba(uid, [lba.normaliser_entreprise(brut)], mode="stage")
    par_nom = {e["nom"]: e["distance"] for e in calculer_stats(uid, "stage")["prochaines"]}
    assert par_nom["Sirene SA"]["texte"] == "moins de 1 km"
    assert par_nom["Ancienne"]["texte"].endswith("km")        # d'après le code postal, sans coordonnées en base
    assert any(d and not d["approx"] and d["km"] > 5 for d in par_nom.values())   # LBA, geopoint exact


def test_aucune_regle_d_eligibilite_ne_lit_la_distance():
    """La distance ne décide de rien (D220) : aucun module d'éligibilité ne l'importe."""
    from pathlib import Path
    racine = Path(__file__).resolve().parent.parent
    for f in ("shared/eligibilite.py", "shared/exigences.py", "offres/analyse.py", "offres/analyse_v2.py"):
        texte = (racine / f).read_text(encoding="utf-8")
        assert not re.search(r"shared\.geo\b|shared import geo\b|\blieu_geo\b|\[\"distance\"\]", texte), f
