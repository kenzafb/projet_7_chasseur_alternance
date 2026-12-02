"""D226 : suivi de la campagne. Campagne interrompue signalée au lancement
suivant, message de fin gardé, cause de chaque échec de connexion, budget par
mode, message d'avancement modifié toutes les 2 minutes, /etat et /aide.
Faux Telegram, faux réseau, fausse horloge (tests.test_campagne) ; rien de
vrai ne part (conftest)."""

import unittest.mock
from datetime import datetime, timedelta

import pytest
import requests

from database import campagnes_db
from database.connexion import SessionLocal
from database.entreprises_db import ajouter_entreprises
from database.models import Campagne
from shared import config, extinction, reseau, telegram
from shared.telegram import Commande
from spontanees import campagne as C
from tests.test_campagne import PARIS, FausseHorloge, entreprises, lancer, monde, une_fois  # noqa: F401

MODE = "stage"


@pytest.fixture
def prochaine_7h(monkeypatch):
    monkeypatch.setattr(extinction, "prochain_lancement", lambda: datetime(2026, 11, 27, 7, 0, tzinfo=PARIS))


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
    lancer(monde, une_fois("Envoyer"))
    alerte = next(m for m in monde.telegram.messages if "interrompue sans fin propre" in m)
    assert "Dernière ligne du journal, à 08:36:48 : [283/5000] DOCTOLIB" in alerte
    assert "stage : 12 examinées, 4 prêtes" in alerte
    with SessionLocal() as db:
        assert db.get(Campagne, vieille).etat == "interrompue"
    monde.telegram.messages.clear()
    lancer(monde)                                     # signalée une seule fois
    assert not monde.telegram.a_dit("interrompue sans fin propre")


def test_campagne_finie_proprement_rien_a_signaler(monde):
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    lancer(monde, une_fois("Envoyer"))
    monde.telegram.messages.clear()
    lancer(monde)
    assert not monde.telegram.a_dit("interrompue") and not monde.telegram.a_dit("Message resté en attente")


# ─── Message de fin jamais parti : gardé, envoyé au lancement suivant ─────────
def test_message_de_fin_garde_puis_envoye_au_lancement_suivant(monde, prochaine_7h):
    monde.horloge.t = monde.horloge.t.replace(hour=7)
    monde.coupures.append((monde.horloge.t, monde.horloge.t + timedelta(days=2)))
    lancer(monde)
    fichier = config.CAMPAGNE_DIR / C.EN_ATTENTE
    assert monde.telegram.messages == [] and "pas d'accès internet depuis 07:00" in fichier.read_text(encoding="utf-8")
    assert "connexion toujours absente" in campagnes_db.derniere(monde.uid)["journal"]
    monde.coupures.clear()
    monde.horloge.t = datetime(2026, 11, 27, 7, 0, tzinfo=PARIS)
    lancer(monde)
    message = next(m for m in monde.telegram.messages if m.startswith("📭"))
    assert "Campagne du 26/11 à 07:00 arrêtée à 13:00" in message and "Rien n'a été cherché ni envoyé" in message
    assert not fichier.exists()


def test_reveil_apres_la_prochaine_campagne_ce_n_est_pas_la_connexion(monde, monkeypatch):
    """PC en veille pendant l'attente du message : au réveil, l'heure a déjà
    dépassé la fin de l'attente ; le journal ne dit plus « connexion absente »."""
    monkeypatch.setattr(extinction, "prochain_lancement", lambda: datetime(2026, 11, 26, 13, 5, tzinfo=PARIS))
    monde.horloge.t = monde.horloge.t.replace(hour=7)
    monde.coupures.append((monde.horloge.t, monde.horloge.t + timedelta(days=2)))
    lancer(monde)
    journal = campagnes_db.derniere(monde.uid)["journal"]
    assert "délai déjà dépassé" in journal and "connexion toujours absente" not in journal
    assert (config.CAMPAGNE_DIR / C.EN_ATTENTE).exists()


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
    assert reseau._joindre("https://api.telegram.org") == cause


def test_methode_refusee_compte_comme_connexion(monkeypatch):
    monkeypatch.setattr(reseau.requests, "head", lambda url, **_: _Reponse())
    assert reseau._joindre("https://www.wikidata.org") == "" and reseau.en_ligne()


