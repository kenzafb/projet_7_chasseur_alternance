"""D226 : suivi de la campagne. Campagne interrompue notée au lancement
suivant, cause de chaque échec de connexion, budget par mode, avancement de
chaque mode (texte_etat, montré par l'interface). Faux réseau, fausse
horloge (tests.test_campagne) ; rien de vrai ne part (conftest)."""


import pytest
import requests

from database import campagnes_db
from database.connexion import SessionLocal
from database.entreprises_db import ajouter_entreprises
from database.models import Campagne
from shared import reseau
from spontanees import campagne as C
from tests.test_campagne import FausseHorloge, entreprises, lancer, monde  # noqa: F401

MODE = "stage"


# ─── 1. Campagne interrompue ──────────────────────────────────────────────────
def test_campagne_interrompue_signalee_au_lancement_suivant(monde):
    vieille = campagnes_db.ouvrir(monde.uid)
    campagnes_db.noter(vieille, "Total : 5000 | Déjà traités : 282")
    with SessionLocal() as db:
        c = db.get(Campagne, vieille)
        c.journal = c.journal.rsplit("\n", 1)[0] + "\n08:36:48 [283/5000] DOCTOLIB\n"
        c.bilan = {"stage": {"examinees": 12, "pretes": 4}}
        db.commit()
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    lancer(monde, validation="auto")
    assert monde.a_dit("interrompue sans fin propre")
    with SessionLocal() as db:
        assert db.get(Campagne, vieille).etat == "interrompue"
    monde.journal.clear()
    lancer(monde)                                     # notée une seule fois
    assert not monde.a_dit("interrompue sans fin propre")


def test_campagne_finie_proprement_rien_a_signaler(monde):
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    lancer(monde, validation="auto")
    monde.journal.clear()
    lancer(monde)
    assert not monde.a_dit("interrompue")


# ─── 2. Détection de la connexion : une cible suffit, cause de chaque échec ──
class _Reponse:
    status_code = 405


@pytest.mark.parametrize("erreur, cause", [
    (requests.exceptions.ConnectionError("HTTPSConnectionPool: NameResolutionError: Failed to resolve"),
     "nom introuvable (DNS)"),
    (requests.exceptions.ConnectTimeout("connect timeout"), "délai dépassé (10 s)"),
    (requests.exceptions.ProxyError("Unable to connect to proxy"), "proxy refusé ou injoignable"),
    (requests.exceptions.SSLError("certificate verify failed"), "certificat ou TLS refusé (portail captif ?)"),
    (requests.exceptions.ConnectionError("[Errno 111] Connection refused"), "connexion refusée"),
    (requests.exceptions.ConnectionError("[Errno 101] Network is unreachable"), "réseau injoignable (pas de route)")])
def test_cause_de_l_echec(monkeypatch, erreur, cause):
    def head(url, **_):
        raise erreur
    monkeypatch.setattr(reseau.requests, "head", head)
    assert reseau._joindre("https://recherche-entreprises.api.gouv.fr") == cause


def test_methode_refusee_compte_comme_connexion(monkeypatch):
    monkeypatch.setattr(reseau.requests, "head", lambda url, **_: _Reponse())
    assert reseau._joindre("https://www.wikidata.org") == "" and reseau.en_ligne()


def test_une_cible_qui_repond_suffit_meme_si_l_autre_est_bloquee(monkeypatch):
    essais = []

    def joindre(url):
        essais.append(url)
        return "nom introuvable (DNS)" if "gouv" in url else ""
    monkeypatch.setattr(reseau, "_joindre", joindre)
    journal = []
    r = reseau.Reseau(FausseHorloge(), journal.append)
    assert r.en_ligne() and journal == [] and len(essais) == 2


def test_chaque_echec_journalise_avec_sa_cause_et_l_etat_du_systeme(monkeypatch):
    horloge, journal = FausseHorloge(), []
    monkeypatch.setattr(reseau, "_joindre", lambda url: "délai dépassé (10 s)" if "gouv" in url else
                        "nom introuvable (DNS)")
    monkeypatch.setattr(reseau, "_etat_systeme", lambda: "NetworkManager : connected (site only), réseau local sans internet")
    r = reseau.Reseau(horloge, journal.append)
    assert not r.en_ligne()
    assert journal == ["🌐 Essai de connexion échoué : recherche-entreprises.api.gouv.fr : délai dépassé (10 s) ; www.wikidata.org : "
                       "nom introuvable (DNS) | NetworkManager : connected (site only), réseau local sans internet"]
    for _ in range(19):                               # même cause toutes les 30 s : comptée, pas redite
        horloge.dormir(30)
        r.en_ligne()
    assert len(journal) == 1
    horloge.dormir(30)                                # 10 min après la première ligne
    r.en_ligne()
    assert len(journal) == 2 and "(même cause, 20 essais de plus depuis 09:00)" in journal[1]
    monkeypatch.setattr(reseau, "_joindre", lambda url: "connexion refusée")
    r.en_ligne()                                      # cause nouvelle : dite tout de suite
    assert len(journal) == 3 and "connexion refusée" in journal[2]


