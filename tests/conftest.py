"""
Configuration commune des tests.

Isolation complète :
  - le vrai .env n'est pas lu (CHASSEUR_ENV_FILE pointe vers un fichier absent) ;
  - la base est un SQLite temporaire (DATABASE_URL) : schéma créé une fois
    par `alembic upgrade head` dans un modèle, recopié avant chaque test ;
  - IA, SMTP et tout accès réseau sont neutralisés : un appel non prévu
    fait échouer le test au lieu de partir sur Internet ;
  - DATA_DIR, PDF, pièces jointes, sauvegardes de la base : dossiers
    temporaires, jamais dans data/ (D241).

Ces variables doivent être posées AVANT tout import du projet : shared.config
lit l'environnement à l'import.
"""

import os
import shutil
import socket
import tempfile
import threading
import time
import types
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="chasseur_tests_"))
os.environ["CHASSEUR_ENV_FILE"] = str(_TMP / "absent.env")
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP / 'test.db'}"
# DATA_DIR temporaire (D241) : tout ce qui s'en déduit à l'import (export LBA, verrous...) aussi ;
# chaque test reçoit en plus le sien (dossiers_temporaires)
os.environ["DATA_DIR"] = str(_TMP / "data")
for _var in ("UPLOADS_DIR", "LETTRES_PDF_DIR"):
    os.environ.pop(_var, None)
os.environ["SECRET_KEY"] = "cle-de-test-" + "x" * 40
os.environ["COOKIE_SECURE"] = "false"
for _var in ("CODE_INVITATION", "VAPID_CLE_PRIVEE", "VAPID_CLE_PUBLIQUE", "VAPID_SUJET", "APP_URL", "FT_CLIENT_ID", "FT_CLIENT_SECRET", "LBA_API_KEY", "JOOBLE_API_KEY",
             "JOOBLE_URL", "JOOBLE_PLAFOND_JOUR", "JOOBLE_LIEUX", "GEOCODAGE_URL",
             "INSEE_API_KEY", "CLE_CHIFFREMENT", "PLAFOND_ENVOIS_JOUR", "ANALYSE_IA",
             "IA_BASE_URL", "IA_API_KEY", "IA_MODELE_ANALYSE", "IA_MODELE_LETTRE", "IA_MODELE_EXTRACTION",
             "IA_MODELE_REPONSES", "IA_MODELE_CV",
             "IA_DELAI_S", "IA_LONGUEUR_DESCRIPTION", "IA_REFLEXION", "IA_API", "IA_NUM_CTX",
             "IA_KEEP_ALIVE", "BOITE_BROUILLONS_GMAIL", "PRIM_API_KEY", "PRIM_URL", "PRIM_PLAFOND_JOUR",
             "SAUVEGARDES_DIR", "PLANIFICATEUR_CAMPAGNE", "PLANIFICATEUR_CAMPAGNE_MODES",
             "PLANIFICATEUR_CAMPAGNE_CIBLE", "PROGRAMMATION_ACTIVE"):
    os.environ.pop(_var, None)
# Les tests de l'analyse simulent la réponse en un appel du prompt v1 ; v2
# (D170, défaut de l'application) a ses propres tests (test_analyse_v2.py)
os.environ["IA_VERSION_ANALYSE"] = "v1"

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from shared import config  # noqa: E402

# Jamais une base du dossier data/ du projet (ni l'ancienne, ni chasseur_v2.db, le défaut depuis D139)
assert str(config.BASE_DIR / "data") not in str(config.DATABASE_URL), "les tests visent la vraie base"

import main  # noqa: E402
import shared.ia  # noqa: E402
import database.connexion  # noqa: E402
from database.connexion import SessionLocal, engine  # noqa: E402
from database.models import User  # noqa: E402
from database.schema import migrer  # noqa: E402

CODE = "code-invitation-de-test"
MOT_DE_PASSE = "motdepasse-solide"
# La base est recopiée avant chaque test : pas de fichiers -wal à côté (D213)
database.connexion.MODE_JOURNAL = "DELETE"


# ─── Barrières réseau ─────────────────────────────────────────────────────────
class _ReseauInterdit(Exception):
    pass


