"""
shared/anti_invention.py
========================
Contrôle du paragraphe de lettre rédigé par l'IA (D221), sans IA : chaque
entreprise, outil, langage ou compétence qu'il cite doit exister dans le
profil (compétences, expérience, projets, formation, ce qu'elle vise,
lettre type).

Deux sortes d'inventions :
  - « absent » : terme cité ni dans le profil, ni dans l'offre (une
    entreprise, un outil, un diplôme sortis de nulle part) ;
  - « attribué » : terme de l'offre seulement, que la personne s'attribue
    (« ma maîtrise de React », « mon expérience en SQL ») alors que son
    profil ne le dit pas. Le paragraphe a le droit de citer l'offre : « la
    mission sur React m'attire » passe.
Termes repérés : ceux de shared/referentiels/termes_techniques.txt (en
minuscules aussi), sigles (SQL, BTS), mots à chiffre ou à signe (C++, C#,
Node.js, Python3), casse mixte (JavaScript), noms propres (majuscule hors
début de phrase), sauf mots courants (MOTS_COURANTS).
"""

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

FICHIER_TERMES = Path(__file__).resolve().parent / "referentiels" / "termes_techniques.txt"

# Mots à majuscule qui ne sont ni une entreprise ni un outil
MOTS_COURANTS = {
    "madame", "monsieur", "je", "j", "mon", "ma", "mes", "votre", "vos", "cette", "ce", "ces", "le", "la",
    "les", "l", "un", "une", "en", "et", "france", "europe", "ile-de-france", "idf", "paris",
    "janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre", "octobre",
    "novembre", "decembre", "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche",
    "h/f", "f/h", "cdi", "cdd",
}
# Phrases où la personne s'attribue ce qu'elle cite
REVENDICATION = re.compile(
    r"\b(ma[iî]trise|ma[iî]trise[rz]?|connais|connaissances?|pratique|exp[ée]riences?|comp[ée]tences?|acquis|"
    r"utilis[ée]e?s?|d[ée]velopp[ée]e?s?|travaill[ée]|r[ée]alis[ée]e?s?|savoir-faire|form[ée]e?|ai\s+appris|"
    r"sais)\b", re.I)
# ... sauf si elle dit vouloir l'apprendre
APPRENTISSAGE = re.compile(r"\b(d[ée]couvrir|apprendre|me\s+former|m['’]initier|m['’]exercer|explorer|"
                           r"monter\s+en\s+comp[ée]tences?|progresser)\b", re.I)
SIGNES = re.compile(r"(?<![\w])(?:[A-Za-zÀ-ÿ][\w]*(?:[+#]+|\.[A-Za-z]{2,}|\d+[\w]*)|\.[A-Za-z]{2,}|"
                    r"[A-Z]{2,}[A-Za-z]*|[a-z]+[A-Z][\w]*|[A-ZÀ-Ý][\wÀ-ÿ'’-]+)")


