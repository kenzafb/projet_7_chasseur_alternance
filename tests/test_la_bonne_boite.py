"""La Bonne Boîte v2 (D262) : source job avant Sirene, relue dans Sirene
(mêmes filtres), une part égale par département, dédoublonnage par SIRET
et SIREN ; une erreur laisse Sirene prendre la suite. API simulées."""

import pytest

import spontanees.recuperation as fetch
from database.entreprises_db import lire_entreprises
from database.profil_db import sauvegarder_profil
from shared import naf
from spontanees import la_bonne_boite as LBB
from spontanees import parametres_sirene as P
from tests.faux_sirene import FausseSirene, Reponse, siret_sirene
from tests.faux_sirene import etablissement as _etablissement
from tests.test_sirene import Journal


class FausseLBB:
    """Pages de La Bonne Boîte par département ; items dans l'ordre du potentiel."""
    def __init__(self, par_dept, statut=200, jeton=200):
        self.par_dept, self.statut, self.jeton = par_dept, statut, jeton
        self.appels, self.scopes = [], []

    def post(self, url, data=None, **_):
        self.scopes.append((data or {}).get("scope"))
        if self.jeton != 200:
            return Reponse(self.jeton, {"error": "invalid_scope"})
        return Reponse(200, {"access_token": "jeton-lbb", "expires_in": 1499})

    def get(self, url, params=None, headers=None, **_):
        self.appels.append(dict(params))
        if self.statut != 200:
            return Reponse(self.statut, {})
        items = self.par_dept.get(params["department_number"], [])
        n, taille = int(params.get("page", 1)), int(params.get("page_size", 20))
        return Reponse(200, {"hits": len(items), "items": items[(n - 1) * taille:n * taille]})


def etablissement(n, **k):
    return _etablissement(n, naf25="", **k)          # NAF 2025 déduit du code rév. 2


def item(n, potentiel=80.0):
    return {"siret": siret_sirene(n), "company_name": f"Société {n}", "hiring_potential": potentiel}


@pytest.fixture
def apis(monkeypatch):
    monkeypatch.setenv("INSEE_API_KEY", "cle-insee")
    monkeypatch.setenv("FT_CLIENT_ID", "id-ft")
    monkeypatch.setenv("FT_CLIENT_SECRET", "secret-ft")
    monkeypatch.setenv("NOMENCLATURE_NAF", "NAFRev2")
    monkeypatch.setattr(P, "PAUSE_S", 0)
    monkeypatch.setattr(LBB, "PAUSE_S", 0)
    monkeypatch.setattr(LBB, "_jeton", {"valeur": None, "expire": 0.0})

    def brancher(sirene, lbb):
        def get(url, *a, **k):
            return (lbb if url == LBB.URL_RECHERCHE else sirene).get(url, *a, **k)
        monkeypatch.setattr(fetch.requests, "get", get)
        monkeypatch.setattr(LBB.requests, "post", lbb.post)
        return sirene, lbb
    return brancher


def profil_job():
    return {"recherche": {"domaines": ["D", "M", "N"], "secteurs": ["52"],
                          "tailles_spontanees": ["10_49", "50_249", "250_4999", "5000_plus"],
                          "taille_inconnue_spontanees": False, "departements": ["75", "93"]}}


def _jeu():
    """75 : 1..6 utiles, plus des écartées ; 93 : 20..25 utiles."""
    sir = [etablissement(n, naf="81.21Z", cp="75011", tranche="12") for n in range(1, 7)]
    sir += [etablissement(7, naf="81.10Z", cp="75011", tranche="12", categorie_juridique="9110"),    # copropriété
            etablissement(8, naf="88.99B", cp="75011", tranche="12", categorie_juridique="7361"),    # CCAS
            etablissement(9, naf="81.21Z", cp="75011", tranche="NN"),                               # sans salarié
            etablissement(10, naf="56.30Z", cp="75011", tranche="12"),                              # débit de boissons
            etablissement(11, naf="62.02A", cp="75011", tranche="12"),                              # informatique (D227)
            etablissement(12, naf="49.41A", cp="75011", tranche="12"),                              # fret routier
            etablissement(13, naf="81.21Z", cp="92100", tranche="12"),                              # autre département
            etablissement(14, naf="81.21Z", cp="75011", tranche="12", actif=False)]                 # cessée
    sir += [etablissement(n, naf="82.20Z", cp="93200", tranche="21") for n in range(20, 26)]
    sir += [etablissement(n, naf="52.29A", cp="75011", tranche="11") for n in range(40, 44)]       # Sirene seul
    lbb = {"75": [item(n) for n in (7, 8, 9, 10, 11, 12, 13, 14, 1, 2, 3, 4, 5, 6)],
           "93": [item(n) for n in range(20, 26)]}
    return FausseSirene(sir), FausseLBB(lbb)


