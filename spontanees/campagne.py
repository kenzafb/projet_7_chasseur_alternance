"""
spontanees/campagne.py
======================
Campagne automatique d'entreprises à contacter (D213), lancée par
scripts/campagne.py. Pour chaque mode, dans l'ordre :

  1. préparation : recherche des emails par petits lots jusqu'à la cible ;
     file vide : nouvelle recherche d'entreprises ; garde-fous (durée, nombre
     d'entreprises, panne de la recherche web) ;
  2. validation : CAMPAGNE_VALIDATION=interface (défaut ; « Lancer une
     recherche » dans Spontanées, D266), rien n'est envoyé : la liste reste
     dans « Prêtes », validée par les cases et « Envoyer la sélection » ;
     auto, l'envoi suit la préparation, jusqu'à l'heure limite ;
  3. envoi : spontanees.envoi.main, le même que l'interface, restreint à la
     liste (entreprises ET adresses) préparée.

Connexion à internet (D218, D219, shared/reseau.py) : attendue au
démarrage, et dès qu'une recherche ou un envoi échoue faute de connexion :
pause, essai toutes les 30 s, jusqu'à CAMPAGNE_HEURE_BUTOIR ; revenue avant,
la campagne part ou reprend là où elle en était. Sinon : arrêt propre.

Budget par mode (D226) : CAMPAGNE_DUREE_MAX_MODE minutes et
CAMPAGNE_ENTREPRISES_MAX_MODE entreprises examinées au plus, indépendants
du plafond d'entreprises du profil ; au bout, le mode suivant commence.

Suivi : texte_etat() (avancement de chaque mode, de l'envoi), montré par
l'interface ; tout le reste au journal de la campagne (campagnes_db). Plus
de Telegram ni d'extinction du PC (D268).

Verrous : la campagne (une seule à la fois) et « spontanees » de
l'utilisateur, partagé avec l'interface et tenu seulement pendant une
recherche ou un envoi.

Envoi en parallèle (D230, CAMPAGNE_ENVOI_PARALLELE, oui par défaut ;
validation « auto ») : un mode préparé part tout de suite dans un fil à
part, pendant que les modes suivants se préparent. Un seul envoi à la fois
(file, un seul fil) ; le plafond du jour reste réservé mail par mail en base
(compte_envoi_db.reserver_envoi) ; l'envoi n'écrit que les lignes envoyées
(D213). « spontanees » est tenu tant que la préparation OU l'envoi tourne
(compteur), jamais pris deux fois. Arrêt : les deux s'arrêtent.
"""

import os
import queue
import re
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from database import campagnes_db
from database.compte_envoi_db import envois_du_jour
from database.dates import maintenant_affichage
from database.entreprises_db import compter_a_scraper, lire_entreprises
from database.profil_db import lire_profil
from shared import config
from shared.chiffrement import ChiffrementIndisponible
from shared.erreurs import ErreurUtilisateur
from shared.journal import journaliser
from shared.modes import get_mode
from shared.pipelines import SPONTANEES
from shared.reseau import HEURE_BUTOIR, Reseau, duree_lisible
from shared.verrous import CAMPAGNE, Verrou, nom_pipeline
from spontanees import envoi, recherche_emails, recuperation

LOT = 5                          # entreprises par lot de recherche d'emails
NOUVELLES_ENTREPRISES = 100      # par nouvelle recherche Sirene, LBA
PAUSE_ENVOIS = (120, 300)        # secondes entre deux mails
ATTENTE_INTERFACE_S = 15 * 60    # l'interface tient le verrou : attente au plus
# Envoi coupé (serveur SMTP injoignable, connexion réinitialisée) : nouvel
# essai du même mail après ces délais, puis toutes les 15 min, tant que
# l'heure limite n'est pas atteinte (D265)
REPRISE_SMTP_S = (60, 120, 240, 480, 900)
_LIGNE_ENTREPRISE = re.compile(r"^\[(\d+)/(\d+)\] (.+)$")     # « [283/5000] DOCTOLIB » (recherche_emails)
VALIDATIONS = ("interface", "auto")


