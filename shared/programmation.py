"""
shared/programmation.py
=======================
Envoi programmé (D274), réglé dans Paramètres pour chaque mode
(profils.programmation) :

- **actif** : désactivé par défaut ;
- **objectif** : mails par jour (30 par défaut) ;
- **plage** (8:00 à 20:00) et **jours** d'envoi (lundi au vendredi) ;
- **prevenir** : coché (défaut), la liste attend la validation (notification
  quand elle est prête, rappel à mi-plage, rien ne part sans validation) ;
  décoché, l'envoi démarre seul au début de la plage, notification à la fin ;
- **seuil_offres** : offres signalées par une notification (9 très bonnes,
  5 correctes ou mieux).

Déroulé d'un jour d'envoi J (heure de FUSEAU_AFFICHAGE), tenu par le
planificateur (shared/planificateur.py) dans une ligne de journees_envoi :

1. **recherche** : à 00:00 le jour J (la nuit qui précède), campagne en
   préparation seule (offres, puis entreprises et adresses) jusqu'à
   l'objectif, ou jusqu'au début de la plage et à 7:00 au plus tard (D277) :
   la liste est alors proposée en l'état ;
2. **prete** : la recherche est finie, des entreprises sont prêtes
   (**vide** sinon) ;
3. **validee** : liste du jour figée (validation, ou début de la plage sans
   validation demandée) ; les mails partent un par un, étalés sur ce qui
   reste de la plage (intervalle calculé, un peu d'aléatoire), jamais en
   dehors, seulement quand la connexion est là ;
4. **terminee** à la fin de la plage ou de la liste ; **expiree** si la
   liste n'a pas été validée à temps ; **annulee** par la personne. Ce qui
   n'est pas parti reste prêt pour le jour d'envoi suivant.

« Envoyer la sélection » dans l'interface reste un envoi immédiat (D266).
"""

import random
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from shared import config
from shared.erreurs import ErreurUtilisateur

DEFAUTS = {"actif": False, "objectif": 30, "debut": "08:00", "fin": "20:00", "jours": [0, 1, 2, 3, 4],
           "prevenir": True, "seuil_offres": 9}
SEUILS = {9: "Très bonnes", 5: "Correctes ou mieux"}
NOMS_JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
PLAGE_MIN = timedelta(hours=1)
MARGE_RECHERCHE = timedelta(minutes=2)    # la recherche s'arrête juste avant le début de la plage
FIN_RECHERCHE_MAX = time(7, 0)            # et à 7 h au plus tard (D277) : la liste est proposée en l'état
REPRISE_APRES_COUPURE = timedelta(minutes=30)   # compte d'envoi injoignable : nouvel essai
ECART_MIN = timedelta(minutes=3)                # jamais deux mails du même compte plus près (D278), tous modes
HEURES_CALMES = (time(22, 0), time(7, 0))       # aucune notification automatique (D278), tous les jours
EN_COURS = ("recherche", "prete", "validee")
PAUSE_CONNEXION = "pause : pas de connexion"   # note d'une journée validée que le planificateur ne peut envoyer


def fuseau() -> ZoneInfo:
    return ZoneInfo(config.FUSEAU_AFFICHAGE)


def maintenant() -> datetime:
    return datetime.now(fuseau())


def heure_parlee(h: datetime | time) -> str:
    """« 8 h », « 13 h 10 » (écran d'envoi et notifications, D278)."""
    if isinstance(h, datetime):
        h = h.astimezone(fuseau())
    return f"{h.hour} h" if h.minute == 0 else f"{h.hour} h {h.minute:02d}"


def heure_lisible(h: datetime | time) -> str:
    """8:00, 20:30 (comme on l'écrit)."""
    return f"{h.hour}:{h.minute:02d}"


# ─── Réglages ─────────────────────────────────────────────────────────────────
def _heure(texte) -> time | None:
    try:
        h = time.fromisoformat(str(texte).strip())
    except ValueError:
        return None
    return h.replace(second=0, microsecond=0)


def normaliser(valeurs, *, strict: bool = False) -> dict:
    """Réglages complets et bornés (défauts pour le reste). strict
    (formulaire) : ErreurUtilisateur sur une plage ou des jours impossibles
    au lieu de garder les défauts."""
    v = dict(DEFAUTS, jours=list(DEFAUTS["jours"]))
    if not isinstance(valeurs, dict):
        return v
    for cle in ("actif", "prevenir"):
        if isinstance(valeurs.get(cle), bool):
            v[cle] = valeurs[cle]
    if "objectif" in valeurs:
        try:
            v["objectif"] = min(max(1, int(valeurs["objectif"])), config.PLAFOND_ENVOIS_JOUR)
        except (TypeError, ValueError):
            if strict:
                raise ErreurUtilisateur("Objectif : un nombre de mails par jour.") from None
    debut, fin = _heure(valeurs.get("debut", v["debut"])), _heure(valeurs.get("fin", v["fin"]))
    if debut and fin and datetime.combine(date.min, fin) - datetime.combine(date.min, debut) >= PLAGE_MIN:
        v["debut"], v["fin"] = debut.strftime("%H:%M"), fin.strftime("%H:%M")
    elif strict:
        raise ErreurUtilisateur("Plage d'envoi : le début avant la fin, le même jour, une heure au moins.")
    if isinstance(valeurs.get("jours"), list):
        jours = sorted({j for j in valeurs["jours"] if isinstance(j, int) and 0 <= j <= 6})
        if jours or not strict:
            v["jours"] = jours
        if strict and not jours:
            raise ErreurUtilisateur("Jours d'envoi : coche au moins un jour.")
    try:
        seuil = int(valeurs.get("seuil_offres", v["seuil_offres"]))
    except (TypeError, ValueError):
        seuil = v["seuil_offres"]
    if seuil in SEUILS:
        v["seuil_offres"] = seuil
    elif strict:
        raise ErreurUtilisateur("Offres à signaler : très bonnes ou correctes.")
    return v


def lire(user_id: int, mode: str) -> dict:
    from database.connexion import SessionLocal
    from database.models import Profil
    with SessionLocal() as db:
        p = db.query(Profil.programmation).filter_by(user_id=user_id, mode=mode).first()
    return normaliser(p[0] if p else {})


def enregistrer(user_id: int, mode: str, valeurs: dict) -> dict:
    """Fusionne avec les réglages déjà enregistrés ; ErreurUtilisateur si
    le résultat est impossible. Crée le profil du mode s'il manque."""
    from database.connexion import SessionLocal
    from database.models import Profil
    with SessionLocal() as db:
        p = db.query(Profil).filter_by(user_id=user_id, mode=mode).first()
        if p is None:
            p = Profil(user_id=user_id, mode=mode)
            db.add(p)
        nouveaux = normaliser({**normaliser(p.programmation or {}), **(valeurs or {})}, strict=True)
        p.programmation = nouveaux
        db.commit()
    return nouveaux


