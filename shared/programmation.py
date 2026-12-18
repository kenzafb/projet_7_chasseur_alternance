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
EN_COURS = ("recherche", "prete", "validee")


def fuseau() -> ZoneInfo:
    return ZoneInfo(config.FUSEAU_AFFICHAGE)


def maintenant() -> datetime:
    return datetime.now(fuseau())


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


def premier_envoi(quand: datetime, debut: datetime, fin: datetime, nombre: int, alea=random.uniform) -> datetime:
    """Heure du premier mail : au début de la plage (ou tout de suite si elle
    a commencé), plus un peu d'aléatoire."""
    depart = max(quand, debut)
    return depart + (fin - depart) / max(1, nombre) * alea(0.0, 0.3)


def envoi_suivant(quand: datetime, fin: datetime, restants: int, alea=random.uniform) -> datetime | None:
    """Après un mail : ce qui reste de la plage partagé entre les mails qui
    restent, un peu d'aléatoire ; toujours avant la fin."""
    if restants <= 0 or quand >= fin:
        return None
    return quand + (fin - quand) / restants * alea(0.7, 1.0)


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
        faits = set(self.faits)
        return [x for x in self.liste if x["id"] not in faits]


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
    return f"{n} {mot if n == 1 else (mots or mot + 's')}"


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


def _en_ligne() -> bool:
    from shared import reseau
    return reseau.en_ligne()


def _notifier(user_id: int, notif) -> None:
    from shared.notifications import notifier
    notifier(user_id, notif)