class CampagneEnCours(Exception):
    """Une autre campagne tient le verrou."""


# ─── Réglages ─────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Reglages:
    cible: int = 30
    validation: str = "interface"
    heure_limite: str = "16:00"     # validation auto : plus d'envoi après
    duree_max_min: int = 90        # par mode et par campagne (D226), hors de la nuit
    heure_fin_recherche: str = "07:30"   # campagne de nuit (D258) : recherche jusqu'à cette heure
    max_entreprises: int = 150     # entreprises examinées, par mode et par campagne
    heure_butoir: str = HEURE_BUTOIR
    envoi_parallele: bool = True   # envoi d'un mode validé pendant la préparation des suivants
    duree_offres_min: int = 30     # recherche et analyse des offres au début de la campagne (D249) ; 0 : aucune
    cibles: tuple = ()             # ((mode, cible), ...) : objectif propre à un mode (envoi programmé, D274)

    def cible_de(self, mode: str) -> int:
        return dict(self.cibles).get(mode, self.cible)

    def verifier(self) -> "Reglages":
        if self.validation == "telegram":
            raise ErreurUtilisateur("CAMPAGNE_VALIDATION=telegram n'existe plus (Telegram retiré, D268) : interface "
                                    "(la liste reste dans « Prêtes ») ou auto.")
        if self.validation not in VALIDATIONS:
            raise ErreurUtilisateur(f"CAMPAGNE_VALIDATION : {' ou '.join(VALIDATIONS)}, pas « {self.validation} ».")
        for variable, heure, exemple in (("CAMPAGNE_HEURE_LIMITE", self.heure_limite, "16:00"),
                                         ("CAMPAGNE_HEURE_BUTOIR", self.heure_butoir, "13:00"),
                                         ("CAMPAGNE_HEURE_FIN_RECHERCHE", self.heure_fin_recherche, "07:30")):
            try:
                datetime.strptime(heure, "%H:%M")
            except ValueError:
                raise ErreurUtilisateur(f"{variable} : une heure comme {exemple}.") from None
        if min(self.cible, self.duree_max_min, self.max_entreprises, *dict(self.cibles).values()) < 1 \
                or self.duree_offres_min < 0:
            raise ErreurUtilisateur("Réglages de la campagne : des nombres positifs sont attendus.")
        return self


