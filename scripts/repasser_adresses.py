"""
scripts/repasser_adresses.py
============================
Adresses validées avant D290 qui ne partiraient plus : webmail ou adresse
hors du domaine du site vérifié, validées par l'IA (ou confirmées, données
dans une réponse, d'avant la phase 7) et jamais validées à la main
(shared/validation_emails.refus_avant_envoi). Lecture seule par défaut :
liste les entreprises prêtes à envoyer, compte celles déjà contactées.
--appliquer les repasse « à valider » (extra.emails_douteux) : décision de
la personne seulement, dans Spontanées.
    venv/bin/python scripts/repasser_adresses.py --utilisateur 1              # ce qui changerait
    venv/bin/python scripts/repasser_adresses.py --utilisateur 1 --appliquer  # après validation
Modes : stage et job par défaut (--mode pour un autre). Jamais un mail ni
le texte d'une page. Codes de sortie : 0 fait, 1 erreur.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def a_repasser(user_id: int, mode: str) -> dict:
    """{"pretes": [...], "contactees": [...]} : par entreprise {"id", "nom",
    "adresses" [(adresse, provenance, raison)], "destinataire" (l'adresse
    que l'envoi vise aujourd'hui)}."""
    from database.entreprises_db import lire_entreprises
    from shared.validation_emails import emails_valides, refus_avant_envoi
    from spontanees.envoi import choix_destinataire, envoyable
    out = {"pretes": [], "contactees": []}
    for e in lire_entreprises(user_id, mode):
        provenance = e.get("validation_emails") or {}
        mauvaises = [(a, provenance.get(a) or ("lba" if a in (e.get("emails_lba") or []) else "inconnue"), r)
                     for a in emails_valides(e) if (r := refus_avant_envoi(a, e))]
        if not mauvaises:
            continue
        ligne = {"id": e["_id"], "nom": (e.get("nom_commercial") or e.get("nom") or "?")[:50],
                 "adresses": mauvaises, "destinataire": choix_destinataire(e)["adresse"] or ""}
        if e.get("mail_envoye"):
            ligne["visees"] = list(e.get("mail_destinataires") or [])
            out["contactees"].append(ligne)
        elif envoyable(e):
            out["pretes"].append(ligne)
    return out


def repasser(user_id: int, entreprise_id: int, adresses) -> bool:
    """Adresses de l'entreprise remises « à valider » (extra.emails_douteux)."""
    from database.connexion import SessionLocal
    from database.models import Entreprise
    from shared.validation_emails import emails_douteux
    adresses = [a.strip().lower() for a in adresses]
    db = SessionLocal()
    try:
        e = db.query(Entreprise).filter_by(user_id=user_id, id=entreprise_id).first()
        if e is None:
            return False
        extra = dict(e.extra or {})
        trouves = list(e.emails_trouves or [])
        douteux = emails_douteux({"emails_trouves": trouves, **{c: extra.get(c) for c in (
            "emails_douteux", "emails_non_valides", "site_verifie", "validation_emails")}})
        nouvelles = [a for a in adresses if a in trouves and a not in douteux]
        if not nouvelles:
            return False
        extra["emails_douteux"] = [*douteux, *nouvelles]
        extra["emails_non_valides"] = True
        e.extra = extra
        db.commit()
        return True
    finally:
        db.close()


def main(argv=None) -> int:
    analyse = argparse.ArgumentParser(description="Adresses hors domaine repassées à valider (lecture seule par défaut)")
    analyse.add_argument("--utilisateur", type=int, required=True)
    analyse.add_argument("--mode", action="append", help="stage et job par défaut")
    analyse.add_argument("--appliquer", action="store_true", help="repasser « à valider » (après validation)")
    args = analyse.parse_args(argv)
    total_pretes = total_contactees = changees = 0
    for mode in args.mode or ["stage", "job"]:
        r = a_repasser(args.utilisateur, mode)
        print(f"== {mode} : {len(r['pretes'])} prête(s), {len(r['contactees'])} déjà contactée(s)")
        for ligne in r["pretes"]:
            print(f"  - n° {ligne['id']} {ligne['nom']} (visée aujourd'hui : {ligne['destinataire'] or 'aucune'})")
            for _a, provenance, raison in ligne["adresses"]:
                print(f"      {raison} [{provenance}]")
        for ligne in r["contactees"]:
            print(f"  · déjà contactée : n° {ligne['id']} {ligne['nom']}, envoyée à "
                  f"{', '.join(ligne['visees']) or '?'} ; en cause : {', '.join(a for a, _, _ in ligne['adresses'])}")
        total_pretes += len(r["pretes"])
        total_contactees += len(r["contactees"])
        if args.appliquer:
            changees += sum(repasser(args.utilisateur, ligne["id"], [a for a, _, _ in ligne["adresses"]])
                            for ligne in r["pretes"] + r["contactees"])
    print(f"{total_pretes} entreprise(s) prête(s), {total_contactees} déjà contactée(s).")
    print(f"{changees} entreprise(s) repassée(s) à valider." if args.appliquer
          else "Lecture seule : --appliquer seulement après validation.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
