"""
shared/destinataire.py
======================
Un seul destinataire par entreprise et par envoi (D228), choisi parmi ses
adresses validées (shared/validation_emails.emails_valides), sans IA :

  1. recrutement (rh@, recrutement@, jobs@, careers@, emploi@, talent@...) ;
  2. contact général (contact@, accueil@, info@, bonjour@, hello@) ;
  3. toute autre adresse validée.

Une adresse « donnée » par l'entreprise dans une réponse (D236) passe
avant tout le reste, puis une adresse « confirmée » (elle a reçu une
réponse humaine, D232), puis les rangs. Une adresse hors du domaine du site
vérifié (webmail compris, D290) passe toujours après celles du domaine,
quel que soit son début : une seule règle de rang, cle_de_rang, partagée
avec la recherche d'adresses (spontanees/recherche_emails.py). Dans un rang, une adresse française (mot « fr », « france » ou « paris »
dans la partie avant @, ou domaine en .fr) d'abord, puis l'ordre trouvé.
Une variante d'un autre pays, d'une autre région ou d'une autre langue
(« contact-uk@ », « jobs.zambia@ », « careersanz@ », « kontakt@ »,
« info@acme.de ») n'est jamais retenue, même seule (D261), sauf adresse
donnée dans une réponse, confirmée par une réponse, ou choisie à la main. Le choix fait à la main (extra.destinataire_choisi)
passe avant tout, tant que l'adresse est validée. Les autres adresses
restent en base : elles servent de secours, dans l'ordre, seulement après
un retour « adresse invalide » (bounce) de la précédente.

Listes : sections [destinataire_recrutement], [destinataire_generique] et
[pays_etrangers] de shared/referentiels/validation_emails.txt.
"""

import re

from shared.validation_emails import _mots, contient_mot, du_site, regles

RECRUTEMENT, GENERIQUE, AUTRE, MAIN, CONFIRMEE, DONNEE = ("recrutement", "generique", "autre", "manuel",
                                                      "confirmee", "donnee")
RAISONS = {
    DONNEE: "adresse donnée par l'entreprise dans sa réponse",
    CONFIRMEE: "adresse confirmée par une réponse reçue",
    RECRUTEMENT: "adresse de recrutement",
    GENERIQUE: "contact général",
    AUTRE: "seule adresse validée hors recrutement et contact général",
    MAIN: "choisie à la main",
}
RAISON_SECOURS = "adresse de secours, la précédente est revenue invalide"
RAISON_ETRANGERE = "adresse d'un autre pays ou d'une autre langue, jamais retenue"
_FRANCAIS = {"fr", "france", "paris"}
# Identifiant hexadécimal (« 023cc7bc…9ca4@ ») : jamais lu comme des mots
_HEXA = re.compile(r"[0-9a-f]{16,}")
# Collé à un mot de recrutement de 3 lettres et plus (« careersanz », « ukjobs ») ;
# pas « us » : « joinus », « contactus » sont de l'anglais, pas un pays
_PAS_COLLES = {"it", "us"}
# « contact-us@ », « join-us@ », « tell.us@ » : de l'anglais, pas les États-Unis
_AVANT_US = {"contact", "join", "tell", "write", "email", "mail", "reach", "talk", "meet"}


def _local_domaine(adresse: str) -> tuple[str, str]:
    local, _, domaine = (adresse or "").strip().lower().rpartition("@")
    return local, domaine


def rang(adresse: str) -> str:
    local, _ = _local_domaine(adresse)
    r = regles()
    if contient_mot(local, r["destinataire_recrutement"]):
        return RECRUTEMENT
    if contient_mot(local, r["destinataire_generique"], debut=99):
        return GENERIQUE
    return AUTRE


def francaise(adresse: str) -> bool:
    local, domaine = _local_domaine(adresse)
    return domaine.endswith(".fr") or bool(_FRANCAIS & set(_mots(local)))


def _colle(mot: str, pays, recrutement) -> bool:
    """« careersanz », « jobsuk », « ukjobs » : mot de recrutement collé à un pays."""
    for r in recrutement:
        if len(r) < 3 or len(mot) <= len(r):
            continue
        reste = mot[len(r):] if mot.startswith(r) else mot[:-len(r)] if mot.endswith(r) else ""
        if reste in pays and reste not in _PAS_COLLES:
            return True
    return False


