"""
scripts/annuler_envoi_fictif.py
===============================
Candidature partie à une adresse d'exemple (D291 : Vinci Construction SI,
n° 118, envoyée en stage à une adresse « john doe » lue sur un site).
L'entreprise n'a jamais été vraiment contactée :

  - l'adresse est notée invalide pour tous les modes (etats_adresses,
    raison « fictive »), et n'est plus « à valider » ni validée ;
  - la candidature du mode redevient « non contactée » : elle ne compte
    plus comme envoyée, ne reçoit aucune relance (les relances proposées
    sont écartées) et pourra repartir si une bonne adresse est trouvée ;
  - la trace de l'envoi reste : la ligne de la table envois (Message-ID,
    destinataires, date) n'est pas touchée, l'historique des statuts reçoit
    une ligne « correction », et l'entreprise garde dans
    extra.envois_annules la date, l'adresse et la raison.

Refus : adresse qui n'est pas une adresse d'exemple, candidature non
envoyée à cette adresse ou aussi à une autre, réponse humaine déjà reçue,
application lancée (--appliquer seulement).

    venv/bin/python scripts/annuler_envoi_fictif.py --utilisateur 1 --entreprise 118 --mode stage \\
        --adresse johnedoe@gmail.com              # affiche ce qui changerait
    ... --appliquer                               # après validation, services arrêtés

Codes de sortie : 0 fait (ou lecture seule), 1 refus ou erreur.
"""
import argparse
import sys
from datetime import timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))


class Refus(Exception):
    pass


def _iso(quand) -> str:
    if quand is None:
        return ""
    return (quand if quand.tzinfo else quand.replace(tzinfo=timezone.utc)).isoformat()


def plan(db, user_id: int, entreprise_id: int, mode: str, adresse: str) -> dict:
    """Ce qui changerait, sans rien écrire ; Refus si l'annulation n'a pas lieu d'être."""
    from database.dedup_db import normaliser_email
    from database.models import Entreprise, EntrepriseMode, Envoi, Relance, ReponseMail
    from shared.adresses_fictives import fictive
    adresse = normaliser_email(adresse)
    if not fictive(adresse):
        raise Refus(f"{adresse} n'est pas une adresse d'exemple (shared/adresses_fictives.py) : rien à annuler ici.")
    e = db.query(Entreprise).filter_by(id=entreprise_id, user_id=user_id).first()
    if e is None:
        raise Refus(f"Entreprise n° {entreprise_id} introuvable pour ce compte.")
    m = db.query(EntrepriseMode).filter_by(user_id=user_id, entreprise_id=entreprise_id, mode=mode).first()
    if m is None or not m.mail_envoye:
        raise Refus(f"Aucune candidature envoyée en {mode} à l'entreprise n° {entreprise_id}.")
    visees = [normaliser_email(a) for a in m.mail_destinataires or []]
    if adresse not in visees:
        raise Refus(f"La candidature n'est pas partie à {adresse} (destinataires : {', '.join(visees) or '?'}).")
    autres = [a for a in visees if a != adresse and not fictive(a)]
    if autres:
        raise Refus(f"La candidature est aussi partie à {', '.join(autres)} : elle a pu arriver, rien n'est annulé.")
    humaines = (db.query(ReponseMail).filter_by(user_id=user_id, entreprise_id=entreprise_id, mode=mode,
                                                type="humaine").count())
    if humaines:
        raise Refus(f"{humaines} réponse(s) humaine(s) déjà reçue(s) : l'entreprise a bien été contactée.")
    envois = (db.query(Envoi).filter_by(user_id=user_id, entreprise_id=entreprise_id, mode=mode)
              .order_by(Envoi.envoye_le).all())
    relances = db.query(Relance).filter_by(user_id=user_id, entreprise_id=entreprise_id, mode=mode,
                                           etat="proposee").all()
    return {"entreprise": e, "ligne": m, "adresse": adresse, "envois": envois, "relances": relances,
            "nom": (e.nom_commercial or "?")[:60], "statut": m.statut_suivi or "envoye",
            "envoye_le": _iso(m.mail_envoye_le), "visees": visees}