# ─── Garde-fou : la suite ne touche jamais data/ ──────────────────────────────
# Incident de la phase 15 : un test a écrit un fichier dans le vrai data/ (un
# chemin figé à la définition d'une fonction). Empreinte de data/ (et de
# DATA_DIR s'il est ailleurs) au début et à la fin de la session : un fichier
# créé, modifié ou supprimé fait échouer la suite, avec la liste.
def dossiers_proteges() -> list[Path]:
    dossiers = [Path(__file__).resolve().parent.parent / "data", Path(config.DATA_DIR).resolve()]
    return list(dict.fromkeys(d.resolve() for d in dossiers))


def empreinte(dossier: Path) -> dict[str, tuple[int, int]]:
    """{chemin relatif: (taille, date de modification en ns)} de tout le dossier."""
    if not dossier.exists():
        return {}
    out = {}
    for f in sorted(dossier.rglob("*")):
        if f.is_file() or f.is_symlink():
            st = f.lstat()
            out[str(f.relative_to(dossier))] = (st.st_size, st.st_mtime_ns)
    return out


def differences(avant: dict, apres: dict) -> list[str]:
    return ([f"créé : {c}" for c in sorted(apres.keys() - avant.keys())]
            + [f"supprimé : {c}" for c in sorted(avant.keys() - apres.keys())]
            + [f"modifié : {c}" for c in sorted(avant.keys() & apres.keys()) if avant[c] != apres[c]])


def pytest_sessionstart(session):
    session.config._empreintes_data = {d: empreinte(d) for d in dossiers_proteges()}


def pytest_sessionfinish(session, exitstatus):
    avant = getattr(session.config, "_empreintes_data", {})
    ecarts = [f"{d}/ {x}" for d, e in avant.items() for x in differences(e, empreinte(d))]
    if ecarts:
        session.config._ecarts_data = ecarts
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    ecarts = getattr(config, "_ecarts_data", None)
    if ecarts:
        terminalreporter.section("ÉCHEC : data/ modifié par les tests", red=True)
        for ligne in ecarts:
            terminalreporter.line(ligne, red=True)
        terminalreporter.line("La suite échoue (code de sortie 1) même si tous les tests passent.", red=True, bold=True)


@pytest.fixture(autouse=True)
def pipelines_termines(monkeypatch):
    """Les pipelines lancés pendant un test (threads « lancer » de main.py)
    finissent avant la fin du test, donc avant que monkeypatch ne retire les
    API simulées et la barrière réseau : sans cela, un thread pouvait
    continuer et tenter un vrai accès réseau (audit phase 12, D135).
    Dépend de monkeypatch pour être défaite avant lui."""
    avant = set(threading.enumerate())
    yield
    for t in threading.enumerate():
        if t not in avant and t.name.endswith("(lancer)"):
            t.join(timeout=20)
            assert not t.is_alive(), f"pipeline {t.name} encore en cours 20 s après la fin du test"


@pytest.fixture(autouse=True)
def echecs_de_connexion_effaces():
    """Compteurs d'échecs de connexion (D134) remis à zéro : les tests
    réutilisent les mêmes emails."""
    from auth import securite
    securite._echecs.clear()
    yield
    securite._echecs.clear()


@pytest.fixture(autouse=True)
def pas_de_reseau(monkeypatch):
    """Toute connexion socket, résolution DNS ou connexion SMTP lève une
    erreur (le TestClient n'en ouvre pas)."""
    def refuser(*args, **kwargs):
        raise _ReseauInterdit("accès réseau interdit pendant les tests")
    monkeypatch.setattr(socket.socket, "connect", refuser)
    monkeypatch.setattr(socket, "create_connection", refuser)
    monkeypatch.setattr(socket, "getaddrinfo", refuser)
    monkeypatch.setattr("smtplib.SMTP", refuser)
    monkeypatch.setattr("smtplib.SMTP_SSL", refuser)


REPONSE_LETTRE = '{"paragraphe": "ACME, votre contexte me parle."}'


