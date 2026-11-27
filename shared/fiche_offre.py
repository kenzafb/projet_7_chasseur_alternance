"""
shared/fiche_offre.py
=====================
Fiche d'une offre préparée sans IA (D225), à partir de son texte complet et
de ses champs structurés :

  - compétences et outils demandés (shared/referentiels/competences.txt :
    compétence ; synonymes ; famille) ;
  - correspondance avec le profil : trouvées, manquantes, en plus ;
  - missions principales : verbes d'action et leur objet (« développer des
    outils internes », « administrer les serveurs Linux ») ;
  - éléments déjà calculés ailleurs : code ROME, niveau, durée et début
    (stage), expérience exigée, distance, type de contrat ;
  - une note de 0 à 10 (NOTE : pondérations réglées sur la moitié
    « réglage » du banc seulement, scripts/banc_ia/regler_fiche.py).
La fiche n'archive rien et ne change aucune règle d'éligibilité.
"""

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

FICHIER = Path(__file__).resolve().parent / "referentiels" / "competences.txt"
# Familles qui ne disent rien du métier : affichées, sans poids dans la note
FAMILLES_TRANSVERSES = {"qualités", "langues", "bureautique"}

# Pondérations de la note (D225), réglées sur la moitié « réglage » du banc
# seulement (scripts/banc_ia/regler_fiche.py, 69 offres, grille de 264
# réglages) : couverture des compétences métier demandées, familles de
# l'offre que le profil a ou vise, décalage, nombre de compétences métier
# reconnues qui donne pleine confiance. Meilleur réglage : catégorie exacte
# 39,1 %, écart moyen 0,75 rang (réglage) ; les familles n'apportent rien.
NOTE = {"poids_couverture": 1.0, "poids_familles": 0.0, "decalage": 3, "competences_pleines": 8}


