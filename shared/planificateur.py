"""
shared/planificateur.py
=======================
Planificateur interne du conteneur (D272), à la place des minuteurs systemd
(chasseur-boite.timer, chasseur-campagne.timer) : un processus à part
(service « planificateur » de compose, scripts/planificateur.py).

- **Relevé de la boîte** toutes les heures pleines, 24 h sur 24, 7 jours sur 7
  (D267), pour chaque compte qui a un compte d'envoi configuré, **l'un après
  l'autre, jamais en parallèle** : l'IA est partagée et la mémoire limitée.
  Chaque relevé est un processus à part (`scripts/boite.py --utilisateur N
  --appliquer`), comme sous systemd : une erreur, un délai dépassé ou un
  manque de mémoire n'arrête ni le planificateur ni les comptes suivants.
- **Campagne** : désactivée par défaut. PLANIFICATEUR_CAMPAGNE=HH:MM la
  lance du lundi au vendredi à cette heure (FUSEAU_AFFICHAGE), compte par
  compte, avec PLANIFICATEUR_CAMPAGNE_MODES (défaut stage,job) et
  PLANIFICATEUR_CAMPAGNE_CIBLE (défaut 30). Elle fait elle-même un relevé au
  début (D240).
- Un seul traitement à la fois : un relevé ou une campagne qui déborde
  décale le suivant ; une heure manquée n'est pas rattrapée.
- Rien ne tourne tant que la base n'est pas à la dernière migration (le
  service app migre au démarrage).
"""

import os
import subprocess
import sys
import threading
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from shared import config

RACINE = Path(__file__).resolve().parent.parent
DELAI_RELEVE_S = 30 * 60          # comme TimeoutStartSec=30min de chasseur-boite.service
ATTENTE_ARRET_S = 60              # après SIGTERM, avant SIGKILL
JOURS_CAMPAGNE = range(0, 5)      # lundi à vendredi
CODE_OCCUPE = 3                   # scripts/boite.py et campagne.py : verrou occupé, pas un échec


def _maintenant() -> datetime:
    return datetime.now(UTC)


def heure_campagne() -> time | None:
    """PLANIFICATEUR_CAMPAGNE (HH:MM) ; vide ou invalide : campagne désactivée."""
    valeur = os.getenv("PLANIFICATEUR_CAMPAGNE", "").strip()
    try:
        return time.fromisoformat(valeur) if valeur else None
    except ValueError:
        return None


def modes_campagne() -> str:
    return os.getenv("PLANIFICATEUR_CAMPAGNE_MODES", "").strip() or "stage,job"


def cible_campagne() -> int:
    try:
        return max(1, int(os.getenv("PLANIFICATEUR_CAMPAGNE_CIBLE", "").strip() or 30))
    except ValueError:
        return 30


def prochaine_heure_pleine(maintenant: datetime) -> datetime:
    """Heure pleine strictement après `maintenant` (UTC : les fuseaux de
    France ont des décalages d'heures entières)."""
    m = maintenant.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    return m + timedelta(hours=1)


def prochaine_campagne(maintenant: datetime, heure: time) -> datetime:
    """Prochain lundi à vendredi à `heure` (FUSEAU_AFFICHAGE), strictement après `maintenant`."""
    fuseau = ZoneInfo(config.FUSEAU_AFFICHAGE)
    local = maintenant.astimezone(fuseau)
    jour = local.date()
    for _ in range(8):
        quand = datetime.combine(jour, heure, tzinfo=fuseau)
        if quand.weekday() in JOURS_CAMPAGNE and quand > local:
            return quand.astimezone(UTC)
        jour += timedelta(days=1)
    raise AssertionError("aucun jour de semaine en 8 jours")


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


