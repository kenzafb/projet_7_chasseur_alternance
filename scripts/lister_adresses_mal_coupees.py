"""
scripts/lister_adresses_mal_coupees.py
======================================
Liste, en LECTURE SEULE, les adresses en base dont l'extension n'est pas un
TLD réel (liste de l'IANA, D254) ou dont le domaine n'existe pas (DNS,
D252), entreprise par entreprise, avec une correction probable quand les
données gardées la donnent.

    venv/bin/python scripts/lister_adresses_mal_coupees.py --utilisateur 1 [--base ...] [--sans-dns]

Le texte des pages lues par la recherche d'emails n'est pas gardé en base :
la correction probable vient des données gardées seulement, et sa source
est dite (adresses archivées ou trouvées de l'entreprise, domaine de son
site). Base ouverte en mode=ro ; DNS interrogé sans cache (--sans-dns :
extension seulement) ; rien n'est écrit.
"""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

# Parties locales qui sont des mots d'une phrase, pas une adresse (« this is@risk.The »)
MOTS = {"is", "at", "to", "us", "me", "of", "in", "on", "or", "and", "the", "est", "et", "a", "de", "le", "la"}


def _domaine_du_site(site: str) -> str:
    from urllib.parse import urlsplit
    hote = urlsplit(site if "://" in (site or "") else f"https://{site or ''}").hostname or ""
    return hote.removeprefix("www.")


def corrections(adresse: str, connues: list[str], site: str, tld_reel) -> list[tuple[str, str]]:
    """[(adresse probable, d'où elle vient)], la plus sûre d'abord."""
    local, domaine = adresse.rsplit("@", 1)
    racine = domaine.split(".")[0]
    out = []
    for a in connues:
        if "@" in a and a != adresse and tld_reel(a.rsplit("@", 1)[1]):
            l2, d2 = a.rsplit("@", 1)
            if d2.split(".")[0] == racine and l2 == local:
                out.append((a, "même adresse, autre extension, parmi les adresses gardées de l'entreprise"))
    for a in connues:
        if "@" in a and a != adresse and tld_reel(a.rsplit("@", 1)[1]) and a not in [x for x, _ in out]:
            d2 = a.rsplit("@", 1)[1]
            if d2.split(".")[0] == racine or d2 == _domaine_du_site(site):
                out.append((a, "autre adresse gardée de l'entreprise, sur son domaine"))
    site_dom = _domaine_du_site(site)
    if site_dom and tld_reel(site_dom) and f"{local}@{site_dom}" not in [x for x, _ in out] \
            and site_dom.split(".")[0] == racine:
        out.append((f"{local}@{site_dom}", "même partie locale sur le domaine du site de l'entreprise"))
    return out


def main(argv=None) -> int:
    analyse = argparse.ArgumentParser(description="Adresses à extension ou domaine invalide (lecture seule)")
    analyse.add_argument("--utilisateur", type=int, required=True)
    analyse.add_argument("--base", default=str(RACINE / "data" / "chasseur_v2.db"))
    analyse.add_argument("--sans-dns", action="store_true")
    args = analyse.parse_args(argv)
    from shared import verif_mx as V
    from shared.tld import couper_extension, tld_reel

    base = sqlite3.connect(f"file:{Path(args.base).resolve()}?mode=ro", uri=True)
    lignes = base.execute("""select e.id, e.nom_commercial, e.site_web, e.emails_trouves, e.extra,
                                    group_concat(m.mode), group_concat(m.mail_destinataires, '|')
                             from entreprises e left join entreprises_modes m on m.entreprise_id = e.id
                             where e.user_id = ? group by e.id""", (args.utilisateur,)).fetchall()
    dns = {}

    def verdict(domaine):
        if args.sans_dns:
            return None
        if domaine not in dns:
            dns[domaine] = V.verifier_domaine(domaine, cache=False)
        return dns[domaine]

    trouvees = 0
    for eid, nom, site, trouves, extra, modes, destinataires in lignes:
        extra = json.loads(extra or "{}")
        envoyees = [a for bloc in (destinataires or "").split("|") if bloc for a in json.loads(bloc)]
        connues = list(dict.fromkeys([*json.loads(trouves or "[]"), *(extra.get("emails_archive") or []), *envoyees]))
        mauvaises = []
        for a in connues:
            domaine = a.rsplit("@", 1)[-1]
            if not tld_reel(domaine):
                mauvaises.append((a, "extension inconnue de l'IANA"))
            elif (v := verdict(domaine)) and v["etat"] == V.INVALIDE:
                mauvaises.append((a, V.libelle(v["raison"])))
        if not mauvaises:
            continue
        print(f"\n{nom} (entreprise {eid}, {modes or 'aucun mode'}, site {site or '—'})")
        for a, raison in mauvaises:
            trouvees += 1
            print(f"  - {a} : {raison}" + (" ; déjà écrite" if a in envoyees else ""))
            if a.split("@")[0] in MOTS:
                print("      partie locale qui est un mot d'une phrase : sans doute pas une adresse")
            if coupee := couper_extension(a):
                if coupee != a:
                    print(f"      extension coupée : {coupee}")
            props = [(p, source, verdict(p.rsplit("@", 1)[1]))
                     for p, source in corrections(a, connues, site or "", tld_reel)]
            props = [x for x in props if not (x[2] and x[2]["etat"] == V.INVALIDE)]   # jamais une autre invalide
            for p, source, v in props:
                print(f"      correction probable : {p} ({source}"
                      + (f" ; DNS : {v['etat']}" if v else "") + ")")
            if not props:
                print("      aucune correction retrouvée dans les données gardées")
    print(f"\n{trouvees} adresse(s). Le texte des pages lues n'est pas gardé en base : les corrections viennent "
          "des données gardées seulement. Lecture seule : rien n'est écrit.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
