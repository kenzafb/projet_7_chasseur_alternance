"""
boite/a_traiter.py
==================
Ce qu'une réponse demande de moi (D242, D253) : sert à l'export du suivi.
Les messages Telegram du relevé sont retirés (D268) : tout est dans
Candidatures (export du suivi, D242).
"""

from boite.tri import LIBELLES

def _actions_restantes(r) -> list[dict]:
    from boite import a_faire
    a = a_faire.action(r)
    return [a] if a and a["etat"] == a_faire.OUVERTE else []


def demande_action(r) -> bool:
    """La réponse (ligne de reponses) demande-t-elle quelque chose de moi ?
    Une seule action, ouverte ou fermée (D280)."""
    return bool(_actions_restantes(r))


def categorie_et_actions(r) -> tuple[str, list[str]]:
    """(catégorie lisible, actions à faire) d'une réponse, pour l'export du
    suivi (D253)."""
    from boite import a_faire
    if r.etat == "a_trier":
        categorie = "à trier à la main"
    else:
        categorie = "réponse automatique" if r.type == "automatique" else LIBELLES.get(r.categorie, "autre")
    quoi = []
    for a in _actions_restantes(r):
        detail = a.get("valeur") or (a_faire.SANS_BROUILLON if a_faire.sans_brouillon(a["type"], r.brouillon)
                                     else a_faire.DETAILS.get(a["type"], ""))
        quoi.append(a_faire.TYPES[a["type"]] + (f" : {detail}" if detail else ""))
    return categorie, quoi
