"""
boite/lancement.py
==================
Relevé complet de la boîte (D240), le même partout : scripts/boite.py
--appliquer (à la main ou par le minuteur chasseur-boite, toutes les
heures) et le début de chaque campagne.

  1. relevé en lecture seule (boite.releve) ;
  2. s'il y a du nouveau : sauvegarde de la base, puis écriture en une
     transaction (boite_db.appliquer) ;
  3. relances proposées (D238), jamais envoyées ; si BOITE_BROUILLONS_GMAIL
     est activé, brouillons de réponse déposés dans Gmail, dans le fil du
     mail reçu, un seul par mail, jamais envoyés (D267, boite/brouillons.py) ;
  4. candidatures faites ailleurs (D269, boite/externes.py) : accusés de
     réception et mails « Chasseur/À rattacher » proposés dans « À
     traiter », jamais créés ;
  5. si BOITE_LIBELLES_GMAIL est activé : rangement Gmail des mails
     nouveaux ou de catégorie changée (D250, boite/libelles.py), jamais
     bloquant ; puis libellé « À rattacher » retiré des mails traités.
"""

from shared import config
from shared.erreurs import ErreurUtilisateur
# Sauvegarde et rotation (D272) : réexportées pour les scripts qui les prennent ici
from shared.sauvegardes import chemin_sqlite, sauvegarder_base  # noqa: F401

VERROU_BOITE = "boite_{}"


def relever_et_appliquer(user_id: int, *, journal=print, fabrique=None, avec_ia: bool = True,
                         depuis_jours: int | None = None, maintenant=None, etape=None) -> dict:
    """Relevé complet (_relever_et_appliquer), et sa fin notée pour la ligne
    « Boîte lue à … » du suivi (D282), qu'il réussisse ou non."""
    from boite import derniere_lecture
    from database.dates import maintenant_utc
    try:
        sortie = _relever_et_appliquer(user_id, journal=journal, fabrique=fabrique, avec_ia=avec_ia,
                                       depuis_jours=depuis_jours, maintenant=maintenant, etape=etape)
    except Exception as e:
        derniere_lecture.noter(user_id, maintenant_utc(), str(e) or type(e).__name__)
        raise
    derniere_lecture.noter(user_id, maintenant_utc())
    return sortie


def _relever_et_appliquer(user_id: int, *, journal=print, fabrique=None, avec_ia: bool = True,
                          depuis_jours: int | None = None, maintenant=None, etape=None) -> dict:
    """Relevé, écriture, relances proposées, brouillons et libellés Gmail. Retourne
    {"decisions", "bilan", "sauvegarde", "relances", "alertes"}. Lève
    ErreurImap ou ErreurUtilisateur (boîte injoignable, compte absent).
    etape(texte) : appelé au début de chaque étape (avancement affiché, D266)."""
    etape = etape or (lambda _texte: None)
    from boite import relances
    from boite.releve import relever
    from database import boite_db
    etape("Lecture de la boîte (rien n'y est modifié)")
    resultat = relever(user_id, fabrique=fabrique, depuis_jours=depuis_jours, avec_ia=avec_ia, journal=journal,
                       maintenant=maintenant)
    decisions = resultat["decisions"]
    sortie = {"decisions": decisions, "bilan": None, "sauvegarde": None, "relances": [],
              "alertes": resultat["alertes"], "rangement": None, "brouillons": None, "externes": None,
              "constat": None}
    if decisions:
        etape(f"Sauvegarde de la base, puis écriture de {len(decisions)} mail(s) rattaché(s)")
        sortie["sauvegarde"] = sauvegarder_base()
        sortie["bilan"] = boite_db.appliquer(user_id, decisions)
    etape("Actions faites dans Gmail (« Envoyés » en lecture seule)")
    try:                                   # constat des actions (D280) : jamais bloquant
        from boite.a_faire import constater
        from boite.imap import Lecture
        from database.dates import maintenant_utc
        from shared.compte_envoi import _compte_complet
        with Lecture(_compte_complet(user_id), fabrique) as lecture:
            sortie["constat"] = constater(user_id, lecture, maintenant or maintenant_utc(), journal=journal)
    except Exception as e:
        sortie["alertes"].append(f"Actions non constatées ({type(e).__name__} : {e}) ; nouvel essai au prochain relevé.")
    etape("Relances proposées (brouillons, rien n'est envoyé)")
    sortie["relances"] = relances.proposer(user_id, maintenant=maintenant, avec_ia=avec_ia, journal=journal)
    if config.brouillons_gmail_actifs():   # brouillons de réponse dans Gmail (D267) : jamais bloquant
        etape("Brouillons de réponse dans Gmail (jamais envoyés)")
        try:
            from boite.brouillons import deposer_en_attente
            sortie["brouillons"] = deposer_en_attente(user_id, fabrique=fabrique, journal=journal)
        except Exception as e:
            sortie["alertes"].append(f"Brouillons Gmail non déposés ({type(e).__name__} : {e}) ; nouvel essai au prochain relevé.")
    etape("Candidatures faites ailleurs (accusés, libellé « À rattacher »)")
    try:                                   # candidatures externes (D269) : proposées, jamais créées ; jamais bloquant
        from boite.externes import reperer
        sortie["externes"] = reperer(user_id, fabrique=fabrique, avec_ia=avec_ia, maintenant=maintenant, journal=journal)
        sortie["alertes"] += sortie["externes"]["alertes"]
    except Exception as e:
        sortie["alertes"].append(f"Candidatures externes non cherchées ({type(e).__name__} : {e}) ; "
                                 "nouvel essai au prochain relevé.")
    try:                                   # rangement Gmail (D250) : jamais bloquant
        from boite.libelles import ranger_au_fil_de_l_eau
        if config.libelles_gmail_actifs():
            etape("Libellés Gmail")
        sortie["rangement"] = ranger_au_fil_de_l_eau(user_id, fabrique=fabrique, journal=journal)
    except Exception as e:
        sortie["alertes"].append(f"Rangement Gmail non fait ({type(e).__name__} : {e}) ; nouvel essai au prochain relevé.")
    try:                                   # libellé « À rattacher » retiré après traitement (D269)
        from boite.externes import retirer_libelles
        retirer_libelles(user_id, fabrique=fabrique, journal=journal)
    except Exception as e:
        sortie["alertes"].append(f"Libellé « À rattacher » non retiré ({type(e).__name__} : {e}) ; "
                                 "nouvel essai au prochain relevé.")
    return sortie


def au_debut_de_campagne(user_id: int, journal) -> str:
    """Relevé au lancement d'une campagne : jamais bloquant. Retourne une
    ligne de bilan pour le journal ("" si rien)."""
    from boite.imap import ErreurImap
    from shared.verrous import Verrou
    verrou = Verrou(VERROU_BOITE.format(user_id))
    if not verrou.prendre():
        return "Boîte : relevé déjà en cours ailleurs, pas de relevé en début de campagne."
    try:
        r = relever_et_appliquer(user_id, journal=journal)
    except (ErreurImap, ErreurUtilisateur, OSError) as e:
        return f"Boîte : relevé impossible ({e}) ; la campagne continue."
    except Exception as e:   # compte d'envoi illisible, IA, base... : jamais bloquant
        return f"Boîte : relevé impossible ({type(e).__name__}) ; la campagne continue."
    finally:
        verrou.liberer()
    b = r["bilan"] or {}
    return (f"Boîte : {len(r['decisions'])} nouveau(x) mail(s) rattaché(s), {b.get('statuts', 0)} statut(s) changé(s), "
            f"{len(r['relances'])} relance(s) proposée(s).")