def normaliser(texte: str) -> str:
    t = unicodedata.normalize("NFKD", str(texte or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(t.replace("’", "'").split())


@lru_cache(maxsize=1)
def referentiel() -> tuple:
    """((compétence, famille, (motifs compilés)), ...)."""
    out = []
    for ligne in FICHIER.read_text(encoding="utf-8").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#"):
            continue
        parties = [p.strip() for p in ligne.split(";")]
        if len(parties) != 3:
            raise ValueError(f"{FICHIER.name} : ligne illisible « {ligne} »")
        nom, synonymes, famille = parties
        formes = {normaliser(nom)} | {normaliser(s) for s in synonymes.split("|") if s.strip()}
        motifs = tuple(re.compile(r"(?<![\w+#.])" + re.escape(f) + r"s?(?![\w+#])") for f in sorted(formes, key=len, reverse=True))
        out.append((nom, famille, motifs))
    return tuple(out)


def competences_dans(texte: str) -> list[tuple[str, str]]:
    """[(compétence, famille)] nommées par le texte, dans l'ordre du référentiel."""
    t = normaliser(texte)
    return [(nom, famille) for nom, famille, motifs in referentiel() if any(m.search(t) for m in motifs)]


def texte_offre(offre: dict) -> str:
    return f"{offre.get('titre') or ''}\n{offre.get('description') or ''}"


CHAMPS_PROFIL = ("formation", "experience", "niveau_etudes", "missions", "types_jobs_ok", "formation_apporte",
                 "langues", "paragraphe_perso", "etablissement", "disponibilite")
# Ce que la personne vise : missions (stage), types de jobs (job), ce que la formation apporte (alternance)
CHAMPS_VISES = ("missions", "types_jobs_ok", "formation_apporte")


def texte_profil(profil: dict, champs=CHAMPS_PROFIL) -> str:
    p = profil or {}
    morceaux = [str(p.get(c) or "") for c in champs]
    if champs is CHAMPS_PROFIL:
        morceaux.append(", ".join(p.get("competences") or []))
        for projet in p.get("projets") or []:
            morceaux += [str(projet.get("nom") or ""), str(projet.get("description") or "")]
    return "\n".join(morceaux)


# ─── Missions ─────────────────────────────────────────────────────────────────
VERBES = ("développer", "concevoir", "administrer", "maintenir", "assurer", "déployer", "tester", "analyser",
          "rédiger", "accueillir", "vendre", "préparer", "livrer", "nettoyer", "entretenir", "conduire", "gérer",
          "saisir", "accompagner", "installer", "configurer", "superviser", "sécuriser", "automatiser", "intégrer",
          "participer", "contribuer", "réaliser", "mettre en place", "suivre", "conseiller", "encaisser",
          "réceptionner", "contrôler", "surveiller", "animer", "former", "documenter", "optimiser", "migrer",
          "dépanner", "diagnostiquer", "traiter", "organiser", "planifier", "piloter", "coordonner", "cuisiner",
          "servir", "manutentionner", "charger", "trier", "classer", "renseigner", "orienter")
# Formes irrégulières à la 2e personne et au futur
FORMES = {"maintenir": ("maintiendrez", "maintenez"), "entretenir": ("entretiendrez", "entretenez"),
          "servir": ("servirez", "servez"), "suivre": ("suivrez", "suivez"), "conduire": ("conduirez", "conduisez"),
          "vendre": ("vendrez", "vendez"), "contribuer": ("contribuerez", "contribuez"),
          "accueillir": ("accueillerez", "accueillez"), "concevoir": ("concevrez", "concevez")}


def _forme_verbale(verbe: str) -> str:
    """Infinitif, futur et présent de la 2e personne du pluriel (« développer »,
    « développerez », « développez ») ; jamais un nom (« développement », « services »)."""
    v = normaliser(verbe)
    if " " in v:
        return rf"\b{re.escape(v)}\b"
    formes = {v, *map(normaliser, FORMES.get(verbe, ()))}
    if v.endswith("er"):
        formes |= {v[:-2] + "erez", v[:-2] + "ez"}
    elif v.endswith("ir"):
        formes |= {v[:-2] + "irez", v[:-2] + "issez"}
    return r"\b(?:" + "|".join(re.escape(f) for f in sorted(formes, key=len, reverse=True)) + r")\b"


@lru_cache(maxsize=1)
def _motif_missions() -> re.Pattern:
    return re.compile("|".join(_forme_verbale(v) for v in VERBES))


def missions(offre: dict, maximum: int = 6) -> list[str]:
    """Verbe d'action et son objet (8 mots au plus), lus dans les phrases et
    les puces de la description, sans doublon."""
    out, vus = [], set()
    texte = offre.get("description") or ""
    for morceau in re.split(r"[\n•·;]|(?<=[.!?])\s+", texte):
        brut = " ".join(morceau.split())
        n = normaliser(brut)
        m = _motif_missions().search(n)
        if not m or len(n) < 8:
            continue
        suite = n[m.start():].split()
        mission = " ".join(suite[:9]).rstrip(" ,:-")
        cle = " ".join(suite[:4])
        if cle not in vus:
            vus.add(cle)
            out.append(mission)
        if len(out) >= maximum:
            break
    return out


# ─── Fiche ────────────────────────────────────────────────────────────────────
def _elements(offre: dict, profil: dict, mode: str) -> dict:
    from shared.eligibilite import extraits_python
    from shared.exigences import experience_demandee
    ex = extraits_python(offre, profil or {}, mode)
    exp = experience_demandee(offre.get("description") or "")
    contrat = re.search(r"Type de contrat : ([^\n]+)", offre.get("description") or "")
    return {"code_rome": offre.get("code_rome") or "",
            "niveau": None if ex.get("niveau_requis") in (None, "non_precise") else
            {"niveau": ex["niveau_requis"], "exigence": ex.get("niveau_exigence")},
            "duree_mois": ex.get("duree_mois"), "debut": ex.get("date_debut_offre"),
            "experience": {"mois": exp[0], "texte": exp[1]} if exp else None,
            "type_contrat": contrat.group(1).strip() if contrat else "",
            "distance": (offre.get("distance") or {}).get("texte") if isinstance(offre.get("distance"), dict) else None}


def fiche(offre: dict, profil: dict, mode: str) -> dict:
    """Fiche de l'offre pour ce profil (voir le module)."""
    demandees = competences_dans(texte_offre(offre))
    du_profil = competences_dans(texte_profil(profil))
    visees = {f for _, f in competences_dans(texte_profil(profil, CHAMPS_VISES))}
    noms_profil = {n for n, _ in du_profil}
    noms_offre = {n for n, _ in demandees}
    metier = [(n, f) for n, f in demandees if f not in FAMILLES_TRANSVERSES]
    trouvees = [n for n, _ in demandees if n in noms_profil]
    manquantes = [n for n, _ in demandees if n not in noms_profil]
    en_plus = [n for n, f in du_profil if n not in noms_offre and f not in FAMILLES_TRANSVERSES]
    familles_offre = {f for _, f in metier}
    familles_profil = {f for _, f in du_profil} | visees
    # Poste à éviter : une compétence du titre nommée dans ce que le profil veut éviter
    a_eviter = {n for n, _ in competences_dans(texte_profil(profil, ("criteres_eviter", "types_jobs_eviter")))}
    evitee = sorted(a_eviter & {n for n, f in competences_dans(offre.get("titre") or "") if f not in FAMILLES_TRANSVERSES})
    couverture = (sum(1 for n, _ in metier if n in noms_profil) / len(metier)) if metier else 0.0
    familles = (len(familles_offre & familles_profil) / len(familles_offre)) if familles_offre else 0.0
    return {
        "competences": {"demandees": [n for n, _ in demandees], "trouvees": trouvees, "manquantes": manquantes,
                        "en_plus": en_plus[:8]},
        "familles": {"offre": sorted(familles_offre), "profil": sorted(familles_profil & familles_offre)},
        "missions": missions(offre),
        "elements": _elements(offre, profil, mode),
        "a_eviter": evitee,
        "mesures": {"couverture": round(couverture, 3), "familles": round(familles, 3),
                    "competences_metier": len(metier)},
        "note": 1 if evitee else note(couverture, familles, bool(metier), nombre=len(metier)),
    }


def note(couverture: float, familles: float, a_des_competences: bool, reglage: dict | None = None,
         nombre: int | None = None) -> int:
    """Note de 0 à 10 : décalage + (10 - décalage) x (couverture et familles
    pondérées) x confiance (nombre de compétences métier reconnues sur
    competences_pleines, 1 au plus) ; une offre sans aucune compétence
    métier reconnue a 3 au moins (rien ne permet de juger : Faible)."""
    r = reglage or NOTE
    if not a_des_competences:
        return round(max(r["decalage"], 3))
    s = r["poids_couverture"] * couverture + r["poids_familles"] * familles
    s *= min(1.0, nombre / r["competences_pleines"]) if nombre is not None else 1.0
    return max(0, min(10, round(r["decalage"] + (10 - r["decalage"]) * s)))


def categorie_de_la_note(n: int) -> str:
    """Mêmes seuils que le banc (scripts/banc_ia/commun.categorie_du_resultat)."""
    return "Hors sujet" if n <= 2 else "Très bien" if n >= 9 else "Bien" if n >= 7 else "Moyen" if n >= 5 else "Faible"


def texte_pour_le_jugement(f: dict) -> str:
    """Fiche écrite pour le prompt de jugement (variante C du banc, D225)."""
    c = f["competences"]
    lignes = [f"Compétences demandées que le profil a : {', '.join(c['trouvees']) or 'aucune reconnue'}",
              f"Compétences demandées absentes du profil : {', '.join(c['manquantes']) or 'aucune reconnue'}",
              f"Missions principales : {' ; '.join(f['missions']) or 'non lues'}",
              f"Note préparée sans IA : {f['note']}/10"]
    return "\n".join(f"- {l}" for l in lignes)
