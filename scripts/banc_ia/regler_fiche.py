"""
scripts/banc_ia/regler_fiche.py
===============================
Réglage de la note déterministe de la fiche (shared/fiche_offre.py, D225),
sur la moitié « réglage » du banc SEULEMENT (audit_exports/banc_reglage.json) :
grille sur les pondérations (couverture, familles), le décalage et le nombre
de compétences qui donne pleine confiance ; critère : catégorie exacte, puis
écart moyen. Éligibilité : règles Python seules (raisons_sans_ia), comme la
variante B du banc. Sans IA, sans réseau, rien n'est écrit en base.

    venv/bin/python scripts/banc_ia/regler_fiche.py audit_exports/banc_reglage.json

Sortie : audit_exports/reglage_fiche_<date>.json ; meilleur réglage à
recopier dans shared/fiche_offre.NOTE.
"""

import argparse
import itertools
import os
import sys
import time

os.environ.setdefault("CHASSEUR_ENV_FILE", os.devnull)

from commun import RANG, charger_reference, moyenne, profil_de  # noqa: E402

from audit_commun import ecrire_json, maintenant  # noqa: E402


def caracteristiques(ref: dict) -> list[dict]:
    from shared.eligibilite import raisons_sans_ia
    from shared.fiche_offre import fiche
    out = []
    for o in ref["offres"]:
        if (o.get("attendu") or {}).get("categorie") not in RANG:
            continue
        p = profil_de(ref, o)
        f = fiche(o, p, o["mode"])
        out.append({"ref": o["ref"], "mode": o["mode"], "attendu": o["attendu"]["categorie"],
                    "eligible": not raisons_sans_ia(o, p, o["mode"]), **f["mesures"], "a_eviter": bool(f["a_eviter"])})
    return out


def evaluer(lignes: list[dict], reglage: dict) -> dict:
    from shared.fiche_offre import categorie_de_la_note, note
    ecarts = []
    for x in lignes:
        n = 1 if x["a_eviter"] else note(x["couverture"], x["familles"], x["competences_metier"] > 0, reglage,
                                         nombre=x["competences_metier"])
        cat = categorie_de_la_note(n) if x["eligible"] else "Hors sujet"
        ecarts.append(abs(RANG[cat] - RANG[x["attendu"]]))
    return {"exacte": round(sum(1 for e in ecarts if e == 0) / len(ecarts), 3), "ecart_moyen": moyenne(ecarts),
            "a_deux_rangs_ou_plus": sum(1 for e in ecarts if e >= 2)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("reference")
    args = ap.parse_args(argv)
    lignes = caracteristiques(charger_reference(args.reference))
    essais = []
    for pc, dec, pleines in itertools.product([i / 10 for i in range(11)], [0, 1, 2, 3], [1, 2, 3, 4, 6, 8]):
        reglage = {"poids_couverture": pc, "poids_familles": round(1 - pc, 1), "decalage": dec,
                   "competences_pleines": pleines}
        essais.append({"reglage": reglage, **evaluer(lignes, reglage)})
    essais.sort(key=lambda e: (-e["exacte"], e["ecart_moyen"], e["a_deux_rangs_ou_plus"]))
    print(f"{len(lignes)} offres annotées ; meilleurs réglages :")
    for e in essais[:5]:
        print("  ", e)
    print("->", ecrire_json(f"reglage_fiche_{time.strftime('%Y%m%d_%H%M%S')}",
                           {"le": maintenant(), "reference": args.reference, "offres": len(lignes),
                            "meilleurs": essais[:20], "lignes": lignes}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
