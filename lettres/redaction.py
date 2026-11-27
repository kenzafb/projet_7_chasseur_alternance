"""
lettres/redaction.py
============================
Lettre de motivation (D106) : la personne écrit sa lettre type dans son
profil, avec des balises ; l'IA (IA_MODELE_LETTRE) n'écrit que le
paragraphe personnalisé, affiché et modifiable avant d'être inséré.

Balises de la lettre type, remplacées en Python sauf {paragraphe} :
  {entreprise}          nom de l'entreprise de l'offre (inconnue : « votre entreprise »)
  {poste}               intitulé du poste
  {date}                date du jour, en toutes lettres
  {contact_entreprise}  bloc destinataire (nom de l'entreprise, puis lieu ;
                        inconnue : « À l'attention du service recrutement »)
  {portfolio}           lien du portfolio (carte Identité du profil)
  {paragraphe}          paragraphe rédigé par l'IA (ou à la main)
  {paragraphe_entreprise}  ancien nom de {paragraphe}, toujours accepté
Sans lettre type, ou sans {paragraphe} : message qui renvoie au profil,
aucune lettre générée en entier en secours.
"""

import re
import string

from database.dates import maintenant_affichage
from shared.erreurs import CHAMPS_IDENTITE, ErreurUtilisateur, exiger_profil
from shared.ia import appeler_structure
from shared.offres import DESTINATAIRE_INCONNU, ENTREPRISE_INCONNUE, INFO_DESTINATAIRE_INCONNU, \
    INFO_ENTREPRISE_INCONNUE, entreprise_connue
from shared.schemas_ia import ParagrapheIA
from shared.typographie import typographier

# Exemples de lettre type par mode, proposés dans le profil (bouton « Partir
# d'un exemple ») : génériques, sans date, sans diplôme, sans accord de genre.
# Ils ne servent jamais de lettre en secours.
LETTRES_PAR_DEFAUT = {
    "alternance": """\
{contact_entreprise}

Le {date}

Objet : Candidature en alternance, {poste}

Madame, Monsieur,

Actuellement en formation et à la recherche d'une alternance, je vous adresse ma candidature pour rejoindre {entreprise}.

{paragraphe}

Mon parcours et ma motivation m'amènent à vouloir mettre mes compétences au service de votre structure, dans le cadre de mon alternance. Avec sérieux, implication et l'envie d'apprendre, je m'investirai pleinement dans les missions qui me seront confiées.

Un entretien serait l'occasion de vous présenter mon parcours plus en détail.

Dans l'attente de votre retour, je vous prie d'agréer, Madame, Monsieur, mes salutations distinguées.
""",
    "job": """\
{contact_entreprise}

Le {date}

Objet : Candidature, {poste}

Madame, Monsieur,

Je vous adresse ma candidature pour le poste de {poste} chez {entreprise}.

{paragraphe}

Le sérieux, la ponctualité et l'esprit d'équipe guident ma façon de travailler, et je prends vite mes repères sur un nouveau poste comme avec de nouvelles consignes. Mes disponibilités figurent dans mon CV.

Un entretien serait l'occasion d'en parler plus en détail.

Dans l'attente de votre retour, je vous prie d'agréer, Madame, Monsieur, mes salutations distinguées.
""",
    "stage": """\
{contact_entreprise}

Le {date}

Objet : Candidature pour un stage, {poste}

Madame, Monsieur,

Actuellement en formation, je recherche un stage conventionné et vous adresse ma candidature pour rejoindre {entreprise}.

{paragraphe}

Ce stage serait l'occasion de mettre en pratique ce que j'apprends et de contribuer concrètement à vos projets, avec sérieux et l'envie d'apprendre. Les dates et la durée du stage figurent dans mon CV.

Un entretien serait l'occasion de vous présenter mon parcours plus en détail.

Dans l'attente de votre retour, je vous prie d'agréer, Madame, Monsieur, mes salutations distinguées.
""",
}


LONGUEUR_DESCRIPTION_LETTRE = 2000


