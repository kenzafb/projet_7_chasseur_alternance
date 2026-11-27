"""
offres/ats.py
=============
Offres publiées par les entreprises sur leur logiciel de recrutement (ATS),
lues par l'API publique et documentée de chacun, sans clé (D224) :

  Lever            GET api.lever.co/v0/postings/<site>?mode=json (api.eu.lever.co pour l'Europe)
  Greenhouse       GET boards-api.greenhouse.io/v1/boards/<jeton>/jobs?content=true
  SmartRecruiters  GET api.smartrecruiters.com/v1/companies/<id>/postings, puis chaque offre gardée
  Ashby            GET api.ashbyhq.com/posting-api/job-board/<nom>
  Workable         GET www.workable.com/api/accounts/<sous-domaine>?details=true
  Recruitee        GET <sous-domaine>.recruitee.com/api/offers/ (jeton exigé à partir du 10 février 2027 :
                   un 401 est signalé, l'entreprise est sautée)

Détection (sans réseau) : liens et scripts de ces logiciels dans les pages
lues par la recherche d'emails sur le site vérifié (D160, D191), et page
carrières déjà notée ; gardée dans entreprises.extra["ats"].
Récupération : une requête par entreprise (plus une par offre gardée chez
SmartRecruiters), une seconde entre deux entreprises ; texte complet ;
offres du mode (shared/sources_offres.offre_du_mode) en Île-de-France.
Teamtailor (documentation illisible) et Welcome Kit (clé partenaire) ne sont
pas pris.
"""

import html as html_mod
import re
import time
from datetime import datetime, timezone

import requests

from database.dates import instant_depuis_api
from shared.journal import journaliser
from shared.liens import lien_http
from shared.offres import generer_id
from shared.sources_offres import html_en_texte, localiser, offre_du_mode

DELAI_S = 20
PAUSE_S = 1.0
PAGES_SMARTRECRUITERS = 10
ENTETES = {"User-Agent": "Chasseur/1.0 (outil personnel de recherche d'emploi; python-requests)",
           "Accept": "application/json"}
LIBELLES = {"lever": "Lever", "greenhouse": "Greenhouse", "smartrecruiters": "SmartRecruiters",
            "ashby": "Ashby", "workable": "Workable", "recruitee": "Recruitee"}
# Mots qui ne sont pas un identifiant d'entreprise dans une adresse
NON_IDENTIFIANTS = {"embed", "api", "v0", "v1", "j", "o", "jobs", "job", "careers", "career", "apply", "www",
                    "postings", "job-board", "job_board", "boards", "js", "static", "assets", "app", "help",
                    "support", "blog", "en", "fr", "de", "login", "signup", "widget", "accounts", "companies"}
MOTIFS = [
    ("lever", re.compile(r"(?:jobs|api)\.(eu\.)?lever\.co/(?:v0/postings/)?([A-Za-z0-9._-]+)", re.I)),
    ("greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board(?:/js)?\?for=)?"
                              r"([A-Za-z0-9_-]+)", re.I)),
    ("greenhouse", re.compile(r"boards-api\.greenhouse\.io/v1/boards/([A-Za-z0-9_-]+)", re.I)),
    ("smartrecruiters", re.compile(r"(?:careers|jobs)\.smartrecruiters\.com/([A-Za-z0-9_-]+)", re.I)),
    ("smartrecruiters", re.compile(r"api\.smartrecruiters\.com/v1/companies/([A-Za-z0-9_-]+)", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9._%-]+)", re.I)),
    ("ashby", re.compile(r"api\.ashbyhq\.com/posting-api/job-board/([A-Za-z0-9._%-]+)", re.I)),
    ("workable", re.compile(r"apply\.workable\.com/([a-z0-9-]+)", re.I)),
    ("workable", re.compile(r"workable\.com/api/accounts/([a-z0-9-]+)", re.I)),
    ("workable", re.compile(r"//([a-z0-9-]+)\.workable\.com", re.I)),
    ("recruitee", re.compile(r"//([a-z0-9-]+)\.recruitee\.com", re.I)),
]