# ─── 3. Budget par mode, passage au mode suivant ──────────────────────────────
def test_budget_par_mode_defauts_et_variables(monkeypatch):
    for v in C._VARIABLES.values():
        monkeypatch.delenv(v, raising=False)
    r = C.reglages_env()
    assert (r.duree_max_min, r.max_entreprises) == (90, 150)
    monkeypatch.setenv("CAMPAGNE_DUREE_MAX_MODE", "45")
    monkeypatch.setenv("CAMPAGNE_ENTREPRISES_MAX_MODE", "60")
    r = C.reglages_env()
    assert (r.duree_max_min, r.max_entreprises) == (45, 60)


def test_stage_au_bout_de_son_budget_le_job_passe(monde):
    """Stage : 300 entreprises sans email (plafond du profil sans effet) ; au
    bout de 90 min, le job a sa recherche et son envoi."""
    ajouter_entreprises(monde.uid, entreprises(300), "stage")
    ajouter_entreprises(monde.uid, entreprises(3, "Job"), "job")
    monde.avec_email = lambda nom: nom.startswith("Job")
    b = lancer(monde, validation="auto", modes=("stage", "job"))
    assert b["stage"]["raison"] == "durée maximale atteinte (90 min)" and b["stage"]["examinees"] <= 95
    assert b["job"]["examinees"] == 3 and b["job"]["envoyes"] == 3


def test_budget_d_entreprises_avant_la_duree(monde):
    ajouter_entreprises(monde.uid, entreprises(300), "stage")
    ajouter_entreprises(monde.uid, entreprises(3, "Job"), "job")
    monde.avec_email = lambda nom: nom.startswith("Job")
    b = lancer(monde, validation="auto", modes=("stage", "job"), max_entreprises=20, duree_max_min=600)
    assert b["stage"]["raison"] == "nombre maximal d'entreprises examinées atteint (20)"
    assert b["stage"]["examinees"] == 20 and b["job"]["envoyes"] == 3


def test_job_sans_rien_a_chercher_dit_pourquoi(monde, monkeypatch):
    """Profil job sans domaine ni secteur, « tous les secteurs » non cochée, et
    pas de La Bonne Alternance en job : dit dès le début, et dans la raison."""
    from database.profil_db import sauvegarder_profil
    sauvegarder_profil(monde.uid, {"prenom": "Sans secteur"}, mode="job")
    avertissement = "Aucun domaine, aucun secteur et « tous les secteurs » non cochée."
    monkeypatch.setattr("shared.naf.sirene_pour_profil", lambda p: {
        "rien_a_chercher": p.get("prenom") == "Sans secteur", "avertissement": avertissement})
    ajouter_entreprises(monde.uid, entreprises(3), "stage")
    b = lancer(monde, validation="auto", modes=("stage", "job"))
    assert monde.a_dit(f"⚠️ job : aucune entreprise à examiner, et rien à chercher. {avertissement}")
    assert b["job"]["raison"].startswith("rien à chercher : profil sans domaine ni secteur")
    assert b["stage"]["envoyes"] == 3


# ─── 4. Avancement (texte_etat, montré par l'interface) ───────────────────────
def test_avancement_de_chaque_mode(monde, monkeypatch):
    ajouter_entreprises(monde.uid, entreprises(3), "stage")
    vus = []
    vrai = C.recherche_emails.main

    def regarde(*a, **k):
        vrai(*a, **k)
        vus.append(monde.campagne.texte_etat())
    monkeypatch.setattr(C.recherche_emails, "main", regarde)
    lancer(monde, modes=("stage", "job"), validation="auto")
    pendant = vus[0]
    for ligne in ("📊 Campagne du 26/11 à 09:00", "🔎 stage : recherche des emails", "Entreprises examinées : ",
                  " / 150", "Emails prêts : ", "Recherche : ", "⏳ job : pas encore commencé"):
        assert ligne in pendant, ligne
    fin = monde.campagne.texte_etat()
    assert "🏁 stage : 3 emails envoyés, 0 échec(s)" in fin and "🏁 Envoi stage" in fin