def test_une_cible_qui_repond_suffit_meme_si_l_autre_est_bloquee(monkeypatch):
    essais = []

    def joindre(url):
        essais.append(url)
        return "nom introuvable (DNS)" if "telegram" in url else ""
    monkeypatch.setattr(reseau, "_joindre", joindre)
    journal = []
    r = reseau.Reseau(FausseHorloge(), journal.append)
    assert r.en_ligne() and journal == [] and len(essais) == 2


def test_chaque_echec_journalise_avec_sa_cause_et_l_etat_du_systeme(monkeypatch):
    horloge, journal = FausseHorloge(), []
    monkeypatch.setattr(reseau, "_joindre", lambda url: "délai dépassé (10 s)" if "telegram" in url else
                        "nom introuvable (DNS)")
    monkeypatch.setattr(reseau, "_etat_systeme", lambda: "NetworkManager : connected (site only), réseau local sans internet")
    r = reseau.Reseau(horloge, journal.append)
    assert not r.en_ligne()
    assert journal == ["🌐 Essai de connexion échoué : api.telegram.org : délai dépassé (10 s) ; www.wikidata.org : "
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
    b = lancer(monde, une_fois("Envoyer"), modes=("stage", "job"))
    assert b["stage"]["raison"] == "durée maximale atteinte (90 min)" and b["stage"]["examinees"] <= 95
    assert b["job"]["examinees"] == 3 and b["job"]["envoyes"] == 3


def test_budget_d_entreprises_avant_la_duree(monde):
    ajouter_entreprises(monde.uid, entreprises(300), "stage")
    ajouter_entreprises(monde.uid, entreprises(3, "Job"), "job")
    monde.avec_email = lambda nom: nom.startswith("Job")
    b = lancer(monde, une_fois("Envoyer"), modes=("stage", "job"), max_entreprises=20, duree_max_min=600)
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
    b = lancer(monde, une_fois("Envoyer"), modes=("stage", "job"))
    debut = monde.telegram.messages.index(next(m for m in monde.telegram.messages if "Campagne commencée" in m))
    assert f"⚠️ job : aucune entreprise à examiner, et rien à chercher. {avertissement}" == monde.telegram.messages[debut + 1]
    assert b["job"]["raison"].startswith("rien à chercher : profil sans domaine ni secteur")
    assert b["stage"]["envoyes"] == 3


# ─── 4. Avancement sur Telegram, /etat, /aide ─────────────────────────────────
def _avancements(m, mode):
    return [i for i, t in enumerate(m.telegram.messages, 1) if t.startswith(f"🔎 {mode} :")]


def test_un_message_d_avancement_par_mode_modifie_toutes_les_2_minutes(monde):
    ajouter_entreprises(monde.uid, entreprises(40), "stage")
    ajouter_entreprises(monde.uid, entreprises(3, "Job"), "job")
    monde.avec_email = lambda nom: nom.startswith("Job") or nom in ("Ent30", "Ent35", "Ent38")
    lancer(monde, modes=("stage", "job"), validation="auto")
    stage, job = _avancements(monde, "stage"), _avancements(monde, "job")
    assert len(stage) == 1 and len(job) == 1                    # un seul message par mode
    edits = [(t, h) for i, t, h in monde.telegram.modifies if i == stage[0]]
    periodiques = [h for t, h in edits if t.startswith("🔎 stage : recherche des emails")]
    assert len(periodiques) >= 5
    assert all((b - a).total_seconds() >= C.AVANCEMENT_S for a, b in zip(periodiques, periodiques[1:], strict=False))
    exemple = next(t for t, _ in edits if "En cours :" in t)
    for ligne in ("Entreprises examinées : ", " / 150", "Emails prêts : ", " / 3 (", "Recherche : ", " / 90 min",
                  "En cours : Ent", "Mis à jour à "):
        assert ligne in exemple, ligne
    assert edits[-1][0].startswith("🏁 stage : 3 emails envoyés, 0 échec(s)")
    assert any(t.startswith("🏁 job : 3 emails envoyés") for i, t, _ in monde.telegram.modifies if i == job[0])


def test_texte_inchange_pas_de_modification(monde):
    """Liste en attente de réponse : rien ne bouge, rien n'est modifié."""
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    lancer(monde)                                     # sans réponse jusqu'à 16:00
    message = _avancements(monde, MODE)[0]
    attente = [h for i, t, h in monde.telegram.modifies if i == message and "en attente de ta réponse" in t]
    assert len(attente) == 1


def test_trop_de_requetes_telegram_respecte_le_delai(monde):
    ajouter_entreprises(monde.uid, entreprises(40), MODE)
    monde.avec_email = lambda nom: nom in ("Ent30", "Ent35", "Ent38")
    refus = []
    from tests.test_campagne import FauxTelegram
    vrai_modifier = FauxTelegram.modifier

    def modifier(self, message_id, texte):
        if not refus:
            refus.append(self.horloge.t)
            raise telegram.ErreurTelegram("Telegram refuse editMessageText : Too Many Requests", 600)
        vrai_modifier(self, message_id, texte)
    with unittest.mock.patch.object(FauxTelegram, "modifier", modifier):
        lancer(monde, validation="auto")
    suivantes = [h for _, _, h in monde.telegram.modifies]
    assert refus and suivantes and min(suivantes) >= refus[0] + timedelta(seconds=600)


@pytest.mark.parametrize("commande, attendu", [
    ("etat", "📊 Campagne du 26/11 à 09:00"), ("aide", "/etat : où en est la campagne"),
    ("inconnue", "Commande inconnue : /inconnue")])
def test_commandes(monde, commande, attendu):
    ajouter_entreprises(monde.uid, entreprises(3), "stage")
    envoyee = []

    def reponse(t):
        if not envoyee and t.a_dit("emails prêts"):
            envoyee.append(1)
            t.commandes = [Commande(commande), Commande(commande)]     # deux fois : une réponse
        return []
    lancer(monde, reponse, modes=("stage", "job"))
    reponses = [m for m in monde.telegram.messages if attendu in m]
    assert len(reponses) == 1
    if commande == "etat":
        assert "🔎 stage : 3 emails prêts, en attente de ta réponse (avant 16:00)" in reponses[0]
        assert "Entreprises examinées : 3 / 150" in reponses[0] and "job :" in reponses[0]


# ─── Client Telegram : commandes, modification, 429 ───────────────────────────
class _R:
    def __init__(self, corps):
        self.corps = corps

    def json(self):
        return self.corps


def _client(monkeypatch, *reponses):
    appels, file = [], list(reponses)

    def poster(url, charge, delai):
        appels.append((url.rsplit("/", 1)[-1], charge))
        return _R(file.pop(0))
    monkeypatch.setattr(telegram, "_poster", poster)
    return telegram.Telegram("JETON", "42"), appels


def _message(update_id, auteur, chat, texte):
    return {"update_id": update_id, "message": {"from": {"id": auteur}, "chat": {"id": chat}, "text": texte}}


def test_commandes_acceptees_seulement_de_telegram_chat_id(monkeypatch):
    t, appels = _client(monkeypatch, {"ok": True, "result": [
        _message(1, 42, 42, "/etat@ChasseurBot"), _message(2, 7, 7, "/etat"), _message(3, 7, 42, "/aide"),
        _message(4, 42, 42, "bonjour"), _message(5, 42, 42, "/Aide")]})
    assert t.clics(0) == []
    assert [c.nom for c in t.prendre_commandes()] == ["etat", "aide"] and t.prendre_commandes() == []
    assert appels[0][1]["allowed_updates"] == ["callback_query", "message"]


def test_modifier_un_message_et_texte_inchange(monkeypatch):
    t, appels = _client(monkeypatch, {"ok": True, "result": {}},
                        {"ok": False, "description": "Bad Request: message is not modified"},
                        {"ok": False, "description": "Bad Request: message to edit not found"})
    t.modifier(5, "avancement")
    assert appels[0] == ("editMessageText", {"chat_id": "42", "message_id": 5, "text": "avancement",
                                             "disable_web_page_preview": True})
    t.modifier(5, "avancement")                       # même texte : pas une erreur
    with pytest.raises(telegram.ErreurTelegram):
        t.modifier(6, "autre")


def test_429_donne_le_delai_demande(monkeypatch):
    t, _ = _client(monkeypatch, {"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 7",
                                 "parameters": {"retry_after": 7}})
    with pytest.raises(telegram.ErreurTelegram) as e:
        t.envoyer("x")
    assert e.value.attendre_s == 7 and "JETON" not in str(e.value)
