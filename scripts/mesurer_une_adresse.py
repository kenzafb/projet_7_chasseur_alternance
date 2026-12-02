"""
scripts/mesurer_une_adresse.py
==============================
Mesure de D228, en LECTURE SEULE (SQLite mode=ro, rien n'est écrit) : pour
les entreprises prêtes à envoyer (pas encore envoyées, au moins une adresse
validée), par mode, le nombre d'adresses visées par envoi avant D228 (toutes
les validées, règles de D227) et après (une seule), et la liste des
adresses désormais exclues : mot de D228 (marketing, sales, support...) ou
variante d'un autre pays quand une autre adresse existe.

    venv/bin/python scripts/mesurer_une_adresse.py --base ../chasseur/data/chasseur_v2.db
"""

import argparse
import collections
import json
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.destinataire import choisir  # noqa: E402
from shared.validation_emails import contient_mot, emails_douteux, mot_ecarte, regles  # noqa: E402

# Mots ajoutés par D228 à [mots_ecartes] : retirés pour retrouver la règle d'avant
MOTS_D228 = {"marketing", "communication", "presse", "partner", "partenaire", "sales", "ventes", "commercial",
             "support", "serviceclient", "zendesk", "helpdesk", "devrelations", "investor", "invest", "mydata", "dpd", "dsa", "wmaster"}


def ecartee_avant(adresse: str) -> bool:
    """Règle de D227 : mots d'avant D228, entier, partie entière ou début (6 lettres et plus)."""
    local = adresse.lower().rpartition("@")[0]
    return contient_mot(local, regles()["mots_ecartes"] - MOTS_D228, debut=6)


def mesurer(base: Path, envoyees: bool = False) -> dict:
    """envoyees : les entreprises déjà envoyées (hors historique), « avant »
    étant leurs vrais destinataires (mail_destinataires)."""
    cx = sqlite3.connect(f"file:{base}?mode=ro", uri=True)
    lignes = cx.execute(f"""
        SELECT m.mode, e.id, e.nom_commercial, e.emails_trouves, e.extra, m.mail_destinataires
        FROM entreprises_modes m JOIN entreprises e ON e.id = m.entreprise_id
        WHERE m.mail_envoye = {1 if envoyees else 0} AND m.historique = 0 ORDER BY m.mode, m.id""").fetchall()
    cx.close()
    par_mode = collections.defaultdict(lambda: {"entreprises": 0, "adresses_avant": 0, "adresses_apres": 0,
                                                "repartition_avant": collections.Counter(), "sans_adresse_apres": 0})
    exclues, details = [], []
    for mode, eid, nom, emails, extra, destinataires in lignes:
        extra = json.loads(extra or "{}")
        trouves = json.loads(emails or "[]")
        douteux = set(emails_douteux({"emails_trouves": trouves, **{c: extra.get(c) for c in (
            "emails_douteux", "emails_non_valides", "site_verifie", "validation_emails")}}))
        valides = [a for a in trouves if a not in douteux and not ecartee_avant(a)]
        avant = [a.lower() for a in json.loads(destinataires or "[]")] if envoyees else valides
        if not avant:
            continue
        apres_valides = [a for a in (valides if envoyees else avant) if not mot_ecarte(a)]
        choix = choisir(apres_valides, extra.get("destinataire_choisi"))
        m = par_mode[mode]
        m["entreprises"] += 1
        m["adresses_avant"] += len(avant)
        m["repartition_avant"][len(avant)] += 1
        m["adresses_apres"] += 1 if choix["adresse"] else 0
        m["sans_adresse_apres"] += 0 if choix["adresse"] else 1
        for a in avant:
            if mot_ecarte(a):
                exclues.append({"mode": mode, "id": eid, "nom": nom, "adresse": a, "raison": "ne sert pas à recruter"})
            elif envoyees and a in douteux:
                exclues.append({"mode": mode, "id": eid, "nom": nom, "adresse": a,
                                "raison": "à valider à la main (nominative, ou site vérifié par le titre seul)"})
        exclues += [{"mode": mode, "id": eid, "nom": nom, "adresse": a, "raison": r} for a, r in choix["ecartees"]]
        if len(avant) > 1 or not choix["adresse"]:
            details.append({"mode": mode, "id": eid, "nom": nom, "avant": avant, "retenue": choix["adresse"],
                            "raison": choix["raison"], "secours": choix["secours"]})
    return {"par_mode": {k: {**v, "repartition_avant": dict(sorted(v["repartition_avant"].items()))}
                         for k, v in par_mode.items()},
            "exclues": exclues, "plusieurs_adresses": details}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", type=Path, required=True, help="fichier SQLite, ouvert en lecture seule")
    ap.add_argument("--json", type=Path, help="écrit aussi le résultat dans ce fichier")
    ap.add_argument("--envoyees", action="store_true",
                    help="entreprises déjà envoyées : leurs vrais destinataires contre l'adresse retenue maintenant")
    args = ap.parse_args(argv)
    r = mesurer(args.base, args.envoyees)
    for mode, m in r["par_mode"].items():
        print(f"{mode} : {m['entreprises']} entreprises {'envoyées' if args.envoyees else 'prêtes'} ; adresses par envoi : {m['adresses_avant']} avant, "
              f"{m['adresses_apres']} après ; répartition avant {m['repartition_avant']} ; "
              f"{m['sans_adresse_apres']} sans adresse après")
    print(f"Adresses désormais exclues : {len(r['exclues'])}")
    for x in r["exclues"]:
        print(f"  [{x['mode']}] {x['id']} {x['nom']} : {x['adresse']} ({x['raison']})")
    print("Entreprises à plusieurs adresses (avant) ou sans adresse (après) :")
    for d in r["plusieurs_adresses"]:
        print(f"  [{d['mode']}] {d['nom']} : {len(d['avant'])} -> {d['retenue'] or 'aucune'}"
              + (f" ({d['raison']})" if d["retenue"] else "") + (f", secours {d['secours']}" if d["secours"] else ""))
    if args.json:
        args.json.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
