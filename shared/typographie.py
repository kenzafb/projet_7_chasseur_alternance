"""
shared/typographie.py
=====================
Typographie française des textes produits par le Chasseur (D222), sans IA :
paragraphe de lettre, lettre assemblée, objet et corps de l'email.

  - espace insécable (U+00A0) avant « : », « ; », « ! », « ? » quand ils
    terminent une phrase ou une partie de phrase (suivis d'une espace, d'un
    retour à la ligne ou de la fin), et à l'intérieur des guillemets « » ;
  - guillemets droits "…" remplacés par « … », par paires (un guillemet
    seul reste tel quel) ;
  - apostrophe droite entre deux lettres remplacée par l'apostrophe
    typographique (\u2019) ;
  - espaces répétées réduites à une seule, retours à la ligne gardés.
Jamais dans une adresse email, une URL, un code entre accents graves, une
balise {…}, ni dans « 14:30 » ou « C++ » : ces passages sont mis à l'abri
avant la correction puis remis tels quels.
"""

import re

NBSP = "\u00a0"
APOSTROPHE = "\u2019"

# Passages jamais modifiés
_ABRI = re.compile(
    r"`[^`\n]*`"                                         # code entre accents graves
    r"|\{[^{}\n]*\}"                                     # balise de lettre ou de mail
    r"|\b(?:https?://|www\.)[^\s<>«»\"]*[^\s<>«»\".,;:!?)]"   # URL, sans la ponctuation qui la suit
    r"|[\w.+'\u2019-]+@[\w-]+(?:\.[\w-]+)+"                   # adresse email
    r"|\b[A-Za-z][\w+.-]*:[\w/+-]+",                     # mailto:x, schéma:valeur, clé:valeur sans espace
    re.I)
_JETON = "\ue000{}\ue001"                                # zone d'usage privé : absente des textes


def _mettre_a_l_abri(texte: str) -> tuple[str, list[str]]:
    gardes = []

    def garder(m):
        gardes.append(m.group(0))
        return _JETON.format(len(gardes) - 1)
    return _ABRI.sub(garder, texte), gardes


def _remettre(texte: str, gardes: list[str]) -> str:
    return re.sub("\ue000(\\d+)\ue001", lambda m: gardes[int(m.group(1))], texte)


def _guillemets_droits(ligne: str) -> str:
    """"mot" -> « mot », par paires dans la ligne ; nombre impair : inchangée."""
    if ligne.count('"') % 2:
        return ligne
    return re.sub(r'"\s*([^"\n]*?)\s*"', lambda m: f"«{NBSP}{m.group(1)}{NBSP}»", ligne)


def typographier(texte: str) -> str:
    """Texte corrigé (voir le module) ; None ou vide : rendu tel quel."""
    if not texte:
        return texte
    t, gardes = _mettre_a_l_abri(texte)
    lignes = []
    for ligne in t.split("\n"):
        ligne = _guillemets_droits(ligne)
        # Apostrophe droite entre deux lettres
        ligne = re.sub(r"(?<=[A-Za-zÀ-ÿ])'(?=[A-Za-zÀ-ÿ])", APOSTROPHE, ligne)
        # Guillemets français : une seule espace insécable à l'intérieur
        ligne = re.sub(r"«[ \t\u00a0\u202f]*", f"«{NBSP}", ligne)
        ligne = re.sub(r"[ \t\u00a0\u202f]*»", f"{NBSP}»", ligne)
        # Ponctuation haute : espace (ordinaire ou absente) remplacée par une insécable,
        # seulement en fin de phrase ou de partie de phrase (pas « 14:30 »)
        ligne = re.sub(r"(?<=[^\s\d(«\u00a0:;!?])[ \t\u202f]*([:;!?]+)(?=\s|$|»|\))", lambda m: NBSP + m.group(1), ligne)
        ligne = re.sub(r"(?<=\d)[ \t\u202f]+([;!?]+)(?=\s|$)", lambda m: NBSP + m.group(1), ligne)
        ligne = re.sub(r"(?<=\d)[ \t\u202f]+(:)(?=\s|$)", lambda m: NBSP + m.group(1), ligne)
        # Espaces répétées (insécable comprise) : une seule, l'insécable l'emporte
        ligne = re.sub(r"[ \t]*\u00a0[ \t\u00a0]*", NBSP, ligne)
        ligne = re.sub(r"(?<=\S)[ \t]{2,}", " ", ligne)
        lignes.append(ligne.rstrip(" \t"))
    return _remettre("\n".join(lignes), gardes)
