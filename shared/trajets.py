"""
shared/trajets.py
=================
Temps de trajet en transports en commun (D256), du domicile du profil à
une offre ou à une entreprise, par le calculateur Navitia de PRIM
(Île-de-France Mobilités) : arrivée à 9 h un mardi ordinaire.

  - Jeton PRIM_API_KEY, envoyé dans l'en-tête « apikey » seulement : jamais
    dans une URL, un message ou un journal. Sans jeton : désactivé, sans
    erreur ni appel.
  - Le domicile est situé par l'API Adresse à son enregistrement (D220) ;
    ses coordonnées ne partent que vers PRIM.
  - Cache par couple départ et arrivée (table trajets, coordonnées
    arrondies à 4 décimales, environ 10 m), valable VALIDITE_JOURS. « Aucun
    trajet » (réponse no_solution) est un résultat et se met en cache ; une
    erreur, un jeton refusé ou un quota atteint jamais.
  - Quota : plafond par jour (shared.quotas, source « prim »), au plus
    APPELS_PAR_SECONDE ; un 429 arrête les appels jusqu'à minuit UTC.
  - Jamais de note : la durée est seulement affichée.
"""

import math
import time
from datetime import date, timedelta

import requests

from shared import config, quotas
from shared.journal import journaliser

SOURCE = "prim"
DELAI_S = 20
VALIDITE_JOURS = 90
APPELS_PAR_SECONDE = 4                # sous les 5 par seconde d'une clé nouvelle
HEURE_ARRIVEE = "0900"
ENTETES = {"User-Agent": "Chasseur/1.0 (outil personnel de recherche d'emploi; python-requests)"}
# Pas de « mardi ordinaire » : jours fériés, fin d'année, août (offre réduite)
_FIN_ANNEE = ((12, 20), (1, 5))


class ArretTrajets(Exception):
    """Plus d'appel possible maintenant (jeton refusé, quota atteint) ; rien n'est mis en cache."""


def actif() -> bool:
    return bool(config.prim_api_key())


def cle(lieu: dict | None) -> str:
    """« lat,lon » arrondis à 4 décimales ; "" sans coordonnées."""
    try:
        return f"{float(lieu['latitude']):.4f},{float(lieu['longitude']):.4f}"
    except (TypeError, KeyError, ValueError):
        return ""


def mardi_ordinaire(apres: date) -> date:
    """Premier mardi ouvré strictement après `apres`, hors du 20 décembre au
    5 janvier et hors août."""
    from shared.jours_ouvres import ouvre
    jour = apres + timedelta(days=1)
    while True:
        jour += timedelta(days=(1 - jour.weekday()) % 7)
        fin_annee = (jour.month, jour.day) >= _FIN_ANNEE[0] or (jour.month, jour.day) <= _FIN_ANNEE[1]
        if ouvre(jour) and not fin_annee and jour.month != 8:
            return jour
        jour += timedelta(days=1)


# ─── Lecture du cache ────────────────────────────────────────────────────────

def texte(t: dict | None) -> str:
    """« 35 min, 1 correspondance », « 12 min à pied », « pas de trajet en transports »."""
    if not t:
        return ""
    if t.get("minutes") is None:
        return "pas de trajet en transports"
    approx = "≈ " if t.get("approx") else ""
    if t.get("a_pied"):
        return f"{approx}{t['minutes']} min à pied"
    n = t.get("correspondances") or 0
    corresp = "sans correspondance" if n == 0 else f"{n} correspondance{'s' if n > 1 else ''}"
    return f"{approx}{t['minutes']} min, {corresp}"


def lire(user_id: int, depart: dict | None, arrivees: list[dict | None]) -> list[dict | None]:
    """Trajet en cache pour chaque arrivée (même ordre), None s'il n'y en a pas
    (ou plus) : {"minutes", "correspondances", "a_pied", "approx", "texte"}."""
    from database.connexion import SessionLocal
    from database.dates import maintenant_utc
    from database.models import Trajet
    d = cle(depart)
    cles = [cle(a) for a in arrivees]
    if not d or not any(cles):
        return [None] * len(arrivees)
    limite = maintenant_utc() - timedelta(days=VALIDITE_JOURS)
    with SessionLocal() as db:
        lignes = {t.arrivee: t for t in db.query(Trajet).filter(Trajet.user_id == user_id, Trajet.depart == d,
                                                                 Trajet.arrivee.in_({c for c in cles if c}))}
    out = []
    for a, c in zip(arrivees, cles, strict=True):
        t = lignes.get(c)
        if t is None or _utc(t.calcule_le) < limite:
            out.append(None)
            continue
        r = {"minutes": t.minutes, "correspondances": t.correspondances, "a_pied": t.a_pied,
             "approx": (a or {}).get("precision") not in (None, "", "exact")}
        r["texte"] = texte(r)
        out.append(r)
    return out


