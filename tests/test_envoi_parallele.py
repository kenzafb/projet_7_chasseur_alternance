"""Envoi en parallèle de la préparation (campagne, D230) : un mode validé part
tout de suite dans un fil à part, pendant que les modes suivants se
préparent. Faux SMTP, faux scraper, faux Telegram, fausse horloge (et une
horloge accélérée pour mesurer le gain)."""

import os
import random
import threading
import time
from datetime import datetime, timedelta

import pytest

import spontanees.envoi as envoi
from database import compte_envoi_db
from database.entreprises_db import ajouter_entreprises, lire_entreprises, sauvegarder_enrichissement
from shared import config
from shared.telegram import Commande
from spontanees import campagne as C
from tests.test_campagne import PARIS, FausseHorloge, entreprises, lancer, monde, plusieurs, une_fois  # noqa: F401

def deux_envoyer():
    """« Envoyer » sur le stage, puis sur le job (neuf à chaque campagne)."""
    return plusieurs(une_fois("Envoyer"), une_fois("Envoyer", 1))


@pytest.fixture
def journal(monde, monkeypatch):
    """Ordre réel des événements : (quoi, mode ou nom, nombre de scrapes faits).
    Scrape et envoi prennent un peu de temps réel, pour que les deux fils se
    croisent vraiment."""
    evenements, en_cours, max_simultanes = [], [0], [0]
    verrou = threading.Lock()
    scraper = C.recherche_emails.main

    def scraper_lent(user_id, **k):
        time.sleep(0.02)
        scraper(user_id, **k)
        evenements.append(("scrape", k.get("mode"), len(monde.scrapees)))
    monkeypatch.setattr(C.recherche_emails, "main", scraper_lent)
    vrai_mail = envoi.envoyer_mail

    def mail_lent(compte, destinataires, *a, **k):
        time.sleep(0.01)
        evenements.append(("mail", destinataires[0], len(monde.scrapees)))
        return vrai_mail(compte, destinataires, *a, **k)
    monkeypatch.setattr(envoi, "envoyer_mail", mail_lent)
    vrai_main = envoi.main

    def main_compte(*a, **k):
        with verrou:
            en_cours[0] += 1
            max_simultanes[0] = max(max_simultanes[0], en_cours[0])
        try:
            return vrai_main(*a, **k)
        finally:
            with verrou:
                en_cours[0] -= 1
    monkeypatch.setattr(envoi, "main", main_compte)
    monkeypatch.setattr(envoi.random, "uniform", lambda a, b: 120)
    monde.evenements, monde.max_simultanes = evenements, max_simultanes
    return evenements


def stage_et_job(m, n_stage=3, n_job=6):
    ajouter_entreprises(m.uid, entreprises(n_stage, "Stage"), "stage")
    ajouter_entreprises(m.uid, entreprises(n_job, "Job"), "job")


# ─── Constat et comportement ──────────────────────────────────────────────────
def test_envoyer_stage_part_pendant_la_preparation_du_job(monde, journal):
    stage_et_job(monde)
    b = lancer(monde, deux_envoyer(), modes=("stage", "job"), cible=6)
    mails_stage = [e for e in journal if e[0] == "mail" and "stage" in e[1]]
    scrapes_job = [e for e in journal if e[0] == "scrape" and e[1] == "job"]
    assert len(mails_stage) == 3 and b["stage"]["envoyes"] == 3 and b["job"]["envoyes"] == 6
    # Le premier mail du stage part avant la fin de la préparation du job
    assert journal.index(mails_stage[0]) < journal.index(scrapes_job[-1])


def test_sans_parallele_l_envoi_attend_la_fin_des_preparations(monde, journal):
    stage_et_job(monde)
    lancer(monde, deux_envoyer(), modes=("stage", "job"), cible=6, envoi_parallele=False)
    premier_mail = next(i for i, e in enumerate(journal) if e[0] == "mail")
    dernier_scrape = max(i for i, e in enumerate(journal) if e[0] == "scrape")
    assert premier_mail > dernier_scrape


