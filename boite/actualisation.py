"""
boite/actualisation.py
======================
« Actualiser la boîte » depuis le suivi des candidatures (D266) : le même
relevé complet que le relevé horaire (boite/lancement.relever_et_appliquer :
relevé en lecture seule, tri, écriture après sauvegarde, relances proposées,
libellés Gmail si BOITE_LIBELLES_GMAIL), en arrière-plan, pour l'utilisateur
connecté seulement. Jamais d'envoi.

Mêmes refus que scripts/boite.py --appliquer : une campagne tourne, un
relevé ou un envoi de candidatures de l'utilisateur est en cours (verrous
partagés « boite_<id> » et « spontanees_<id> », D213).
"""

import threading

from database.dates import maintenant_affichage
from shared.erreurs import ErreurUtilisateur
from shared.pipelines import BOITE, SPONTANEES
from shared.verrous import CAMPAGNE, Verrou, nom_pipeline, occupes

def resume(r: dict) -> list[str]:
    """Bilan lisible d'un relevé (relever_et_appliquer)."""
    b = r["bilan"] or {}
    lignes = [f"{len(r['decisions'])} nouveau(x) mail(s) rattaché(s) à une candidature",
              f"{b.get('statuts', 0)} statut(s) changé(s), {b.get('invalidees', 0)} adresse(s) invalidée(s)",
              f"{len(r['relances'])} relance(s) proposée(s), à valider dans la liste de l'envoi programmé (rien n'est envoyé)"]
    if b.get("a_renvoyer"):
        lignes.append("Prêtes à renvoyer au secours : " + ", ".join(b["a_renvoyer"]))
    if b.get("sans_contact"):
        lignes.append("Sans autre adresse : " + ", ".join(b["sans_contact"]))
    if (x := r.get("externes")) and x.get("proposees"):
        lignes.append(f"{x['proposees']} candidature(s) faite(s) ailleurs proposée(s) dans « À faire » "
                      "(rien n'est créé sans ta confirmation)")
    if (d := r.get("brouillons")) is not None:
        lignes.append(f"Gmail : {d['deposes']} brouillon(s) déposé(s), à relire et envoyer toi-même")
        if d.get("impossibles"):
            lignes.append(f"⚠️ {d['impossibles']} brouillon(s) de candidature impossible(s) : profil du mode incomplet")
    if (c := r.get("constat")) and c.get("fermees"):
        lignes.append(f"{sum(c['fermees'].values())} action(s) faite(s) dans Gmail, fermée(s)")
    if (g := r.get("rangement")) is not None:
        lignes.append(f"Gmail : {g.get('ranges', 0)} mail(s) rangé(s) sous un libellé, {g.get('archives', 0)} archivé(s)"
                      + (f", {g['fermees']} action(s) fermée(s) (archivée(s) par toi)" if g.get("fermees") else ""))
    lignes += [f"⚠️ {a}" for a in r["alertes"]]
    return lignes


def lancer(user_id: int, pipelines, *, fabrique=None, avec_ia: bool = True) -> None:
    """Démarre le relevé dans un fil ; ErreurUtilisateur s'il ne peut pas partir."""
    if CAMPAGNE in occupes():
        raise ErreurUtilisateur("Une campagne tourne : elle relève la boîte à son début. Réessaie après sa fin.")
    envoi = Verrou(nom_pipeline(SPONTANEES, user_id))
    if not envoi.prendre():
        raise ErreurUtilisateur("Une recherche ou un envoi de candidatures tourne : réessaie quand il aura fini.")
    if not pipelines.demarrer(BOITE, user_id, etape="Connexion à la boîte", message=""):
        envoi.liberer()
        raise ErreurUtilisateur("Relevé de la boîte déjà en cours (ici ou par le relevé horaire).")

    def journal(message: str):
        pipelines.maj(BOITE, user_id, message=str(message).strip()[:300])
        pipelines.log(user_id, f"[boîte] {message}")

    def etape(texte: str):
        pipelines.maj(BOITE, user_id, etape=texte, message="")

    def travail():
        from boite.imap import ErreurImap
        from boite.lancement import relever_et_appliquer
        champs = {}
        try:
            r = relever_et_appliquer(user_id, journal=journal, fabrique=fabrique, avec_ia=avec_ia,
                                     etape=etape)
            champs = {"resume": resume(r), "erreur": None, "message": "Relevé terminé"}
        except (ErreurImap, ErreurUtilisateur, OSError) as e:
            champs = {"resume": None, "erreur": str(e), "message": "Relevé impossible"}
        except Exception as e:     # base, IA... : dit, jamais silencieux
            champs = {"resume": None, "erreur": f"{type(e).__name__} : {e}", "message": "Relevé interrompu"}
            pipelines.log(user_id, f"❌ [boîte] {type(e).__name__} : {e}")
        finally:
            envoi.liberer()
            pipelines.terminer(BOITE, user_id, etape=None, fini_le=maintenant_affichage().strftime("%d/%m à %H:%M"),
                               **champs)

    threading.Thread(target=travail, daemon=True, name=f"boite-{user_id}").start()
