"""
scripts/retirer_de_la_liste.py
==============================
Retire des entreprises nommées des mails validés qui attendent (D292) : la
liste d'un jour d'envoi fini, reportée au suivant sans nouvelle validation
(D278), ou la liste du jour déjà ouverte. L'entreprise n'est pas marquée
contactée : elle reste parmi les prêtes, et ses adresses validées repassent
« à valider » (Spontanées) : rien ne part tant que la personne n'en a pas
validé une. Lecture seule par défaut ; services arrêtés pour --appliquer.

    venv/bin/python scripts/retirer_de_la_liste.py --utilisateur 1 --entreprise 664 --entreprise 620
    ... --appliquer        # après validation

Affiche aussi les mails qui resteraient. Refus : entreprise inconnue, déjà
contactée, ou absente des mails qui attendent dans tous les modes (sauf si
elle a déjà été retirée : rien à faire). Codes de sortie : 0 fait (ou
lecture seule), 1 refus ou erreur.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.append(str(Path(__file__).resolve().parent))      # après la racine : scripts/boite.py masquerait boite/


class Refus(Exception):
    pass


def en_attente(db, user_id: int) -> list:
    """La dernière journée d'envoi de chaque mode, celle dont les mails
    validés restants partiront (aujourd'hui, ou au prochain jour d'envoi)."""
    from database.models import JourneeEnvoi
    dernieres = {}
    for j in db.query(JourneeEnvoi).filter_by(user_id=user_id).order_by(JourneeEnvoi.jour, JourneeEnvoi.id):
        dernieres.setdefault(j.mode, []).append(j)
    # L'avant-dernière compte aussi : la nuit, la journée du lendemain est ouverte avant d'avoir sa liste
    return [j for js in dernieres.values() for j in js[-2:] if j.etat in ("validee", "terminee", "prete", "recherche")]


def _restants(j) -> list[dict]:
    from shared.programmation import _vers_journee
    return [x for x in _vers_journee(j).restants if not x.get("relance")]


def plan(db, user_id: int, ids) -> list[dict]:
    """Ce qui changerait, sans rien écrire."""
    from database.models import Entreprise, EntrepriseMode
    from shared.validation_emails import emails_valides
    journees, out = en_attente(db, user_id), []
    for eid in dict.fromkeys(ids):
        e = db.query(Entreprise).filter_by(id=eid, user_id=user_id).first()
        if e is None:
            raise Refus(f"Entreprise n° {eid} introuvable pour ce compte.")
        nom = (e.nom_commercial or "?")[:60]
        dans = [j for j in journees if any(x["id"] == eid for x in _restants(j))]
        for j in dans:
            m = db.query(EntrepriseMode).filter_by(user_id=user_id, entreprise_id=eid, mode=j.mode).first()
            if m is None or m.mail_envoye:
                raise Refus(f"n° {eid} {nom} : déjà contactée en {j.mode}, rien à retirer.")
        valides = emails_valides({"emails_trouves": list(e.emails_trouves or []), "_extra": e.extra or {}, **(e.extra or {})})
        if not dans and valides:
            raise Refus(f"n° {eid} {nom} : pas dans les mails qui attendent.")
        visees = sorted({a for j in dans for x in _restants(j) if x["id"] == eid for a in x["adresses"]})
        out.append({"id": eid, "nom": nom, "entreprise": e, "journees": dans, "visees": visees, "adresses": valides})
    return out


def appliquer(db, lignes: list[dict]) -> None:
    for p in lignes:
        for j in p["journees"]:
            j.liste = [x for x in j.liste or [] if x["id"] != p["id"]]
            j.pretes = max(0, (j.pretes or 0) - 1)
        if p["adresses"]:
            from shared.validation_emails import emails_douteux
            e, extra = p["entreprise"], dict(p["entreprise"].extra or {})
            trouves = list(e.emails_trouves or [])
            douteux = set(emails_douteux({"emails_trouves": trouves, "_extra": extra, **extra})) | set(p["adresses"])
            extra["emails_douteux"], extra["emails_non_valides"] = [a for a in trouves if a in douteux], True
            extra.pop("destinataire_choisi", None)      # un choix d'avant ne vaut plus validation
            e.extra = extra


def main(argv=None, afficher=print) -> int:
    from database.connexion import SessionLocal
    from shared import config
    analyse = argparse.ArgumentParser(description="Retire des entreprises des mails validés en attente "
                                                  "(lecture seule par défaut)")
    analyse.add_argument("--utilisateur", type=int, required=True)
    analyse.add_argument("--entreprise", type=int, action="append", required=True, help="numéro ; plusieurs fois possible")
    analyse.add_argument("--appliquer", action="store_true", help="écrire en base (après validation)")
    args = analyse.parse_args(argv)
    try:
        if args.appliquer:
            from remettre_a_zero import application_lancee, fichier_base
            if lancee := application_lancee(fichier_base(config.DATABASE_URL)):
                raise Refus("Application ou planificateur lancé : arrête les services d'abord.\n  " + "\n  ".join(lancee))
        with SessionLocal() as db:
            lignes = plan(db, args.utilisateur, args.entreprise)
            for p in lignes:
                if not p["journees"]:
                    afficher(f"n° {p['id']} {p['nom']} : déjà retirée, rien à faire.")
                    continue
                ou = ", ".join(f"{j.mode} du {j.jour:%d/%m}" for j in p["journees"])
                afficher(f"n° {p['id']} {p['nom']} : retirée de la liste ({ou}), visée : {', '.join(p['visees'])}")
                afficher(f"    pas contactée ; à valider de nouveau : {', '.join(p['adresses']) or 'aucune'}")
            retirees = {p["id"] for p in lignes}
            vus = set()
            for j in reversed(en_attente(db, args.utilisateur)):
                if j.mode in vus or not _restants(j):
                    continue
                vus.add(j.mode)
                restent = [x for x in _restants(j) if x["id"] not in retirees]
                afficher(f"Resteraient en {j.mode} : {len(restent)} mail(s) validé(s)"
                         f" ({', '.join(a for x in restent for a in x['adresses']) or 'aucun'})")
            if not args.appliquer:
                afficher("Lecture seule : --appliquer seulement après validation.")
                return 0
            appliquer(db, lignes)
            db.commit()
            afficher("Fait.")
            return 0
    except Refus as r:
        afficher(f"Refus : {r}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