def test_le_fil_d_envoi_vise_le_destinataire_unique(monde, journal, monkeypatch):
    """D228 dans le fil parallèle : une seule adresse par entreprise (recrutement
    d'abord), les autres en secours, jamais envoyées ; la raison au résumé."""
    stage_et_job(monde, 2, 6)
    scraper = C.recherche_emails.main

    def plusieurs_adresses(user_id, **k):
        scraper(user_id, **k)
        liste = lire_entreprises(user_id, "stage")
        for e in liste:
            if e["emails_trouves"] and len(e["emails_trouves"]) == 1:
                d = e["nom_commercial"].lower()
                e["emails_trouves"] = [f"contact-uk@{d}.com", f"contact@{d}.com", f"rh@{d}.com",
                                       f"marketing@{d}.com"]
        sauvegarder_enrichissement(user_id, liste)
    monkeypatch.setattr(C.recherche_emails, "main", plusieurs_adresses)
    fils = []
    vrai = envoi.envoyer_mail

    def note_le_fil(compte, destinataires, *a, **k):
        fils.append(threading.current_thread().name)
        return vrai(compte, destinataires, *a, **k)
    monkeypatch.setattr(envoi, "envoyer_mail", note_le_fil)
    lancer(monde, deux_envoyer(), modes=("stage", "job"), cible=6)
    stage = [to for _, _, to, _ in monde.smtp.messages if "stage" in to[0]]
    assert stage == [["rh@stage0.com"], ["rh@stage1.com"]]
    assert fils and set(fils) == {"envoi-campagne"}
    resume = next(m for m in monde.telegram.messages if "Stage0 : rh@stage0.com" in m)
    assert "(adresse de recrutement)" in resume
    e = lire_entreprises(monde.uid, "stage")[0]
    assert e["mail_destinataires"] == ["rh@stage0.com"] and len(e["emails_trouves"]) == 4


def test_un_seul_envoi_a_la_fois_dans_l_ordre(monde, journal):
    stage_et_job(monde, 3, 3)
    lancer(monde, deux_envoyer(), modes=("stage", "job"), cible=3)
    mails = [e[1] for e in journal if e[0] == "mail"]
    assert monde.max_simultanes[0] == 1
    assert mails == ["rh@stage0.fr", "rh@stage1.fr", "rh@stage2.fr", "rh@job0.fr", "rh@job1.fr", "rh@job2.fr"]


def test_plafond_du_jour_partage_au_mail_pres(monde, journal, monkeypatch):
    monkeypatch.setattr(config, "PLAFOND_ENVOIS_JOUR", 4)
    stage_et_job(monde, 3, 3)
    b = lancer(monde, deux_envoyer(), modes=("stage", "job"), cible=3)
    assert (b["stage"]["envoyes"], b["job"]["proposees"], b["job"]["envoyes"]) == (3, 1, 1)
    assert len(monde.smtp.messages) == 4 and compte_envoi_db.envois_du_jour(monde.uid) == 4


def test_plafond_engage_compte_une_seule_fois_a_chaque_instant(monde, journal, monkeypatch):
    """Entre la réservation d'un mail (envoi.main) et la progression, le mail
    n'est compté ni deux fois ni zéro fois : envois du jour + engagés reste
    égal à la liste validée, à chaque mail (course vue en test, corrigée)."""
    stage_et_job(monde, 3, 0)
    vus = []
    vrai = envoi.envoyer_mail

    def mesure(*a, **k):
        vus.append(sum(monde.campagne._engages()))      # après la réservation de ce mail
        r = vrai(*a, **k)
        vus.append(sum(monde.campagne._engages()))      # avant la progression
        return r
    monkeypatch.setattr(envoi, "envoyer_mail", mesure)
    lancer(monde, une_fois("Envoyer"), modes=("stage",), cible=3)
    assert vus == [3] * 6


def test_plafond_respecte_meme_si_l_interface_envoie_pendant_la_campagne(monde, journal, monkeypatch):
    """Un mail parti d'ailleurs pendant l'envoi : la réservation en base arrête
    l'envoi au plafond exact, jamais un de plus."""
    monkeypatch.setattr(config, "PLAFOND_ENVOIS_JOUR", 3)
    stage_et_job(monde, 3, 0)
    vrai = envoi.envoyer_mail

    def puis_l_interface(*a, **k):
        r = vrai(*a, **k)
        if len(monde.smtp.messages) == 1:
            compte_envoi_db.reserver_envoi(monde.uid, 3)       # un mail de l'interface
        return r
    monkeypatch.setattr(envoi, "envoyer_mail", puis_l_interface)
    b = lancer(monde, une_fois("Envoyer"), modes=("stage",), cible=3)
    assert b["stage"]["envoyes"] == 2 and compte_envoi_db.envois_du_jour(monde.uid) == 3


def test_ecritures_de_l_envoi_et_du_scraping_coexistent(monde, journal):
    stage_et_job(monde, 3, 6)
    lancer(monde, deux_envoyer(), modes=("stage", "job"), cible=6)
    stage = lire_entreprises(monde.uid, "stage")
    job = lire_entreprises(monde.uid, "job")
    assert all(e["mail_envoye"] and e["mail_destinataires"] for e in stage)
    assert all(e["emails_trouves"] == [f"rh@{e['nom_commercial'].lower()}.fr"] and e["traite"] for e in job)
    assert all(e["mail_envoye"] for e in job)


