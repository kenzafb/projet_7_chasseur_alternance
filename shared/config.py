"""
shared/config.py
================
Configuration centrale du projet.

Ce module charge le .env AVANT tout le reste : tout module qui lit une
variable d'environnement doit l'importer (directement ou via un autre
module du projet) pour que les valeurs du .env soient visibles.

Il expose aussi les chemins du projet (indépendants du dossier courant),
le serveur et les modèles d'IA, et la géographie de recherche (Île-de-France).
"""

import os
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

# ─── Racine du projet + .env ──────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent
# CHASSEUR_ENV_FILE permet aux tests de ne pas lire le vrai .env
load_dotenv(os.getenv("CHASSEUR_ENV_FILE", BASE_DIR / ".env"))

# ─── Chemins ──────────────────────────────────────────────────────────────────
def _dossier(variable: str, defaut: Path) -> Path:
    """Dossier lu dans l'environnement (D139) ; chemin relatif : depuis la
    racine du projet ; absent ou vide : le défaut."""
    valeur = os.getenv(variable, "").strip()
    if not valeur:
        return defaut
    chemin = Path(valeur).expanduser()
    return chemin if chemin.is_absolute() else BASE_DIR / chemin


# Données hors dépôt, réglables pour l'hébergement ou des essais (D139)
DATA_DIR        = _dossier("DATA_DIR", BASE_DIR / "data")
UPLOADS_DIR     = _dossier("UPLOADS_DIR", DATA_DIR / "uploads")
LETTRES_PDF_DIR = _dossier("LETTRES_PDF_DIR", DATA_DIR / "lettres_pdf")   # D197 : avec les autres données
VERROUS_DIR     = DATA_DIR / "verrous"   # verrous entre l'application et la campagne (D213)
QUOTAS_DIR      = DATA_DIR / "quotas"    # appels comptés par jour et par source (Jooble, D223)
LETTRES_PDF_ANCIEN = BASE_DIR / "lettres_pdf"                              # défaut avant D197

# Sauvegardes de la base faites par l'application (relevé, migration, D272).
# Rotation : les SAUVEGARDES_GARDEES dernières, plus les sauvegardes protégées
# (avant migration, avant restauration), jamais supprimées.
SAUVEGARDES_GARDEES = 14


def dossier_sauvegardes() -> Path:
    """SAUVEGARDES_DIR (conteneur : un volume à part de celui des données),
    sinon DATA_DIR/sauvegardes ; relu à chaque appel."""
    return _dossier("SAUVEGARDES_DIR", DATA_DIR / "sauvegardes")
TEMPLATES_DIR   = BASE_DIR / "templates"
STATIC_DIR      = BASE_DIR / "static"

def _chemin_sous(racine: Path, relatif: str) -> Path | None:
    """racine / relatif, ou None si relatif est vide ou sort de racine."""
    if not relatif:
        return None
    racine = racine.resolve()
    chemin = (racine / relatif).resolve()
    if not chemin.is_relative_to(racine):
        return None
    return chemin

def chemin_piece_jointe(relatif: str) -> Path | None:
    """Chemin absolu d'une pièce jointe stockée en base (relatif à UPLOADS_DIR).
    None si le chemin est vide ou sort du dossier des pièces jointes."""
    return _chemin_sous(UPLOADS_DIR, relatif)

def chemin_lettre_pdf(relatif: str) -> Path | None:
    """Chemin absolu d'une lettre PDF stockée en base (relatif à LETTRES_PDF_DIR).
    None si le chemin est vide ou sort du dossier des lettres."""
    return _chemin_sous(LETTRES_PDF_DIR, relatif)

# Base de données : DATABASE_URL du .env si présente, sinon la base SQLite
# conseillée par le README, DATA_DIR/chasseur_v2.db (une ligne
# "DATABASE_URL=" vide vaut absence). data/chasseur.db est l'ancienne base
# de la version mono-utilisateur : plus jamais prise par défaut (D139).
DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{DATA_DIR / 'chasseur_v2.db'}"

# Fuseau dans lequel les dates sont AFFICHÉES (elles sont stockées en UTC).
# Le fuseau du serveur n'intervient jamais.
FUSEAU_AFFICHAGE = os.getenv("FUSEAU_AFFICHAGE") or "Europe/Paris"

