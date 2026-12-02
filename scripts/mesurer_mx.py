"""
scripts/mesurer_mx.py
=====================
Mesure, en LECTURE SEULE, de la vérification DNS avant envoi (D252) sur les
adresses en base : domaines valides (MX, ou A/AAAA seulement), invalides
(NXDOMAIN, MX nul, ni MX ni A/AAAA) et inconnus (panne DNS), et ce que
l'envoi en ferait.

    venv/bin/python scripts/mesurer_mx.py --utilisateur 1 [--base data/chasseur_v2.db]

Base ouverte en mode=ro ; aucun cache écrit (questions DNS directes) ;
jamais de test SMTP. Affiche des nombres et les domaines invalides, jamais
une adresse personnelle (domaines grand public comptés à part).
"""

import argparse
import os
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

MODES = ("stage", "job", "alternance")


def main(argv=None) -> int:
    analyse = argparse.ArgumentParser(description="Vérification DNS des adresses en base (lecture seule)")
    analyse.add_argument("--utilisateur", type=int, required=True)
    analyse.add_argument("--base", default=str(RACINE / "data" / "chasseur_v2.db"))
    analyse.add_argument("--fils", type=int, default=8)
    args = analyse.parse_args(argv)
    os.environ["DATABASE_URL"] = f"sqlite:///file:{Path(args.base).resolve()}?mode=ro&uri=true"

    from boite.mail import grand_public
    from database.boite_db import adresses_invalides, raisons_invalides
    from database.dedup_db import normaliser_email
    from shared import verif_mx as V
    from spontanees.envoi import choix_destinataire, emails_valides, lire_entreprises

    par_mode = {m: lire_entreprises(args.utilisateur, m) for m in MODES}
    deja = adresses_invalides(args.utilisateur)
    raisons = raisons_invalides(args.utilisateur)
    adresses = {normaliser_email(a) for liste in par_mode.values() for e in liste
                for a in [*(e.get("emails_trouves") or []), *(e.get("mail_destinataires") or [])] if a} | deja
    domaines = sorted({V.domaine_de(a) for a in adresses} - {""})
    with ThreadPoolExecutor(args.fils) as pool:
        verdicts = dict(zip(domaines, pool.map(lambda d: V.verifier_domaine(d, cache=False), domaines), strict=True))

    compte = Counter(v["etat"] if v["etat"] != V.VALIDE else f"valide ({v['detail']})" for v in verdicts.values())
    print(f"{len(adresses)} adresse(s), {len(domaines)} domaine(s) :")
    for cle, n in sorted(compte.items()):
        print(f"  - {cle} : {n}")
    invalides = {d: v for d, v in verdicts.items() if v["etat"] == V.INVALIDE}
    for raison, n in Counter(v["raison"] for v in invalides.values()).most_common():
        print(f"  - invalide, {V.libelle(raison)} : {n}")
    if pannes := Counter(v["detail"] for v in verdicts.values() if v["etat"] == V.INCONNU):
        print("  - pannes : " + ", ".join(f"{k} {n}" for k, n in pannes.most_common()))
    print("Domaines invalides : " + (", ".join(f"{d} ({V.libelle(v['raison'])})" for d, v in sorted(invalides.items())
                                                if not grand_public(f"x@{d}")) or "aucun"))

    # Contrôle croisé : adresses déjà invalidées par un bounce, selon sa raison
    croise = Counter((raisons.get(a, "?"), verdicts.get(V.domaine_de(a), {}).get("etat", "?")) for a in deja)
    print("Adresses invalidées en base (raison → verdict DNS du domaine) :")
    for (raison, etat), n in sorted(croise.items()):
        print(f"  - {raison} → {etat} : {n}")
    for mode, liste in par_mode.items():
        a_venir = [e for e in liste if not e.get("mail_envoye") and emails_valides(e)]
        touchees = secours = 0
        for e in a_venir:
            choix = choix_destinataire(e)
            if choix["adresse"] and V.domaine_de(choix["adresse"]) in invalides:
                touchees += 1
                secours += any(V.domaine_de(a) not in invalides and normaliser_email(a) not in deja
                               for a in choix["secours"])
        envoyees = {normaliser_email(a) for e in liste if e.get("mail_envoye") for a in e.get("mail_destinataires") or []}
        mortes = {a for a in envoyees if V.domaine_de(a) in invalides}
        bounces = {a for a in mortes if a in deja}
        print(f"{mode} : {len(a_venir)} entreprise(s) à envoyer, {touchees} dont l'adresse retenue serait écartée "
              f"({secours} avec un secours valide) ; {len(envoyees)} adresse(s) déjà écrites, {len(mortes)} sur un "
              f"domaine invalide, dont {len(bounces)} déjà invalidées par un bounce "
              f"({', '.join(sorted(Counter(raisons[a] for a in bounces)))})")
    print("Lecture seule : rien n'est écrit (ni base, ni cache).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