def lettre_par_defaut(mode: str) -> str:
    """Exemple de lettre type du mode (proposé dans le profil, jamais utilisé seul)."""
    return LETTRES_PAR_DEFAUT.get(mode, LETTRES_PAR_DEFAUT["alternance"])


BALISES_LETTRE = ("entreprise", "poste", "date", "contact_entreprise", "paragraphe", "portfolio",
                  "paragraphe_entreprise")   # portfolio : profil, tous les modes (D125)
BALISES_PARAGRAPHE = ("paragraphe", "paragraphe_entreprise")
ALLER_AU_PROFIL = "Profil, section « Lettre de motivation type »"


class LettreTypeInvalide(ErreurUtilisateur):
    pass


def preparer_lettre_type(modele):
    """
    Vérifie une lettre type avant de l'utiliser avec str.format.
    Tolère les espaces dans les balises (« { poste } »), refuse toute autre
    accolade avec un message lisible (LettreTypeInvalide). Retourne le
    modèle normalisé.
    """
    modele = re.sub(r"\{\s*(" + "|".join(BALISES_LETTRE) + r")\s*\}", r"{\1}", modele)
    permises = ", ".join("{" + b + "}" for b in BALISES_LETTRE if b != "paragraphe_entreprise")
    try:
        champs = [(champ, spec, conv) for _, champ, spec, conv in string.Formatter().parse(modele)
                  if champ is not None]
    except ValueError:
        raise LettreTypeInvalide(
            "Ta lettre type contient une accolade { ou } isolée. "
            f"Seules les balises {permises} sont permises : corrige-la dans {ALLER_AU_PROFIL}.") from None
    for champ, spec, conv in champs:
        if champ not in BALISES_LETTRE or spec or conv:
            raise LettreTypeInvalide(
                f"Ta lettre type contient une balise inconnue : {{{champ}}}. "
                f"Seules {permises} sont permises : corrige-la dans {ALLER_AU_PROFIL}.")
    return modele


def exiger_lettre_type(profil: dict) -> str:
    """Lettre type du profil, vérifiée, avec la balise du paragraphe. Sinon
    LettreTypeInvalide (400) qui renvoie au profil, avant tout appel à l'IA."""
    modele = (profil.get("lettre_type") or "").strip()
    if not modele:
        raise LettreTypeInvalide(
            f"Écris d'abord ta lettre type dans {ALLER_AU_PROFIL}, avec {{paragraphe}} à l'endroit où "
            "doit aller le paragraphe personnalisé. L'IA n'écrit que ce paragraphe.")
    modele = preparer_lettre_type(modele)
    if not any("{" + b + "}" in modele for b in BALISES_PARAGRAPHE):
        raise LettreTypeInvalide(
            f"Ta lettre type n'a pas de balise {{paragraphe}} : ajoute-la dans {ALLER_AU_PROFIL}, "
            "à l'endroit où doit aller le paragraphe personnalisé.")
    return modele


