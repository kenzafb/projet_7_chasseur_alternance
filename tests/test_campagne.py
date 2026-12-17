"""D213 : campagne. Faux scraper, faux envoi SMTP, fausse horloge : rien de
vrai ne part jamais. Validation « interface » (la liste reste dans
« Prêtes ») ou « auto » (envoi) ; plus de Telegram ni d'extinction (D268)."""

import subprocess
import sys
import types
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

import spontanees.envoi as envoi
from database import campagnes_db, compte_envoi_db
from database.entreprises_db import ajouter_entreprises, lire_entreprises, sauvegarder_enrichissement
from database.entreprises_db import deja_envoyee, marquer_postule_lba, sauvegarder_entreprises
from shared import config, reseau
from shared.erreurs import ErreurUtilisateur
from shared.pipelines import ANALYSE, SPONTANEES, Pipelines
from shared.verrous import CAMPAGNE, Verrou, nom_pipeline, occupes
from spontanees import campagne as C
from tests.conftest import compte_verifie

PARIS = ZoneInfo("Europe/Paris")
MODE = "stage"


class FausseHorloge:
    def __init__(self, heure=9):
        self.t = datetime(2026, 11, 26, heure, 0, tzinfo=PARIS)

    def maintenant(self):
        return self.t

    def dormir(self, secondes):
        self.t += timedelta(seconds=secondes)


@pytest.fixture
def monde(utilisateur, smtp_simule, monkeypatch):
    """Utilisateur prêt à envoyer, faux scraper, fausses sources, faux système."""
    client, uid = utilisateur("a@test.fr", prenom="Ada")
    compte_verifie(smtp_simule, uid, "ada@gmail.com")
    profil = {"prenom": "Ada", "date_debut": "2027-02-08", "date_fin": "2027-04-18"}
    from database.profil_db import sauvegarder_profil
    for mode in ("stage", "job"):
        sauvegarder_profil(uid, profil, mode=mode)
    m = types.SimpleNamespace(uid=uid, client=client, smtp=smtp_simule, scrapees=[], recherches=[], avec_email=lambda nom: True,
                              source=lambda n: [], horloge=FausseHorloge(), coupures=[], journal=[])
    m.a_dit = lambda texte: any(texte in ligne for ligne in m.journal)
    monkeypatch.setattr(C, "journaliser", m.journal.append)        # journal de la campagne
    # Faux réseau (D218) : coupé pendant les intervalles [début, fin) de m.coupures
    m.coupe = lambda: any(a <= m.horloge.t < b for a, b in m.coupures)
    monkeypatch.setattr(reseau, "_joindre", lambda url: "coupé" if m.coupe() else "")

    def faux_scraper(user_id, stop_event=None, log_fn=None, max_scrapees=None, mode=MODE, **_):
        restantes = [e for e in lire_entreprises(user_id, mode)
                     if not (e["traite"] or e["emails_trouves"] or e["mail_envoye"])][:max_scrapees]
        for e in restantes:
            if stop_event.is_set():
                return
            m.scrapees.append(e["nom_commercial"])
            if log_fn:                                     # comme recherche_emails (suivi, D226)
                log_fn(f"[{len(m.scrapees)}/5000] {e['nom_commercial']}")
            m.horloge.dormir(60)
            e["traite"] = True
            if m.avec_email(e["nom_commercial"]):
                e["emails_trouves"], e["emails_douteux"] = [f"rh@{e['nom_commercial'].lower()}.fr"], []
            sauvegarder_enrichissement(user_id, [e])

    def fausse_recherche(user_id, stop_event=None, max_entreprises=None, log_fn=None, mode=MODE, **_):
        m.recherches.append(mode)
        ajouter_entreprises(user_id, m.source(len(m.recherches)), mode)

    monkeypatch.setattr(C.recherche_emails, "main", faux_scraper)
    monkeypatch.setattr(C.recherche_emails, "recherche_arretee", False)
    monkeypatch.setattr(C.recuperation, "main", fausse_recherche)
    monkeypatch.setattr("shared.naf.sirene_pour_profil", lambda p: {"rien_a_chercher": False, "avertissement": ""})
    return m


def entreprises(n, prefixe="Ent"):
    return [{"siret": f"{prefixe}{i}", "nom": f"{prefixe}{i}", "nom_commercial": f"{prefixe}{i}"} for i in range(n)]


