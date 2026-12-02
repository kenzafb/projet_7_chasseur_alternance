"""
scripts/boite.py
================
Relevé de la boîte de réception (D229) : réponses aux candidatures
spontanées, bounces, réponses automatiques.

    venv/bin/python scripts/boite.py --utilisateur 1                # lecture seule : affiche ce qui serait fait
    venv/bin/python scripts/boite.py --utilisateur 1 --appliquer    # écrit en base (après sauvegarde)

La boîte n'est jamais modifiée (EXAMINE, BODY.PEEK) ; seule exception, si
la lecture avait changé un drapeau « lu » malgré tout : remise en l'état
d'origine, avec une alerte.

Sans --appliquer, rien n'est écrit, nulle part : la liste montre, pour chaque
mail rattaché, la candidature, le mode, l'ancien et le nouveau statut,
l'adresse invalidée. Les mails non rattachés ne sont jamais affichés (un
nombre seulement).

--appliquer : refusé si une campagne tourne ou si un envoi de candidatures
est en cours pour l'utilisateur (verrous partagés, D213) ; sauvegarde de la
base (DATA_DIR/sauvegardes/), puis écriture en une transaction. Telegram :
--telegram envoie un message pour chaque réponse positive.

Codes de sortie : 0 fait, 1 refus ou erreur, 3 verrou occupé.
"""

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from boite.imap import ErreurImap  # noqa: E402
from shared import config  # noqa: E402
from shared.erreurs import ErreurUtilisateur  # noqa: E402
from shared.verrous import CAMPAGNE, Verrou, nom_pipeline, occupes  # noqa: E402

VERROU_BOITE = "boite_{}"


def chemin_sqlite() -> Path | None:
    url = config.DATABASE_URL
    return Path(url.removeprefix("sqlite:///")) if url.startswith("sqlite:///") else None


def sauvegarder_base(dossier: Path | None = None) -> Path:
    """Copie cohérente de la base SQLite (API de sauvegarde de SQLite)."""
    source = chemin_sqlite()
    if source is None:
        raise ErreurUtilisateur("Sauvegarde prévue pour SQLite seulement : --appliquer refusé.")
    dossier = dossier or config.DATA_DIR / "sauvegardes"
    dossier.mkdir(parents=True, exist_ok=True)
    cible = dossier / f"{source.stem}_avant_boite_{datetime.now():%Y%m%d-%H%M%S}.db"
    src, dst = sqlite3.connect(source), sqlite3.connect(cible)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return cible


def ligne(d: dict) -> str:
    qui = f"{d['nom'] or '?'} [{d['mode']}]" if d["mode"] else \
        "à trier : " + " | ".join(f"{c['nom']} [{c['mode']}]" for c in d["candidats"])
    morceaux = [d["recu_le"].strftime("%Y-%m-%d %H:%M"), d["type"], qui, f"par {d['par']}"]
    if d["categorie"]:
        morceaux.append(f"catégorie {d['categorie']}")
    if d["etat"] != "traitee":
        morceaux.append(f"{d['etat']}" + (f" ({d['raison_a_trier']})" if d["raison_a_trier"] else ""))
    if d["type"] == "bounce":
        morceaux.append(f"{d['adresse']} {d['code_bounce'] or 'sans code'} {d['raison_bounce']}"
                        + (" → adresse invalidée" if d["invalider"] else " → noté seulement"))
    if d.get("statut_apres"):
        morceaux.append(f"statut {d['statut_avant']} → {d['statut_apres']}")
    if "secours_vise" in d:
        morceaux.append(f"prête à renvoyer à {d['secours_vise']} (au prochain envoi, rien n'est envoyé ici)"
                        if d["secours_vise"] else "aucune adresse de secours : à compléter à la main")
    elif d.get("raison_statut"):
        morceaux.append(f"statut inchangé : {d['raison_statut']}")
    if d["brouillon"]:
        morceaux.append("brouillon proposé")
    elif d["brouillon_note"]:
        morceaux.append("brouillon refusé")
    return "  - " + " · ".join(morceaux)


def main(argv=None, fabrique=None) -> int:
    analyse = argparse.ArgumentParser(description="Relevé de la boîte de réception (lecture seule par défaut)")
    analyse.add_argument("--utilisateur", type=int, required=True)
    analyse.add_argument("--jours", type=int, default=config.BOITE_FENETRE_JOURS, help="mails reçus depuis N jours")
    analyse.add_argument("--appliquer", action="store_true", help="écrire en base (après sauvegarde)")
    analyse.add_argument("--sans-ia", action="store_true", help="pas de tri par l'IA : réponses humaines à trier")
    analyse.add_argument("--telegram", action="store_true", help="avec --appliquer : message pour chaque réponse positive")
    args = analyse.parse_args(argv)

    verrous = []
    if args.appliquer:
        if CAMPAGNE in occupes():
            print("❌ Une campagne tourne : --appliquer refusé (relance après sa fin).", file=sys.stderr)
            return 3
        for nom in (VERROU_BOITE.format(args.utilisateur), nom_pipeline("spontanees", args.utilisateur)):
            v = Verrou(nom)
            if not v.prendre():
                for x in verrous:
                    x.liberer()
                print(f"❌ Verrou « {nom} » occupé (relevé ou envoi en cours) : --appliquer refusé.", file=sys.stderr)
                return 3
            verrous.append(v)
    try:
        from boite.releve import relever
        from database import boite_db
        try:
            resultat = relever(args.utilisateur, fabrique=fabrique, depuis_jours=args.jours,
                               avec_ia=not args.sans_ia, journal=print)
        except (ErreurImap, ErreurUtilisateur) as e:
            print(f"❌ {e}", file=sys.stderr)
            return 1
        for a in resultat["alertes"]:
            print(f"⚠️  {a}")
        decisions = resultat["decisions"]
        print(f"{len(decisions)} mail(s) rattaché(s) :")
        for d in sorted(decisions, key=lambda x: x["recu_le"]):
            print(ligne(d))
        if not args.appliquer:
            print("Lecture seule : rien n'est écrit. Relance avec --appliquer pour enregistrer.")
            return 0
        if not decisions:
            print("Rien à enregistrer.")
            return 0
        sauvegarde = sauvegarder_base()
        print(f"Sauvegarde : {sauvegarde}")
        bilan = boite_db.appliquer(args.utilisateur, decisions)
        print(f"Écrit : {bilan['reponses']} réponse(s), {bilan['statuts']} statut(s) changé(s), "
              f"{bilan['invalidees']} adresse(s) invalidée(s)"
              + (f", sans contact : {', '.join(bilan['sans_contact'])}" if bilan["sans_contact"] else "")
              + (f", prêtes à renvoyer au secours : {', '.join(bilan['a_renvoyer'])}" if bilan["a_renvoyer"] else "")
              + ".")
        if args.telegram:
            from boite.notifications import envoyer_immediates
            from shared.telegram import depuis_env
            tg = depuis_env()
            if tg:
                envoyer_immediates(decisions, tg)
        return 0
    finally:
        for v in verrous:
            v.liberer()


if __name__ == "__main__":
    raise SystemExit(main())