class ErreurATS(Exception):
    pass


def detecter(textes: list[str], trouve_sur: str = "") -> list[dict]:
    """[{"type", "identifiant", "trouve_sur"}] des logiciels de recrutement
    nommés par des adresses, des liens ou des scripts (HTML compris)."""
    out, vus = [], set()
    for texte in textes:
        for type_, motif in MOTIFS:
            for m in motif.finditer(texte or ""):
                ident = m.group(m.lastindex).strip("/.").lower() if type_ != "smartrecruiters" else \
                    m.group(m.lastindex).strip("/.")
                region = "eu" if type_ == "lever" and m.group(1) else ""
                if not ident or ident.lower() in NON_IDENTIFIANTS or (type_, ident.lower()) in vus:
                    continue
                vus.add((type_, ident.lower()))
                out.append({"type": type_, "identifiant": ident, "trouve_sur": trouve_sur,
                            **({"region": region} if region else {})})
    return out


def detecter_dans_pages(pages: dict[str, str], autres_urls=()) -> list[dict]:
    """Pages lues ({url: html}) et adresses connues (page carrières, site)."""
    out, vus = [], set()
    for url, contenu in list(pages.items()) + [(u, "") for u in autres_urls if u]:
        for a in detecter([url, contenu], trouve_sur=url):
            if (a["type"], a["identifiant"].lower()) not in vus:
                vus.add((a["type"], a["identifiant"].lower()))
                out.append(a)
    return out


# ─── Récupération ─────────────────────────────────────────────────────────────
def _get(url: str, session=None, params=None) -> dict | list:
    r = (session or requests).get(url, params=params, headers=ENTETES, timeout=DELAI_S)
    if r.status_code == 401:
        raise ErreurATS("accès refusé (401) : jeton exigé")
    if r.status_code == 404:
        raise ErreurATS("introuvable (404) : identifiant d'entreprise faux ou tableau d'offres fermé")
    if r.status_code == 429:
        raise ErreurATS("trop de requêtes (429)")
    r.raise_for_status()
    return r.json()


def _lieu_texte(*parties) -> str:
    return ", ".join(str(p).strip() for p in parties if p and str(p).strip())


def _date_ms(ms) -> str:
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).isoformat()
    except (TypeError, ValueError):
        return ""


def postings_lever(a: dict, session=None) -> list[dict]:
    hote = "api.eu.lever.co" if a.get("region") == "eu" else "api.lever.co"
    out = []
    for p in _get(f"https://{hote}/v0/postings/{a['identifiant']}", session, {"mode": "json"}) or []:
        cat = p.get("categories") or {}
        listes = "\n".join(f"{l.get('text', '')}\n{html_en_texte(l.get('content', ''))}" for l in p.get("lists") or [])
        out.append({"id": p.get("id"), "titre": p.get("text"), "lieu": cat.get("location") or "",
                    "pays": p.get("country") or "", "type": cat.get("commitment") or "",
                    "texte": "\n".join(filter(None, [p.get("descriptionPlain"), listes, p.get("additionalPlain")])),
                    "lien": p.get("hostedUrl") or p.get("applyUrl"), "date": _date_ms(p.get("createdAt"))})
    return out


def postings_greenhouse(a: dict, session=None) -> list[dict]:
    out = []
    for p in (_get(f"https://boards-api.greenhouse.io/v1/boards/{a['identifiant']}/jobs", session,
                   {"content": "true"}) or {}).get("jobs") or []:
        out.append({"id": p.get("id"), "titre": p.get("title"), "lieu": (p.get("location") or {}).get("name") or "",
                    "pays": "", "type": "", "texte": html_en_texte(html_mod.unescape(p.get("content") or "")),
                    "lien": p.get("absolute_url"), "date": p.get("first_published") or p.get("updated_at") or ""})
    return out


