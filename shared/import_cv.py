"""
shared/import_cv.py
===================
Import d'un CV dans le profil du mode (D255).

1. Texte du CV, sans IA : PDF par pdftotext (poppler, déjà requis par la
   chaîne PDF du système), DOCX lu directement (zip + XML), sans nouvelle
   dépendance. Le fichier n'est jamais écrit sur le disque ni en base.
2. L'IA locale range ce texte en JSON validé (ProfilDuCV) : formation,
   expériences, compétences, langues, en recopiant le CV.
3. Anti-invention, sans IA : chaque élément proposé doit être écrit dans le
   CV, mot pour mot (shared.anti_invention.present) ; sinon il est écarté
   et montré comme tel, avec les mots absents.
4. Propositions champ par champ, avec la valeur actuelle : rien n'est
   enregistré sans validation (appliquer(), appelé par la page).

Champs proposés selon le mode, là où la page Profil les montre :
formation (alternance, stage ; pas en job), expérience et compétences
(tous), langues (alternance « Langues », job « Atouts » ; pas en stage).
"""

import ipaddress
import re
import subprocess
import zipfile
from io import BytesIO
from urllib.parse import urlsplit
from xml.etree import ElementTree

from pydantic import Field, field_validator

from shared.anti_invention import normaliser, present
from shared.erreurs import ErreurUtilisateur
from shared.schemas_ia import _Reponse

TAILLE_MAX = 5 * 1024 * 1024            # comme une pièce jointe
XML_MAX = 20 * 1024 * 1024              # document.xml décompressé (archive piégée)
PAGES_MAX = 10
LONGUEUR_MAX = 20000                    # caractères envoyés à l'IA
LONGUEUR_MIN = 80                       # en dessous : PDF scanné ou vide
DELAI_PDFTOTEXT_S = 30

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# Champ -> modes où la page Profil l'affiche (et son libellé dans ce mode)
LIBELLES = {
    "formation": {"alternance": "Formation", "stage": "Formation"},
    "experience": {"alternance": "Expérience", "stage": "Expérience", "job": "Expérience"},
    "competences": {"alternance": "Compétences", "stage": "Compétences", "job": "Compétences"},
    "langues": {"alternance": "Langues", "job": "Atouts"},
}
# Mots outils qui ne prouvent rien : leur absence du CV n'écarte pas un élément
MOTS_OUTILS = {"de", "du", "des", "d", "en", "et", "a", "au", "aux", "le", "la", "les", "l", "un", "une", "pour",
               "avec", "chez", "sur", "dans", "par", "ou", "of", "and", "the", "in", "at", "to", "for"}


class ProfilDuCV(_Reponse):
    """Ce que dit le CV, rangé par l'IA ; chaque élément recopié du CV."""
    formation: list[str] = Field(description="Une ligne par diplôme ou formation, recopiée du CV "
                                             "(diplôme, établissement, années)")
    experiences: list[str] = Field(description="Une ligne par expérience, recopiée du CV "
                                               "(poste, entreprise, dates, missions)")
    competences: list[str] = Field(description="Une compétence, un outil ou un langage par élément, "
                                               "écrit comme dans le CV")
    langues: list[str] = Field(description="Une langue par élément, avec son niveau s'il est écrit dans le CV")

    @field_validator("formation", "experiences", "competences", "langues")
    @classmethod
    def _sans_vides(cls, valeurs):
        return [" ".join(v.split()) for v in valeurs if isinstance(v, str) and v.strip()]


# ─── 1. Texte du CV ──────────────────────────────────────────────────────────

def _texte_pdf(contenu: bytes) -> str:
    try:
        r = subprocess.run(["pdftotext", "-enc", "UTF-8", "-l", str(PAGES_MAX), "-", "-"], input=contenu,
                           capture_output=True, timeout=DELAI_PDFTOTEXT_S, check=False)
    except FileNotFoundError:
        raise ErreurUtilisateur("Lecture des PDF indisponible : installe poppler-utils (pdftotext).") from None
    except subprocess.TimeoutExpired:
        raise ErreurUtilisateur("PDF trop long à lire.") from None
    if r.returncode != 0:
        raise ErreurUtilisateur("PDF illisible (protégé par un mot de passe ou abîmé).")
    return r.stdout.decode("utf-8", "replace")


