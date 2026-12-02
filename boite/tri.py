"""
boite/tri.py
============
Tri d'une réponse humaine RATTACHÉE par l'IA locale, et brouillon de
réponse (D229). Rien n'est envoyé à l'IA pour un mail non rattaché, ni pour
un bounce ou une réponse automatique (le code suffit).

Tri : catégorie (positive, refus, demande_infos, redirection, autre) et
phrase du mail qui la justifie. La phrase doit se trouver dans le mail
(espaces, casse et apostrophes mis à part) ; sinon, comme pour une
catégorie hors liste ou une IA en panne : « à trier à la main ».

Brouillon (positive, demande_infos, redirection) : contrôle anti-invention
(D221) contre le profil du mode de la candidature et le mail reçu, un second
essai avec les termes interdits, puis rien plutôt qu'un brouillon inventé ;
typographie française (D222). Jamais envoyé : copié ou déposé dans les
brouillons Gmail à la demande.
"""

import re
import unicodedata

from shared.ia import ErreurIA, appeler_structure
from shared.schemas_ia import BrouillonReponse, TriReponse

CATEGORIES_AVEC_BROUILLON = ("positive", "demande_infos", "redirection")
LIBELLES = {"positive": "positive ou entretien", "refus": "refus", "demande_infos": "demande d'informations",
            "redirection": "redirection", "autre": "autre"}
LONGUEUR_PHRASE_MIN = 8


def _norm(texte: str) -> str:
    t = unicodedata.normalize("NFKC", texte or "").lower().replace("’", "'").replace(" ", " ")
    return " ".join(re.sub(r"[«»\"“”]", " ", t).split())


def phrase_presente(phrase: str, texte: str) -> bool:
    p = _norm(phrase).strip(" .;:!?")
    return len(p) >= LONGUEUR_PHRASE_MIN and p in _norm(texte)


def messages_tri(texte: str) -> list[dict]:
    consigne = (
        "Voici la réponse d'une entreprise à une candidature spontanée envoyée par mail.\n\n"
        f"=== RÉPONSE REÇUE ===\n{texte}\n=== FIN ===\n\n"
        "Classe-la dans UNE catégorie :\n"
        "- positive : intérêt, proposition d'entretien, d'appel ou de rencontre ;\n"
        "- refus : pas de poste, candidature non retenue, pas de suite ;\n"
        "- demande_infos : on demande un document, une précision, des disponibilités, sans proposer d'entretien ;\n"
        "- redirection : on renvoie vers un site, un formulaire, une autre adresse ou une autre personne ;\n"
        "- autre : rien de cela.\n"
        "Recopie MOT POUR MOT la phrase de la réponse qui justifie ton choix (sans rien changer).\n\n"
        'Réponds uniquement avec cet objet JSON : {"categorie": "<catégorie>", "phrase": "<phrase recopiée>"}')
    return [{"role": "system", "content": "Tu tries des mails en français. Tu réponds uniquement par un objet "
                                          "JSON valide, sans texte autour."},
            {"role": "user", "content": consigne}]


def trier(texte: str) -> dict:
    """{"categorie", "justification", "a_trier": raison ou ""}."""
    if not (texte or "").strip():
        return {"categorie": "", "justification": "", "a_trier": "mail sans texte lisible"}
    try:
        r = appeler_structure(messages_tri(texte), TriReponse, usage="reponses", temperature=0)
    except ErreurIA as e:
        return {"categorie": "", "justification": "", "a_trier": f"IA indisponible ou réponse invalide ({type(e).__name__})"}
    if not phrase_presente(r.phrase, texte):
        return {"categorie": r.categorie, "justification": r.phrase,
                "a_trier": "justification absente du mail : catégorie non vérifiable"}
    return {"categorie": r.categorie, "justification": r.phrase, "a_trier": ""}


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
