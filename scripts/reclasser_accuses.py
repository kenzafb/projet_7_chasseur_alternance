"""
scripts/reclasser_accuses.py
============================
Accusés de réception d'une plateforme de recrutement pris pour des
redirections avant D292 (Devoteam, 21 décembre 2026) : la réponse devient
« accusé de réception », sa fausse action « postuler » disparaît (ouverte ou
déjà fermée au bouton), et le statut « à répondre » qu'elle avait posé
revient à l'ancien si personne ne l'a changé depuis. Lecture seule par
défaut, sans IA ; jamais le texte d'un mail affiché.

    venv/bin/python scripts/reclasser_accuses.py --utilisateur 1
    ... --appliquer        # après validation, services arrêtés

Codes de sortie : 0 fait (ou lecture seule), 1 refus.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.append(str(Path(__file__).resolve().parent))      # après la racine : scripts/boite.py masquerait boite/

from boite import tri  # noqa: E402  (avant remettre_a_zero, qui met scripts/ en tête du chemin)


def a_reclasser(user_id: int) -> list[dict]:
    from database.connexion import SessionLocal
    from database.models import Entreprise, ReponseMail
    with SessionLocal() as db:
        out = []
        for r in (db.query(ReponseMail).filter_by(user_id=user_id, type="humaine", categorie="redirection",
                                                  etat="traitee").order_by(ReponseMail.id)):
            phrase = tri.regle_accuse(r.texte) or (r.objet if tri.accuse_par_objet(r.objet, r.texte) else "")
            if phrase:
                e = db.query(Entreprise).filter_by(id=r.entreprise_id, user_id=user_id).first()
                out.append({"id": r.id, "nom": (e.nom_commercial if e else "?")[:60], "mode": r.mode,
                            "recu_le": r.recu_le, "phrase": phrase[:300], "statut": bool(r.statut_apres),
                            "avant": r.statut_avant, "apres": r.statut_apres})
        return out


def reclasser(user_id: int, ligne: dict) -> str:
    """Écrit le changement d'une réponse ; dit ce qui a été fait du statut."""
    from database import boite_db
    from database.connexion import SessionLocal
    from database.models import ReponseMail
    message = boite_db.annuler(user_id, ligne["id"])["message"] if ligne["statut"] else ""
    with SessionLocal() as db:
        r = db.query(ReponseMail).filter_by(user_id=user_id, id=ligne["id"]).one()
        r.categorie, r.justification, r.actions = "accuse", ligne["phrase"], []
        r.brouillon, r.brouillon_note = "", ""
        db.commit()
    return message


def main(argv=None, afficher=print) -> int:
    from shared import config
    analyse = argparse.ArgumentParser(description="Accusés pris pour des redirections (lecture seule par défaut)")
    analyse.add_argument("--utilisateur", type=int, required=True)
    analyse.add_argument("--appliquer", action="store_true", help="écrire en base (après validation)")
    args = analyse.parse_args(argv)
    if args.appliquer:
        from remettre_a_zero import application_lancee, fichier_base
        if lancee := application_lancee(fichier_base(config.DATABASE_URL)):
            afficher("Refus : application ou planificateur lancé, arrête les services d'abord.\n  " + "\n  ".join(lancee))
            return 1
    lignes = a_reclasser(args.utilisateur)
    for x in lignes:
        statut = f" ; statut « {x['apres']} » remis à « {x['avant']} »" if x["statut"] else ""
        afficher(f"réponse n° {x['id']} {x['nom']} [{x['mode']}], {x['recu_le']:%d/%m %H:%M} UTC : redirection -> "
                 f"accusé de réception, action retirée{statut}")
        if args.appliquer and (message := reclasser(args.utilisateur, x)):
            afficher(f"    {message}")
    afficher(f"{len(lignes)} réponse(s) reclassée(s)." if args.appliquer else
             f"{len(lignes)} réponse(s) à reclasser. Lecture seule : --appliquer seulement après validation.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
