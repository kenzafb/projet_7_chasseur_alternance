"""
shared/reglages.py
==================
Réglages avancés d'un mode (profils.reglages, D145), modifiables dans
Paramètres : plafonds de chaque lancement et « toute la file » pour la
notation de nuit. Enregistrés côté serveur : ils suivent la personne d'un
appareil à l'autre. Une valeur absente prend le défaut de
config.LIMITES_LANCEMENT ; toute valeur est bornée à [1, plafond].
"""

from shared import config

CASES = ("analyse_toute_file",)   # réglages oui / non
# Réglages à choix : {clé: (valeurs permises, défaut)}
# Alerte de la campagne (D249) : offres notifiées à partir de cette catégorie
SEUILS_NOTIFICATION = {"tres_bien": 9, "bien": 7, "moyen": 5, "desactive": None}
LIBELLES_SEUILS = {"tres_bien": "Très bien", "bien": "Bien", "moyen": "Moyen", "desactive": "Désactivé"}
CHOIX = {"seuil_notification_offres": (tuple(SEUILS_NOTIFICATION), "bien")}


def normaliser_reglages(reglages) -> dict:
    """Copie propre : plafonds entiers bornés, cases booléennes, le reste retiré."""
    if not isinstance(reglages, dict):
        return {}
    out = {}
    for cle, valeur in reglages.items():
        if cle in config.LIMITES_LANCEMENT:
            try:
                out[cle] = config.limite_lancement(cle, int(valeur))
            except (TypeError, ValueError):
                continue
        elif cle in CASES:
            out[cle] = valeur is True
        elif cle in CHOIX and valeur in CHOIX[cle][0]:
            out[cle] = valeur
    return out


def reglages_complets(reglages) -> dict:
    """Chaque réglage avec sa valeur : celle de la personne, sinon le défaut."""
    propres = normaliser_reglages(reglages)
    complets = {cle: propres.get(cle, regle["defaut"]) for cle, regle in config.LIMITES_LANCEMENT.items()}
    complets.update({cle: propres.get(cle, False) for cle in CASES})
    complets.update({cle: propres.get(cle, defaut) for cle, (_, defaut) in CHOIX.items()})
    return complets


def note_minimale_notifiee(profil: dict) -> int | None:
    """Note à partir de laquelle une offre éligible est notifiée (D249) ;
    None : alerte désactivée pour ce mode."""
    return SEUILS_NOTIFICATION[reglages_complets((profil or {}).get("reglages"))["seuil_notification_offres"]]
