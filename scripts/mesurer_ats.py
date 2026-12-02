"""
scripts/mesurer_ats.py
======================
Mesure des sites carrières (D224) sur les entreprises d'un utilisateur, en
lecture seule (rien n'est écrit en base) :
  1. logiciel de recrutement connu sans réseau : détecté par la recherche
     d'emails (extra.ats) ou nommé par la page carrières ou le site déjà
     enregistrés ;
  2. --lire-pages : pour les autres entreprises au site vérifié, lecture
     polie de leur page carrières (sinon de l'accueil) avec le lecteur du
     scraper (robots.txt, pause), jamais sur un site d'emploi interdit ;
  3. --api : offres publiées par chaque logiciel trouvé, puis offres de
     stage et de job en Île-de-France qu'on en tire.

    venv/bin/python scripts/mesurer_ats.py --user 1
    venv/bin/python scripts/mesurer_ats.py --user 1 --lire-pages --max-pages 150 --api

Sortie : audit_exports/mesure_ats_<date>.json ; à me transmettre.
"""

import argparse
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from audit_commun import ecrire_json, maintenant, session_lecture  # noqa: E402


def entreprises(user: int, base: str | None) -> list[dict]:
    from database.entreprises_db import noms_affiches
    from database.models import Entreprise
    with session_lecture(base) as db:
        return [{"id": e.id, "nom": noms_affiches(e)[0], "extra": dict(e.extra or {}), "site_web": e.site_web or ""}
                for e in db.query(Entreprise).filter_by(user_id=user).order_by(Entreprise.id)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--user", type=int, required=True)
    ap.add_argument("--base")
    ap.add_argument("--lire-pages", action="store_true", help="lire la page carrières des entreprises sans ATS connu")
    ap.add_argument("--max-pages", type=int, default=100, help="entreprises lues au plus avec --lire-pages")
    ap.add_argument("--api", action="store_true", help="interroger l'API publique de chaque logiciel trouvé")
    args = ap.parse_args(argv)
    from offres import ats
    from shared.sources_offres import site_interdit
    from spontanees.lecture_site import LecteurSite

    liste = entreprises(args.user, args.base)
    sortie = {"le": maintenant(), "user": args.user, "entreprises": len(liste),
              "avec_site_verifie": 0, "ats_sans_reseau": 0, "ats_par_lecture": 0, "pages_lues": 0,
              "pages_interdites_robots_ou_site_emploi": 0, "par_logiciel": Counter(), "detail": []}
    for e in liste:
        extra = e["extra"]
        site = (extra.get("site_verifie") or {}).get("url") or ""
        sortie["avec_site_verifie"] += bool(site)
        trouves = list(extra.get("ats") or []) or ats.detecter_dans_pages(
            {}, [extra.get("page_carrieres") or "", site, e["site_web"]])
        origine = "sans_reseau" if trouves else ""
        if not trouves and args.lire_pages and site and sortie["pages_lues"] < args.max_pages:
            page = extra.get("page_carrieres") or site
            if site_interdit(page):
                sortie["pages_interdites_robots_ou_site_emploi"] += 1
            else:
                lecteur = LecteurSite(page, max_pages=1)
                contenu, finale = lecteur.lire(page)
                sortie["pages_lues"] += 1
                if contenu is None:
                    sortie["pages_interdites_robots_ou_site_emploi"] += bool(lecteur.interdites)
                else:
                    trouves = ats.detecter_dans_pages({finale or page: contenu})
                    origine = "lecture" if trouves else ""
        if trouves:
            sortie["ats_sans_reseau" if origine == "sans_reseau" else "ats_par_lecture"] += 1
            for a in trouves:
                sortie["par_logiciel"][a["type"]] += 1
            sortie["detail"].append({"entreprise": e["nom"], "ats": trouves, "origine": origine})
    print(f"{sortie['entreprises']} entreprises, {sortie['avec_site_verifie']} au site vérifié ; logiciel connu : "
          f"{sortie['ats_sans_reseau']} sans réseau, {sortie['ats_par_lecture']} par lecture "
          f"({sortie['pages_lues']} pages lues) : {dict(sortie['par_logiciel'])}")

    if args.api:
        offres = Counter()
        for d in sortie["detail"]:
            for a in d["ats"]:
                d.setdefault("offres", {})
                for mode in ("stage", "job", "alternance"):
                    r = ats.offres_de_l_entreprise(a, d["entreprise"], mode)
                    d["offres"][mode] = len(r["offres"])
                    d["publiees"], d["erreur"] = r["publiees"], r["erreur"]
                    offres[mode] += len(r["offres"])
                    offres[f"{mode}_{a['type']}"] += len(r["offres"])
                    time.sleep(ats.PAUSE_S)
                print(f"  {d['entreprise']} ({a['type']}) : {d.get('publiees')} publiées, "
                      f"stage {d['offres']['stage']}, job {d['offres']['job']}" + (f" — {d['erreur']}" if d.get("erreur") else ""))
        sortie["offres_tirees"] = dict(offres)
        print(f"Offres en Île-de-France : stage {offres['stage']}, job {offres['job']}, alternance {offres['alternance']}")
    sortie["par_logiciel"] = dict(sortie["par_logiciel"])
    print("->", ecrire_json(f"mesure_ats_{time.strftime('%Y%m%d_%H%M%S')}", sortie))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
