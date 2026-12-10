"""
boite/confirmations.py
======================
Accusés de réception de candidature (D269), sans IA, motifs figés et testés.

Reconnaissance PAR L'OBJET, quel que soit l'expéditeur : un mail non
rattaché dont l'objet ressemble à un accusé de réception (« votre
candidature », « merci pour votre candidature », « bien reçu votre
candidature », « suite à votre candidature », « an update on your
application »...) est proposé dans « À traiter » : accusé, refus ou suite,
il prouve une candidature faite ailleurs ; le statut proposé vient du tri du
relevé (D231). Rien n'est créé sans confirmation. Écartés : réponses dans
un fil (Re:, TR:, Fwd:), vérifications d'adresse ou de compte, alertes
d'offres, newsletters, admissions et inscriptions scolaires, rappels de
candidature à compléter.

La liste des plateformes (PLATEFORMES) ne sert qu'à EXTRAIRE l'entreprise :
nom de l'expéditeur (s'il n'est pas celui de la plateforme), sous-domaine
(saint-gobain.recruitmail.com), objet (« chez X », « X : », « offre X »).
Entreprise, poste et mode sont proposés pré-remplis, modifiables.
"""

import re
import unicodedata

# Termes ASCII de la recherche côté serveur (SEARCH sans CHARSET) ; le tri fin est fait ici
TERMES_RECHERCHE = ("candidature", "application", "applying", "applied", "postul")

# Plateformes et logiciels de recrutement : nom → domaines d'expédition (liste figée)
PLATEFORMES = {
    # Citées
    "Workday": ("myworkday.com", "myworkdayjobs.com", "workday.com"),
    "Teamtailor": ("teamtailor.com", "teamtailor-mail.com"),
    "Welcome to the Jungle": ("welcometothejungle.com", "wttj.co"),
    "SmartRecruiters": ("smartrecruiters.com",),
    "Lever": ("lever.co",),
    "Greenhouse": ("greenhouse.io", "greenhouse-mail.io"),
    "Indeed": ("indeed.com", "indeedemail.com", "indeed.fr"),
    "LinkedIn": ("linkedin.com",),
    # Vus dans la boîte (mesure du 10 décembre 2026)
    "Talentsoft": ("talent-soft.com", "talentsoft.com", "cegid.com"),
    "Recruitmail": ("recruitmail.com",),
    "Softy": ("softy.pro",),
    "Gestmax": ("gestmax.fr",),
    "Werecruit": ("werecruit.io",),
    "JOIN": ("join.com",),
    "Taleez": ("taleez.com",),
    "Lucca": ("ilucca.net",),
    # Courants
    "JobTeaser": ("jobteaser.com",),
    "HelloWork": ("hellowork.com", "hellowork.io", "regionsjob.com"),
    "Apec": ("apec.fr",),
    "Taleo": ("taleo.net", "oraclecloud.com"),
    "SuccessFactors": ("successfactors.com", "successfactors.eu"),
    "iCIMS": ("icims.com",),
    "Recruitee": ("recruitee.com",),
    "Workable": ("workable.com", "workablemail.com"),
    "Flatchr": ("flatchr.io",),
    "Digitalrecruiters": ("digitalrecruiters.com",),
    "Jobaffinity": ("jobaffinity.fr",),
    "Beetween": ("beetween.com",),
    "Cornerstone": ("csod.com",),
    "Ashby": ("ashbyhq.com",),
    "Personio": ("personio.de", "personio.com"),
    "BambooHR": ("bamboohr.com",),
}


# Sites d'emploi (une adresse pour toutes les entreprises) : leur adresse ne dit rien de l'entreprise
SITES_D_EMPLOI = {"Indeed", "LinkedIn", "Welcome to the Jungle", "JobTeaser", "HelloWork", "Apec"}


