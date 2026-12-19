"""Nom montré et écrit (D285) : marque du site vérifié, sinon enseigne, sinon raison sociale."""
from datetime import timedelta

import pytest

from boite import relances
from database.connexion import SessionLocal
from database.models import Entreprise, Relance
from spontanees.noms_entreprise import nom_retenu
from tests.test_boite import MAINTENANT, entreprise
from tests.test_boite import boite  # noqa: F401  (fixture)
from tests.test_boite_suivi import IL_Y_A_20J, suivi  # noqa: F401  (fixture)


def fiche(commercial, sociale, autres=(), domaine="", verifie=True, detail=""):
    site = {"verifie": verifie, "domaine": domaine, "detail": detail} if domaine or detail else {}
    return {"nom_commercial": commercial, "_extra": {"nom": sociale, "autres_noms": list(autres), "site_verifie": site}}


@pytest.mark.parametrize("e, attendu", [
    (fiche("WEBALLWIN", "CONTENT SQUARE", ["WEBALLWIN"], "contentsquare.com"), ("CONTENT SQUARE", "site")),
    (fiche("HAPSIS", "WAVESTONE", ["HAPSIS"], "wavestone.com"), ("WAVESTONE", "site")),
    (fiche("KONICA MINOLTA BUSINESS SOLUTIONS FRANCE", "KONICA MINOLTA BUSINESS SOLUTIONS FRANCE", ["KONICA MINOLTA"],
           "www.konicaminolta.eu"), ("KONICA MINOLTA", "site")),
    (fiche("BULL", "BULL SAS", [], "bull.com"), ("BULL", "site")),                       # jamais la forme juridique
    (fiche("CEGEDIM SANTE", "CEGEDIM SANTE", ["SOFILOCA"], "cegedim-sante.com"), ("CEGEDIM SANTE", "site")),
    # nom lu dans le titre du site, domaine sans rapport
    (fiche("ZETA", "ALPHA BETA", ["ZETA"], "groupe-ab.fr", detail="« alpha beta » dans le titre du site"),
     ("ALPHA BETA", "site")),
    # site non vérifié, ou sans accord : l'enseigne actuelle
    (fiche("WEBALLWIN", "CONTENT SQUARE", ["WEBALLWIN"], "contentsquare.com", verifie=False), ("WEBALLWIN", "enseigne")),
    (fiche("LEADER HOTELS", "SARL LEADER", [], "exemple-hotels.fr"), ("LEADER HOTELS", "enseigne")),
    # ni site ni enseigne : la raison sociale
    (fiche("", "CONTENT SQUARE"), ("CONTENT SQUARE", "raison_sociale")),
])
def test_nom_retenu(e, attendu):
    assert nom_retenu(e) == attendu


def test_nom_ecarte_cite():
    e = Entreprise(nom_commercial="WEBALLWIN", extra={"nom": "CONTENT SQUARE", "autres_noms": ["WEBALLWIN"],
                                                       "site_verifie": {"verifie": True, "domaine": "contentsquare.com"}})
    assert relances.nom_ecarte_cite(e, "Bonjour, je reviens vers Weballwin au sujet de ma candidature.") == "WEBALLWIN"
    assert relances.nom_ecarte_cite(e, "Bonjour, je reviens vers Content Square.") == ""
    k = Entreprise(nom_commercial="KONICA MINOLTA BUSINESS SOLUTIONS FRANCE",
                   extra={"nom": "KONICA MINOLTA BUSINESS SOLUTIONS FRANCE", "autres_noms": ["KONICA MINOLTA"],
                          "site_verifie": {"verifie": True, "domaine": "konicaminolta.eu"}})
    assert relances.nom_ecarte_cite(k, "chez Konica Minolta Business Solutions France") == ""   # forme longue : gardée


def test_relance_avec_un_ancien_nom_retenue_puis_redigee_a_nouveau(suivi):  # noqa: F811
    uid, _, ia = suivi
    eid, _ = entreprise(uid, "WEBALLWIN", ["rh@contentsquare.com"], quand=IL_Y_A_20J)
    with SessionLocal() as db:
        db.get(Entreprise, eid).extra = {"nom": "CONTENT SQUARE", "autres_noms": ["WEBALLWIN"],
                                         "site_verifie": {"verifie": True, "domaine": "contentsquare.com"}}
        db.commit()
    (n,) = relances.proposer(uid, maintenant=MAINTENANT)
    assert n["nom"] == "CONTENT SQUARE"                                    # le nom donné à l'IA
    assert any("CONTENT SQUARE" in t and "WEBALLWIN" not in t for t in ia.recus if "mail de relance" in t)
    with SessionLocal() as db:                                             # brouillon d'avant, avec l'ancien nom
        db.get(Relance, n["id"]).brouillon = "Bonjour, je me permets de relancer WEBALLWIN."
        db.commit()
    assert relances.a_programmer(uid, "stage", maintenant=MAINTENANT) == []   # jamais envoyée ainsi
    (refaite,) = relances.proposer(uid, maintenant=MAINTENANT + timedelta(hours=1))
    assert refaite["id"] == n["id"]
    with SessionLocal() as db:
        assert "WEBALLWIN" not in db.get(Relance, n["id"]).brouillon.upper()
    assert [x["relance"] for x in relances.a_programmer(uid, "stage", maintenant=MAINTENANT)] == [n["id"]]
