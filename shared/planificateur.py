"""
shared/planificateur.py
=======================
Planificateur unique (D272, D274) : un seul processus, le même dans le
conteneur (service « planificateur » de compose) et sur le portable
(service utilisateur chasseur-planificateur.service), à la place des
minuteurs systemd chasseur-boite.timer et chasseur-campagne.timer.

Un tour par minute :

- **Traitements longs**, qui se servent de l'IA : relevé de la boîte de
  chaque compte qui a un compte d'envoi (tous les quarts d'heure de 7:00 à
  22:00, toutes les heures pleines sinon, D277 ; pendant sa recherche de la
  nuit, aucun : la campagne en fait un seul vers 6:30) et recherche de la nuit de l'envoi programmé (shared/programmation.py).
  **Un seul à la fois, jamais en parallèle**, chacun dans un processus à
  part (scripts/boite.py, scripts/campagne.py --preparation), en file : la
  recherche passe avant les relevés. Un relevé déjà en file n'est pas
  doublé ; une heure manquée n'est pas rattrapée.
- **Envoi programmé** : à chaque tour, pendant qu'un traitement long tourne
  ou non (l'envoi n'utilise pas l'IA) : liste prête, validation automatique,
  un mail quand son heure est venue, fin de plage, notifications.
- **Notifications** de la base (shared/evenements.py) après chaque
  traitement long : nouvelles actions à faire (D280), offres au-dessus du
  seuil ; rappel des actions encore ouvertes à 18 h (HEURE_RAPPEL), une fois
  par jour.

Rien ne tourne tant que la base n'est pas à la dernière migration (le
service app migre au démarrage). PROGRAMMATION_ACTIVE=non (essai du
conteneur sur le portable) : relevés seulement, ni recherche ni envoi.
"""

import os
import subprocess
import sys
import threading
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from shared import config

RACINE = Path(__file__).resolve().parent.parent
DELAI_RELEVE_S = 30 * 60          # comme TimeoutStartSec=30min de l'ancien chasseur-boite.service
MARGE_RECHERCHE_S = 15 * 60       # après la fin prévue de la recherche, avant de l'arrêter
ATTENTE_ARRET_S = 60
TROU_SIGNALE = timedelta(minutes=5)   # entre deux tours : veille ou arrêt du PC, noté au journal (D278)              # après SIGTERM, avant SIGKILL
HEURE_RAPPEL = 18                  # rappel des actions encore ouvertes (D280), heure locale
CODE_OCCUPE = 3                   # scripts/boite.py et campagne.py : verrou occupé, pas un échec
ANCIENNES_VARIABLES = ("PLANIFICATEUR_CAMPAGNE", "PLANIFICATEUR_CAMPAGNE_MODES", "PLANIFICATEUR_CAMPAGNE_CIBLE")


def _maintenant() -> datetime:
    return datetime.now(UTC)


def variables_refusees() -> list[str]:
    """Anciennes variables encore renseignées (remplacées par l'envoi programmé, D274)."""
    return [v for v in ANCIENNES_VARIABLES if os.getenv(v, "").strip()]


def programmation_active() -> bool:
    return os.getenv("PROGRAMMATION_ACTIVE", "").strip().lower() not in ("non", "false", "0", "no")


def prochaine_heure_pleine(maintenant: datetime) -> datetime:
    """Heure pleine strictement après `maintenant` (UTC : les fuseaux de
    France ont des décalages d'heures entières)."""
    m = maintenant.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    return m + timedelta(hours=1)


RELEVE_JOUR = (7, 22)              # heures locales : relevé tous les quarts d'heure de 7:00 à 22:00 (D277)


def prochain_releve(maintenant: datetime) -> datetime:
    """Prochain relevé (D277) : quart d'heure suivant de 7:00 à 22:00 (heure
    de Paris), heure pleine suivante sinon ; strictement après `maintenant`."""
    m = maintenant.astimezone(UTC).replace(second=0, microsecond=0)
    quart = m + timedelta(minutes=15 - m.minute % 15)
    local = quart.astimezone(ZoneInfo(config.FUSEAU_AFFICHAGE))
    if RELEVE_JOUR[0] <= local.hour < RELEVE_JOUR[1]:
        return quart
    return prochaine_heure_pleine(maintenant)


def prochaine_minute(maintenant: datetime) -> datetime:
    return maintenant.replace(second=0, microsecond=0) + timedelta(minutes=1)


def comptes_configures() -> list[int]:
    """Utilisateurs qui ont un compte d'envoi (le relevé lit cette boîte), par id."""
    from database.connexion import SessionLocal
    from database.models import CompteEnvoi
    db = SessionLocal()
    try:
        return [uid for (uid,) in db.query(CompteEnvoi.user_id).order_by(CompteEnvoi.user_id)]
    finally:
        db.close()


