"""
scripts/mesurer_accuses.py
==========================
Mesure en LECTURE SEULE de la catégorie « accusé de réception » (D270) :
le tri actuel (règle, puis IA) refait sur les réponses humaines déjà en
base, comparé à la catégorie enregistrée ; combien de « positive » sont en
fait des accusés, avec des exemples, et ce que la nouvelle catégorie change
ailleurs. Puis les lignes de la mesure annotée (mesure.csv, D229) :
catégorie annotée, enregistrée, et celle du tri actuel.

Le texte d'une réponse d'archive (gardée sans texte, D232) est relu dans la
boîte (« Tous les messages », puis la Corbeille, D233) : SEARCH HEADER
Message-ID, BODY.PEEK seulement (boite.imap.Lecture),
drapeaux relevés avant et après. Base ouverte en lecture seule. Rien n'est
écrit, ni en base ni dans la boîte ; --plan écrit un plan JSON (droits 600)
des réponses « positive » qui deviendraient « accuse », à appliquer
seulement après accord.

Usage :
    venv/bin/python scripts/mesurer_accuses.py [--utilisateur 1] [--csv ~/mesure_boite/mesure.csv]
                                               [--sans-ia] [--plan FICHIER.json]
"""

import argparse
import csv
import json
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from boite import mail, tri                         # noqa: E402
from boite.imap import Lecture                      # noqa: E402
from database.connexion import SessionLocal         # noqa: E402
from database.dates import depuis_base, en_texte    # noqa: E402
from database.models import Entreprise, ReponseMail  # noqa: E402


def trier(texte: str, avec_ia: bool) -> dict:
    """Tri actuel : règle d'abord, puis l'IA (ou rien, sans IA)."""
    if phrase := tri.regle_accuse(texte):
        return {"categorie": "accuse", "justification": phrase, "par": "règle", "a_trier": ""}
    if not avec_ia:
        return {"categorie": "", "justification": "", "par": "", "a_trier": "sans IA"}
    return {**tri.trier(texte), "par": "IA"}


def textes_de_la_boite(message_ids: list[str], *, compte: dict, fabrique=None) -> tuple[dict, bool]:
    """{Message-ID: texte} relus dans « Tous les messages », puis dans la
    Corbeille (mails de l'archive alternance qui y sont passés, D233) ;
    drapeaux inchangés ?"""
    from boite.libelles import _retrouver
    textes, inchanges = {}, True
    if not message_ids:
        return textes, inchanges
    with Lecture(compte, fabrique) as lecture:
        speciaux = lecture.dossiers_speciaux()
        for attribut in ("\\All", "\\Trash"):
            reste = [m for m in message_ids if m not in textes]
            if attribut not in speciaux or not reste:
                continue
            lecture.examiner(speciaux[attribut])
            trouves = _retrouver(lecture, reste)
            par_uid = {us[0]: mid for mid, us in trouves.items() if len(us) == 1}
            uids = sorted(par_uid)
            avant = lecture.drapeaux(uids)
            corps = lecture.messages(uids)
            inchanges = inchanges and avant == lecture.drapeaux(uids)
            textes.update({par_uid[u]: mail.texte(mail.lire(o)) for u, o in corps.items() if u in par_uid})
    return textes, inchanges


def mesurer(user_id: int, *, avec_ia: bool = True, compte: dict | None = None, fabrique=None) -> dict:
    from shared.compte_envoi import _compte_complet
    with SessionLocal() as db:
        noms = {e.id: e.nom_commercial or "?" for e in db.query(Entreprise).filter_by(user_id=user_id)}
        reponses = [{"id": r.id, "message_id": r.message_id, "recu_le": r.recu_le, "expediteur": r.expediteur,
                     "objet": r.objet, "entreprise": noms.get(r.entreprise_id, ""), "mode": r.mode, "etat": r.etat,
                     "categorie": r.categorie, "texte": r.texte}
                    for r in db.query(ReponseMail).filter_by(user_id=user_id, type="humaine").order_by(ReponseMail.recu_le)]
    sans_texte = [r["message_id"] for r in reponses if not (r["texte"] or "").strip()]
    relus, drapeaux_ok = textes_de_la_boite(sans_texte, compte=compte or _compte_complet(user_id), fabrique=fabrique)
    for r in reponses:
        texte = (r["texte"] or "").strip() or relus.get(r["message_id"], "")
        r["source_texte"] = "base" if (r["texte"] or "").strip() else ("boîte" if texte else "introuvable")
        r["nouveau"] = trier(texte, avec_ia) if texte else {"categorie": "", "justification": "", "par": "",
                                                             "a_trier": "texte introuvable"}
    return {"reponses": reponses, "drapeaux_inchanges": drapeaux_ok}