def _sirens(uid):
    return [int(e["_extra"]["siret"][:9]) for e in lire_entreprises(uid, "job")]


def test_avant_sirene_memes_filtres_part_egale(utilisateur, apis):
    _, uid = utilisateur("j@test.fr", prenom="Jade")
    sirene, lbb = apis(*_jeu())
    sauvegarder_profil(uid, profil_job(), mode="job")
    logs = Journal()
    fetch.main(uid, max_entreprises=6, log_fn=logs, mode="job")
    assert _sirens(uid) == [1, 2, 3, 20, 21, 22]                      # 3 + 3, ordre de La Bonne Boîte
    assert lbb.scopes == ["search office api_labonneboitev2"]
    assert lbb.appels[0]["granddomain"] == ["D", "M", "N"] and lbb.appels[0]["department_number"] == "75"
    assert "Sirene non interrogé" in logs.texte()
    assert all(r["q"].startswith("periode(etatAdministratifEtablissement:A) AND etatAdministratifUniteLegale:A "
                                 "AND siret:(") for r in sirene.recherches)
    e = lire_entreprises(uid, "job")[0]
    assert e["sources"] == ["lbb"] and e["_extra"]["la_bonne_boite"] == {"potentiel": 80.0}
    assert "écartées : 7" in logs.texte()                              # 7 à 13 ; 14, cessée, pas reçue


def test_sirene_complete_et_dedoublonne(utilisateur, apis):
    _, uid = utilisateur("k@test.fr", prenom="Kim")
    apis(*_jeu())
    sauvegarder_profil(uid, profil_job(), mode="job")
    fetch.main(uid, max_entreprises=100, log_fn=Journal(), mode="job")
    s = _sirens(uid)
    assert s[:12] == [1, 2, 3, 4, 5, 6, 20, 21, 22, 23, 24, 25]      # La Bonne Boîte d'abord
    assert set(s[12:]) == {40, 41, 42, 43} and len(s) == len(set(s))   # Sirene ensuite, sans doublon
    assert not {7, 8, 9, 10, 11, 12, 13, 14} & set(s)


@pytest.mark.parametrize("panne", [{"statut": 403}, {"jeton": 400}])
def test_erreur_sirene_prend_la_suite(utilisateur, apis, panne):
    _, uid = utilisateur("l@test.fr", prenom="Lou")
    sirene, lbb = _jeu()
    lbb.statut, lbb.jeton = panne.get("statut", 200), panne.get("jeton", 200)
    apis(sirene, lbb)
    sauvegarder_profil(uid, profil_job(), mode="job")
    logs = Journal()
    fetch.main(uid, max_entreprises=100, log_fn=logs, mode="job")
    assert "La Bonne Boîte non utilisée ce lancement" in logs.texte() and "abonnement" in logs.texte()
    assert {40, 41, 42, 43} <= set(_sirens(uid))


def test_sans_identifiants_non_interrogee(utilisateur, apis, monkeypatch):
    _, uid = utilisateur("n@test.fr", prenom="Noa")
    _, lbb = apis(*_jeu())
    monkeypatch.delenv("FT_CLIENT_SECRET")
    sauvegarder_profil(uid, profil_job(), mode="job")
    logs = Journal()
    fetch.main(uid, max_entreprises=100, log_fn=logs, mode="job")
    assert lbb.appels == [] and "FT_CLIENT_ID ou FT_CLIENT_SECRET absent" in logs.texte()
    assert {40, 41, 42, 43} <= set(_sirens(uid))