def actifs() -> list[tuple[int, str, dict]]:
    """(user_id, mode, réglages) de chaque mode où l'envoi programmé est activé."""
    from database.connexion import SessionLocal
    from database.models import Profil
    with SessionLocal() as db:
        lignes = db.query(Profil.user_id, Profil.mode, Profil.programmation).order_by(Profil.user_id, Profil.id).all()
    return [(uid, mode, r) for uid, mode, brut in lignes if (r := normaliser(brut or {}))["actif"]]


# ─── Calendrier ───────────────────────────────────────────────────────────────
def jour_local(quand: datetime) -> date:
    return quand.astimezone(fuseau()).date()


def jour_d_envoi(r: dict, jour: date) -> bool:
    return jour.weekday() in r["jours"]


def minuit(jour: date) -> datetime:
    return datetime.combine(jour, time(0, 0), tzinfo=fuseau())


def plage(r: dict, jour: date) -> tuple[datetime, datetime]:
    return (datetime.combine(jour, _heure(r["debut"]), tzinfo=fuseau()),
            datetime.combine(jour, _heure(r["fin"]), tzinfo=fuseau()))


def prochaine_recherche(r: dict, quand: datetime) -> datetime | None:
    """Minuit du prochain jour d'envoi, strictement après `quand`."""
    jour = jour_local(quand)
    for k in range(8):
        d = jour + timedelta(days=k)
        if jour_d_envoi(r, d) and minuit(d) > quand:
            return minuit(d)
    return None


def prochain_jour_d_envoi(r: dict, jour: date) -> date | None:
    """Premier jour d'envoi du mode après `jour`."""
    for k in range(1, 8):
        d = jour + timedelta(days=k)
        if jour_d_envoi(r, d):
            return d
    return None


def jour_parle(d: date, jour: date) -> str:
    """« demain », sinon le nom du jour (« lundi »)."""
    return "demain" if d == jour + timedelta(days=1) else NOMS_JOURS[d.weekday()]


def nuit_en_lettres(debut: datetime, quand: datetime) -> str:
    """« cette nuit à minuit », sinon « dans la nuit de dimanche à lundi »."""
    jour = debut.astimezone(fuseau()).date()
    if jour == jour_local(quand) + timedelta(days=1):
        return "cette nuit à minuit"
    veille = jour - timedelta(days=1)
    return f"dans la nuit de {NOMS_JOURS[veille.weekday()]} à {NOMS_JOURS[jour.weekday()]}"


def fin_recherche(r: dict, jour: date) -> datetime:
    """Fin de la recherche de la nuit d'un mode : juste avant le début de la
    plage, à FIN_RECHERCHE_MAX au plus tard (D277)."""
    debut, _ = plage(r, jour)
    return min(debut - MARGE_RECHERCHE, datetime.combine(jour, FIN_RECHERCHE_MAX, tzinfo=fuseau()))


def calme(quand: datetime) -> bool:
    """Heures calmes, de 22:00 à 7:00 (heure de Paris), week-end compris,
    sans lien avec la plage d'envoi (D278)."""
    h = quand.astimezone(fuseau()).time()
    return h >= HEURES_CALMES[0] or h < HEURES_CALMES[1]


def ecart_commun(restants: list[tuple[int, datetime]], quand: datetime) -> timedelta:
    """Écart moyen entre deux mails d'un compte (D278) : chaque mode doit
    finir dans sa plage, leurs cadences s'additionnent ; restants :
    [(mails qui restent, fin de la plage)]. ECART_MIN au moins."""
    cadence = sum(n / max(60.0, (fin - quand).total_seconds()) for n, fin in restants if n > 0)
    if cadence <= 0:
        return ECART_MIN
    return max(ECART_MIN, timedelta(seconds=1 / cadence))


# ─── Journées d'envoi ─────────────────────────────────────────────────────────
@dataclass
class Journee:
    id: int
    user_id: int
    mode: str
    jour: date
    etat: str
    liste: list = field(default_factory=list)
    faits: list = field(default_factory=list)
    pretes: int = 0
    envoyes: int = 0
    echecs: int = 0
    prochain_le: datetime | None = None
    notifiees: list = field(default_factory=list)
    note: str = ""

    @property
    def restants(self) -> list[dict]:
        """Mails validés pas encore traités (un mail à revalider n'en est pas un)."""
        faits = set(self.faits)
        return [x for x in self.liste if x["id"] not in faits and x.get("valide", True)]


def _vers_journee(j) -> Journee:
    prochain = j.prochain_le
    if prochain is not None and prochain.tzinfo is None:      # SQLite rend des dates naïves (UTC)
        prochain = prochain.replace(tzinfo=UTC)
    return Journee(j.id, j.user_id, j.mode, j.jour, j.etat, list(j.liste or []), list(j.faits or []), j.pretes,
                   j.envoyes, j.echecs, prochain, list(j.notifiees or []), j.note or "")


def journee(user_id: int, mode: str, jour: date) -> Journee | None:
    from database.connexion import SessionLocal
    from database.models import JourneeEnvoi
    with SessionLocal() as db:
        j = db.query(JourneeEnvoi).filter_by(user_id=user_id, mode=mode, jour=jour).first()
        return _vers_journee(j) if j else None


def journees_du_jour(user_id: int, jour: date) -> list[Journee]:
    from database.connexion import SessionLocal
    from database.models import JourneeEnvoi
    with SessionLocal() as db:
        return [_vers_journee(j) for j in db.query(JourneeEnvoi).filter_by(user_id=user_id, jour=jour)
                .order_by(JourneeEnvoi.id)]


def _priorite(j: "Journee", fin: datetime, quand: datetime) -> float:
    """Mails « dus » du mode depuis son dernier envoi (D278) : temps écoulé
    fois sa cadence (mails qui restent / temps qui reste). Jamais envoyé
    aujourd'hui : en premier, le plus chargé d'abord."""
    cadence = len(j.restants) / max(60.0, (fin - quand).total_seconds())
    heures = [datetime.fromisoformat(x["le"]) for x in j.liste if x.get("le")]
    if not heures:
        return 1e9 + cadence
    return (quand - max(heures)).total_seconds() * cadence


def _mode_essai(user_id: int) -> bool:
    from database.compte_envoi_db import lire_compte
    c = lire_compte(user_id)
    return bool(c and c.get("mode_test"))


def valide_pour(x: dict, essai: bool) -> bool:
    """Un mail validé compte-t-il pour un envoi dans ce mode (D278) ? Validé
    en essai : jamais pour un envoi réel. Une liste d'avant D278 ne dit pas
    dans quel mode elle a été validée : comptée comme validée en essai."""
    return x.get("valide", True) and (essai or not x.get("essai", True))