def lancer(m, modes=("stage",), **reglages):
    """Validation « interface » par défaut (rien n'est envoyé) ; validation="auto" : envoi."""
    m.campagne = C.Campagne(m.uid, modes, C.Reglages(**{"cible": 3, **reglages}).verifier(), m.horloge)
    return m.campagne.executer()


def destinataires(m):
    return [to for _, _, to, _ in m.smtp.messages]


# ─── Préparation ──────────────────────────────────────────────────────────────
def test_pas_assez_d_entreprises_nouvelle_recherche(monde):
    ajouter_entreprises(monde.uid, entreprises(1), MODE)
    monde.source = lambda n: entreprises(2, "Neuve") if n == 1 else []
    b = lancer(monde, validation="auto")
    assert monde.recherches == ["stage"]
    assert monde.scrapees == ["Ent0", "Neuve0", "Neuve1"]
    assert b["stage"]["examinees"] == 3 and b["stage"]["raison"] == "cible atteinte" and b["stage"]["envoyes"] == 3


def test_plus_rien_a_trouver_s_arrete(monde):
    ajouter_entreprises(monde.uid, entreprises(1), MODE)
    b = lancer(monde, validation="auto")
    assert b["stage"]["raison"] == "plus d'entreprise à trouver" and b["stage"]["envoyes"] == 1


def test_cible_deja_prete_rien_a_chercher(monde):
    ajouter_entreprises(monde.uid, entreprises(5), MODE)
    lancer(monde)
    assert len(monde.scrapees) == 5          # un seul lot (5) suffit pour 3
    monde.scrapees.clear()
    lancer(monde)
    assert monde.scrapees == [] and monde.recherches == []


@pytest.mark.parametrize("reglages, raison", [
    ({"max_entreprises": 4}, "nombre maximal d'entreprises examinées atteint (4)"),
    ({"duree_max_min": 3}, "durée maximale atteinte (3 min)")])
def test_garde_fous(monde, reglages, raison):
    ajouter_entreprises(monde.uid, entreprises(50), MODE)
    monde.avec_email = lambda nom: False
    b = lancer(monde, **reglages)
    assert b["stage"]["raison"] == raison and len(monde.scrapees) <= 5
    assert monde.a_dit(raison) and monde.smtp.messages == []


def test_panne_de_la_recherche_web(monde, monkeypatch):
    ajouter_entreprises(monde.uid, entreprises(20), MODE)

    def panne(nom):
        monkeypatch.setattr(C.recherche_emails, "recherche_arretee", True)
        return False
    monde.avec_email = panne
    b = lancer(monde)
    assert b["stage"]["raison"] == "recherche web en panne" and len(monde.scrapees) == 1


def test_erreur_d_une_source_n_arrete_pas_le_mode_suivant(monde, monkeypatch):
    ajouter_entreprises(monde.uid, entreprises(3), "job")

    def casse(*a, **k):
        raise ConnectionError("réseau")
    monkeypatch.setattr(C.recuperation, "main", casse)
    b = lancer(monde, validation="auto", modes=("stage", "job"))
    assert b["stage"]["raison"].startswith("erreur pendant la recherche") and b["job"]["envoyes"] == 3


def test_mode_au_profil_incomplet_passe(monde):
    """Dates du stage vides : refus de l'interface, le mode est passé, pas les autres."""
    from database.profil_db import sauvegarder_profil
    sauvegarder_profil(monde.uid, {"date_debut": "", "date_fin": ""}, mode="stage")
    ajouter_entreprises(monde.uid, entreprises(3), "job")
    b = lancer(monde, validation="auto", modes=("stage", "job"))
    assert "erreur" in b["stage"] and b["job"]["envoyes"] == 3


# ─── Validation ───────────────────────────────────────────────────────────────
def test_interface_rien_n_est_envoye(monde):
    """Validation par défaut : la liste reste dans « Prêtes », sans attente."""
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    b = lancer(monde)
    assert monde.smtp.messages == [] and compte_envoi_db.envois_du_jour(monde.uid) == 0
    assert b["stage"]["validation"] == "à valider dans l'interface" and "envoyes" not in b["stage"]
    assert monde.horloge.maintenant().hour < 16                                 # aucune attente
    assert len(envoi.pretes(monde.uid, MODE)) == 3                              # prêtes dans l'interface