_VARIABLES = {"validation": "CAMPAGNE_VALIDATION", "heure_limite": "CAMPAGNE_HEURE_LIMITE",
              "duree_max_min": "CAMPAGNE_DUREE_MAX_MODE", "max_entreprises": "CAMPAGNE_ENTREPRISES_MAX_MODE",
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
    """Liste préparée d'un mode, envoyée (validation « auto »)."""
    mode: str
    liste: list[dict]
    test: bool


@dataclass
class _Suivi:
    """Avancement d'un mode, montré par texte_etat()."""
    mode: str
    debut: datetime
    etape: str = "préparation"
    examinees: int = 0
    pretes: int = 0
    trouves: int = 0
    en_cours: str = ""
    duree_min: int | None = None     # recherche finie : figée
    fin: str = ""                    # mode fini : ce qui s'est passé


@dataclass
class _SuiviEnvoi:
    """Avancement de l'envoi d'un mode (texte_etat)."""
    mode: str
    debut: datetime
    total: int
    test: bool = False
    envoyes: int = 0
    en_cours: str = ""
    fin: str = ""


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
        return bool(self.raison())


# Campagne de nuit : ordre des modes et partage du temps (D277). Rendement
# (adresses prêtes trouvées par heure) mesuré sur les dernières nuits ; tant
# qu'il y a moins de MINUTES_MESURE_MIN minutes de mesure pour un mode, les
# valeurs par défaut, mesurées la nuit du 10 décembre 2026 (stage 17 en
# 251 min, job 7 en 31 min), sont mêlées à la mesure en proportion du temps.
RENDEMENT_DEFAUT = {"stage": 4.0, "job": 13.0, "alternance": 4.0}
MINUTES_MESURE_MIN = 180
RENDEMENT_PLANCHER = 0.5           # jamais de division par zéro, jamais un mode oublié

# Campagne de nuit : heure du seul relevé de la boîte pendant la recherche (D277)
HEURE_RELEVE_NUIT = "06:30"

# Étape « trajets » (D256) : durée maximale à chaque campagne
DUREE_TRAJETS_S = 10 * 60


class _ArretOffres:
    """stop_event de la recherche et de l'analyse des offres (D249) : arrêt
    demandé, connexion coupée ou budget du mode écoulé (D277).
    Regardé entre deux sources et entre deux offres analysées."""

    def __init__(self, campagne: "Campagne", fin: datetime, minutes: int):
        self.campagne, self.fin, self.minutes = campagne, fin, minutes

    def raison(self) -> str:
        if self.campagne.hors_ligne:
            return "pas d'accès internet"
        if self.campagne.arret:
            return "arrêt demandé"
        if self.campagne.horloge.maintenant() >= self.fin:
            return f"durée des offres atteinte ({self.minutes} min)"
        return ""

    def is_set(self) -> bool:
        return bool(self.raison())

    def wait(self, secondes: float) -> bool:
        return self.is_set()


class _ArretEnvoi:
    """stop_event d'un envoi : sa pause regarde l'arrêt chaque seconde."""

    def __init__(self, campagne: "Campagne", dans_fil: bool = False):
        self.campagne, self.dans_fil = campagne, dans_fil

    def is_set(self) -> bool:
        return self.campagne.arret

    def wait(self, secondes: float) -> bool:
        self.campagne.dormir_fil(secondes)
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



# ─── Campagne ─────────────────────────────────────────────────────────────────
class Campagne:
    """Une campagne : préparation, puis envoi (validation « auto ») ou liste
    laissée dans « Prêtes » (validation « interface »)."""

    def __init__(self, user_id: int, modes, reglages: Reglages, horloge=None, reseau: Reseau | None = None):
        self.user_id, self.modes, self.reglages = user_id, list(modes), reglages
        self.horloge = horloge or Horloge()
        self.arret = False                 # SIGTERM, Ctrl+C ; ou connexion absente à l'heure butoir
        self.reseau = reseau or Reseau(self.horloge, self.log, arret=lambda: self.arret,
                                       heure_butoir=reglages.heure_butoir)
        self.reseau.au_retour = self._connexion_revenue
        self._lancee = False               # attente de la connexion au démarrage passée
        self.fin_recherche: datetime | None = None   # campagne de nuit (D258) : fin de toute recherche
        self.releve_nuit: datetime | None = None     # relevé unique entre deux lots, vers 6:30 (D277)
        self.rendements: dict[str, float] = {}       # nuit : adresses par heure de chaque mode (D277)
        self._passe = 1                              # nuit : 2 au retour au premier mode (D277)
        self.bilan = {}                    # mode -> chiffres
        self.offres = {}                   # étape « offres » (D249) : etape, fin, ajoutees, analysees, notifiees
        self._id = None
        self._debut = None
        self.suivis: dict[str, _Suivi] = {}
        self._verrou_suivi = threading.Lock()
        self._raison_vide: dict[str, str] = {}                 # mode -> pourquoi rien n'est à chercher
        # Envoi en parallèle
        self.suivis_envoi: dict[str, _SuiviEnvoi] = {}
        self._fil_envoi: _FilEnvoi | None = None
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
        if self._id is not None:
            try:
                campagnes_db.noter(self._id, message)
            except Exception as e:   # la base occupée ne doit pas arrêter la campagne
                journaliser(f"[campagne] journal non écrit ({type(e).__name__})")

    def notifier(self, texte: str):
        """Message de la campagne : au journal (visible dans l'interface), en entier."""
        for ligne in texte.splitlines():
            if ligne.strip():
                self.log(ligne)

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
                  f"Emails prêts : {s.pretes} / {r.cible_de(s.mode)} ({s.trouves} trouvés par cette campagne)",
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
        return "\n\n".join(blocs)

    def _commencer_suivi(self, mode: str) -> _Suivi:
        s = self.suivis[mode] = _Suivi(mode, self.horloge.maintenant())
        return s

    def _finir_suivi(self, mode: str, fin: str):
        if (s := self.suivis.get(mode)) and not s.fin:
            s.fin = fin
            if s.duree_min is None:
                s.duree_min = round((self.horloge.maintenant() - s.debut).total_seconds() / 60)

    def patienter(self, secondes: float):
        """Attend, en regardant l'arrêt toutes les 5 s."""
        fin = self.horloge.maintenant() + timedelta(seconds=secondes)
        while not self.arret and (reste := (fin - self.horloge.maintenant()).total_seconds()) > 0:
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
            verrou.liberer()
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
            # Un seul relevé de la boîte pendant la recherche de la nuit, entre deux lots, vers 6:30 (D277)
            h, m = map(int, HEURE_RELEVE_NUIT.split(":"))
            releve = self._debut.replace(hour=h, minute=m, second=0, microsecond=0)
            self.releve_nuit = releve if self.fin_recherche and self._debut < releve < self.fin_recherche else None
            if not self.reseau.attendre("démarrage"):
                self.log("⏹️ Campagne arrêtée avant de commencer : pas d'accès internet, rien n'est cherché ni envoyé.")
                campagnes_db.enregistrer_bilan(self._id, self.bilan, "arretee")
                return
            self._lancee = True
            self.notifier(f"▶️ Campagne commencée : {', '.join(self.modes)}, {self.reglages.cible} entreprises par mode"
                          + (f", recherche jusqu'à {self.reglages.heure_fin_recherche}" if self.fin_recherche else "")
                          + {"auto": f". Envoi automatique, jusqu'à {self.reglages.heure_limite}.",
                             "interface": ". Rien n'est envoyé : la liste reste dans « Prêtes »."}[self.reglages.validation])
            self._signaler_passe(interrompues)
            self._relever_boite()
            self._offres()
            self._trajets()
            for mode in self.modes:
                if raison := self._rien_a_chercher(mode):
                    self.notifier(f"⚠️ {mode} : aucune entreprise à examiner, et rien à chercher. {raison}")
            if self.fin_recherche:
                self._ordonner_modes()
            for mode in self.modes:
                if self.arret:
                    break
                self._releve_entre_lots()
                self._un_mode(mode)
            self._retour_au_premier_mode()
            self._reprise_de_fin_de_nuit()
            self._attendre_envois()
            etat = "arretee" if self.arret else "terminee"
            campagnes_db.enregistrer_bilan(self._id, self.bilan, etat)
            if self.hors_ligne:
                self.log("⏹️ Campagne arrêtée : pas d'accès internet.")
            elif self.arret:
                self.notifier("⏹️ Campagne arrêtée. " + self._resume())
            else:
                self._fin()
        except Exception as e:
            self.notifier(f"❌ Campagne interrompue par une erreur ({type(e).__name__}). Voir le journal.")
            if self._id is not None:
                campagnes_db.enregistrer_bilan(self._id, self.bilan, "erreur")
            raise

    def rendement(self, mode: str) -> float:
        """Adresses prêtes trouvées par heure de recherche (D277) : mesure des
        dernières nuits, mêlée à RENDEMENT_DEFAUT tant qu'elle est mince."""
        if mode not in self.rendements:
            defaut = RENDEMENT_DEFAUT.get(mode, 4.0)
            try:
                trouves, minutes = campagnes_db.rendements(self.user_id).get(mode, (0, 0))
            except Exception:
                trouves, minutes = 0, 0
            poids = min(1.0, minutes / MINUTES_MESURE_MIN)
            mesure = trouves * 60 / minutes if minutes else defaut
            self.rendements[mode] = max(RENDEMENT_PLANCHER, poids * mesure + (1 - poids) * defaut)
        return self.rendements[mode]

    def _besoin_h(self, mode: str) -> float:
        """Heures qu'il faudrait au mode pour atteindre son objectif."""
        cible = self.reglages.cible_de(mode)
        manque = max(0, cible - len(envoi.pretes(self.user_id, mode, cible)))
        return manque / self.rendement(mode)

    def _ordonner_modes(self):
        """Nuit (D277) : le mode le plus rapide d'abord (rendement le plus haut)."""
        ordre = sorted(self.modes, key=lambda m: -self.rendement(m))
        self._modes_nuit = list(ordre)
        if len(ordre) > 1:
            self.log("Ordre de la nuit : " + ", ".join(f"{m} ({self.rendement(m):.1f} adresses/h)" for m in ordre))
        self.modes = ordre

    def _retour_au_premier_mode(self):
        """Nuit (D277) : du temps reste et un mode n'a pas son objectif parce
        que son temps était écoulé : nouveau passage, dans l'ordre, jusqu'à
        la fin de la recherche. Une seule fois ; préparation seule."""
        if (self.fin_recherche is None or self.arret or self.hors_ligne or self._passe > 1
                or self.reglages.validation != "interface"
                or self.horloge.maintenant() >= self.fin_recherche - timedelta(minutes=5)):
            return
        reprendre = [m for m in self.modes
                     if str(self.bilan.get(m, {}).get("raison", "")).startswith("heure de fin de recherche atteinte")
                     and self._besoin_h(m) > 0]
        if not reprendre:
            return
        self._passe = 2
        self.modes = reprendre
        self.log(f"🔁 Du temps reste jusqu'à {self.fin_recherche:%H:%M} : retour à {', '.join(reprendre)}.")
        for mode in reprendre:
            if self.arret:
                break
            self._releve_entre_lots()
            self._un_mode(mode)

    def _reprise_de_fin_de_nuit(self):
        """Nuit (D276, D277) : les entreprises coupées par le plafond de 90 s
        repassent une fois (plafond 180 s) dans le temps qui reste avant la
        fin de la recherche, mode le plus rapide d'abord, objectif atteint ou
        non (une adresse de plus reste prête pour le jour d'envoi suivant).
        Préparation seule, ni envoi ni nouvelle validation."""
        if self.fin_recherche is None or self.reglages.validation != "interface":
            return
        for mode in getattr(self, "_modes_nuit", self.modes):
            if self.arret or self.hors_ligne or self.horloge.maintenant() >= self.fin_recherche - timedelta(minutes=5):
                return
            if not compter_a_scraper(self.user_id, mode, reprise=True):
                continue
            verrou = self._verrou_spontanees()
            if verrou is None:
                return
            avant, faites_total = len(envoi.pretes(self.user_id, mode)), 0
            try:
                self.log(f"🔁 {mode} : reprise des entreprises coupées jusqu'à {self.fin_recherche:%H:%M}.")
                arret = _ArretRecherche(self, self.fin_recherche, "heure de fin de recherche atteinte",
                                        f"{self.fin_recherche:%H:%M}")
                while (file := compter_a_scraper(self.user_id, mode, reprise=True)) and not arret.is_set():
                    self.reseau.attendre("reprise")
                    self._releve_entre_lots()
                    try:
                        recherche_emails.main(self.user_id, stop_event=arret, log_fn=self.log, max_scrapees=LOT,
                                              mode=mode, reseau=self.reseau, reprise=True)
                    except Exception as e:      # jamais bloquant : ce qui est prêt reste prêt
                        self.log(f"❌ {mode} : reprise interrompue ({type(e).__name__} : {e})")
                        break
                    faites = file - compter_a_scraper(self.user_id, mode, reprise=True)
                    faites_total += faites
                    if faites <= 0:
                        break
            finally:
                verrou.liberer()
            gagnees = max(0, len(envoi.pretes(self.user_id, mode)) - avant)
            self.log(f"{mode} : reprise, {faites_total} entreprises coupées reprises, {gagnees} prête(s) de plus.")
            prec = self.bilan.get(mode, {})
            self._noter(mode, reprises=prec.get("reprises", 0) + faites_total,
                        pretes=len(envoi.pretes(self.user_id, mode)),
                        emails_trouves=prec.get("emails_trouves", 0) + gagnees)

    def _releve_entre_lots(self):
        """Relevé de la nuit (D277) : une seule fois, à HEURE_RELEVE_NUIT ou
        juste après, entre deux lots ; le planificateur n'en lance pas pendant
        la recherche."""
        if self.releve_nuit is None or self.horloge.maintenant() < self.releve_nuit or self.arret:
            return
        self.releve_nuit = None
        self.log("📬 Relevé de la boîte de la nuit, entre deux lots.")
        self._relever_boite()

    def _relever_boite(self):
        """Relevé de la boîte au lancement (D240) : réponses, statuts,
        relances proposées, brouillons Gmail. Jamais bloquant pour la campagne."""
        from boite.lancement import au_debut_de_campagne
        try:
            ligne = au_debut_de_campagne(self.user_id, self.log)
        except Exception as e:   # la boîte ne doit jamais empêcher la campagne
            ligne = f"Boîte : relevé impossible ({type(e).__name__}) ; la campagne continue."
        self.log(ligne)

    def _offres(self):
        """Étape « offres » (D249), avant les candidatures spontanées :
        recherche de chaque mode (sources du profil), analyse habituelle
        (règles Python avant l'IA, D204) ; les offres notées sont dans l'onglet
        Offres (plus d'alerte Telegram, D268). Durée
        bornée pour chaque mode (budget_offres : 10 min en stage, 20 en job,
        D277 ; CAMPAGNE_OFFRES_DUREE_MAX au plus) : au-delà, le reste de
        l'analyse du mode se fera à la campagne suivante, le mode suivant a
        son propre budget. Une erreur est notée au journal, la
        campagne continue. Jamais en même temps que l'interface (verrous
        recherche et analyse)."""
        if self.reglages.duree_offres_min <= 0 or self.arret:
            return
        o = self.offres = {"etape": "recherche des offres", "fin": "", "ajoutees": 0, "analysees": 0}
        raisons = []
        for mode in self.modes:       # un budget par mode (D277), recherche puis analyse du mode
            if self.arret or self.hors_ligne:
                break
            minutes = self.budget_offres(mode)
            arret = _ArretOffres(self, self.horloge.maintenant() + timedelta(minutes=minutes), minutes)
            try:
                self._chercher_offres(arret, (mode,))
                self._analyser_offres(arret, (mode,))
            except Exception as e:      # jamais bloquant pour la campagne
                self.log(f"❌ Offres {mode} : {type(e).__name__} : {e} ; la campagne continue")
            if raison := arret.raison():
                self.log(f"⏹️ Offres {mode} : {raison}. Le reste se fera à la campagne suivante.")
                raisons.append(raison if len(self.modes) == 1 else f"{mode} : {raison}")
        o["fin"] = (f"{o['ajoutees']} nouvelles, {o['analysees']} analysées"
                    + (f" ({' ; '.join(raisons)})" if raisons else ""))
        self.log(f"Offres : {o['fin']}")

    def budget_offres(self, mode: str) -> int:
        """Minutes des offres d'un mode (D277) : celles du mode (stage 10,
        job 20), CAMPAGNE_OFFRES_DUREE_MAX au plus ; ce réglage seul sinon."""
        return min(get_mode(mode).get("offres_duree_min", self.reglages.duree_offres_min),
                   self.reglages.duree_offres_min)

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

    def _chercher_offres(self, arret, modes):
        from database.profil_db import lire_profil as profil_de
        from offres.recherche_mode import rechercher_mode
        from shared.erreurs import exiger_profil
        from shared.pipelines import RECHERCHE
        from shared.reglages import reglages_complets
        for mode in modes:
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

    def _analyser_offres(self, arret, modes):
        from database.candidatures_db import compter_en_attente
        from database.profil_db import lire_profil as profil_de
        from offres.analyse_differee import analyser_en_attente
        from shared.ia import ErreurIABloquante
        from shared.pipelines import ANALYSE
        if not config.analyse_ia_active():
            self.log(f"Offres : analyse non lancée ({config.MESSAGE_IA_DESACTIVEE}).")
            return
        for mode in modes:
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
        """Campagnes interrompues (D226) : notées au journal."""
        for c in interrompues:
            quand = f" du {c['debut']:%d/%m à %H:%M}" if c["debut"] else ""
            self.log(f"⚠️ Campagne{quand} interrompue sans fin propre (PC éteint, processus arrêté) ; ce qui était "
                     "prêt reste prêt dans l'interface.")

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
        self.log(f"🌐 Connexion revenue à {revenue:%H:%M}, campagne {'reprise' if self._lancee else 'lancée'} "
                 f"(coupure depuis {debut:%H:%M}).")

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
        reste = config.PLAFOND_ENVOIS_JOUR - deja - engages
        maximum = min(self.reglages.cible_de(mode), max(0, reste), config.LIMITE_ENVOIS_PAR_LANCEMENT)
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
        if maximum < self.reglages.cible_de(mode):
            self.log(f"{mode} : {maximum} mails possibles aujourd'hui (plafond de {config.PLAFOND_ENVOIS_JOUR})")
        if self.horloge.maintenant() >= self.limite:
            self._noter(mode, validation="heure limite passée")
            self._finir_suivi(mode, "heure limite passée, rien n'est envoyé")
            self.notifier(f"⏹️ {mode} : {len(liste)} emails prêts, mais l'heure limite ({self.reglages.heure_limite}) "
                          "est passée. Rien n'est envoyé ; la liste reste dans « Prêtes ».")
            return
        self._lancer_envoi(Attente(mode, liste, bool(compte["mode_test"])))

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
        plus_de_nouvelles = False      # Sirene et LBA n'ont plus rien donné pendant ce passage
        avant = len(envoi.pretes(self.user_id, mode))
        try:
            arret = _ArretRecherche(self, *self._echeance(mode, debut))
            recherche_emails.reinitialiser_recherche()
            cible = self.reglages.cible_de(mode)
            while (pretes := len(envoi.pretes(self.user_id, mode, cible))) < cible:
                suivi.pretes, suivi.trouves, suivi.examinees = pretes, max(0, pretes - min(avant, cible)), examinees
                self.reseau.attendre("recherche")        # tout de suite si la connexion est là
                self._releve_entre_lots()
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
                        if not plus_de_nouvelles and self._nouvelles_entreprises(mode, arret):
                            continue
                        if not self.reseau.en_ligne():
                            continue                     # coupure : attendue en haut de la boucle
                        plus_de_nouvelles = True
                        # Fin de la recherche : les entreprises coupées par le plafond de
                        # temps repassent une seule fois, dans le temps qui reste (D276)
                        coupees = compter_a_scraper(self.user_id, mode, reprise=True)
                        if coupees and not arret.is_set():
                            suivi.etape = "reprise des entreprises coupées"
                            recherche_emails.main(self.user_id, stop_event=arret, log_fn=self.log,
                                                  max_scrapees=min(LOT, reste), mode=mode, reseau=self.reseau,
                                                  reprise=True)
                            faites = coupees - compter_a_scraper(self.user_id, mode, reprise=True)
                            examinees += faites
                            if faites <= 0 and not arret.is_set():
                                raison = "recherche d'emails sans progrès"
                                break
                            continue
                        raison = arret.raison() or self._raison_vide.get(mode) or "plus d'entreprise à trouver"
                        break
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
                if faites <= 0 and not arret.is_set():
                    raison = "recherche d'emails sans progrès"
                    break
        finally:
            verrou.liberer()
        duree = round((self.horloge.maintenant() - debut).total_seconds() / 60)
        toutes = len(envoi.pretes(self.user_id, mode))
        trouves = max(0, toutes - avant)
        if self._passe > 1:              # retour au premier mode (D277) : chiffres cumulés
            prec = self.bilan.get(mode, {})
            examinees += prec.get("examinees", 0)
            trouves += prec.get("emails_trouves", 0)
            duree += prec.get("duree_min", 0)
        self._noter(mode, examinees=examinees, emails_trouves=trouves, pretes=toutes,
                    duree_min=duree, raison=raison)
        suivi.examinees, suivi.pretes, suivi.trouves = examinees, toutes, max(0, toutes - avant)
        suivi.duree_min, suivi.en_cours, suivi.etape = duree, "", f"recherche finie ({raison})"
        signe = "✅" if raison == "cible atteinte" else "⏹️"
        self.notifier(f"{signe} {mode} : recherche finie ({raison}).\n{examinees} entreprises examinées, "
                      f"{max(0, toutes - avant)} avec un email vérifié, {toutes} prêtes, {duree} min.")

    def _echeance(self, mode: str, debut: datetime) -> tuple[datetime, str, str]:
        """(échéance, quoi, détail) de la recherche du mode (D258). La nuit :
        une part du temps restant jusqu'à l'heure de fin de recherche,
        proportionnelle à son besoin (objectif manquant / rendement) parmi
        ceux du mode et des suivants (D277) ; le jour : durée maximale par mode."""
        if self.fin_recherche is None or debut >= self.fin_recherche:
            return debut + timedelta(minutes=self.reglages.duree_max_min), "", ""
        suivants = self.modes[self.modes.index(mode) + 1:] if mode in self.modes else []
        # Part du temps restant proportionnelle à ce qu'il faut à chaque mode
        # (objectif manquant / rendement, D277)
        besoins = [self._besoin_h(m) for m in (mode, *suivants)]
        part = besoins[0] / sum(besoins) if sum(besoins) > 0 else 1.0
        fin = debut + (self.fin_recherche - debut) * part
        detail = f"{fin:%H:%M}" + (f", la suite gardée pour {', '.join(suivants)}" if suivants and part < 1 else "")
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
        recuperation.main(self.user_id, stop_event=arret, max_entreprises=NOUVELLES_ENTREPRISES, log_fn=self.log,
                          mode=mode)
        return len(lire_entreprises(self.user_id, mode)) > avant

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
        """Fin de campagne : attend que le fil d'envoi ait tout fini ; arrêt
        demandé : il s'arrête au mail suivant."""
        while not self.arret and not self._envois_finis.wait(0.2):   # temps réel : l'horloge peut être figée
            pass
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
            self._log_envoi(f"🔁 {mode} : envoi en pause ({erreur}). Nouvel essai à {quand:%H:%M} (essai {essai + 1}), "
                            f"jusqu'à {self.reglages.heure_limite} au plus.")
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

        def progression(_pct, texte):
            if m := re.match(r"(\d+)/", texte):
                se.envoyes = int(m.group(1))
            if suivi:
                suivi.etape = f"envoi : {texte}"
        if suivi:
            suivi.etape = f"envoi de {len(attente.liste)} mails"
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
            verrou.liberer()

    # ─── Fin ──────────────────────────────────────────────────────────────────
    def _resume(self) -> str:
        lignes = []
        for mode, b in self.bilan.items():
            if "envoyes" in b:
                fait = f"{b['envoyes']} envoyés"
            else:
                fait = b.get("erreur") or b.get("validation") or ("plafond atteint" if b.get("plafond") else "rien envoyé")
            lignes.append(f"{mode} : {b.get('examinees', 0)} examinées, {b.get('pretes', 0)} prêtes, {fait}")
        if self.offres.get("fin"):
            lignes.insert(0, f"offres : {self.offres['fin']}")
        return "\n".join(lignes) or "Rien à signaler."

    def _fin(self):
        """Résumé et statistiques, au journal."""
        stats = self._statistiques()
        self.notifier(f"🏁 Campagne terminée.\n{self._resume()}" + (f"\n\n{stats}" if stats else ""))