def reportes(user_id: int, mode: str, jour: date, essai: bool, maximum: int) -> list[dict]:
    """Mails validés de la dernière journée terminée du mode, pas partis,
    encore prêts avec la même adresse et valables dans ce mode d'envoi : ils
    passent en tête du jour d'envoi suivant, sans nouvelle validation (D278)."""
    from database.connexion import SessionLocal
    from database.models import JourneeEnvoi
    with SessionLocal() as db:
        j = (db.query(JourneeEnvoi).filter(JourneeEnvoi.user_id == user_id, JourneeEnvoi.mode == mode,
                                           JourneeEnvoi.jour < jour).order_by(JourneeEnvoi.jour.desc()).first())
        j = _vers_journee(j) if j else None
    if j is None or j.etat != "terminee":
        return []
    prets = {p["id"]: p for p in pretes(user_id, mode)}
    out = []
    for x in j.restants:
        p = prets.get(x["id"])
        if p and set(x["adresses"]) <= set(p["adresses"]) and valide_pour(x, essai):
            out.append({"id": x["id"], "adresses": x["adresses"], "valide": True, "essai": x.get("essai", True),
                        "reporte": True})
    return out[:maximum]


def dernier_envoi(user_id: int, jour: date) -> datetime | None:
    """Heure du dernier mail parti (ou tenté) du compte ce jour-là, tous modes."""
    heures = [datetime.fromisoformat(x["le"]) for j in journees_du_jour(user_id, jour) for x in j.liste if x.get("le")]
    return max(heures) if heures else None


def ouvrir(user_id: int, mode: str, jour: date, etat: str = "recherche") -> Journee:
    """La journée du mode, créée si elle n'existe pas encore."""
    from sqlalchemy.exc import IntegrityError

    from database.connexion import SessionLocal
    from database.models import JourneeEnvoi
    with SessionLocal() as db:
        if not db.query(JourneeEnvoi.id).filter_by(user_id=user_id, mode=mode, jour=jour).first():
            db.add(JourneeEnvoi(user_id=user_id, mode=mode, jour=jour, etat=etat))
            try:
                db.commit()
            except IntegrityError:     # créée entre-temps (interface et planificateur)
                db.rollback()
    return journee(user_id, mode, jour)


def maj(jid: int, **champs) -> None:
    """Change des champs de la journée. Les dates sont ramenées en UTC : SQLite
    garde l'heure sans le fuseau, et la relit comme de l'UTC."""
    from database.connexion import SessionLocal
    from database.models import JourneeEnvoi
    with SessionLocal() as db:
        j = db.get(JourneeEnvoi, jid)
        for cle, valeur in champs.items():
            if isinstance(valeur, datetime) and valeur.tzinfo is not None:
                valeur = valeur.astimezone(UTC)
            setattr(j, cle, valeur)
        db.commit()


# ─── Ce qui est prêt ──────────────────────────────────────────────────────────
def pretes(user_id: int, mode: str, maximum: int | None = None) -> list[dict]:
    from spontanees import envoi
    return envoi.pretes(user_id, mode, maximum)


def nom_mode(mode: str) -> str:
    return mode


def _pluriel(n: int, mot: str, mots: str | None = None) -> str:
    return f"{n} {mot if n <= 1 else (mots or mot + 's')}"


# ─── Moteur ───────────────────────────────────────────────────────────────────
@dataclass
class Recherche:
    """Recherche de la nuit d'un compte : ses modes dont c'est un jour d'envoi."""
    user_id: int
    cibles: list           # [(mode, objectif)]
    fin: datetime          # fin_recherche la plus tôt des modes (7:00 au plus tard)

    @property
    def modes(self) -> list[str]:
        return [m for m, _ in self.cibles]


def _envoyer_un_mail(user_id: int, mode: str, autorises: dict, log) -> dict:
    from spontanees import envoi
    return envoi.main(user_id, limite=1, mode=mode, autorises=autorises, pause=(0, 0), log_fn=log)


RELANCES_PAR_JOUR = 10        # relances programmées par compte et par jour, tous modes (D280)


def _relancer(user_id: int, relance_id: int) -> str:
    from boite import relances
    return relances.envoyer_programmee(user_id, relance_id)


def relances_pretes(user_id: int, mode: str) -> list[dict]:
    """Relances proposées du mode, à valider avec la liste du jour (D280)."""
    from boite import relances
    return relances.a_programmer(user_id, mode)


def _en_ligne() -> bool:
    from shared import reseau
    return reseau.en_ligne()


def _notifier(user_id: int, notif) -> None:
    from shared.notifications import notifier
    notifier(user_id, notif)


