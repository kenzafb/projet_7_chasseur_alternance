"""
scripts/trancher_a_trier.py
===========================
Réponses « à trier » faute de justification vérifiable (phrase mise en gras
par l'IA, lien recopié), revérifiées avec le contrôle du jour, sans nouvel
appel à l'IA (D283). Seuls les refus et les redirections avec un lien pour
postuler sont tranchés ; le reste reste à trier. Lecture seule par défaut.
    venv/bin/python scripts/trancher_a_trier.py --utilisateur 1              # ce qui changerait
    venv/bin/python scripts/trancher_a_trier.py --utilisateur 1 --appliquer  # après validation et sauvegarde
--appliquer : sauvegarde de la base d'abord (DATA_DIR/sauvegardes/), comme
scripts/boite.py. Jamais le texte ni l'objet d'un mail. Codes de sortie :
0 fait, 1 erreur.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_STATUTS = {"envoye": "Envoyée", "a_relancer": "À relancer", "a_repondre": "À répondre", "refus": "Refus",
            "entretien": "Entretien", "reponse": "Réponse reçue", "relancee": "Relancée"}


def main(argv=None) -> int:
    analyse = argparse.ArgumentParser(description="Réponses à trier revérifiées (lecture seule par défaut)")
    analyse.add_argument("--utilisateur", type=int, required=True)
    analyse.add_argument("--appliquer", action="store_true", help="écrire (après validation, base sauvegardée)")
    args = analyse.parse_args(argv)
    from database.boite_db import trancher_a_trier
    from database.compte_envoi_db import lire_compte
    mon_adresse = ((lire_compte(args.utilisateur) or {}).get("adresse") or "").lower()   # jamais le mot de passe
    if args.appliquer:
        from boite.lancement import sauvegarder_base
        print(f"Base sauvegardée : {sauvegarder_base()}")
    lignes = trancher_a_trier(args.utilisateur, mon_adresse, appliquer=args.appliquer)
    tranchees = [x for x in lignes if x["decision"]]
    for x in lignes:
        statut = (f" ; statut {_STATUTS.get(x['statut_avant'], x['statut_avant'])} → "
                  f"{_STATUTS.get(x['statut_apres'], x['statut_apres'])}" if x["statut_apres"] else "")
        quoi = f"{x['decision']}{statut}" if x["decision"] else "reste à trier"
        print(f"  - n° {x['reponse_id']} {x['entreprise']} [{x['mode']}], {x['categorie']} : {quoi}"
              + (f" ({x['raison']})" if x["raison"] else ""))
    print(f"{len(tranchees)} réponse(s) " + ("tranchée(s)." if args.appliquer else
          "à trancher sur " + str(len(lignes)) + ". Lecture seule : --appliquer seulement après validation."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