def reponse_chat(contenu: str, native: bool = True, reflexion: str = "") -> httpx.Response:
    """Réponse du serveur d'IA portant `contenu` : API native d'Ollama
    (/api/chat), ou format chat/completions (native=False)."""
    message = {"role": "assistant", "content": contenu}
    if reflexion:
        message["thinking"] = reflexion
    if native:
        return httpx.Response(200, json={"model": "m", "message": message, "done": True, "done_reason": "stop"})
    return httpx.Response(200, json={"choices": [{"index": 0, "finish_reason": "stop", "message": message}]})


def erreur_http(statut: int, message: str = "erreur") -> httpx.Response:
    """Réponse d'erreur telle qu'Ollama la renvoie."""
    return httpx.Response(statut, json={"error": {"message": message, "type": "api_error"}})


class FausseIA:
    """Remplace le serveur d'IA (shared.ia._poster et _obtenir). Enregistre
    le corps de chaque requête (appels[i]["model"], ["messages"]...).
    Réponse : `panne(corps)` si elle renvoie quelque chose (httpx.Response
    ou exception levée), sinon le prochain élément de `file`, sinon
    `reponse` (texte du message). Le test de démarrage de shared.ia reçoit
    `demarrage` (une réponse valide par défaut) et n'est noté que dans
    `demarrages`, pas dans `appels`."""

    def __init__(self):
        self.appels = []
        self.urls = []
        self.reponse = REPONSE_LETTRE
        self.file = []
        self.panne = None
        self.modeles = ["ministral-3:8b", "ministral-3:3b"]
        self.demarrage = '{"nombre": 7, "mot": "ok"}'
        self.demarrages = []

    def __call__(self, url, corps, entetes, delai):
        if "TEST DE DÉMARRAGE" in corps["messages"][-1]["content"]:
            self.demarrages.append(corps)
            r = (self.panne(corps) if self.panne else None) or self.demarrage
            if isinstance(r, BaseException):
                raise r
            return r if isinstance(r, httpx.Response) else reponse_chat(r, native=url.endswith("/api/chat"))
        self.appels.append(corps)
        self.urls.append(url)
        r = self.panne(corps) if self.panne else None
        if r is None:
            r = self.file.pop(0) if self.file else self.reponse
        if isinstance(r, BaseException):
            raise r
        return r if isinstance(r, httpx.Response) else reponse_chat(r, native=url.endswith("/api/chat"))

    def obtenir(self, url, entetes, delai):
        self.urls.append(url)
        if url.endswith("/api/tags"):
            return httpx.Response(200, json={"models": [{"name": m, "model": m} for m in self.modeles]})
        return httpx.Response(200, json={"object": "list", "data": [{"id": m, "object": "model"}
                                                                   for m in self.modeles]})

    def textes(self, i=-1) -> str:
        """Contenu des messages envoyés lors de l'appel i."""
        return "\n".join(m["content"] for m in self.appels[i]["messages"])


@pytest.fixture(autouse=True)
def ia(monkeypatch):
    faux = FausseIA()
    monkeypatch.setattr(shared.ia, "_poster", faux)
    monkeypatch.setattr(shared.ia, "_obtenir", faux.obtenir)
    monkeypatch.setattr(shared.ia, "_verifies", set())   # test de démarrage : refait à chaque test
    # Pauses entre deux essais instantanées
    monkeypatch.setattr(shared.ia, "time", types.SimpleNamespace(sleep=lambda s: None, monotonic=time.monotonic))
    return faux


class FauxDnsMx:
    """Résolveur DNS des tests (D252) : chaque domaine a un MX, sauf ceux
    réglés dans `domaines` ({domaine: {type: ("ok"|"nxdomain"|"vide"|"panne", valeur)}}).
    Note chaque question (questions)."""

    def __init__(self):
        self.domaines, self.questions = {}, []

    def __call__(self, domaine, type_):
        self.questions.append((domaine, type_))
        reglage = self.domaines.get(domaine, {})
        if type_ in reglage:
            return reglage[type_]
        if "*" in reglage:
            return reglage["*"]
        if type_ == "MX":
            return "ok", [types.SimpleNamespace(preference=10, exchange=f"mx.{domaine}.")]
        return "vide", None