class Programmation:
    """Avance les journées d'envoi. Tout est remplaçable pour les tests :
    envoyer(user_id, mode, autorises, log) -> bilan de spontanees.envoi.main ;
    relancer(user_id, relance_id) -> issue (boite.relances.envoyer_programmee) ;
    relances(user_id, mode) -> relances à valider (relances_pretes) ; en_ligne() ; notifier(user_id, Notification) ; alea(a, b) ; journal(texte) ;
    essai(user_id) : le compte d'envoi est-il en mode essai."""

    def __init__(self, *, envoyer=_envoyer_un_mail, en_ligne=_en_ligne, notifier=_notifier,
                 alea=random.uniform, journal=print, essai=_mode_essai, relancer=_relancer, relances=None):
        self.envoyer, self.en_ligne, self.notifier = envoyer, en_ligne, notifier
        self.relancer = relancer
        self.relances = relances or (lambda user_id, mode: relances_pretes(user_id, mode))
        self.alea, self.journal, self.essai = alea, journal, essai

    # ─── Recherche de la nuit ────────────────────────────────────────────────
    def recherches_dues(self, quand: datetime) -> list[Recherche]:
        """Comptes dont la recherche du jour doit commencer : jour d'envoi, entre
        minuit et le début de la plage, journée pas encore ouverte."""
        jour = jour_local(quand)
        par_compte: dict[int, Recherche] = {}
        for uid, mode, r in actifs():
            if not jour_d_envoi(r, jour):
                continue
            fin = fin_recherche(r, jour)
            if not (minuit(jour) <= quand < fin) or journee(uid, mode, jour):
                continue
            rech = par_compte.setdefault(uid, Recherche(uid, [], fin))
            rech.cibles.append((mode, r["objectif"]))
            rech.fin = min(rech.fin, fin)
        return list(par_compte.values())

    def ouvrir_recherche(self, rech: Recherche, quand: datetime):
        for mode in rech.modes:
            ouvrir(rech.user_id, mode, jour_local(quand), "recherche")

    def apres_recherche(self, user_id: int, quand: datetime):
        """Recherche finie (ou arrêtée) : chaque journée du compte en recherche
        passe à « prête » (ou « vide »)."""
        reglages = {mode: r for uid, mode, r in actifs() if uid == user_id}
        jour = jour_local(quand)
        for mode, r in reglages.items():
            j = journee(user_id, mode, jour)
            if j and j.etat == "recherche":
                self._preparer(j, r, quand)

    # ─── Un tour (chaque minute) ─────────────────────────────────────────────
    def avancer(self, quand: datetime, occupes: frozenset = frozenset()):
        """occupes : comptes dont une recherche tourne encore. Les journées
        avancent mode par mode ; les mails partent par compte, un seul rythme
        pour tous ses modes (D278)."""
        comptes: dict[int, list] = {}
        for uid, mode, r in actifs():
            comptes.setdefault(uid, []).append((mode, r))
            try:
                self._avancer_mode(uid, mode, r, quand, occupes)
            except Exception as e:   # un compte en erreur n'arrête jamais les autres
                self.journal(f"Envoi programmé, compte {uid}, {mode} : {type(e).__name__} : {e}")
        for uid, modes in comptes.items():
            try:
                self._envoyer_compte(uid, modes, quand)
                self.fin_de_journee(uid, quand)
            except Exception as e:
                self.journal(f"Envoi programmé, compte {uid} : {type(e).__name__} : {e}")

    def _en_cours_d_envoi(self, uid: int, modes, quand: datetime) -> list[tuple[Journee, datetime]]:
        """Journées validées du compte, dans leur plage, avec des mails qui restent."""
        jour, out = jour_local(quand), []
        for mode, r in modes:
            if not jour_d_envoi(r, jour):
                continue
            debut, fin = plage(r, jour)
            j = journee(uid, mode, jour)
            if j and j.etat == "validee" and j.restants and debut <= quand < fin:
                out.append((j, fin))
        return out

    def _envoyer_compte(self, uid: int, modes, quand: datetime):
        """Un mail au plus par tour et par compte (D278) : quand l'heure
        commune est venue, le mode qui a le plus attendu au regard de sa
        cadence (_priorite : les modes alternent, chacun en proportion de ses
        mails qui restent sur son temps qui reste) ; puis l'heure suivante, recalculée sur ce qui reste
        de chaque plage. Après une coupure ou une veille, un mail au retour,
        puis le rythme recalculé : jamais de rafale de rattrapage."""
        actives = self._en_cours_d_envoi(uid, modes, quand)
        if not actives:
            return
        prochains = [j.prochain_le for j, _ in actives]
        if any(p is None for p in prochains):          # liste validée à l'instant : place dans le rythme
            prochain = self._prochain(uid, actives, quand, premier=True)
            for j, _ in actives:
                maj(j.id, prochain_le=prochain)
        else:
            prochain = min(prochains)
        if quand < prochain:
            return
        j, fin = max(actives, key=lambda x: _priorite(x[0], x[1], quand))
        issue = self._envoyer(j, fin, quand)
        if issue == "hors_ligne":               # écran d'envoi : « en pause » (D278)
            for x, _ in actives:
                if x.note != PAUSE_CONNEXION:
                    maj(x.id, note=PAUSE_CONNEXION)
            return
        for x, _ in self._en_cours_d_envoi(uid, modes, quand):
            if x.note == PAUSE_CONNEXION:
                maj(x.id, note="")
        if issue == "attendre":
            return
        if issue == "reprise":
            prochain = quand + REPRISE_APRES_COUPURE
        else:
            actives = self._en_cours_d_envoi(uid, modes, quand)
            prochain = self._prochain(uid, actives, quand) if actives else None
        for x, _ in self._en_cours_d_envoi(uid, modes, quand):
            maj(x.id, prochain_le=prochain)

    def _prochain(self, uid: int, actives, quand: datetime, premier: bool = False) -> datetime:
        """Heure du prochain mail du compte : écart commun, un peu d'aléatoire ;
        à la validation, depuis le dernier mail du compte s'il y en a un."""
        ecart = ecart_commun([(len(j.restants), fin) for j, fin in actives], quand)
        if premier:
            dernier = dernier_envoi(uid, jour_local(quand))
            if dernier is None:
                return quand + ecart * self.alea(0.0, 0.3)
            return max(quand, dernier + ecart * self.alea(0.7, 1.0))
        return quand + max(ECART_MIN, ecart * self.alea(0.7, 1.0))

    def _avancer_mode(self, uid: int, mode: str, r: dict, quand: datetime, occupes):
        jour = jour_local(quand)
        if not jour_d_envoi(r, jour):
            return
        debut, fin = plage(r, jour)
        j = journee(uid, mode, jour)
        if j is None:
            if not (debut <= quand < fin):
                return                    # avant la plage : la recherche s'en charge
            j = ouvrir(uid, mode, jour, "recherche")   # planificateur arrêté cette nuit : ce qui est prêt
        if j.etat == "recherche":
            if uid in occupes:
                return
            j = self._preparer(j, r, quand)
        if j.etat == "prete":
            if quand >= fin:
                maj(j.id, etat="expiree", note="liste non validée avant la fin de la plage")
            elif not r["prevenir"]:
                if quand >= debut:
                    maj(j.id, notifiees=j.notifiees + ["auto"])
                    self._valider(journee(uid, mode, jour), r, quand)
            elif quand >= debut + (fin - debut) / 2 and "rappel" not in j.notifiees:
                self._notifier_une_fois(j, "rappel", "Liste en attente" + self._essai_titre(uid),
                                        f"La liste de {nom_mode(mode)} attend ta validation "
                                        f"(envoi jusqu'à {heure_lisible(fin)}).", f"/{mode}#spontanees", quand)
            return
        if j.etat == "validee" and not r["prevenir"] and debut <= quand < fin and "auto" not in j.notifiees:
            maj(j.id, notifiees=j.notifiees + ["auto"])     # sans validation : les nouvelles suivent les reportées
            j = self._valider(journee(uid, mode, jour), r, quand)
        if j.etat == "validee" and (quand >= fin or not j.restants):
            self._terminer(j, quand)

    # ─── Étapes ──────────────────────────────────────────────────────────────
    def _preparer(self, j: Journee, r: dict, quand: datetime) -> Journee:
        """Recherche finie : les mails validés restés d'un jour d'envoi passé
        partent en tête sans nouvelle validation (journée « validée ») ; les
        nouvelles entreprises attendent la validation (ou l'envoi automatique)."""
        essai = self.essai(j.user_id)
        rep = reportes(j.user_id, j.mode, j.jour, essai, r["objectif"])
        nouvelles = self._nouvelles(j.user_id, j.mode, [x["id"] for x in rep], r["objectif"] - len(rep))
        relances = self.relances_a_valider(j, j.user_id, j.mode) if r["prevenir"] else []    # à cocher : jamais d'office
        n = len(rep) + len(nouvelles) + len(relances)
        debut, fin = plage(r, j.jour)
        if rep:
            from database.dates import maintenant_utc
            maj(j.id, etat="validee", liste=rep, faits=[], valide_le=maintenant_utc(), prochain_le=None, pretes=n)
            self.journal(f"Envoi programmé, compte {j.user_id}, {j.mode} : {len(rep)} mail(s) validé(s) reporté(s) "
                         f"d'un jour d'envoi passé, en tête.")
        else:
            maj(j.id, etat="prete" if n else "vide", pretes=n)
        j = journee(j.user_id, j.mode, j.jour)
        if (nouvelles or relances) and r["prevenir"]:
            deja = (f"{_pluriel(len(rep), 'mail déjà validé partira', 'mails déjà validés partiront')} à partir de "
                    f"{heure_lisible(debut)} ; " if rep else "")
            quoi = " et ".join(x for x in (_pluriel(len(nouvelles), 'entreprise prête', 'entreprises prêtes')
                                            if nouvelles else "", _pluriel(len(relances), 'relance', 'relances')
                                            if relances else "") if x)
            self._notifier_une_fois(j, "liste_prete", "Liste à valider" + self._essai_titre(j.user_id),
                                    deja + f"{quoi} en {nom_mode(j.mode)}, à valider avant {heure_lisible(fin)}.",
                                    f"/{j.mode}#spontanees", quand)
        return journee(j.user_id, j.mode, j.jour)

    @staticmethod
    def _nouvelles(user_id: int, mode: str, exclues, maximum: int) -> list[dict]:
        """Entreprises prêtes pas encore dans la liste validée du jour."""
        if maximum <= 0:
            return []
        exclues = set(exclues)
        return [x for x in pretes(user_id, mode) if x["id"] not in exclues][:maximum]

    def a_valider(self, j: Journee, r: dict) -> list[dict]:
        """Ce qui attend la validation dans la journée (interface, D278)."""
        validees = [x for x in j.liste if x.get("valide", True) and not x.get("relance")]
        return self._nouvelles(j.user_id, j.mode, [x["id"] for x in validees], r["objectif"] - len(validees))

    def relances_a_valider(self, j: Journee | None, user_id: int, mode: str) -> list[dict]:
        """Relances pas encore dans la liste du jour (bloc à part, D280),
        dans l'ordre de relances_pretes (D283 : étude d'abord, puis les plus
        anciennes), autant qu'il reste de place aujourd'hui (10 par jour au
        plus, tous modes) ; aucune n'est cochée d'avance."""
        deja = {x["id"] for x in j.liste if x.get("valide", True)} if j else set()
        jour = j.jour if j else date.today()
        place = max(0, RELANCES_PAR_JOUR - self.relances_du_jour(user_id, jour))
        return [x for x in self.relances(user_id, mode) if x["id"] not in deja][:place]

    def relances_du_jour(self, user_id: int, jour: date) -> int:
        """Relances déjà validées ce jour-là, tous modes du compte."""
        return sum(1 for autre in journees_du_jour(user_id, jour) for x in autre.liste
                   if x.get("relance") and x.get("valide", True))

    def _valider(self, j: Journee, r: dict, quand: datetime, ids=None, relances=None) -> Journee:
        """Valide les nouvelles entreprises (ou la sélection cochée) ; les mails
        déjà validés restent, en tête. Chaque mail note le mode d'envoi de sa
        validation : validé en essai, il ne partira jamais en réel (D278)."""
        essai = self.essai(j.user_id)
        gardes = [x for x in j.liste if x.get("valide", True)]
        tout = self._nouvelles(j.user_id, j.mode, [x["id"] for x in gardes], 10_000)
        # Relances (D280) : seulement celles cochées (jamais d'office), RELANCES_PAR_JOUR au plus,
        # dans un bloc à part, comptées dans le plafond
        cochees = set(relances or ())
        place = RELANCES_PAR_JOUR - self.relances_du_jour(j.user_id, j.jour)
        relances = [x for x in self.relances_a_valider(j, j.user_id, j.mode) if x["relance"] in cochees]
        if cochees and not relances and len(cochees) <= place:
            raise ErreurUtilisateur("Aucune des relances cochées n'est encore à envoyer dans ce mode.")
        if len(cochees) > place:
            raise ErreurUtilisateur(f"{RELANCES_PAR_JOUR} relances par jour au plus : il en reste {max(place, 0)} "
                                    "à cocher aujourd'hui.")
        if ids is not None:
            choisies = set(ids)
            nouvelles = [x for x in tout if x["id"] in choisies]
            if not nouvelles:
                raise ErreurUtilisateur("Aucune des entreprises cochées n'est encore prête dans ce mode.")
        else:
            nouvelles = tout[:max(0, r["objectif"] - len([x for x in gardes if not x.get("relance")]))]
        if not nouvelles and not relances and j.etat == "validee":
            return j                        # rien de nouveau : la liste et son rythme restent
        liste = gardes + [{"id": x["id"], "relance": x["relance"], "entreprise_id": x["entreprise_id"],
                           "adresses": x["adresses"], "valide": True, "essai": essai} for x in relances]
        liste += [{"id": x["id"], "adresses": x["adresses"], "valide": True, "essai": essai} for x in nouvelles]
        liste = liste[:config.PLAFOND_ENVOIS_JOUR]
        if not [x for x in liste if x["id"] not in set(j.faits)]:
            if j.etat != "validee":
                maj(j.id, etat="vide", pretes=0)
            return journee(j.user_id, j.mode, j.jour)
        debut, fin = plage(r, j.jour)
        from database.dates import maintenant_utc
        # Heure du premier mail : au tour suivant, dans le rythme commun du compte (D278)
        maj(j.id, etat="validee", liste=liste, valide_le=maintenant_utc(), prochain_le=None)
        self.journal(f"Envoi programmé, compte {j.user_id}, {j.mode} : {len(nouvelles)} entreprise(s)"
                     f"{f' et {len(relances)} relance(s)' if relances else ''} validée(s)"
                     f"{' en mode essai' if essai else ''}, {len(liste) - len(j.faits)} à envoyer de "
                     f"{heure_lisible(max(quand, debut))} à {heure_lisible(fin)}.")
        return journee(j.user_id, j.mode, j.jour)

    def _envoyer(self, j: Journee, fin: datetime, quand: datetime) -> str:
        """Le premier mail qui reste de la journée. Issue : "attendre" (pas de
        connexion, interface occupée : minute suivante), "reprise" (compte
        injoignable : 30 min), "fin" (journée terminée), "fait"."""
        from shared.chiffrement import ChiffrementIndisponible
        from shared.pipelines import SPONTANEES
        from shared.verrous import Verrou, nom_pipeline
        from spontanees.envoi import EnvoiInterrompu
        if not self.en_ligne():
            return "hors_ligne"             # connexion coupée : nouvel essai à la minute suivante
        x = j.restants[0]
        if controle := self._controle(j, x, quand):
            return controle
        if x.get("relance"):
            return self._envoyer_relance(j, x, quand)
        verrou = Verrou(nom_pipeline(SPONTANEES, j.user_id))
        if not verrou.prendre():
            return "attendre"               # recherche ou envoi dans l'interface : minute suivante
        bilan, arret, reprise = {"envoyes": 0, "echecs": 0}, "", False
        try:
            bilan = self.envoyer(j.user_id, j.mode, {x["id"]: x["adresses"]},
                                 lambda t: self.journal(f"[{j.mode}] {t}"))
        except EnvoiInterrompu as e:        # compte d'envoi injoignable ou refusé : on réessaiera
            reprise = True
            self.journal(f"Envoi programmé, compte {j.user_id}, {j.mode} : {e} ; nouvel essai dans 30 min.")
        except (ErreurUtilisateur, ChiffrementIndisponible) as e:
            arret = str(e)
        except Exception as e:              # cette entreprise est passée, les autres partiront
            self.journal(f"Envoi programmé, compte {j.user_id}, {j.mode} : {type(e).__name__} : {e}")
            bilan = {"envoyes": 0, "echecs": 1}
        finally:
            verrou.liberer()
        if reprise:
            return "reprise"
        if arret:
            maj(j.id, note=arret)
            self._terminer(journee(j.user_id, j.mode, j.jour), quand, arret=True)
            return "fin"
        if bilan.get("arret") == "plafond":
            return self._plafond(j, quand)
        issue = ("envoye" if bilan.get("envoyes") else "incertain" if bilan.get("incertains")
                 else "echec" if bilan.get("echecs") else "ecarte")
        trace = {"issue": issue, "le": quand.astimezone(UTC).isoformat()}
        if issue == "incertain" and bilan.get("incertains_ids"):
            trace["message_id"] = bilan["incertains_ids"][0]       # cherché dans « Envoyés » (D279)
        liste = [{**y, **trace} if y["id"] == x["id"] else y for y in j.liste]
        maj(j.id, liste=liste, faits=j.faits + [x["id"]], envoyes=j.envoyes + bilan.get("envoyes", 0),
            echecs=j.echecs + bilan.get("echecs", 0))
        j = journee(j.user_id, j.mode, j.jour)
        if not j.restants:
            self._terminer(j, quand)
        return "fait"

    def _plafond(self, j: Journee, quand: datetime) -> str:
        maj(j.id, note=f"plafond de {config.PLAFOND_ENVOIS_JOUR} mails par jour atteint")
        for autre in journees_du_jour(j.user_id, j.jour):      # le plafond est celui du compte
            if autre.etat == "validee":
                maj(autre.id, note=f"plafond de {config.PLAFOND_ENVOIS_JOUR} mails par jour atteint")
                self._terminer(journee(autre.user_id, autre.mode, autre.jour), quand)
        return "fin"

    def _envoyer_relance(self, j: Journee, x: dict, quand: datetime) -> str:
        """Une relance validée (D280), revérifiée juste avant par
        relances.envoyer (statut, réponse reçue entre-temps, adresse)."""
        from boite.relances import PlafondAtteint
        from shared import smtp
        try:
            issue = self.relancer(j.user_id, x["relance"])
        except PlafondAtteint:
            return self._plafond(j, quand)
        except smtp.ErreurSmtp as e:
            if e.passagere:
                self.journal(f"Envoi programmé, compte {j.user_id}, {j.mode} : relance : {e} ; nouvel essai dans 30 min.")
                return "reprise"
            issue = "echec"
            self.journal(f"Envoi programmé, compte {j.user_id}, {j.mode} : relance en échec : {e}")
        trace = {"issue": {"incertain": "incertaine"}.get(issue, issue), "le": quand.astimezone(UTC).isoformat()}
        liste = [{**y, **trace} if y["id"] == x["id"] else y for y in j.liste]
        maj(j.id, liste=liste, faits=j.faits + [x["id"]], envoyes=j.envoyes + (issue == "envoye"),
            echecs=j.echecs + (issue == "echec"))
        j = journee(j.user_id, j.mode, j.jour)
        if not j.restants:
            self._terminer(j, quand)
        return "fait"

    def _controle(self, j: Journee, x: dict, quand: datetime) -> str:
        """Contrôle juste avant le mail (D278) ; "" s'il peut partir. Validé
        en essai et compte passé en réel : à revalider. Entreprise contactée
        entre-temps, ou adresse qui n'est plus celle qui partirait (invalidée,
        retirée) : écartée, jamais envoyée."""
        if not valide_pour(x, self.essai(j.user_id)):
            liste = [{**y, "valide": False} if y["id"] == x["id"] else y for y in j.liste]
            maj(j.id, liste=liste)
            j = journee(j.user_id, j.mode, j.jour)
            self.journal(f"Envoi programmé, compte {j.user_id}, {j.mode} : validé en mode essai, le compte est passé "
                         "en envoi réel : à valider de nouveau.")
            if not j.restants:
                maj(j.id, etat="prete", prochain_le=None)
                r = lire(j.user_id, j.mode)
                _, fin = plage(r, j.jour)
                self._notifier_une_fois(j, "revalider", "Liste à valider de nouveau",
                                        f"La liste de {nom_mode(j.mode)} avait été validée en mode essai : à valider "
                                        f"de nouveau pour l'envoi réel, avant {heure_lisible(fin)}.",
                                        f"/{j.mode}#spontanees", quand)
            return "attendre"
        if x.get("relance"):
            return ""                       # revérifiée par relances.envoyer, juste avant le mail
        p = next((p for p in pretes(j.user_id, j.mode) if p["id"] == x["id"]), None)
        if p is None or not set(x["adresses"]) <= set(p["adresses"]):
            raison = "déjà contactée entre-temps" if p is None else "adresse qui n'est plus valable"
            liste = [{**y, "issue": "ecarte", "raison": raison} if y["id"] == x["id"] else y for y in j.liste]
            maj(j.id, liste=liste, faits=j.faits + [x["id"]])
            self.journal(f"Envoi programmé, compte {j.user_id}, {j.mode} : entreprise {x['id']} écartée juste avant "
                         f"l'envoi ({raison}).")
            j = journee(j.user_id, j.mode, j.jour)
            if not j.restants:
                self._terminer(j, quand)
            return "attendre"
        return ""

    def _terminer(self, j: Journee, quand: datetime, arret: bool = False):
        """Journée finie. Arrêt sur le compte d'envoi : notifiée tout de suite,
        par mode. Sinon, la fin d'envoi est notifiée une fois pour tous les
        modes du compte, quand plus aucun n'envoie (fin_de_journee, D278)."""
        maj(j.id, etat="terminee", prochain_le=None, **({"note": ""} if j.note == PAUSE_CONNEXION else {}))
        if arret:
            self._notifier_une_fois(j, "envoi_termine", "Envoi programmé arrêté" + self._essai_titre(j.user_id),
                                    f"{nom_mode(j.mode).capitalize()} : vérifie ton compte d'envoi dans Paramètres.",
                                    f"/{j.mode}#parametres", quand)
            maj(j.id, notifiees=journee(j.user_id, j.mode, j.jour).notifiees + ["fin_journee"])

    def _essai_titre(self, user_id: int) -> str:
        return " (essai)" if self.essai(user_id) else ""

    def bilan_du_jour(self, user_id: int, jour: date, quand: datetime) -> tuple[str, str, str] | None:
        """(titre, texte, url) de la fin d'envoi du compte, tous modes (D278) :
        « Stage : 17 sur 30. Job : 3 sur 30. Le reste partira lundi. » ; la
        suite dit ce que le report fera (texte_envoi, reportes). None si un
        mode envoie encore, ou si rien n'a été validé."""
        journees = [j for j in journees_du_jour(user_id, jour) if j.liste]
        if not journees or any(j.etat == "validee" for j in journees):
            return None
        journees = [j for j in journees if j.etat == "terminee" and "fin_journee" not in j.notifiees]
        if not journees:
            return None
        essai = self.essai(user_id)
        lignes, suites = [], {}
        for j in journees:
            c = _comptes(j)
            lignes.append(f"{nom_mode(j.mode).capitalize()} : {c['envoyes']} sur {c['total']}.")
            r = lire(user_id, j.mode)
            if any(valide_pour(x, essai) for x in j.restants):
                d = prochain_jour_d_envoi(r, jour) if r["actif"] else None
                suites[j.mode] = jour_parle(d, jour_local(quand)) if d else "au prochain jour d'envoi"
            elif j.restants:
                suites[j.mode] = "à valider de nouveau"
        if len(set(suites.values())) == 1 and "à valider de nouveau" not in suites.values():
            lignes.append(f"Le reste partira {next(iter(suites.values()))}.")
        else:
            for mode, quand_txt in suites.items():
                lignes.append(f"Le reste du {nom_mode(mode)} " + ("est à valider de nouveau (validé en mode essai)."
                              if quand_txt == "à valider de nouveau" else f"partira {quand_txt}."))
        url = f"/{journees[0].mode}#spontanees"
        return "Envoi du jour terminé" + (" (essai)" if essai else ""), " ".join(lignes), url

    def fin_de_journee(self, user_id: int, quand: datetime, jour: date | None = None):
        """Une seule notification de fin d'envoi pour tous les modes du compte."""
        from shared.notifications import Notification
        jour = jour or jour_local(quand)
        if calme(quand):
            return
        b = self.bilan_du_jour(user_id, jour, quand)
        if b is None:
            return
        for j in journees_du_jour(user_id, jour):
            if j.etat == "terminee" and j.liste and "fin_journee" not in j.notifiees:
                maj(j.id, notifiees=j.notifiees + ["fin_journee"])
        try:
            self.notifier(user_id, Notification("envoi_termine", *b[:2], b[2], etiquette="envoi_termine"))
        except Exception as e:
            self.journal(f"Notification de fin d'envoi, compte {user_id} : {type(e).__name__}")

    def _notifier_une_fois(self, j: Journee, type_: str, titre: str, texte: str, url: str,
                           quand: datetime | None = None):
        """Une fois par journée et par type ; aux heures calmes rien n'est
        envoyé ni noté : la liste à valider part avec la notification
        regroupée de 7 h (lignes_du_matin), le reste n'est pas rattrapé."""
        from shared.notifications import Notification
        j = journee(j.user_id, j.mode, j.jour)
        if type_ in j.notifiees or (quand is not None and calme(quand)):
            return
        maj(j.id, notifiees=j.notifiees + [type_])
        try:
            self.notifier(j.user_id, Notification(type_, titre, texte, url, etiquette=f"{type_}-{j.mode}"))
        except Exception as e:     # une notification ratée n'arrête jamais l'envoi
            self.journal(f"Notification {type_}, compte {j.user_id} : {type(e).__name__}")

    def lignes_du_matin(self, user_id: int, quand: datetime) -> list[tuple[str, str, str]]:
        """Notification regroupée de 7 h (D278) : listes du jour qui attendent
        la validation et n'ont pas été signalées (recherche finie aux heures
        calmes). [(type, texte, url)] ; marquées signalées."""
        lignes, jour = [], jour_local(quand)
        veille = jour - timedelta(days=1)
        if b := self.bilan_du_jour(user_id, veille, quand):          # plage finie aux heures calmes
            for j in journees_du_jour(user_id, veille):
                if j.etat == "terminee" and j.liste and "fin_journee" not in j.notifiees:
                    maj(j.id, notifiees=j.notifiees + ["fin_journee"])
            lignes.append(("envoi_termine", "Hier : " + b[1], b[2]))
        for uid, mode, r in actifs():
            if uid != user_id or not r["prevenir"]:
                continue
            j = journee(uid, mode, jour)
            if j is None or j.etat not in ("prete", "validee") or "liste_prete" in j.notifiees:
                continue
            n, k = len(self.a_valider(j, r)), len(self.relances_a_valider(j, uid, mode))
            if not n and not k:
                continue
            _, fin = plage(r, jour)
            maj(j.id, notifiees=j.notifiees + ["liste_prete"])
            quoi = " et ".join(x for x in (_pluriel(n, 'entreprise', 'entreprises') if n else "",
                                            _pluriel(k, 'relance', 'relances') if k else "") if x)
            lignes.append(("liste_prete", f"{nom_mode(mode).capitalize()} : {quoi} à valider avant "
                           f"{heure_lisible(fin)}.", f"/{mode}#spontanees"))
        return lignes

    # ─── Interface ───────────────────────────────────────────────────────────
    def valider(self, user_id: int, mode: str, quand: datetime, ids=None, relances=None) -> Journee:
        """« Valider la liste du jour » (ou la sélection cochée)."""
        r = lire(user_id, mode)
        if not r["actif"]:
            raise ErreurUtilisateur("L'envoi programmé n'est pas activé dans ce mode (Paramètres).")
        jour = jour_local(quand)
        _, fin = plage(r, jour)
        j = journee(user_id, mode, jour)
        if j is None or j.etat not in ("prete", "validee") or (
                j.etat == "validee" and not self.a_valider(j, r) and not self.relances_a_valider(j, user_id, mode)):
            raise ErreurUtilisateur("Aucune liste du jour n'attend de validation dans ce mode.")
        if quand >= fin:
            raise ErreurUtilisateur(f"La plage d'envoi est finie ({heure_lisible(fin)}) : la liste reste prête "
                                    "pour le prochain jour d'envoi.")
        return self._valider(j, r, quand, ids, relances)

    def annuler(self, user_id: int, mode: str, quand: datetime) -> Journee:
        """« Ne rien envoyer aujourd'hui » : ce qui n'est pas parti reste prêt."""
        j = journee(user_id, mode, jour_local(quand))
        if j is None or j.etat not in EN_COURS:
            raise ErreurUtilisateur("Rien n'est programmé aujourd'hui dans ce mode.")
        maj(j.id, etat="annulee", prochain_le=None, note="annulé dans l'interface")
        return journee(user_id, mode, j.jour)


