"""
boite/tri.py
============
Tri d'une réponse humaine RATTACHÉE par l'IA locale, et brouillon de
réponse (D229). Rien n'est envoyé à l'IA pour un mail non rattaché, ni pour
un bounce ou une réponse automatique (le code suffit) ; seule exception, une
candidature faite ailleurs proposée (D269, boite/externes.py), triée pour
pré-remplir son statut.

Tri : catégorie (positive, refus, demande_infos, redirection, accuse,
autre) et phrase du mail qui la justifie. Accusé de réception (D270) :
règle d'abord (regle_accuse : une phrase d'accusé de la candidature, et
rien qui décide, demande, propose ou vienne d'un service client), puis
l'IA, qui a aussi la catégorie ; un « accuse » de l'IA contredit par le
mail (mêmes marques), ou dans un mail qui ne parle ni de candidature, ni
de CV, ni d'« application », ni de poste, est refait sans cette catégorie. Ni brouillon ni
action à faire, statut inchangé (« Envoyée »). La phrase doit se trouver dans le mail
(espaces, casse, accents, apostrophes, guillemets et entités HTML mis à
part), ou au moins 80 % de ses mots s'y suivre d'un seul tenant ;
sinon, comme pour une catégorie hors liste ou une IA en panne : « à trier
à la main ».

Adresse non destinée (D237) : pour une réponse « autre » ou « redirection », l'IA dit si le
mail explique que l'adresse ou le service n'est pas fait pour les
candidatures (ex. service des réquisitions judiciaires) ; seulement avec une
phrase recopiée qui se trouve dans le mail (même contrôle que le tri).

Brouillon (positive, demande_infos, redirection) : contrôle anti-invention
(D221) contre le profil du mode de la candidature et le mail reçu, un second
essai avec les termes interdits, puis rien plutôt qu'un brouillon inventé ;
typographie française (D222). Jamais envoyé : copié ou déposé dans les
brouillons Gmail à la demande.
"""

import html
import re
import unicodedata

from shared.ia import ErreurIA, appeler_structure
from shared.schemas_ia import AdresseNonDestinee, BrouillonReponse, TriReponse

CATEGORIES_AVEC_BROUILLON = ("positive", "demande_infos", "redirection")
# Une réponse humaine de ces catégories confirme l'adresse qui l'a reçue (D237) ; « autre » jamais
# Catégories relues pour « adresse non destinée aux candidatures » (D237) : l'IA range parfois ce cas
# en redirection (« adressez-vous à... »)
CATEGORIES_NON_DESTINEE = ("autre", "redirection")
CATEGORIES_CONFIRMANT = ("positive", "refus", "demande_infos", "redirection")
LIBELLES = {"positive": "positive ou entretien", "refus": "refus", "demande_infos": "demande d'informations",
            "accuse": "accusé de réception",
            "redirection": "redirection", "autre": "autre"}
LONGUEUR_PHRASE_MIN = 8


SEUIL_MOTS_SUIVIS = 0.8
_APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "ʼ": "'", "´": "'", "`": "'"})


def _norm(texte: str) -> str:
    """Comparaison tolérante : entités HTML, casse, accents, apostrophes,
    guillemets, espaces et retours à la ligne mis à part."""
    t = html.unescape(texte or "")
    t = unicodedata.normalize("NFKD", t.translate(_APOSTROPHES))
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"[«»\"“”„‟‹›]", " ", t)
    return " ".join(t.split())


def _mots(texte: str) -> list[str]:
    return re.findall(r"\w+", _norm(texte))


def plus_longue_suite(mots: list[str], dans: list[str]) -> int:
    """Nombre de mots de `mots` qui se suivent, d'un seul tenant, dans `dans`."""
    meilleur, precedent = 0, [0] * (len(dans) + 1)
    for m in mots:
        courant = [0] * (len(dans) + 1)
        for j, d in enumerate(dans, 1):
            if m == d:
                courant[j] = precedent[j - 1] + 1
                meilleur = max(meilleur, courant[j])
        precedent = courant
    return meilleur


def phrase_presente(phrase: str, texte: str) -> bool:
    """La phrase est dans le mail, à la normalisation près (_norm), ou au
    moins SEUIL_MOTS_SUIVIS de ses mots s'y suivent d'un seul tenant (l'IA
    abrège ou corrige parfois un mot)."""
    p = _norm(phrase).strip(" .;:!?,")
    if len(p) < LONGUEUR_PHRASE_MIN:
        return False
    if p in _norm(texte):
        return True
    if _suite_suffisante(p, texte):
        return True
    # Un lien recopié (paramètres de suivi, chevrons) compte pour beaucoup de mots : comparé sans les liens (D283)
    sans_p, sans_t = _URL.sub(" ", phrase), _URL.sub(" ", texte or "")
    return sans_p != phrase and len(_norm(sans_p)) >= LONGUEUR_PHRASE_MIN and _suite_suffisante(_norm(sans_p), sans_t)


