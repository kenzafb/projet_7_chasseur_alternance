"""
shared/requete_sure.py
======================
Lecture d'une page d'un site extérieur par le scraper (D291), sans jamais
atteindre la machine elle-même ni le réseau local (Ollama, routeur, autres
conteneurs, Tailscale) :

  - le nom du site est résolu une seule fois par connexion, et TOUTES les
    adresses obtenues doivent être publiques : ni privée, ni de bouclage,
    ni locale de lien, ni partagée (100.64.0.0/10, Tailscale), ni
    multidiffusion, ni réservée ; une adresse IPv6 qui en contient une
    IPv4 est jugée sur celle-ci ;
  - la connexion se fait à l'adresse contrôlée, pas à une nouvelle
    résolution du nom : un nom qui change de réponse entre le contrôle et
    la connexion ne passe pas. Le nom reste utilisé pour TLS (SNI,
    certificat) et pour l'en-tête Host ;
  - redirections suivies à la main, au plus MAX_REDIRECTIONS, chacune
    recontrôlée (http ou https seulement, adresse à la connexion) ;
  - au plus TAILLE_MAX octets lus par page, décompressés : au-delà, la page
    est coupée (attribut « coupee » de la réponse) ;
  - durée totale bornée (DUREE_MAX_S), redirections comprises, contrôlée
    pendant la lecture : un serveur qui envoie un octet de temps en temps
    ne tient pas plus longtemps ;
  - aucun proxy de l'environnement.
"""

import ipaddress
import socket
import time
from urllib.parse import urljoin, urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.exceptions import ConnectTimeoutError, NameResolutionError, NewConnectionError
from urllib3.util.connection import create_connection

TAILLE_MAX = 2 * 1024 * 1024     # octets lus par page, après décompression
DUREE_MAX_S = 20                 # par page, redirections comprises
MAX_REDIRECTIONS = 5
BLOC = 64 * 1024
REDIRECTIONS = (301, 302, 303, 307, 308)
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class AdresseInterdite(requests.ConnectionError):
    """Adresse privée, locale ou de bouclage, ou protocole autre que http(s)."""


class DureeDepassee(requests.Timeout):
    """Page plus longue à lire que DUREE_MAX_S."""


class TropDeRedirections(requests.TooManyRedirects):
    pass


def adresse_interdite(ip: str) -> bool:
    """Vrai si l'adresse n'est pas une adresse publique d'internet."""
    try:
        a = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return True
    if a.version == 6:
        embarquee = a.ipv4_mapped or a.sixtofour or (a.teredo[1] if a.teredo else None)
        if embarquee is None and a in _NAT64:
            embarquee = ipaddress.IPv4Address(int(a) & 0xFFFFFFFF)
        if embarquee is not None:
            a = embarquee
    return not a.is_global or a.is_multicast


def _resoudre(hote: str, port: int):
    """Réponses du DNS (point de remplacement des tests)."""
    return socket.getaddrinfo(hote, port, type=socket.SOCK_STREAM)


def adresse_controlee(hote: str, port: int) -> str:
    """Adresse à laquelle se connecter : la première réponse du DNS, si
    toutes sont publiques ; AdresseInterdite sinon."""
    hote = (hote or "").strip("[]")
    ips = list(dict.fromkeys(info[4][0] for info in _resoudre(hote, port)))
    if not ips:
        raise socket.gaierror(f"aucune adresse pour {hote}")
    refusees = [ip for ip in ips if adresse_interdite(ip)]
    if refusees:
        raise AdresseInterdite(f"{hote} : adresse {refusees[0]} refusée (privée, locale ou de bouclage)")
    return ips[0]


def _connecter(c):
    """Remplace HTTPConnection._new_conn : résolution contrôlée, puis
    connexion à cette adresse précise."""
    try:
        ip = adresse_controlee(c._dns_host, c.port)
    except socket.gaierror as e:
        raise NameResolutionError(c.host, c, e) from e
    try:
        return create_connection((ip, c.port), c.timeout, source_address=c.source_address,
                                 socket_options=c.socket_options)
    except socket.timeout as e:
        raise ConnectTimeoutError(c, f"Connexion à {c.host} ({ip}) : délai dépassé") from e
    except OSError as e:
        raise NewConnectionError(c, f"Connexion à {c.host} ({ip}) impossible : {e}") from e