def test_message_d_envoi_distinct_et_etat_montre_les_deux(monde, journal):
    stage_et_job(monde)
    demandes = []

    clic = deux_envoyer()

    def etat_pendant_l_envoi(t):
        clics = clic(t)
        if any(m.startswith("📤 Envoi stage") for m in t.messages) and not demandes:
            demandes.append(1)
            t.commandes = [Commande("etat")]
        return clics
    lancer(monde, etat_pendant_l_envoi, modes=("stage", "job"), cible=6)
    t = monde.telegram
    assert any(m.startswith("📤 Envoi stage") for m in t.messages)
    assert any(m.startswith("🔎 job") for m in t.messages)                     # préparation, à part
    (etat,) = [m for m in t.messages if m.startswith("📊 Campagne")]
    assert "Envoi stage" in etat and "job :" in etat
    fins = [x for _, x, _ in t.modifies if x.startswith("🏁 Envoi stage")]
    assert fins and "3 emails envoyés" in fins[-1]


def test_arret_arrete_l_envoi_et_la_preparation(monde, journal, monkeypatch):
    stage_et_job(monde, 3, 40)
    vrai = envoi.envoyer_mail

    def arret_apres_un(*a, **k):
        r = vrai(*a, **k)
        monde.campagne.arret = True
        return r
    monkeypatch.setattr(envoi, "envoyer_mail", arret_apres_un)
    b = lancer(monde, deux_envoyer(), modes=("stage", "job"), cible=30)
    assert len(monde.smtp.messages) == 1 and b["stage"]["envoyes"] == 1
    assert len([e for e in journal if e[0] == "scrape" and e[1] == "job"]) < 40
    assert not any(t.name == "envoi-campagne" and t.is_alive() for t in threading.enumerate())
    from database import campagnes_db
    assert campagnes_db.derniere(monde.uid)["etat"] == "arretee"


def test_pas_d_extinction_tant_qu_un_envoi_tourne(monde, journal, monkeypatch):
    """« Éteindre » cliqué pendant que le fil d'envoi tourne : refusé, rien n'est éteint."""
    stage_et_job(monde, 3, 0)
    from tests.test_campagne import ETEINDRE, _mail_puis_attendre, actions
    _mail_puis_attendre(monkeypatch, lambda: "Campagne en cours : proposé à la fin." in monde.telegram.accuses)
    vu = []

    def eteindre_pendant_l_envoi(t):
        if t.boutons.get("Envoyer") and not t.accuses:
            return t.boutons["Envoyer"][:1]
        if monde.campagne._envoi_en_cours and not vu:
            vu.append(1)
            return t.boutons[ETEINDRE][:1]
        return []
    lancer(monde, eteindre_pendant_l_envoi, modes=("stage",), cible=3, fin="demander", fin_attente_min=5)
    assert vu and "Campagne en cours : proposé à la fin." in monde.telegram.accuses
    assert len(monde.smtp.messages) == 3 and actions(monde) == []


def test_reglage_oui_non(monkeypatch):
    monkeypatch.setenv("CAMPAGNE_ENVOI_PARALLELE", "non")
    assert C.reglages_env().envoi_parallele is False
    monkeypatch.setenv("CAMPAGNE_ENVOI_PARALLELE", "peut-être")
    with pytest.raises(C.ErreurUtilisateur):
        C.reglages_env()
    monkeypatch.delenv("CAMPAGNE_ENVOI_PARALLELE")
    assert C.reglages_env().envoi_parallele is True


# ─── Mesure du gain ───────────────────────────────────────────────────────────
class HorlogeAcceleree:
    """Temps réel accéléré : les deux fils avancent vraiment en même temps.
    1 seconde simulée = 1/facteur seconde réelle."""

    def __init__(self, facteur=600):
        self.facteur, self.t0 = facteur, time.monotonic()
        self.debut = datetime(2026, 11, 26, 9, 0, tzinfo=PARIS)

    @property
    def t(self):
        return self.maintenant()

    def maintenant(self):
        return self.debut + timedelta(seconds=(time.monotonic() - self.t0) * self.facteur)

    def dormir(self, secondes):
        time.sleep(max(0.0, secondes) / self.facteur)