def postings_smartrecruiters(a: dict, session=None, garder=None, compte=None) -> list[dict]:
    """Liste, puis le détail (texte) des seules offres que garder(résumé)
    retient ; compte (liste) reçoit le nombre d'offres publiées en France."""
    out, contenu, total = [], [], None
    # Par pages de 100, PAGES_SMARTRECRUITERS au plus (une entreprise en publie parfois plus de 1 000)
    for page in range(PAGES_SMARTRECRUITERS):
        if page:
            time.sleep(PAUSE_S)
        liste = _get(f"https://api.smartrecruiters.com/v1/companies/{a['identifiant']}/postings", session,
                     {"limit": 100, "offset": 100 * page, "country": "fr"}) or {}
        lot = liste.get("content") or []
        contenu += lot
        total = liste.get("totalFound", len(contenu)) if total is None else total
        if len(lot) < 100 or len(contenu) >= total:
            break
    if compte is not None:
        compte.append(total or 0)
    for p in contenu:
        loc = p.get("location") or {}
        resume = {"id": p.get("id"), "titre": p.get("name"), "pays": loc.get("country") or "",
                  "lieu": _lieu_texte(loc.get("city"), loc.get("region")),
                  "type": (p.get("typeOfEmployment") or {}).get("label") or "", "texte": "",
                  "lien": f"https://jobs.smartrecruiters.com/{a['identifiant']}/{p.get('id')}",
                  "date": p.get("releasedDate") or ""}
        if garder and not garder(resume):
            continue
        time.sleep(PAUSE_S)
        detail = _get(f"https://api.smartrecruiters.com/v1/companies/{a['identifiant']}/postings/{p.get('id')}", session)
        sections = ((detail or {}).get("jobAd") or {}).get("sections") or {}
        resume["texte"] = "\n".join(html_en_texte((sections.get(k) or {}).get("text") or "")
                                    for k in ("companyDescription", "jobDescription", "qualifications",
                                              "additionalInformation"))
        resume["lien"] = (detail or {}).get("postingUrl") or (detail or {}).get("applyUrl") or resume["lien"]
        out.append(resume)
    return out


def postings_ashby(a: dict, session=None) -> list[dict]:
    out = []
    for p in (_get(f"https://api.ashbyhq.com/posting-api/job-board/{a['identifiant']}", session) or {}).get("jobs") or []:
        if p.get("isListed") is False:
            continue
        adresse = ((p.get("address") or {}).get("postalAddress") or {})
        out.append({"id": p.get("id") or p.get("jobUrl"), "titre": p.get("title"),
                    "lieu": _lieu_texte(adresse.get("addressLocality"), adresse.get("addressRegion")) or p.get("location") or "",
                    "pays": adresse.get("addressCountry") or "", "type": p.get("employmentType") or "",
                    "texte": p.get("descriptionPlain") or html_en_texte(p.get("descriptionHtml") or ""),
                    "lien": p.get("jobUrl") or p.get("applyUrl"), "date": p.get("publishedAt") or ""})
    return out


def postings_workable(a: dict, session=None) -> list[dict]:
    out = []
    for p in (_get(f"https://www.workable.com/api/accounts/{a['identifiant']}", session,
                   {"details": "true"}) or {}).get("jobs") or []:
        out.append({"id": p.get("shortcode") or p.get("url"), "titre": p.get("title"),
                    "lieu": _lieu_texte(p.get("city"), p.get("state")), "pays": p.get("country") or "",
                    "type": p.get("employment_type") or "", "texte": html_en_texte(p.get("description") or ""),
                    "lien": p.get("url") or p.get("application_url"), "date": p.get("published_on") or ""})
    return out


def postings_recruitee(a: dict, session=None) -> list[dict]:
    out = []
    for p in (_get(f"https://{a['identifiant']}.recruitee.com/api/offers/", session) or {}).get("offers") or []:
        loc = (p.get("locations") or [{}])[0] or {}
        out.append({"id": p.get("id"), "titre": p.get("title"),
                    "lieu": _lieu_texte(loc.get("city") or p.get("city"), loc.get("state")),
                    "pays": loc.get("country_code") or p.get("country_code") or "",
                    "type": p.get("employment_type_code") or "",
                    "texte": html_en_texte(f"{p.get('description') or ''}\n{p.get('requirements') or ''}"),
                    "lien": p.get("careers_url"), "date": p.get("published_at") or ""})
    return out


