"""
scripts/mesurer_jooble.py
=========================
Mesure de Jooble (D223) sur les recherches stage et job d'un utilisateur en
Île-de-France, avant de cocher la source : offres reçues, offres du mode
en Île-de-France, longueur de l'extrait renvoyé, présence de la date, du
lieu, du type de contrat, de l'entreprise, du salaire, et doublons avec les
offres France Travail déjà en base (même titre, même entreprise, même
ville). Base ouverte en lecture seule ; réseau et JOOBLE_API_KEY (.env).

Chaque appel passe par le compteur de l'application (shared/quotas.py,
plafond JOOBLE_PLAFOND_JOUR, 80 par défaut, remis à zéro à minuit UTC) :
un 429 ou le plafond arrête la mesure proprement, avec ce qui a été reçu.
Réponses brutes (sans la clé) dans audit_exports/jooble_brut_<date>/.

    venv/bin/python scripts/mesurer_jooble.py --user 1 --requetes 12
    venv/bin/python scripts/mesurer_jooble.py --user 1 --modes stage --lieux "Île-de-France,Paris"

Sortie : audit_exports/mesure_jooble_<date>.json ; à me transmettre.
"""

import argparse
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from audit_commun import SORTIE, ecrire_json, maintenant, session_lecture  # noqa: E402
from audit_france_travail import profil_du_mode  # noqa: E402


def offres_ft_en_base(user: int, mode: str, base: str | None) -> list[dict]:
    from database.candidatures_db import candidature_vers_dict
    from database.models import Candidature
    with session_lecture(base) as db:
        return [candidature_vers_dict(c) for c in
                db.query(Candidature).filter_by(user_id=user, mode=mode, source="France Travail")]


def resume_longueurs(valeurs: list[int]) -> dict:
    if not valeurs:
        return {}
    return {"moyenne": round(statistics.mean(valeurs)), "mediane": statistics.median(valeurs),
            "min": min(valeurs), "max": max(valeurs)}