def date_du_jour():
    mois = ["janvier", "février", "mars", "avril", "mai", "juin",
            "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
    today = maintenant_affichage()
    return f"{today.day} {mois[today.month - 1]} {today.year}"


def contact_entreprise(offre) -> str:
    """Bloc destinataire écrit en Python, le même dans la lettre et dans son
    PDF : nom de l'entreprise puis lieu ; entreprise inconnue : « À
    l'attention du service recrutement » (D138, remplace D108)."""
    # Typographie de la lettre (D222) : le même texte dans l'en-tête du PDF et dans la lettre
    if not entreprise_connue(offre):
        return typographier(DESTINATAIRE_INCONNU)
    return typographier("\n".join(x for x in ((offre.get("entreprise") or "").strip(),
                                               (offre.get("lieu") or "").strip()) if x))


def infos_lettre(offre, modele: str) -> list[str]:
    """Informations neutres à montrer avec la lettre d'une offre dont
    l'entreprise est inconnue, selon les balises de la lettre type (D138)."""
    if entreprise_connue(offre):
        return []
    infos = [INFO_DESTINATAIRE_INCONNU] if "{contact_entreprise}" in modele else []
    return infos + ([INFO_ENTREPRISE_INCONNUE] if "{entreprise}" in modele else [])


# Balises laissées dans la lettre quand l'information manque : le portfolio
# vide seulement (D125) ; l'entreprise inconnue a une formulation neutre (D138)
A_COMPLETER = {"portfolio": "Portfolio vide dans le profil (carte Identité), à compléter"}


def marqueurs_a_completer(lettre: str) -> list[str]:
    """Balises restées dans la lettre assemblée (portfolio vide)."""
    return [b for b in A_COMPLETER if "{" + b + "}" in (lettre or "")]


def sans_markdown(texte: str) -> str:
    """Retire la mise en forme markdown qu'un modèle glisse parfois dans la
    lettre : gras et italique (**, __, *, _), code (`), titres (#), puces en
    début de ligne, liens [texte](url) -> texte."""
    t = texte or ""
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"(\*\*|__)(.+?)\1", r"\2", t, flags=re.S)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", t, flags=re.S)
    t = re.sub(r"(?<!\w)_(?!\s)(.+?)(?<!\s)_(?!\w)", r"\1", t, flags=re.S)
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.M)
    t = re.sub(r"^\s*(?:[-*+•]|\d+[.)])\s+", "", t, flags=re.M)
    t = t.replace("`", "").replace("*", "")
    return "\n".join(" ".join(l.split()) for l in t.splitlines()).strip()


def nettoyer_paragraphe(texte: str) -> str:
    """Paragraphe d'un seul bloc, sans markdown, sans tiret cadratin ni
    demi-cadratin (remplacés par une virgule), sans esperluette (« et »)."""
    t = sans_markdown(texte)
    t = re.sub(r"\s*[—–]\s*", ", ", t)
    t = re.sub(r"\s*&\s*", " et ", t)
    t = re.sub(r",\s*,", ",", t)
    return " ".join(t.split())


# ─── Prompt du paragraphe, écrit pour un petit modèle local ──────────────────
POSTE_PAR_MODE = {"alternance": "une alternance", "job": "un job", "stage": "un stage"}


def _court(texte, n=200):
    return " ".join(str(texte or "").split())[:n]


def ce_qui_est_vise(profil, mode="alternance") -> str:
    """Ce que la personne vise, selon le mode : missions visées (stage),
    types de jobs qui conviennent (job), domaines et ce que la formation va
    apporter (alternance). Vide si le profil ne le dit pas."""
    from shared.domaines import domaines_du_profil, libelles_domaines
    domaines = ", ".join(libelles_domaines(domaines_du_profil(profil)))
    if mode == "stage":
        lignes = [("Missions visées", _court(profil.get("missions"), 300)), ("Domaines", domaines)]
    elif mode == "job":
        lignes = [("Types de jobs qui conviennent", _court(profil.get("types_jobs_ok"), 300)), ("Domaines", domaines)]
    else:
        lignes = [("Domaines", domaines), ("Ce que la formation va apporter", _court(profil.get("formation_apporte"), 300))]
    return "\n".join(f"- {libelle} : {valeur}" for libelle, valeur in lignes if valeur)


def bagage_candidat(profil, mode="alternance") -> str:
    """Ce que le profil dit de la personne (pour ne rien lui attribuer
    d'autre), hors ce qu'elle vise (ce_qui_est_vise)."""
    lignes = [("Formation", _court(profil.get("formation"))),
              ("Compétences", ", ".join(profil.get("competences", []) or [])),
              ("Expérience", _court(profil.get("experience")))]
    projets = [_court(f"{p.get('nom', '')} : {p.get('description', '')}", 150)
               for p in (profil.get("projets") or [])[:2] if p.get("nom") or p.get("description")]
    lignes.append(("Projets", " | ".join(projets)))
    texte = "\n".join(f"- {libelle} : {valeur}" for libelle, valeur in lignes if valeur)
    return texte or "- Rien de renseigné."