# ─── Sécurité ─────────────────────────────────────────────────────────────────
LONGUEUR_MIN_SECRET_KEY = 32

def secret_key() -> str:
    """Clé de signature des cookies de session. Pas de valeur de repli :
    absente ou trop courte, l'application refuse de démarrer."""
    cle = os.getenv("SECRET_KEY", "")
    if len(cle) < LONGUEUR_MIN_SECRET_KEY:
        raise RuntimeError(
            f"SECRET_KEY absente ou trop courte ({LONGUEUR_MIN_SECRET_KEY} caractères minimum). "
            "Génère-la avec : python -c \"import secrets; print(secrets.token_urlsafe(48))\" "
            "puis ajoute-la au .env.")
    return cle

def code_invitation() -> str:
    """Code exigé à l'inscription. Vide ou absent : inscriptions fermées.
    Relu à chaque appel, pour qu'un changement d'environnement suffise."""
    return os.getenv("CODE_INVITATION", "").strip()

# Cookie de session réservé à HTTPS : true en production, false en local (http)
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").strip().lower() in ("1", "true", "oui", "yes")


def proxy_de_confiance() -> str:
    """Adresses (IP ou réseaux, séparés par des virgules) du seul proxy dont
    l'application croit les en-têtes X-Forwarded-For et X-Forwarded-Proto
    (sécurité). Vide : aucun en-tête de proxy n'est cru, d'où qu'il vienne."""
    return ",".join(p.strip() for p in os.getenv("PROXY_DE_CONFIANCE", "").split(",") if p.strip())

# ─── Pipelines ────────────────────────────────────────────────────────────────
# Lignes de log gardées en mémoire par utilisateur (les plus anciennes sont jetées)
LOGS_MAX_PAR_UTILISATEUR = 200

# ─── Envoi de mails ───────────────────────────────────────────────────────────
# Plafond de mails envoyés par utilisateur et par jour (jour calendaire dans
# FUSEAU_AFFICHAGE), tous lancements et mails de test confondus, en plus de
# la limite par lancement. Surchargeable dans le .env.
PLAFOND_ENVOIS_JOUR = int(os.getenv("PLAFOND_ENVOIS_JOUR") or 50)
# Plafond par lancement du pipeline d'envoi (valeur maximale acceptée par la route)
LIMITE_ENVOIS_PAR_LANCEMENT = 50

# ─── Limites par lancement ────────────────────────────────────────────────────
# Choisies dans l'interface au moment de lancer. Valeur absente : défaut ;
# inférieure à 1 : 1 ; au-delà du plafond : ramenée au plafond (côté serveur).
LIMITES_LANCEMENT = {
    "offres":      {"defaut": 30,  "max": 500},    # offres ajoutées par une recherche, IA active (phase 7)
    "offres_sans_ia": {"defaut": 100, "max": 500}, # offres ajoutées par une recherche, ANALYSE_IA=false (D20)
    "analyses":    {"defaut": 30,  "max": 200},    # offres en attente analysées par lancement (D21, phase 7)
    "entreprises": {"defaut": 200, "max": 5000},   # nouvelles entreprises récupérées (Sirene)
    "scrapees":    {"defaut": 20,  "max": 200},    # entreprises dont on cherche le site et les emails
    "revalidations": {"defaut": 20, "max": 200},   # entreprises aux emails non validés repassées à l'IA
    "mails":       {"defaut": 10,  "max": LIMITE_ENVOIS_PAR_LANCEMENT},   # mails envoyés
}

def limite_lancement(cle: str, demandee) -> int:
    """Limite effective d'un lancement : défaut si absente, bornée à [1, plafond]."""
    regle = LIMITES_LANCEMENT[cle]
    if demandee is None:
        return regle["defaut"]
    return max(1, min(int(demandee), regle["max"]))

# ─── IA ───────────────────────────────────────────────────────────────────────
def analyse_ia_active() -> bool:
    """Interrupteur ANALYSE_IA du .env (vrai par défaut). Faux : aucun appel
    à l'IA nulle part ; offres laissées « non analysées », emails douteux
    laissés « non validés ». Relu à chaque appel."""
    valeur = os.getenv("ANALYSE_IA", "").strip().lower()
    return valeur not in ("0", "false", "non", "no", "off")

