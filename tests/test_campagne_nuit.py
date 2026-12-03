"""Campagne de nuit et délai de recherche (D258) : échéance repoussée de
chaque minute sans connexion ; lancée avant l'heure de fin de recherche
(07:30), la recherche continue jusqu'à elle (stage d'abord, au moins un
tiers du temps restant pour le job) ; de 22:00 à 07:30, messages sans
sonnerie, la liste à valider part à 07:30 et sonne. Fausse horloge."""

from datetime import timedelta
from pathlib import Path

import pytest

from database.entreprises_db import ajouter_entreprises
from shared import telegram
from spontanees import campagne as C
from tests.test_campagne import FausseHorloge, entreprises, lancer, monde, une_fois  # noqa: F401

MIN = 60


def _envois_avant(monde, heure, minute=0):
    t = monde.horloge.t.replace(hour=heure, minute=minute, second=0, microsecond=0)
    return [(texte, silencieux) for texte, silencieux, quand in monde.telegram.envois if quand < t]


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

def test_nuit_stage_puis_job_un_tiers_garde_liste_a_07_30(monde):
    monde.horloge = FausseHorloge(heure=1)
    ajouter_entreprises(monde.uid, entreprises(500), "stage")
    ajouter_entreprises(monde.uid, entreprises(3, "Job"), "job")
    monde.avec_email = lambda nom: nom.startswith("Job")
    b = lancer(monde, une_fois("Envoyer"), modes=("stage", "job"), max_entreprises=1000, duree_offres_min=0)
    s, j = b["stage"], b["job"]
    assert s["raison"].startswith("heure de fin de recherche atteinte (") and "la suite gardée pour job" in s["raison"]
    # Stage : deux tiers des 6 h 30 (01:00 → 07:30), soit jusque vers 05:20
    assert 250 <= s["duree_min"] <= 262 and j["examinees"] == 3 and j["envoyes"] == 3
    t = monde.telegram
    assert t.a_dit("recherche jusqu'à 07:30")
    nuit = _envois_avant(monde, 7, 30)
    assert nuit and [x for x in nuit if not x[1]] == []                         # rien ne sonne la nuit
    assert not any(texte.startswith("📬") for texte, _ in nuit)                  # la liste attend 07:30
    (liste,) = [(texte, silencieux, quand) for texte, silencieux, quand in t.envois if texte.startswith("📬 job")]
    assert liste[1] is False and (liste[2].hour, liste[2].minute) == (7, 30)     # elle sonne, à 07:30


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
    assert not monde.telegram.a_dit("recherche jusqu'à")


def test_coupure_la_nuit_repousse_aussi_l_heure_de_fin(monde):
    monde.horloge = FausseHorloge(heure=6)
    ajouter_entreprises(monde.uid, entreprises(400), "stage")
    monde.avec_email = lambda nom: False
    debut = monde.horloge.t
    monde.coupures.append((debut + timedelta(minutes=20), debut + timedelta(minutes=50)))
    b = lancer(monde, modes=("stage",), max_entreprises=1000, duree_offres_min=0)
    assert b["stage"]["raison"].startswith("heure de fin de recherche atteinte (07:30, coupure de ")
    assert b["stage"]["duree_min"] >= 115                                        # 90 min + 30 min de coupure


# ─── Heures calmes ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("heure, minute, calme", [(21, 59, False), (22, 0, True), (1, 0, True), (7, 29, True),
                                                  (7, 30, False), (12, 0, False)])
def test_heures_calmes(monde, heure, minute, calme):
    monde.horloge = FausseHorloge(heure=heure)
    monde.horloge.t = monde.horloge.t.replace(minute=minute)
    c = C.Campagne(monde.uid, ["stage"], C.Reglages().verifier(), None, monde.horloge)
    assert c._calme() is calme


def test_telegram_sans_sonnerie(monkeypatch):
    charges = []
    monkeypatch.setattr(telegram, "_poster", lambda url, charge, delai: charges.append(charge) or
                        type("R", (), {"status_code": 200, "json": lambda self: {"ok": True,
                                                                                  "result": {"message_id": 7}}})())
    t = telegram.Telegram("123:abc", "42")
    t.envoyer("bonjour")
    t.envoyer("chut", silencieux=True)
    assert "disable_notification" not in charges[0] and charges[1]["disable_notification"] is True


# ─── Réglages et minuteur ────────────────────────────────────────────────────

def test_reglage_heure_fin_recherche(monkeypatch):
    monkeypatch.setenv("CAMPAGNE_HEURE_FIN_RECHERCHE", "06:45")
    assert C.reglages_env().heure_fin_recherche == "06:45"
    monkeypatch.setenv("CAMPAGNE_HEURE_FIN_RECHERCHE", "7h30")
    with pytest.raises(C.ErreurUtilisateur, match="CAMPAGNE_HEURE_FIN_RECHERCHE"):
        C.reglages_env()


def test_minuteur_a_01_00():
    texte = Path("deploy/systemd/chasseur-campagne.timer").read_text(encoding="utf-8")
    assert "\nOnCalendar=Mon..Fri *-*-* 01:00:00\n" in texte
    assert "\nPersistent=true\n" in texte and "\nWakeSystem=true\n" in texte