def test_hors_job_non_interrogee(utilisateur, apis):
    _, uid = utilisateur("m@test.fr", prenom="Max")
    _, lbb = apis(*_jeu())
    sauvegarder_profil(uid, {"recherche": {"domaines": ["M18"], "departements": ["75"]}}, mode="stage")
    fetch.main(uid, max_entreprises=10, log_fn=Journal(), mode="stage")
    assert lbb.appels == [] and lbb.scopes == []


def test_parametres_et_origine():
    assert LBB.parametres(["D", "M18"]) == {"granddomain": ["D"], "domain": ["M18"]}
    assert LBB.parametres([]) == {}
    assert naf.origines(["lbb"], "81.21Z", "", {})[0]["cle"] == "lbb"
    assert "62.02A" in naf.coeurs_non_choisis(["M"]) and "62.02A" not in naf.coeurs_non_choisis(["M18"])
    r = fetch.reglages_sirene("job")
    assert fetch.ecartee({"naf_rev2": "56.30Z", "taille": "20-49"}, r).startswith("code NAF exclu du job")
    assert fetch.ecartee({"naf_rev2": "49.41A", "taille": "20-49"}, r) and not fetch.ecartee(
        {"naf_rev2": "49.31Z", "taille": "20-49"}, r)


def test_ordre_des_tailles_en_job(utilisateur, apis):
    """D264 : La Bonne Boîte 10 à 249, Sirene 10 à 249, La Bonne Boîte 250 et
    plus, puis le reste ; pages de La Bonne Boîte lues une seule fois."""
    _, uid = utilisateur("o@test.fr", prenom="Oli")
    sir = [etablissement(n, naf="81.21Z", cp="75011", tranche="32") for n in (1, 2)]         # LBB, 250-499
    sir += [etablissement(n, naf="81.21Z", cp="75011", tranche="12") for n in (3, 4)]        # LBB, 20-49
    sir += [etablissement(5, naf="81.21Z", cp="75011", tranche="03")]                        # LBB, 6-9 : reste
    sir += [etablissement(n, naf="52.29A", cp="75011", tranche="11") for n in (40, 41)]      # Sirene, 10-19
    sir += [etablissement(n, naf="52.29A", cp="75011", tranche="41") for n in (50, 51)]      # Sirene, 500-999
    lbb = FausseLBB({"75": [item(n) for n in (1, 2, 3, 4, 5)]})
    _, lbb = apis(FausseSirene(sir), lbb)
    profil = profil_job()
    profil["recherche"].update(departements=["75"], tailles_spontanees=[], taille_inconnue_spontanees=False)
    sauvegarder_profil(uid, profil, mode="job")
    logs = Journal()
    fetch.main(uid, max_entreprises=100, log_fn=logs, mode="job")
    assert _sirens(uid) == [3, 4, 40, 41, 1, 2, 50, 51, 5]
    assert len(lbb.appels) == 1                                         # une page, relue en mémoire
    assert "La Bonne Boîte, 250 salariés et plus : 2 nouvelles" in logs.texte()


def test_ordre_limite_part_egale_par_departement(utilisateur, apis):
    _, uid = utilisateur("p@test.fr", prenom="Pia")
    sir = [etablissement(n, naf="81.21Z", cp="75011", tranche="12") for n in (1, 2)]
    sir += [etablissement(n, naf="81.21Z", cp="93200", tranche="12") for n in (3, 4)]
    sir += [etablissement(n, naf="81.21Z", cp=cp, tranche="32") for n, cp in ((5, "75011"), (6, "93200"))]
    sir += [etablissement(n, naf="52.29A", cp=cp, tranche="11") for n, cp in ((40, "75011"), (41, "93200"))]
    apis(FausseSirene(sir), FausseLBB({"75": [item(5), item(1), item(2)], "93": [item(6), item(3), item(4)]}))
    sauvegarder_profil(uid, profil_job(), mode="job")
    logs = Journal()
    fetch.main(uid, max_entreprises=2, log_fn=logs, mode="job")
    assert _sirens(uid) == [1, 3]                                       # une petite par département
    assert "250 salariés et plus" not in logs.texte()                   # limite atteinte : passe sautée