def etrangere(adresse: str) -> bool:
    """Variante d'un autre pays (D228, D261) : mot de [pays_etrangers] dans la
    partie avant @, collé à un mot de recrutement, ou extension de domaine de
    [pays_etrangers] ou [extensions_etrangeres] (.de, .it, .sn...). Jamais une
    adresse française."""
    local, domaine = _local_domaine(adresse)
    r = regles()
    pays = r["pays_etrangers"]
    if francaise(adresse):
        return False
    if domaine.rsplit(".", 1)[-1] in pays | r["extensions_etrangeres"]:
        return True
    liste = [] if _HEXA.fullmatch(local) else _mots(local)
    mots = {m for i, m in enumerate(liste) if not (m == "us" and i and liste[i - 1] in _AVANT_US)}
    return bool(pays & mots) or any(_colle(m, pays, r["destinataire_recrutement"]) for m in mots)


def confirmees_de(extra: dict | None) -> set[str]:
    """Adresses confirmées d'une entreprise (extra.validation_emails, D232)."""
    return {a.lower() for a, v in ((extra or {}).get("validation_emails") or {}).items() if v == CONFIRMEE}


def donnees_de(extra: dict | None) -> set[str]:
    """Adresses données par l'entreprise dans une réponse (D236)."""
    return {a.lower() for a, v in ((extra or {}).get("validation_emails") or {}).items() if v == DONNEE}


_ORDRE = {RECRUTEMENT: 0, GENERIQUE: 1, AUTRE: 2}


def cle_de_rang(adresse: str, domaine_site: str | None = None, donnees=(), confirmees=()) -> tuple:
    """Clé de tri des adresses d'une entreprise, la meilleure d'abord (D290) :
    du domaine du site vérifié avant tout le reste (sans site connu, rien
    n'est relégué), puis donnée dans une réponse, confirmée, rang
    (recrutement, contact général, autre), française. Une adresse d'exemple
    certaine (D291) passe après toutes les autres, même validée."""
    from shared.adresses_fictives import CERTAINE, fictive
    a = (adresse or "").strip().lower()
    hors = bool(domaine_site) and not du_site(a, domaine_site)
    return fictive(a) == CERTAINE, hors, a not in donnees, a not in confirmees, _ORDRE[rang(a)], not francaise(a)


def choisir(valides, choisie: str | None = None, confirmees=(), donnees=(), domaine_site: str | None = None) -> dict:
    """{"adresse", "rang", "raison", "secours" [adresses, dans l'ordre],
    "ecartees" [(adresse, raison)]} ; adresse None sans adresse validée.
    donnees : adresses données par l'entreprise dans une réponse, d'abord ;
    confirmees : adresses qui ont reçu une réponse humaine, ensuite ;
    domaine_site : site vérifié, une adresse hors de son domaine passe après
    toutes les autres (D290)."""
    confirmees = {a.strip().lower() for a in confirmees or ()}
    donnees = {a.strip().lower() for a in donnees or ()}
    valides = list(dict.fromkeys(a.strip().lower() for a in valides or [] if a and a.strip()))
    # Jamais retenue, même seule (D261) ; le choix à la main reste possible
    ecartees = [(a, RAISON_ETRANGERE) for a in valides if etrangere(a) and a not in confirmees | donnees]
    candidates = [a for a in valides if a not in dict(ecartees)]
    classees = sorted(candidates, key=lambda a: (*cle_de_rang(a, domaine_site, donnees, confirmees),
                                                 candidates.index(a)))
    choisie = (choisie or "").strip().lower()
    if choisie and choisie in valides:
        reste = [a for a in classees if a != choisie]
        return {"adresse": choisie, "rang": MAIN, "raison": RAISONS[MAIN], "secours": reste,
                "ecartees": [x for x in ecartees if x[0] != choisie]}
    if not classees:
        return {"adresse": None, "rang": None, "raison": "", "secours": [], "ecartees": ecartees}
    premiere = classees[0]
    if premiere in donnees:
        return {"adresse": premiere, "rang": DONNEE, "raison": RAISONS[DONNEE], "secours": classees[1:],
                "ecartees": ecartees}
    if premiere in confirmees:
        return {"adresse": premiere, "rang": CONFIRMEE, "raison": RAISONS[CONFIRMEE], "secours": classees[1:],
                "ecartees": ecartees}
    raison = RAISONS[rang(premiere)] + (" en français" if francaise(premiere) and len(classees) > 1 else "")
    return {"adresse": premiere, "rang": rang(premiere), "raison": raison, "secours": classees[1:],
            "ecartees": ecartees}


def suivante(choix: dict, deja_visees) -> str | None:
    """Prochaine adresse de secours (après un bounce) : la retenue puis les
    secours, sans celles déjà visées."""
    deja = {a.lower() for a in deja_visees or []}
    return next((a for a in [choix.get("adresse"), *choix.get("secours", [])] if a and a not in deja), None)