def test_heure_limite_deja_passee(monde):
    monde.horloge = FausseHorloge(19)
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    b = lancer(monde, validation="auto")
    assert monde.smtp.messages == [] and b["stage"]["validation"] == "heure limite passée"
    assert len(envoi.pretes(monde.uid, MODE)) == 3 and monde.a_dit("la liste reste dans « Prêtes »")


def test_envoyer(monde):
    ajouter_entreprises(monde.uid, entreprises(8), MODE)
    b = lancer(monde, validation="auto")
    assert b["stage"]["envoyes"] == 3 and destinataires(monde) == [["rh@ent0.fr"], ["rh@ent1.fr"], ["rh@ent2.fr"]]
    envoyees = [e for e in lire_entreprises(monde.uid, MODE) if e["mail_envoye"]]
    assert [e["mail_destinataires"] for e in envoyees] == destinataires(monde)     # suivi de l'interface
    assert compte_envoi_db.envois_du_jour(monde.uid) == 3


def test_pauses_de_2_a_5_minutes(monde, monkeypatch):
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    pauses = []
    monkeypatch.setattr(envoi.random, "uniform", lambda a, b: pauses.append((a, b)) or 130)
    debut = monde.horloge.maintenant()
    lancer(monde, validation="auto")
    assert pauses == [(120, 300)] * 2 and monde.horloge.maintenant() - debut >= timedelta(seconds=260)


def apres_la_liste(monkeypatch, faire):
    """faire() juste après la préparation de la liste, avant son envoi."""
    vraie = C.envoi.pretes_verifiees

    def pretes_verifiees(*a, **k):
        liste = vraie(*a, **k)
        faire()
        return liste
    monkeypatch.setattr(C.envoi, "pretes_verifiees", pretes_verifiees)


def test_seules_les_entreprises_et_adresses_approuvees_partent(monde, monkeypatch):
    ajouter_entreprises(monde.uid, entreprises(3), MODE)

    def ajout():
        liste = lire_entreprises(monde.uid, MODE)
        liste[0]["emails_trouves"] = ["autre@ent0.fr", "rh@ent0.fr"]          # adresse ajoutée après le résumé
        liste[1]["emails_trouves"] = ["remplacee@ent1.fr"]                    # plus l'adresse approuvée
        sauvegarder_enrichissement(monde.uid, liste[:2])
        ajouter_entreprises(monde.uid, entreprises(1, "Apres"), MODE)
        derniere = lire_entreprises(monde.uid, MODE)[-1]
        derniere.update(emails_trouves=["rh@apres.fr"], emails_douteux=[])
        sauvegarder_enrichissement(monde.uid, [derniere])
    apres_la_liste(monkeypatch, ajout)
    lancer(monde, validation="auto")
    assert destinataires(monde) == [["rh@ent0.fr"], ["rh@ent2.fr"]]


def test_entreprise_contactee_entre_temps(monde, monkeypatch):
    ajouter_entreprises(monde.uid, entreprises(3), MODE)

    def depuis_l_interface():
        e = lire_entreprises(monde.uid, MODE)[0]
        e["mail_envoye"] = True
        sauvegarder_entreprises(monde.uid, [e], MODE)
    apres_la_liste(monkeypatch, depuis_l_interface)
    lancer(monde, validation="auto")
    assert destinataires(monde) == [["rh@ent1.fr"], ["rh@ent2.fr"]]


def test_auto_envoie_sans_attendre(monde):
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    b = lancer(monde, validation="auto")
    assert b["stage"]["envoyes"] == 3 and len(monde.smtp.messages) == 3


# ─── Mode essai, plafond ──────────────────────────────────────────────────────
def test_mode_essai_respecte(monde):
    compte_envoi_db.definir_mode_test(monde.uid, True)
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    b = lancer(monde, validation="auto")
    assert destinataires(monde) == [["ada@gmail.com"]] * 3 and b["stage"]["essai"] is True
    assert monde.a_dit("Mode essai") and not any(e["mail_envoye"] for e in lire_entreprises(monde.uid, MODE))


def test_essai_coupe_apres_la_liste_rien_ne_part(monde, monkeypatch):
    """Liste préparée en essai : jamais d'envoi réel sans l'avoir préparé ainsi."""
    compte_envoi_db.definir_mode_test(monde.uid, True)
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    apres_la_liste(monkeypatch, lambda: compte_envoi_db.definir_mode_test(monde.uid, False))
    b = lancer(monde, validation="auto")
    assert monde.smtp.messages == [] and "mode essai a été coupé" in b["stage"]["erreur"]