_URL = re.compile(r"<?https?://\S+>?", re.I)


def _suite_suffisante(p: str, texte: str) -> bool:
    mots = _mots(p)
    return bool(mots) and plus_longue_suite(mots, _mots(texte)) >= SEUIL_MOTS_SUIVIS * len(mots)


# ─── Accusé de réception par règle (D270), avant l'IA ─────────────────────────
# Sur le texte normalisé (_norm : sans accents, minuscules, apostrophes droites).
# Une phrase d'accusé qui parle de la candidature (jamais « votre demande » ou
# « votre message » seuls : réponses de service client)
_ACCUSE = re.compile(
    r"(nous avons (bien )?recu (votre|ta) (candidature|cv|dossier de candidature)|"
    r"(votre|ta) (candidature|dossier de candidature) (a bien ete|a ete|est bien|est) (bien )?"
    r"(recue?|enregistree?|transmise?|prise? en compte|parvenue?)|"
    r"(votre|ta) candidature nous est bien parvenue|nous accusons (bonne )?reception de (votre|ta) (candidature|cv)|"
    r"accuse de reception de (votre|ta) candidature|"
    r"(examine|examinons|etudie|etudions|analyse|analysons) (actuellement |attentivement |avec attention )?"
    r"(votre|ta) (candidature|dossier|profil)|"
    r"nous ne manquerons pas de (vous contacter|revenir vers vous|vous recontacter)|"
    r"(vous|te) contacter(a|ons)? (prochainement|rapidement)|"
    r"thank you for (applying|your application)|we (have )?received your application|"
    r"(we will|we'll|our team will) (review|be reviewing) your application|is (currently )?(under|being) review)")
# Ce qui décide, demande, propose, ou vient d'un service client : plus un simple accusé
_PAS_ACCUSE = re.compile(
    r"(regret|malheureusement|suite favorable|pas (ete |etre )?retenue?|ne (pouvons|pourrons) (pas )?(donner|y donner|repondre)|"
    r"pas en mesure|d'autres (candidats|profils)|neanmoins|toutefois|cependant|aucun poste|pas de poste|au complet|"
    r"ne recrutons pas|pas de recrutement|ne disposons pas|pas d'opportunite|pas de besoin|"
    r"(garder|conserver|conserverons|gardons) (votre|ta) (candidature|cv)|vivier|cvtheque|"
    r"(bonne|excellente|tres bonne) continuation|"
    r"entretien|rendez-vous|disponibilites|echange telephonique|appel telephonique|convenir d'un|rencontrer|"
    r"pouvez-vous|pourriez-vous|merci de (nous )?(faire parvenir|envoyer|transmettre|completer|confirmer|renvoyer)|"
    r"n'hesitez pas a (me|nous) (le )?confirmer|etes-vous|etes vous|"
    r"conversation|discussion|ticket|cher client|service client|support|rouvrir|cloture|"
    r"unfortunately|not (been )?selected|not to move forward|interview|availability|could you|please (send|provide))")
# Un accusé de l'IA n'est gardé que si le mail parle de candidature, de CV, d'« application » ou de poste
_SUJET_CANDIDATURE = re.compile(r"\b(candidatures?|cv|applications?|postes?)\b")
_PHRASES = re.compile(r"(?<=[.!?])\s+|\n{2,}")


def regle_accuse(texte: str) -> str:
    """Phrase d'accusé de réception du mail (telle qu'écrite), si le mail
    n'est qu'un accusé ; "" sinon."""
    if not texte or _PAS_ACCUSE.search(_norm(texte)):
        return ""
    # Lignes d'un même paragraphe recollées : une phrase entière, pas un morceau de ligne
    for phrase in _PHRASES.split(re.sub(r"(?<!\n)\n(?!\n)", " ", texte)):
        phrase = " ".join(phrase.split())
        if len(phrase) >= LONGUEUR_PHRASE_MIN and _ACCUSE.search(_norm(phrase)):
            return phrase[:300]
    return ""


