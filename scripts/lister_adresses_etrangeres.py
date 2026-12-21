"""
scripts/lister_adresses_etrangeres.py
=====================================
Adresses d'un autre pays, d'une autre région ou d'une autre langue en base,
selon la règle de D261 (shared/destinataire.etrangere), LECTURE SEULE
(SQLite mode=ro), rien n'est écrit :

  1. adresses trouvées étrangères, dont celles que la règle d'avant (D228)
     ne voyait pas (noms de pays, régions, mots collés « careersanz ») ;
  2. entreprises pas encore contactées dont le destinataire change : la
     règle d'avant gardait une adresse étrangère quand elle était seule ;
     désormais l'entreprise n'a plus de destinataire, ou en a un autre ;
  3. adresses étrangères déjà contactées (envois, emails_contactes), avec
     l'entreprise, le mode et la date : à décider à la main.

    venv/bin/python scripts/lister_adresses_etrangeres.py [--base data/chasseur_v2.db] [--user 1]
"""

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from unittest import mock

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

from shared import destinataire as D  # noqa: E402
from shared.validation_emails import _mots, emails_valides  # noqa: E402

BASE = RACINE / "data" / "chasseur_v2.db"
# [pays_etrangers] avant D261 (D228), pour comparer
ANCIENS = frozenset("uk us usa my cn ch ita it italia es espana de nl pt pl be jp sg mena uae benelux bnl romania "
                    "hk au ie ca br mx contacto contato contatto kontakt".split())


def ancienne_etrangere(adresse: str) -> bool:
    local, _, domaine = adresse.strip().lower().rpartition("@")
    if D.francaise(adresse):
        return False
    return bool(ANCIENS & set(_mots(local))) or domaine.rsplit(".", 1)[-1] in ANCIENS


def ancien_choix(valides, extra) -> str | None:
    """Destinataire selon D228 : variantes étrangères écartées seulement si une
    autre adresse existe."""
    args = (valides, extra.get("destinataire_choisi"), D.confirmees_de(extra), D.donnees_de(extra))
    regle = ancienne_etrangere if any(not ancienne_etrangere(a) for a in valides) else (lambda a: False)
    with mock.patch.object(D, "reservee", lambda a: D.RAISON_ETRANGERE if regle(a) else ""):
        return D.choisir(*args)["adresse"]


def entreprises(cx, user_id: int) -> list[dict]:
    out = []
    for eid, nom, emails, extra in cx.execute(
            "SELECT id, nom_commercial, emails_trouves, extra FROM entreprises WHERE user_id = ? ORDER BY id",
            (user_id,)):
        extra = json.loads(extra or "{}")
        e = {"id": eid, "nom": nom or "(sans nom)", "emails_trouves": json.loads(emails or "[]"), "_extra": extra,
             **{c: extra.get(c) for c in ("emails_douteux", "emails_non_valides", "site_verifie",
                                           "validation_emails")}}
        e["modes"] = {m: bool(env) for m, env in cx.execute(
            "SELECT mode, mail_envoye FROM entreprises_modes WHERE entreprise_id = ?", (eid,))}
        out.append(e)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", type=Path, default=BASE)
    ap.add_argument("--user", type=int, default=1)
    args = ap.parse_args(argv)
    cx = sqlite3.connect(f"file:{args.base}?mode=ro", uri=True)
    try:
        liste = entreprises(cx, args.user)
        envois = cx.execute("SELECT e.entreprise_id, x.nom_commercial, e.mode, e.destinataires, e.envoye_le "
                            "FROM envois e JOIN entreprises x ON x.id = e.entreprise_id WHERE e.user_id = ? "
                            "ORDER BY e.envoye_le", (args.user,)).fetchall()
        contactes = cx.execute("SELECT email, mode, contacte_le FROM emails_contactes WHERE user_id = ? "
                               "ORDER BY contacte_le", (args.user,)).fetchall()
    finally:
        cx.close()

    # 1. Adresses trouvées
    trouvees = {a.lower(): e["nom"] for e in liste for a in e["emails_trouves"]}
    etrangeres = sorted(a for a in trouvees if D.etrangere(a))
    nouvelles = [a for a in etrangeres if not ancienne_etrangere(a)]
    print(f"1. Adresses trouvées : {len(trouvees)} ; étrangères : {len(etrangeres)}, "
          f"dont {len(nouvelles)} que la règle d'avant ne voyait pas")
    for a in nouvelles:
        print(f"   {a} ({trouvees[a]})")

    # 2. Destinataire changé, entreprises pas encore contactées
    print("2. Entreprises pas encore contactées dont le destinataire change :")
    n = 0
    for e in liste:
        if not e["modes"] or any(e["modes"].values()):
            continue
        # Une adresse étrangère seule est « à valider » depuis D292 : comptée ici comme avant
        a_valider = set(e["_extra"].get("emails_douteux") or [])
        valides = emails_valides(e) or [a for a in e["emails_trouves"] if D.reservee(a) and a not in a_valider]
        avant, apres = ancien_choix(valides, e["_extra"]), D.choisir(
            valides, e["_extra"].get("destinataire_choisi"), D.confirmees_de(e["_extra"]),
            D.donnees_de(e["_extra"]))["adresse"]
        if avant != apres:
            n += 1
            print(f"   {e['nom']} ({', '.join(e['modes'])}) : {avant} -> {apres or 'aucun destinataire'}")
    print(f"   {n} entreprise(s)")

    # 3. Déjà contactées
    print("3. Adresses étrangères déjà contactées :")
    vues = set()
    for _eid, nom, mode, dest, le in envois:
        for a in json.loads(dest or "[]"):
            if D.etrangere(a):
                vues.add((a.lower(), mode))
                print(f"   {a} : {nom} ({mode}), envoyée le {str(le)[:10]}"
                      + ("" if ancienne_etrangere(a) else " ; non vue par la règle d'avant"))
    for a, mode, le in contactes:
        if D.etrangere(a) and (a.lower(), mode) not in vues:
            print(f"   {a} : ({mode}), contactée le {str(le)[:10]} (emails_contactes, sans envoi en base)")
    print("Lecture seule : rien n'est écrit.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