@pytest.fixture(autouse=True)
def dns_mx(monkeypatch):
    """Aucune vraie question DNS de vérification d'adresse (D252) pendant
    les tests : faux résolveur (le vrai reste dans dns_mx.vrai)."""
    import shared.verif_mx
    faux = FauxDnsMx()
    faux.vrai = shared.verif_mx._resoudre
    monkeypatch.setattr(shared.verif_mx, "_resoudre", faux)
    return faux


@pytest.fixture(autouse=True)
def dossiers_temporaires(monkeypatch, tmp_path):
    """DATA_DIR (sauvegardes de la base comprises), PDF et pièces jointes
    dans tmp_path, jamais dans le projet."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "LETTRES_PDF_DIR", tmp_path / "pdf")
    monkeypatch.setattr(config, "UPLOADS_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "VERROUS_DIR", tmp_path / "verrous")
    monkeypatch.setattr(config, "QUOTAS_DIR", tmp_path / "quotas")     # compteurs Jooble (D223)
    # État de NetworkManager (D226) : jamais lu pendant les tests
    from shared import reseau
    monkeypatch.setattr(reseau, "_etat_systeme", lambda: "")
    # Export LBA compact (D163) : jamais le fichier de DATA_DIR
    from offres import export_lba
    monkeypatch.setattr(export_lba, "FICHIER", tmp_path / "lba_recruteurs_idf.jsonl.gz")
    monkeypatch.setattr(export_lba, "META", tmp_path / "lba_recruteurs_idf.json")
    monkeypatch.setattr(export_lba, "SITES", tmp_path / "lba_sites_par_siren.json")
    # Annuaire des entreprises (autres noms, D167) : jamais appelé par les tests
    from spontanees import noms_entreprise
    def hors_ligne(*a, **k):
        raise noms_entreprise.requests.ConnectionError("annuaire non appelé pendant les tests")
    # Wikidata (D188) : jamais appelé par les tests, cache vidé
    from spontanees import wikidata
    def wikidata_hors_ligne(*a, **k):
        raise wikidata.requests.ConnectionError("Wikidata non appelé pendant les tests")
    monkeypatch.setattr(wikidata, "requests", types.SimpleNamespace(
        get=wikidata_hors_ligne, RequestException=wikidata.requests.RequestException,
        ConnectionError=wikidata.requests.ConnectionError))
    monkeypatch.setattr(wikidata, "_cache", {})
    monkeypatch.setattr(noms_entreprise, "requests", types.SimpleNamespace(
        get=hors_ligne, RequestException=noms_entreprise.requests.RequestException,
        ConnectionError=noms_entreprise.requests.ConnectionError))


@pytest.fixture(autouse=True)
def pipelines_neufs(monkeypatch):
    """États, arrêts et logs des pipelines vides à chaque test."""
    from routes import commun
    from shared.pipelines import Pipelines
    monkeypatch.setattr(commun, "pipelines", Pipelines())
    return commun.pipelines


# ─── Envoi de mails simulé ────────────────────────────────────────────────────
class FauxDNS:
    """Remplace socket.getaddrinfo : noms connus -> adresses choisies par le test."""

    def __init__(self):
        self.noms = {"smtp.gmail.com": ["142.250.27.108"], "smtp.exemple.fr": ["80.12.242.10"]}

    def __call__(self, hote, port, *args, **kwargs):
        if hote not in self.noms:
            raise socket.gaierror(-2, "Name or service not known")
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))
                for ip in self.noms[hote]]


class FauxServeurSmtp:
    """Remplace la connexion de shared.smtp. Accepte les identifiants de
    `comptes` ({identifiant: mot de passe}), enregistre connexions et mails.
    Ses messages d'erreur contiennent volontairement le mot de passe reçu :
    l'application ne doit jamais les relayer."""

    def __init__(self):
        self.comptes = {}
        self.injoignable = False
        self.refuses = set()       # destinataires refusés
        self.connexions = []       # une entrée par login : serveur, port, ip, tls, identifiant
        self.messages = []         # (identifiant, from_addr, to_addrs, EmailMessage)

    def connexion(self, chiffrement):
        return _FausseConnexion(self, chiffrement)