def messages_tri(texte: str, avec_accuse: bool = True) -> list[dict]:
    consigne = (
        "Voici la réponse d'une entreprise à une candidature spontanée envoyée par mail.\n\n"
        f"=== RÉPONSE REÇUE ===\n{texte}\n=== FIN ===\n\n"
        "Classe-la dans UNE catégorie :\n"
        "- positive : intérêt, proposition d'entretien, d'appel ou de rencontre ;\n"
        "- refus : pas de poste, candidature non retenue, pas de suite ;\n"
        "- demande_infos : on demande un document, une précision, des disponibilités, sans proposer d'entretien ;\n"
        "- redirection : on renvoie vers un site, un formulaire, une autre adresse ou une autre personne ;\n"
        + ("- accuse : simple accusé de réception de la candidature : elle est reçue ou en cours d'examen, sans "
           "décision, sans demande et sans proposition d'entretien. Un mail qui dit qu'il n'y a pas de poste, pas "
           "d'opportunité ou qu'on garde le CV est un refus ; un message de service client (ticket, conversation "
           "fermée) est autre ;\n" if avec_accuse else "")
        + "- autre : rien de cela.\n"
        "Recopie MOT POUR MOT la phrase de la réponse qui justifie ton choix (sans rien changer).\n\n"
        'Réponds uniquement avec cet objet JSON : {"categorie": "<catégorie>", "phrase": "<phrase recopiée>"}')
    return [{"role": "system", "content": "Tu tries des mails en français. Tu réponds uniquement par un objet "
                                          "JSON valide, sans texte autour."},
            {"role": "user", "content": consigne}]


def trier(texte: str) -> dict:
    """{"categorie", "justification", "a_trier": raison ou ""}."""
    if not (texte or "").strip():
        return {"categorie": "", "justification": "", "a_trier": "mail sans texte lisible"}
    if phrase := regle_accuse(texte):          # règle d'abord (D270)
        return {"categorie": "accuse", "justification": phrase, "a_trier": ""}
    try:
        r = appeler_structure(messages_tri(texte), TriReponse, usage="reponses", temperature=0)
        if r.categorie == "accuse" and (_PAS_ACCUSE.search(_norm(texte)) or not _SUJET_CANDIDATURE.search(_norm(texte))):
            # « Accusé » contredit par le mail (refus poli, service client...) ou qui ne parle d'aucune
            # candidature (accusé d'une « demande » à un service client, Corum) : tri sans cette catégorie (D270)
            r = appeler_structure(messages_tri(texte, avec_accuse=False), TriReponse, usage="reponses", temperature=0)
    except ErreurIA as e:
        return {"categorie": "", "justification": "", "a_trier": f"IA indisponible ou réponse invalide ({type(e).__name__})"}
    if not phrase_presente(r.phrase, texte):
        return {"categorie": r.categorie, "justification": r.phrase,
                "a_trier": "justification absente du mail : catégorie non vérifiable"}
    return {"categorie": r.categorie, "justification": r.phrase, "a_trier": ""}


def messages_non_destinee(texte: str) -> list[dict]:
    consigne = (
        "Voici la réponse reçue à une candidature spontanée envoyée par mail à une entreprise.\n\n"
        f"=== RÉPONSE REÇUE ===\n{texte}\n=== FIN ===\n\n"
        "Cette réponse dit-elle que l'adresse écrite (ou le service qui la lit) n'est PAS faite pour recevoir "
        "des candidatures : service réservé à autre chose (réquisitions judiciaires, factures, presse, "
        "support client...), adresse qui ne traite pas ce type de demande ?\n"
        "Un refus, une absence, une redirection vers le recrutement ou un accusé de réception ne comptent PAS.\n"
        "Si oui, recopie MOT POUR MOT la phrase qui le dit.\n\n"
        'Réponds uniquement avec cet objet JSON : {"non_destinee": true ou false, "phrase": "<phrase recopiée ou vide>"}')
    return [{"role": "system", "content": "Tu lis des mails en français. Tu réponds uniquement par un objet "
                                          "JSON valide, sans texte autour."},
            {"role": "user", "content": consigne}]


def adresse_non_destinee(texte: str) -> dict:
    """{"non_destinee": bool, "phrase", "erreur"} : vrai seulement si la
    phrase recopiée se trouve dans le mail ; IA en panne : faux, avec erreur."""
    if not (texte or "").strip():
        return {"non_destinee": False, "phrase": "", "erreur": ""}
    try:
        r = appeler_structure(messages_non_destinee(texte), AdresseNonDestinee, usage="reponses", temperature=0)
    except ErreurIA as e:
        return {"non_destinee": False, "phrase": "", "erreur": type(e).__name__}
    if not r.non_destinee:
        return {"non_destinee": False, "phrase": "", "erreur": ""}
    if not phrase_presente(r.phrase, texte):
        return {"non_destinee": False, "phrase": r.phrase, "erreur": "phrase absente du mail"}
    return {"non_destinee": True, "phrase": r.phrase, "erreur": ""}