class Programmation:
    """Avance les journées d'envoi. Tout est remplaçable pour les tests :
    envoyer(user_id, mode, autorises, log) -> bilan de spontanees.envoi.main ;
    en_ligne() ; notifier(user_id, Notification) ; alea(a, b) ; journal(texte)."""

    def __init__(self, *, envoyer=_envoyer_un_mail, en_ligne=_en_ligne, notifier=_notifier,
                 alea=random.uniform, journal=print):
        self.envoyer, self.en_ligne, self.notifier = envoyer, en_ligne, notifier
        self.alea, self.journal = alea, journal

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
        """occupes : comptes dont une recherche tourne encore."""
        for uid, mode, r in actifs():
            try:
                self._avancer_mode(uid, mode, r, quand, occupes)
            except Exception as e:   # un compte en erreur n'arrête jamais les autres
                self.journal(f"Envoi programmé, compte {uid}, {mode} : {type(e).__name__} : {e}")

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
                    self._valider(j, r, quand)
            elif quand >= debut + (fin - debut) / 2 and "rappel" not in j.notifiees:
                self._notifier_une_fois(j, "rappel", "Chasseur", f"La liste de {nom_mode(mode)} attend ta validation "
                                        f"(envoi jusqu'à {heure_lisible(fin)}).", f"/{mode}#spontanees")
            return
        if j.etat == "validee":
            if quand >= fin or not j.restants:
                self._terminer(j, quand)
            elif quand >= debut and (j.prochain_le is None or quand >= j.prochain_le):
                self._envoyer(j, fin, quand)

    # ─── Étapes ──────────────────────────────────────────────────────────────
    def _preparer(self, j: Journee, r: dict, quand: datetime) -> Journee:
        n = len(pretes(j.user_id, j.mode, r["objectif"]))
        maj(j.id, etat="prete" if n else "vide", pretes=n)
        j = journee(j.user_id, j.mode, j.jour)
        if n and r["prevenir"]:
            _, fin = plage(r, j.jour)
            self._notifier_une_fois(j, "liste_prete", "Chasseur",
                                    f"{_pluriel(n, 'entreprise prête', 'entreprises prêtes')} en {nom_mode(j.mode)}, "
                                    f"à valider avant {heure_lisible(fin)}.", f"/{j.mode}#spontanees")
        return journee(j.user_id, j.mode, j.jour)

    def _valider(self, j: Journee, r: dict, quand: datetime, ids=None) -> Journee:
        tout = pretes(j.user_id, j.mode)
        if ids is not None:
            choisies = set(ids)
            liste = [x for x in tout if x["id"] in choisies]
            if not liste:
                raise ErreurUtilisateur("Aucune des entreprises cochées n'est encore prête dans ce mode.")
        else:
            liste = tout[:r["objectif"]]
        liste = [{"id": x["id"], "adresses": x["adresses"]} for x in liste[:config.PLAFOND_ENVOIS_JOUR]]
        if not liste:
            maj(j.id, etat="vide", pretes=0)
            return journee(j.user_id, j.mode, j.jour)
        debut, fin = plage(r, j.jour)
        from database.dates import maintenant_utc
        maj(j.id, etat="validee", liste=liste, faits=[], valide_le=maintenant_utc(),
            prochain_le=premier_envoi(quand, debut, fin, len(liste), self.alea))
        self.journal(f"Envoi programmé, compte {j.user_id}, {j.mode} : {len(liste)} entreprise(s), "
                     f"de {heure_lisible(max(quand, debut))} à {heure_lisible(fin)}.")
        return journee(j.user_id, j.mode, j.jour)

    def _envoyer(self, j: Journee, fin: datetime, quand: datetime):
        from shared.chiffrement import ChiffrementIndisponible
        from shared.pipelines import SPONTANEES
        from shared.verrous import Verrou, nom_pipeline
        from spontanees.envoi import EnvoiInterrompu
        if not self.en_ligne():
            return                          # connexion coupée : nouvel essai à la minute suivante
        x = j.restants[0]
        verrou = Verrou(nom_pipeline(SPONTANEES, j.user_id))
        if not verrou.prendre():
            return                          # recherche ou envoi dans l'interface : minute suivante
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
            maj(j.id, prochain_le=quand + REPRISE_APRES_COUPURE)
            return
        if arret:
            maj(j.id, note=arret)
            self._terminer(journee(j.user_id, j.mode, j.jour), quand, arret=True)
            return
        faits = j.faits + [x["id"]]
        restants = len(j.restants) - 1
        maj(j.id, faits=faits, envoyes=j.envoyes + bilan.get("envoyes", 0), echecs=j.echecs + bilan.get("echecs", 0),
            prochain_le=envoi_suivant(quand, fin, restants, self.alea))
        j = journee(j.user_id, j.mode, j.jour)
        if bilan.get("arret") == "plafond":
            maj(j.id, note=f"plafond de {config.PLAFOND_ENVOIS_JOUR} mails par jour atteint")
            self._terminer(journee(j.user_id, j.mode, j.jour), quand)
        elif not j.restants:
            self._terminer(j, quand)

    def _terminer(self, j: Journee, quand: datetime, arret: bool = False):
        maj(j.id, etat="terminee", prochain_le=None)
        reste = len(pretes(j.user_id, j.mode))
        if arret:
            texte = f"Envoi programmé arrêté en {nom_mode(j.mode)} : vérifie ton compte d'envoi dans Paramètres."
            url = f"/{j.mode}#parametres"
        elif j.envoyes:
            texte = (f"{_pluriel(j.envoyes, 'mail envoyé', 'mails envoyés')} aujourd'hui en {nom_mode(j.mode)}"
                     + (f" ; {reste} encore prête{'s' if reste > 1 else ''}." if reste else "."))
            url = f"/{j.mode}#candidatures"
        else:
            return
        self._notifier_une_fois(j, "envoi_termine", "Chasseur", texte, url)

    def _notifier_une_fois(self, j: Journee, type_: str, titre: str, texte: str, url: str):
        from shared.notifications import Notification
        j = journee(j.user_id, j.mode, j.jour)
        if type_ in j.notifiees:
            return
        maj(j.id, notifiees=j.notifiees + [type_])
        try:
            self.notifier(j.user_id, Notification(type_, titre, texte, url, etiquette=f"{type_}-{j.mode}"))
        except Exception as e:     # une notification ratée n'arrête jamais l'envoi
            self.journal(f"Notification {type_}, compte {j.user_id} : {type(e).__name__}")

    # ─── Interface ───────────────────────────────────────────────────────────
    def valider(self, user_id: int, mode: str, quand: datetime, ids=None) -> Journee:
        """« Valider la liste du jour » (ou la sélection cochée)."""
        r = lire(user_id, mode)
        if not r["actif"]:
            raise ErreurUtilisateur("L'envoi programmé n'est pas activé dans ce mode (Paramètres).")
        jour = jour_local(quand)
        _, fin = plage(r, jour)
        j = journee(user_id, mode, jour)
        if j is None or j.etat != "prete":
            raise ErreurUtilisateur("Aucune liste du jour n'attend de validation dans ce mode.")
        if quand >= fin:
            raise ErreurUtilisateur(f"La plage d'envoi est finie ({heure_lisible(fin)}) : la liste reste prête "
                                    "pour le prochain jour d'envoi.")
        return self._valider(j, r, quand, ids)

    def annuler(self, user_id: int, mode: str, quand: datetime) -> Journee:
        """« Ne rien envoyer aujourd'hui » : ce qui n'est pas parti reste prêt."""
        j = journee(user_id, mode, jour_local(quand))
        if j is None or j.etat not in EN_COURS:
            raise ErreurUtilisateur("Rien n'est programmé aujourd'hui dans ce mode.")
        maj(j.id, etat="annulee", prochain_le=None, note="annulé dans l'interface")
        return journee(user_id, mode, j.jour)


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
    if j and j.etat == "validee":
        out["en_cours"] = True
        out.update(total=len(j.liste), envoyes=len(j.faits), fin=heure_lisible(fin),
                   prochain=heure_lisible(j.prochain_le.astimezone(fuseau())) if j.prochain_le else "")
        out["texte"] = (f"Envoi en cours : {len(j.faits)} sur {len(j.liste)}, jusqu'à {heure_lisible(fin)}"
                        + (f" (prochain vers {out['prochain']})" if out["prochain"] and quand >= debut else "") + ".")
        return out
    if j and j.etat == "prete" and quand < fin:
        n = min(n_pretes, r["objectif"])
        if r["prevenir"]:
            out.update(a_valider=True, nombre=n, fin=heure_lisible(fin))
            out["texte"] = f"{_pluriel(n, 'mail prêt', 'mails prêts')}, à valider avant {heure_lisible(fin)}."
        else:
            out["texte"] = f"{_pluriel(n, 'mail prêt', 'mails prêts')}, envoi à partir de {heure_lisible(debut)}."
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