def _utc(instant):
    from datetime import timezone
    return instant if instant.tzinfo else instant.replace(tzinfo=timezone.utc)


def _ecrire(user_id: int, depart: str, arrivee: str, resultat: dict, jour: date):
    from database.connexion import SessionLocal
    from database.dates import maintenant_utc
    from database.models import Trajet
    with SessionLocal() as db:
        t = db.query(Trajet).filter_by(user_id=user_id, depart=depart, arrivee=arrivee).first() \
            or Trajet(user_id=user_id, depart=depart, arrivee=arrivee)
        t.minutes, t.correspondances = resultat["minutes"], resultat["correspondances"]
        t.a_pied, t.jour, t.calcule_le = resultat["a_pied"], jour, maintenant_utc()
        db.add(t)
        db.commit()


# ─── Appel du calculateur ────────────────────────────────────────────────────

def _obtenir(url: str, params: dict, entetes: dict, delai: float) -> requests.Response:
    return requests.get(url, params=params, headers=entetes, timeout=delai)


def _choisir(journeys: list[dict]) -> dict | None:
    """Le trajet « best » de Navitia, sinon le plus court."""
    valides = [j for j in journeys if isinstance(j, dict) and isinstance(j.get("duration"), (int, float))]
    if not valides:
        return None
    return next((j for j in valides if j.get("type") == "best"), None) or min(valides, key=lambda j: j["duration"])


def interroger(depart: str, arrivee: str, jour: date) -> dict | None:
    """Trajet arrivée à 9 h le `jour` : {"minutes", "correspondances",
    "a_pied"} (minutes None : aucun trajet) ; None si l'appel a échoué (rien
    à mettre en cache). ArretTrajets : jeton refusé ou quota atteint."""
    jeton = config.prim_api_key()
    if not jeton:
        raise ArretTrajets("jeton PRIM absent")
    lat_d, lon_d = depart.split(",")
    lat_a, lon_a = arrivee.split(",")
    params = {"from": f"{lon_d};{lat_d}", "to": f"{lon_a};{lat_a}",
              "datetime": f"{jour:%Y%m%d}T{HEURE_ARRIVEE}", "datetime_represents": "arrival"}
    try:
        r = _obtenir(config.prim_url(), params, {**ENTETES, "apikey": jeton}, DELAI_S)
    except requests.RequestException as e:
        journaliser(f"  ⚠️  Trajet : PRIM injoignable ({type(e).__name__}) ; rien en cache.")
        return None
    if r.status_code in (401, 403):
        raise ArretTrajets(f"jeton PRIM refusé ({r.status_code})")
    if r.status_code == 429:
        quotas.noter_epuise(SOURCE)
        raise ArretTrajets("quota PRIM atteint (429)")
    try:
        corps = r.json()
    except ValueError:
        corps = {}
    erreur = (corps.get("error") or {}).get("id") if isinstance(corps, dict) else None
    if r.status_code == 404 and erreur == "no_solution":
        return {"minutes": None, "correspondances": None, "a_pied": False}
    if r.status_code != 200 or not isinstance(corps, dict):
        journaliser(f"  ⚠️  Trajet : réponse PRIM {r.status_code} ({erreur or 'sans détail'}) ; rien en cache.")
        return None
    j = _choisir(corps.get("journeys") or [])
    if j is None:
        journaliser("  ⚠️  Trajet : réponse PRIM sans trajet lisible ; rien en cache.")
        return None
    sections = [s for s in j.get("sections") or [] if isinstance(s, dict)]
    a_pied = not any(s.get("type") == "public_transport" for s in sections)
    return {"minutes": max(1, math.ceil(j["duration"] / 60)),
            "correspondances": 0 if a_pied else int(j.get("nb_transfers") or 0), "a_pied": a_pied}