class _ConnexionHTTP(HTTPConnection):
    def _new_conn(self):
        return _connecter(self)


class _ConnexionHTTPS(HTTPSConnection):
    def _new_conn(self):
        return _connecter(self)


class _PoolHTTP(HTTPConnectionPool):
    ConnectionCls = _ConnexionHTTP


class _PoolHTTPS(HTTPSConnectionPool):
    ConnectionCls = _ConnexionHTTPS


class AdaptateurSur(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {"http": _PoolHTTP, "https": _PoolHTTPS}


def session_sure() -> requests.Session:
    """Session dont chaque connexion passe par adresse_controlee, sans
    proxy de l'environnement."""
    s = requests.Session()
    s.trust_env = False
    adaptateur = AdaptateurSur()
    s.mount("http://", adaptateur)
    s.mount("https://", adaptateur)
    return s


def _interdite_dans(e: BaseException) -> AdresseInterdite | None:
    """L'AdresseInterdite levée à la connexion, que urllib3 et requests
    enveloppent dans une ConnectionError."""
    vues, pile = set(), [e]
    while pile:
        x = pile.pop()
        if x is None or id(x) in vues:
            continue
        vues.add(id(x))
        if isinstance(x, AdresseInterdite):
            return x
        pile.extend([x.__cause__, x.__context__, getattr(x, "reason", None),
                     *(a for a in getattr(x, "args", ()) if isinstance(a, BaseException))])
    return None


def _lire_corps(r, taille_max: int, fin: float, horloge) -> tuple[bytes, bool]:
    """Corps décompressé, au plus taille_max octets ; (corps, coupé)."""
    morceaux, total = [], 0
    while True:
        if horloge() > fin:
            raise DureeDepassee(f"{r.url} : plus de {DUREE_MAX_S} s pour lire la page")
        # read1 rend ce qui est arrivé, sans attendre un bloc entier : la durée est revue à chaque morceau
        bloc = r.raw.read1(min(BLOC, taille_max - total + 1), decode_content=True)
        if not bloc:
            return b"".join(morceaux), False
        morceaux.append(bloc)
        total += len(bloc)
        if total > taille_max:
            return b"".join(morceaux)[:taille_max], True


def obtenir(url: str, *, http=None, headers=None, delai: float = 8, taille_max: int = TAILLE_MAX,
            duree_max: float = DUREE_MAX_S, max_redirections: int = MAX_REDIRECTIONS, horloge=time.monotonic):
    """Réponse de la page (redirections suivies et contrôlées), son corps lu
    dans les limites ; r.url est l'adresse finale, r.coupee dit si la page a
    été coupée. Lève une requests.RequestException (AdresseInterdite,
    DureeDepassee, TropDeRedirections...) sinon."""
    http = http or session_sure()
    fin = horloge() + duree_max
    for _ in range(max_redirections + 1):
        if urlparse(url).scheme.lower() not in ("http", "https"):
            raise AdresseInterdite(f"protocole refusé : {url[:80]}")
        reste = fin - horloge()
        if reste <= 0:
            raise DureeDepassee(f"{url} : plus de {duree_max} s")
        try:
            r = http.get(url, headers=headers, timeout=min(delai, reste), allow_redirects=False, stream=True)
        except requests.ConnectionError as e:
            if (interdite := _interdite_dans(e)) is not None and interdite is not e:
                raise AdresseInterdite(str(interdite)) from e
            raise
        try:
            if r.status_code in REDIRECTIONS and r.headers.get("location"):
                url = urljoin(url, r.headers["location"].strip())
                continue
            corps, coupee = _lire_corps(r, taille_max, fin, horloge)
        finally:
            r.close()
        r._content, r._content_consumed, r.coupee = corps, True, coupee
        return r
    raise TropDeRedirections(f"plus de {max_redirections} redirections depuis {url[:80]}")