# Paragraphe (D109) : court, à la première personne, ce qui attire dans
# l'offre et pourquoi ça rejoint ce que la personne vise ; au-delà de
# MOTS_MAX, il est redemandé une fois, puis gardé avec un avertissement
MOTS_CONSIGNE = 60
MOTS_MAX = 80


def construire_messages_paragraphe(offre, profil, mode="alternance", lettre_type="") -> list[dict]:
    """Messages envoyés à l'IA pour le seul paragraphe personnalisé (D109)."""
    # Limite propre à la lettre (2 000 caractères, comme avant D193) : le
    # plafond IA_LONGUEUR_DESCRIPTION de l'analyse ne change pas la lettre
    description = " ".join((offre.get("description", "") or "").split())[:LONGUEUR_DESCRIPTION_LETTRE]
    lettre = "\n".join(" ".join(l.split()) for l in re.sub(r"\{[^}]*\}", "", lettre_type or "").splitlines()).strip()
    lettre = re.sub(r"\n{3,}", "\n\n", lettre)[:1500]
    vise = ce_qui_est_vise(profil, mode) or "- Non précisé : reste sur ce que dit l'offre, sans inventer d'intérêt."
    prompt = (
        f"Tu écris le paragraphe personnalisé d'une lettre de motivation pour {POSTE_PAR_MODE.get(mode, 'une alternance')}. "
        "Le reste de la lettre est déjà écrit par la personne candidate.\n\n"
        "=== TEXTE DE L'OFFRE ===\n"
        f"Entreprise : {offre.get('entreprise', '') or 'non précisée'} ({offre.get('lieu', '') or 'lieu non précisé'})\n"
        f"Poste : {offre.get('titre', '')}\n"
        f"Description : {description}\n"
        "=== FIN DE L'OFFRE ===\n\n"
        f"=== CE QUE LA PERSONNE VISE ===\n{vise}\n\n"
        f"=== CE QUE LE PROFIL DIT D'ELLE (ne lui attribue rien d'autre) ===\n{bagage_candidat(profil, mode)}\n\n"
        f"=== SA LETTRE TYPE, DÉJÀ ÉCRITE ===\n{lettre or '(vide)'}\n=== FIN DE LA LETTRE TYPE ===\n\n"
        f"Écris 2 ou 3 phrases, {MOTS_CONSIGNE} mots au plus :\n"
        "- à la première personne, c'est elle qui parle : « je », « me », « mon », « ma » dans chaque phrase ;\n"
        "- aucune tournure impersonnelle : pas de « correspondent à », « renforcent », « permettent », « il est », "
        "« cela », « ce poste offre », « les intérêts portés vers » ;\n"
        "- dis ce qui l'attire précisément dans cette mission ou cette entreprise, d'après le texte de l'offre, et "
        "pourquoi cela rejoint ce qu'elle vise ;\n"
        "- pas de liste de compétences ;\n"
        "- ne cite aucun fait, projet ou expérience qui figure déjà dans sa lettre type ;\n"
        "- ne lui attribue aucun intérêt ni aucune compétence absents de son profil ou de ce qu'elle vise ; "
        "n'invente pas de lien ;\n"
        "- écris de façon neutre : aucun adjectif ni participe accordé au genre de la personne ;\n"
        "- pas de formule de politesse ; texte brut : ni markdown, ni tiret cadratin, ni esperluette, "
        "ni le mot « expertise ».\n\n"
        'Réponds uniquement avec cet objet JSON : {"paragraphe": "<2 ou 3 phrases>"}'
    )
    return [{"role": "system", "content": "Tu rédiges en français, à la première personne, pour la personne "
                                          "candidate. Tu réponds uniquement par un objet JSON valide, sans texte "
                                          "autour."},
            {"role": "user", "content": prompt}]


def nombre_de_mots(texte: str) -> int:
    return len((texte or "").split())


class ParagrapheRefuse(ErreurUtilisateur):
    """Paragraphe qui cite, même au second essai, une entreprise, un outil,
    un langage ou une compétence absents du profil (D221)."""

    def __init__(self, trouvees: list[dict]):
        from shared.anti_invention import message_refus
        self.trouvees = trouvees
        super().__init__(message_refus(trouvees))


