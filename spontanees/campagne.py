"""
spontanees/campagne.py
======================
Campagne automatique d'entreprises à contacter (D213), lancée par
scripts/campagne.py. Pour chaque mode, dans l'ordre :

  1. préparation : recherche des emails par petits lots jusqu'à la cible ;
     file vide : nouvelle recherche d'entreprises ; garde-fous (durée, nombre
     d'entreprises, panne de la recherche web) ;
  2. validation : CAMPAGNE_VALIDATION=telegram, la liste part sur Telegram et
     rien n'est envoyé sans « Envoyer » avant l'heure limite ; auto, l'envoi
     suit la préparation ; interface (lancée depuis Spontanées, D266), rien
     n'est envoyé : la liste reste dans « Prêtes », validée par les cases et
     « Envoyer la sélection » ;
  3. envoi : spontanees.envoi.main, le même que l'interface, restreint à la
     liste (entreprises ET adresses) montrée.

Connexion à internet (D218, D219, shared/reseau.py) : attendue au
démarrage, et dès qu'une recherche, un envoi ou un message échoue faute de
connexion : pause, essai toutes les 30 s, jusqu'à CAMPAGNE_HEURE_BUTOIR ;
revenue avant, la campagne part ou reprend là où elle en était, message
Telegram à l'appui. Sinon : arrêt propre, et message Telegram dès son retour.

Budget par mode (D226) : CAMPAGNE_DUREE_MAX_MODE minutes et
CAMPAGNE_ENTREPRISES_MAX_MODE entreprises examinées au plus, indépendants
du plafond d'entreprises du profil ; au bout, la liste prête part et le mode
suivant commence.

Suivi sur Telegram (D226) : un message d'avancement par mode, modifié au
plus toutes les 2 minutes et seulement s'il a changé ; /etat y répond avec
le même contenu, /aide liste les commandes. Une campagne interrompue (PC
éteint, processus tué) est signalée au lancement suivant, comme le message
de fin resté sans connexion.

Tous les modes sont préparés avant d'attendre les réponses : attendre le
premier bloquerait le suivant. Verrous : la campagne (une seule à la fois) et
« spontanees » de l'utilisateur, partagé avec l'interface et tenu seulement
pendant une recherche ou un envoi, pas pendant l'attente d'une réponse.

Envoi en parallèle (D230, CAMPAGNE_ENVOI_PARALLELE, oui par défaut) : un
mode validé (« Envoyer », ou validation auto) part tout de suite dans un fil
à part, pendant que les modes suivants se préparent. Un seul envoi à la fois
(file, un seul fil) ; le plafond du jour reste réservé mail par mail en base
(compte_envoi_db.reserver_envoi) ; l'envoi n'écrit que les lignes envoyées
(D213). « spontanees » est tenu tant que la préparation OU l'envoi tourne
(compteur), jamais pris deux fois. Un message Telegram d'avancement pour
l'envoi, distinct de celui de la préparation ; /etat montre les deux. Arrêt :
les deux s'arrêtent ; pas d'extinction ni de veille tant que l'un tourne.
"""

import os
import queue
import re
import secrets
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from database import campagnes_db
from database.compte_envoi_db import envois_du_jour
from database.dates import maintenant_affichage
from database.entreprises_db import compter_a_scraper, lire_entreprises
from database.profil_db import lire_profil
from shared import config, extinction
from shared.chiffrement import ChiffrementIndisponible
from shared.erreurs import ErreurUtilisateur
from shared.journal import journaliser
from shared.modes import get_mode
from shared.pipelines import SPONTANEES
from shared.reseau import ESSAI_S, HEURE_BUTOIR, Reseau, duree_lisible
from shared.telegram import Clic, Commande, ErreurTelegram, Telegram
from shared.verrous import CAMPAGNE, Verrou, nom_pipeline, occupes
from spontanees import envoi, recherche_emails, recuperation

LOT = 5                          # entreprises par lot de recherche d'emails
NOUVELLES_ENTREPRISES = 100      # par nouvelle recherche Sirene, LBA
PAUSE_ENVOIS = (120, 300)        # secondes entre deux mails
ATTENTE_INTERFACE_S = 15 * 60    # l'interface tient le verrou : attente au plus
ATTENTE_TELEGRAM_S = 25          # interrogation longue
# Heures calmes (D258) : de CALME_DEBUT à l'heure de fin de recherche, les
# messages Telegram partent sans sonnerie ; la liste à valider attend la fin
# des heures calmes et sonne
CALME_DEBUT = "22:00"
# Liste à valider restée sans réponse : rappel Telegram, avec ses boutons, à
# ces heures (avant l'heure limite seulement, D265)
RAPPELS = ("12:00", "15:00")
DELAI_EXTINCTION_S = 120
REPRISE_ECOUTE_S = 5             # Telegram injoignable : avant de réessayer
RETOUR_MAX_S = 12 * 3600       # arrêt faute de connexion : message au retour, attendu au plus
AVANT_PROCHAINE_S = 10 * 60    # ... et fini avant la prochaine campagne, que le minuteur lance
AVANCEMENT_S = 120             # message d'avancement : modifié au plus une fois par période
# Envoi coupé (serveur SMTP injoignable, connexion réinitialisée) : nouvel
# essai du même mail après ces délais, puis toutes les 15 min, tant que
# l'heure limite n'est pas atteinte (D265)
REPRISE_SMTP_S = (60, 120, 240, 480, 900)
EN_ATTENTE = "message_en_attente.txt"   # dans config.CAMPAGNE_DIR : message de fin jamais parti
_LIGNE_ENTREPRISE = re.compile(r"^\[(\d+)/(\d+)\] (.+)$")     # « [283/5000] DOCTOLIB » (recherche_emails)
AIDE = ("Commandes du Chasseur, pendant une campagne :\n/etat : où en est la campagne (étape, entreprises "
        "examinées, emails prêts, temps, entreprise en cours)\n/aide : ce message\n"
        "Hors campagne, personne ne répond : le bot ne tourne que pendant elle.")
JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
VALIDATIONS = ("telegram", "auto", "interface")
FINS = ("demander", "eteindre", "veille", "rien")
LIBELLES_FIN = {extinction.ETEINDRE: "Extinction", extinction.VEILLE: "Mise en veille"}


class CampagneEnCours(Exception):
    """Une autre campagne tient le verrou."""


# ─── Réglages ─────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Reglages:
    cible: int = 30
    validation: str = "telegram"
    heure_limite: str = "16:00"
    duree_max_min: int = 90        # par mode et par campagne (D226), hors de la nuit
    heure_fin_recherche: str = "07:30"   # campagne de nuit (D258) : recherche jusqu'à cette heure
    max_entreprises: int = 150     # entreprises examinées, par mode et par campagne
    fin: str = "demander"
    fin_attente_min: int = 60
    heure_butoir: str = HEURE_BUTOIR
    envoi_parallele: bool = True   # envoi d'un mode validé pendant la préparation des suivants
    duree_offres_min: int = 30     # recherche et analyse des offres au début de la campagne (D249) ; 0 : aucune

    def verifier(self) -> "Reglages":
        if self.validation not in VALIDATIONS:
            raise ErreurUtilisateur(f"CAMPAGNE_VALIDATION : {' ou '.join(VALIDATIONS)}, pas « {self.validation} ».")
        if self.fin not in FINS:
            raise ErreurUtilisateur(f"CAMPAGNE_FIN : {', '.join(FINS)}, pas « {self.fin} ».")
        for variable, heure, exemple in (("CAMPAGNE_HEURE_LIMITE", self.heure_limite, "16:00"),
                                         ("CAMPAGNE_HEURE_BUTOIR", self.heure_butoir, "13:00"),
                                         ("CAMPAGNE_HEURE_FIN_RECHERCHE", self.heure_fin_recherche, "07:30")):
            try:
                datetime.strptime(heure, "%H:%M")
            except ValueError:
                raise ErreurUtilisateur(f"{variable} : une heure comme {exemple}.") from None
        if min(self.cible, self.duree_max_min, self.max_entreprises) < 1 or min(self.fin_attente_min,
                                                                                self.duree_offres_min) < 0:
            raise ErreurUtilisateur("Réglages de la campagne : des nombres positifs sont attendus.")
        return self


_VARIABLES = {"validation": "CAMPAGNE_VALIDATION", "heure_limite": "CAMPAGNE_HEURE_LIMITE",
              "duree_max_min": "CAMPAGNE_DUREE_MAX_MODE", "max_entreprises": "CAMPAGNE_ENTREPRISES_MAX_MODE",
              "fin": "CAMPAGNE_FIN", "fin_attente_min": "CAMPAGNE_FIN_ATTENTE_MIN",
              "heure_butoir": "CAMPAGNE_HEURE_BUTOIR", "envoi_parallele": "CAMPAGNE_ENVOI_PARALLELE",
              "duree_offres_min": "CAMPAGNE_OFFRES_DUREE_MAX",
              "heure_fin_recherche": "CAMPAGNE_HEURE_FIN_RECHERCHE"}


_ANCIENNES = {"CAMPAGNE_DUREE_MAX_MIN": "CAMPAGNE_DUREE_MAX_MODE",
              "CAMPAGNE_MAX_ENTREPRISES": "CAMPAGNE_ENTREPRISES_MAX_MODE"}   # renommées (D226)


def reglages_env(cible: int = 30) -> Reglages:
    """Réglages des variables CAMPAGNE_* (vides : défauts). Une valeur
    illisible, ou une variable renommée, arrête tout : mieux vaut ne rien lancer."""
    for ancienne, nouvelle in _ANCIENNES.items():
        if os.getenv(ancienne, "").strip():
            raise ErreurUtilisateur(f"{ancienne} est remplacée par {nouvelle} (même sens, par mode) : renomme-la "
                                    "dans le .env.")
    r = Reglages(cible=cible)
    for champ, variable in _VARIABLES.items():
        texte = os.getenv(variable, "").strip()
        if not texte:
            continue
        if isinstance(getattr(r, champ), bool):
            if texte.lower() not in ("oui", "non", "true", "false", "1", "0", "yes", "no"):
                raise ErreurUtilisateur(f"{variable} : oui ou non, pas « {texte} ».")
            valeur = texte.lower() in ("oui", "true", "1", "yes")
        elif isinstance(getattr(r, champ), int):
            try:
                valeur = int(texte)
            except ValueError:
                raise ErreurUtilisateur(f"{variable} : un nombre entier est attendu, pas « {texte} ».") from None
        else:
            valeur = texte if champ.startswith("heure_") else texte.lower()
        r = replace(r, **{champ: valeur})
    return r.verifier()