class Calculateur:
    """Appels comptés et espacés pour un utilisateur ; s'arrête au premier
    ArretTrajets (self.arret donne la raison)."""

    def __init__(self, user_id: int, depart: dict, aujourd_hui: date | None = None, compter=True,
                 dormir=time.sleep, horloge=time.monotonic):
        self.user_id, self.depart = user_id, cle(depart)
        self.jour = mardi_ordinaire(aujourd_hui or date.today())
        self.compter, self.dormir, self.horloge = compter, dormir, horloge
        self.arret, self.appels, self.calcules, self.echecs = "", 0, 0, 0
        self._dernier = None

    def _attendre(self):
        if self._dernier is not None:
            reste = 1 / APPELS_PAR_SECONDE - (self.horloge() - self._dernier)
            if reste > 0:
                self.dormir(reste)
        self._dernier = self.horloge()

    def calculer(self, arrivee: dict, ecrire=True) -> dict | None:
        """Trajet vers `arrivee` (déjà en cache : pas appelé ici), None en cas d'échec."""
        a = cle(arrivee)
        if self.arret or not self.depart or not a:
            return None
        if self.compter and not quotas.prendre(SOURCE, config.prim_plafond_jour()):
            self.arret = "plafond du jour atteint"
            return None
        self._attendre()
        self.appels += 1
        try:
            resultat = interroger(self.depart, a, self.jour)
        except ArretTrajets as e:
            self.arret = str(e)
            return None
        if resultat is None:
            self.echecs += 1
            return None
        self.calcules += 1
        if ecrire:
            _ecrire(self.user_id, self.depart, a, resultat, self.jour)
        return resultat


# ─── Ce qu'il reste à calculer ───────────────────────────────────────────────

def a_calculer(user_id: int, modes: list[str]) -> tuple[dict | None, list[dict]]:
    """(domicile, arrivées sans trajet en cache, sans doublon) : offres
    éligibles non archivées d'abord (les plus récentes), puis entreprises des
    modes (pas encore contactées d'abord). Lieu connu à la commune au moins
    (un centre de département ne donne pas de trajet utile)."""
    from database.connexion import SessionLocal
    from database.entreprises_db import lieu_de_l_entreprise
    from database.models import Candidature, Entreprise, EntrepriseMode
    from database.profil_db import lire_profil
    from shared.geo import APPROX, lieu_enregistre, points_du_profil
    domicile = None
    for mode in modes:
        domicile = domicile or points_du_profil(lire_profil(user_id, mode=mode)).get("domicile")
    if not domicile:
        return None, []
    lieux = []
    with SessionLocal() as db:
        offres = (db.query(Candidature).filter(Candidature.user_id == user_id, Candidature.mode.in_(modes),
                                               Candidature.eligible.is_(True), Candidature.statut != "archive")
                  .order_by(Candidature.date_trouvee.desc()))
        for o in offres:
            lieux.append(lieu_enregistre({"latitude": o.latitude, "longitude": o.longitude,
                                          "precision_lieu": o.precision_lieu, "lieu": o.lieu}))
        paires = (db.query(Entreprise, EntrepriseMode).join(EntrepriseMode, EntrepriseMode.entreprise_id == Entreprise.id)
                  .filter(Entreprise.user_id == user_id, EntrepriseMode.mode.in_(modes))
                  .order_by(EntrepriseMode.mail_envoye, EntrepriseMode.id))
        lieux += [lieu_de_l_entreprise(e) for e, _ in paires]
    vus, uniques = set(), []
    for lieu in lieux:
        c = cle(lieu)
        if c and c not in vus and lieu.get("precision") != APPROX:
            vus.add(c)
            uniques.append(lieu)
    deja = lire(user_id, domicile, uniques)
    return domicile, [lieu for lieu, t in zip(uniques, deja, strict=True) if t is None]


def calculer_manquants(user_id: int, modes: list[str], log=journaliser, fin: float | None = None,
                       horloge=time.monotonic, **options) -> dict:
    """Étape de la campagne : trajets manquants, dans le plafond du jour et
    avant `fin` (horloge monotone). Ne lève jamais : {"calcules", "echecs",
    "restants", "arret"}."""
    bilan = {"calcules": 0, "echecs": 0, "restants": 0, "arret": ""}
    if not actif():
        return bilan
    try:
        domicile, manquants = a_calculer(user_id, modes)
        if not domicile:
            bilan["arret"] = "pas d'adresse de domicile dans le profil"
            return bilan
        calc = Calculateur(user_id, domicile, horloge=horloge, **options)
        for lieu in manquants:
            if calc.arret or (fin is not None and horloge() >= fin):
                break
            calc.calculer(lieu)
        bilan.update(calcules=calc.calcules, echecs=calc.echecs, arret=calc.arret,
                     restants=len(manquants) - calc.calcules - calc.echecs)
    except Exception as e:      # jamais bloquant
        bilan["arret"] = f"erreur {type(e).__name__}"
    if bilan["calcules"] or bilan["echecs"] or bilan["arret"]:
        log(f"Trajets : {bilan['calcules']} calculés, {bilan['echecs']} en échec"
            + (f", {bilan['restants']} pour la prochaine fois" if bilan["restants"] else "")
            + (f" ({bilan['arret']})" if bilan["arret"] else ""))
    return bilan
