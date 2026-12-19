"""Nom montré (D285) : le nom d'établissement, sauf une ancienne raison sociale
du SIREN ; relances en trois textes fixes, sans nom d'entreprise."""
from datetime import datetime, timezone

import pytest

from boite import regle_relance as R
from boite import relances
from database.connexion import SessionLocal
from database.models import Entreprise, Relance
from database.suivi_db import lire_suivi
from spontanees import noms_entreprise as N
from tests.test_boite import MAINTENANT, entreprise
from tests.test_boite import boite  # noqa: F401  (fixture)
from tests.test_boite_suivi import IL_Y_A_20J, suivi  # noqa: F401  (fixture)


def fiche(commercial, sociale, anciens=None):
    extra = {"nom": sociale, **({"anciens_noms": list(anciens)} if anciens is not None else {})}
    return {"nom_commercial": commercial, "extra": extra}


@pytest.mark.parametrize("e, attendu", [
    (fiche("WEBALLWIN", "CONTENT SQUARE", ["WEBALLWIN"]), ("CONTENT SQUARE", "WEBALLWIN")),   # ancien nom du SIREN
    (fiche("Weballwin", "CONTENT SQUARE", ["WEBALLWIN"]), ("CONTENT SQUARE", "Weballwin")),
    # filiale ou marque, même avec le site du groupe : son nom reste
    (fiche("HAPSIS", "WAVESTONE", ["SOLUCOM"]), ("HAPSIS", "")),
    (fiche("HOSPITALIS", "CEGEDIM", []), ("HOSPITALIS", "")),
    (fiche("SOFILOCA", "CEGEDIM SANTE", []), ("SOFILOCA", "")),
    (fiche("WEBALLWIN", "CONTENT SQUARE"), ("WEBALLWIN", "")),                     # historique pas encore lu
    (fiche("APA DOM", "APADOM", ["APA DOM"]), ("APA DOM", "")),                     # simple ponctuation
    (fiche("UNOFI ASSURANCES", "UNOFI-ASSURANCES", ["UNOFI ASSURANCES"]), ("UNOFI ASSURANCES", "")),
    # jamais une abréviation à la place d'un nom complet
    (fiche("ASSOCIATION CREATION SERVICES PARIS", "ACSP", ["ASSOCIATION CREATION SERVICES PARIS"]),
     ("ASSOCIATION CREATION SERVICES PARIS", "")),
    (fiche("", "CONTENT SQUARE", ["WEBALLWIN"]), ("CONTENT SQUARE", "")),          # sans nom d'établissement
])
def test_nom_montre(e, attendu):
    assert N.noms_montres(e) == attendu


@pytest.mark.parametrize("court, long, attendu", [
    ("ACSP", "ASSOCIATION CREATION SERVICES PARIS", True),
    ("SCALIAN DS", "SCALIAN DIGITAL SYSTEMS", True),
    ("SEWAN", "SEWAN ENTREPRISE", False),            # mots entiers : un raccourci, pas une abréviation
    ("CONTENT SQUARE", "WEBALLWIN", False),
    ("APADOM", "APA DOM", False),
])
def test_abreviation(court, long, attendu):
    assert N.abreviation(court, long) is attendu


class Reponse:
    def __init__(self, statut, corps=None):
        self.status_code, self._corps = statut, corps

    def json(self):
        return self._corps


class FauxSirene:
    def __init__(self, *reponses):
        self.reponses, self.appels = list(reponses), []

    def get(self, url, headers=None, timeout=None, **_):
        self.appels.append((url, headers))
        return self.reponses.pop(0)


PERIODES = {"uniteLegale": {"siren": "503916033", "periodesUniteLegale": [
    {"dateFin": None, "denominationUniteLegale": "CONTENT SQUARE"},
    {"dateFin": "2021-01-13", "denominationUniteLegale": "WEBALLWIN"},
    {"dateFin": "2015-06-30", "denominationUniteLegale": "WEBALLWIN"},
    {"dateFin": "2010-01-01", "denominationUniteLegale": None}]}}


def test_anciens_noms_sirene(monkeypatch):
    monkeypatch.setattr("spontanees.parametres_sirene.ATTENTE_429_S", 0)
    http = FauxSirene(Reponse(200, PERIODES))
    assert N.anciens_noms_sirene("503 916 033", "cle", http) == ["WEBALLWIN"]
    url, entetes = http.appels[0]
    assert url.endswith("/siren/503916033") and entetes["X-INSEE-Api-Key-Integration"] == "cle"   # le SIREN seul
    assert N.anciens_noms_sirene("503916033", "cle", FauxSirene(Reponse(404))) == []
    assert N.anciens_noms_sirene("503916033", "cle", FauxSirene(Reponse(500))) is None              # rien de noté
    assert N.anciens_noms_sirene("503916033", "cle", FauxSirene(Reponse(429), Reponse(200, PERIODES))) == ["WEBALLWIN"]
    assert N.anciens_noms_sirene("123", "cle", FauxSirene()) is None
    assert N.anciens_noms_sirene("503916033", "", FauxSirene()) is None