def test_plafond_du_jour_atteint(monde, monkeypatch):
    monkeypatch.setattr(config, "PLAFOND_ENVOIS_JOUR", 2)
    for _ in range(2):
        compte_envoi_db.reserver_envoi(monde.uid, 2)
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    b = lancer(monde, validation="auto")
    assert monde.smtp.messages == [] and "Plafond de 2 mails" in b["stage"]["erreur"]


def test_plafond_partage_entre_les_modes(monde, monkeypatch):
    """30 + 30 pour un plafond de 50 : le deuxième mode n'en propose que ce qui reste."""
    monkeypatch.setattr(config, "PLAFOND_ENVOIS_JOUR", 4)
    ajouter_entreprises(monde.uid, entreprises(3, "Stage"), "stage")
    ajouter_entreprises(monde.uid, entreprises(3, "Job"), "job")
    b = lancer(monde, validation="auto", modes=("stage", "job"))
    assert (b["stage"]["envoyes"], b["job"]["proposees"], b["job"]["envoyes"]) == (3, 1, 1)
    assert len(monde.smtp.messages) == 4


def test_anti_doublon_par_mode(monde):
    """Même adresse dans deux entreprises : une fois par mode, deux modes."""
    for mode in ("stage", "job"):
        ajouter_entreprises(monde.uid, entreprises(2), mode)
    liste = lire_entreprises(monde.uid, "stage")
    for e in liste:
        e.update(emails_trouves=["rh@groupe.fr"], emails_douteux=[], traite=True)
    sauvegarder_enrichissement(monde.uid, liste)
    assert len(envoi.pretes(monde.uid, "stage")) == 1
    lancer(monde, validation="auto", modes=("stage", "job"))
    assert destinataires(monde) == [["rh@groupe.fr"], ["rh@groupe.fr"]]


# ─── Verrous, base partagée ───────────────────────────────────────────────────
def test_deux_lancements_simultanes(monde):
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    autre = Verrou(CAMPAGNE)
    assert autre.prendre()
    with pytest.raises(C.CampagneEnCours):
        lancer(monde, validation="auto")
    assert monde.scrapees == [] and monde.smtp.messages == [] and campagnes_db.derniere(monde.uid) is None
    autre.liberer()
    assert lancer(monde, validation="auto")["stage"]["envoyes"] == 3


def test_verrou_entre_deux_processus(tmp_path, monkeypatch):
    """Un vrai second processus ; le verrou tombe avec lui, même tué."""
    monkeypatch.setattr(config, "VERROUS_DIR", tmp_path / "v")
    code = ("import sys,time; from pathlib import Path; from shared import config; config.VERROUS_DIR=Path(sys.argv[1]);"
            "from shared.verrous import Verrou; v=Verrou('campagne'); print(v.prendre(), flush=True); time.sleep(60)")
    p = subprocess.Popen([sys.executable, "-c", code, str(tmp_path / "v")], cwd=config.BASE_DIR, stdout=subprocess.PIPE,
                         text=True)
    try:
        assert p.stdout.readline().strip() == "True"
        assert not Verrou(CAMPAGNE).prendre() and occupes() == [CAMPAGNE]
    finally:
        p.kill()
        p.wait()
    assert Verrou(CAMPAGNE).prendre()


def test_interface_refusee_pendant_la_campagne_et_inversement(monde, client, utilisateur, pipelines_neufs):
    c, uid = utilisateur("b@test.fr", prenom="Bob")
    c.mode = MODE
    ajouter_entreprises(uid, entreprises(1), MODE)
    verrou = Verrou(nom_pipeline(SPONTANEES, uid))
    assert verrou.prendre()
    r = c.post("/api/spontanees/scraper")
    assert r.status_code == 400 and "Campagne automatique en cours" in r.json()["erreur"]
    verrou.liberer()
    # Interface occupée : la campagne attend puis passe, sans rien envoyer
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    assert pipelines_neufs.demarrer(SPONTANEES, monde.uid, mode=MODE)
    b = lancer(monde, validation="auto")
    assert b["stage"]["raison"] == "interface occupée" and monde.scrapees == [] and monde.smtp.messages == []
    pipelines_neufs.terminer(SPONTANEES, monde.uid)
    assert occupes() == []


def test_verrou_rendu_a_la_fin_d_un_traitement(tmp_path):
    p = Pipelines()
    for _ in range(3):
        assert p.demarrer(ANALYSE, 1)
        assert not Pipelines().demarrer(ANALYSE, 1)      # un autre processus
        p.terminer(ANALYSE, 1)
    assert occupes() == []


