"""
shared/modes.py
===============
Définit les "modes" de chasse : alternance, job (mission courte) et stage
(stage conventionné, phase 6b). Chaque mode décrit ce qui change dans la
recherche, l'analyse et l'interface.

Le mode vient de l'URL (/alternance, /job, /stage) et l'API le reçoit
explicitement à chaque requête (paramètre « mode ») : deux onglets dans
deux modes différents ne se gênent pas. Plus de mode en session.
"""

from shared.erreurs import ErreurUtilisateur

MODES = {
    "alternance": {
        "label": "Chasseur d'Alternance",
        "mot_poste": "alternance",        # pour les textes ("offre d'alternance"...)
        "sources": ["france_travail", "lba"],   # les deux sources
        # France Travail (SPEC_SOURCES 2.1) : apprentissage et professionnalisation,
        # aucun filtre de qualification ; domaines du profil (indifférent : aucun)
        "ft_filtres": {"natureContrat": ["E2", "FS"]},
        "ft_options": ["secteurs"],       # options du profil appliquées à la recherche
    },
    "job": {
        "label": "Chasseur de Job",
        "mot_poste": "job",               # "offre de job", "mission"...
        "sources": ["france_travail"],    # FT seulement (pas d'alternance → pas de LBA)
        # France Travail : CDD, intérim, saisonnier ; aucun filtre de qualification
        # (qualification=0 écartait les offres « X », 61 % du total en IDF) ni
        # d'expérience ; domaines du profil, indifférent par défaut
        "ft_filtres": {"typeContrat": ["CDD", "MIS", "SAI"]},
        "ft_options": ["secteurs", "themes"],
        "ft_exclure_alternance": True,    # les contrats d'alternance en CDD sont écartés
        "limite_lot": 100,                # analyse 100 offres par run (le reste aux runs suivants)
        # Sirene (D259) : codes NAF des grands domaines et exclusions du job
        # (naf_job.txt), ni syndicat de copropriété (catégorie juridique 91),
        # ni administration publique (7, D260), ni unité sans salarié, 10 à
        # 249 salariés d'abord, une part égale
        # pour chaque département ; recherche web réduite pour les moins de 10
        "sirene": {"naf_job": True, "categories_juridiques_exclues": ["91", "7"], "sans_salarie_exclu": True,
                   "tailles_d_abord": ["10_49", "50_249"], "par_departement": True},
        "sites_recherche_tpe": 2,
        # La Bonne Boîte v2 avant Sirene (D262)
        "la_bonne_boite": True,
        # Recherche et analyse des offres à chaque campagne (D277) : 20 min au plus
        "offres_duree_min": 20,
    },
    "stage": {
        "label": "Chasseur de Stage",
        "mot_poste": "stage",
        # Pas de LBA (alternance uniquement). France Travail n'a ni type ni
        # nature de contrat « stage » : mots-clés « stage » et « stagiaire »,
        # une requête chacun, réunies et dédoublonnées (D152), alternance
        # (E2, FS) écartée, intitulés filtrés par
        # shared/referentiels/intitules_stage.txt. Aucun filtre de domaine :
        # la liste est courte (73 offres en IDF le 9 octobre 2026 avec
        # « stage » seul) et l'IA juge le domaine (hors domaine : note basse)
        "sources": ["france_travail"],
        "ft_filtres": {"motsCles": ["stage", "stagiaire"]},
        "ft_options": ["secteurs"],
        "ft_sans_domaine": True,          # domaines du profil : pour l'IA seulement
        "ft_exclure_alternance": True,    # natures E2 et FS : champ « alternance » de l'offre
        "ft_intitules_stage": True,       # « stage » doit désigner le poste
        # Sirene (D276) : ni unité sans salarié (tranche NN ou 00 de l'unité
        # légale : 4 adresses validées sur 92 examinées, 3 h de recherche)
        "sirene": {"sans_salarie_exclu": True},
        # Recherche et analyse des offres à chaque campagne (D277) : 10 min au plus
        "offres_duree_min": 10,
    },
}

MODE_DEFAUT = "alternance"

# Modes annoncés, pas encore ouverts : signalés « bientôt disponible » sur la
# page d'accueil, refusés par l'API (aucun depuis l'ouverture du stage)
MODES_A_VENIR: dict[str, dict] = {}

# Page d'accueil : choix du mode
TEXTES_ACCUEIL = {
    "alternance": ("Alternance", "Apprentissage ou professionnalisation : offres et candidatures spontanées."),
    "job":        ("Job", "CDD, intérim, saisonnier : missions courtes."),
    "stage":      ("Stage", "Stage conventionné : offres et candidatures spontanées."),
}


def get_mode(cle):
    """Retourne la config d'un mode, ou le mode par défaut si inconnu."""
    return MODES.get(cle or MODE_DEFAUT, MODES[MODE_DEFAUT])


def verifier_mode(cle) -> str:
    """Mode reçu par l'API : un mode ouvert, sinon ErreurUtilisateur (400).
    Aucun défaut : le mode est toujours donné explicitement."""
    if not cle:
        raise ErreurUtilisateur("Mode manquant : chaque requête indique son mode (paramètre mode=alternance, job ou stage).")
    if cle in MODES_A_VENIR:
        raise ErreurUtilisateur(f"Le mode {cle} n'est pas encore disponible.")
    if cle not in MODES:
        raise ErreurUtilisateur(f"Mode inconnu : {cle}.")
    return cle


def modes_accueil() -> list[dict]:
    """Modes proposés sur la page d'accueil, ouverts puis à venir."""
    return [{"cle": cle, "nom": nom, "texte": texte, "bientot": cle in MODES_A_VENIR}
            for cle, (nom, texte) in TEXTES_ACCUEIL.items()]
