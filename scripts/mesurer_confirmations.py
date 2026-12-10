"""
scripts/mesurer_confirmations.py
================================
Mesure en LECTURE SEULE de la reconnaissance des accusés de réception de
candidature (D269) : combien de mails de la période seraient proposés dans
« À traiter » avec la règle du relevé (boite.externes.examiner, objet quel
que soit l'expéditeur), sans la date de départ, et lesquels sont écartés.

Statut proposé : texte des seuls mails proposés lu par BODY.PEEK, trié par
le tri du relevé (boite.externes.trier, IA locale, phrase justifiée D231).

Commandes IMAP : EXAMINE, SEARCH, FETCH (FLAGS, BODY.PEEK) seulement
(boite.imap.Lecture) ; drapeaux relevés avant et après, comparés. Rien
n'est écrit, ni dans la boîte ni en base.

Usage :
    python scripts/mesurer_confirmations.py [--jours 365] [--utilisateur 1] [--exemples 60] [--sans-ia]
"""

import argparse
import sys
from collections import Counter
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from boite import externes, mail                  # noqa: E402
from boite.imap import Lecture                    # noqa: E402
from boite.rattachement import Rattacheur         # noqa: E402
from boite.releve import _identifiant             # noqa: E402
from database import boite_db                     # noqa: E402
from database.dates import maintenant_utc         # noqa: E402


def mesurer(user_id: int, jours: int, *, compte: dict | None = None, fabrique=None, avec_ia: bool = True) -> dict:
    from shared.compte_envoi import _compte_complet
    compte = compte or _compte_complet(user_id)
    mon_adresse = (compte.get("adresse") or "").lower()
    index = boite_db.charger_index(user_id)
    rattacheur = Rattacheur(index)
    depuis = maintenant_utc() - timedelta(days=jours)
    with Lecture(compte, fabrique) as lecture:
        dossier = lecture.dossiers_speciaux().get("\\All", "INBOX")
        lecture.examiner(dossier)
        uids = lecture.chercher(*externes.criteres_accuses(depuis, mon_adresse))
        avant = lecture.drapeaux(uids)
        entetes = lecture.entetes(uids, externes.ENTETES)
        lignes = []
        for uid in uids:
            msg = mail.lire(entetes.get(uid, b""))
            r = externes.examiner(msg, identifiant=_identifiant(msg, uid), mon_adresse=mon_adresse,
                                  connus=index["reponses_connues"], rattacheur=rattacheur)
            r.update(uid=uid, date=mail.date(msg), objet=mail.objet(msg),
                     domaine=mail.domaine(mail.adresse(msg.get("From"))))
            lignes.append(r)
        corps = lecture.messages([l["uid"] for l in lignes if l["statut"] == "propose"])
        apres = lecture.drapeaux(uids)
    for l in lignes:
        if l["statut"] == "propose":
            l.update(externes.trier(mail.texte(mail.lire(corps.get(l["uid"], b""))), avec_ia))
    return {"dossier": dossier, "lus": len(uids), "drapeaux_inchanges": avant == apres, "lignes": lignes}


STATUTS = {"envoye": "Envoyée", "refus": "Refusée", "entretien": "Entretien"}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--jours", type=int, default=365)
    p.add_argument("--utilisateur", type=int, default=1)
    p.add_argument("--exemples", type=int, default=60)
    p.add_argument("--sans-ia", action="store_true", help="sans tri par l'IA : statut « Envoyée » partout")
    args = p.parse_args()
    m = mesurer(args.utilisateur, args.jours, avec_ia=not args.sans_ia)
    lignes = m["lignes"]
    statuts = Counter(l["statut"] for l in lignes)
    print(f"Dossier {m['dossier']}, {args.jours} jours, sans date de départ : {m['lus']} mail(s) dont l'objet "
          f"contient un terme cherché ; drapeaux inchangés par la lecture : {m['drapeaux_inchanges']}")
    for s, libelle in (("moi", "écrits par moi"), ("connu", "déjà notés en base"), ("rattache", "rattachés par le relevé"),
                       ("ecarte", "écartés"), ("propose", "PROPOSÉS")):
        print(f"  {libelle} : {statuts[s]}")
    print("\nÉcartés, par raison :")
    for raison, n in Counter(l["raison"] for l in lignes if l["statut"] == "ecarte").most_common():
        exemples = [l["objet"][:70] for l in lignes if l["raison"] == raison][:3]
        print(f"  {n} : {raison}  (ex. {' | '.join(exemples)})")
    proposes = sorted((l for l in lignes if l["statut"] == "propose"), key=lambda l: l["date"] or maintenant_utc())
    e = sum(1 for l in proposes if l["entreprise"])
    po = sum(1 for l in proposes if l["poste"])
    print(f"\nProposés : {len(proposes)} ; entreprise pré-remplie : {e} ; poste pré-rempli : {po} ; "
          f"plateforme connue : {sum(1 for l in proposes if l['plateforme'])}")
    print(f"Par mode proposé : {dict(Counter(l['mode'] for l in proposes))}")
    print(f"Par statut proposé : {dict(Counter(l['statut_propose'] for l in proposes))}")
    for l in proposes[: args.exemples]:
        quand = l["date"].strftime("%Y-%m-%d") if l["date"] else "?"
        ent = f"{l['entreprise']} ({l['entreprise_source']})" if l["entreprise"] else "—"
        plat = f" ; {l['plateforme']}" if l["plateforme"] else ""
        tri = f"« {l['justification'][:110]} »" if l["justification"] else f"({l['raison_a_trier']})"
        print(f"- {quand} <{l['domaine']}> {l['objet'][:95]}\n    → {ent} ; {l['poste'] or '—'} ; {l['mode']}{plat}"
              f"\n    → statut proposé : {STATUTS.get(l['statut_propose'], l['statut_propose'])} "
              f"({l['categorie'] or 'sans catégorie'}) {tri}")

if __name__ == "__main__":
    main()
