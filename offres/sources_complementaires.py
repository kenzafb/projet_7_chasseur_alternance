"""
offres/sources_complementaires.py
=================================
Recherche dans les sources cochées du profil du mode, après France Travail
et La Bonne Alternance : Jooble (D223) et sites carrières des entreprises
(D224). Les offres sont écrites « non analysées », comme les autres, sans
celles déjà en base ni les doublons d'une offre France Travail (même titre,
même entreprise, même ville) ; les règles Python et l'analyse différée
s'appliquent ensuite comme aux autres offres.
"""

from database.candidatures_db import ajouter_candidature, lire_candidatures
from offres.analyse import marquer_non_analysee
from shared.journal import journaliser
from shared.sources_offres import cle_doublon, cles_france_travail, sources_du_profil  # noqa: F401 (routes)


def _ecrire(user_id, mode, profil, offres, reste, deja, cles, log, nom) -> int:
    """cles : {"ft": clés des offres France Travail, "ajoutees": clés des offres déjà écrites ici}."""
    ajoutees = doublons = 0
    for offre in offres:
        cle = cle_doublon(offre.get("titre"), offre.get("entreprise"), offre.get("lieu"))
        if offre["id"] in deja or (cle and cle in cles["ajoutees"]):
            continue
        if cle and cle in cles["ft"]:
            doublons += 1
            continue
        if ajoutees >= reste:
            log(f"  Limite : {reste} offres {nom} sur {len(offres)}")
            break
        marquer_non_analysee(offre, mode=mode, verbeux=False, profil=profil)
        if ajouter_candidature(user_id, offre, mode=mode):
            ajoutees += 1
            deja.add(offre["id"])
            if cle:
                cles["ajoutees"].add(cle)
    log(f"✅ {nom} : {ajoutees} offres ajoutées" + (f", {doublons} doublons de France Travail écartés" if doublons else ""))
    return ajoutees


def rechercher(user_id: int, mode: str, profil: dict, reste: int, log=journaliser, session=None) -> int:
    """Offres ajoutées, toutes sources cochées confondues, au plus reste."""
    sources = sources_du_profil(profil)
    if not sources or reste <= 0:
        if sources:
            log("ℹ️  Jooble et sites carrières ignorés : limite d'offres atteinte")
        return 0
    existantes = lire_candidatures(user_id, mode=mode)
    deja = {o["id"] for o in existantes}
    cles = {"ft": cles_france_travail(existantes), "ajoutees": set()}
    total = 0
    if "jooble" in sources:
        from offres import jooble
        log("🔍 Recherche Jooble démarrée")
        bilan = jooble.rechercher(profil, mode, log=log, session=session)
        log(f"  Jooble ({', '.join(bilan['lieux'])}) : {bilan['recues']} offres reçues en {bilan['requetes']} "
            f"requêtes, {len(bilan['offres'])} du mode en Île-de-France")
        total += _ecrire(user_id, mode, profil, bilan["offres"], reste - total, deja, cles, log, "Jooble")
    if "ats" in sources and reste - total > 0:
        from database.entreprises_db import entreprises_avec_ats
        from offres import ats
        entreprises = entreprises_avec_ats(user_id)
        log(f"🔍 Sites carrières : {len(entreprises)} entreprises au logiciel de recrutement connu")
        bilan = ats.rechercher(entreprises, mode, log=log, session=session)
        total += _ecrire(user_id, mode, profil, bilan["offres"], reste - total, deja, cles, log, "Sites carrières")
    return total
