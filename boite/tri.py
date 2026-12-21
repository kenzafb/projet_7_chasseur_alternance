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
    r"thank you for (applying|(submitting |sending (us )?)?your application)|we (have )?received your application|"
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


# Liens et adresses d'une plateforme (« contactsupport@smartrecruiters.com », jeton de suivi) : jamais des mots
_LIENS_ET_ADRESSES = re.compile(r"<?https?://\S+>?|[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.I)
# Le mail demande vraiment de candidater ailleurs
_POSTULER_AILLEURS = re.compile(
    r"(\bpostule[rz]\b|(deposer|deposez|adresser|adressez|envoyer|envoyez|transmettre|soumettre) (votre|ta) (candidature|cv)|"
    r"\bapply (on|via|at|through|directly|online)|submit your (application|resume|cv) (on|via|at|through))")


def _sans_liens(texte: str) -> str:
    return _LIENS_ET_ADRESSES.sub(" ", texte or "")


def accuse_par_objet(objet: str, texte: str) -> bool:
    """Accusé d'une plateforme de recrutement (D292, cas Devoteam) : l'objet
    est celui d'un accusé (« Thank you for applying... »), et le mail ne
    décide rien, ne demande rien et n'invite pas à candidater ailleurs. Son
    lien mène au suivi de la candidature : ce n'est pas une redirection."""
    from boite.confirmations import ressemble_a_un_accuse
    n = _norm(_sans_liens(texte))
    return ressemble_a_un_accuse(objet) and not _PAS_ACCUSE.search(n) and not _POSTULER_AILLEURS.search(n)


def regle_accuse(texte: str) -> str:
    """Phrase d'accusé de réception du mail (telle qu'écrite), si le mail
    n'est qu'un accusé ; "" sinon. Les liens et les adresses du mail ne
    comptent pas (D292)."""
    if not texte or _PAS_ACCUSE.search(_norm(_sans_liens(texte))):
        return ""
    # Lignes d'un même paragraphe recollées : une phrase entière, pas un morceau de ligne
    for phrase in _PHRASES.split(re.sub(r"(?<!\n)\n(?!\n)", " ", texte)):
        phrase = " ".join(phrase.split())
        if len(phrase) >= LONGUEUR_PHRASE_MIN and _ACCUSE.search(_norm(phrase)):
            return phrase[:300]
    return ""


# ─── Texte reçu dans un prompt (D291) ────────────────────────────────────────
# Le mail est encadré par des marqueurs « === ... === » : un mail qui en écrit
# lui-même (faux « === FIN === » suivi de consignes) ne peut plus fermer le
# cadre. Toute suite de signes « = » (ou de leurs équivalents pleine
# largeur) est réduite à un seul.
_MARQUEURS = re.compile(r"[=＝﹦]{2,}")


def neutraliser(texte: str) -> str:
    return _MARQUEURS.sub("=", texte or "")


# Un mail qui refuse ET propose (entretien, rendez-vous...) : jamais tranché
# par l'IA, qui citerait la phrase qui l'arrange (D291) ; sur le texte normalisé
_REFUS = re.compile(
    r"(regret|malheureusement|pas (ete |etre )?retenue?|ne (pouvons|pourrons|pouvions) (pas )?(y )?donner (une )?suite|"
    r"ne pas donner suite|pas de suite favorable|pas (pu )?donner une suite favorable|d'autres (candidats|profils)|"
    r"aucun poste|pas de poste|ne recrutons pas|pas de recrutement|pas d'opportunite|"
    r"pas en mesure de (vous|te) proposer|unfortunately|not (been )?selected|not to move forward|"
    r"(move|moving) forward with other)")
_PROPOSITION = re.compile(
    r"(entretien|rendez-vous|rencontrer|echange telephonique|appel (telephonique|en visio)|visio|"
    r"convenir d'un (moment|creneau|horaire|rendez-vous)|(vos|tes) disponibilites|creneau|"
    r"(nous|je) (vous|te) propos(ons|e)|interview|schedule a call|your availability)")
RAISON_REFUS_ET_PROPOSITION = "le mail refuse et propose à la fois : à lire toi-même"


def refus_et_proposition(texte: str) -> bool:
    n = _norm(texte)
    return bool(_REFUS.search(n) and _PROPOSITION.search(n))


def messages_tri(texte: str, avec_accuse: bool = True) -> list[dict]:
    texte = neutraliser(texte)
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
    if refus_et_proposition(texte):
        return {"categorie": r.categorie, "justification": r.phrase, "a_trier": RAISON_REFUS_ET_PROPOSITION}
    return {"categorie": r.categorie, "justification": r.phrase, "a_trier": ""}


def messages_non_destinee(texte: str) -> list[dict]:
    texte = neutraliser(texte)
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
    texte = neutraliser(texte)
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


# ─── Contenu interdit dans un brouillon (D291) ───────────────────────────────
# Un mail reçu peut dicter au modèle un brouillon qui confirme un paiement,
# donne un IBAN ou recopie un lien de l'expéditeur : refusé, sans second
# essai. Motifs sur le texte normalisé (_norm : sans accents, minuscules).
_INTERDITS = (
    ("un lien", re.compile(r"(https?:|ftp:|www\.)")),
    ("un montant", re.compile(r"(\d[\d .,]*\s?(k\s?)?(€|euros?\b|eur\b|\$|usd\b|dollars?\b|£|chf\b)|(€|\$|£)\s?\d)")),
    ("des coordonnées bancaires", re.compile(
        r"(\b(iban|rib|bic|swift)\b|coordonnees bancaires|releve d'identite bancaire|carte (bancaire|de credit)|"
        r"numero de (carte|compte)|virement|\bfr\s?\d{2}(\s?\d{4}){2,})")),
    ("un numéro de sécurité sociale", re.compile(
        r"(securite sociale|\bsecu\b|\bnir\b|numero d'immatriculation|carte vitale|"
        r"\b[12]\s?\d{2}\s?(0[1-9]|1[0-2])\s?(\d{2}|2[ab])\s?\d{3}\s?\d{3}(\s?\d{2})?\b)")),
    ("un mot de passe", re.compile(r"(mot de passe|\bmdp\b|password|passcode|code (secret|confidentiel|d'acces)|"
                                   r"identifiants? de connexion)")),
)
_ADRESSE_MAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
# Domaine écrit sans « https:// » : un lien quand même (Gmail le rend cliquable), sauf terme du profil (« ASP.NET »)
_DOMAINE_NU = re.compile(r"\b[a-z0-9-]+(\.[a-z0-9-]+)*\.((com|fr|net|org|io|eu|info|biz|co|me|app|site|online|"
                         r"xyz|ly|link|click|top|shop|pay|bank)\b|[a-z]{2,}/)")
_NOMBRE = re.compile(r"\d(?:[\d .\-/]*\d)?")
# Marque que le prompt demande d'écrire pour ce qui manque : retirée avant le contrôle (« COMPL » passait pour un sigle)
MARQUE_A_COMPLETER = re.compile(r"\[\s*[àaÀA]\s+compl[ée]ter\s*\]", re.I)


def _nombres(texte: str) -> tuple[set[str], set[str]]:
    """(nombres d'un seul tenant, séparateurs retirés ; groupes des dates
    « 2026-03-01 » ou « 01/03/2026 »), sans zéros de tête. Un groupe de
    téléphone (« 12 » de « 06 12 34 56 78 ») ne justifie pas un « 12 mars »."""
    entiers, groupes = set(), set()
    for m in _NOMBRE.finditer(texte or ""):
        g = [x.lstrip("0") or "0" for x in re.findall(r"\d+", m.group(0))]
        entiers.add("".join(g if len(g) == 1 else re.findall(r"\d+", m.group(0))).lstrip("0") or "0")
        if re.search(r"\d[-/]\d", m.group(0)):
            groupes.update(g)
    return entiers, groupes


def contenu_interdit(brouillon: str, profil: dict, entreprise: str = "") -> str:
    """Raison du refus d'un brouillon, "" s'il passe : lien, montant,
    coordonnées bancaires, numéro de sécurité sociale, mot de passe ; un
    domaine écrit nu (« paiement-securise.com ») ou un nombre absents du
    profil. Le mail reçu ne compte jamais comme source : c'est lui qui
    pourrait les dicter."""
    from shared.anti_invention import texte_du_profil
    sans_adresses = _ADRESSE_MAIL.sub(" ", brouillon or "")
    norm = _norm(sans_adresses)
    for quoi, motif in _INTERDITS:
        if motif.search(norm):
            return f"il contient {quoi}"
    source = " | ".join([_identite(profil), texte_du_profil(profil), entreprise or "",
                       *(str(profil.get(k) or "") for k in ("telephone", "date_debut", "date_fin", "disponibilite",
                                                             "ville", "etablissement"))])
    source_norm = _norm(source)
    for m in _DOMAINE_NU.finditer(norm):
        if m.group(0).rstrip("/") not in source_norm:
            return f"il contient un lien ({m.group(0).rstrip('/')})"
    entiers, groupes = _nombres(source)
    for m in _NOMBRE.finditer(sans_adresses):
        e, _ = _nombres(m.group(0))
        groupes_ici = {x.lstrip("0") or "0" for x in re.findall(r"\d+", m.group(0))}
        if not (e <= entiers or groupes_ici <= groupes):
            return f"il contient un nombre absent de ton profil ({m.group(0).strip()})"
    return ""


def _sans_liens_ni_nombres(texte: str) -> str:
    """Le mail reçu tel qu'il sert de source au contrôle anti-invention :
    sans liens, adresses, domaines ni nombres (D291)."""
    t = _URL.sub(" ", texte or "")
    t = re.sub(r"\bwww\.\S+", " ", t)
    t = _ADRESSE_MAIL.sub(" ", t)
    t = re.sub(r"\b\S+\.[a-zA-Z]{2,}/\S*", " ", t)
    return re.sub(r"\S*\d\S*", " ", t)


def brouillon(texte: str, categorie: str, profil: dict, entreprise: str) -> dict:
    """{"brouillon", "note"} : brouillon vide et note si refusé ou IA en panne."""
    from shared.anti_invention import inventions, message_refus
    from shared.typographie import typographier
    if categorie not in CATEGORIES_AVEC_BROUILLON:
        return {"brouillon": "", "note": ""}
    # Ce que le brouillon peut citer sans se l'attribuer : le mail reçu (sans ses liens ni ses
    # nombres, D291) et l'identité de la personne (signature), en plus du profil
    identite = " ".join(str(profil.get(k) or "") for k in ("prenom", "nom", "telephone", "email_contact", "ville",
                                                            "etablissement", "disponibilite", "linkedin"))
    source = {"entreprise": entreprise, "description": f"{_sans_liens_ni_nombres(texte)} {identite}",
              "titre": "", "lieu": ""}
    interdits, trouvees = [], []
    for _ in range(2):
        try:
            r = appeler_structure(messages_brouillon(texte, categorie, profil, entreprise, interdits),
                                  BrouillonReponse, usage="reponses", temperature=0.4)
        except ErreurIA as e:
            return {"brouillon": "", "note": f"Brouillon non rédigé : IA indisponible ({type(e).__name__})."}
        if raison := contenu_interdit(MARQUE_A_COMPLETER.sub(" ", r.texte), profil, entreprise):
            return {"brouillon": "", "note": f"Brouillon refusé : {raison}. Réponds toi-même depuis Gmail."}
        trouvees = inventions(_lignes_en_phrases(MARQUE_A_COMPLETER.sub(" ", r.texte)), profil, source)
        if not trouvees:
            return {"brouillon": typographier(r.texte.strip()), "note": ""}
        interdits = [f"« {t['terme']} »" for t in trouvees]
    return {"brouillon": "", "note": message_refus(trouvees).replace("Paragraphe refusé", "Brouillon refusé")}
