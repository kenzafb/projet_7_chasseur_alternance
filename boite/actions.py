"""
boite/actions.py
================
Actions à faire tirées d'une réponse rattachée (D236), automatique comprise,
sans IA : le code relève dans le texte du mail (citation de mon mail
retirée) :

  - les liens vers un site carrières ou une page pour postuler (mot de
    recrutement dans l'adresse du lien, ou plateforme de recrutement connue) ;
  - un site carrières cité sans lien (« our careers page », « notre site
    carrières ») : action « site », vers le site de l'entreprise ;
  - les adresses de recrutement (rh@, recrutement@, jobs@... : rang
    « recrutement » de D228) que le mail donne, hors celles déjà visées,
    la mienne, et les adresses « ne pas répondre ».

Rien n'est envoyé : une adresse donnée devient la prochaine adresse visée
pour l'entreprise (D228), un lien s'ouvre à la main.
"""

import re
from urllib.parse import urlsplit

from shared.destinataire import RECRUTEMENT, rang
from shared.tld import couper_extension

LIEN, ADRESSE, SITE = "lien", "adresse", "site"

_URL = re.compile(r"""(?i)\b(?:https?://|www\.)[^\s<>"'()\[\]{}]+""")
_EMAIL = re.compile(r"(?i)(?<![\w.+-])[a-z0-9][a-z0-9._%+-]*@[a-z0-9-]+(?:\.[a-z0-9-]+)+")
# Mot de recrutement dans l'hôte ou le chemin du lien (mots entiers, séparés par . / - _ ? = #)
_MOTS_LIEN = {"carriere", "carrieres", "career", "careers", "karriere", "jobs", "job", "emploi", "emplois",
              "recrutement", "recrutements", "recruit", "recruiting", "recruitment", "talent", "talents",
              "postuler", "candidature", "candidatures", "candidat", "candidats", "apply", "joinus",
              "join", "join-us", "join_us", "rejoindre", "rejoignez", "offres", "stages", "alternance",
              "demploi", "dembauche"}     # « offres-demploi » : « d'emploi » sans apostrophe dans l'adresse
# Plateformes de recrutement : le lien y mène à des offres, quel que soit le chemin
_PLATEFORMES = ("welcometothejungle.com", "jobteaser.com", "myworkdayjobs.com", "teamtailor.com", "lever.co",
                "greenhouse.io", "smartrecruiters.com", "taleo.net", "successfactors.com", "successfactors.eu",
                "icims.com", "recruitee.com", "jobaffinity.fr", "flatchr.io", "digitalrecruiters.com",
                "beetween.com", "werecruit.io", "talent-soft.com", "cegid.com/recruiting", "softy.pro",
                "linkedin.com/jobs", "indeed.com", "hellowork.com", "apec.fr", "gestmax.fr", "grnh.se",
                "jobs.lever.co", "workable.com", "bamboohr.com", "personio.de", "personio.com")
# Mots du lien qui ne comptent que seuls (« /jobs », « jobs.acme.fr ») : dans un titre d'article, non
_MOTS_SEULS = {"job", "jobs", "offres", "stages", "alternance", "join", "talent", "talents"}
# Site carrières cité sans lien
_SITE_CITE = re.compile(r"(?i)\b(?:career|careers|carri[eè]res?|recrutement|jobs?)\s+(?:site|page|portal|section|website)"
                        r"|\b(?:site|page|portail|espace|rubrique|section)\s+(?:web\s+)?(?:carri[eè]res?|recrutement|emploi|careers?|jobs?|candidats?)"
                        r"|\b(?:site|page|portal|website)\s+(?:de\s+|des\s+)?(?:carri[eè]res?|careers?)")
# Paramètres de suivi retirés des liens
_SUIVI = re.compile(r"(?i)^(?:utm_[a-z]+|_gl|_ga|gclid|fbclid|mc_[a-z]+)$")
_JAMAIS_LIEN = ("unsubscribe", "desinscri", "désinscri", "optout", "opt-out", "privacy", "confidentialite",
                "mentions-legales", "rgpd", "gdpr")
_NE_PAS_REPONDRE = ("noreply", "no-reply", "nepasrepondre", "ne-pas-repondre", "ne_pas_repondre",
                    "donotreply", "do-not-reply", "mailer-daemon", "postmaster", "notification", "notifications")