def normaliser(texte: str) -> str:
    t = unicodedata.normalize("NFKD", str(texte or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(t.replace("’", "'").split())


@lru_cache(maxsize=1)
def termes_connus() -> tuple[str, ...]:
    lignes = FICHIER_TERMES.read_text(encoding="utf-8").splitlines()
    return tuple(sorted({normaliser(l) for l in lignes if l.strip() and not l.startswith("#")}, key=len, reverse=True))


def _phrases(texte: str) -> list[str]:
    return [p for p in re.split(r"(?<=[.!?])\s+", (texte or "").strip()) if p]


def _motif(terme_norm: str) -> re.Pattern:
    return re.compile(r"(?<![\w+#.])" + re.escape(terme_norm) + r"s?(?![\w+#])")


def _formes_serrees(source_norm: str) -> set[str]:
    """Mots de la source sans point ni tiret, et chaque paire de mots voisins
    collés (« power bi » -> « powerbi »)."""
    mots = [re.sub(r"[.\-]", "", m) for m in re.split(r"[^\w+#.\-]+", source_norm) if m]
    return set(mots) | {a + b for a, b in zip(mots, mots[1:])}


def present(terme: str, source_norm: str) -> bool:
    """Terme écrit dans la source normalisée : mot entier, au singulier ou au
    pluriel en s, ou sans point, tiret ni espace (« nodejs », « power bi »).
    Jamais un morceau de mot (« java » n'est pas dans « javascript »)."""
    t = normaliser(terme).strip(".,;:!?'\"()")
    if not t:
        return True
    formes = {t} | ({t[:-1]} if len(t) > 3 and t.endswith("s") else set())
    if any(_motif(f).search(source_norm) for f in formes):
        return True
    serrees = _formes_serrees(source_norm)
    return any(len(f) >= 3 and (re.sub(r"[.\-\s]", "", f) in serrees or re.sub(r"[.\-\s]", "", f) + "s" in serrees)
               for f in formes)


def termes_cites(paragraphe: str) -> list[str]:
    """Termes du paragraphe susceptibles d'être une entreprise, un outil, un
    langage ou une compétence, dans l'ordre, sans doublon."""
    vus, out = set(), []

    def ajouter(t):
        t = t.strip(".,;:!?'\"()’")
        n = normaliser(t)
        if t and n not in vus and n not in MOTS_COURANTS and len(n) >= 2:
            vus.add(n)
            out.append(t)

    norm = normaliser(paragraphe)
    for terme in termes_connus():
        if _motif(terme).search(norm):
            # Écrit comme dans le paragraphe (« React », pas « react ») quand on l'y retrouve
            m = re.search(r"(?<![\w+#.])" + re.escape(terme) + r"(?![\w+#])", paragraphe, re.I)
            ajouter(m.group(0) if m else terme)
    for phrase in _phrases(paragraphe):
        mots = phrase.split()
        premier = mots[0] if mots else ""
        for m in SIGNES.finditer(phrase):
            t = m.group(0)
            # Mot ordinaire en tête de phrase : la majuscule n'en fait pas un nom propre
            if m.start() == 0 and t == premier.strip(".,;:!?") and re.fullmatch(r"[A-ZÀ-Ý][a-zà-ÿ'’-]*", t):
                continue
            if re.fullmatch(r"[A-ZÀ-Ý][a-zà-ÿ'’-]+", t) and normaliser(t) in MOTS_COURANTS:
                continue
            ajouter(t)
    # Un terme contenu dans un terme plus long déjà relevé (« node » dans « node.js ») n'est pas recompté
    return [t for t in out if not any(normaliser(t) != normaliser(u) and _motif(normaliser(t)).search(normaliser(u))
                                       for u in out)]


def est_technique(terme: str) -> bool:
    """Outil, langage ou compétence : terme du référentiel, sigle, mot à
    chiffre ou à signe, casse mixte ; un simple nom propre ne l'est pas."""
    return (normaliser(terme) in termes_connus()
            or not re.fullmatch(r"[A-ZÀ-Ý][a-zà-ÿ'’-]+", terme))


# Mots au plus entre ce qui revendique et le terme : « mon expérience en
# administration système et en développement full-stack » (6), « React, que je maîtrise » (3)
MOTS_APRES, MOTS_AVANT = 8, 3


def revendique(terme: str, phrase: str) -> bool:
    """La phrase attribue le terme à la personne : un mot qui revendique
    (REVENDICATION) juste avant le terme, ou juste après, et aucun mot
    d'apprentissage (APPRENTISSAGE) dans la phrase."""
    if APPRENTISSAGE.search(phrase):
        return False
    mots = [normaliser(m) for m in re.findall(r"[\w+#.'’/-]+", phrase)]
    t = normaliser(terme)
    places = [i for i, m in enumerate(mots) if present(t, m.strip(".,;:!?"))]
    revendications = [i for i, m in enumerate(mots) if REVENDICATION.fullmatch(m.strip(".,;:!?"))]
    return any(0 < p - r <= MOTS_APRES or 0 < r - p <= MOTS_AVANT for p in places for r in revendications)


def texte_du_profil(profil: dict, lettre_type: str = "") -> str:
    """Ce que le profil dit de la personne : compétences, expérience,
    projets, formation, ce qu'elle vise, lettre type."""
    p = profil or {}
    morceaux = [", ".join(p.get("competences") or []), p.get("experience"), p.get("formation"),
                p.get("formation_apporte"), p.get("niveau_etudes"), p.get("etablissement"), p.get("missions"),
                p.get("types_jobs_ok"), p.get("langues"), p.get("paragraphe_perso"), p.get("niveau_vise"),
                lettre_type or p.get("lettre_type")]
    for projet in p.get("projets") or []:
        morceaux += [projet.get("nom"), projet.get("description"), projet.get("url")]
    for d in ((p.get("recherche") or {}).get("experience_domaines") or []):
        if isinstance(d, dict):
            morceaux.append(d.get("domaine"))
    morceaux += list((p.get("recherche") or {}).get("certifications") or [])
    return normaliser(" ".join(str(m) for m in morceaux if m))


def texte_de_l_offre(offre: dict) -> str:
    return normaliser(" ".join(str(offre.get(k) or "") for k in ("titre", "entreprise", "lieu", "description")))


def inventions(paragraphe: str, profil: dict, offre: dict, lettre_type: str = "") -> list[dict]:
    """[{"terme", "sorte": "absent" | "attribue"}] du paragraphe ; vide : rien d'inventé."""
    source_profil = texte_du_profil(profil, lettre_type)
    source_offre = texte_de_l_offre(offre)
    out = []
    for terme in termes_cites(paragraphe):
        if present(terme, source_profil):
            continue
        if not present(terme, source_offre):
            out.append({"terme": terme, "sorte": "absent"})
            continue
        # Terme de l'offre : inventé seulement si c'est un outil ou une compétence (pas
        # l'entreprise ni un autre nom propre) et qu'une phrase qui le cite le revendique
        if not est_technique(terme) or present(terme, normaliser(offre.get("entreprise") or "")):
            continue
        for phrase in _phrases(paragraphe):
            if revendique(terme, phrase):
                out.append({"terme": terme, "sorte": "attribue"})
                break
    return out


def message_refus(trouvees: list[dict]) -> str:
    absents = [f"« {t['terme']} »" for t in trouvees if t["sorte"] == "absent"]
    attribues = [f"« {t['terme']} »" for t in trouvees if t["sorte"] == "attribue"]
    parties = []
    if absents:
        parties.append(f"il cite {', '.join(absents)}, absent{'s' if len(absents) > 1 else ''} de ton profil et de l'offre")
    if attribues:
        parties.append(f"il t'attribue {', '.join(attribues)}, que ton profil ne mentionne pas")
    return ("Paragraphe refusé, même après un second essai : " + " ; ".join(parties) + ". Si c'est vrai, ajoute-le "
            "à ton profil (compétences, expérience ou projets) puis régénère ; sinon, écris le paragraphe toi-même.")
