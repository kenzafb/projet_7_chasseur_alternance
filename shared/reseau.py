"""
shared/reseau.py
================
Accès à internet pour la campagne automatique (D218, D219, D226) : au
démarrage, et dès qu'une recherche ou un envoi échoue, la campagne vérifie
que la connexion est là ; sinon, pause, nouvel essai toutes les 30 s,
jusqu'à l'heure butoir (CAMPAGNE_HEURE_BUTOIR, 13:00), et 30 min au moins
pour une coupure qui commence peu avant ou après elle. Une coupure ne compte
ni comme une panne du moteur de recherche (D187), ni comme une entreprise
sans site, ni comme un serveur SMTP en panne.

Connexion présente dès qu'UNE cible répond, quel que soit le statut HTTP
(une page d'erreur, un 405 sur HEAD, prouvent que le réseau passe). Chaque
échec est journalisé avec sa cause par cible (nom introuvable, délai,
refus, proxy, certificat) et l'état vu par NetworkManager (D226).
"""

import subprocess
import threading
import time
from datetime import datetime, timedelta

import requests

CIBLES = ("https://recherche-entreprises.api.gouv.fr", "https://www.wikidata.org")
ESSAI_S = 30                 # entre deux essais
HEURE_BUTOIR = "13:00"       # au-delà : la campagne s'arrête
ATTENTE_MIN_S = 30 * 60      # coupure commencée peu avant la butoir, ou après : attendue au moins ça
DELAI_S = 10                 # par essai et par cible
RAPPEL_S = 10 * 60           # même cause qu'à l'essai précédent : une ligne au plus toutes les 10 min


def _cause(e: Exception) -> str:
    """Cause lisible d'un échec de requests (sans l'URL ni la pile)."""
    texte = str(e)
    if isinstance(e, requests.exceptions.ProxyError):
        return "proxy refusé ou injoignable"
    if isinstance(e, requests.exceptions.SSLError):
        return "certificat ou TLS refusé (portail captif ?)"
    if isinstance(e, requests.exceptions.Timeout):
        return f"délai dépassé ({DELAI_S} s)"
    if isinstance(e, requests.exceptions.ConnectionError):
        if any(m in texte for m in ("NameResolution", "Name or service not known", "getaddrinfo",
                                    "Temporary failure in name resolution", "No address associated")):
            return "nom introuvable (DNS)"
        if "Connection refused" in texte:
            return "connexion refusée"
        if "Network is unreachable" in texte or "No route to host" in texte:
            return "réseau injoignable (pas de route)"
        return "connexion impossible"
    return type(e).__name__


def _joindre(url: str) -> str:
    """Seul accès réseau du module (remplacé dans les tests) : "" si la
    cible répond (n'importe quel statut HTTP), sinon la cause de l'échec."""
    try:
        requests.head(url, timeout=DELAI_S, allow_redirects=False)
        return ""
    except requests.RequestException as e:
        return _cause(e)


_ETATS_NM = {"full": "internet", "limited": "réseau local sans internet", "portal": "portail captif",
             "none": "aucun réseau", "unknown": "inconnu"}


def _etat_systeme() -> str:
    """État de la connexion selon NetworkManager (remplacé dans les tests) ;
    "" s'il ne répond pas."""
    try:
        sortie = subprocess.run(["nmcli", "-t", "-f", "STATE,CONNECTIVITY", "general"], capture_output=True,
                                text=True, timeout=3, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""
    etat, _, connectivite = sortie.partition(":")
    return f"NetworkManager : {etat}, {_ETATS_NM.get(connectivite, connectivite)}" if etat else ""


def essayer() -> dict[str, str]:
    """{cible: cause} ; vide dès qu'une cible répond (les suivantes ne sont pas essayées)."""
    causes = {}
    for url in CIBLES:
        cause = _joindre(url)
        if not cause:
            return {}
        causes[url] = cause
    return causes


def en_ligne() -> bool:
    return not essayer()


def duree_lisible(secondes: float) -> str:
    """« 45 s », « 12 min », « 1 h 06 »."""
    return _duree(secondes)


def _duree(secondes: float) -> str:
    if secondes < 90:
        return f"{round(secondes)} s"
    minutes = round(secondes / 60)
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60:02d}"