class _FausseConnexion:
    ip_cible = None

    def __init__(self, serveur, chiffrement):
        self.serveur, self.chiffrement, self.tls = serveur, chiffrement, chiffrement == "ssl"
        self.identifiant = None

    def connect(self, hote, port):
        if self.serveur.injoignable:
            raise ConnectionRefusedError(111, "Connection refused")
        self.hote, self.port = hote, port
        return 220, b"pret"

    def ehlo(self):
        return 250, b"ok"

    def has_extn(self, nom):
        return nom == "starttls"

    def starttls(self, context=None):
        self.tls = True

    def login(self, identifiant, mot_de_passe):
        self.serveur.connexions.append({"serveur": self.hote, "port": self.port, "ip": self.ip_cible,
                                        "tls": self.tls, "identifiant": identifiant})
        if self.serveur.comptes.get(identifiant) != mot_de_passe:
            import smtplib
            raise smtplib.SMTPAuthenticationError(535, f"refuse {identifiant} {mot_de_passe}".encode())
        self.identifiant = identifiant

    def send_message(self, message, from_addr, to_addrs):
        import smtplib
        refuses = [a for a in to_addrs if a in self.serveur.refuses]
        if refuses and len(refuses) == len(to_addrs):
            raise smtplib.SMTPRecipientsRefused({a: (550, b"inconnu") for a in refuses})
        self.serveur.messages.append((self.identifiant, from_addr, list(to_addrs), message))
        return {a: (550, b"inconnu") for a in refuses}

    def quit(self):
        pass

    def close(self):
        pass


@pytest.fixture
def cle_chiffrement(monkeypatch):
    from cryptography.fernet import Fernet
    cle = Fernet.generate_key().decode()
    monkeypatch.setenv("CLE_CHIFFREMENT", cle)
    return cle


@pytest.fixture
def dns(monkeypatch):
    faux = FauxDNS()
    monkeypatch.setattr(socket, "getaddrinfo", faux)
    return faux


@pytest.fixture
def smtp_simule(monkeypatch, cle_chiffrement, dns):
    """Clé de chiffrement posée, DNS et serveur SMTP simulés."""
    import shared.smtp
    serveur = FauxServeurSmtp()
    monkeypatch.setattr(shared.smtp, "_nouvelle_connexion", serveur.connexion)
    return serveur


def compte_verifie(serveur, user_id, adresse, mot_de_passe=None, mode_test=False):
    """Enregistre un compte d'envoi Gmail vérifié pour user_id, que le faux
    serveur `serveur` accepte, en envoi réel sauf mode_test=True (un compte
    neuf est créé en mode test). Retourne le mot de passe."""
    from database import compte_envoi_db
    mot_de_passe = mot_de_passe or f"mdp-de-{adresse}"
    compte_envoi_db.enregistrer_compte(user_id, {
        "preset": "gmail", "adresse": adresse, "nom_affiche": "", "serveur": "smtp.gmail.com",
        "port": 465, "chiffrement": "ssl", "identifiant": adresse}, mot_de_passe)
    compte_envoi_db.marquer_verification(user_id, True)
    compte_envoi_db.definir_mode_test(user_id, mode_test)
    serveur.comptes[adresse] = mot_de_passe
    return mot_de_passe


# ─── Threads de test ──────────────────────────────────────────────────────────
DELAI_THREADS = 10   # secondes : au-delà, un thread de test est considéré bloqué


def en_parallele(fonction, nombre, delai=DELAI_THREADS):
    """Lance `nombre` threads qui appellent fonction() au même moment
    (barrière avec délai), les attend avec un délai, et échoue si l'un d'eux
    ne s'est pas terminé. Threads démons : un thread bloqué n'empêche jamais
    pytest de s'arrêter. Retourne les exceptions levées dans les threads."""
    depart = threading.Barrier(nombre, timeout=delai)
    erreurs = []

    def cible():
        try:
            depart.wait()
            fonction()
        except Exception as e:
            erreurs.append(e)

    fils = [threading.Thread(target=cible, daemon=True) for _ in range(nombre)]
    for f in fils:
        f.start()
    fin = time.monotonic() + delai
    for f in fils:
        f.join(max(0.0, fin - time.monotonic()))
    bloques = [f.name for f in fils if f.is_alive()]
    assert not bloques, f"threads encore vivants après {delai} s : {bloques}"
    return erreurs


