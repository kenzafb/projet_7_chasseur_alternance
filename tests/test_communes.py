"""Référentiel des communes (D245) : construction depuis l'API Découpage
administratif et les mouvements du COG (données réduites, sans réseau),
homonymes gardés, anciens noms menés à la commune actuelle, table livrée
complète."""

import pytest

from scripts import construire_communes as cc
from shared import geo


def commune(code, nom, dep, cps=(), centre=(2.0, 48.0)):
    return {"code": code, "nom": nom, "codeDepartement": dep, "codesPostaux": list(cps),
            "centre": {"type": "Point", "coordinates": list(centre)} if centre else None}


COMMUNES = [commune("93066", "Saint-Denis", "93", ["93200", "93210", "93380"], (2.3657, 48.9378)),
            commune("77034", "Blandy", "77"), commune("91067", "Blandy", "91"),
            commune("77406", "Saint-Denis-lès-Rebais", "77"),
            commune("75056", "Paris", "75", ["75010"]), commune("97411", "Saint-Denis", "974")]
ARRONDISSEMENTS = [commune("75110", "Paris 10e Arrondissement", "75", ["75010"])]
DEPARTEMENTS = [{"code": "93", "nom": "Seine-Saint-Denis"}, {"code": "77", "nom": "Seine-et-Marne"}]
MOUVEMENTS = ('"MOD","DATE_EFF","TYPECOM_AV","COM_AV","TNCC_AV","NCC_AV","NCCENR_AV","LIBELLE_AV","TYPECOM_AP","COM_AP",'
              '"TNCC_AP","NCC_AP","NCCENR_AP","LIBELLE_AP"\n'
              '"32","2025-01-01","COM","93059","0","X","X","Pierrefitte-sur-Seine","COM","93066","0","X","X","Saint-Denis"\n'
              '"32","2025-01-01","COM","93059","0","X","X","Pierrefitte-sur-Seine","COMD","93059","0","X","X","Pierrefitte"\n'
              '"10","1990-01-01","COM","77034","0","X","X","Vieux Blandy","COM","77034","0","X","X","Blandy"\n')


def test_construction_homonymes_anciens_noms_et_codes_postaux():
    t = cc.construire(COMMUNES, ARRONDISSEMENTS, DEPARTEMENTS, MOUVEMENTS)
    assert t["noms_idf"]["saint denis"] == ["93066"]                       # pas la Réunion, pas écrasé
    assert t["noms_idf"]["saint denis les rebais"] == ["77406"]
    assert t["noms_idf"]["blandy"] == ["77034", "91067"]                     # homonymes gardés
    assert t["noms_idf"]["pierrefitte sur seine"] == ["93066"]               # ancien nom → commune actuelle
    assert "vieux blandy" not in t["noms_idf"]                                # avant 2000 : ignoré
    assert t["noms_idf"]["paris 10e"] == ["75110"]
    assert t["codes_postaux"]["75010"] == ["75110"]                          # l'arrondissement, pas Paris
    assert t["codes_postaux"]["93380"] == ["93066"]
    assert t["communes"]["97411"][2] == "974" and t["noms_departements"]["seine saint denis"] == "93"


def test_une_commune_sans_centre_fait_echouer_la_construction():
    with pytest.raises(ValueError, match="sans centre"):
        cc.construire([*COMMUNES, commune("12218", "Conques-en-Rouergue", "12", centre=None)], [], DEPARTEMENTS)


def test_table_livree_complete():
    t = geo.table()
    idf = [c for c, v in t["communes"].items() if v[2] in {"75", "77", "78", "91", "92", "93", "94", "95"}]
    assert len(idf) == 1266 + 20                                              # communes du COG 2026 + arrondissements de Paris
    assert len(t["communes"]) >= 34_900 and {"12218", "14581", "15171", "49126", "69114"} <= t["communes"].keys()
    assert t["noms_idf"]["saint denis"] == ["93066"] and t["noms_idf"]["saint denis les rebais"] == ["77406"]
    assert sum(len(v) for k, v in t["noms_idf"].items() if not k.startswith("paris ")) >= 1266


@pytest.mark.parametrize("texte,attendu", [
    ("Saint-Denis", ("93", "93066")), ("Saint-Denis (93)", ("93", "93066")),
    ("Pierrefitte-sur-Seine", ("93", "93066")), ("Saint-Denis-lès-Rebais", ("77", "77406")),
    ("Blandy", ("IDF", "")), ("Blandy (91)", ("91", "91067")), ("Évry", ("91", "91228")),
])
def test_situer_saint_denis_homonymes_et_anciens_noms(texte, attendu):
    s = geo.situer_texte(texte)
    assert (s["departement"], s["commune"]) == attendu
    assert (s["lieu"] is None) == (attendu[0] == "IDF")                      # homonyme sans département : pas de centre inventé
