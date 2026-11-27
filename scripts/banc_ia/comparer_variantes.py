"""
scripts/banc_ia/comparer_variantes.py
=====================================
Compare des sorties de banc_analyse.py sur le même jeu (D225) : éligibilité
juste, catégorie exacte, écart moyen, temps moyen, et les offres dont la
catégorie ou l'éligibilité change d'une variante à la première.

    venv/bin/python scripts/banc_ia/comparer_variantes.py A=sortie_v2.json B=sortie_fiche.json C=sortie_v2_fiche.json
"""

import sys

from commun import RANG, categorie_du_resultat, lire_json, moyenne  # noqa: E402

from audit_commun import ecrire_json, maintenant  # noqa: E402


def lignes_de(chemin: str) -> dict:
    d = lire_json(chemin)
    t = next(iter(d["par_temperature"].values()))
    return {"version": d.get("version"), "mesures": t["mesures"],
            "par_ref": {x["ref"]: x for x in t["lignes"] if x.get("final")}}


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    variantes = {}
    for a in args:
        nom, _, chemin = a.partition("=")
        variantes[nom] = lignes_de(chemin)
    noms = list(variantes)
    sortie = {"le": maintenant(), "fichiers": dict(a.partition("=")[::2] for a in args), "resume": {}, "changements": {}}
    for nom, v in variantes.items():
        m = v["mesures"]
        sortie["resume"][nom] = {"version": v["version"], "eligibilite_juste": m["eligibilite"]["exactitude"],
                                 "faux_eligibles": len(m["eligibilite"]["faux_eligibles"]),
                                 "faux_ineligibles": len(m["eligibilite"]["faux_ineligibles"]),
                                 "categorie_exacte": m["categorie"]["exacte"],
                                 "ecart_moyen": m["categorie"]["ecart_moyen_rangs"],
                                 "a_deux_rangs_ou_plus": m["categorie"]["a_deux_rangs_ou_plus"],
                                 "temps_moyen_s": m["temps_s"]["moyen"], "reponses_invalides": m["invalides"]}
    reference = variantes[noms[0]]["par_ref"]
    for nom in noms[1:]:
        changes = []
        for ref, x in variantes[nom]["par_ref"].items():
            r = reference.get(ref)
            if not r:
                continue
            ca, cb = categorie_du_resultat(r["final"]), categorie_du_resultat(x["final"])
            if ca != cb or r["final"]["eligible"] != x["final"]["eligible"]:
                attendu = r["attendu"].get("categorie")
                mieux = (abs(RANG.get(cb, 9) - RANG.get(attendu, 9)) - abs(RANG.get(ca, 9) - RANG.get(attendu, 9))
                         if attendu in RANG else None)
                changes.append({"ref": ref, "mode": r["mode"], noms[0]: ca, nom: cb, "attendu": attendu,
                                "eligible": [r["final"]["eligible"], x["final"]["eligible"]],
                                "rapproche_de_l_attendu": None if mieux is None else mieux < 0,
                                "eloigne_de_l_attendu": None if mieux is None else mieux > 0})
        sortie["changements"][f"{noms[0]}->{nom}"] = {
            "offres": len(changes), "rapprochees": sum(1 for c in changes if c["rapproche_de_l_attendu"]),
            "eloignees": sum(1 for c in changes if c["eloigne_de_l_attendu"]), "detail": changes}
    for nom, r in sortie["resume"].items():
        print(nom, r)
    for k, c in sortie["changements"].items():
        print(k, f"{c['offres']} offres changent : {c['rapprochees']} plus proches de l'attendu, {c['eloignees']} plus loin")
    print("->", ecrire_json("comparaison_variantes_" + "_".join(noms), sortie))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
