"""
scripts/rejouer_jooble.py
=========================
Rejeu du filtre Jooble (D244) sur des réponses brutes déjà enregistrées par
scripts/mesurer_jooble.py (audit_exports/jooble_brut_<date>/) : AUCUN appel
à l'API, aucun quota consommé. Base ouverte en lecture seule (profil du mode).

Pour chaque offre distincte : lieu, type, titre, raison du rejet (mode,
lieu) ou « gardée » ; puis, par mode, combien passent le filtre et combien
restent éligibles aux règles Python (shared/eligibilite.raisons_sans_ia,
extrait seulement : une règle qui ne trouve pas l'information ne rend pas
inéligible). Les offres qui passent le mode mais pas le lieu sont aussi
jugées, à titre indicatif.

    venv/bin/python scripts/rejouer_jooble.py --user 1 --brut audit_exports/jooble_brut_20261202_182209

Sortie : audit_exports/rejeu_jooble_<date>.json et le tableau à l'écran.
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))


def lire_brut(dossier: Path) -> dict[str, list[dict]]:
    """{mode: [job distinct]} ; mode tiré du nom de fichier (« stage_01.json »)."""
    par_mode: dict[str, dict] = {}
    for f in sorted(dossier.glob("*.json")):
        mode = f.stem.split("_")[0]
        d = json.loads(f.read_text(encoding="utf-8"))
        for job in ((d.get("reponse") or d).get("jobs") or []):
            par_mode.setdefault(mode, {}).setdefault(str(job.get("id") or job.get("link") or job.get("title")), job)
    return {m: list(v.values()) for m, v in par_mode.items()}


def rejouer(par_mode: dict[str, list[dict]], profils: dict[str, dict]) -> dict:
    from offres import jooble
    from shared.eligibilite import raisons_sans_ia
    from shared.sources_offres import html_en_texte, offre_du_mode
    sortie = {}
    for mode, jobs in par_mode.items():
        profil = profils.get(mode) or {}
        lignes, bilan = [], Counter()
        for job in jobs:
            raison = jooble.raison_du_rejet(job, mode)
            ligne = {"lieu": job.get("location") or "", "type": job.get("type") or "", "titre": job.get("title") or "",
                     "raison": raison or "gardée", "eligible": None, "ineligible_car": []}
            bilan["recues"] += 1
            du_mode = offre_du_mode(job.get("title") or "", html_en_texte(job.get("snippet") or ""), job.get("type") or "", mode)
            bilan["du_mode"] += du_mode
            if not raison:
                bilan["gardees"] += 1
            if du_mode and profil:
                offre = jooble.normaliser(job, mode, exiger_lieu=False)
                raisons = raisons_sans_ia(offre, profil, mode)
                ligne["eligible"], ligne["ineligible_car"] = not raisons, raisons
                cle = "eligibles_gardees" if not raison else "eligibles_du_mode_hors_lieu"
                bilan[cle] += not raisons
            lignes.append(ligne)
        sortie[mode] = {"bilan": dict(bilan), "offres": lignes, "profil_trouve": bool(profil)}
    return sortie


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--user", type=int, required=True)
    ap.add_argument("--brut", required=True, help="dossier jooble_brut_<date> de mesurer_jooble.py")
    ap.add_argument("--base")
    ap.add_argument("--sortie", help="dossier de sortie (défaut audit_exports/)")
    args = ap.parse_args(argv)
    from audit_commun import SORTIE, ecrire_json, maintenant
    from audit_france_travail import profil_du_mode
    par_mode = lire_brut(Path(args.brut))
    if not par_mode:
        print(f"Aucune réponse enregistrée dans {args.brut}")
        return 1
    resultat = rejouer(par_mode, {m: profil_du_mode(m, args.user, args.base) for m in par_mode})
    for mode, r in resultat.items():
        print(f"\n== {mode} ==")
        for o in r["offres"]:
            elig = "" if o["eligible"] is None else (" | éligible" if o["eligible"] else f" | inéligible : {'; '.join(o['ineligible_car'])}")
            print(f"  [{o['lieu'][:20]:20}] [{o['type'][:20]:20}] {o['titre'][:60]:60} → {o['raison']}{elig}")
        print(f"  Bilan : {r['bilan']}" + ("" if r["profil_trouve"] else " (pas de profil : éligibilité non jugée)"))
    chemin = ecrire_json(f"rejeu_jooble_{maintenant()}", {"brut": str(args.brut), "modes": resultat}, args.sortie or SORTIE)
    print(f"\nSortie : {chemin}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