def _campagne_simulee(monde, monkeypatch, parallele: bool, suffixe: str, cible: int, pause) -> float:
    """Minutes simulées d'une campagne stage puis job : `cible` entreprises
    par mode, 1 min de recherche par entreprise (faux scraper), pause(a, b)
    entre deux mails, « Envoyer » cliqué dès que la liste paraît."""
    monkeypatch.setattr(envoi.random, "uniform", pause)
    ajouter_entreprises(monde.uid, entreprises(cible, f"S{suffixe}"), "stage")
    ajouter_entreprises(monde.uid, entreprises(cible, f"J{suffixe}"), "job")
    monde.horloge = HorlogeAcceleree()
    debut = monde.horloge.maintenant()
    b = lancer(monde, deux_envoyer(), modes=("stage", "job"), cible=cible, envoi_parallele=parallele)
    assert b["stage"]["envoyes"] + b["job"]["envoyes"] == min(2 * cible, config.PLAFOND_ENVOIS_JOUR)
    return (monde.horloge.maintenant() - debut).total_seconds() / 60


def _mesurer(monde, monkeypatch, cible, pause_seq, pause_par):
    sequentiel = _campagne_simulee(monde, monkeypatch, False, "a", cible, pause_seq)
    compte_envoi_db_reset(monde.uid)
    parallele = _campagne_simulee(monde, monkeypatch, True, "b", cible, pause_par)
    gain = sequentiel - parallele
    print(f"\n[mesure envoi parallèle, cible {cible}] séquentiel {sequentiel:.1f} min, parallèle {parallele:.1f} min, "
          f"gain {gain:.1f} min ({100 * gain / sequentiel:.0f} %)")
    return gain


@pytest.mark.timeout(60)
def test_la_preparation_du_job_tient_pendant_l_envoi_du_stage(monde, journal, monkeypatch):
    """Chevauchement vérifié sans durée réelle (D257) : après son premier
    mail, le fil d'envoi du stage attend que la liste du job soit proposée.
    En parallèle, la préparation du job se termine pendant cette attente ;
    en séquentiel, elle ne pourrait pas (attente épuisée : échec)."""
    stage_et_job(monde, 3, 6)
    job_propose = threading.Event()
    attentes = []
    mail = envoi.envoyer_mail

    def attendre_le_job(compte, destinataires, *a, **k):
        if "stage" in destinataires[0] and any(e[0] == "mail" for e in journal):
            attentes.append(job_propose.wait(30))
        return mail(compte, destinataires, *a, **k)
    monkeypatch.setattr(envoi, "envoyer_mail", attendre_le_job)
    clics = deux_envoyer()

    def repondre(t):
        if len(t.boutons.get("Envoyer", [])) > 1:          # liste du job proposée : préparation finie
            job_propose.set()
        return clics(t)
    b = lancer(monde, repondre, modes=("stage", "job"), cible=6)
    assert attentes == [True, True]                         # 2e et 3e mails du stage : job déjà prêt
    mails_stage = [i for i, e in enumerate(journal) if e[0] == "mail" and "stage" in e[1]]
    scrapes_job = [i for i, e in enumerate(journal) if e[0] == "scrape" and e[1] == "job"]
    assert scrapes_job and scrapes_job[-1] < mails_stage[1]     # job préparé entre deux mails du stage
    assert (b["stage"]["envoyes"], b["job"]["envoyes"]) == (3, 6)


@pytest.mark.skipif(not os.environ.get("MESURE_LONGUE"), reason="mesure en temps réel accéléré (MESURE_LONGUE=1)")
@pytest.mark.timeout(90)
def test_mesure_du_gain(monde, monkeypatch, capsys):
    """10 entreprises par mode, 3 min entre deux mails. Mesuré (D230) :
    séquentiel 77,6 min, parallèle 67,0 min : la préparation du job (10,6 min)
    tient entièrement pendant l'envoi du stage. Dépend de la vitesse de la
    machine (horloge réelle accélérée, D257) : mesure à la demande seulement."""
    with capsys.disabled():
        gain = _mesurer(monde, monkeypatch, 10, lambda a, b: 180, lambda a, b: 180)
    assert gain >= 9.5


@pytest.mark.skipif(not os.environ.get("MESURE_LONGUE"), reason="mesure longue (MESURE_LONGUE=1), ~1 min 30")
@pytest.mark.timeout(400)
def test_mesure_du_gain_reglages_par_defaut(monde, monkeypatch, capsys):
    """Cible 30, plafond du jour 50, pauses tirées entre 120 et 300 s (mêmes tirages des deux côtés)."""
    tirages = random.Random(7)
    pauses = [tirages.uniform(*C.PAUSE_ENVOIS) for _ in range(60)]
    seq, par = iter(pauses), iter(pauses)
    with capsys.disabled():
        _mesurer(monde, monkeypatch, 30, lambda a, b: next(seq), lambda a, b: next(par))


def compte_envoi_db_reset(uid):
    """Le second passage a son propre plafond du jour (nouveau jour simulé)."""
    from database.connexion import SessionLocal
    from database.models import CompteurEnvoi
    with SessionLocal() as db:
        db.query(CompteurEnvoi).filter_by(user_id=uid).delete()
        db.commit()