def test_recuperation_ne_demande_que_les_noms_differents(monkeypatch):
    from spontanees import recuperation
    demandes = []
    monkeypatch.setattr(N, "anciens_noms_sirene", lambda siren, cle: demandes.append(siren) or ["WEBALLWIN"])
    entreprises = {"1": {"siren": "503916033", "nom": "CONTENT SQUARE", "nom_commercial": "WEBALLWIN"},
                   "2": {"siren": "111111111", "nom": "ALPHA", "nom_commercial": "ALPHA"},
                   "3": {"siren": "222222222", "nom": "APADOM", "nom_commercial": "APA DOM"},
                   "4": {"siren": "333333333", "nom": "BETA", "nom_commercial": None},
                   "5": {"siren": "444444444", "nom": "X", "nom_commercial": "Y", "_deja_en_base": True}}
    assert recuperation.noter_anciens_noms(entreprises, "cle", pause_s=0) == 1
    assert demandes == ["503916033"] and entreprises["1"]["anciens_noms"] == ["WEBALLWIN"]


def _nommer(eid, extra):
    with SessionLocal() as db:
        db.get(Entreprise, eid).extra = extra
        db.commit()


def test_suivi_montre_le_nom_actuel_et_garde_l_ancien(suivi):  # noqa: F811
    uid, _, _ = suivi
    eid, _ = entreprise(uid, "WEBALLWIN", ["rh@contentsquare.com"], quand=IL_Y_A_20J)
    hid, _ = entreprise(uid, "HAPSIS", ["rh@hapsis.fr"], quand=IL_Y_A_20J)
    _nommer(eid, {"nom": "CONTENT SQUARE", "anciens_noms": ["WEBALLWIN"]})
    _nommer(hid, {"nom": "WAVESTONE", "anciens_noms": ["SOLUCOM"]})
    lignes = {x["id"]: x for x in lire_suivi(uid, "stage")}
    assert (lignes[str(eid)]["entreprise"], lignes[str(eid)]["ancien_nom"]) == ("CONTENT SQUARE", "WEBALLWIN")
    assert (lignes[str(hid)]["entreprise"], lignes[str(hid)]["ancien_nom"]) == ("HAPSIS", "")
    with SessionLocal() as db:                                         # nom en base inchangé : affichage seulement
        assert db.get(Entreprise, eid).nom_commercial == "WEBALLWIN"


PROFIL = {"prenom": "Alice", "nom": "Martin", "telephone": "06 00 00 00 00", "email": "alice@exemple.fr",
          "date_debut": "2027-02-08", "date_fin": "2027-04-18"}
SIGNATURE = "\n\nCordialement,\nAlice Martin\n06 00 00 00 00\nalice@exemple.fr"
ATTENDUS = {   # textes définitifs (D288), au mot près
    R.SILENCE: "Bonjour,\n\nJe me permets de revenir vers vous au sujet de ma candidature spontanée pour "
               "{demande}, envoyée le 1er décembre 2026.\n\nMa recherche est toujours en cours et votre entreprise "
               "m'intéresse. Vous trouverez à nouveau mon CV en pièce jointe.\n\nJe reste disponible pour un échange.",
    R.ETUDE: "Bonjour,\n\nMerci pour votre réponse au sujet de ma candidature pour {demande}.\n\nAvez-vous pu avancer "
             "sur votre décision ? Je suis toujours disponible et peux vous transmettre tout document utile.",
    R.PLUS_TARD: "Bonjour,\n\nVous m'aviez proposé de vous recontacter à cette période au sujet de ma candidature "
                 "pour {demande}.\n\nMa recherche est toujours en cours. Auriez-vous désormais une possibilité ? "
                 "Vous trouverez à nouveau mon CV en pièce jointe.",
}


def _lu(texte):
    return texte.replace("\u202f", " ").replace("\u00a0", " ").replace("’", "'")


@pytest.mark.parametrize("cas", [R.SILENCE, R.ETUDE, R.PLUS_TARD])
def test_trois_textes_fixes(cas):
    envoye = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
    for mode, demande in (("stage", "un stage du 8 février au 18 avril 2027"),
                          ("alternance", "un contrat en alternance"), ("job", "un emploi")):
        texte = _lu(relances.texte_relance(cas, mode, PROFIL, envoye))
        assert texte == ATTENDUS[cas].replace("{demande}", demande) + SIGNATURE, (cas, mode)