def _propre(url: str) -> str:
    url = url.rstrip(".,;:!?»›…")
    while url.endswith(")") and url.count("(") < url.count(")"):
        url = url[:-1]
    return url if "://" in url else "https://" + url


def lien_de_recrutement(url: str) -> bool:
    bas = url.lower()
    if any(x in bas for x in _JAMAIS_LIEN):
        return False
    parties = urlsplit(bas if "://" in bas else "https://" + bas)
    hote_chemin = (parties.hostname or "") + parties.path
    if any(p in hote_chemin for p in _PLATEFORMES):
        return True
    if (parties.hostname or "").endswith("linkedin.com") and "/jobs" not in parties.path:
        return False   # page d'entreprise ou profil : pas un lien pour postuler
    entiers = set((parties.hostname or "").split(".")) | {x for x in parties.path.split("/") if x}
    mots = set(re.split(r"[./\-_?=#&+%]+", (parties.hostname or "") + parties.path + "?" + parties.query))
    return bool((mots & (_MOTS_LIEN - _MOTS_SEULS)) or (entiers & _MOTS_LIEN))


def sans_suivi(url: str) -> str:
    """Le lien sans ses paramètres de suivi (utm_..., _gl...)."""
    from urllib.parse import parse_qsl, urlencode, urlunsplit
    p = urlsplit(url)
    garde = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not _SUIVI.match(k)]
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(garde), p.fragment))


def _ne_pas_repondre(adresse: str) -> bool:
    local = adresse.split("@", 1)[0].lower()
    return any(x in local for x in _NE_PAS_REPONDRE)


def _coupe_par_le_html(url: str, liens_html: set[str]) -> str:
    """Un lien de la partie texte qui prolonge un lien de la partie HTML
    (« https://jobs.acme.fr/Nous » pour « https://jobs.acme.fr/ » suivi
    d'une balise) est ramené au lien du HTML, le plus long s'il y en a
    plusieurs ; identique dans les deux parties : inchangé."""
    if url in liens_html:
        return url
    prefixes = [h for h in liens_html if url.startswith(h) and len(h) < len(url)]
    return max(prefixes, key=len) if prefixes else url


def extraire(texte: str, *, deja_visees=(), mon_adresse: str = "", site: str = "", html: str = "") -> list[dict]:
    """[{"type": "lien" | "site" | "adresse", "valeur", "faite": False}],
    sans doublon, dans l'ordre du mail. site : site web de l'entreprise,
    proposé quand le mail cite un site carrières sans lien. html : texte
    de la partie HTML (mail.texte_html), pour couper les liens au bon
    endroit (D241)."""
    texte = texte or ""
    exclues = {a.strip().lower() for a in deja_visees or () if a} | {(mon_adresse or "").strip().lower()}
    actions, vus = [], set()
    liens_html = {sans_suivi(_propre(m.group(0))) for m in _URL.finditer(html or "")}
    for m in _URL.finditer(texte):
        url = _coupe_par_le_html(sans_suivi(_propre(m.group(0))), liens_html)
        cle = url.lower().rstrip("/")
        if cle in vus or not lien_de_recrutement(url):
            continue
        vus.add(cle)
        actions.append({"type": LIEN, "valeur": url, "faite": False})
    if not any(a["type"] == LIEN for a in actions) and _SITE_CITE.search(texte):
        actions.append({"type": SITE, "valeur": _propre(site) if site else "", "faite": False})
    for m in _EMAIL.finditer(texte):
        adresse = couper_extension(m.group(0).strip("."))     # D254 : extension réelle, « rh@acme.frMerci » coupée
        if not adresse:
            continue
        # Une adresse au milieu d'un lien (paramètre d'URL) n'en est pas une
        avant = texte[max(0, m.start() - 1):m.start()]
        if avant in ("=", "/", ":") or adresse in vus or adresse in exclues or _ne_pas_repondre(adresse):
            continue
        if rang(adresse) != RECRUTEMENT:
            continue
        vus.add(adresse)
        actions.append({"type": ADRESSE, "valeur": adresse, "faite": False})
    return actions
