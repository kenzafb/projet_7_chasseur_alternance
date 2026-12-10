"""
spontanees/campagne_interface.py
================================
« Lancer une recherche » depuis Spontanées (D266) : la campagne
(spontanees/campagne.py) en arrière-plan dans l'application, pour
l'utilisateur connecté, sans Telegram et sans envoi (validation
« interface ») : elle remplit « Prêtes » ; l'envoi se fait ensuite par les
cases et « Envoyer la sélection ». Avancement : Campagne.texte_etat().

Une seule campagne à la fois sur le serveur (verrou « campagne », D213),
lancée ici ou par scripts/campagne.py. Pas de lancement automatique.
"""

import threading
from dataclasses import replace

from shared.erreurs import ErreurUtilisateur
from shared.journal import journaliser
from shared.modes import verifier_mode
from shared.verrous import CAMPAGNE, occupes

CIBLE_MAX = 100
_verrou = threading.Lock()
_campagnes: dict[int, dict] = {}     # user_id -> {"campagne", "fil", "erreur"}


def _fabriquer(user_id: int, modes: list[str], cible: int):
    from spontanees.campagne import Campagne, reglages_env
    reglages = replace(reglages_env(cible), validation="interface", fin="rien")
    return Campagne(user_id, modes, reglages, telegram=None)


def lancer(user_id: int, modes: list[str], cible: int, fabrique=None) -> dict:
    """Démarre la campagne de l'utilisateur dans un fil ; ErreurUtilisateur sinon."""
    modes = list(dict.fromkeys(verifier_mode(m) for m in modes))
    if not modes:
        raise ErreurUtilisateur("Choisis au moins un mode.")
    if not 1 <= cible <= CIBLE_MAX:
        raise ErreurUtilisateur(f"Cible : entre 1 et {CIBLE_MAX} entreprises prêtes par mode.")
    with _verrou:
        actuelle = _campagnes.get(user_id)
        if actuelle and actuelle["fil"].is_alive():
            raise ErreurUtilisateur("Ta recherche tourne déjà.")
        if CAMPAGNE in occupes():
            raise ErreurUtilisateur("Une campagne tourne déjà sur le serveur : réessaie après sa fin.")
        campagne = (fabrique or _fabriquer)(user_id, modes, cible)
        entree = {"campagne": campagne, "erreur": None}

        def executer():
            from spontanees.campagne import CampagneEnCours
            try:
                campagne.executer()
            except CampagneEnCours as e:
                entree["erreur"] = str(e)
            except Exception as e:   # journalisé ; la campagne a déjà noté « erreur » en base
                entree["erreur"] = f"{type(e).__name__} : {e}"
                journaliser(f"[campagne interface] user {user_id} : {type(e).__name__} : {e}")

        entree["fil"] = threading.Thread(target=executer, daemon=True, name=f"campagne-{user_id}")
        _campagnes[user_id] = entree
        entree["fil"].start()
    return {"modes": modes, "cible": cible}


def etat(user_id: int) -> dict:
    """{"en_cours", "texte" (avancement), "erreur"} de la dernière campagne
    lancée ici par l'utilisateur ; en_cours faux si aucune."""
    with _verrou:
        entree = _campagnes.get(user_id)
    if not entree:
        return {"en_cours": False, "texte": "", "erreur": None}
    try:
        texte = entree["campagne"].texte_etat()
    except Exception:              # lecture concurrente : l'avancement attendra le prochain appel
        texte = ""
    return {"en_cours": entree["fil"].is_alive(), "texte": texte, "erreur": entree["erreur"]}


def arreter(user_id: int) -> bool:
    """Arrêt propre (ce qui est prêt reste prêt). Vrai si elle tournait."""
    with _verrou:
        entree = _campagnes.get(user_id)
    if not (entree and entree["fil"].is_alive()):
        return False
    entree["campagne"].arret = True
    return True
