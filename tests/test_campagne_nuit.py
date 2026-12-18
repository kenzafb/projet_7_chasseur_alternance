"""Campagne de nuit et délai de recherche (D258) : échéance repoussée de
chaque minute sans connexion ; lancée avant l'heure de fin de recherche
(07:30), la recherche continue jusqu'à elle (stage d'abord, au moins un
tiers du temps restant pour le job). Fausse horloge."""

from datetime import timedelta
from pathlib import Path

import pytest

from database.entreprises_db import ajouter_entreprises
from spontanees import campagne as C
from tests.test_campagne import FausseHorloge, entreprises, lancer, monde  # noqa: F401

MIN = 60


# ─── Délai : la coupure ne compte pas ────────────────────────────────────────

def test_coupure_non_comptee_dans_la_duree_maximale(monde):
    ajouter_entreprises(monde.uid, entreprises(400), "stage")
    monde.avec_email = lambda nom: False
    debut = monde.horloge.t
    monde.coupures.append((debut + timedelta(minutes=30), debut + timedelta(minutes=96)))   # 1 h 06
    b = lancer(monde, modes=("stage",), max_entreprises=1000)
    s = b["stage"]
    assert s["raison"].startswith("durée maximale atteinte (90 min, coupure de 1 h ")
    assert s["raison"].endswith(" non comptée)")
    assert s["examinees"] >= 85                    # 90 min de recherche réelle, pas 24
    assert s["duree_min"] >= 150


def test_sans_coupure_message_inchange(monde):
    ajouter_entreprises(monde.uid, entreprises(400), "stage")
    monde.avec_email = lambda nom: False
    b = lancer(monde, modes=("stage",), max_entreprises=1000)
    assert b["stage"]["raison"] == "durée maximale atteinte (90 min)"


def test_temps_coupe_cumule_par_le_reseau(monde):
    from shared.reseau import Reseau
    logs = []
    r = Reseau(monde.horloge, logs.append, essai_s=30)
    monde.coupures.append((monde.horloge.t, monde.horloge.t + timedelta(minutes=10)))
    assert r.attendre("essai") and r.secondes_coupees == pytest.approx(600, abs=30)
    assert r.attendre("encore") and r.secondes_coupees == pytest.approx(600, abs=30)   # en ligne : rien de plus


# ─── Nuit : jusqu'à 07:30, stage d'abord, un tiers gardé pour le job ─────────

def test_nuit_stage_puis_job_un_tiers_garde(monde):
    monde.horloge = FausseHorloge(heure=1)
    ajouter_entreprises(monde.uid, entreprises(500), "stage")
    ajouter_entreprises(monde.uid, entreprises(3, "Job"), "job")
    monde.avec_email = lambda nom: nom.startswith("Job")
    b = lancer(monde, validation="auto", modes=("stage", "job"), max_entreprises=1000, duree_offres_min=0)
    s, j = b["stage"], b["job"]
    assert s["raison"].startswith("heure de fin de recherche atteinte (") and "la suite gardée pour job" in s["raison"]
    # Stage : deux tiers des 6 h 30 (01:00 → 07:30), soit jusque vers 05:20
    assert 250 <= s["duree_min"] <= 262 and j["examinees"] == 3 and j["envoyes"] == 3
    assert monde.a_dit("recherche jusqu'à 07:30")


def test_nuit_stage_fini_tot_le_job_a_tout_le_reste(monde):
    monde.horloge = FausseHorloge(heure=1)
    ajouter_entreprises(monde.uid, entreprises(3, "Stage"), "stage")
    ajouter_entreprises(monde.uid, entreprises(500, "Job"), "job")
    monde.avec_email = lambda nom: nom.startswith("Stage")
    b = lancer(monde, modes=("stage", "job"), cible=3, max_entreprises=1000, duree_offres_min=0,
               validation="auto")
    assert b["stage"]["raison"] == "cible atteinte"
    assert b["job"]["raison"] == "heure de fin de recherche atteinte (07:30)"
    assert b["job"]["examinees"] >= 370                                          # ~6 h 25 de recherche (1 min chacune)


def test_lancee_apres_07_30_duree_maximale_par_mode(monde):
    monde.horloge = FausseHorloge(heure=8)
    ajouter_entreprises(monde.uid, entreprises(400), "stage")
    monde.avec_email = lambda nom: False
    b = lancer(monde, modes=("stage",), max_entreprises=1000)
    assert b["stage"]["raison"] == "durée maximale atteinte (90 min)"
    assert not monde.a_dit("recherche jusqu'à")


def test_coupure_la_nuit_repousse_aussi_l_heure_de_fin(monde):
    monde.horloge = FausseHorloge(heure=6)
    ajouter_entreprises(monde.uid, entreprises(400), "stage")
    monde.avec_email = lambda nom: False
    debut = monde.horloge.t
    monde.coupures.append((debut + timedelta(minutes=20), debut + timedelta(minutes=50)))
    b = lancer(monde, modes=("stage",), max_entreprises=1000, duree_offres_min=0)
    assert b["stage"]["raison"].startswith("heure de fin de recherche atteinte (07:30, coupure de ")
    assert b["stage"]["duree_min"] >= 115                                        # 90 min + 30 min de coupure


# ─── Réglages et minuteur ────────────────────────────────────────────────────

def test_reglage_heure_fin_recherche(monkeypatch):
    monkeypatch.setenv("CAMPAGNE_HEURE_FIN_RECHERCHE", "06:45")
    assert C.reglages_env().heure_fin_recherche == "06:45"
    monkeypatch.setenv("CAMPAGNE_HEURE_FIN_RECHERCHE", "7h30")
    with pytest.raises(C.ErreurUtilisateur, match="CAMPAGNE_HEURE_FIN_RECHERCHE"):
        C.reglages_env()


def test_plus_de_minuteur_de_campagne():
    """D274 : la recherche de la nuit est lancée par le planificateur (envoi programmé)."""
    assert not Path("deploy/systemd/chasseur-campagne.timer").exists()


# ─── Relevé de la boîte pendant la nuit (D277) ───────────────────────────────

def _compter_releves(monkeypatch, monde):
    vus = []
    monkeypatch.setattr(C.Campagne, "_relever_boite", lambda self: vus.append(self.horloge.maintenant()))
    return vus


def test_un_seul_releve_vers_6h30_entre_deux_lots(monde, monkeypatch):
    vus = _compter_releves(monkeypatch, monde)
    monde.horloge = FausseHorloge(heure=1)
    ajouter_entreprises(monde.uid, entreprises(500), "stage")
    monde.avec_email = lambda nom: False
    lancer(monde, modes=("stage",), max_entreprises=1000, duree_offres_min=0)
    assert len(vus) == 2                                   # au lancement, puis un seul vers 6:30
    assert vus[1].strftime("%H:%M") >= "06:30" and vus[1].strftime("%H:%M") < "06:40"
    assert monde.a_dit("Relevé de la boîte de la nuit, entre deux lots")


def test_pas_de_releve_de_nuit_hors_de_la_nuit(monde, monkeypatch):
    vus = _compter_releves(monkeypatch, monde)
    monde.horloge = FausseHorloge(heure=8)                 # après la fin de recherche : pas une campagne de nuit
    ajouter_entreprises(monde.uid, entreprises(400), "stage")
    monde.avec_email = lambda nom: False
    lancer(monde, modes=("stage",), max_entreprises=1000)
    assert len(vus) == 1