MESSAGE_IA_DESACTIVEE = "IA désactivée (ANALYSE_IA=false dans le .env) : aucun appel à l'IA."

def _reel(variable: str, defaut: float, minimum: float) -> float:
    try:
        return max(minimum, float(os.getenv(variable, "").strip() or defaut))
    except ValueError:
        return defaut

# Serveur d'IA. IA_API=ollama (défaut) : API native d'Ollama (POST /api/chat),
# la seule qui coupe la réflexion (« think ») et impose un schéma JSON
# (« format ») de façon documentée. IA_API=openai : format compatible OpenAI
# (POST /v1/chat/completions), pour un autre serveur. Tout est relu dans
# l'environnement à chaque appel (un changement du .env vaut au lancement suivant).
APIS_IA = ("ollama", "openai")
IA_BASE_URL_DEFAUT = {"ollama": "http://localhost:11434", "openai": "http://localhost:11434/v1"}

def ia_api() -> str:
    valeur = os.getenv("IA_API", "").strip().lower()
    return valeur if valeur in APIS_IA else "ollama"

def ia_base_url() -> str:
    """Racine du serveur ; pour l'API native, un « /v1 » final est retiré."""
    api = ia_api()
    url = (os.getenv("IA_BASE_URL", "").strip() or IA_BASE_URL_DEFAUT[api]).rstrip("/")
    if api == "ollama" and url.endswith("/v1"):
        url = url[:-3]
    return url

PLAFOND_DESCRIPTION = 20000


def ia_num_ctx() -> int:
    """Taille du contexte demandée à Ollama (options.num_ctx, défaut 8192) :
    le défaut d'Ollama peut tronquer en silence un prompt plus long."""
    return int(_reel("IA_NUM_CTX", 8192, 1024))

def ia_keep_alive() -> str:
    """Durée pendant laquelle Ollama garde le modèle chargé après un appel
    (keep_alive, défaut « 10m ») : évite de le recharger entre deux offres."""
    return os.getenv("IA_KEEP_ALIVE", "").strip() or "10m"

def ia_api_key() -> str:
    """Clé facultative (Ollama n'en demande pas), envoyée en « Bearer »."""
    return os.getenv("IA_API_KEY", "").strip()

# Modèle par usage : IA_MODELE_<USAGE> du .env, sinon le défaut de l'usage.
# Sur processeur, un seul modèle chargé à la fois (OLLAMA_MAX_LOADED_MODELS=1)
USAGES_IA = {
    "analyse":    "ministral-3:3b",   # notation des offres (critères bloquants en Python, D101)
    "lettre":     "ministral-3:8b",   # paragraphe des lettres de motivation
    "extraction": "ministral-3:3b",   # validation des emails douteux du scraper
    "reponses":   "ministral-3:8b",   # tri des réponses reçues et brouillons de réponse (D229)
    "cv":         "ministral-3:8b",   # rangement d'un CV importé dans le profil (D255)
}

def modele_ia(usage: str) -> str:
    """Modèle d'un usage, relu dans l'environnement à chaque appel."""
    return os.getenv(f"IA_MODELE_{usage.upper()}", "").strip() or USAGES_IA[usage]

def ia_delai_s() -> float:
    """Attente maximale d'une réponse (secondes, défaut 600). Sur processeur,
    une analyse prend une à deux minutes, plus le chargement du modèle."""
    return _reel("IA_DELAI_S", 600, 10)

# Attente maximale de l'ouverture de la connexion : au-delà, serveur injoignable
IA_DELAI_CONNEXION_S = 10

def ia_version_analyse() -> str:
    """Prompt d'analyse des offres : « v2 » (extraction puis jugement en un
    mot, D170, par défaut) ou « v1 » (un appel)."""
    return "v1" if os.getenv("IA_VERSION_ANALYSE", "").strip().lower() == "v1" else "v2"


def ia_longueur_description() -> int:
    """Plafond de sécurité de la description d'une offre envoyée à l'IA
    (défaut 20 000 caractères, D193) : les deux appels de l'analyse lisent
    la description entière ; le plafond ne coupe qu'un texte anormalement
    long, et le journalise."""
    return int(_reel("IA_LONGUEUR_DESCRIPTION", PLAFOND_DESCRIPTION, 200))