class Planificateur:
    """Boucle du planificateur. lancer(cmd, delai_s) -> code de sortie ;
    horloge() -> datetime UTC ; journal(texte) ; attendre(secondes) -> vrai
    si l'arrêt est demandé pendant l'attente. arreter() depuis un signal."""

    def __init__(self, *, lancer=None, horloge=_maintenant, journal=None, comptes=comptes_configures,
                 base_prete=base_a_jour, attendre=None):
        self.lancer = lancer or self._lancer_processus
        self.horloge = horloge
        self.journal = journal or self._journal
        self.comptes = comptes
        self.base_prete = base_prete
        self._arret = threading.Event()
        self.attendre = attendre or self._arret.wait
        self._processus = None

    # ─── Journal et processus ────────────────────────────────────────────────
    def _journal(self, texte: str):
        heure = datetime.now(ZoneInfo(config.FUSEAU_AFFICHAGE)).strftime("%Y-%m-%d %H:%M:%S")
        print(f"[planificateur {heure}] {texte}", flush=True)

    def _lancer_processus(self, cmd: list[str], delai_s: float | None) -> int:
        """Processus enfant, priorité basse (comme Nice=10). Délai dépassé ou
        arrêt demandé : SIGTERM, puis SIGKILL après ATTENTE_ARRET_S."""
        self._processus = p = subprocess.Popen(cmd, cwd=RACINE, preexec_fn=lambda: os.nice(10))
        try:
            return p.wait(timeout=delai_s)
        except subprocess.TimeoutExpired:
            self.journal(f"délai de {int(delai_s // 60)} min dépassé : arrêt du processus")
            p.terminate()
            try:
                return p.wait(timeout=ATTENTE_ARRET_S)
            except subprocess.TimeoutExpired:
                p.kill()
                return p.wait()
        finally:
            self._processus = None

    def arreter(self):
        self._arret.set()
        p = self._processus
        if p is not None and p.poll() is None:
            p.terminate()

    @property
    def arrete(self) -> bool:
        return self._arret.is_set()

    # ─── Traitements ─────────────────────────────────────────────────────────
    def _pour_chaque_compte(self, nom: str, cmd_compte, delai_s) -> dict:
        bilan = {"faits": [], "occupes": [], "erreurs": []}
        if not self.base_prete():
            self.journal(f"{nom} : base pas à la dernière migration (le service app la migre au démarrage) ; "
                         "rien n'est lancé.")
            return bilan
        comptes = self.comptes()
        if not comptes:
            self.journal(f"{nom} : aucun compte d'envoi configuré.")
            return bilan
        for uid in comptes:   # l'un après l'autre, jamais en parallèle
            if self.arrete:
                break
            try:
                code = self.lancer(cmd_compte(uid), delai_s)
            except Exception as e:   # processus impossible à lancer : les autres comptes passent quand même
                self.journal(f"{nom}, compte {uid} : non lancé ({type(e).__name__} : {e})")
                bilan["erreurs"].append(uid)
                continue
            if code == 0:
                bilan["faits"].append(uid)
            elif code == CODE_OCCUPE:
                self.journal(f"{nom}, compte {uid} : déjà en cours ailleurs, à l'heure suivante.")
                bilan["occupes"].append(uid)
            else:
                self.journal(f"{nom}, compte {uid} : échec (code {code}).")
                bilan["erreurs"].append(uid)
        self.journal(f"{nom} : {len(bilan['faits'])} fait(s), {len(bilan['occupes'])} occupé(s), "
                     f"{len(bilan['erreurs'])} en erreur.")
        return bilan

    def relever_tous(self) -> dict:
        return self._pour_chaque_compte(
            "Relevé", lambda uid: [sys.executable, str(RACINE / "scripts" / "boite.py"),
                                   "--utilisateur", str(uid), "--appliquer"], DELAI_RELEVE_S)

    def campagne_tous(self) -> dict:
        modes, cible = modes_campagne(), cible_campagne()
        return self._pour_chaque_compte(
            "Campagne", lambda uid: [sys.executable, str(RACINE / "scripts" / "campagne.py"),
                                     "--utilisateur", str(uid), "--modes", modes, "--cible", str(cible)], None)

    # ─── Boucle ──────────────────────────────────────────────────────────────
    def prochaine(self, maintenant: datetime, prochain_releve: datetime,
                  prochaine_camp: datetime | None) -> tuple[datetime, str]:
        """(quand, "campagne" ou "releve") : la plus proche ; la campagne passe
        d'abord à égalité (elle relève la boîte au début)."""
        if prochaine_camp is not None and prochaine_camp <= prochain_releve:
            return prochaine_camp, "campagne"
        return prochain_releve, "releve"

    def boucle(self, tours: int | None = None):
        """Tourne jusqu'à arreter() (ou `tours` traitements, pour les tests)."""
        heure = heure_campagne()
        maintenant = self.horloge()
        prochain_releve = prochaine_heure_pleine(maintenant)
        prochaine_camp = prochaine_campagne(maintenant, heure) if heure else None
        self.journal("démarré : relevé toutes les heures, l'un après l'autre ; campagne "
                     + (f"à {heure:%H:%M}, du lundi au vendredi" if heure else "désactivée (PLANIFICATEUR_CAMPAGNE vide)")
                     + ".")
        faits = 0
        while not self.arrete and (tours is None or faits < tours):
            quand, quoi = self.prochaine(maintenant, prochain_releve, prochaine_camp)
            attente = (quand - self.horloge()).total_seconds()
            if attente > 0 and self.attendre(attente):
                break
            if quoi == "campagne":
                self.campagne_tous()
                prochaine_camp = prochaine_campagne(self.horloge(), heure)
            else:
                self.relever_tous()
            faits += 1
            maintenant = self.horloge()
            # Heures manquées pendant un traitement : pas de rattrapage
            prochain_releve = prochaine_heure_pleine(maintenant)
        self.journal("arrêté.")