def consigne_sans_invention(trouvees: list[dict]) -> str:
    """Ajout au prompt du second essai : termes à ne plus citer (D221)."""
    termes = ", ".join(f"« {t['terme']} »" for t in trouvees)
    return (f"\n\nIMPORTANT : ta réponse précédente citait {termes}, que le profil ne contient pas. N'emploie "
            "aucun de ces mots, ni aucune entreprise, aucun outil, aucun langage ou aucune compétence absents "
            "du profil. Tu peux parler des missions de l'offre sans dire que la personne les maîtrise déjà.")


def rediger_paragraphe_verifie(offre, profil, mode="alternance", modele=None, essais=2,
                               lettre_type=None, controle=True) -> tuple[str, str]:
    """(paragraphe nettoyé, avertissement). Deux rédactions au plus :
      - le paragraphe cite une entreprise, un outil, un langage ou une
        compétence absents du profil (shared/anti_invention.py, D221) :
        redemandé une fois, avec ces termes interdits ; encore inventé :
        ParagrapheRefuse (400), rien n'est proposé ;
      - plus de MOTS_MAX mots : redemandé une fois ; encore trop long, gardé
        avec un avertissement (D109).
    Profil incomplet ou lettre type sans {paragraphe} : erreur 400 AVANT tout
    appel à l'IA (lettre_type donnée : pas de contrôle du profil, pour le
    script de vérification). controle=False : pas de contrôle des
    inventions (scripts qui comparent la sortie brute des modèles). Les
    erreurs de l'IA remontent."""
    from shared.anti_invention import inventions
    if lettre_type is None:
        exiger_profil(profil, CHAMPS_IDENTITE)
        lettre_type = exiger_lettre_type(profil)
    messages = construire_messages_paragraphe(offre, profil, mode, lettre_type)
    texte, trouvees = "", []
    for essai in range(2):
        reponse = appeler_structure(messages, ParagrapheIA, usage="lettre", modele=modele, essais=essais,
                                    temperature=0.6)
        texte = nettoyer_paragraphe(reponse.paragraphe) or reponse.paragraphe
        trouvees = inventions(texte, profil, offre, lettre_type) if controle else []
        if trouvees:
            messages = messages[:-1] + [{**messages[-1], "content": messages[-1]["content"]
                                         + consigne_sans_invention(trouvees)}]
            continue
        if nombre_de_mots(texte) <= MOTS_MAX:
            return typographier(texte), ""
    if trouvees:
        raise ParagrapheRefuse(trouvees)
    return typographier(texte), (f"Paragraphe long ({nombre_de_mots(texte)} mots, {MOTS_MAX} au plus attendus) : "
                   "raccourcis-le avant de l'insérer, ou régénère-le.")


def assembler_lettre(offre, profil, paragraphe: str) -> str:
    """Lettre type du profil, balises remplacées en Python, avec le
    paragraphe validé par la personne. Sans IA."""
    exiger_profil(profil, CHAMPS_IDENTITE)
    modele = exiger_lettre_type(profil)
    paragraphe = " ".join((paragraphe or "").split())
    if not paragraphe:
        raise ErreurUtilisateur("Le paragraphe personnalisé est vide : écris-le ou fais-le rédiger avant de "
                                "l'insérer dans la lettre.")
    # Nom inconnu (« Inconnue », vide) : formulations neutres (D138) ; typographie
    # française sur toute la lettre, balises et adresses à l'abri (D222)
    return typographier(modele.format(entreprise=(offre.get("entreprise") or "").strip() if entreprise_connue(offre)
                         else ENTREPRISE_INCONNUE,
                         poste=(offre.get("titre") or "").strip() or "le poste proposé",
                         date=date_du_jour(), contact_entreprise=contact_entreprise(offre),
                         paragraphe=paragraphe, paragraphe_entreprise=paragraphe,
                         # Portfolio vide : la balise reste visible, à compléter (D125, comme D108)
                         portfolio=(profil.get("portfolio") or "").strip() or "{portfolio}"))