# ─── Brouillon ────────────────────────────────────────────────────────────────
def _identite(profil: dict) -> str:
    champs = [("Prénom et nom", f"{profil.get('prenom') or ''} {profil.get('nom') or ''}".strip()),
              ("Téléphone", profil.get("telephone")), ("Email", profil.get("email_contact")),
              ("Formation", profil.get("formation")), ("Disponibilités", profil.get("disponibilite")),
              ("Dates", " au ".join(str(profil.get(k)) for k in ("date_debut", "date_fin") if profil.get(k))),
              ("Compétences", ", ".join(profil.get("competences") or []))]
    return "\n".join(f"- {n} : {' '.join(str(v).split())[:400]}" for n, v in champs if v)


def messages_brouillon(texte: str, categorie: str, profil: dict, entreprise: str, interdits=()) -> list[dict]:
    but = {"positive": "accepte avec plaisir et propose de convenir d'un moment ; ne fixe aucune date toi-même",
           "demande_infos": "répond à la demande avec les seules informations du profil ; ce qui manque, "
                            "écris [À COMPLÉTER] à la place, sans l'inventer",
           "redirection": "remercie et dit que la candidature sera envoyée par le moyen indiqué"}[categorie]
    consigne = (
        f"Une entreprise ({entreprise or 'nom inconnu'}) a répondu à une candidature spontanée.\n\n"
        f"=== RÉPONSE REÇUE ===\n{texte}\n=== FIN ===\n\n"
        f"=== CE QUE LE PROFIL DIT DE LA PERSONNE (rien d'autre) ===\n{_identite(profil) or '(vide)'}\n\n"
        f"Écris la réponse de la personne, courte (80 mots au plus), polie, à la première personne : elle {but}.\n"
        "- aucun fait, outil, diplôme, date ou disponibilité absents du profil ;\n"
        "- commence par « Bonjour, » (ou « Bonjour Madame, » / « Bonjour Monsieur, » si la réponse est signée) ;\n"
        "- termine par une formule de politesse et le prénom et nom du profil ;\n"
        "- texte brut, sans objet, sans markdown.\n"
        + (f"\nIMPORTANT : n'emploie aucun de ces termes, absents du profil : {', '.join(interdits)}.\n" if interdits else "")
        + '\nRéponds uniquement avec cet objet JSON : {"texte": "<mail>"}')
    return [{"role": "system", "content": "Tu rédiges des mails en français pour la personne candidate. Tu réponds "
                                          "uniquement par un objet JSON valide, sans texte autour."},
            {"role": "user", "content": consigne}]


def _lignes_en_phrases(texte: str) -> str:
    """Un mail va à la ligne sans point (« Bonjour, », signature) : chaque
    ligne devient une phrase pour le contrôle, sinon sa majuscule initiale
    passerait pour un nom propre."""
    lignes = [l.strip() for l in (texte or "").splitlines() if l.strip()]
    return " ".join(l if l[-1] in ".!?" else l + "." for l in lignes)


def brouillon(texte: str, categorie: str, profil: dict, entreprise: str) -> dict:
    """{"brouillon", "note"} : brouillon vide et note si refusé ou IA en panne."""
    from shared.anti_invention import inventions, message_refus
    from shared.typographie import typographier
    if categorie not in CATEGORIES_AVEC_BROUILLON:
        return {"brouillon": "", "note": ""}
    # Ce que le brouillon peut citer sans se l'attribuer : le mail reçu et
    # l'identité de la personne (signature), en plus du profil
    identite = " ".join(str(profil.get(k) or "") for k in ("prenom", "nom", "telephone", "email_contact", "ville",
                                                            "etablissement", "disponibilite", "linkedin"))
    source = {"entreprise": entreprise, "description": f"{texte} {identite}", "titre": "", "lieu": ""}
    interdits, trouvees = [], []
    for _ in range(2):
        try:
            r = appeler_structure(messages_brouillon(texte, categorie, profil, entreprise, interdits),
                                  BrouillonReponse, usage="reponses", temperature=0.4)
        except ErreurIA as e:
            return {"brouillon": "", "note": f"Brouillon non rédigé : IA indisponible ({type(e).__name__})."}
        trouvees = inventions(_lignes_en_phrases(r.texte), profil, source)
        if not trouvees:
            return {"brouillon": typographier(r.texte.strip()), "note": ""}
        interdits = [f"« {t['terme']} »" for t in trouvees]
    return {"brouillon": "", "note": message_refus(trouvees).replace("Paragraphe refusé", "Brouillon refusé")}