# ─── Base ─────────────────────────────────────────────────────────────────────
_FICHIER_BASE = _TMP / "test.db"
_MODELE_BASE = _TMP / "modele.db"


@pytest.fixture(scope="session")
def modele_base():
    """Base vide au schéma Alembic (upgrade head), créée une seule fois."""
    migrer(f"sqlite:///{_MODELE_BASE}")
    return _MODELE_BASE


@pytest.fixture(autouse=True)
def base(modele_base):
    """Base vide et fraîche pour chaque test : copie du modèle migré."""
    engine.dispose()
    shutil.copyfile(modele_base, _FICHIER_BASE)
    yield
    engine.dispose()


# ─── Clients ──────────────────────────────────────────────────────────────────
@pytest.fixture
def client():
    with ClientDeMode(main.app) as c:
        yield c


class ClientDeMode(TestClient):
    """Client d'un onglet ouvert sur /<mode> : comme le front, ajoute
    mode=<mode> à chaque appel /api/ qui n'en donne pas. mode = None : rien
    n'est ajouté (requête sans mode)."""
    mode = "alternance"

    def request(self, method, url, *, params=None, **kwargs):
        texte = str(url)
        if self.mode and texte.startswith("/api/") and "mode=" not in texte and "mode" not in (params or {}):
            params = {**dict(params or {}), "mode": self.mode}
        return super().request(method, url, params=params, **kwargs)


def pdf_reel(marque: str = "") -> bytes:
    """Petit PDF valide (lu par pdfinfo) ; `marque` en commentaire, pour
    distinguer deux fichiers (securite : le contenu des PDF est vérifié)."""
    objets = [b"<< /Type /Catalog /Pages 2 0 R >>",
              b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
              b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>"]
    sortie = b"%PDF-1.4\n%" + marque.encode() + b"\n"
    positions = []
    for i, corps in enumerate(objets, 1):
        positions.append(len(sortie))
        sortie += f"{i} 0 obj\n".encode() + corps + b"\nendobj\n"
    xref = len(sortie)
    sortie += f"xref\n0 {len(objets) + 1}\n0000000000 65535 f \n".encode()
    sortie += b"".join(f"{p:010d} 00000 n \n".encode() for p in positions)
    sortie += f"trailer\n<< /Size {len(objets) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return sortie


@pytest.fixture
def code_invitation(monkeypatch):
    monkeypatch.setenv("CODE_INVITATION", CODE)
    return CODE


def code_pour_inscription() -> str:
    """CODE (CODE_INVITATION) pour le premier compte d'une base vide, sinon
    un code à usage unique tout neuf (securite)."""
    from auth import invitations
    db = SessionLocal()
    try:
        if db.query(User.id).first() is None:
            return CODE
        return invitations.creer(db, None)[0]
    finally:
        db.close()


def inscrire(email, **profil):
    """Crée un compte via /register et renvoie (client connecté, user_id)."""
    c = ClientDeMode(main.app)
    r = c.post("/register", data={"email": email, "mot_de_passe": MOT_DE_PASSE,
                                  "code_invitation": code_pour_inscription(), "compris": "oui", **profil},
               follow_redirects=False)
    assert r.status_code == 303, r.text
    db = SessionLocal()
    try:
        user_id = db.query(User).filter_by(email=email).one().id
    finally:
        db.close()
    return c, user_id


@pytest.fixture
def utilisateur(code_invitation):
    """Fabrique d'utilisateurs connectés : utilisateur("a@test.fr") -> (client, id)."""
    return inscrire


def logs_texte(client) -> str:
    """Journal en mémoire de l'utilisateur connecté sur ce client (l'ancienne
    route /api/logs, retirée : aucun écran ne l'affichait)."""
    import json
    from database.connexion import SessionLocal
    from database.models import User
    from routes import commun
    email = client.get("/api/compte").json()["email"]
    db = SessionLocal()
    try:
        uid = db.query(User).filter_by(email=email).one().id
    finally:
        db.close()
    return json.dumps(commun.pipelines.logs(uid), ensure_ascii=False)
