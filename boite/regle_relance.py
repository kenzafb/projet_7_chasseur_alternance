"""
boite/regle_relance.py
======================
Cas de relance d'une candidature spontanée (D283), calculé à partir des
mails déjà en base, par des règles écrites : jamais un nouvel appel à l'IA.

Une seule relance par entreprise, toujours validée dans la liste de l'envoi
programmé (D280). Cas, dans l'ordre :
  - invalide : bounce, statut « bounce », adresse notée invalide ;
  - pas_de_stage : réponse triée qui dit clairement qu'il n'y a pas de stage
    (ni stagiaire, ni alternant, plus de place) ;
  - refus : réponse triée « refus », ou statut « refus ». Un refus ou un
    « pas de stage » l'emporte toujours, quels que soient les autres mails
    de l'entreprise (accusé, absence, avant ou après), même s'il donne une
    période (D283) ;
  - plus_tard : « revenez plus tard » dans une réponse « autre » (période
    lisible dans la même phrase, sinon aucune relance) ou un accusé qui
    donne une période ;
  - site : une action « postuler » (réponse humaine ou automatique) ;
  - silence : aucune réponse humaine, ou un simple accusé (D270) ;
  - incertain : un mail à trier, ou une réponse que les règles ne
    reconnaissent pas (redirection vers une adresse, service client, etc.) ;
  - etude : « à l'étude », « transmise » (réponse triée) ;
  - plus_tard sans période : aucune relance.
Relance : silence, RELANCE_JOURS jours ouvrés après l'envoi ; etude, après
leur réponse ; plus_tard, le premier jour ouvré de la période donnée.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

from shared.jours_ouvres import ouvre

SILENCE, ETUDE, PLUS_TARD = "silence", "etude", "plus_tard"
SITE, REFUS, PAS_DE_STAGE, INVALIDE, INCERTAIN = "site", "refus", "pas_de_stage", "invalide", "incertain"
RELANCABLES = (SILENCE, ETUDE, PLUS_TARD)
TERMINEES = (REFUS, PAS_DE_STAGE)          # affichées dans « Terminées »
STATUTS_RELANCABLES = ("envoye", "a_relancer", "reponse")


def _norm(texte: str) -> str:
    t = unicodedata.normalize("NFKD", (texte or "").replace("’", "'").replace("ʼ", "'"))
    return " ".join("".join(c for c in t if not unicodedata.combining(c)).lower().split())


_ETUDE = re.compile(
    r"(\ba l'etude\b|en cours d'(etude|examen|analyse|traitement)|est (actuellement )?(etudiee|examinee|analysee)"
    r"|(a|ete) (transmise?|transferee?)s? (a|au|aux|en interne|vers)|nous (l'?avons|avons) (transmis|transfere|fait suivre)"
    r"|(transmis|transfere|fait suivre) (votre|ta) (candidature|cv|dossier|demande))")
_PLUS_TARD = re.compile(
    r"(plus tard|ulterieurement|(?<!vous )recontact|reven(ir|ez) vers nous|reprendre contact|nous reecrire"
    r"|reecrivez|repostuler|l'annee prochaine|la rentree|prochaine (session|periode|campagne|promotion))")
_PAS_DE_STAGE = re.compile(
    r"(pas de stagiaires?|pas de stages?\b|aucun stage|aucune? (offre|place|poste) de stage"
    r"|ne (prenons|recrutons|accueillons|proposons) (pas|plus|aucun) (de |d')?(stagiaire|stage|alternant)"
    r"|pas (en mesure|en capacite) d'accueillir (de |des )?(stagiaires|alternants)"
    r"|pas de besoin en stag|capacite maximale d'accueil de stagiaires|plus de place pour (les |des )?stag)")

MOIS = {"janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7, "aout": 8,
        "septembre": 9, "octobre": 10, "novembre": 11, "decembre": 12}
_NOMBRES = {"un": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "huit": 8, "neuf": 9, "douze": 12}
_MOIS_RE = re.compile(r"\b(?:en|a partir d'|a partir de|des|debut|courant|vers|pour|d'ici|mi-?)\s*("
                      + "|".join(MOIS) + r")(?:\s+(20\d\d))?\b")
_DANS_MOIS = re.compile(r"\bdans (\d{1,2}|" + "|".join(_NOMBRES) + r") mois\b")
_ANNEE = re.compile(r"\b(?:en|courant|debut|des|a partir de)\s+(20\d\d)\b")


@dataclass
class Cas:
    cas: str
    reponse_le: date | None = None      # jour de la réponse qui fixe le cas (etude, plus_tard)
    periode: date | None = None          # plus_tard : début de la période donnée
    extrait: str = ""                    # phrase de leur réponse, pour le brouillon
    recu: object = None                  # instant de cette réponse (brouillon proposé avant : à refaire)


def premier_ouvre(jour: date) -> date:
    while not ouvre(jour):
        jour += timedelta(days=1)
    return jour


def apres_ouvres(depuis: date, n: int) -> date:
    """Jour où `n` jours ouvrés se sont écoulés après `depuis` (comme ecoules)."""
    jour = depuis
    while n > 0:
        jour += timedelta(days=1)
        n -= ouvre(jour)
    return jour


def _phrases(texte: str) -> list[str]:
    return [p for p in re.split(r"(?<=[.!?\n])\s+", _norm(texte)) if p]


def periode(texte: str, recu: date) -> date | None:
    """Début de la période d'un « revenez plus tard », lu seulement dans
    les phrases qui le disent (jamais une date citée de la candidature) ;
    None si le mail n'en donne pas."""
    for p in _phrases(texte):
        if not _PLUS_TARD.search(p):
            continue
        if m := _MOIS_RE.search(p):
            mois, annee = MOIS[m.group(1)], int(m.group(2)) if m.group(2) else recu.year
            debut = date(annee, mois, 1)
            if not m.group(2) and debut <= recu:
                debut = date(annee + 1, mois, 1)
            return premier_ouvre(debut) if debut > recu else None
        if "la rentree" in p:
            debut = date(recu.year if recu.month < 9 else recu.year + 1, 9, 1)
            return premier_ouvre(debut)
        if m := _DANS_MOIS.search(p):
            n = int(m.group(1)) if m.group(1).isdigit() else _NOMBRES[m.group(1)]
            mois = recu.month - 1 + n
            return premier_ouvre(date(recu.year + mois // 12, mois % 12 + 1, 1))
        if m := _ANNEE.search(p):
            if int(m.group(1)) > recu.year:
                return premier_ouvre(date(int(m.group(1)), 1, 1))
        if "l'annee prochaine" in p:
            return premier_ouvre(date(recu.year + 1, 1, 1))
    return None


def _texte(r) -> str:
    return f"{r.justification or ''}\n{r.texte or ''}"


def _phrase(r, motif) -> str:
    """Phrase de leur réponse qui porte le motif (justification d'abord)."""
    for source in (r.justification or "", r.texte or ""):
        for p in re.split(r"(?<=[.!?\n])\s+", source):
            if motif.search(_norm(p)):
                return " ".join(p.split())[:300]
    return " ".join((r.justification or "").split())[:300]


def calculer(statut: str, reponses: list, invalide: bool, jour_de) -> Cas:
    """Cas d'une candidature spontanée. reponses : ReponseMail de
    l'entreprise (tous modes) ; invalide : plus d'adresse valide ;
    jour_de(instant) → date locale."""
    reponses = sorted(reponses, key=lambda r: str(r.recu_le or ""))
    if invalide or statut == "bounce" or any(r.type == "bounce" for r in reponses):
        return Cas(INVALIDE)
    humaines = [r for r in reponses if r.type == "humaine"]
    triees = [r for r in humaines if r.etat != "a_trier"]
    for r in triees:
        if _PAS_DE_STAGE.search(_norm(_texte(r))):
            return Cas(PAS_DE_STAGE, jour_de(r.recu_le))
    if statut == "refus" or any(r.categorie == "refus" for r in triees):
        return Cas(REFUS)                      # l'emporte toujours, même avec une période
    # « Revenez plus tard » : une réponse « autre », même sans période (alors aucune relance) ;
    # un accusé seulement s'il donne une période (sinon simple accusé)
    for r in reversed(triees):
        if r.categorie in ("autre", "accuse") and _PLUS_TARD.search(_norm(_texte(r))):
            quand = periode(_texte(r), jour_de(r.recu_le))
            if quand or r.categorie == "autre":
                return Cas(PLUS_TARD, jour_de(r.recu_le), quand, _phrase(r, _PLUS_TARD), r.recu_le)
            break
    if any(a.get("type") == "postuler" for r in reponses for a in r.actions or []):
        return Cas(SITE)
    if any(r.etat == "a_trier" for r in humaines):
        return Cas(INCERTAIN)
    for r in reversed(triees):
        if r.categorie in ("autre", "accuse") and _ETUDE.search(_norm(_texte(r))):
            return Cas(ETUDE, jour_de(r.recu_le), extrait=_phrase(r, _ETUDE), recu=r.recu_le)
    if all(r.categorie == "accuse" for r in triees):
        return Cas(SILENCE)
    return Cas(INCERTAIN)


def prevue_le(c: Cas, envoye: date | None, jours: int) -> date | None:
    """Jour où la relance peut être proposée ; None : jamais."""
    if c.cas == SILENCE:
        return apres_ouvres(envoye, jours) if envoye else None
    if c.cas == ETUDE:
        return apres_ouvres(c.reponse_le, jours)
    if c.cas == PLUS_TARD:
        return c.periode
    return None


RAISONS = {SITE: "l'entreprise demande de postuler sur son site", REFUS: "refus reçu",
           PAS_DE_STAGE: "pas de stage chez eux", INVALIDE: "adresse invalide",
           INCERTAIN: "réponse incertaine, jamais de relance", PLUS_TARD: "« plus tard » sans période donnée"}