def _texte_docx(contenu: bytes) -> str:
    try:
        with zipfile.ZipFile(BytesIO(contenu)) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > XML_MAX:
                raise ErreurUtilisateur("Document Word trop volumineux.")
            racine = ElementTree.fromstring(z.read(info))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError):
        raise ErreurUtilisateur("Document Word illisible (seul le format .docx est lu).") from None
    lignes = []
    for p in racine.iter(f"{W}p"):
        morceaux = []
        for e in p.iter():
            if e.tag == f"{W}t":
                morceaux.append(e.text or "")
            elif e.tag == f"{W}tab":
                morceaux.append("\t")
            elif e.tag in (f"{W}br", f"{W}cr"):
                morceaux.append("\n")
        lignes.append("".join(morceaux))
    return "\n".join(lignes)


def extraire_texte(nom_fichier: str, contenu: bytes) -> str:
    """Texte du CV (PDF ou DOCX), espaces resserrés ; ErreurUtilisateur sinon."""
    if len(contenu) > TAILLE_MAX:
        raise ErreurUtilisateur("Fichier trop volumineux (5 Mo au plus).")
    extension = (nom_fichier or "").lower().rsplit(".", 1)[-1]
    if extension == "pdf" and contenu.startswith(b"%PDF"):
        texte = _texte_pdf(contenu)
    elif extension == "docx" and contenu.startswith(b"PK"):
        texte = _texte_docx(contenu)
    else:
        raise ErreurUtilisateur("Choisis un CV en PDF ou en Word (.docx).")
    texte = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", texte)   # dont le saut de page de pdftotext
    texte = "\n".join(" ".join(l.split()) for l in texte.splitlines())
    texte = re.sub(r"\n{3,}", "\n\n", texte).strip()
    if len(texte) < LONGUEUR_MIN:
        raise ErreurUtilisateur("Presque aucun texte dans ce CV : un PDF scanné (image) ne peut pas être lu.")
    return texte


# ─── 2. Rangement par l'IA locale ────────────────────────────────────────────

def ia_locale(url: str) -> bool:
    """Serveur d'IA sur cette machine ou le réseau local : le CV ne sort pas.
    Un nom sans point (service « ollama » de compose, D272) ne peut pas
    désigner un serveur d'Internet : local aussi."""
    hote = (urlsplit(url).hostname or "").lower()
    if hote in ("localhost", "") or hote.endswith(".local") or hote.endswith(".localhost"):
        return True
    if "." not in hote and ":" not in hote:
        return True
    try:
        ip = ipaddress.ip_address(hote)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local


CONSIGNE = (
    "Tu ranges le texte d'un CV dans quatre listes : formation, experiences, competences, langues.\n"
    "Règles :\n"
    "- Recopie les mots du CV. Ne reformule pas, ne traduis pas, ne résume pas, n'ajoute rien.\n"
    "- Une rubrique absente du CV : liste vide. N'invente ni diplôme, ni entreprise, ni date, ni niveau.\n"
    "- formation : une ligne par diplôme ou formation (diplôme, établissement, années).\n"
    "- experiences : une ligne par expérience (poste, entreprise, dates, puis les missions).\n"
    "- competences : un outil, un langage ou une compétence par élément, écrit comme dans le CV.\n"
    "- langues : une langue par élément, avec son niveau seulement s'il est écrit.\n"
    "- Les coordonnées (adresse, téléphone, email) ne vont dans aucune liste."
)


def ranger(texte_cv: str) -> ProfilDuCV:
    """Le CV rangé par l'IA locale (usage « cv ») ; refusé si le serveur
    d'IA configuré n'est pas local. Erreurs de shared.ia transmises."""
    from shared.config import ia_base_url
    from shared.ia import appeler_structure
    if not ia_locale(ia_base_url()):
        raise ErreurUtilisateur("Import du CV réservé à une IA locale : le serveur d'IA configuré est distant.")
    messages = [{"role": "system", "content": CONSIGNE},
                {"role": "user", "content": f"Texte du CV :\n<<<\n{texte_cv[:LONGUEUR_MAX]}\n>>>"}]
    return appeler_structure(messages, ProfilDuCV, usage="cv", temperature=0)