# ─── Écran d'envoi (D278) ─────────────────────────────────────────────────────
def _comptes(j: Journee) -> dict:
    valides = [x for x in j.liste if x.get("valide", True)]
    issues = [x.get("issue") for x in valides]
    return {"total": sum(1 for i in issues if i != "ecarte"), "envoyes": issues.count("envoye"),
            "incertains": issues.count("incertain"), "ecartes": issues.count("ecarte"),
            "relances_incertaines": issues.count("incertaine")}


def texte_envoi(j: Journee, r: dict, quand: datetime, essai: bool) -> tuple[str, str]:
    """(phrase, état) de l'écran d'envoi d'une journée validée ou terminée :
    validee_en_attente, en_cours, en_pause, plage_finie (avec un reste),
    termine. Heures et jours tirés de ce que le planificateur fera : heure
    du prochain mail enregistrée, plage, prochain jour d'envoi, mails qui
    seront reportés (valide_pour)."""
    c = _comptes(j)
    n, total = c["envoyes"], c["total"]
    debut, fin = plage(r, j.jour)
    incertains = (f" {_pluriel(c['incertains'], 'mail a pu partir', 'mails ont pu partir')} pendant une coupure "
                  "(cherchés dans tes messages envoyés)." if c["incertains"] else "")
    if c["relances_incertaines"]:
        incertains += (f" {_pluriel(c['relances_incertaines'], 'relance a pu partir', 'relances ont pu partir')} "
                       "pendant une coupure : vérifie dans tes messages envoyés, elle ne sera pas renvoyée.")
    envoyes = f"{_pluriel(n, 'mail envoyé', 'mails envoyés')} sur {total}."
    if j.etat == "validee":
        if j.note == PAUSE_CONNEXION:
            return f"Envoi en pause : pas de connexion. Il reprendra tout seul. {envoyes}{incertains}", "en_pause"
        if not n and not c["incertains"]:      # rien n'est encore parti
            premier = j.prochain_le if j.prochain_le and j.prochain_le > quand else None
            debut_txt = (f"Premier envoi vers {heure_parlee(premier)}" if premier
                         else f"Premier envoi à partir de {heure_parlee(max(debut, quand))}")
            return (f"{_pluriel(total, 'mail validé', 'mails validés')}. {debut_txt}, dernier vers "
                    f"{heure_parlee(fin)}.", "validee_en_attente")
        prochain = f" Prochain vers {heure_parlee(j.prochain_le)}." if j.prochain_le and j.prochain_le < fin else ""
        return f"{envoyes}{prochain}{incertains}", "en_cours"
    # Journée terminée
    if j.note and j.note != PAUSE_CONNEXION and "plafond" not in j.note:
        return f"Envoi arrêté : {j.note} {envoyes}", "plage_finie"
    reste = [x for x in j.restants]
    if not reste:
        return (f"{_pluriel(n, 'mail envoyé', 'mails envoyés')}." if n == total
                else envoyes) + incertains, "termine"
    partiront = [x for x in reste if valide_pour(x, essai)]
    suite = ""
    if partiront:
        d = prochain_jour_d_envoi(r, j.jour) if r["actif"] else None
        quand_txt = (f"{jour_parle(d, jour_local(quand))} à partir de {heure_parlee(plage(r, d)[0])}" if d
                     else "au prochain jour d'envoi")
        autres = "L'autre partira" if len(partiront) == 1 else f"Les {len(partiront)} autres partiront"
        suite += f" {autres} {quand_txt}."
    if len(reste) > len(partiront):
        k = len(reste) - len(partiront)
        suite += (f" {_pluriel(k, 'mail validé', 'mails validés')} en mode essai : à valider de nouveau pour "
                  "l'envoi réel.")
    plafond = f" Plafond de {config.PLAFOND_ENVOIS_JOUR} mails par jour atteint." if "plafond" in (j.note or "") else ""
    return f"{envoyes}{plafond}{suite}{incertains}", "plage_finie"


