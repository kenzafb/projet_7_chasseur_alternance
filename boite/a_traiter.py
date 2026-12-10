"""
boite/a_traiter.py
==================
Ce qu'une réponse demande de moi (D242, D253) : sert à l'export du suivi.
Les messages Telegram du relevé sont retirés (D268) : tout est dans
Candidatures, « À traiter ».
"""

from boite.tri import LIBELLES

ACTIONS_PAR_CATEGORIE = {"positive": "répondre pour convenir d'un moment", "demande_infos": "répondre à la demande",
                         "redirection": "suivre la redirection"}


def _actions_restantes(r) -> list[dict]:
    return [a for a in r.actions or [] if not a.get("faite")]


def demande_action(r) -> bool:
    """La réponse (ligne de reponses) demande-t-elle quelque chose de moi ?"""
    if r.type == "bounce" or (r.type == "humaine" and r.categorie == "refus"):
        return False
    if r.etat == "a_trier":
        return True
    if r.etat == "repondue":
        return bool(_actions_restantes(r))
    if r.type == "humaine" and (r.categorie in ACTIONS_PAR_CATEGORIE or r.statut_apres in ("a_repondre", "entretien")):
        return True
    return bool(_actions_restantes(r))


def categorie_et_actions(r) -> tuple[str, list[str]]:
    """(catégorie lisible, actions à faire) d'une réponse, pour l'export du
    suivi (D253)."""
    if r.etat == "a_trier":
        categorie, quoi = "à trier à la main", ["choisir la candidature ou la catégorie"]
    else:
        categorie = "réponse automatique" if r.type == "automatique" else LIBELLES.get(r.categorie, "autre")
        quoi = []
        if r.type == "humaine" and r.categorie in ACTIONS_PAR_CATEGORIE:
            quoi.append(ACTIONS_PAR_CATEGORIE[r.categorie] + (" (brouillon prêt)" if r.brouillon else ""))
        elif r.statut_apres == "a_repondre":
            quoi.append("à répondre")
    for a in _actions_restantes(r):
        if a["type"] == "adresse":
            quoi.append(f"adresse de recrutement donnée : {a['valeur']}")
        elif a["type"] == "lien":
            quoi.append(f"site carrières : {a['valeur']}")
        else:
            quoi.append("site carrières cité sans lien" + (f" ({a['valeur']})" if a["valeur"] else ""))
    return categorie, quoi