class Horloge:
    """Le temps de la campagne (remplacé dans les tests)."""

    def maintenant(self) -> datetime:
        return maintenant_affichage()

    def dormir(self, secondes: float):
        time.sleep(secondes)


@dataclass
class Attente:
    """Liste prête d'un mode, en attente de « Envoyer »."""
    mode: str
    liste: list[dict]
    test: bool
    jeton: str = field(default_factory=lambda: secrets.token_hex(6))
    message_id: int = 0
    differee: bool = False      # prête pendant les heures calmes : envoyée à leur fin (D258)
    proposee_le: datetime | None = None       # liste partie sur Telegram
    rappels: set = field(default_factory=set)            # heures de RAPPELS déjà passées (D265)
    rappel_ids: list = field(default_factory=list)       # messages de rappel, aux mêmes boutons

    @property
    def annonce(self) -> str:
        """Où partiront les mails, à côté de chaque bouton « Envoyer »."""
        return ("🧪 MODE ESSAI : les mails arriveront chez toi" if self.test
                else "🔴 ENVOI RÉEL aux entreprises")


@dataclass
class _Suivi:
    """Avancement d'un mode, montré dans son message Telegram et par /etat."""
    mode: str
    debut: datetime
    message_id: int = 0
    etape: str = "préparation"
    examinees: int = 0
    pretes: int = 0
    trouves: int = 0
    en_cours: str = ""
    duree_min: int | None = None     # recherche finie : figée
    fin: str = ""                    # mode fini : ce qui s'est passé
    envoye: str = ""                 # dernier texte envoyé, sans l'heure de mise à jour
    maj: datetime | None = None


@dataclass
class _SuiviEnvoi:
    """Avancement de l'envoi d'un mode : son propre message Telegram (/etat aussi)."""
    mode: str
    debut: datetime
    total: int
    test: bool = False
    message_id: int = 0
    envoyes: int = 0
    en_cours: str = ""
    fin: str = ""
    envoye: str = ""
    maj: datetime | None = None


_LIGNE_ENVOI = re.compile(r"^\[\d+/\d+\] (?:🧪 \[TEST\] )?(.+?) → ")   # « [3/30] ACME → rh@acme.fr » (envoi)


class _ArretRecherche:
    """stop_event d'une recherche : arrêt demandé, durée écoulée, ou recherche
    web en panne (D187). Regardé entre deux entreprises."""

    def __init__(self, campagne: "Campagne", fin: datetime, quoi: str = "", detail: str = ""):
        self.campagne, self._fin = campagne, fin
        self.quoi = quoi or "durée maximale atteinte"
        self.detail = detail or f"{campagne.reglages.duree_max_min} min"
        self._coupees_avant = campagne.reseau.secondes_coupees

    @property
    def coupees(self) -> float:
        """Secondes sans connexion depuis le début de la recherche (D258)."""
        return max(0.0, self.campagne.reseau.secondes_coupees - self._coupees_avant)

    @property
    def fin(self) -> datetime:
        """Échéance repoussée de chaque minute sans connexion (D258)."""
        return self._fin + timedelta(seconds=self.coupees)

    def raison(self) -> str:
        if self.campagne.hors_ligne:
            return "pas d'accès internet"
        if self.campagne.arret:
            return "arrêt demandé"
        if self.campagne.horloge.maintenant() >= self.fin:
            coupure = f", coupure de {duree_lisible(self.coupees)} non comptée" if self.coupees >= 60 else ""
            return f"{self.quoi} ({self.detail}{coupure})"
        if recherche_emails.recherche_arretee:
            return "recherche web en panne"
        return ""

    def is_set(self) -> bool:
        self.campagne.relever_en_passant()      # entre deux entreprises : un « Envoyer » part tout de suite
        return bool(self.raison())


# Étape « trajets » (D256) : durée maximale à chaque campagne
DUREE_TRAJETS_S = 10 * 60


class _ArretOffres:
    """stop_event de la recherche et de l'analyse des offres (D249) : arrêt
    demandé, connexion coupée ou durée CAMPAGNE_OFFRES_DUREE_MAX écoulée.
    Regardé entre deux sources et entre deux offres analysées."""

    def __init__(self, campagne: "Campagne", fin: datetime):
        self.campagne, self.fin = campagne, fin

    def raison(self) -> str:
        if self.campagne.hors_ligne:
            return "pas d'accès internet"
        if self.campagne.arret:
            return "arrêt demandé"
        if self.campagne.horloge.maintenant() >= self.fin:
            return f"durée des offres atteinte ({self.campagne.reglages.duree_offres_min} min)"
        return ""

    def is_set(self) -> bool:
        return bool(self.raison())

    def wait(self, secondes: float) -> bool:
        return self.is_set()


class _ArretEnvoi:
    """stop_event d'un envoi. Dans la boucle principale, sa pause relève les
    clics Telegram ; dans le fil d'envoi, elle dort seulement (les clics
    restent à la boucle principale), en regardant l'arrêt chaque seconde."""

    def __init__(self, campagne: "Campagne", dans_fil: bool = False):
        self.campagne, self.dans_fil = campagne, dans_fil

    def is_set(self) -> bool:
        return self.campagne.arret

    def wait(self, secondes: float) -> bool:
        if self.dans_fil:
            self.campagne.dormir_fil(secondes)
        else:
            self.campagne.patienter(secondes)
        return self.is_set()


class _FilEnvoi(threading.Thread):
    """Envois des modes validés, un à la fois, dans l'ordre des validations,
    pendant que la boucle principale prépare les modes suivants."""

    def __init__(self, campagne: "Campagne"):
        super().__init__(name="envoi-campagne", daemon=True)
        self.campagne, self.file = campagne, queue.Queue()

    def run(self):
        c = self.campagne
        while (attente := self.file.get()) is not None:
            try:
                if c.arret:
                    c.abandonner_envoi(attente, "campagne arrêtée")
                else:
                    c._envoyer(attente, dans_fil=True)
            except Exception as e:   # le fil ne doit jamais mourir en silence
                c.log(f"❌ {attente.mode} : envoi interrompu par une erreur ({type(e).__name__})")
                c._noter(attente.mode, erreur=f"erreur pendant l'envoi ({type(e).__name__})")
            finally:
                c._fin_d_un_envoi(attente.mode)


class _JetonSpontanees:
    def __init__(self, campagne: "Campagne"):
        self.campagne = campagne

    def liberer(self):
        self.campagne._rendre_spontanees()


class _Ecoute(threading.Thread):
    """Lit les clics et y répond dès leur réception, quoi que fasse la campagne
    (recherche d'emails, envoi, pause) : Telegram refuse une réponse tardive.
    Les actions restent à la boucle principale."""

    def __init__(self, campagne: "Campagne"):
        super().__init__(name="ecoute-telegram", daemon=True)
        self.campagne, self.fin = campagne, threading.Event()

    def run(self):
        en_panne = False
        while not self.fin.is_set():
            try:
                self.campagne.recevoir(ATTENTE_TELEGRAM_S)
                self.campagne.avancer()
                en_panne = False
            except Exception as e:   # l'écoute ne doit jamais s'arrêter en silence
                if self.fin.is_set():
                    return
                if not en_panne:     # une ligne par panne, pas une par essai
                    self.campagne.log(f"⚠️  {e if isinstance(e, ErreurTelegram) else type(e).__name__}")
                en_panne = True
                self.fin.wait(REPRISE_ECOUTE_S)


