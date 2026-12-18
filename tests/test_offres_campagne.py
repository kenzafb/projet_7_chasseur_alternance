"""Offres de la campagne (D249) : recherche et analyse au début de chaque
campagne, budget CAMPAGNE_OFFRES_DUREE_MAX, rien d'envoyé ni de postulé ;
texte_etat montre l'étape. Plus d'alerte Telegram ni de seuil (D268) : les
offres notées sont dans l'onglet Offres. Faux France Travail, faux Jooble,
fausse IA, fausse horloge."""

import json

import pytest

import offres.recherche
from database.candidatures_db import lire_candidature, lire_candidatures
from database.profil_db import lire_profil, sauvegarder_profil
from offres import jooble
from offres.analyse import marquer_non_analysee
from shared import reglages
from tests.conftest import reponse_chat
from tests.test_analyse_v2 import _extraction, _jugement
from tests.test_campagne import FausseHorloge, lancer, monde  # noqa: F401

PARIS_10 = {"latitude": 48.876, "longitude": 2.3624, "precision_lieu": "commune"}
NANTERRE = {"latitude": 48.8924, "longitude": 2.2066, "precision_lieu": "commune"}
MASSY = {"latitude": 48.7309, "longitude": 2.2713, "precision_lieu": "commune"}
DOMICILE = {"latitude": 48.8566, "longitude": 2.3522, "libelle": "Paris"}


def offre(n, titre, lieu="75 - Paris 10e", geo=PARIS_10, source="France Travail"):
    return {"id": f"FT{n}", "titre": titre, "entreprise": f"Acme {n}", "lieu": lieu, "source": source,
            "lien": f"https://candidat.francetravail.fr/offres/recherche/detail/FT{n}",
            "description": f"Stage. {titre}. Missions de développement.", "date_trouvee": None, **geo}


class FauxFT:
    """lancer_recherche simulé : chaque appel écrit le lot suivant (une seule fois)."""

    def __init__(self, *lots):
        self.lots, self.appels = list(lots), []

    def __call__(self, user_id, profil, max_offres=999, on_offre=None, mode="alternance", log_fn=None):
        self.appels.append(mode)
        lot = self.lots.pop(0) if self.lots else []
        lot = lot.get(mode, []) if isinstance(lot, dict) else lot
        for o in lot[:max_offres]:
            on_offre(marquer_non_analysee(dict(o), mode=mode, verbeux=False))
        return lot


@pytest.fixture
def ft(monkeypatch):
    def poser(*lots):
        faux = FauxFT(*lots)
        monkeypatch.setattr(offres.recherche, "lancer_recherche", faux)
        return faux
    return poser


@pytest.fixture
def ia_notes(ia, monde):
    """Fausse IA : extraction neutre ; jugement d'après le titre (TB, BIEN, MOY) ;
    chaque appel prend `minutes` sur la fausse horloge."""
    ia.minutes = 0

    def repondre(corps):
        if (corps.get("format") or {}).get("required") == ["nombre", "mot"]:
            return None                              # test de démarrage du modèle : réponse par défaut
        monde.horloge.dormir(ia.minutes * 60)
        texte = corps["messages"][-1]["content"]
        categorie = "Très bien" if " TB" in texte else "Bien" if " BIEN" in texte else "Moyen"
        champs = (corps.get("format") or {}).get("required") or []
        if "score" in champs:                        # prompt v1 (un appel)
            note = {"Très bien": 9, "Bien": 7, "Moyen": 5}[categorie]
            return reponse_chat(json.dumps({"score": note, "eligible": True, "points_forts": ["Python"],
                                            "points_faibles": [], "domaine": "Web", "resume": "ok",
                                            "niveau_requis": "non_precise", "duree_mois": None,
                                            "date_debut_offre": None, "alternance_seulement": False,
                                            "niveau_exigence": "non_precise"}))
        if "categorie" not in champs:                # prompt v2 : extraction, puis jugement
            return reponse_chat(_extraction())
        return reponse_chat(_jugement(categorie))
    ia.panne = repondre
    return ia


def profil_avec_domicile(m, mode="stage"):
    """Domicile géocodé écrit en base (l'enregistrement du profil le géocoderait par le réseau)."""
    from database.connexion import SessionLocal
    from database.models import Profil
    with SessionLocal() as db:
        p = db.query(Profil).filter_by(user_id=m.uid, mode=mode).one()
        p.recherche = {**(p.recherche or {}), "points_depart": {"domicile": DOMICILE}}
        db.commit()


# ─── Campagne de bout en bout ─────────────────────────────────────────────────
def notees(m, mode="stage"):
    return sorted(o["titre"] for o in lire_candidatures(m.uid, mode=mode) if o["verdict"] != "non_analysee")


def test_campagne_cherche_et_analyse_avant_les_spontanees(monde, ft, ia_notes):
    profil_avec_domicile(monde)
    faux = ft([offre(1, "Stage TB dev web", "92 - Nanterre", NANTERRE), offre(2, "Stage TB data"),
               offre(3, "Stage BIEN réseau"), offre(4, "Stage MOY support"),
               {**offre(5, "Stage TB six mois"), "description": "Stage de 6 mois. Stage TB six mois."}])
    lancer(monde)
    assert lire_candidature(monde.uid, "FT5", mode="stage")["verdict"] == "ineligible"   # règles Python, sans l'IA
    assert not any("six mois" in json.dumps(a) for a in ia_notes.appels)
    assert faux.appels == ["stage"] and len(notees(monde)) == 5
    # Les offres viennent avant les candidatures spontanées ; rien n'est envoyé
    assert monde.journal.index(next(x for x in monde.journal if "Offres : 5 nouvelles, 5 analysées" in x)) < \
        monde.journal.index(next(x for x in monde.journal if "recherche finie" in x))
    assert monde.smtp.messages == []
    assert "offres : 5 nouvelles, 5 analysées" in monde.campagne.texte_etat()
    assert not monde.a_dit("alerte") and not monde.a_dit("🎯")