def test_l_envoi_n_ecrase_pas_ce_qu_un_autre_processus_a_ecrit(monde, monkeypatch):
    """Avant D213, l'envoi réécrivait tout le mode avec l'état lu au départ."""
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    liste = lire_entreprises(monde.uid, MODE)
    for e in liste:
        e.update(emails_trouves=[f"rh@{e['nom_commercial'].lower()}.fr"], emails_douteux=[])
    sauvegarder_enrichissement(monde.uid, liste)

    def ailleurs(*a):
        troisieme = lire_entreprises(monde.uid, MODE)[2]
        troisieme["mail_envoye"], troisieme["mail_note"] = True, "depuis l'interface"
        sauvegarder_entreprises(monde.uid, [troisieme], MODE)
        return 0
    monkeypatch.setattr(envoi.random, "uniform", ailleurs)
    envoi.main(monde.uid, limite=2, mode=MODE)
    troisieme = lire_entreprises(monde.uid, MODE)[2]
    assert troisieme["mail_envoye"] and troisieme["mail_note"] == "depuis l'interface"
    assert deja_envoyee(monde.uid, troisieme["_id"], MODE) and marquer_postule_lba(monde.uid, 0, None, MODE) is False


def test_base_wal_et_attente_des_verrous(tmp_path, monkeypatch):
    """Un lecteur n'est pas bloqué par une écriture en cours, un second
    écrivain attend au lieu d'échouer."""
    import threading
    import time
    from sqlalchemy import text
    import database.connexion as cx
    monkeypatch.setattr(cx, "MODE_JOURNAL", "WAL")
    moteur = cx.creer_moteur(f"sqlite:///{tmp_path / 'w.db'}")
    with moteur.begin() as c:
        assert c.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert c.execute(text("PRAGMA busy_timeout")).scalar() == 30_000
        c.execute(text("CREATE TABLE t (x INTEGER)"))
    ecrit = threading.Event()

    def longue_ecriture():
        with moteur.begin() as c:
            c.execute(text("INSERT INTO t VALUES (1)"))
            ecrit.set()
            time.sleep(0.4)
    fil = threading.Thread(target=longue_ecriture, daemon=True)
    fil.start()
    assert ecrit.wait(5)
    with moteur.connect() as c:
        assert c.execute(text("SELECT count(*) FROM t")).scalar() == 0      # lu sans attendre
    with moteur.begin() as c:
        c.execute(text("INSERT INTO t VALUES (2)"))                         # attend l'autre
    fil.join(5)
    with moteur.connect() as c:
        assert c.execute(text("SELECT count(*) FROM t")).scalar() == 2
    moteur.dispose()


# ─── Arrêt, journal, notifications ────────────────────────────────────────────
def _mail_puis_attendre(monkeypatch, condition):
    """L'envoi tourne dans son fil (D230) : après le premier mail, il attend
    (temps réel, 5 s au plus) que la boucle principale ait réagi."""
    import time
    vrai = envoi.envoyer_mail

    def mail(*a, **k):
        r = vrai(*a, **k)
        fin = time.monotonic() + 5
        while not condition() and time.monotonic() < fin:
            time.sleep(0.01)
        return r
    monkeypatch.setattr(envoi, "envoyer_mail", mail)


def test_arret_propre_pendant_l_envoi(monde, monkeypatch):
    ajouter_entreprises(monde.uid, entreprises(3), MODE)

    vrai = envoi.envoyer_mail

    def mail_puis_arret(*a, **k):
        r = vrai(*a, **k)
        monde.campagne.arret = True
        return r
    monkeypatch.setattr(envoi, "envoyer_mail", mail_puis_arret)
    b = lancer(monde, validation="auto")
    assert b["stage"]["envoyes"] == 1 and campagnes_db.derniere(monde.uid)["etat"] == "arretee"
    assert sum(e["mail_envoye"] for e in lire_entreprises(monde.uid, MODE)) == 1


def test_journal_et_bilan_retrouves_dans_l_interface(monde, utilisateur):
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    lancer(monde, validation="auto")
    c = campagnes_db.derniere(monde.uid)
    assert c["etat"] == "terminee" and c["fin"] and c["bilan"]["stage"]["envoyes"] == 3
    assert "Campagne commencée" in c["journal"] and "rh@ent0.fr" in c["journal"]
    autre, _ = utilisateur("b@test.fr", prenom="Bob")
    assert autre.get("/api/spontanees/campagne").json() == {"en_cours": False, "texte": "", "erreur": None,
                                                            "derniere": None}   # jamais celle d'un autre
    assert 'data-campagne-derniere hidden' in autre.get("/stage").text