class Reseau:
    """Attente de la connexion, au rythme de l'horloge de la campagne.
    arret() : vrai si la campagne doit s'arrêter (Ctrl+C, SIGTERM).
    au_retour(debut, revenue, ou) : appelé quand la connexion revient avant
    la butoir. butoir : fixée par fixer_butoir (jour de la campagne), sinon
    le jour de la première coupure."""

    def __init__(self, horloge, log, arret=lambda: False, essai_s: float = ESSAI_S,
                 heure_butoir: str = HEURE_BUTOIR, au_retour=None):
        self.horloge, self.log, self.arret = horloge, log, arret
        self.essai_s, self.heure_butoir, self.au_retour = essai_s, heure_butoir, au_retour
        self.butoir: datetime | None = None
        self.coupures = 0                   # coupures vues (revenues ou non)
        self.secondes_coupees = 0.0         # durée des coupures revenues (D258 : hors du délai de recherche)
        self.perdu_depuis: datetime | None = None   # abandon : début de la coupure
        self.fin_attente: datetime | None = None    # abandon : fin de l'attente
        self.en_attente: datetime | None = None     # début de la coupure attendue en ce moment (suivi)
        self._dernier_echec = ("", None, 0)         # (texte, heure de la ligne, essais depuis)
        # Préparation et envoi en parallèle : une seule attente à la fois ; le
        # second fil attend la fin de la première, puis réessaie
        self._une_attente = threading.Lock()

    def fixer_butoir(self, jour: datetime):
        heures, minutes = map(int, self.heure_butoir.split(":"))
        self.butoir = jour.replace(hour=heures, minute=minutes, second=0, microsecond=0)

    def en_ligne(self) -> bool:
        """Vrai dès qu'une cible répond ; sinon, la cause est journalisée."""
        causes = essayer()
        if not causes:
            self._dernier_echec = ("", None, 0)
            return True
        self._journaliser_echec(causes)
        return False

    def _journaliser_echec(self, causes: dict[str, str]):
        """Une ligne par échec ; la même cause qu'à l'essai précédent n'est
        redite que toutes les RAPPEL_S, avec le nombre d'essais."""
        texte = " ; ".join(f"{url.split('//')[-1]} : {cause}" for url, cause in causes.items())
        if etat := _etat_systeme():
            texte += f" | {etat}"
        precedent, quand, essais = self._dernier_echec
        maintenant = self.horloge.maintenant()
        if texte == precedent and quand is not None and (maintenant - quand).total_seconds() < RAPPEL_S:
            self._dernier_echec = (texte, quand, essais + 1)
            return
        suite = f" (même cause, {essais + 1} essais de plus depuis {quand:%H:%M})" if texte == precedent else ""
        self.log(f"🌐 Essai de connexion échoué : {texte}{suite}")
        self._dernier_echec = (texte, maintenant, 0)

    def attendre(self, ou: str) -> bool:
        """Vrai dès que la connexion est là (tout de suite si elle n'est pas
        coupée) ; faux à la butoir sans elle, ou sur arrêt demandé. Appelable
        de deux fils : une seule attente (journal, compte des coupures) à la fois."""
        with self._une_attente:
            return self._attendre_seul(ou)

    def _attendre_seul(self, ou: str) -> bool:
        if self.en_ligne():
            return True
        if self.perdu_depuis is not None:      # déjà abandonné : la campagne s'arrête
            return False
        debut = self.horloge.maintenant()
        if self.butoir is None:
            self.fixer_butoir(debut)
        fin = max(self.butoir, debut + timedelta(seconds=ATTENTE_MIN_S))
        self.coupures += 1
        self.log(f"🌐 Pas d'accès internet ({ou}) : pause, nouvel essai toutes les {self.essai_s:g} s "
                 f"jusqu'à {fin:%H:%M}.")
        depart = time.monotonic()
        attente_max = (fin - debut).total_seconds()
        self.en_attente = debut
        try:
            return self._attendre(ou, debut, fin, depart, attente_max)
        finally:
            self.en_attente = None

    def _attendre(self, ou, debut, fin, depart, attente_max) -> bool:
        while not self.arret():
            # Horloge reculée (changement d'heure, NTP) : le temps écoulé réel compte aussi
            ecoule = max((self.horloge.maintenant() - debut).total_seconds(), time.monotonic() - depart)
            if ecoule >= attente_max:
                self.perdu_depuis, self.fin_attente = debut, self.horloge.maintenant()
                self.log(f"🌐 Toujours pas d'accès internet à {fin:%H:%M} ({ou}), coupure depuis {debut:%H:%M} : "
                         "arrêt.")
                return False
            self.horloge.dormir(min(self.essai_s, attente_max - ecoule))
            if self.en_ligne():
                revenue = self.horloge.maintenant()
                self.secondes_coupees += max(0.0, (revenue - debut).total_seconds())
                self.log(f"🌐 Connexion revenue à {revenue:%H:%M} après {_duree((revenue - debut).total_seconds())} : "
                         f"reprise ({ou}).")
                if self.au_retour:
                    self.au_retour(debut, revenue, ou)
                return True
        return False
