"""
routes/accueil.py
=================
Accueil d'un mode (D144, D286) : salutation, ce qui attend (actions du
suivi, offres bien notées, relances de l'envoi programmé s'il est activé,
offres à noter) et l'avancement du profil, en une requête.
"""

from datetime import date as Date

from fastapi import Depends

from auth.securite import utilisateur_requis
from database.candidatures_db import compter_en_attente, lire_candidatures
from database.dates import maintenant_affichage
from database.models import User
from database.profil_db import lire_profil
from database.suivi_db import lire_suivi
from routes.reponses import nombre_a_faire
from offres.analyse import VERDICT_NON_ANALYSEE
from offres.analyse_differee import estimation_file
from routes.commun import mode_requis, routeur_prive
from shared import config
from shared.completude_profil import completude

router = routeur_prive()

# Note à partir de laquelle une offre « correspond bien » (vert, DESIGN.md)
NOTE_BIEN = 6
# Offres encore à regarder : ni gardées, ni écartées, ni postulées
STATUTS_A_VOIR = ("nouveau", "en_cours", "", None)
MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre")


def date_en_lettres(texte: str, annee: bool = True) -> str:
    """« 2027-02-08 » -> « 8 février 2027 » (ou « 8 février ») ; vide si illisible."""
    try:
        jour = Date.fromisoformat(str(texte)[:10])
    except ValueError:
        return ""
    sortie = f"{'1er' if jour.day == 1 else jour.day} {MOIS[jour.month - 1]}"
    return f"{sortie} {jour.year}" if annee else sortie


def salutation(heure: int) -> str:
    return "Bonjour" if 5 <= heure < 18 else "Bonsoir"


def phrase_du_mode(profil: dict, mode: str) -> str:
    """Rappel de ce que la personne cherche, d'après son profil."""
    recherche = profil.get("recherche") or {}
    if mode == "stage" and profil.get("date_debut") and profil.get("date_fin"):
        return f"Ton stage : du {date_en_lettres(profil['date_debut'], annee=False)} " \
               f"au {date_en_lettres(profil['date_fin'])}."
    if mode == "alternance" and (recherche.get("disponibilite") or "").strip():
        return f"Ton alternance : à partir de {recherche['disponibilite'].strip()}."
    if mode == "job" and (profil.get("duree_souhaitee") or "").strip():
        return f"Ton job : {profil['duree_souhaitee'].strip()}."
    return ""


def _offres_bien_notees(offres: list[dict]) -> dict | None:
    bonnes = sorted((o for o in offres if o.get("statut") in STATUTS_A_VOIR
                     and o.get("verdict") != VERDICT_NON_ANALYSEE and (o.get("score") or 0) >= NOTE_BIEN),
                    key=lambda o: -(o.get("score") or 0))
    if not bonnes:
        return None
    meilleure = bonnes[0]
    titre = "Une offre te correspond bien" if len(bonnes) == 1 else f"{len(bonnes)} offres te correspondent bien"
    return {"genre": "offre", "id": meilleure["id"], "titre": titre,
            "texte": f"{meilleure.get('titre') or 'Offre sans titre'}, notée {meilleure.get('score')}/10. "
                     "Prépare ta lettre et postule.",
            "bouton": "Voir l'offre", "page": "offres"}


def _candidatures(n: int) -> dict | None:
    """Actions du suivi, même calcul que l'onglet « À faire » (D286)."""
    if not n:
        return None
    return {"genre": "candidatures", "id": "", "nombre": n,
            "titre": f"Candidatures : {n} action{'s' if n > 1 else ''}",
            "texte": "Des réponses attendent un geste de ta part.", "bouton": "Voir", "page": "a-faire"}


def _relances(suivi: list[dict]) -> dict | None:
    """Une seule règle de relance (D282) : celle de l'envoi programmé ; la
    relance se valide dans sa liste du jour, jamais depuis le suivi. Rien
    quand l'envoi programmé du mode est désactivé (D286)."""
    from shared import config
    a_relancer = [c for c in suivi if c.get("statut") == "a_relancer"]
    if not a_relancer:
        return None
    delai = f"Pas de réponse après {config.RELANCE_JOURS} jours ouvrés"
    if len(a_relancer) == 1:
        c = a_relancer[0]
        return {"genre": "relance", "id": c["id"], "titre": f"Relance {c.get('entreprise') or 'cette entreprise'}",
                "texte": f"{delai} : sa relance est proposée dans la liste de l'envoi programmé.",
                "bouton": "Voir la candidature", "page": "candidatures"}
    return {"genre": "relance", "id": "", "titre": f"{len(a_relancer)} candidatures à relancer",
            "texte": f"{delai} : leurs relances sont proposées dans la liste de l'envoi programmé.",
            "bouton": "Voir les candidatures", "page": "candidatures"}


def _a_noter(user_id: int, mode: str) -> dict | None:
    if not config.analyse_ia_active():
        return None
    n = compter_en_attente(user_id, mode)
    if not n:
        return None
    titre = "1 nouvelle offre à noter" if n == 1 else f"{n} nouvelles offres à noter"
    return {"genre": "a_noter", "id": "", "nombre": n, "titre": titre,
            "texte": f"Le Chasseur les lit et te dit si elles te correspondent. {estimation_file(n)['texte'].capitalize()}.",
            "bouton": "Les noter", "page": "offres"}


@router.get("/api/accueil")
def api_accueil(user: User = Depends(utilisateur_requis), mode: str = Depends(mode_requis)):
    profil = lire_profil(user.id, mode=mode)
    offres = lire_candidatures(user.id, mode=mode)
    suivi = lire_suivi(user.id, mode)
    # Envoi programmé (D274) : une ligne par mode où il est activé, le mode de la page d'abord
    from shared import programmation
    modes_prog = sorted({m for uid, m, _ in programmation.actifs() if uid == user.id}, key=lambda m: m != mode)
    relances = _relances(suivi) if mode in modes_prog else None
    a_faire = [x for x in (_candidatures(nombre_a_faire(user.id, mode)), _offres_bien_notees(offres), relances,
                           _a_noter(user.id, mode)) if x]
    prog = [{"mode": m, "texte": (r := programmation.resume(user.id, m))["texte"], "a_valider": r["a_valider"]}
            for m in modes_prog]
    return {
        "salutation": salutation(maintenant_affichage().hour),
        "prenom": (profil.get("prenom") or "").strip(),
        "phrase": phrase_du_mode(profil, mode),
        "a_faire": a_faire,
        "programmation": prog,
        "profil": completude(profil, mode),
    }
