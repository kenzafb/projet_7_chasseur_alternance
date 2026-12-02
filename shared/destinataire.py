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
réponse humaine, D232), puis les rangs. Dans un rang, une adresse française (mot « fr », « france » ou « paris »
dans la partie avant @, ou domaine en .fr) d'abord, puis l'ordre trouvé.
Une variante d'un autre pays ou d'une autre langue (« contact-uk@ »,
« kontakt@ », « info@acme.de ») est écartée du choix dès qu'une autre
adresse validée existe. Le choix fait à la main (extra.destinataire_choisi)
passe avant tout, tant que l'adresse est validée. Les autres adresses
restent en base : elles servent de secours, dans l'ordre, seulement après
un retour « adresse invalide » (bounce) de la précédente.

Listes : sections [destinataire_recrutement], [destinataire_generique] et
[pays_etrangers] de shared/referentiels/validation_emails.txt.
"""

from shared.validation_emails import _mots, contient_mot, regles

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
RAISON_ETRANGERE = "variante d'un autre pays, une autre adresse existe"
_FRANCAIS = {"fr", "france", "paris"}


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


def etrangere(adresse: str) -> bool:
    """Variante d'un autre pays : mot de [pays_etrangers] dans la partie avant
    @, ou extension de domaine de cette liste (.de, .it, .uk...)."""
    local, domaine = _local_domaine(adresse)
    pays = regles()["pays_etrangers"]
    if francaise(adresse):
        return False
    return bool(pays & set(_mots(local))) or domaine.rsplit(".", 1)[-1] in pays


def confirmees_de(extra: dict | None) -> set[str]:
    """Adresses confirmées d'une entreprise (extra.validation_emails, D232)."""
    return {a.lower() for a, v in ((extra or {}).get("validation_emails") or {}).items() if v == CONFIRMEE}


def donnees_de(extra: dict | None) -> set[str]:
    """Adresses données par l'entreprise dans une réponse (D236)."""
    return {a.lower() for a, v in ((extra or {}).get("validation_emails") or {}).items() if v == DONNEE}


def choisir(valides, choisie: str | None = None, confirmees=(), donnees=()) -> dict:
    """{"adresse", "rang", "raison", "secours" [adresses, dans l'ordre],
    "ecartees" [(adresse, raison)]} ; adresse None sans adresse validée.
    donnees : adresses données par l'entreprise dans une réponse, d'abord ;
    confirmees : adresses qui ont reçu une réponse humaine, ensuite."""
    confirmees = {a.strip().lower() for a in confirmees or ()}
    donnees = {a.strip().lower() for a in donnees or ()}
    valides = list(dict.fromkeys(a.strip().lower() for a in valides or [] if a and a.strip()))
    ecartees = []
    if any(not etrangere(a) for a in valides):
        ecartees = [(a, RAISON_ETRANGERE) for a in valides if etrangere(a) and a not in confirmees | donnees]
    candidates = [a for a in valides if a not in dict(ecartees)]
    ordre = {RECRUTEMENT: 0, GENERIQUE: 1, AUTRE: 2}
    classees = sorted(candidates, key=lambda a: (a not in donnees, a not in confirmees, ordre[rang(a)], not francaise(a),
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
