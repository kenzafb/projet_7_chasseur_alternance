"""
offres/recherche_mode.py
========================
Recherche d'offres d'un mode, commune à l'interface (bouton « Rechercher »)
et à la campagne (D249) : France Travail, puis La Bonne Alternance (mode
alternance), puis les sources cochées dans le profil (Jooble, sites
carrières). Chaque offre est écrite « non analysée » ; l'analyse vient après.
"""

from database.candidatures_db import ajouter_candidature, lire_candidatures
from offres.analyse import marquer_non_analysee
from shared.journal import journaliser
from shared.modes import get_mode


def _rechercher_lba(cfg_mode: dict, profil: dict, reste: int, max_offres: int, etat, log, recherche_lba) -> dict | None:
    """LBA (mode alternance) : offres seulement, les entreprises à fort
    potentiel n'entrent que par l'étape « Récupérer » (D46). None : LBA
    ignorée, raison déjà écrite (pas de « Aucune offre LBA » en plus)."""
    if "lba" not in cfg_mode["sources"]:
        log("ℹ️  LBA ignorée (mode sans alternance)")
        return None
    if reste <= 0:
        log(f"ℹ️  LBA ignorée : limite de {max_offres} offres atteinte")
        return None
    etat(message="Recherche La Bonne Alternance...", pourcentage=50)
    log("🔍 Recherche La Bonne Alternance démarrée")
    return recherche_lba(profil, log=log)


def ajouter_offres_lba(user_id: int, mode: str, offres_lba: list, reste: int, log):
    """Offres LBA d'une recherche écrites en base, au plus reste, sans celles
    déjà présentes (France Travail les relaie parfois)."""
    ids_existants = {c["id"] for c in lire_candidatures(user_id, mode=mode)}
    nouvelles_lba = [o for o in offres_lba if o["id"] not in ids_existants]
    log(f"  {len(nouvelles_lba)} nouvelles offres LBA (hors doublons FT)")
    if len(nouvelles_lba) > reste:
        # Les suivantes ne sont pas en base : proposées au prochain lancement
        log(f"  Limite : {reste} offres LBA sur {len(nouvelles_lba)}")
        nouvelles_lba = nouvelles_lba[:reste]
    # Écrites « non analysées », archivage par mots-clés seulement
    for offre in nouvelles_lba:
        marquer_non_analysee(offre, verbeux=False)
        ajouter_candidature(user_id, offre, mode=mode)
    if nouvelles_lba:
        log(f"✅ {len(nouvelles_lba)} offres LBA ajoutées")
    return len(nouvelles_lba)


def rechercher_mode(user_id: int, mode: str, profil: dict, max_offres: int, log=journaliser,
                    etat=lambda **_: None, arret=None, note: str = "", recherche_ft=None, recherche_lba=None) -> dict:
    """Toutes les sources du mode, au plus max_offres offres ajoutées.
    arret (événement, optionnel) : regardé entre deux sources. recherche_ft,
    recherche_lba : fonctions de recherche (défaut : celles de offres/).
    Retourne {"ajoutees", "arret"}. Les erreurs remontent."""
    from offres import sources_complementaires
    if recherche_ft is None:
        from offres.recherche import lancer_recherche as recherche_ft
    if recherche_lba is None:
        from offres.la_bonne_alternance import rechercher_offres_pour_profil as recherche_lba
    arrete = lambda: bool(arret is not None and arret.is_set())   # noqa: E731

    def ecrire_en_base(offre):
        ajouter_candidature(user_id, offre, mode=mode)

    etat(message="Recherche France Travail...")
    log(f"🔍 Recherche France Travail démarrée (au plus {max_offres} offres){note}")
    ajoutees_ft = recherche_ft(user_id, profil, max_offres=max_offres, on_offre=ecrire_en_base, mode=mode,
                               log_fn=log) or []
    total = len(ajoutees_ft)
    reste = max_offres - total
    log(f"✅ France Travail terminé : {total} offres ajoutées")
    if arrete():
        return {"ajoutees": total, "arret": True}

    lba = _rechercher_lba(get_mode(mode), profil, reste, max_offres, etat, log, recherche_lba)
    offres_lba = lba["offres"] if lba else []
    if offres_lba:
        total += ajouter_offres_lba(user_id, mode, offres_lba, reste, log)
    elif lba is not None:
        log("ℹ️  Aucune offre LBA récupérée")
    if arrete():
        return {"ajoutees": total, "arret": True}

    # Sources cochées dans le profil du mode : Jooble (D223), sites carrières (D224)
    reste = max(0, reste - min(len(offres_lba), reste))
    if sources_complementaires.sources_du_profil(profil):
        etat(message="Jooble et sites carrières...", pourcentage=75)
        total += sources_complementaires.rechercher(user_id, mode, profil, reste, log=log) or 0
    return {"ajoutees": total, "arret": False}