def ia_reflexion() -> bool:
    """Mode de réflexion des modèles qui en ont un (Qwen 3...) : coupé par
    défaut (IA_REFLEXION=false), il multiplie le temps de réponse sans
    améliorer un résultat aussi court."""
    return os.getenv("IA_REFLEXION", "").strip().lower() in ("1", "true", "oui", "yes")

# ─── Géographie (Île-de-France) ───────────────────────────────────────────────
# France Travail : code région INSEE de l'Île-de-France
FT_REGION = "11"

# Service d'adresses (D220) : points de départ du profil situés à
# l'enregistrement. api-adresse.data.gouv.fr relaie vers la Géoplateforme de
# l'IGN (data.geopf.fr/geocodage), même format ; GEOCODAGE_URL le remplace.
GEOCODAGE_URL_DEFAUT = "https://api-adresse.data.gouv.fr/search/"


def geocodage_url() -> str:
    return os.getenv("GEOCODAGE_URL", "").strip() or GEOCODAGE_URL_DEFAUT


# Temps de trajet en transports (D256) : calculateur Navitia de PRIM
# (Île-de-France Mobilités). Jeton : PRIM_API_KEY, jamais affiché ni écrit
# dans un journal ; sans jeton, la fonction est désactivée. Quota d'une
# clé nouvelle : 1 000 requêtes par jour et 5 par seconde selon les
# sources publiques (à vérifier dans « Ma consommation API ») : plafond
# par défaut 500 par jour.
PRIM_URL_DEFAUT = "https://prim.iledefrance-mobilites.fr/marketplace/v2/navitia/journeys"
PRIM_PLAFOND_JOUR_DEFAUT = 500


def prim_api_key() -> str:
    return os.getenv("PRIM_API_KEY", "").strip()


def prim_url() -> str:
    return os.getenv("PRIM_URL", "").strip() or PRIM_URL_DEFAUT


def prim_plafond_jour() -> int:
    return min(20000, int(_reel("PRIM_PLAFOND_JOUR", PRIM_PLAFOND_JOUR_DEFAUT, 0)))


# Jooble (D223) : 100 requêtes par jour et par clé (remise à zéro à minuit UTC,
# 429 au-delà) ; plafond de l'application 80 par jour pour garder une marge.
# Hôte jooble.org (D243) : fr.jooble.org répond 403 à l'API, même avec une clé valide
JOOBLE_URL_DEFAUT = "https://jooble.org/api/"
JOOBLE_PLAFOND_JOUR_DEFAUT = 80
# Lieux envoyés à Jooble (D246) : « Paris » ramène des offres situées ; « Île-de-France »
# ne ramenait que des offres « France », sans commune (mesures du 2026-12-02)
JOOBLE_LIEUX_DEFAUT = ["Paris"]


def jooble_cle() -> str:
    return os.getenv("JOOBLE_API_KEY", "").strip()


def jooble_url() -> str:
    return (os.getenv("JOOBLE_URL", "").strip() or JOOBLE_URL_DEFAUT).rstrip("/") + "/"


def jooble_lieux() -> list[str]:
    """Lieux de la recherche Jooble (JOOBLE_LIEUX, séparés par des virgules), défaut Paris."""
    lieux = [" ".join(x.split()) for x in os.getenv("JOOBLE_LIEUX", "").split(",") if x.strip()]
    return list(dict.fromkeys(lieux)) or list(JOOBLE_LIEUX_DEFAUT)


def jooble_plafond_jour() -> int:
    """Requêtes Jooble par jour au plus (défaut 80), jamais plus que les 100 de l'offre gratuite."""
    return min(100, int(_reel("JOOBLE_PLAFOND_JOUR", JOOBLE_PLAFOND_JOUR_DEFAUT, 0)))


# Boîte de réception (D229)
# Relance proposée d'une candidature spontanée sans réponse humaine après N jours ouvrés (D238)
try:
    RELANCE_JOURS = max(1, int(os.getenv("RELANCE_JOURS", "10")))
except ValueError:
    RELANCE_JOURS = 10
BOITE_FENETRE_JOURS = 90   # rattachement par domaine : réponse au plus 90 jours après l'envoi


def brouillons_gmail_actifs() -> bool:
    """Dépôt des brouillons de réponse dans Gmail (IMAP APPEND, une écriture
    dans la boîte) : coupé sauf BOITE_BROUILLONS_GMAIL=true, à poser à la main."""
    return os.getenv("BOITE_BROUILLONS_GMAIL", "").strip().lower() in ("1", "true", "oui", "yes")