def _plat(texte: str) -> str:
    """Minuscules sans accents, apostrophes droites, espaces simples."""
    t = unicodedata.normalize("NFKD", texte or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(t.replace("’", "'").lower().split())


# Objet d'un accusé de réception (sur le texte aplati : sans accents, minuscules)
ACCUSES = tuple(re.compile(m) for m in (
    r"\bvotre candidature\b",
    r"\bta candidature\b",
    r"\bcandidature (bien )?(recue|enregistree|envoyee|transmise|confirmee|prise en compte|deposee)\b",
    r"\b(confirmation|accuse de reception)( de (votre |la )?| d'| : )candidature\b",
    r"\bmerci (pour|de) votre (candidature|interet|postulation)\b",
    r"\bvous avez postule\b",
    r"\bvotre postulation\b",
    r"\bthank(s| you) for (your )?(application|applying|interest)\b",
    r"\byour application\b",
    r"\bapplication (received|confirmation|submitted)\b",
    r"\bwe('ve| have) received your application\b",
    r"\byou applied\b",
))

# Écartés, même avec un motif d'accusé
EXCLUSIONS = {
    "réponse dans un fil": re.compile(r"^\s*(re|tr|fwd?|aw|wg)\s*:"),
    "vérification d'adresse ou de compte": re.compile(
        r"(verifi|verify|confirm(ez|er|ation de) (votre|ton|l')? ?(adresse|e-?mail|compte)|confirm your (e-?mail|account)|"
        r"activ(ez|er|ation)( de)? (votre|ton) compte|activate your account|mot de passe|password|"
        r"code (de )?(verification|connexion|securite)|verification code)"),
    "alerte d'offres ou newsletter": re.compile(
        r"(alerte|alert\b|nouvelles offres|new jobs|jobs? for you|offres? (qui|similaires|recommandee)|recommand|"
        r"vu votre profil|viewed your|newsletter|webinar|invitation a|evenement|job ?dating|"
        r"vous pourriez (aussi )?(etre interesse|aimer)|you may (also )?like|similar jobs)"),
    "admission ou inscription scolaire": re.compile(
        r"(admission|inscription|parcoursup|e-?candidat\b|\biut\b|"
        r"candidature (en|au|a la|pour le|pour la) (but|bts|dut|licence|master|bachelor|l[123]|m[12]|cpge|prepa|formation)\b)"),
    "candidature à compléter": re.compile(
        r"(complet(ez|er) (votre|ta) candidature|candidature (incomplete|non finalisee|en cours|en attente de)|"
        r"finalis(ez|er)|complete your application|finish your application|incomplete application|"
        r"n'oubliez pas|\breminder|\brappel\b)"),
}


def raison_exclusion(objet: str) -> str:
    """Raison d'écarter cet objet ; vide s'il n'est pas écarté."""
    t = _plat(objet)
    return next((raison for raison, motif in EXCLUSIONS.items() if motif.search(t)), "")


def ressemble_a_un_accuse(objet: str) -> bool:
    """L'objet ressemble-t-il à un accusé de réception de candidature (et n'est pas écarté) ?"""
    t = _plat(objet)
    return any(m.search(t) for m in ACCUSES) and not raison_exclusion(objet)


# ─── Extraction (pré-remplissage, toujours modifiable) ───────────────────────
def plateforme(adresse: str) -> str:
    """Nom de la plateforme d'après le domaine de l'expéditeur ; vide sinon."""
    dom = (adresse or "").rpartition("@")[2].lower()
    for nom, domaines in PLATEFORMES.items():
        if any(dom == d or dom.endswith("." + d) for d in domaines):
            return nom
    return ""


_NOM_GENERIQUE = re.compile(
    r"^(no.?reply|ne.?pas.?repondre|nepasrepondre|do.?not.?reply|recrutement|recruitment|recruiting|candidatures?|"
    r"rh|hr|jobs?|careers?|carrieres?|talents?|talent acquisition|notifications?|service (rh|recrutement)|"
    r"equipe (rh|recrutement)|team|l'equipe|the team|info|contact|admin)$")
_SOUS_DOMAINE_TECHNIQUE = {"m", "mail", "mails", "email", "emails", "app", "apps", "jobs", "careers", "notifications",
                           "notification", "noreply", "no-reply", "www", "em", "e", "mg", "send", "bounce", "fr", "eu",
                           "us", "wd1", "wd3", "wd5", "wd103", "wd105", "eu1", "eu2"}


def _nom_d_expediteur(nom: str, nom_plateforme: str) -> str:
    """Nom d'expéditeur sans la plateforme (« Eiffage via Workday » → Eiffage) ; vide s'il est générique."""
    nom = re.sub(r"\s*(?:\bvia\b|\bpar\b|\||[-–—]\s)\s*.*$", "", (nom or "").strip().strip('"'), flags=re.I).strip()
    t = _plat(nom)
    if not t or "@" in t or _NOM_GENERIQUE.match(t):
        return ""
    if nom_plateforme and _plat(nom_plateforme) in t:
        return ""
    if plateforme_nommee(t):
        return ""
    return nom


def plateforme_nommee(texte_plat: str) -> bool:
    return any(_plat(n) in texte_plat for n in PLATEFORMES if len(n) > 4)


def _sous_domaine(adresse: str) -> str:
    dom = (adresse or "").rpartition("@")[2].lower()
    for domaines in PLATEFORMES.values():
        for d in domaines:
            if dom.endswith("." + d):
                parties = [p for p in dom[: -len(d) - 1].split(".") if p not in _SOUS_DOMAINE_TECHNIQUE]
                if parties:
                    return parties[-1]
    return ""


# Mots de service devant le nom (« Recrutement Carrefour » → Carrefour)
_PREFIXE_SERVICE = re.compile(r"^(?:recrutement|recruitment|recruiting|carri[eè]res?|careers?|jobs?|rh|hr|talents?|"
                              r"l'[ée]quipe|[ée]quipe|team)\s+(?:de |d'|du |des |chez |at )?", re.I)
_CONTRATS_OBJET = {"CDI", "CDD", "STAGE", "ALTERNANCE", "H/F", "F/H", "PARIS"}


def _nettoyer(e: str) -> str:
    e = _PREFIXE_SERVICE.sub("", e.strip(" -–—'\"")).strip(" -–—'\"")
    if not e or re.search(r"(?i)^(votre|ta|your|merci|thank|confirmation|candidature|application|accus|suite|retour|"
                          r"a propos|à propos|an update|update)", e) or re.fullmatch(r"(?i)(re|tr|fwd?|aw|wg|rep)", e):
        return ""
    return e


def _entreprise_de_l_objet(objet: str) -> str:
    o = objet.strip()
    motifs = (
        # Nom d'abord, « x » ensuite : « Kenza x Lucca : ... »
        r"^\w+ x ([A-Z][\w&'’.\-]{1,30})\s*:",
        r"(?:\bchez|\bau sein (?:du groupe|de la|de l'|des|du|de)|\bauprès (?:de la|de l'|du|de)|\bat|\bfrom|\bwith)\s+"
        r"([A-Z0-9][\w&'’.\- ]{1,40}?)\s*(?:$|[,.!:;(\[]|\s[-–—]\s)",
        r"^([A-Z0-9][\w&'’.\- ]{1,40}?)\s*[:|–—]\s",
        r"^([A-Z0-9][\w&'’.\-]{1,40}?)\s+-\s",
        r"\boffre\s+([A-Z][\w&'’\-]+)\s+\d",
        # Nom en capitales à la fin, après un tiret : « ... d'Alternant QA - DIPTICK »
        r"\s[-–—]\s([A-Z][A-Z0-9&'’.\-]{1,30}(?: [A-Z][A-Z0-9&'’.\-]{1,30}){0,2})\s*$",
    )
    for m in motifs:
        if trouve := re.search(m, o):
            e = _nettoyer(trouve.group(1))
            if e and e.upper() not in _CONTRATS_OBJET:
                return e
    return ""


def _jeton_du_domaine(adresse: str) -> str:
    """Partie principale du domaine (cap-carriere.groupevalophis.fr → groupevalophis) ; vide si grand public."""
    dom = (adresse or "").rpartition("@")[2].lower().split(".")
    if len(dom) < 2 or _grand_public(".".join(dom[-2:])):
        return ""
    return dom[-2]


def entreprise(nom_expediteur: str, adresse: str, objet: str) -> tuple[str, str]:
    """(entreprise, d'où elle vient : objet | expéditeur | sous-domaine | adresse | domaine) ; ("", "") si rien.
    Le nom de l'expéditeur ne sert que pour une plateforme (où il désigne
    l'entreprise), ou s'il contient le nom du domaine : ailleurs, c'est
    souvent une personne (« Laure GUÉRIN TAQUET » chez diptick.fr)."""
    nom_p = plateforme(adresse)
    if e := _entreprise_de_l_objet(objet):
        return e, "objet"
    if nom_p:
        if e := _nettoyer(_nom_d_expediteur(nom_expediteur, nom_p)):
            return e, "expéditeur"
        if e := _sous_domaine(adresse):
            return e, "sous-domaine"
        if nom_p not in SITES_D_EMPLOI:
            local = (adresse or "").partition("@")[0].lower()
            if local and not _NOM_GENERIQUE.match(local.replace("-", " ").replace("_", " ").replace(".", " ")) \
                    and not re.search(r"\d{3,}|^(no|do).?not|^bounce|^mail(er)?$|^system|^support|^hello$", local):
                return local, "adresse"
        return "", ""
    jeton = _jeton_du_domaine(adresse)
    if not jeton:
        return "", ""      # messagerie grand public : ni le nom (une personne) ni le domaine
    nom = _nettoyer(_nom_d_expediteur(nom_expediteur, ""))
    if nom and len(_plat(nom)) >= 3 and re.sub(r"[^a-z0-9]", "", _plat(nom)) in jeton:
        return nom, "expéditeur"
    return jeton, "domaine"


def _grand_public(dom: str) -> bool:
    from boite import mail
    return mail.grand_public(dom)


_DECLENCHEUR = (r"(?:\bà (?:notre|votre|l')\s?(?:annonce|offre)(?: de| d')?\s*|\bau poste (?:de |d'|d’)?|\bpour le poste (?:de |d'|d’)?|\bsur le poste (?:de |d'|d’)?|"
                r"\b(?:pour|sur|à) l'(?:offre|annonce)(?: de| d')? ?|\bposte\s*:\s*|\bfor the (?:position|role)(?: of)? ?|"
                r"^(?:(?:votre|ta|your) )?(?:candidature|application)(?: (?:envoyee|envoyée|reçue|recue|bien reçue|submitted|sent))?\s*:\s*|"
                r"\bposition\s*:\s*|\bapplication (?:for|to)(?: the)? |\bcandidature (?:pour |à |au poste de )(?!le poste))")
_POSTE_ENTRE_GUILLEMETS = re.compile(_DECLENCHEUR + r"\s*[\"«“]\s*([^\"»”]{3,200}?)\s*[\"»”]", re.I)
_POSTE = re.compile(_DECLENCHEUR + r"\s*(.+?)\s*(?:$|\bchez\b|\bau sein\b|\bat\b|\s[-–—|]\s|\((?:ref|réf)|[.!])", re.I)


_CONTRATS = {"alternance", "stage", "cdi", "cdd", "apprentissage", "interim", "job", "internship"}


def poste(objet: str) -> str:
    """Intitulé du poste lu dans l'objet ; vide si rien de sûr (référence seule, candidature spontanée)."""
    m = _POSTE_ENTRE_GUILLEMETS.search(objet or "") or _POSTE.search(objet or "")
    if not m:
        return ""
    p = re.sub(r"^(?:[A-Za-z]{2,}\s+)?(?:\d{4}-)?\d{3,}\s*[-–:]?\s*", "", m.group(1)).strip(" -–—:\"«»“”")
    reste = (objet or "")[m.end(1):]
    if _plat(p) in _CONTRATS and (suite := re.match(r"\s*[-–—]\s*([^-–—|(]{3,120}?)\s*(?:$|\bchez\b|\s[-–—|]\s|\()", reste)):
        p = f"{p} – {suite.group(1).strip()}"   # « Alternance - Technicien support » : le contrat seul ne dit rien
    t = _plat(p)
    if len(p) < 3 or not re.search(r"[a-z]{3}", t) or re.fullmatch(r"[a-z]{0,6}[ -]?[\d -]{4,}", t):
        return ""   # rien, ou une référence seule
    if re.match(r"(candidature spontanee|spontaneous|votre candidature|your application)", t):
        return ""
    p = re.sub(r"(?:\s*[-–—,]\s*[A-Za-z]*\d{4,}[\w-]*)+$", "", p).strip(" -–—")   # référence en fin
    if re.fullmatch(r"[A-Za-z]*\d{4,}[\w-]*", p.replace(" ", "")):
        return ""
    return p[:200]


def mode(objet: str, poste_: str = "") -> str:
    """Mode proposé : stage, alternance, sinon job."""
    t = _plat(f"{objet} {poste_}")
    if re.search(r"\b(stage|stagiaire|internship|intern)\b", t):
        return "stage"
    if re.search(r"\b(alternance|alternant|apprenti|apprentissage|work.?study|contrat pro)", t):
        return "alternance"
    return "job"


def proposer(nom_expediteur: str, adresse: str, objet: str) -> dict:
    """Pré-remplissage d'une candidature externe d'après l'accusé."""
    e, source = entreprise(nom_expediteur, adresse, objet)
    p = poste(objet)
    return {"plateforme": plateforme(adresse), "entreprise": e, "entreprise_source": source, "poste": p,
            "mode": mode(objet, p)}