def afficher(p: dict, mode: str, afficher=print):
    afficher(f"Entreprise n° {p['entreprise'].id} {p['nom']}, mode {mode} :")
    afficher(f"  candidature envoyée le {p['envoye_le'] or '?'} à {', '.join(p['visees'])}, statut « {p['statut']} »")
    afficher(f"  -> {p['adresse']} notée invalide (adresse d'exemple), retirée des adresses à valider et validées")
    afficher("  -> candidature remise « non contactée » : plus comptée comme envoyée, aucune relance, "
             "peut repartir vers une bonne adresse")
    afficher(f"  -> {len(p['relances'])} relance(s) proposée(s) écartée(s)")
    afficher(f"  gardé : {len(p['envois'])} envoi(s) dans la table envois "
             f"({', '.join(v.message_id for v in p['envois']) or 'aucun'}), historique des statuts complété, "
             "trace dans extra.envois_annules")


def appliquer(db, p: dict, user_id: int, mode: str):
    from database.boite_db import INVALIDE
    from database.dates import maintenant_utc
    from database.models import EtatAdresse, HistoriqueStatut
    maintenant = maintenant_utc()
    e, m, adresse = p["entreprise"], p["ligne"], p["adresse"]
    etat = db.query(EtatAdresse).filter_by(user_id=user_id, email=adresse).first()
    if etat is None:
        db.add(EtatAdresse(user_id=user_id, email=adresse, etat=INVALIDE, raison="fictive", note_le=maintenant))
    else:
        etat.etat, etat.raison, etat.code, etat.reponse_id = INVALIDE, "fictive", "", None
    extra = dict(e.extra or {})
    validation = {a: v for a, v in (extra.get("validation_emails") or {}).items() if a.lower() != adresse}
    extra["validation_emails"] = validation
    extra["emails_douteux"] = [a for a in extra.get("emails_douteux") or [] if a.lower() != adresse]
    extra["envois_annules"] = [*(extra.get("envois_annules") or []),
                               {"mode": mode, "adresses": p["visees"], "envoye_le": p["envoye_le"],
                                "raison": "adresse d'exemple", "annule_le": _iso(maintenant),
                                "message_ids": [v.message_id for v in p["envois"]]}]
    e.extra = extra
    db.add(HistoriqueStatut(user_id=user_id, entreprise_id=e.id, mode=mode, ancien=p["statut"],
                            nouveau="non_envoye", source="correction", le=maintenant))
    m.mail_envoye, m.mail_envoye_le, m.statut_suivi = False, None, "envoye"
    m.mail_destinataires, m.mail_note = [], ""
    for r in p["relances"]:
        r.etat = "ignoree"


def main(argv=None, afficher_=print) -> int:
    from database.connexion import SessionLocal
    from shared import config
    analyse = argparse.ArgumentParser(description="Annule une candidature partie à une adresse d'exemple "
                                                  "(lecture seule par défaut)")
    analyse.add_argument("--utilisateur", type=int, required=True)
    analyse.add_argument("--entreprise", type=int, required=True)
    analyse.add_argument("--mode", required=True, choices=["alternance", "stage", "job"])
    analyse.add_argument("--adresse", required=True)
    analyse.add_argument("--appliquer", action="store_true", help="écrire en base (après validation)")
    args = analyse.parse_args(argv)
    try:
        if args.appliquer:
            from remettre_a_zero import application_lancee, fichier_base
            if lancee := application_lancee(fichier_base(config.DATABASE_URL)):
                raise Refus("Application ou planificateur lancé : arrête les services d'abord.\n  "
                            + "\n  ".join(lancee))
        with SessionLocal() as db:
            p = plan(db, args.utilisateur, args.entreprise, args.mode, args.adresse)
            afficher(p, args.mode, afficher_)
            if not args.appliquer:
                afficher_("Lecture seule : --appliquer seulement après validation.")
                return 0
            appliquer(db, p, args.utilisateur, args.mode)
            db.commit()
            afficher_("Fait.")
            return 0
    except Refus as r:
        afficher_(f"Refus : {r}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