def mode_dev() -> bool:
    """Mode développement (CHASSEUR_DEV=true) : documentation de l'API
    (/docs, /openapi.json) servie aux connectés ; coupé par défaut."""
    return os.getenv("CHASSEUR_DEV", "").strip().lower() in ("1", "true", "oui", "yes")


def libelles_gmail_actifs() -> bool:
    """Rangement Gmail au fil du relevé horaire (D250 : libellés Chasseur/...,
    archivage) : coupé sauf BOITE_LIBELLES_GMAIL=true, à poser à la main."""
    return os.getenv("BOITE_LIBELLES_GMAIL", "").strip().lower() in ("1", "true", "oui", "yes")


# Départements IDF (filtre des offres FT et LBA, calcul de la zone)
DEPTS_IDF             = {"75", "77", "78", "91", "92", "93", "94", "95"}
DEPTS_PETITE_COURONNE = {"92", "93", "94"}

# La Bonne Alternance : plusieurs centres à rayon réduit plutôt qu'un cercle
# de 60 km autour de Paris (qui débordait sur l'Oise et manquait l'est de la
# Seine-et-Marne). Rayon court là où les offres sont denses (plafond de 150
# résultats par source et par requête), plus large en grande couronne.
# Les cercles se chevauchent : résultats dédoublonnés. Rayons ramenés à
# parametres_lba.RAYON_MAX_KM. (nom, latitude, longitude, rayon en km)
LBA_CENTRES = [
    ("Paris",                 48.8566, 2.3522,  8),
    ("Nanterre",              48.8924, 2.2069, 10),
    ("Clamart",               48.8000, 2.2667, 10),
    ("Bobigny",               48.9077, 2.4397, 10),
    ("Créteil",               48.7904, 2.4556, 10),
    ("Versailles",            48.8049, 2.1204, 18),
    ("Cergy",                 49.0364, 2.0761, 20),
    ("Roissy",                49.0097, 2.5479, 20),
    ("Marne-la-Vallée",       48.8486, 2.6347, 18),
    ("Évry",                  48.6296, 2.4410, 20),
    ("Melun",                 48.5421, 2.6554, 20),
    ("Meaux",                 48.9601, 2.8788, 20),
    ("Coulommiers",           48.8130, 3.0840, 20),
    ("Provins",               48.5600, 3.2990, 25),
    ("Fontainebleau",         48.4047, 2.7016, 22),
    ("Nemours",               48.2667, 2.6970, 20),
    ("Étampes",               48.4346, 2.1615, 22),
    ("Rambouillet",           48.6440, 1.8300, 25),
    ("Mantes-la-Jolie",       48.9906, 1.7171, 25),
]

# Redécoupage d'un cercle au plafond (150 résultats) : sept cercles de rayon
# moitié, pas en dessous de ce rayon (km) ; au-delà, le cercle est signalé
LBA_RAYON_MIN_KM = 1
# Requêtes LBA au plus par recherche (redécoupages compris), environ 3 min
LBA_REQUETES_MAX = 300

# Nomenclature des codes NAF envoyés à Sirene (SPEC_SOURCES 4.3) : NAFRev2
# jusqu'au 31 décembre 2026, NAF2025 à partir du 1er janvier 2027 (décret
# 2025-736), jour de Paris. NOMENCLATURE_NAF du .env force l'une ou l'autre.
NOMENCLATURES_NAF = ("NAFRev2", "NAF2025")
DATE_BASCULE_NAF_2025 = date(2027, 1, 1)


def nomenclature_naf(aujourdhui: date | None = None) -> str:
    """NAFRev2 ou NAF2025, relue à chaque appel ; une valeur inconnue du
    .env est ignorée (défaut selon la date)."""
    forcee = os.getenv("NOMENCLATURE_NAF", "").strip()
    for nom in NOMENCLATURES_NAF:
        if forcee.lower() == nom.lower():
            return nom
    aujourdhui = aujourdhui or datetime.now(ZoneInfo(FUSEAU_AFFICHAGE)).date()
    return "NAF2025" if aujourdhui >= DATE_BASCULE_NAF_2025 else "NAFRev2"
