"""
scripts/comparer_noms.py
========================
Nom montré aujourd'hui (nom commercial) et nom retenu par la règle D285
(marque du site vérifié, sinon enseigne actuelle, sinon raison sociale),
pour les entreprises prêtes à recevoir une candidature, et les relances
déjà rédigées qui citent un nom écarté. Lecture seule : rien n'est écrit.
    venv/bin/python scripts/comparer_noms.py [--utilisateur 1] [--exemples 15] [--base sqlite:///…]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.append(str(Path(__file__).resolve().parent))   # après le dépôt : scripts/boite.py ne masque pas boite/

from audit_commun import url_base, url_lecture_seule  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--utilisateur", type=int, default=1)
    ap.add_argument("--exemples", type=int, default=15)
    ap.add_argument("--contactees", action="store_true", help="aussi les entreprises déjà contactées")
    ap.add_argument("--base", help="URL SQLite (lecture seule ; défaut : DATABASE_URL)")
    args = ap.parse_args(argv)
    import os
    os.environ["DATABASE_URL"] = url_lecture_seule(url_base(args.base))
    from database.connexion import SessionLocal
    from database.models import Entreprise, Relance
    from shared.modes import MODES
    from spontanees.envoi import pretes
    from spontanees.noms_entreprise import nom_retenu, raison_sociale
    from boite.relances import nom_ecarte_cite
    uid = args.utilisateur
    ids = {}
    for mode in MODES:
        for x in pretes(uid, mode):
            ids.setdefault(x["id"], []).append(mode)
    with SessionLocal() as db:
        entreprises = {e.id: e for e in db.query(Entreprise).filter(Entreprise.id.in_(ids))} if ids else {}
        lignes = []
        for eid, modes in ids.items():
            e = entreprises[eid]
            avant = (e.nom_commercial or raison_sociale(e) or "?").strip()
            apres, source = nom_retenu(e)
            lignes.append((eid, "/".join(modes), avant, apres, source, raison_sociale(e)))
        autre_rs = [x for x in lignes if x[2].upper() != (x[5] or x[2]).upper()]
        changent = [x for x in lignes if x[2] != x[3]]
        print(f"Entreprises prêtes : {len(lignes)} ; nom montré différent de la raison sociale actuelle : "
              f"{len(autre_rs)} ; nom qui changerait avec la règle : {len(changent)}.")
        print(f"\n{min(args.exemples, len(changent))} exemple(s), avant → après (d'où vient le nom) :")
        for eid, modes, avant, apres, source, rs in changent[:args.exemples]:
            print(f"  - n° {eid} [{modes}] {avant} → {apres} ({source} ; raison sociale : {rs or '?'})")
        gardees = [x for x in autre_rs if x[2] == x[3]]
        if gardees:
            print(f"\nNom montré différent de la raison sociale, gardé ({len(gardees)}) :")
            for eid, modes, avant, _, source, rs in gardees:
                print(f"  - n° {eid} [{modes}] {avant} ({source} ; raison sociale : {rs or '?'})")
        if args.contactees:
            from database.models import EntrepriseMode
            vues = set(ids)
            q = (db.query(Entreprise).join(EntrepriseMode, EntrepriseMode.entreprise_id == Entreprise.id)
                   .filter(EntrepriseMode.user_id == uid, EntrepriseMode.mail_envoye.is_(True)).distinct())
            autres = [(e, nom_retenu(e)) for e in q if e.id not in vues]
            autres = [(e, n) for e, n in autres if n[0] != (e.nom_commercial or raison_sociale(e) or "?").strip()]
            print(f"\nEntreprises déjà contactées dont le nom changerait : {len(autres)} ; exemples :")
            for e, (apres, source) in autres[:args.exemples]:
                print(f"  - n° {e.id} {e.nom_commercial or '?'} → {apres} ({source} ; raison sociale : "
                      f"{raison_sociale(e) or '?'})")
        relances = db.query(Relance).filter_by(user_id=uid).filter(Relance.etat.in_(("proposee", "incertaine"))).all()
        citees = [(r, nom_ecarte_cite(db.get(Entreprise, r.entreprise_id), r.brouillon)) for r in relances]
        citees = [(r, n) for r, n in citees if n]
        print(f"\nRelances rédigées (pas encore parties) : {len(relances)} ; avec un nom écarté : {len(citees)}.")
        for r, n in citees:
            print(f"  - relance n° {r.id} : cite « {n} », nom retenu « {nom_retenu(db.get(Entreprise, r.entreprise_id))[0]} »"
                  " (à rédiger à nouveau avant l'envoi)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