def base_a_jour() -> bool:
    from database.schema import revision_courante, revision_tete
    return revision_courante() == revision_tete()


@dataclass
class Traitement:
    """Traitement long en file ou en cours : « releve » ou « recherche »."""
    quoi: str
    user_id: int
    cmd: list
    delai_s: float | None = None
    recherche: object = None          # programmation.Recherche
    processus: object = None
    limite: datetime | None = None
    arret_demande: datetime | None = None


def _evenements(user_id: int, journal):
    from shared import evenements
    for nom, f in (("réponses", evenements.reponses), ("offres", evenements.offres)):
        try:
            f(user_id)
        except Exception as e:   # une notification ratée n'arrête jamais le planificateur
            journal(f"Notifications ({nom}), compte {user_id} : {type(e).__name__} : {e}")


def _rappel(user_id: int):
    from shared import evenements
    evenements.rappel(user_id)


def _matin(user_id: int, maintenant, lignes):
    from shared import evenements
    evenements.matin(user_id, maintenant, lignes)


class Planificateur:
    """Boucle du planificateur. Remplaçables pour les tests : demarrer(cmd)
    -> processus (poll, terminate, kill, wait) ; horloge() -> datetime UTC ;
    journal(texte) ; attendre(secondes) -> vrai si l'arrêt est demandé ;
    comptes() ; base_prete() ; programmation (shared.programmation.Programmation) ;
    evenements(user_id, journal). arreter() depuis un signal."""

    def __init__(self, *, demarrer=None, horloge=_maintenant, journal=None, comptes=comptes_configures,
                 base_prete=base_a_jour, attendre=None, programmation=None, evenements=_evenements, matin=None, rappel=None,
                 verification=None):
        self.demarrer = demarrer or self._demarrer_processus
        self.horloge = horloge
        self.journal = journal or self._journal
        self.comptes = comptes
        self.base_prete = base_prete
        self._arret = threading.Event()
        self.attendre = attendre or self._arret.wait
        if programmation is None:
            from shared.programmation import Programmation
            programmation = Programmation(journal=self.journal)
        self.programmation = programmation
        self.evenements = evenements
        self.matin = matin or _matin
        self.rappel = rappel or _rappel
        if verification is None:
            from shared.incertains import Verification
            verification = Verification(journal=self.journal)
        self.verification = verification         # mails qui ont pu partir (D279)
        self.file: deque[Traitement] = deque()
        self.en_cours: Traitement | None = None
        self.prochain_releve: datetime | None = None
        self.dernier_tour: datetime | None = None
        self.matin_fait = None
        self.rappel_fait = None
        self.rappels_restants: set[int] = set()       # comptes à qui le rappel du soir n'est pas encore parti (D292)
        self._base_signalee = False
        self.programmes = programmation_active()

    # ─── Journal et processus ────────────────────────────────────────────────
    def _journal(self, texte: str):
        heure = datetime.now(ZoneInfo(config.FUSEAU_AFFICHAGE)).strftime("%Y-%m-%d %H:%M:%S")
        print(f"[planificateur {heure}] {texte}", flush=True)

    @staticmethod
    def _demarrer_processus(cmd: list[str]):
        """Processus enfant, priorité basse (comme Nice=10)."""
        return subprocess.Popen(cmd, cwd=RACINE, preexec_fn=lambda: os.nice(10))

    def arreter(self):
        self._arret.set()
        t = self.en_cours
        if t is not None and t.processus is not None and t.processus.poll() is None:
            t.processus.terminate()

    @property
    def arrete(self) -> bool:
        return self._arret.is_set()

    # ─── Traitements longs ───────────────────────────────────────────────────
    def _releve(self, uid: int) -> Traitement:
        return Traitement("releve", uid, [sys.executable, str(RACINE / "scripts" / "boite.py"),
                                          "--utilisateur", str(uid), "--appliquer"], DELAI_RELEVE_S)

    def _recherche(self, rech, maintenant: datetime, autres: int) -> Traitement:
        """Recherche de la nuit d'un compte ; la nuit est partagée avec les
        autres comptes qui attendent la leur."""
        fin = maintenant + (rech.fin - maintenant) / (1 + autres)
        fin_locale = fin.astimezone(ZoneInfo(config.FUSEAU_AFFICHAGE))
        cmd = [sys.executable, str(RACINE / "scripts" / "campagne.py"), "--utilisateur", str(rech.user_id),
               "--modes", ",".join(rech.modes), "--cibles", ",".join(f"{m}={n}" for m, n in rech.cibles),
               "--fin-recherche", fin_locale.strftime("%H:%M"), "--preparation"]
        return Traitement("recherche", rech.user_id, cmd,
                          (fin - maintenant).total_seconds() + MARGE_RECHERCHE_S, recherche=rech)

    def _tous(self) -> list[Traitement]:
        return [*self.file, *([self.en_cours] if self.en_cours else [])]

    def _lancer_suivant(self, maintenant: datetime):
        if self.en_cours is not None or not self.file or self.arrete:
            return
        t = self.file.popleft()
        if t.quoi == "recherche" and t.recherche.fin <= maintenant:
            self.journal(f"Recherche de la nuit, compte {t.user_id} : plus le temps (début de la plage), passée.")
            return
        if t.quoi == "recherche":
            autres = sum(1 for x in self.file if x.quoi == "recherche")
            t = self._recherche(t.recherche, maintenant, autres)
            self.programmation.ouvrir_recherche(t.recherche, maintenant)
            self.journal(f"Recherche de la nuit, compte {t.user_id} : {', '.join(t.recherche.modes)}, "
                         f"jusqu'à {t.cmd[t.cmd.index('--fin-recherche') + 1]}.")
        try:
            t.processus = self.demarrer(t.cmd)
        except Exception as e:   # processus impossible à lancer : la suite passe quand même
            self.journal(f"{t.quoi}, compte {t.user_id} : non lancé ({type(e).__name__} : {e})")
            self._fini(t, None, maintenant)
            return
        t.limite = maintenant + timedelta(seconds=t.delai_s) if t.delai_s else None
        self.en_cours = t

    def _suivre(self, maintenant: datetime):
        t = self.en_cours
        if t is None:
            return
        code = t.processus.poll()
        if code is None:
            if t.arret_demande is not None:
                if maintenant - t.arret_demande >= timedelta(seconds=ATTENTE_ARRET_S):
                    t.processus.kill()
            elif t.limite is not None and maintenant >= t.limite:
                self.journal(f"{t.quoi}, compte {t.user_id} : délai de {int(t.delai_s // 60)} min dépassé : arrêt.")
                t.processus.terminate()
                t.arret_demande = maintenant
            return
        self.en_cours = None
        self._fini(t, code, maintenant)

    def _fini(self, t: Traitement, code: int | None, maintenant: datetime):
        nom = {"releve": "Relevé", "recherche": "Recherche de la nuit"}[t.quoi]
        if code == CODE_OCCUPE:
            self.journal(f"{nom}, compte {t.user_id} : déjà en cours ailleurs.")
        elif code == 0:
            self.journal(f"{nom}, compte {t.user_id} : fait.")
        elif code is not None:
            self.journal(f"{nom}, compte {t.user_id} : échec (code {code}).")
        if t.quoi == "recherche":
            try:
                self.programmation.apres_recherche(t.user_id, maintenant)
            except Exception as e:
                self.journal(f"Envoi programmé, compte {t.user_id} : {type(e).__name__} : {e}")
        if not self._calme(maintenant):        # heures calmes : à 7 h, regroupées (D278)
            self.evenements(t.user_id, self.journal)

    @staticmethod
    def _calme(maintenant: datetime) -> bool:
        from shared.programmation import calme
        return calme(maintenant)

    def _matin(self, maintenant: datetime):
        """Premier tour après les heures calmes, une fois par jour : la
        notification regroupée de chaque compte (D278)."""
        jour = maintenant.astimezone(ZoneInfo(config.FUSEAU_AFFICHAGE)).date()
        if self._calme(maintenant) or self.matin_fait == jour:
            return
        self.matin_fait = jour
        comptes = set(self.comptes())
        if self.programmes:
            from shared.programmation import actifs
            try:
                comptes |= {uid for uid, _, _ in actifs()}
            except Exception:
                pass
        for uid in sorted(comptes):
            try:
                lignes = self.programmation.lignes_du_matin(uid, maintenant) if self.programmes else []
                self.matin(uid, maintenant, lignes)
            except Exception as e:   # une notification ratée n'arrête jamais le planificateur
                self.journal(f"Notification du matin, compte {uid} : {type(e).__name__} : {e}")

    def _rappel_du_soir(self, maintenant: datetime):
        """Rappel des actions encore ouvertes (D280), une fois par jour, au
        premier tour à partir de HEURE_RAPPEL et avant les heures calmes. Sans
        réseau, il attend : il part au premier tour où la connexion est
        revenue, avant les heures calmes ; après, il est abandonné (D292)."""
        from shared.evenements import RappelNonParti
        local = maintenant.astimezone(ZoneInfo(config.FUSEAU_AFFICHAGE))
        if local.hour < HEURE_RAPPEL or self._calme(maintenant):
            self.rappels_restants.clear()
            return
        reprise = self.rappel_fait == local.date()
        if not reprise:
            self.rappel_fait = local.date()
            self.rappels_restants = set(self.comptes())
        if not self.rappels_restants or (reprise and not self.programmation.en_ligne()):
            return
        for uid in sorted(self.rappels_restants):
            self.rappels_restants.discard(uid)
            try:
                self.rappel(uid)
            except RappelNonParti:
                self.rappels_restants.add(uid)
                if not reprise:
                    self.journal(f"Rappel des actions, compte {uid} : pas de connexion, il partira à son retour "
                                 "(avant 22 h).")
            except Exception as e:   # une notification ratée n'arrête jamais le planificateur
                self.journal(f"Rappel des actions, compte {uid} : {type(e).__name__} : {e}")

    # ─── Un tour ─────────────────────────────────────────────────────────────
    def tour(self):
        maintenant = self.horloge()
        if self.dernier_tour is not None and maintenant - self.dernier_tour > TROU_SIGNALE:
            # PC en veille ou arrêté (D278) : rien n'a pu partir ; le rythme reprend sans rattrapage
            heure = ZoneInfo(config.FUSEAU_AFFICHAGE)
            self.journal(f"aucun tour de {self.dernier_tour.astimezone(heure):%H:%M} à "
                         f"{maintenant.astimezone(heure):%H:%M} (PC en veille ou arrêté) : rien n'est parti "
                         "pendant ce temps, l'envoi reprend à son rythme.")
        self.dernier_tour = maintenant
        self._matin(maintenant)
        if not self.base_prete():
            if not self._base_signalee:
                self.journal("base pas à la dernière migration (le service app la migre au démarrage) ; "
                             "rien n'est lancé.")
                self._base_signalee = True
            return
        self._base_signalee = False
        self._rappel_du_soir(maintenant)
        self._suivre(maintenant)
        occupes = {t.user_id for t in self._tous() if t.quoi == "recherche"}
        if self.prochain_releve is None:
            self.prochain_releve = prochain_releve(maintenant)
        if maintenant >= self.prochain_releve:
            # Pendant sa recherche de la nuit, un compte n'a pas de relevé ici : la
            # campagne en fait un seul, entre deux lots, vers 6:30 (D277)
            deja = {t.user_id for t in self._tous() if t.quoi == "releve"} | occupes
            self.file.extend(self._releve(uid) for uid in self.comptes() if uid not in deja)
            self.prochain_releve = prochain_releve(maintenant)
        if self.programmes:
            try:
                for rech in self.programmation.recherches_dues(maintenant):
                    if rech.user_id not in occupes:      # devant les relevés, après les autres recherches
                        n = sum(1 for t in self.file if t.quoi == "recherche")
                        self.file.insert(n, Traitement("recherche", rech.user_id, [], recherche=rech))
                        occupes.add(rech.user_id)
            except Exception as e:
                self.journal(f"Envoi programmé (recherches) : {type(e).__name__} : {e}")
        self._lancer_suivant(maintenant)
        if self.programmes:
            self.programmation.avancer(maintenant, frozenset(occupes))
        try:
            self.verification.tour(maintenant, self.comptes())
        except Exception as e:      # jamais d'arrêt du planificateur pour un contrôle
            self.journal(f"Mails qui ont pu partir : {type(e).__name__} : {e}")

    def boucle(self, tours: int | None = None):
        """Un tour par minute jusqu'à arreter() (ou `tours` tours, pour les tests)."""
        self.journal("démarré : un tour par minute ; relevé de chaque compte tous les quarts d'heure de 7 h à "
                     "22 h, toutes les heures sinon, l'un après l'autre ; " + ("envoi programmé selon Paramètres." if self.programmes
                                    else "envoi programmé coupé (PROGRAMMATION_ACTIVE=non)."))
        faits = 0
        while not self.arrete:
            try:
                self.tour()
            except Exception as e:   # jamais d'arrêt du planificateur sur l'erreur d'un tour
                self.journal(f"tour en erreur : {type(e).__name__} : {e}")
            faits += 1
            if tours is not None and faits >= tours:
                break
            maintenant = self.horloge()
            if self.attendre(max(1.0, (prochaine_minute(maintenant) - maintenant).total_seconds())):
                break
        self._attendre_fin()
        self.journal("arrêté.")

    def _attendre_fin(self):
        """Arrêt demandé : le traitement en cours a reçu SIGTERM (arrêt propre
        de la campagne) ; SIGKILL après ATTENTE_ARRET_S."""
        t = self.en_cours
        if t is None or t.processus is None or not self.arrete:
            return
        try:
            t.processus.wait(timeout=ATTENTE_ARRET_S)
        except subprocess.TimeoutExpired:
            t.processus.kill()
            t.processus.wait()