def test_stage_sur_deux_annees():
    texte = relances.texte_relance(R.ETUDE, "stage", {**PROFIL, "date_debut": "2026-12-14"}, None)
    assert "un stage du 14 décembre 2026 au 18 avril 2027." in _lu(texte)


def test_stage_sans_dates_dans_le_profil():
    texte = relances.texte_relance(R.SILENCE, "stage", {"prenom": "Alice", "nom": "Martin"}, None)
    assert "candidature spontanée pour un stage." in texte.replace(" ", " ") and "envoyée le" not in texte


def test_brouillon_de_l_ia_refait_quand_il_est_propose(suivi):  # noqa: F811
    """Les brouillons écrits par l'IA (avec un ancien nom, parfois) sont remis
    au texte fixe de leur cas quand ils sont proposés dans la liste du jour."""
    uid, _, _ = suivi
    eid, _ = entreprise(uid, "WEBALLWIN", ["rh@contentsquare.com"], quand=IL_Y_A_20J)
    _nommer(eid, {"nom": "CONTENT SQUARE", "anciens_noms": ["WEBALLWIN"]})
    (n,) = relances.proposer(uid, maintenant=MAINTENANT)
    with SessionLocal() as db:
        rel = db.get(Relance, n["id"])
        rel.brouillon, rel.brouillon_note = "Bonjour, je me permets de relancer WEBALLWIN.", "ancienne note"
        db.commit()
    (liste,) = relances.a_programmer(uid, "stage", maintenant=MAINTENANT)
    assert liste["nom"] == "CONTENT SQUARE"
    with SessionLocal() as db:
        rel = db.get(Relance, n["id"])
        assert "WEBALLWIN" not in rel.brouillon.upper() and "CONTENT" not in rel.brouillon.upper()
        assert rel.brouillon.startswith("Bonjour,") and rel.brouillon_note == ""


def test_script_contactees_ou_pretes_seulement_au_rythme_de_sirene(utilisateur, monkeypatch, capsys):
    """D288 : --contactees ne demande l'historique que des entreprises
    contactées (un envoi) ou prêtes à envoyer ; une requête toutes les 2 s
    (30 par minute) ; lecture seule sans --appliquer."""
    import scripts.anciens_noms as script
    from database.entreprises_db import ajouter_entreprises
    from spontanees import envoi, parametres_sirene as P, recuperation
    _, uid = utilisateur("a@test.fr")
    contactee, _ = entreprise(uid, "WEBALLWIN", ["rh@cs.fr"])
    ajouter_entreprises(uid, [{"siret": f"S{i}", "nom": "GROUPE", "nom_commercial": f"MARQUE{i}"} for i in (1, 2)],
                        mode="stage")
    with SessionLocal() as db:
        ids = {e.nom_commercial: e.id for e in db.query(Entreprise)}
        for e in db.query(Entreprise):
            e.siren = {"WEBALLWIN": "503916033", "MARQUE1": "111111111", "MARQUE2": "222222222"}[e.nom_commercial]
            e.extra = {**(e.extra or {}), "nom": "CONTENT SQUARE" if e.id == contactee else "GROUPE"}
        db.commit()
    monkeypatch.setattr(envoi, "pretes", lambda u, m: [{"id": ids["MARQUE1"]}] if m == "stage" else [])
    monkeypatch.setattr(recuperation, "_cle", lambda: "cle")
    demandes, pauses = [], []
    monkeypatch.setattr(N, "anciens_noms_sirene",
                        lambda siren, cle: demandes.append(siren) or (["WEBALLWIN"] if siren == "503916033" else []))
    monkeypatch.setattr(script.time, "sleep", pauses.append)
    assert script.main(["--contactees"]) == 0
    assert sorted(demandes) == ["111111111", "503916033"] and pauses == [2.0]     # MARQUE2 : ni contactée ni prête
    sortie = capsys.readouterr().out
    assert "WEBALLWIN → CONTENT SQUARE" in sortie and "MARQUE1 (raison sociale GROUPE)" in sortie
    assert "contactées ou prêtes" in sortie and "Lecture seule" in sortie
    assert P.REQUETES_PAR_MINUTE == 30 and P.PAUSE_UNE_A_UNE_S == 2
    with SessionLocal() as db:
        assert all("anciens_noms" not in (e.extra or {}) for e in db.query(Entreprise))   # rien d'écrit
