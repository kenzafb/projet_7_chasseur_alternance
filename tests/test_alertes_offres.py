"""Alerte des offres de la campagne (D249) : recherche et analyse au début
de chaque campagne, budget CAMPAGNE_OFFRES_DUREE_MAX, UN message Telegram
groupé des nouvelles offres éligibles au-dessus du seuil du mode, jamais deux
fois, rien d'envoyé ni de postulé ; /etat montre l'étape. Faux France
Travail, faux Jooble, fausse IA, faux Telegram, fausse horloge."""

import json

import pytest

import offres.recherche
from database.candidatures_db import lire_candidature, lire_candidatures
from database.profil_db import lire_profil, sauvegarder_profil, sauvegarder_reglages
from offres import alertes, jooble
from offres.analyse import marquer_non_analysee
from shared import reglages
from tests.conftest import reponse_chat
from tests.test_analyse_v2 import _extraction, _jugement
from tests.test_campagne import FausseHorloge, lancer, monde, plusieurs, une_fois  # noqa: F401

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


def alerte(m):
    return [t for t in m.telegram.messages if t.startswith("🎯")]


# ─── Campagne de bout en bout ─────────────────────────────────────────────────
def test_campagne_cherche_analyse_alerte_au_dessus_du_seuil_une_seule_fois(monde, ft, ia_notes):
    profil_avec_domicile(monde)
    faux = ft([offre(1, "Stage TB dev web", "92 - Nanterre", NANTERRE), offre(2, "Stage TB data"),
               offre(3, "Stage BIEN réseau"), offre(4, "Stage MOY support"),
               {**offre(5, "Stage TB six mois"), "description": "Stage de 6 mois. Stage TB six mois."}])
    lancer(monde)
    assert lire_candidature(monde.uid, "FT5", mode="stage")["verdict"] == "ineligible"   # règles Python, sans l'IA
    assert not any("six mois" in json.dumps(a) for a in ia_notes.appels)
    assert faux.appels == ["stage"]
    (texte,) = alerte(monde)
    lignes = texte.splitlines()
    assert lignes[0] == "🎯 3 nouvelles offres à regarder" and "MOY" not in texte      # seuil Bien par défaut
    titres = [ligne for ligne in lignes if ligne.startswith("• ")]
    assert titres == ["• Stage TB data — Acme 2 (stage)", "• Stage TB dev web — Acme 1 (stage)",   # note, puis distance
                      "• Stage BIEN réseau — Acme 3 (stage)"]
    assert "Très bien · 75 - Paris 10e · 2 km · France Travail" in texte
    assert "https://candidat.francetravail.fr/offres/recherche/detail/FT2" in texte
    assert "Rien n'est envoyé ni postulé" in texte and "Missions de développement" not in texte
    # Les offres viennent avant les candidatures spontanées, et rien n'est envoyé sans clic
    assert monde.telegram.messages.index(texte) < next(i for i, t in enumerate(monde.telegram.messages) if "recherche finie" in t)
    assert monde.smtp.messages == []
    assert "offres : 5 nouvelles, 5 analysées, 3 dans l'alerte" in monde.campagne.texte_etat()
    # Campagne suivante : rien de neuf, aucune alerte, aucune offre deux fois
    lancer(monde)
    assert alerte(monde) == []


def test_seuil_par_mode_moyen_et_desactive(monde, ft, ia_notes):
    sauvegarder_profil(monde.uid, lire_profil(monde.uid, mode="job"), mode="job")
    sauvegarder_reglages(monde.uid, {"seuil_notification_offres": "moyen"}, "stage")
    sauvegarder_reglages(monde.uid, {"seuil_notification_offres": "desactive"}, "job")
    ft({"stage": [offre(1, "Stage MOY support")], "job": [offre(2, "Job TB vendeur temps partiel")]})
    lancer(monde, modes=("stage", "job"))
    (texte,) = alerte(monde)
    assert "Stage MOY support" in texte and "Job TB" not in texte
    sauvegarder_reglages(monde.uid, {"seuil_notification_offres": "tres_bien"}, "job")
    lancer(monde, modes=("stage", "job"))
    assert alerte(monde) == []              # l'offre du job, vue quand l'alerte était désactivée, ne revient pas