def test_budget_ecoule_le_reste_a_la_campagne_suivante(monde, ft, ia_notes):
    ia_notes.minutes = 12                    # 12 min par offre (un appel, prompt v1 des tests)
    ft([offre(i, f"Stage TB n{i}") for i in range(5)])
    lancer(monde, duree_offres_min=30)
    analysees = [o for o in lire_candidatures(monde.uid, mode="stage") if o["verdict"] != "non_analysee"]
    assert len(analysees) == 1                                       # stage : 10 min (D277) ; à 12 min : passé
    assert monde.campagne.offres["fin"].endswith("(durée des offres atteinte (10 min))")
    assert monde.campagne.bilan["stage"]["examinees"] >= 0           # les candidatures spontanées ont suivi
    for _ in range(4):
        lancer(monde, duree_offres_min=30)
    assert len(notees(monde)) == 5                                   # le reste aux campagnes suivantes


def test_budget_par_mode(monde):
    """D277 : stage 10 min, job 20, alternance le réglage ; CAMPAGNE_OFFRES_DUREE_MAX au plus."""
    from spontanees.campagne import Campagne, Reglages
    c = Campagne.__new__(Campagne)
    c.reglages = Reglages(duree_offres_min=30)
    assert (c.budget_offres("stage"), c.budget_offres("job"), c.budget_offres("alternance")) == (10, 20, 30)
    c.reglages = Reglages(duree_offres_min=15)
    assert (c.budget_offres("stage"), c.budget_offres("job"), c.budget_offres("alternance")) == (10, 15, 15)


def test_panne_de_source_notee_la_campagne_continue(monde, monkeypatch, ia_notes):
    def en_panne(*a, **k):
        raise ConnectionError("France Travail injoignable")
    monkeypatch.setattr(offres.recherche, "lancer_recherche", en_panne)
    b = lancer(monde)
    assert "stage" in b                                             # les candidatures spontanées ont suivi
    assert monde.campagne.offres["fin"].startswith("0 nouvelles")
    from database import campagnes_db
    assert "Offres stage : recherche interrompue (ConnectionError" in campagnes_db.derniere(monde.uid)["journal"]


def test_jooble_coche_interroge_et_filtre(monde, ft, ia_notes, monkeypatch):
    from tests.test_jooble import FausseJooble, job
    monkeypatch.setenv("JOOBLE_API_KEY", "cle")
    p = lire_profil(monde.uid, mode="stage")
    p["recherche"] = {**(p.get("recherche") or {}), "sources": ["jooble"], "mots_cles_sources": "stage informatique"}
    sauvegarder_profil(monde.uid, p, mode="stage")
    faux = FausseJooble(pages=[[job(1, titre="Stage TB développeur", lieu="Nanterre (92)"),
                                job(2, titre="Stage TB lointain", lieu="Lyon (69)")]])
    monkeypatch.setattr(jooble, "requests", faux)
    ft([])
    lancer(monde)
    assert faux.demandes[0][1]["location"] == "Paris"
    assert notees(monde) == ["Stage TB développeur"]


def test_interface_occupee_partie_offres_passee(monde, ft, ia_notes):
    from shared.pipelines import RECHERCHE
    from shared.verrous import Verrou, nom_pipeline
    faux = ft([offre(1, "Stage TB")])
    v = Verrou(nom_pipeline(RECHERCHE, monde.uid))
    assert v.prendre()
    try:
        lancer(monde)
    finally:
        v.liberer()
    assert faux.appels == [] and notees(monde) == []


def test_desactivee_par_la_duree_zero(monde, ft, ia_notes):
    faux = ft([offre(1, "Stage TB")])
    lancer(monde, duree_offres_min=0)
    assert faux.appels == [] and monde.campagne.offres == {}


def test_etat_montre_l_etape_offres(monde, ft, ia_notes, monkeypatch):
    vus = []
    ft([offre(1, "Stage TB")])
    from spontanees import campagne as C
    vraie = C.Campagne._analyser_offres

    def analyser(self, arret, modes):
        vus.append(self.texte_etat())
        return vraie(self, arret, modes)
    monkeypatch.setattr(C.Campagne, "_analyser_offres", analyser)
    lancer(monde)
    assert "🔎 offres : stage : recherche des offres (1 nouvelles, 0 analysées)" in vus[0]


# ─── Réglage du seuil retiré (D268) ──────────────────────────────────────────
def test_ancien_reglage_du_seuil_oublie(monde):
    assert "seuil_notification_offres" not in reglages.reglages_complets({"seuil_notification_offres": "moyen"})
    r = monde.client.post("/api/reglages?mode=stage", json={"seuil_notification_offres": "moyen"})
    assert r.status_code == 422
    assert "Notifier les offres" not in monde.client.get("/stage").text