# ─── 3. Anti-invention ───────────────────────────────────────────────────────

def mots_absents(element: str, cv_norm: str) -> list[str]:
    """Mots de l'élément qui ne sont pas écrits dans le CV (vide : tout y est)."""
    absents = []
    for brut in re.findall(r"[\w+#.'’/-]+", element):
        mot = brut.strip(".,;:!?'’/-")
        n = normaliser(mot)
        if not n or n in MOTS_OUTILS or (len(n) < 2 and not n.isdigit()):
            continue
        if not present(mot, cv_norm) and mot not in absents:
            absents.append(mot)
    return absents


def trier(elements: list[str], cv_norm: str) -> tuple[list[str], list[dict]]:
    """(gardés, écartés [{"texte", "absents"}]), sans doublon."""
    gardes, ecartes, vus = [], [], set()
    for e in elements:
        cle = normaliser(e)
        if cle in vus:
            continue
        vus.add(cle)
        if absents := mots_absents(e, cv_norm):
            ecartes.append({"texte": e, "absents": absents})
        else:
            gardes.append(e)
    return gardes, ecartes


# ─── 4. Propositions et validation ───────────────────────────────────────────

def _en_texte(champ: str, mode: str, elements: list[str]) -> str:
    if not elements:
        return ""
    if champ == "langues":
        return ", ".join(elements)
    if champ == "formation" and mode == "stage":     # champ d'une ligne dans le mode stage
        return " ; ".join(elements)
    return "\n".join(f"- {e}" for e in elements)


def propositions(rangement: ProfilDuCV, texte_cv: str, profil: dict, mode: str) -> list[dict]:
    """[{"champ", "libelle", "actuel", "propose", "ecartes"}] des champs du
    mode ; compétences : "propose" est la liste des NOUVELLES (absentes du
    profil), "actuel" la liste actuelle."""
    cv_norm = normaliser(texte_cv)
    sources = {"formation": rangement.formation, "experience": rangement.experiences,
               "competences": rangement.competences, "langues": rangement.langues}
    out = []
    for champ, libelles in LIBELLES.items():
        if mode not in libelles:
            continue
        gardes, ecartes = trier(sources[champ], cv_norm)
        if champ == "competences":
            actuelles = [c for c in (profil.get("competences") or []) if isinstance(c, str)]
            deja = {normaliser(c) for c in actuelles}
            out.append({"champ": champ, "libelle": libelles[mode], "actuel": actuelles,
                        "propose": [c for c in gardes if normaliser(c) not in deja], "ecartes": ecartes})
        else:
            out.append({"champ": champ, "libelle": libelles[mode], "actuel": profil.get(champ) or "",
                        "propose": _en_texte(champ, mode, gardes), "ecartes": ecartes})
    return out


def a_enregistrer(choix: dict, profil: dict, mode: str) -> dict:
    """Ce que la personne a validé -> données pour sauvegarder_profil.
    choix : {"formation"|"experience"|"langues": texte final (relu et
    modifiable dans la page), "competences": [compétences à AJOUTER]}.
    Un champ que le mode ne montre pas : ErreurUtilisateur, rien n'est écrit."""
    donnees = {}
    for champ, valeur in (choix or {}).items():
        if mode not in LIBELLES.get(champ, {}):
            raise ErreurUtilisateur(f"Champ « {champ} » non importable dans ce mode.")
        if champ == "competences":
            if not isinstance(valeur, list):
                raise ErreurUtilisateur("Compétences : une liste est attendue.")
            liste = [c for c in (profil.get("competences") or []) if isinstance(c, str)]
            deja = {normaliser(c) for c in liste}
            for c in valeur:
                c = " ".join(str(c).split())[:100]
                if c and normaliser(c) not in deja:
                    deja.add(normaliser(c))
                    liste.append(c)
            donnees["competences"] = liste
        else:
            donnees[champ] = str(valeur or "")[:LONGUEUR_MAX].strip()
    return donnees
