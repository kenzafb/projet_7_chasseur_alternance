"""Lecture sûre des pages du scraper (D291) : adresses privées, locales et de
bouclage refusées, à chaque redirection et à l'adresse même de la
connexion ; 2 Mo au plus par page ; durée totale bornée. Essais contre de
vrais serveurs HTTP locaux (127.0.0.1 joue un site public, 127.0.0.2 une
machine du réseau local)."""

import gzip
import ipaddress
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

import spontanees.lecture_site as L
from shared import requete_sure as R


# Vraies fonctions réseau, prises avant la garde des tests (conftest, pas_de_reseau)
_CONNECT, _CREATE, _GETADDRINFO = socket.socket.connect, socket.create_connection, socket.getaddrinfo


def _bouclage(hote) -> bool:
    try:
        return ipaddress.ip_address(str(hote)).is_loopback
    except ValueError:
        return hote == "localhost"


@pytest.fixture(autouse=True)
def bouclage_seulement(monkeypatch):
    """Connexions permises vers 127.0.0.0/8 seulement (serveurs du test)."""
    from tests.conftest import _ReseauInterdit

    def connect(sock, adresse):
        if not _bouclage(adresse[0]):
            raise _ReseauInterdit(f"accès réseau interdit pendant les tests : {adresse}")
        return _CONNECT(sock, adresse)

    def getaddrinfo(hote, *a, **k):
        if not _bouclage(hote):
            raise _ReseauInterdit(f"résolution interdite pendant les tests : {hote}")
        return _GETADDRINFO(hote, *a, **k)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket, "create_connection", _CREATE)


class _Serveur:
    def __init__(self, hote):
        self.demandes = []
        serveur = self

        class Gestion(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _envoyer(self, statut, corps=b"", entetes=()):
                self.send_response(statut)
                for k, v in entetes:
                    self.send_header(k, v)
                if not any(k.lower() in ("content-length", "transfer-encoding") for k, _ in entetes):
                    self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                self.wfile.write(corps)

            def do_GET(self):
                serveur.demandes.append((self.path, self.headers.get("Host")))
                route = serveur.routes.get(self.path.split("?")[0])
                if route is None:
                    return self._envoyer(404, b"introuvable")
                route(self)

        self.routes = {}
        self.http = ThreadingHTTPServer((hote, 0), Gestion)
        self.port = self.http.server_port
        self.base = f"http://{hote}:{self.port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def page(self, chemin, html, statut=200):
        self.routes[chemin] = lambda h: h._envoyer(statut, html.encode(), [("Content-Type", "text/html; charset=utf-8")])

    def redirection(self, chemin, cible):
        self.routes[chemin] = lambda h: h._envoyer(302, b"", [("Location", cible)])

    def arreter(self):
        self.http.shutdown()
        self.http.server_close()


@pytest.fixture
def public(monkeypatch):
    """127.0.0.1 tient lieu d'adresse publique ; toute autre adresse locale reste interdite."""
    vraie = R.adresse_interdite
    monkeypatch.setattr(R, "adresse_interdite", lambda ip: False if ip == "127.0.0.1" else vraie(ip))
    s = _Serveur("127.0.0.1")
    yield s
    s.arreter()


@pytest.fixture
def interne():
    s = _Serveur("127.0.0.2")       # Ollama, routeur, autre conteneur...
    s.page("/api/tags", "secret du réseau local")
    yield s
    s.arreter()


# ─── Adresses ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("ip", [
    "127.0.0.1", "127.8.9.10", "10.1.2.3", "172.16.0.1", "172.31.250.1", "192.168.1.1", "169.254.169.254",
    "100.100.100.100", "100.64.0.1", "0.0.0.0", "224.0.0.1", "255.255.255.255", "198.18.0.1",
    "::1", "::", "fe80::1", "fc00::1", "fd7a:115c:a1e0::1", "ff02::1",
    "::ffff:127.0.0.1", "::ffff:10.0.0.1", "64:ff9b::7f00:1", "2002:7f00:1::1", "pas une adresse",
])
def test_adresses_interdites(ip):
    assert R.adresse_interdite(ip)


@pytest.mark.parametrize("ip", ["93.184.216.34", "1.1.1.1", "2606:4700:4700::1111", "::ffff:93.184.216.34"])
def test_adresses_publiques(ip):
    assert not R.adresse_interdite(ip)


def test_toutes_les_reponses_du_dns_doivent_etre_publiques(monkeypatch):
    monkeypatch.setattr(R, "_resoudre", lambda h, p: [(2, 1, 6, "", ("93.184.216.34", p)), (2, 1, 6, "", ("10.0.0.5", p))])
    with pytest.raises(R.AdresseInterdite, match="10.0.0.5"):
        R.adresse_controlee("site-mixte.fr", 443)


# ─── Connexions ───────────────────────────────────────────────────────────────
def test_bouclage_refuse_sans_aucune_connexion(interne):
    with pytest.raises(R.AdresseInterdite):
        R.obtenir(f"{interne.base}/api/tags")
    with pytest.raises(R.AdresseInterdite):
        R.obtenir(f"http://localhost:{interne.port}/api/tags")
    assert interne.demandes == []