def test_campagne_tuee_marquee_interrompue(monde):
    vieille = campagnes_db.ouvrir(monde.uid)
    campagnes_db.ouvrir(monde.uid)
    from database.connexion import SessionLocal
    from database.models import Campagne
    with SessionLocal() as db:
        assert db.get(Campagne, vieille).etat == "interrompue"


def test_messages_au_journal(monde):
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    lancer(monde, validation="auto")
    for texte in ("Campagne commencée", "recherche finie (cible atteinte)", "3 entreprises examinées, 3 avec un email",
                  "3 emails envoyés", "Campagne terminée", "stage : 3 examinées, 3 prêtes, 3 envoyés"):
        assert monde.a_dit(texte), texte


# ─── Script et réglages ───────────────────────────────────────────────────────
@pytest.mark.parametrize("variable, valeur", [
    ("CAMPAGNE_VALIDATION", "peut-etre"), ("CAMPAGNE_VALIDATION", "telegram"), ("CAMPAGNE_HEURE_LIMITE", "25h"),
    ("CAMPAGNE_DUREE_MAX_MODE", "deux"), ("CAMPAGNE_ENTREPRISES_MAX_MODE", "0"),
    ("CAMPAGNE_DUREE_MAX_MIN", "120"), ("CAMPAGNE_MAX_ENTREPRISES", "200")])   # anciens noms : refusés
def test_reglage_illisible_rien_ne_demarre(monkeypatch, variable, valeur):
    monkeypatch.setenv(variable, valeur)
    with pytest.raises(ErreurUtilisateur):
        C.reglages_env()


def test_defauts_et_variables_documentees(monkeypatch):
    for v in C._VARIABLES.values():
        monkeypatch.delenv(v, raising=False)
    r = C.reglages_env()
    assert (r.validation, r.heure_limite, r.cible) == ("interface", "16:00", 30)
    texte = (config.BASE_DIR / ".env.example").read_text(encoding="utf-8")
    for v in C._VARIABLES.values():
        assert f"\n{v}=" in texte
    assert "TELEGRAM" not in texte and "CAMPAGNE_FIN" not in texte


def test_script(monde, monkeypatch, capsys):
    from scripts import campagne as script
    for v in C._VARIABLES.values():
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setattr(script.signal, "signal", lambda *a: None)
    monkeypatch.setattr(C, "Horloge", lambda: monde.horloge)      # 9 h, jamais l'heure réelle (limite à 16:00)
    monkeypatch.setenv("CAMPAGNE_VALIDATION", "telegram")
    assert script.main(["--utilisateur", str(monde.uid)]) == 1 and "n'existe plus" in capsys.readouterr().err
    monkeypatch.setenv("CAMPAGNE_VALIDATION", "auto")
    assert script.main(["--utilisateur", "999"]) == 1
    assert script.main(["--utilisateur", str(monde.uid), "--modes", "stage,autre"]) == 1
    autre = Verrou(CAMPAGNE)
    autre.prendre()
    assert script.main(["--utilisateur", str(monde.uid), "--modes", "stage"]) == 3
    autre.liberer()
    monkeypatch.setattr(envoi, "PAUSE_ENTRE_MAILS", (0, 0))
    ajouter_entreprises(monde.uid, entreprises(2), MODE)
    monkeypatch.setattr(C, "PAUSE_ENVOIS", (0, 0))
    assert script.main(["--utilisateur", str(monde.uid), "--modes", "stage", "--cible", "2"]) == 0
    assert len(monde.smtp.messages) == 2


# ─── Fichiers de déploiement ──────────────────────────────────────────────────
def test_unites_sans_telegram_ni_extinction():
    deploy = config.BASE_DIR / "deploy"
    service = (deploy / "systemd" / "chasseur-planificateur.service").read_text(encoding="utf-8")
    assert "scripts/planificateur.py" in service and "MemoryMax=2G" in service   # D274 : plus de minuteur
    assert not (deploy / "polkit").exists()
    for f in (deploy / "systemd").iterdir():
        assert "telegram" not in f.read_text(encoding="utf-8").lower(), f.name