def test_budget_ecoule_le_reste_a_la_campagne_suivante(monde, ft, ia_notes):
    ia_notes.minutes = 12                    # 12 min par offre (un appel, prompt v1 des tests)
    ft([offre(i, f"Stage TB n{i}") for i in range(5)])
    lancer(monde, duree_offres_min=30)
    analysees = [o for o in lire_candidatures(monde.uid, mode="stage") if o["verdict"] != "non_analysee"]
    assert len(analysees) == 3                                       # 0, 12, 24 min ; à 36 min : budget passé
    (texte,) = alerte(monde)
    assert texte.startswith("🎯 3 nouvelles offres")
    assert monde.campagne.offres["fin"].endswith("(durée des offres atteinte (30 min))")
    assert monde.campagne.bilan["stage"]["examinees"] >= 0           # les candidatures spontanées ont suivi
    lancer(monde, duree_offres_min=30)
    (texte2,) = alerte(monde)
    assert texte2.startswith("🎯 2 nouvelles offres")                 # le reste, jamais les 3 premières


def test_panne_de_source_notee_la_campagne_continue(monde, monkeypatch, ia_notes):
    def en_panne(*a, **k):
        raise ConnectionError("France Travail injoignable")
    monkeypatch.setattr(offres.recherche, "lancer_recherche", en_panne)
    b = lancer(monde)
    assert "stage" in b and alerte(monde) == []                     # les candidatures spontanées ont suivi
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
    (texte,) = alerte(monde)
    assert "Stage TB développeur" in texte and "Jooble" in texte and "lointain" not in texte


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
    assert faux.appels == [] and alerte(monde) == []


def test_desactivee_par_la_duree_zero(monde, ft, ia_notes):
    faux = ft([offre(1, "Stage TB")])
    lancer(monde, duree_offres_min=0)
    assert faux.appels == [] and monde.campagne.offres == {}


def test_etat_montre_l_etape_offres_avant_et_pendant(monde, ft, ia_notes):
    vus = []
    ft([offre(1, "Stage TB")])

    def repondre(t):
        if not vus:
            vus.append(monde.campagne.texte_etat())
        return []
    lancer(monde, plusieurs(repondre))
    assert "offres" in vus[0]


# ─── Message et marquage ──────────────────────────────────────────────────────
def test_quinze_lignes_au_plus_puis_et_n_autres():
    offres_ = [{"id": i, "mode": "stage", "titre": f"T{i}", "entreprise": "E", "score": 9, "categorie": "Très bien",
                "lieu": "75 - Paris", "km": i, "distance": f"{i} km", "source": "France Travail", "lien": ""}
               for i in range(18)]
    t = alertes.texte(offres_)
    assert t.count("\n• ") == 15 and "… et 3 autres dans l'onglet Offres." in t and "• T15" not in t


def test_telegram_en_panne_offres_gardees(monde, ft, ia_notes):
    ft([offre(1, "Stage TB")])
    lancer(monde, avec_telegram=False)
    assert lire_candidature(monde.uid, "FT1", mode="stage")["verdict"] != "non_analysee"
    assert alertes.notifier(monde.uid, ["stage"], lambda t: False, log=lambda m: None) == 0
    assert alertes.notifier(monde.uid, ["stage"], lambda t: True, log=lambda m: None) == 1
    assert alertes.notifier(monde.uid, ["stage"], lambda t: True, log=lambda m: None) == 0


def test_reglage_du_seuil():
    assert reglages.reglages_complets({})["seuil_notification_offres"] == "bien"
    assert reglages.normaliser_reglages({"seuil_notification_offres": "parfait"}) == {}
    assert reglages.note_minimale_notifiee({"reglages": {"seuil_notification_offres": "tres_bien"}}) == 9
    assert reglages.note_minimale_notifiee({"reglages": {"seuil_notification_offres": "desactive"}}) is None
    assert reglages.note_minimale_notifiee({}) == 7


def test_reglage_par_l_api(monde):
    r = monde.client.post("/api/reglages?mode=stage", json={"seuil_notification_offres": "moyen"})
    assert r.status_code == 200 and r.json()["seuil_notification_offres"] == "moyen"
    assert monde.client.post("/api/reglages?mode=stage", json={"seuil_notification_offres": "x"}).status_code == 422