# ─── Campagne ─────────────────────────────────────────────────────────────────
class Campagne:
    """ecoute : clics lus par un fil à part (_Ecoute) ; sinon, par la boucle
    principale quand elle attend (tests)."""

    def __init__(self, user_id: int, modes, reglages: Reglages, telegram: Telegram | None, horloge=None,
                 ecoute: bool = False, reseau: Reseau | None = None):
        self.user_id, self.modes, self.reglages = user_id, list(modes), reglages
        self.telegram, self.horloge = telegram, horloge or Horloge()
        self.arret = False                 # SIGTERM, Ctrl+C ; ou connexion absente à l'heure butoir
        self.reseau = reseau or Reseau(self.horloge, self.log, arret=lambda: self.arret,
                                       heure_butoir=reglages.heure_butoir)
        self.reseau.au_retour = self._connexion_revenue
        self._lancee = False               # attente de la connexion au démarrage passée
        self.fin_recherche: datetime | None = None   # campagne de nuit (D258) : fin de toute recherche
        self.bilan = {}                    # mode -> chiffres
        self.offres = {}                   # étape « offres » (D249) : etape, fin, ajoutees, analysees, notifiees
        self.attentes: dict[str, Attente] = {}
        self._recus = queue.SimpleQueue()  # clics auxquels il a été répondu, pas encore relevés
        self._clics: list[Clic] = []       # clics relevés, à traiter par la boucle principale
        self._avec_ecoute = ecoute
        self._ecoute: _Ecoute | None = None
        self._jeton_fin = secrets.token_hex(6)
        self._message_fin = 0
        self._parti = False                # extinction ou veille demandée au système
        self._id = None
        self._debut = None
        self.suivis: dict[str, _Suivi] = {}
        self._verrou_suivi = threading.Lock()
        self._telegram_pause_jusqua: datetime | None = None   # 429 : plus de modification avant
        self._raison_vide: dict[str, str] = {}                 # mode -> pourquoi rien n'est à chercher
        # Envoi en parallèle
        self.suivis_envoi: dict[str, _SuiviEnvoi] = {}
        self._fil_envoi: _FilEnvoi | None = None
        self._en_releve = False
        self._fil_principal: threading.Thread | None = None   # celui qui exécute la campagne
        self._envois_a_finir = 0                  # validés, pas encore finis (en file ou en cours)
        self._envois_finis = threading.Event()    # levé quand _envois_a_finir retombe à 0
        self._envois_finis.set()
        # Plafond : listes validées en file (mode -> mails) et envoi en cours
        # (mails de sa liste, envois du jour à son début) ; voir _engages()
        self._en_file: dict[str, int] = {}
        self._actif: tuple[int, int] | None = None
        self._verrou_etat = threading.Lock()      # bilan, compteurs d'envoi
        self._porteurs = 0                        # préparation et envoi qui tiennent « spontanees »
        self._spontanees: Verrou | None = None

    @property
    def _envoi_en_cours(self) -> bool:
        return self._envois_a_finir > 0
    # ─── Arrêt ────────────────────────────────────────────────────────────────
    @property
    def arret(self) -> bool:
        return self._arret or self.hors_ligne

    @arret.setter
    def arret(self, valeur: bool):
        self._arret = valeur

    @property
    def hors_ligne(self) -> bool:
        """Connexion absente à l'heure butoir : la campagne s'arrête (D219)."""
        return self.reseau.perdu_depuis is not None

    # ─── Journal et messages ──────────────────────────────────────────────────
    def log(self, message: str):
        journaliser(f"[campagne] {message}")
        if (m := _LIGNE_ENTREPRISE.match(message.strip())) and (s := self._suivi_actif()):
            s.en_cours = m.group(3)
            self.avancer()
        if self._id is not None:
            try:
                campagnes_db.noter(self._id, message)
            except Exception as e:   # la base occupée ne doit pas arrêter la campagne
                journaliser(f"[campagne] journal non écrit ({type(e).__name__})")

    def _calme(self) -> bool:
        """Heures calmes (D258) : de CALME_DEBUT à l'heure de fin de recherche."""
        t = self.horloge.maintenant()
        minutes = t.hour * 60 + t.minute
        debut, fin = (int(h) * 60 + int(m) for h, m in (x.split(":") for x in (CALME_DEBUT,
                                                                                 self.reglages.heure_fin_recherche)))
        return minutes >= debut or minutes < fin if debut > fin else debut <= minutes < fin

    def _envoyer_tg(self, texte: str, boutons=None, sonner: bool = False) -> int:
        """telegram.envoyer, sans sonnerie pendant les heures calmes (sauf sonner)."""
        if self._calme() and not sonner:
            return self.telegram.envoyer(texte, boutons, silencieux=True)
        return self.telegram.envoyer(texte, boutons)

    def notifier(self, texte: str, boutons=None, sonner: bool = False) -> int:
        """Message Telegram ; 0 s'il n'est pas parti (la campagne continue)."""
        self.log(f"📨 {texte.splitlines()[0]}")
        if not self.telegram or self.hors_ligne:
            return 0
        try:
            return self._envoyer_tg(texte, boutons, sonner)
        except ErreurTelegram as e:
            self.log(f"⚠️  {e}")
        # Connexion coupée : pause, puis un second essai (D218)
        if not self.reseau.en_ligne() and self.reseau.attendre("message Telegram"):
            try:
                return self._envoyer_tg(texte, boutons, sonner)
            except ErreurTelegram as e:
                self.log(f"⚠️  {e}")
        return 0

    def _telegram(self, action):
        """Appel Telegram accessoire : un échec est journalisé."""
        try:
            return action()
        except ErreurTelegram as e:
            self.log(f"⚠️  {e}")
            return None

    def _sans_boutons(self, message_id: int):
        if message_id and self.telegram:
            self._telegram(lambda: self.telegram.retirer_boutons(message_id))

    def _sans_boutons_attente(self, attente: "Attente"):
        """Boutons retirés de la liste et de ses rappels (D265)."""
        for message_id in (attente.message_id, *attente.rappel_ids):
            self._sans_boutons(message_id)

    # ─── Clics ────────────────────────────────────────────────────────────────
    def recevoir(self, attente: int = 0):
        """Lit les clics, répond à TOUS avant quoi que ce soit d'autre, puis met
        de côté ceux qui demandent une action. ErreurTelegram si la lecture échoue."""
        a_traiter = []
        for clic in self.telegram.clics(attente):
            reponse, action = self._reponse(clic)
            self._telegram(lambda c=clic, r=reponse: self.telegram.accuser(c, r))
            if action:
                a_traiter.append(clic)
        for clic in a_traiter:
            self._recus.put(clic)
        self._repondre_commandes()

    def _repondre_commandes(self):
        """/etat et /aide (une réponse par commande et par lecture) ; Telegram
        a déjà vérifié qu'elles viennent de TELEGRAM_CHAT_ID."""
        prendre = getattr(self.telegram, "prendre_commandes", None)
        commandes: list[Commande] = prendre() if prendre else []
        for nom in dict.fromkeys(c.nom for c in commandes):
            texte = (self.texte_etat() if nom in ("etat", "état", "status")
                     else AIDE if nom in ("aide", "help", "start") else f"Commande inconnue : /{nom}\n\n{AIDE}")
            self.log(f"📨 Réponse à /{nom}")
            self._telegram(lambda t=texte: self._envoyer_tg(t))

    # ─── Avancement (D226) ────────────────────────────────────────────────────
    def _suivi_actif(self) -> _Suivi | None:
        """Le mode qui travaille : le dernier commencé et pas fini."""
        return next((s for s in reversed(list(self.suivis.values())) if not s.fin), None)   # lu par l'écoute aussi

    def _texte_suivi(self, s: _Suivi) -> str:
        r = self.reglages
        if s.fin:
            titre = f"🏁 {s.mode} : {s.fin}"
        elif self.reseau.en_attente is not None and s is self._suivi_actif():
            titre = f"🌐 {s.mode} : attente de la connexion (coupure depuis {self.reseau.en_attente:%H:%M})"
        else:
            titre = f"🔎 {s.mode} : {s.etape}"
        duree = s.duree_min if s.duree_min is not None else round(
            (self.horloge.maintenant() - s.debut).total_seconds() / 60)
        lignes = [titre,
                  f"Entreprises examinées : {s.examinees} / {r.max_entreprises}",
                  f"Emails prêts : {s.pretes} / {r.cible} ({s.trouves} trouvés par cette campagne)",
                  (f"Recherche : {duree} min, jusqu'à {r.heure_fin_recherche}" if self.fin_recherche
                   else f"Recherche : {duree} min / {r.duree_max_min} min") + ("" if s.duree_min is None else ", finie")]
        if s.en_cours and s.duree_min is None:
            lignes.append(f"En cours : {s.en_cours}")
        return "\n".join(lignes)

    def texte_etat(self) -> str:
        """Réponse à /etat : chaque mode, commencé ou non."""
        debut = f" du {self._debut:%d/%m à %H:%M}" if self._debut else ""
        blocs = [f"📊 Campagne{debut}, à {self.horloge.maintenant():%H:%M}"]
        if self.offres:                    # étape « offres » (D249)
            blocs.append(f"🏁 offres : {self.offres['fin']}" if self.offres["fin"]
                         else f"🔎 offres : {self.offres['etape']} ({self.offres['ajoutees']} nouvelles, "
                              f"{self.offres['analysees']} analysées)")
        elif self.reglages.duree_offres_min > 0 and not self.suivis:
            blocs.append("⏳ offres : pas encore commencées")
        for mode in self.modes:
            blocs.append(self._texte_suivi(self.suivis[mode]) if mode in self.suivis
                         else f"⏳ {mode} : pas encore commencé")
        for se in list(self.suivis_envoi.values()):
            blocs.append(self._texte_envoi(se))
        if self.attentes:
            blocs.append(f"Réponse attendue avant {self.reglages.heure_limite} : "
                         + ", ".join(self.attentes))
        return "\n\n".join(blocs)

    def _commencer_suivi(self, mode: str) -> _Suivi:
        s = self.suivis[mode] = _Suivi(mode, self.horloge.maintenant())
        if self.telegram and not self.hors_ligne:
            texte = self._texte_suivi(s)
            s.message_id = self._telegram(lambda: self._envoyer_tg(texte)) or 0
            s.envoye, s.maj = texte, self.horloge.maintenant()
        return s

    def avancer(self, s: _Suivi | None = None, force: bool = False):
        """Modifie le message d'avancement : au plus une fois toutes les
        AVANCEMENT_S, seulement si son texte a changé ; tout de suite si
        force (fin du mode). Appelé par la boucle principale et par l'écoute."""
        if not self.telegram or self.hors_ligne:
            return
        if not self._verrou_suivi.acquire(blocking=force):
            return                               # l'autre fil s'en occupe
        try:
            maintenant = self.horloge.maintenant()
            tous = list(self.suivis.values()) + list(self.suivis_envoi.values())
            for suivi in [s] if s else [x for x in tous if not x.fin]:
                if not suivi.message_id:
                    continue
                if self._telegram_pause_jusqua and maintenant < self._telegram_pause_jusqua:
                    return
                if not force and suivi.maj and (maintenant - suivi.maj).total_seconds() < AVANCEMENT_S:
                    continue
                texte = self._texte_envoi(suivi) if isinstance(suivi, _SuiviEnvoi) else self._texte_suivi(suivi)
                if texte == suivi.envoye:
                    continue
                suivi.maj = maintenant
                try:
                    self.telegram.modifier(suivi.message_id, f"{texte}\nMis à jour à {maintenant:%H:%M}")
                    suivi.envoye = texte
                except ErreurTelegram as e:
                    if e.attendre_s:
                        self._telegram_pause_jusqua = maintenant + timedelta(seconds=e.attendre_s)
                    self.log(f"⚠️  {e}")
        finally:
            self._verrou_suivi.release()

    def _finir_suivi(self, mode: str, fin: str):
        if (s := self.suivis.get(mode)) and not s.fin:
            s.fin = fin
            if s.duree_min is None:
                s.duree_min = round((self.horloge.maintenant() - s.debut).total_seconds() / 60)
            self.avancer(s, force=True)

    def _reponse(self, clic: Clic) -> tuple[str, bool]:
        """(texte affiché sur le téléphone, le clic demande une action)."""
        action, _, jeton = clic.donnee.partition(":")
        attente = self._attente_du(jeton)
        if action == "voir" and attente:
            return "Rien n'est parti.", True
        if action == "envoyer" and attente:
            if self.horloge.maintenant() >= self.limite:
                return "Heure limite passée : rien n'est envoyé.", False
            return "Envoi noté.", True
        if action in (extinction.ETEINDRE, extinction.VEILLE, "annuler") and jeton == self._jeton_fin:
            if self._envoi_en_cours or (action != "annuler" and not self._message_fin):
                return "Campagne en cours : proposé à la fin.", False
            return "", True
        return "Ce bouton n'est plus valable.", False

    def _attente_du(self, jeton: str) -> Attente | None:
        return next((a for a in list(self.attentes.values()) if a.jeton == jeton), None)

    def relever(self, attente: int = 0):
        """Relève les clics reçus, en attendant au plus `attente` secondes qu'il
        en vienne un ; « Voir d'abord » est fait tout de suite, le reste attend
        la boucle principale."""
        self._envoyer_differees()
        self._rappeler()
        if self._ecoute is not None:
            self._attendre_un_clic(attente)
        elif not self.telegram:
            self.horloge.dormir(attente)
        else:
            try:
                self.recevoir(attente)
            except ErreurTelegram as e:
                self.log(f"⚠️  {e}")
                self.horloge.dormir(attente)      # pas de boucle serrée
            self.avancer()
        self._ranger_recus()

    def relever_en_passant(self):
        """Pendant une recherche (entre deux entreprises), en parallèle et
        avec une liste en attente : relève les clics sans attendre, pour que
        « Envoyer » parte tout de suite et pas au lot suivant."""
        if (not self.reglages.envoi_parallele or not self.attentes or not self.telegram or self._en_releve
                or threading.current_thread() is not self._fil_principal):
            return
        self._en_releve = True
        try:
            self.relever(0)
        finally:
            self._en_releve = False

    def _ranger_recus(self):
        """Boucle principale seulement. En parallèle, « Envoyer » part tout
        de suite au fil d'envoi, même pendant la préparation d'un autre mode."""
        while not self._recus.empty():
            clic = self._recus.get()
            action, _, jeton = clic.donnee.partition(":")
            if action == "envoyer" and self.reglages.envoi_parallele:
                attente = self._attente_du(jeton)
                if attente and self.attentes.get(attente.mode) is attente:   # un second clic n'y trouve rien
                    del self.attentes[attente.mode]
                    self._sans_boutons_attente(attente)
                    self._lancer_envoi(attente)
            elif action != "voir":
                self._clics.append(clic)
            elif vue := self._attente_du(jeton):
                self._voir(vue)

    def _attendre_un_clic(self, attente: float):
        fin = self.horloge.maintenant() + timedelta(seconds=attente)
        while self._recus.empty() and not self.arret and self.horloge.maintenant() < fin:
            self.horloge.dormir(0.2)

    def _arreter_ecoute(self):
        if self._ecoute is not None:
            self._ecoute.fin.set()
            self._ecoute = None

    def patienter(self, secondes: float):
        """Attend en relevant les clics."""
        fin = self.horloge.maintenant() + timedelta(seconds=secondes)
        while not self.arret and (reste := (fin - self.horloge.maintenant()).total_seconds()) > 0:
            if self.telegram:
                self.relever(max(1, min(ATTENTE_TELEGRAM_S, int(reste))))
            else:
                self.horloge.dormir(min(reste, 5))

    # ─── Verrou partagé avec l'interface ──────────────────────────────────────
    def _verrou_spontanees(self, attendre=None) -> _JetonSpontanees | None:
        """« spontanees » pour la préparation ou l'envoi : pris une fois pour
        les deux (compteur), rendu quand le dernier a fini. Interface occupée :
        attente, ATTENTE_INTERFACE_S au plus. attendre(secondes) : patienter
        (boucle principale) ou dormir_fil (fil d'envoi)."""
        attendre = attendre or self.patienter
        verrou = Verrou(nom_pipeline(SPONTANEES, self.user_id))
        fin = self.horloge.maintenant() + timedelta(seconds=ATTENTE_INTERFACE_S)
        while True:
            with self._verrou_etat:
                if self._porteurs or verrou.prendre():
                    if not self._porteurs:
                        self._spontanees = verrou
                    self._porteurs += 1
                    return _JetonSpontanees(self)
            if self.arret or self.horloge.maintenant() >= fin:
                return None
            attendre(20)

    def _rendre_spontanees(self):
        with self._verrou_etat:
            self._porteurs -= 1
            if self._porteurs == 0 and self._spontanees is not None:
                self._spontanees.liberer()
                self._spontanees = None

    def dormir_fil(self, secondes: float):
        """Pause du fil d'envoi : l'arrêt est regardé chaque seconde."""
        fin = self.horloge.maintenant() + timedelta(seconds=secondes)
        while not self.arret and (reste := (fin - self.horloge.maintenant()).total_seconds()) > 0:
            self.horloge.dormir(min(1.0, reste))

    # ─── Déroulé ──────────────────────────────────────────────────────────────
    def executer(self) -> dict:
        """Toute la campagne. CampagneEnCours si une autre tourne."""
        verrou = Verrou(CAMPAGNE)
        if not verrou.prendre():
            raise CampagneEnCours("Une campagne est déjà en cours.")
        self._fil_principal = threading.current_thread()
        try:
            self._deroule()
        finally:
            self._arreter_fil_envoi()
            self._arreter_ecoute()
            verrou.liberer()
        if self.hors_ligne and not self._arret:
            self._prevenir_au_retour()          # verrou libéré : une autre campagne peut partir
        return self.bilan

    def _deroule(self):
        try:
            interrompues = campagnes_db.interrompre_restees(self.user_id)
            self._id = campagnes_db.ouvrir(self.user_id)
            self._debut = self.horloge.maintenant()
            self.reseau.fixer_butoir(self._debut)
            heures, minutes = map(int, self.reglages.heure_limite.split(":"))
            self.limite = self.horloge.maintenant().replace(hour=heures, minute=minutes, second=0, microsecond=0)
            # Campagne de nuit (D258) : lancée avant l'heure de fin de recherche, elle cherche jusqu'à elle ;
            # lancée après (rattrapage au réveil du PC), durée maximale par mode comme avant
            heures, minutes = map(int, self.reglages.heure_fin_recherche.split(":"))
            fin = self._debut.replace(hour=heures, minute=minutes, second=0, microsecond=0)
            self.fin_recherche = fin if self._debut < fin else None
            if not self.reseau.attendre("démarrage"):
                self.log("⏹️ Campagne arrêtée avant de commencer : pas d'accès internet, rien n'est cherché ni envoyé.")
                campagnes_db.enregistrer_bilan(self._id, self.bilan, "arretee")
                return
            self._lancee = True
            if self.telegram:
                self._telegram(lambda: self.telegram.clics(0))     # clics d'une campagne passée : oubliés
                if self._avec_ecoute:
                    self._ecoute = _Ecoute(self)
                    self._ecoute.start()
            self.notifier(f"▶️ Campagne commencée : {', '.join(self.modes)}, {self.reglages.cible} entreprises par mode"
                          + (f", recherche jusqu'à {self.reglages.heure_fin_recherche}" if self.fin_recherche else "")
                          + {"telegram": f". Réponse attendue avant {self.reglages.heure_limite}.",
                             "auto": ". Envoi automatique.",
                             "interface": ". Rien n'est envoyé : la liste reste dans « Prêtes »."}[self.reglages.validation])
            self._signaler_passe(interrompues)
            self._relever_boite()
            self._offres()
            self._trajets()
            for mode in self.modes:
                if raison := self._rien_a_chercher(mode):
                    self.notifier(f"⚠️ {mode} : aucune entreprise à examiner, et rien à chercher. {raison}")
            for mode in self.modes:
                if self.arret:
                    break
                self._un_mode(mode)
            if self.attentes and not self.arret:
                self._proposer_fin()
                self._attendre_validations()
            self._attendre_envois()
            etat = "arretee" if self.arret else "terminee"
            campagnes_db.enregistrer_bilan(self._id, self.bilan, etat)
            if self.hors_ligne:
                self.log("⏹️ Campagne arrêtée : pas d'accès internet.")
            elif self.arret:
                self.notifier("⏹️ Campagne arrêtée. " + self._resume())
            elif not self._parti:
                self._fin()
        except Exception as e:
            self.notifier(f"❌ Campagne interrompue par une erreur ({type(e).__name__}). Voir le journal.")
            if self._id is not None:
                campagnes_db.enregistrer_bilan(self._id, self.bilan, "erreur")
            raise

    def _relever_boite(self):
        """Relevé de la boîte au lancement (D240) : réponses, statuts,
        relances proposées, Telegram. Jamais bloquant pour la campagne."""
        from boite.lancement import au_debut_de_campagne
        telegram = self.telegram if self.telegram and not self.hors_ligne else None
        try:
            ligne = au_debut_de_campagne(self.user_id, telegram, self.log)
        except Exception as e:   # la boîte ne doit jamais empêcher la campagne
            ligne = f"Boîte : relevé impossible ({type(e).__name__}) ; la campagne continue."
        self.log(ligne)

    def _offres(self):
        """Étape « offres » (D249), avant les candidatures spontanées :
        recherche de chaque mode (sources du profil), analyse habituelle
        (règles Python avant l'IA, D204), puis UNE alerte Telegram des
        nouvelles offres éligibles au-dessus du seuil de chaque mode. Durée
        bornée par CAMPAGNE_OFFRES_DUREE_MAX : au-delà, le reste de l'analyse
        se fera à la campagne suivante. Une erreur est notée au journal, la
        campagne continue. Jamais en même temps que l'interface (verrous
        recherche et analyse)."""
        if self.reglages.duree_offres_min <= 0 or self.arret:
            return
        o = self.offres = {"etape": "recherche des offres", "fin": "", "ajoutees": 0, "analysees": 0, "notifiees": 0}
        arret = _ArretOffres(self, self.horloge.maintenant() + timedelta(minutes=self.reglages.duree_offres_min))
        try:
            self._chercher_offres(arret)
            self._analyser_offres(arret)
        except Exception as e:      # jamais bloquant pour la campagne
            self.log(f"❌ Offres : {type(e).__name__} : {e} ; la campagne continue")
        if raison := arret.raison():
            self.log(f"⏹️ Offres : {raison}. Le reste se fera à la campagne suivante.")
        o["etape"] = "alerte"
        try:
            from offres import alertes
            telegram = self.telegram is not None and not self.hors_ligne
            o["notifiees"] = alertes.notifier(self.user_id, self.modes,
                                              lambda texte: telegram and bool(self.notifier(texte)), self.log)
        except Exception as e:
            self.log(f"❌ Offres : alerte impossible ({type(e).__name__}) ; la campagne continue")
        o["fin"] = (f"{o['ajoutees']} nouvelles, {o['analysees']} analysées, {o['notifiees']} dans l'alerte"
                    + (f" ({arret.raison()})" if arret.raison() else ""))
        self.log(f"Offres : {o['fin']}")

    def _trajets(self):
        """Temps de trajet manquants (D256), après les offres : dans le
        plafond PRIM du jour et DUREE_TRAJETS_S au plus. Sans jeton : rien.
        Jamais bloquant (une erreur n'est notée qu'au journal)."""
        if self.arret or self.hors_ligne:
            return
        try:
            import time as _time

            from shared import trajets
            trajets.calculer_manquants(self.user_id, self.modes, self.log, fin=_time.monotonic() + DUREE_TRAJETS_S)
        except Exception as e:      # jamais bloquant pour la campagne
            self.log(f"❌ Trajets : {type(e).__name__} ; la campagne continue")

    def _chercher_offres(self, arret):
        from database.profil_db import lire_profil as profil_de
        from offres.recherche_mode import rechercher_mode
        from shared.erreurs import exiger_profil
        from shared.pipelines import RECHERCHE
        from shared.reglages import reglages_complets
        for mode in self.modes:
            if arret.is_set():
                return
            profil = profil_de(self.user_id, mode=mode)
            try:
                exiger_profil(profil)
            except ErreurUtilisateur as e:
                self.log(f"Offres {mode} : {e}")
                continue
            verrou = Verrou(nom_pipeline(RECHERCHE, self.user_id))
            if not verrou.prendre():
                self.log(f"Offres {mode} : une recherche tourne dans l'interface, passée.")
                continue
            try:
                self.offres["etape"] = f"{mode} : recherche des offres"
                maximum = reglages_complets(profil.get("reglages"))[
                    "offres" if config.analyse_ia_active() else "offres_sans_ia"]
                b = rechercher_mode(self.user_id, mode, profil, maximum, log=self.log, arret=arret)
                self.offres["ajoutees"] += b["ajoutees"]
            except Exception as e:      # réseau, source... : noté, la campagne continue
                self.log(f"❌ Offres {mode} : recherche interrompue ({type(e).__name__} : {e})")
            finally:
                verrou.liberer()

    def _analyser_offres(self, arret):
        from database.candidatures_db import compter_en_attente
        from database.profil_db import lire_profil as profil_de
        from offres.analyse_differee import analyser_en_attente
        from shared.ia import ErreurIABloquante
        from shared.pipelines import ANALYSE
        if not config.analyse_ia_active():
            self.log(f"Offres : analyse non lancée ({config.MESSAGE_IA_DESACTIVEE}).")
            return
        for mode in self.modes:
            if arret.is_set():
                return
            n = compter_en_attente(self.user_id, mode)
            if not n:
                continue
            verrou = Verrou(nom_pipeline(ANALYSE, self.user_id))
            if not verrou.prendre():
                self.log(f"Offres {mode} : une analyse tourne dans l'interface, passée.")
                continue
            try:
                self.offres["etape"] = f"{mode} : analyse de {n} offres"

                def progression(faites, total, _restant, mode=mode):
                    self.offres["etape"] = f"{mode} : analyse {faites}/{total}"
                b = analyser_en_attente(self.user_id, mode, profil_de(self.user_id, mode=mode), n, stop_event=arret,
                                        log=self.log, on_progress=progression)
                self.offres["analysees"] += b["analysees"]
            except ErreurIABloquante as e:
                self.log(f"❌ Offres : analyse arrêtée ({e}) ; la campagne continue")
                return
            except Exception as e:
                self.log(f"❌ Offres {mode} : analyse interrompue ({type(e).__name__} : {e})")
            finally:
                verrou.liberer()

    def _statistiques(self) -> str:
        """Statistiques des modes de la campagne et au total (D239), pour le
        message de fin ; "" si illisibles."""
        from database.statistiques_db import statistiques, texte
        try:
            return texte(statistiques(self.user_id), self.modes)
        except Exception as e:
            self.log(f"Statistiques non calculées ({type(e).__name__})")
            return ""

    def _signaler_passe(self, interrompues: list[dict]):
        """Campagnes interrompues et message de fin jamais parti (D226)."""
        for c in interrompues:
            quand = f" du {c['debut']:%d/%m à %H:%M}" if c["debut"] else ""
            heure, _, ligne = c["derniere"].partition(" ")
            derniere = f"\nDernière ligne du journal, à {heure} : {ligne}" if ligne else ""
            bilan = ("\n" + "\n".join(f"{m} : {b.get('examinees', 0)} examinées, {b.get('pretes', 0)} prêtes"
                                       for m, b in c["bilan"].items())) if c["bilan"] else ""
            self.notifier(f"⚠️ Campagne{quand} interrompue sans fin propre : PC éteint, redémarré ou mis en "
                          f"veille sans réveil, ou processus arrêté.{derniere}{bilan}\n"
                          "Ce qui était prêt reste prêt dans l'interface ; rien n'a été envoyé sans ta validation.")
        fichier = config.CAMPAGNE_DIR / EN_ATTENTE
        try:
            texte = fichier.read_text(encoding="utf-8").strip()
        except OSError:
            return
        if texte and self.notifier(f"📭 Message resté en attente, faute de connexion :\n{texte}"):
            fichier.unlink(missing_ok=True)

    def _garder_pour_plus_tard(self, texte: str):
        """Message de fin jamais parti : envoyé au lancement suivant."""
        try:
            config.CAMPAGNE_DIR.mkdir(parents=True, exist_ok=True)
            (config.CAMPAGNE_DIR / EN_ATTENTE).write_text(texte, encoding="utf-8")
        except OSError as e:
            self.log(f"Message en attente non gardé ({type(e).__name__})")

    def _rien_a_chercher(self, mode: str) -> str:
        """Pourquoi le mode n'aura aucune entreprise à examiner ("" s'il en a ou
        peut en trouver) : file vide, profil sans domaine ni secteur, pas de LBA."""
        try:
            if compter_a_scraper(self.user_id, mode) or len(envoi.pretes(self.user_id, mode, 1)):
                return ""
            from shared.naf import sirene_pour_profil
            sirene = sirene_pour_profil(lire_profil(self.user_id, mode=mode))
        except Exception:      # un profil illisible est signalé plus loin, par le mode lui-même
            return ""
        if sirene["rien_a_chercher"] and "lba" not in get_mode(mode)["sources"]:
            return sirene["avertissement"] or "Profil sans domaine ni secteur."
        return ""

    def _connexion_revenue(self, debut: datetime, revenue: datetime, ou: str):
        """Connexion revenue avant la butoir : message, sans nouvelle attente
        s'il ne part pas (il serait suivi d'une seconde coupure, déjà journalisée)."""
        texte = (f"🌐 Connexion revenue à {revenue:%H:%M}, campagne {'reprise' if self._lancee else 'lancée'} "
                 f"(coupure depuis {debut:%H:%M}).")
        self.log(f"📨 {texte}")
        if self.telegram:
            self._telegram(lambda: self._envoyer_tg(texte))

    def _prochaine(self) -> tuple[str, datetime | None]:
        """« prochaine campagne vendredi 27/11 à 07:00 », et cet instant."""
        quand = extinction.prochain_lancement()
        if quand is None:
            return f"pas de prochaine campagne programmée ({extinction.MINUTEUR} inactif)", None
        quand = quand.astimezone(self.horloge.maintenant().tzinfo)
        return f"prochaine campagne {JOURS[quand.weekday()]} {quand:%d/%m} à {quand:%H:%M}", quand

    def _prevenir_au_retour(self):
        """Arrêt faute de connexion : message Telegram dès son retour, essayé
        toutes les 30 s, RETOUR_MAX_S au plus et fini avant la prochaine
        campagne ; Ctrl+C ou SIGTERM l'abandonne. Ni recherche ni envoi."""
        perdue, abandon = self.reseau.perdu_depuis, self.reseau.fin_attente
        fin = self.horloge.maintenant() + timedelta(seconds=RETOUR_MAX_S)
        if (prochaine := self._prochaine()[1]) is not None:
            fin = min(fin, prochaine - timedelta(seconds=AVANT_PROCHAINE_S))
        resume = (f"Campagne du {self._debut:%d/%m à %H:%M} arrêtée à {abandon:%H:%M} : pas d'accès internet "
                  f"depuis {perdue:%H:%M} (heure butoir {self.reglages.heure_butoir}).\n"
                  + (self._resume() if self.bilan else "Rien n'a été cherché ni envoyé."))
        essais = 0
        while self.telegram and not self._arret and self.horloge.maintenant() < fin:
            essais += 1
            if self.reseau.en_ligne():
                revenue = self.horloge.maintenant()
                texte = (f"🌐 Connexion revenue à {revenue:%H:%M}, trop tard pour aujourd'hui, "
                         f"{self._prochaine()[0]}.\n{resume}")
                try:
                    self._envoyer_tg(texte)
                    self.log(f"📨 {texte.splitlines()[0]}")
                    return
                except ErreurTelegram as e:
                    self.log(f"⚠️  {e}")
            self.horloge.dormir(ESSAI_S)
        if not self.telegram:
            raison = "pas de Telegram."
        elif self._arret:
            raison = "arrêt demandé."
        else:
            # Après une veille, l'heure peut avoir dépassé la fin d'un coup : ce n'est pas la connexion
            raison = ((f"connexion toujours absente à {fin:%d/%m %H:%M}" if essais else
                       f"délai déjà dépassé ({fin:%d/%m %H:%M}, PC en veille ?), connexion non essayée")
                      + " ; gardé pour le lancement suivant.")
            self._garder_pour_plus_tard(resume)
        self.log("Message de fin non envoyé : " + raison)

    def _noter(self, mode: str, **champs):
        with self._verrou_etat:
            self.bilan.setdefault(mode, {}).update(champs)
            campagnes_db.enregistrer_bilan(self._id, self.bilan)

    def _un_mode(self, mode: str):
        if self.reglages.validation == "interface":      # D266 : préparation seule, aucun compte d'envoi exigé
            self._commencer_suivi(mode)
            self._preparer(mode)
            fin = "campagne arrêtée" if self.arret else "liste dans « Prêtes », à valider dans l'interface"
            if not self.arret:
                self._noter(mode, validation="à valider dans l'interface")
            self._finir_suivi(mode, fin)
            return
        try:
            compte = envoi.verifier_avant_envoi(self.user_id, mode)
        except (ErreurUtilisateur, ChiffrementIndisponible) as e:
            self._noter(mode, erreur=str(e))
            self.notifier(f"❌ {mode} : {e}")
            return
        self._commencer_suivi(mode)
        self._preparer(mode)
        if self.arret:
            self._finir_suivi(mode, "campagne arrêtée")
            return
        # Plafond du jour : ce qui reste, moins ce qui attend déjà une réponse
        with self._verrou_etat:
            deja, engages = self._engages()
        reste = config.PLAFOND_ENVOIS_JOUR - deja - sum(len(a.liste) for a in self.attentes.values()) - engages
        maximum = min(self.reglages.cible, max(0, reste), config.LIMITE_ENVOIS_PAR_LANCEMENT)
        if maximum == 0:
            self._noter(mode, plafond=True)
            self._finir_suivi(mode, "plafond de mails du jour atteint, rien n'est envoyé")
            self.notifier(f"⏹️ {mode} : plafond de {config.PLAFOND_ENVOIS_JOUR} mails par jour atteint. "
                          "La sélection reste prête dans l'interface.")
            return
        # Domaines vérifiés par le DNS (D252) : seules des adresses qui peuvent recevoir du courrier sont proposées
        liste = envoi.pretes_verifiees(self.user_id, mode, maximum, noter=not compte["mode_test"], log=self.log)
        self._noter(mode, proposees=len(liste))
        if not liste:
            self._finir_suivi(mode, "aucune entreprise prête, rien à envoyer")
            self.notifier(f"ℹ️ {mode} : aucune entreprise prête, rien à envoyer.")
            return
        if maximum < self.reglages.cible:
            self.log(f"{mode} : {maximum} mails possibles aujourd'hui (plafond de {config.PLAFOND_ENVOIS_JOUR})")
        attente = Attente(mode, liste, bool(compte["mode_test"]))
        if self.reglages.validation == "auto":
            self._lancer_envoi(attente)
        else:
            self._demander(attente)

    # ─── 1. Préparation ───────────────────────────────────────────────────────
    def _preparer(self, mode: str):
        debut = self.horloge.maintenant()
        suivi = self.suivis.get(mode) or self._commencer_suivi(mode)
        suivi.etape = "recherche des emails"
        verrou = self._verrou_spontanees()
        if verrou is None:
            self._noter(mode, raison="interface occupée")
            if not self.arret:
                self.notifier(f"⚠️ {mode} : une recherche ou un envoi tourne dans l'interface, préparation passée.")
            return
        examinees, raison = 0, "cible atteinte"
        avant = len(envoi.pretes(self.user_id, mode))
        try:
            arret = _ArretRecherche(self, *self._echeance(mode, debut))
            recherche_emails.reinitialiser_recherche()
            while (pretes := len(envoi.pretes(self.user_id, mode, self.reglages.cible))) < self.reglages.cible:
                suivi.pretes, suivi.trouves, suivi.examinees = pretes, max(0, pretes - min(avant, self.reglages.cible)), examinees
                self.avancer()
                self.reseau.attendre("recherche")        # tout de suite si la connexion est là
                if raison_arret := arret.raison():
                    raison = raison_arret
                    break
                reste = self.reglages.max_entreprises - examinees
                if reste <= 0:
                    raison = f"nombre maximal d'entreprises examinées atteint ({self.reglages.max_entreprises})"
                    break
                try:
                    file = compter_a_scraper(self.user_id, mode)
                    if not file:
                        if not self._nouvelles_entreprises(mode, arret):
                            if not self.reseau.en_ligne():
                                continue                 # coupure : attendue en haut de la boucle
                            raison = arret.raison() or self._raison_vide.get(mode) or "plus d'entreprise à trouver"
                            break
                        continue
                    suivi.etape = "recherche des emails"
                    recherche_emails.main(self.user_id, stop_event=arret, log_fn=self.log,
                                          max_scrapees=min(LOT, reste), mode=mode, reseau=self.reseau)
                except Exception as e:   # réseau, source... : le mode s'arrête là, ce qui est prêt reste prêt
                    self.log(f"❌ {mode} : {type(e).__name__} : {e}")
                    if not self.reseau.en_ligne():
                        continue                         # coupure : attendue en haut de la boucle
                    raison = f"erreur pendant la recherche ({type(e).__name__})"
                    break
                faites = file - compter_a_scraper(self.user_id, mode)
                examinees += faites
                self.relever()
                if faites <= 0 and not arret.is_set():
                    raison = "recherche d'emails sans progrès"
                    break
        finally:
            verrou.liberer()
        duree = round((self.horloge.maintenant() - debut).total_seconds() / 60)
        toutes = len(envoi.pretes(self.user_id, mode))
        self._noter(mode, examinees=examinees, emails_trouves=max(0, toutes - avant), pretes=toutes,
                    duree_min=duree, raison=raison)
        suivi.examinees, suivi.pretes, suivi.trouves = examinees, toutes, max(0, toutes - avant)
        suivi.duree_min, suivi.en_cours, suivi.etape = duree, "", f"recherche finie ({raison})"
        self.avancer(suivi, force=True)
        signe = "✅" if raison == "cible atteinte" else "⏹️"
        self.notifier(f"{signe} {mode} : recherche finie ({raison}).\n{examinees} entreprises examinées, "
                      f"{max(0, toutes - avant)} avec un email vérifié, {toutes} prêtes, {duree} min.")

    def _echeance(self, mode: str, debut: datetime) -> tuple[datetime, str, str]:
        """(échéance, quoi, détail) de la recherche du mode (D258). La nuit :
        jusqu'à l'heure de fin de recherche, moins un tiers du temps restant
        par mode suivant (au plus tout) ; le jour : durée maximale par mode."""
        if self.fin_recherche is None or debut >= self.fin_recherche:
            return debut + timedelta(minutes=self.reglages.duree_max_min), "", ""
        suivants = self.modes[self.modes.index(mode) + 1:] if mode in self.modes else []
        fin = self.fin_recherche - (self.fin_recherche - debut) * min(1.0, len(suivants) / 3)
        detail = f"{fin:%H:%M}" + (f", la suite gardée pour {', '.join(suivants)}" if suivants else "")
        return fin, "heure de fin de recherche atteinte", detail

    def _nouvelles_entreprises(self, mode: str, arret) -> bool:
        """Nouvelle recherche Sirene et LBA du profil ; vrai si le mode a gagné
        des entreprises."""
        from shared.naf import sirene_pour_profil
        sirene = sirene_pour_profil(lire_profil(self.user_id, mode=mode))
        if sirene["rien_a_chercher"] and "lba" not in get_mode(mode)["sources"]:
            self.log(f"{mode} : {sirene['avertissement']}")
            self._raison_vide[mode] = "rien à chercher : profil sans domaine ni secteur, « tous les secteurs » non cochée"
            return False
        avant = len(lire_entreprises(self.user_id, mode))
        self.log(f"{mode} : file vide, nouvelle recherche d'entreprises")
        if s := self.suivis.get(mode):
            s.etape, s.en_cours = "recherche de nouvelles entreprises (Sirene, LBA)", ""
            self.avancer()
        recuperation.main(self.user_id, stop_event=arret, max_entreprises=NOUVELLES_ENTREPRISES, log_fn=self.log,
                          mode=mode)
        return len(lire_entreprises(self.user_id, mode)) > avant

    # ─── 2. Validation ────────────────────────────────────────────────────────
    def _lignes(self, attente: Attente) -> str:
        # Une adresse par entreprise et pourquoi (D228) ; les liste d'avant D228 n'ont pas de raison
        return "\n".join(f"{i}. {e['nom']} : {', '.join(e['adresses'])}"
                         + (f" ({e['raison']})" if e.get("raison") else "")
                         for i, e in enumerate(attente.liste, 1))

    def _demander(self, attente: Attente):
        if self.horloge.maintenant() >= self.limite:
            self._noter(attente.mode, validation="heure limite passée")
            self._finir_suivi(attente.mode, "heure limite passée, rien n'est envoyé")
            self.notifier(f"⏹️ {attente.mode} : {len(attente.liste)} emails prêts, mais l'heure limite "
                          f"({self.reglages.heure_limite}) est passée. Rien n'est envoyé.")
            return
        # Enregistrée avant le message : un clic immédiat est reconnu
        self.attentes[attente.mode] = attente
        if self.telegram and self._calme():
            # Heures calmes (D258) : la liste attend leur fin, puis sonne
            attente.differee = True
            self.log(f"{attente.mode} : {len(attente.liste)} emails prêts, liste envoyée à "
                     f"{self.reglages.heure_fin_recherche} (heures calmes)")
            if s := self.suivis.get(attente.mode):
                s.etape = (f"{len(attente.liste)} emails prêts, liste envoyée à {self.reglages.heure_fin_recherche} "
                           f"(réponse avant {self.reglages.heure_limite})")
                self.avancer(s, force=True)
            return
        self._proposer_liste(attente)

    def _envoyer_differees(self):
        """Listes prêtes pendant les heures calmes : envoyées, avec sonnerie, à
        leur fin. Boucle principale seulement."""
        if self._fil_principal is not None and threading.current_thread() is not self._fil_principal:
            return
        for attente in [a for a in list(self.attentes.values()) if a.differee]:
            if self._calme() or self.arret:
                return
            attente.differee = False
            self._proposer_liste(attente, sonner=True)

    def _rappeler(self):
        """Rappel des listes sans réponse à chaque heure de RAPPELS passée
        depuis leur envoi, avant l'heure limite : un message qui sonne, avec
        les mêmes boutons (D265). Plusieurs heures passées d'un coup (PC en
        veille) : un seul rappel. Boucle principale seulement."""
        if not self.telegram or self.arret or (
                self._fil_principal is not None and threading.current_thread() is not self._fil_principal):
            return
        maintenant = self.horloge.maintenant()
        if maintenant >= self.limite:
            return
        for attente in [a for a in list(self.attentes.values()) if a.message_id and a.proposee_le]:
            dues = []
            for heure in RAPPELS:
                h, m = map(int, heure.split(":"))
                quand = maintenant.replace(hour=h, minute=m, second=0, microsecond=0)
                if heure not in attente.rappels and attente.proposee_le < quand <= maintenant:
                    dues.append(heure)
            if not dues:
                continue
            attente.rappels.update(dues)
            message_id = self.notifier(
                f"⏰ Rappel, {attente.mode} : {len(attente.liste)} emails prêts attendent ta réponse, avant "
                f"{self.reglages.heure_limite}. Sans réponse, rien n'est envoyé.\n{attente.annonce}",
                [("Envoyer", f"envoyer:{attente.jeton}"), ("Voir d'abord", f"voir:{attente.jeton}")], sonner=True)
            if message_id:
                attente.rappel_ids.append(message_id)

    def _proposer_liste(self, attente: Attente, sonner: bool = False):
        attente.message_id = self.notifier(
            f"📬 {attente.mode} : {len(attente.liste)} emails prêts. Réponse avant {self.reglages.heure_limite}.\n"
            f"{attente.annonce}\n\n{self._lignes(attente)}\n\n{attente.annonce}",
            [("Envoyer", f"envoyer:{attente.jeton}"), ("Voir d'abord", f"voir:{attente.jeton}")], sonner=sonner)
        if not attente.message_id:
            del self.attentes[attente.mode]
            self._noter(attente.mode, validation="message non parti")
            self._finir_suivi(attente.mode, "liste non envoyée sur Telegram, rien n'est envoyé")
            self.log(f"{attente.mode} : liste non envoyée sur Telegram, donc rien ne sera envoyé")
        else:
            attente.proposee_le = self.horloge.maintenant()
        if attente.message_id and (s := self.suivis.get(attente.mode)):
            s.etape = f"{len(attente.liste)} emails prêts, en attente de ta réponse (avant {self.reglages.heure_limite})"
            self.avancer(s, force=True)

    def _voir(self, attente: Attente):
        profil = lire_profil(self.user_id, mode=attente.mode)
        objet, corps = envoi.objet_et_corps(profil, attente.mode)
        pieces = ", ".join(p.get("nom") or "?" for p in profil.get("pieces_jointes") or []) or "aucune"
        self.notifier(f"👀 {attente.mode}, rien n'est parti.\n{attente.annonce}\nObjet : {objet}\nPièces jointes : {pieces}\n\n{corps}\n\n"
                      f"Entreprises et adresses : page « Entreprises à contacter » de l'application. "
                      f"« Envoyer » reste valable jusqu'à {self.reglages.heure_limite}.",
                      [("Envoyer", f"envoyer:{attente.jeton}")])

    def _attendre_validations(self):
        """Traite les clics jusqu'à l'heure limite ; sans réponse, rien ne part."""
        while self.attentes and not self.arret:
            if not self._clics:
                if self.horloge.maintenant() >= self.limite:
                    self._ranger_recus()      # « Envoi noté. » répondu juste avant l'heure : il compte
                    if self._clics:
                        continue
                    break
                self.relever(max(1, min(ATTENTE_TELEGRAM_S,
                                        int((self.limite - self.horloge.maintenant()).total_seconds()))))
                continue
            clic = self._clics.pop(0)
            action, _, jeton = clic.donnee.partition(":")
            if action == "envoyer":
                attente = next((a for a in self.attentes.values() if a.jeton == jeton), None)
                if attente:      # un second clic n'y trouve plus rien
                    del self.attentes[attente.mode]
                    self._sans_boutons_attente(attente)
                    self._lancer_envoi(attente)
            elif action in LIBELLES_FIN and self._compte_a_rebours(action):
                return
        self._abandonner("sans réponse" if not self.arret else "campagne arrêtée")

    def _abandonner(self, raison: str):
        for attente in list(self.attentes.values()):
            self._sans_boutons_attente(attente)
            self._noter(attente.mode, validation=raison)
            self._finir_suivi(attente.mode, f"{raison}, rien n'est envoyé")
            self.notifier(f"⏹️ {attente.mode} : {raison}, rien n'est envoyé. Les {len(attente.liste)} entreprises "
                          "restent prêtes dans l'interface.")
        self.attentes.clear()

    # ─── 3. Envoi ─────────────────────────────────────────────────────────────
    def _lancer_envoi(self, attente: Attente):
        """Envoi d'une liste validée : dans le fil d'envoi (parallèle), sinon
        tout de suite dans la boucle principale."""
        with self._verrou_etat:
            self._envois_a_finir += 1
            self._envois_finis.clear()
            self._en_file[attente.mode] = len(attente.liste)
        if not self.reglages.envoi_parallele:
            try:
                self._envoyer(attente)
            finally:
                self._fin_d_un_envoi(attente.mode)
            return
        if s := self.suivis.get(attente.mode):
            s.etape = f"{len(attente.liste)} emails validés, envoi lancé"
            self.avancer(s, force=True)
        if self._fil_envoi is None:
            self._fil_envoi = _FilEnvoi(self)
            self._fil_envoi.start()
        self._fil_envoi.file.put(attente)

    def _engages(self) -> tuple[int, int]:
        """(envois du jour, mails validés pas encore réservés), d'une seule
        lecture de la base : ce que l'envoi en cours a réservé depuis son
        début y est déjà compté, quel que soit le moment (pas de compteur
        en retard sur la réservation faite dans envoi.main). Pendant un envoi
        de la campagne, l'interface ne peut pas envoyer (« spontanees »)."""
        deja = envois_du_jour(self.user_id)
        engages = sum(self._en_file.values())
        if self._actif:
            total, debut = self._actif
            engages += max(0, total - (deja - debut))
        return deja, engages

    def _fin_d_un_envoi(self, mode: str):
        with self._verrou_etat:
            self._envois_a_finir -= 1
            self._en_file.pop(mode, None)
            self._actif = None
            if self._envois_a_finir == 0:
                self._envois_finis.set()

    def abandonner_envoi(self, attente: Attente, raison: str):
        """Liste validée jamais partie (arrêt avant son tour)."""
        self._noter(attente.mode, validation=raison)
        self._finir_suivi(attente.mode, f"{raison}, rien n'est envoyé")
        self.notifier(f"⏹️ {attente.mode} : {raison}, rien n'est envoyé. Les {len(attente.liste)} entreprises "
                      "restent prêtes dans l'interface.")

    def _attendre_envois(self):
        """Fin de campagne : attend que le fil d'envoi ait tout fini, en
        relevant les clics ; arrêt demandé : il s'arrête au mail suivant."""
        while not self.arret and not self._envois_finis.wait(0.2):   # temps réel : l'horloge peut être figée
            if self.telegram:
                self.relever(0)
        self._arreter_fil_envoi()

    def _arreter_fil_envoi(self):
        fil, self._fil_envoi = self._fil_envoi, None
        if fil is None:
            return
        fil.file.put(None)
        fil.join(timeout=120)
        if fil.is_alive():
            self.log("⚠️  Fil d'envoi encore actif deux minutes après l'arrêt (mail en cours ?).")

    def _log_envoi(self, message: str):
        """Journal de l'envoi : sa ligne « [i/N] nom → adresse » va à son
        propre message d'avancement, jamais à celui de la préparation."""
        journaliser(f"[campagne] {message}")
        if (m := _LIGNE_ENVOI.match(message.strip())):
            for se in list(self.suivis_envoi.values()):
                if not se.fin:
                    se.en_cours = m.group(1)
        if self._id is not None:
            try:
                campagnes_db.noter(self._id, message)
            except Exception as e:
                journaliser(f"[campagne] journal non écrit ({type(e).__name__})")

    def _reprise_smtp(self, mode: str, dans_fil: bool):
        """Pour envoi.main (D265) : après une erreur SMTP passagère, attend
        REPRISE_SMTP_S[essai] (la connexion aussi, si elle est coupée), puis
        vrai : le même mail est réessayé. Faux si l'heure limite serait
        passée, ou sur arrêt : l'envoi s'arrête, le reste reste prêt."""
        attendre = self.dormir_fil if dans_fil else self.patienter

        def reprise(erreur, essai: int) -> bool:
            delai = REPRISE_SMTP_S[min(essai, len(REPRISE_SMTP_S)) - 1]
            quand = self.horloge.maintenant() + timedelta(seconds=delai)
            if self.arret or quand >= self.limite:
                self._log_envoi(f"⏹️  {mode} : {erreur} Plus de nouvel essai : heure limite "
                                f"({self.reglages.heure_limite}) atteinte avant le prochain.")
                return False
            texte = (f"🔁 {mode} : envoi en pause ({erreur}). Nouvel essai à {quand:%H:%M} (essai {essai + 1}), "
                     f"jusqu'à {self.reglages.heure_limite} au plus.")
            if essai == 1:
                self.notifier(texte)
            else:
                self._log_envoi(texte)
            attendre(delai)
            return not self.arret and self.reseau.attendre("envoi")
        return reprise

    def _texte_envoi(self, se: _SuiviEnvoi) -> str:
        titre = f"🏁 Envoi {se.mode} : {se.fin}" if se.fin else f"📤 Envoi {se.mode}" + (" (mode essai)" if se.test else "")
        duree = round((self.horloge.maintenant() - se.debut).total_seconds() / 60)
        lignes = [titre, f"Mails envoyés : {se.envoyes} / {se.total}", f"Depuis : {duree} min"]
        if se.en_cours and not se.fin:
            lignes.append(f"En cours : {se.en_cours}")
        return "\n".join(lignes)

    def _envoyer(self, attente: Attente, dans_fil: bool = False):
        mode = attente.mode
        verrou = self._verrou_spontanees(self.dormir_fil if dans_fil else None)
        if verrou is None:
            self._noter(mode, erreur="interface occupée")
            self._finir_suivi(mode, "interface occupée, rien n'est envoyé")
            self.notifier(f"⚠️ {mode} : une recherche ou un envoi tourne dans l'interface, rien n'est envoyé.")
            return
        with self._verrou_etat:          # « spontanees » tenu : plus d'envoi de l'interface
            self._en_file.pop(mode, None)
            self._actif = (len(attente.liste), envois_du_jour(self.user_id))
        suivi = self.suivis.get(mode)
        se = self.suivis_envoi[mode] = _SuiviEnvoi(mode, self.horloge.maintenant(), len(attente.liste), attente.test)
        if self.telegram and not self.hors_ligne:
            texte = self._texte_envoi(se)
            se.message_id = self._telegram(lambda: self._envoyer_tg(texte)) or 0
            se.envoye, se.maj = texte, self.horloge.maintenant()

        def progression(_pct, texte):
            if m := re.match(r"(\d+)/", texte):
                se.envoyes = int(m.group(1))
            if suivi:
                suivi.etape = f"envoi : {texte}"
            self.avancer()
        if suivi:
            suivi.etape = f"envoi de {len(attente.liste)} mails"
            self.avancer(suivi, force=True)
        fin = ""
        try:
            if not self.reseau.attendre("envoi"):
                raise ErreurUtilisateur("pas d'accès internet, rien n'est envoyé.")
            compte = envoi.verifier_avant_envoi(self.user_id, mode)
            if attente.test and not compte["mode_test"]:
                raise ErreurUtilisateur("le mode essai a été coupé depuis le résumé : relance la campagne pour valider "
                                        "un envoi réel.")
            # Essai annoncé ou activé depuis : essai. Jamais réel sans l'avoir annoncé
            r = envoi.main(self.user_id, limite=len(attente.liste), test=attente.test,
                           stop_event=_ArretEnvoi(self, dans_fil), log_fn=self._log_envoi, on_progress=progression,
                           mode=mode, pause=PAUSE_ENVOIS, autorises={e["id"]: e["adresses"] for e in attente.liste},
                           reseau=self.reseau, reprise=self._reprise_smtp(mode, dans_fil))
            self._noter(mode, envoyes=r["envoyes"], echecs=r["echecs"], essai=bool(compte["mode_test"]),
                        **({"incertains": r["incertains"]} if r.get("incertains") else {}))
            fin = (f"{r['envoyes']} emails envoyés, {r['echecs']} échec(s)"
                   + (" (mode essai)" if compte["mode_test"] else "") + (" — arrêté" if r["arret"] == "stop" else ""))
            se.envoyes = r["envoyes"]
            self._finir_suivi(mode, fin)
            suite = " Plafond du jour atteint." if r["arret"] == "plafond" else ""
            incertains = (f" {r['incertains']} envoi(s) incertain(s) (connexion coupée pendant l'envoi) : à vérifier "
                          "dans les messages envoyés, jamais renvoyé(s)." if r.get("incertains") else "")
            self.notifier(f"✅ {mode} : {r['envoyes']} emails envoyés, {r['echecs']} échec(s)."
                          + (" 🧪 Mode essai." if compte["mode_test"] else "") + suite + incertains)
        except (ErreurUtilisateur, ChiffrementIndisponible, envoi.EnvoiInterrompu) as e:
            fin = f"envoi arrêté : {e}"
            self._noter(mode, erreur=str(e))
            self._finir_suivi(mode, fin)
            reste = len(attente.liste) - se.envoyes
            garde = (f" Les {reste} mail(s) non envoyés restent prêts pour la campagne suivante." if reste > 0 else "")
            self.notifier(f"❌ {mode} : envoi arrêté. {e}{garde}")
        finally:
            se.fin = fin or "envoi interrompu"
            self.avancer(se, force=True)
            verrou.liberer()

    # ─── Fin : extinction ou veille ───────────────────────────────────────────
    def _resume(self) -> str:
        lignes = []
        for mode, b in self.bilan.items():
            if "envoyes" in b:
                fait = f"{b['envoyes']} envoyés"
            elif mode in self.attentes:
                fait = f"{b.get('proposees', 0)} en attente de ta validation"
            else:
                fait = b.get("erreur") or b.get("validation") or ("plafond atteint" if b.get("plafond") else "rien envoyé")
            lignes.append(f"{mode} : {b.get('examinees', 0)} examinées, {b.get('pretes', 0)} prêtes, {fait}")
        if self.offres.get("fin"):
            lignes.insert(0, f"offres : {self.offres['fin']}")
        return "\n".join(lignes) or "Rien à signaler."

    def _proposer_fin(self):
        """Message de fin, avec les boutons si CAMPAGNE_FIN=demander."""
        self._sans_boutons(self._message_fin)
        boutons = [("Éteindre le PC", f"{extinction.ETEINDRE}:{self._jeton_fin}"),
                   ("Mettre en veille jusqu'à la prochaine campagne", f"{extinction.VEILLE}:{self._jeton_fin}")]
        titre = "⏳ Préparation terminée, en attente de ta réponse." if self.attentes else "🏁 Campagne terminée."
        stats = "" if self.attentes else self._statistiques()
        self._message_fin = self.notifier(f"{titre}\n{self._resume()}" + (f"\n\n{stats}" if stats else ""),
                                          boutons if self.reglages.fin == "demander" else None)

    def _fin(self):
        self._proposer_fin()
        if self.reglages.fin in LIBELLES_FIN:
            self._compte_a_rebours(self.reglages.fin)
            return
        if self.reglages.fin != "demander" or not self._message_fin:
            return
        fin = self.horloge.maintenant() + timedelta(minutes=self.reglages.fin_attente_min)
        while not self.arret and (self._clics or self.horloge.maintenant() < fin):
            if not self._clics:
                self.relever(max(1, min(ATTENTE_TELEGRAM_S, int((fin - self.horloge.maintenant()).total_seconds()))))
                continue
            action = self._clics.pop(0).donnee.partition(":")[0]
            if action in LIBELLES_FIN and self._compte_a_rebours(action):
                break
        self._sans_boutons(self._message_fin)

    def _occupe(self) -> str:
        """Ce qui tourne encore (application, autre campagne), ou ""."""
        return ", ".join(occupes(sauf=(CAMPAGNE,)))

    def _annulation(self) -> bool:
        """« Annuler » cliqué, ou « Envoyer » (envoi lancé) : le PC doit rester allumé."""
        self._ranger_recus()
        return self._envoi_en_cours or any(c.donnee.startswith(("annuler:", "envoyer:")) for c in self._clics)

    def _annulee(self, libelle: str) -> bool:
        annule = self._annulation() or self.arret
        self._clics = [c for c in self._clics if c.donnee.startswith("envoyer:")]
        if annule:
            self.notifier(f"↩️ {libelle} annulée.")
        return annule

    def _compte_a_rebours(self, action: str) -> bool:
        """Deux minutes pour annuler, puis extinction ou veille. Vrai si elle a
        été demandée au système. Rien sans message reçu : pas d'annulation
        possible. Rien si quelque chose tourne, avant comme après l'attente."""
        libelle = LIBELLES_FIN[action]
        try:
            if self._envoi_en_cours:
                raise extinction.ErreurExtinction("un envoi de la campagne tourne encore.")
            if occupe := self._occupe():
                raise extinction.ErreurExtinction(f"un traitement tourne encore ({occupe}).")
            reveil = extinction.verifier(action)
            suite = f" Réveil le {reveil.strftime('%d/%m à %H:%M')}." if reveil else ""
            en_attente = " Les envois en attente de ta réponse ne partiront pas." if self.attentes else ""
            message = self.notifier(f"🔌 {libelle} dans 2 minutes.{suite}{en_attente}",
                                    [("Annuler", f"annuler:{self._jeton_fin}")])
            if not message:
                raise extinction.ErreurExtinction("message Telegram non parti, donc pas d'annulation possible.")
            fin = self.horloge.maintenant() + timedelta(seconds=DELAI_EXTINCTION_S)
            while not (self._annulation() or self.arret) and self.horloge.maintenant() < fin:
                self.relever(max(1, min(10, int((fin - self.horloge.maintenant()).total_seconds()))))
            self._sans_boutons(message)
            if self._annulee(libelle):
                return False
            if self._envoi_en_cours:
                raise extinction.ErreurExtinction("un envoi de la campagne a démarré entre-temps.")
            if occupe := self._occupe():
                raise extinction.ErreurExtinction(f"un traitement a démarré entre-temps ({occupe}).")
            extinction.verifier(action)
            if self._annulee(libelle):      # clic auquel il vient d'être répondu
                return False
            if self.attentes:
                self._abandonner("extinction demandée")
                campagnes_db.enregistrer_bilan(self._id, self.bilan, "terminee")
            self._arreter_ecoute()
            if self.telegram:
                self._telegram(self.telegram.confirmer_lecture)
            self.log(f"🔌 {libelle}")
            extinction.agir(action)
            self._parti = True
            return True
        except extinction.ErreurExtinction as e:
            self.notifier(f"⚠️ {libelle} impossible : {e}")
            return False