def lire_csv(chemin: Path, reponses: list[dict]) -> list[dict]:
    """Lignes de mesure.csv, avec la réponse en base de même expéditeur et même minute."""
    index = {(r["expediteur"], depuis_base(r["recu_le"]).strftime("%Y-%m-%d %H:%M")): r for r in reponses}   # CSV en UTC
    par_exp = Counter(r["expediteur"] for r in reponses)
    lignes = list(csv.DictReader(chemin.open(encoding="utf-8")))
    for l in lignes:
        l["reponse"] = index.get((l["expediteur"], l["date"])) or (
            next(r for r in reponses if r["expediteur"] == l["expediteur"]) if par_exp[l["expediteur"]] == 1 else None)
    return lignes


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--utilisateur", type=int, default=1)
    p.add_argument("--csv", type=Path, default=Path.home() / "mesure_boite" / "mesure.csv")
    p.add_argument("--sans-ia", action="store_true")
    p.add_argument("--plan", type=Path)
    args = p.parse_args(argv)
    m = mesurer(args.utilisateur, avec_ia=not args.sans_ia)
    reps = m["reponses"]
    print(f"Réponses humaines en base : {len(reps)} (texte : {Counter(r['source_texte'] for r in reps)}) ; "
          f"drapeaux inchangés par la lecture : {m['drapeaux_inchanges']}")
    trans = Counter((r["categorie"] or "—", r["nouveau"]["categorie"] or "—") for r in reps)
    print("\nCatégorie enregistrée → tri actuel :")
    for (a, n), k in sorted(trans.items(), key=lambda x: -x[1]):
        print(f"  {a:>13} → {n:<13} {k}{'' if a == n else '   ← change'}")
    positives = [r for r in reps if r["categorie"] == "positive"]
    accuses = [r for r in positives if r["nouveau"]["categorie"] == "accuse"]
    print(f"\n« positive » en base : {len(positives)} ; en fait des accusés (tri actuel) : {len(accuses)}")
    nouveaux = [r for r in reps if r["nouveau"]["categorie"] == "accuse"]
    print(f"Classées « accuse » par le tri actuel : {len(nouveaux)} "
          f"(règle {sum(1 for r in nouveaux if r['nouveau']['par'] == 'règle')}, IA {sum(1 for r in nouveaux if r['nouveau']['par'] == 'IA')})")
    changes = [r for r in reps if (r["categorie"] or "") != (r["nouveau"]["categorie"] or "")]
    print(f"\nRéponses dont la catégorie change : {len(changes)}")
    for r in changes + [r for r in positives if r not in changes]:
        print(f"- #{r['id']} {en_texte(r['recu_le'], '%Y-%m-%d')} {r['entreprise'][:30]} ({r['mode']}, {r['etat']}) "
              f"<{r['expediteur']}> {r['objet'][:70]}\n    {r['categorie'] or '—'} → {r['nouveau']['categorie'] or '—'} "
              f"({r['nouveau']['par']}) « {r['nouveau']['justification'][:140]} »")
    if args.csv.exists():
        lignes = lire_csv(args.csv, reps)
        print(f"\n{args.csv} : {len(lignes)} ligne(s) ; « positive » proposée : "
              f"{sum(1 for l in lignes if l['categorie_proposee'] == 'positive')}, annotée : "
              f"{sum(1 for l in lignes if l['annotation'] == 'positive')}")
        for l in lignes:
            r = l["reponse"]
            if l["type"] != "humaine":
                continue
            nouveau = r["nouveau"]["categorie"] if r else "(introuvable en base)"
            marque = "" if nouveau == l["annotation"] else "   ← diffère de l'annotation"
            print(f"  n°{l['n']} {l['entreprise'][:28]:<28} annoté {l['annotation']:<13} proposé {l['categorie_proposee']:<13} "
                  f"tri actuel {nouveau}{marque}")
    if args.plan:
        plan = [{"id": r["id"], "message_id": r["message_id"], "avant": "positive", "apres": "accuse",
                 "phrase": r["nouveau"]["justification"], "entreprise": r["entreprise"], "mode": r["mode"]}
                for r in accuses]
        args.plan.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
        os.chmod(args.plan, 0o600)
        print(f"\nPlan écrit : {args.plan} ({len(plan)} réponse(s)), rien n'est appliqué.")


if __name__ == "__main__":
    main()