LECTEURS = {"lever": postings_lever, "greenhouse": postings_greenhouse, "smartrecruiters": postings_smartrecruiters,
            "ashby": postings_ashby, "workable": postings_workable, "recruitee": postings_recruitee}
PAYS_FRANCE = {"", "fr", "fra", "france"}


def _en_france(p: dict) -> bool:
    return str(p.get("pays") or "").strip().lower() in PAYS_FRANCE


def normaliser(p: dict, a: dict, entreprise: str, mode: str) -> dict | None:
    """Offre au format des candidatures, None hors du mode, hors France ou hors Île-de-France."""
    titre = " ".join(str(p.get("titre") or "").split())
    if not titre or not _en_france(p) or not offre_du_mode(titre, p.get("texte") or "", p.get("type") or "", mode):
        return None
    lieu = localiser(p.get("lieu") or "")
    if lieu is None:
        return None
    lignes = [p.get("texte") or ""]
    if p.get("type"):
        lignes.append(f"Type de contrat : {p['type']}")
    return {
        "id":           generer_id(f"ats_{a['type']}_{a['identifiant'].lower()}_{p.get('id')}"),
        "titre":        titre[:300],
        "entreprise":   entreprise[:300] or "Inconnue",
        **lieu,
        "domaine":      "Non analysé",
        "lien":         lien_http(p.get("lien")),
        "source":       f"Site carrières ({LIBELLES[a['type']]})",
        "description":  "\n".join(l for l in lignes if l),
        "date_trouvee": instant_depuis_api(p.get("date")),
        "score":        0,
        "lettre":       "",
        "statut":       "nouveau",
        "marques":      [],
    }


def offres_de_l_entreprise(a: dict, entreprise: str, mode: str, session=None) -> dict:
    """{"offres", "publiees" (toutes, avant le tri), "erreur"} d'une entreprise."""
    lecteur = LECTEURS.get(a.get("type"))
    if lecteur is None:
        return {"offres": [], "publiees": 0, "erreur": f"logiciel inconnu : {a.get('type')}"}
    try:
        if a["type"] == "smartrecruiters":
            garder = lambda r: _en_france(r) and offre_du_mode(r["titre"] or "", "", r["type"], mode) \
                and localiser(r["lieu"]) is not None              # noqa: E731
            compte = []
            postings = lecteur(a, session, garder=garder, compte=compte)
            publiees = compte[0] if compte else len(postings)
        else:
            postings = lecteur(a, session)
            publiees = len(postings)
    except ErreurATS as e:
        return {"offres": [], "publiees": 0, "erreur": str(e)}
    except (requests.RequestException, ValueError) as e:
        return {"offres": [], "publiees": 0, "erreur": f"injoignable ou réponse illisible ({type(e).__name__})"}
    offres = [o for p in postings if (o := normaliser(p, a, entreprise, mode))]
    return {"offres": offres, "publiees": publiees, "erreur": ""}


def rechercher(entreprises: list[dict], mode: str, max_entreprises: int = 30, log=journaliser, session=None,
               dormir=None) -> dict:
    """entreprises : [{"nom", "ats": [...]}]. {"offres", "entreprises", "erreurs"}."""
    bilan = {"offres": [], "entreprises": 0, "erreurs": 0}
    for i, e in enumerate([e for e in entreprises if e.get("ats")][:max_entreprises]):
        for a in e["ats"]:
            if i or bilan["entreprises"]:
                (dormir or time.sleep)(PAUSE_S)
            r = offres_de_l_entreprise(a, e.get("nom") or "", mode, session=session)
            bilan["entreprises"] += 1
            if r["erreur"]:
                bilan["erreurs"] += 1
                log(f"  ⚠️  {e.get('nom')} ({LIBELLES.get(a['type'], a['type'])}) : {r['erreur']}")
            elif r["offres"]:
                log(f"  {e.get('nom')} ({LIBELLES[a['type']]}) : {len(r['offres'])} offres du mode sur {r['publiees']}")
            bilan["offres"].extend(r["offres"])
    return bilan