def mesurer_mode(mode, profil, lieux, requetes_max, cles_ft, brut, journal):
    import json

    from offres import jooble
    from shared.sources_offres import cle_doublon, html_en_texte, localiser_offre, offre_du_mode
    res = {"mode": mode, "mots_cles": jooble.mots_cles(profil, mode), "lieux": lieux, "requetes": 0, "arret": "",
           "par_lieu": {}}
    vus, offres = set(), []
    for lieu in lieux:
        for mots in res["mots_cles"]:
            page = 1
            while res["requetes"] < requetes_max:
                try:
                    d = jooble.appeler(mots, page, lieu=lieu)
                except (jooble.QuotaJooble, jooble.CleRefusee) as e:
                    res["arret"] = str(e)
                    journal(f"  ⚠️  {e}")
                    break
                except Exception as e:  # noqa: BLE001 (mesure : on garde ce qui a été reçu)
                    res["arret"] = f"{type(e).__name__}"
                    journal(f"  ⚠️  Jooble : {type(e).__name__}")
                    break
                res["requetes"] += 1
                (brut / f"{mode}_{res['requetes']:02d}.json").write_text(
                    json.dumps({"mots": mots, "lieu": lieu, "page": page, "reponse": d}, ensure_ascii=False, indent=1),
                    encoding="utf-8")
                jobs = d.get("jobs") or []
                res["par_lieu"].setdefault(lieu, {"recues": 0, "total_annonce": d.get("totalCount")})
                res["par_lieu"][lieu]["recues"] += len(jobs)
                for j in jobs:
                    cle = j.get("id") or j.get("link")
                    if cle in vus:
                        continue
                    vus.add(cle)
                    offres.append((lieu, j))
                journal(f"  {mode} « {mots} » {lieu} p.{page} : {len(jobs)} offres (total annoncé {d.get('totalCount')})")
                if len(jobs) < jooble.RESULTATS_PAR_PAGE:
                    break
                page += 1
                time.sleep(1)
            if res["arret"]:
                break
        if res["arret"]:
            break
    presence = Counter()
    gardees, doublons, longueurs, lieux_lus = [], 0, [], Counter()
    for _lieu, j in offres:
        for champ in ("updated", "location", "type", "company", "salary", "snippet", "source", "link"):
            presence[champ] += bool(str(j.get(champ) or "").strip())
        extrait = html_en_texte(str(j.get("snippet") or ""))
        longueurs.append(len(extrait))
        loc, _ = localiser_offre(str(j.get("location") or ""), j.get("title") or "", extrait)   # comme l'application (D244)
        lieux_lus["idf" if loc else "hors_idf_ou_illisible"] += 1
        du_mode = offre_du_mode(j.get("title") or "", extrait, j.get("type") or "", mode)
        if loc and du_mode:
            gardees.append(j)
            c = cle_doublon(j.get("title"), j.get("company"), loc["lieu"])
            doublons += bool(c and c in cles_ft)
    res.update({
        "offres_distinctes": len(offres),
        "presence": {k: f"{v}/{len(offres)}" for k, v in sorted(presence.items())},
        "longueur_extrait": resume_longueurs(longueurs),
        "extraits_finissant_par_points": sum(1 for _, j in offres if str(j.get("snippet") or "").rstrip().endswith("...")),
        "lieu": dict(lieux_lus),
        "du_mode_en_idf": len(gardees),
        "doublons_france_travail": doublons,
        "types": Counter(str(j.get("type") or "(vide)") for _, j in offres).most_common(15),
        "exemples": [{k: j.get(k) for k in ("title", "company", "location", "type", "updated", "source")}
                     for j in gardees[:15]],
    })
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--user", type=int, required=True)
    ap.add_argument("--base")
    ap.add_argument("--modes", default="stage,job")
    ap.add_argument("--lieux", default="", help="lieux essayés, séparés par des virgules (défaut : JOOBLE_LIEUX, sinon Paris)")
    ap.add_argument("--requetes", type=int, default=12, help="requêtes au plus par mode (défaut 12)")
    args = ap.parse_args(argv)
    from shared import config, quotas
    from shared.sources_offres import cles_france_travail
    if not config.jooble_cle():
        print("JOOBLE_API_KEY manquante dans .env")
        return 1
    print(f"Quota du jour avant la mesure : {quotas.etat('jooble')} (plafond {config.jooble_plafond_jour()})")
    brut = SORTIE / f"jooble_brut_{time.strftime('%Y%m%d_%H%M%S')}"
    brut.mkdir(parents=True, exist_ok=True)
    sortie = {"le": maintenant(), "user": args.user, "url": config.jooble_url().split("//")[1].split("/")[0],
              "plafond_jour": config.jooble_plafond_jour(), "modes": {}}
    for mode in [m.strip() for m in args.modes.split(",") if m.strip()]:
        profil = profil_du_mode(mode, args.user, args.base)
        ft = offres_ft_en_base(args.user, mode, args.base)
        print(f"\n=== {mode} : {len(ft)} offres France Travail en base")
        sortie["modes"][mode] = mesurer_mode(mode, profil, [l.strip() for l in args.lieux.split(",") if l.strip()] or config.jooble_lieux(),
                                             args.requetes, cles_france_travail(ft), brut, print)
        sortie["modes"][mode]["offres_france_travail_en_base"] = len(ft)
        r = sortie["modes"][mode]
        print(f"  -> {r['offres_distinctes']} distinctes, {r['du_mode_en_idf']} du mode en IDF, "
              f"{r['doublons_france_travail']} doublons FT, extrait {r['longueur_extrait']}")
    sortie["quota_apres"] = quotas.etat("jooble")
    sortie["reponses_brutes"] = str(brut.relative_to(SORTIE.parent))
    print("\n->", ecrire_json(f"mesure_jooble_{time.strftime('%Y%m%d_%H%M%S')}", sortie))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