# ─── Résumé (accueil, Paramètres, Spontanées) ─────────────────────────────────
def resume(user_id: int, mode: str, quand: datetime | None = None) -> dict:
    """État du mode pour l'interface : réglages, journée du jour, une phrase."""
    quand = quand or maintenant()
    r = lire(user_id, mode)
    jour = jour_local(quand)
    j = journee(user_id, mode, jour)
    n_pretes = len(pretes(user_id, mode))
    debut, fin = plage(r, jour)
    out = {"reglages": r, "seuils": [{"valeur": k, "libelle": v} for k, v in SEUILS.items()],
           "plafond": config.PLAFOND_ENVOIS_JOUR, "pretes": n_pretes, "etat": j.etat if j else None,
           "a_valider": False, "en_cours": False, "texte": ""}
    if not r["actif"]:
        out["texte"] = "Envoi programmé désactivé."
        return out
    essai = _mode_essai(user_id)
    out["mode_essai"] = essai
    prog = Programmation(essai=lambda _u: essai)
    # Relances à valider avec la liste (D280) : bloc à part, comptées dans le plafond
    relances = prog.relances_a_valider(j, user_id, mode) if j and j.etat in ("prete", "validee") else []
    out["relances"] = [{"id": x["relance"], "nom": x["nom"], "adresse": x["adresses"][0]} for x in relances]
    out["relances_max"] = max(0, RELANCES_PAR_JOUR - prog.relances_du_jour(user_id, jour))
    en_plus = f" et {_pluriel(len(relances), 'relance à cocher', 'relances à cocher')}" if relances else ""
    if j and j.etat in ("validee", "terminee"):
        texte, etat_envoi = texte_envoi(j, r, quand, essai)
        out.update(en_cours=j.etat == "validee", etat_envoi=etat_envoi, total=_comptes(j)["total"],
                   envoyes=_comptes(j)["envoyes"])
        nouvelles = prog.a_valider(j, r) if j.etat == "validee" else []
        if j.etat == "validee" and (nouvelles or relances) and r["prevenir"] and quand < fin:
            out.update(a_valider=True, nombre=len(nouvelles), fin=heure_lisible(fin))
            quoi = (_pluriel(len(nouvelles), 'nouvelle entreprise', 'nouvelles entreprises') + en_plus if nouvelles
                    else _pluriel(len(relances), 'relance à cocher', 'relances à cocher'))
            texte += f" {quoi} à valider avant {heure_parlee(fin)}."
        out["texte"] = ("Mode essai : les mails partent vers ton adresse. " if essai else "") + texte
        return out
    if j and j.etat == "prete" and quand < fin:
        n = min(n_pretes, r["objectif"])
        if r["prevenir"]:
            out.update(a_valider=True, nombre=n, fin=heure_lisible(fin))
            out["texte"] = f"{_pluriel(n, 'mail prêt', 'mails prêts')}{en_plus}, à valider avant {heure_lisible(fin)}."
        else:
            out["texte"] = f"{_pluriel(n, 'mail prêt', 'mails prêts')}{en_plus}, envoi à partir de {heure_lisible(debut)}."
        return out
    if j and j.etat == "recherche" and quand < debut:
        out["texte"] = (f"Recherche en cours jusqu'à {heure_lisible(debut)} ; "
                        f"{_pluriel(n_pretes, 'mail prêt', 'mails prêts')}.")
        return out
    prochaine = prochaine_recherche(r, quand)
    if prochaine is None:
        out["texte"] = "Aucun jour d'envoi choisi."
        return out
    out["prochaine_recherche"] = prochaine.isoformat()
    out["texte"] = (f"Prochaine recherche : {nuit_en_lettres(prochaine, quand)} ; "
                    f"{_pluriel(n_pretes, 'mail prêt', 'mails prêts')}.")
    return out