def test_redirection_vers_le_reseau_local_refusee(public, interne):
    public.redirection("/", f"{interne.base}/api/tags")
    public.redirection("/detour", "/etape")
    public.redirection("/etape", f"{interne.base}/api/tags")
    for chemin in ("/", "/detour"):
        with pytest.raises(R.AdresseInterdite):
            R.obtenir(public.base + chemin)
    assert interne.demandes == []


def test_redirection_vers_un_autre_protocole_refusee(public):
    public.redirection("/", "file:///etc/passwd")
    with pytest.raises(R.AdresseInterdite, match="protocole"):
        R.obtenir(public.base + "/")


def test_redirections_suivies_et_comptees(public):
    public.page("/fin", "<html>arrivée</html>")
    public.redirection("/a", "/b")
    public.redirection("/b", "/fin")
    r = R.obtenir(public.base + "/a")
    assert r.status_code == 200 and r.text == "<html>arrivée</html>" and r.url == public.base + "/fin"
    public.redirection("/boucle", "/boucle")
    with pytest.raises(R.TropDeRedirections):
        R.obtenir(public.base + "/boucle")


def test_adresse_controlee_est_celle_de_la_connexion(public, monkeypatch):
    """Le DNS change de réponse entre deux connexions (rebinding) : chaque
    connexion résout une fois, contrôle, et se connecte à CETTE adresse ; le
    nom reste dans l'en-tête Host."""
    public.page("/", "<html>ok</html>")
    reponses = iter([["127.0.0.1"], ["127.0.0.2"]])
    appels = []

    def dns(hote, port):
        appels.append(hote)
        return [(2, 1, 6, "", (ip, port)) for ip in next(reponses)]

    monkeypatch.setattr(R, "_resoudre", dns)
    url = f"http://site-change.fr:{public.port}/"
    assert R.obtenir(url).text == "<html>ok</html>"
    assert appels == ["site-change.fr"]                       # une seule résolution pour la connexion
    assert public.demandes[-1] == ("/", f"site-change.fr:{public.port}")
    with pytest.raises(R.AdresseInterdite, match="127.0.0.2"):
        R.obtenir(url)                                          # nouvelle connexion, nouvelle réponse : refusée
    assert len(public.demandes) == 1


def test_aucun_proxy_de_l_environnement(monkeypatch, public):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.2:9")
    monkeypatch.setenv("http_proxy", "http://127.0.0.2:9")
    public.page("/", "<html>direct</html>")
    assert R.obtenir(public.base + "/").text == "<html>direct</html>"


# ─── Taille et durée ──────────────────────────────────────────────────────────
def test_page_coupee_a_2_mo(public):
    public.page("/grosse", "x" * (5 * 1024 * 1024))
    r = R.obtenir(public.base + "/grosse")
    assert r.coupee and len(r.content) == R.TAILLE_MAX == 2 * 1024 * 1024


def test_page_compressee_coupee_apres_decompression(public):
    bombe = gzip.compress(b"a" * (50 * 1024 * 1024))
    public.routes["/bombe"] = lambda h: h._envoyer(200, bombe, [("Content-Type", "text/html"),
                                                               ("Content-Encoding", "gzip")])
    r = R.obtenir(public.base + "/bombe")
    assert r.coupee and len(r.content) == R.TAILLE_MAX


def test_page_ordinaire_entiere(public):
    public.page("/", "<html>é</html>")
    r = R.obtenir(public.base + "/")
    assert not r.coupee and r.text == "<html>é</html>"


def test_duree_totale_bornee_pendant_la_lecture(public):
    """Un octet toutes les 0,3 s : chaque lecture réussit avant le délai
    réseau, mais la page entière ne tient pas plus que la durée totale."""
    def goutte(h):
        h.send_response(200)
        h.send_header("Content-Type", "text/html")
        h.send_header("Content-Length", "1000")
        h.end_headers()
        try:
            for _ in range(1000):
                h.wfile.write(b"x")
                h.wfile.flush()
                time.sleep(0.3)
        except OSError:
            pass
    public.routes["/goutte"] = goutte
    debut = time.monotonic()
    with pytest.raises(R.DureeDepassee):
        R.obtenir(public.base + "/goutte", duree_max=1.5)
    assert time.monotonic() - debut < 4


# ─── Lecteur de sites ─────────────────────────────────────────────────────────
def test_lecteur_de_site_par_defaut_controle(public, interne, monkeypatch):
    """Le lecteur du scraper passe par la lecture sûre : une page qui
    redirige vers le réseau local est notée en erreur, rien n'est lu."""
    monkeypatch.setattr(L, "PAUSE_S", (0, 0))
    monkeypatch.setattr(L, "_session", {"http": None})
    public.routes["/robots.txt"] = lambda h: h._envoyer(404, b"")
    public.redirection("/contact", f"{interne.base}/api/tags")
    lecteur = L.LecteurSite(public.base)
    assert lecteur.lire(public.base + "/contact") == (None, None)
    assert lecteur.erreurs == [(public.base + "/contact", "AdresseInterdite")]
    assert interne.demandes == []
    assert isinstance(L._session["http"], requests.Session) and L._session["http"].trust_env is False
