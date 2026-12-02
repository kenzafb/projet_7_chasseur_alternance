"""
scripts/exporter_mails_mesure.py
================================
Exporte, pour annotation, le texte des mails rattachés listés dans le CSV de
scripts/mesurer_boite.py (D229), et rien d'autre.

Lecture seule de bout en bout :
  - base ouverte en ?mode=ro (seul le compte d'envoi y est lu) ;
  - boîte : EXAMINE, SEARCH, FETCH de FLAGS et de BODY.PEEK seulement (classe
    boite.imap.Lecture, liste blanche) ; aucun STORE, aucune remise en
    l'état : si les drapeaux \\Seen ont changé, le script le dit et s'arrête
    en erreur ;
  - drapeaux \\Seen de toute la fenêtre relevés avant et après.

Chaque ligne du CSV est retrouvée par l'adresse de l'expéditeur et la date
à la minute (comme le CSV les écrit). La recherche côté serveur ne vise que
les expéditeurs du CSV ; parmi ses résultats, seuls les en-têtes From et
Date sont lus, et le corps n'est lu que pour les mails retrouvés. Une ligne
introuvable ou ambiguë est signalée, sans rien exporter pour elle.

Sortie (droits 600) : un bloc par ligne du CSV. Le terminal n'affiche que
des nombres.

    venv/bin/python scripts/exporter_mails_mesure.py --utilisateur 1 \\
        --base ~/Bureau/workspace/chasseur/data/chasseur_v2.db --env ~/Bureau/workspace/chasseur/.env \\
        --csv ~/mesure_boite/mesure.csv --sortie ~/mesure_boite/mails_a_annoter.txt
"""

import argparse
import csv
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
TAILLE_TEXTE = 1500
LIGNES_RAPPORT = 10

# Citation de mon message que boite.mail.texte ne voit pas : « Le …, X <x@y> »
# puis « a écrit : » à la ligne suivante (Gmail coupe souvent ainsi)
_CITATION_DEUX_LIGNES = re.compile(r"(?im)^\s*(?:le|on)\s[^\n]{3,200}\n[^\n]{0,200}(?:a [ée]crit|wrote)\s*:\s*$")
_CITATION_OUTLOOK = re.compile(r"(?im)^\s*(?:\*?de\s*:|\*?from\s*:)[^\n]*\n(?:[^\n]*\n){0,3}?\s*\*?(?:envoy[ée]\s*:|sent\s*:)")


def nettoyer(texte: str) -> str:
    """Texte déjà privé de la citation par boite.mail.texte : coupe les
    citations sur deux lignes, retire les blancs, coupe à TAILLE_TEXTE."""
    for motif in (_CITATION_DEUX_LIGNES, _CITATION_OUTLOOK):
        m = motif.search(texte)
        if m:
            texte = texte[:m.start()]
    lignes = [" ".join(l.split()) for l in texte.replace("\r\n", "\n").split("\n")]
    sortie = re.sub(r"\n{3,}", "\n\n", "\n".join(lignes)).strip()
    return sortie if len(sortie) <= TAILLE_TEXTE else sortie[:TAILLE_TEXTE] + " […]"


def rapport_bounce(msg) -> list[str]:
    """Les LIGNES_RAPPORT premières lignes non vides de la partie lisible du
    rapport (premier text/plain hors du mail d'origine joint)."""
    from boite import mail
    joint = set()
    for partie in msg.walk():
        if partie.get_content_type() in ("message/rfc822", "message/global", "text/rfc822-headers"):
            for sous in partie.walk():
                joint.add(id(sous))
            continue
        if id(partie) in joint or partie.get_content_type() not in ("text/plain", "text/html"):
            continue
        brut = mail._texte_brut(partie)
        if partie.get_content_type() == "text/html":
            brut = mail._sans_html(brut)
        lignes = [" ".join(l.split()) for l in brut.splitlines() if l.strip()]
        if lignes:
            return lignes[:LIGNES_RAPPORT]
    return []


def cle(adresse: str, date: datetime | None) -> tuple[str, str]:
    return (adresse or "").lower(), date.strftime("%Y-%m-%d %H:%M") if date else ""


def bloc(ligne: dict, msg) -> str:
    from boite import mail
    type_ = "répondue" if ligne["etat"] == "repondue" else ligne["type"]
    t = [f"=== Ligne {ligne['n']} ===",
         f"Date : {ligne['date']}",
         f"Expéditeur : {ligne['expediteur']}",
         f"Objet : {mail.objet(msg) if msg is not None else '?'}",
         f"Mode : {ligne['mode']}",
         f"Candidature : {ligne['entreprise']}",
         f"Type proposé : {type_}",
         f"Catégorie proposée : {ligne['categorie_proposee']}"]
    if msg is None:
        t.append(f"Mail non retrouvé ({ligne['_probleme']}) : rien d'exporté.")
    elif ligne["type"] == mail.BOUNCE:
        echecs = mail.lire_bounce(msg)["echecs"]
        if echecs:
            for e in echecs:
                t.append(f"Adresse en échec : {e['adresse']} ; code : {e['code'] or 'aucun'}")
        else:
            t.append("Adresse en échec : aucune trouvée ; code : aucun")
        t.append(f"Rapport ({LIGNES_RAPPORT} premières lignes) :")
        t += [f"  {l}" for l in rapport_bounce(msg)] or ["  (vide)"]
    else:
        t.append("Texte :")
        t.append(nettoyer(mail.texte(msg)) or "(vide)")
    return "\n".join(t) + "\n"


def exporter(args) -> int:
    base = Path(args.base).expanduser().resolve()
    os.environ["CHASSEUR_ENV_FILE"] = str(Path(args.env).expanduser())
    os.environ["DATABASE_URL"] = f"sqlite:///file:{base}?mode=ro&uri=true"
    sys.path.insert(0, str(RACINE))
    from boite import mail
    from boite.imap import Lecture, chaine, date_imap
    from shared import config
    from shared.compte_envoi import _compte_complet
    if "mode=ro" not in str(config.DATABASE_URL):
        raise SystemExit("❌ La base ne serait pas ouverte en lecture seule : arrêt.")

    with open(Path(args.csv).expanduser(), encoding="utf-8") as f:
        lignes = list(csv.DictReader(f))
    if not lignes:
        raise SystemExit("❌ CSV vide.")
    dates = [datetime.strptime(l["date"], "%Y-%m-%d %H:%M") for l in lignes]
    depuis, jusque = min(dates) - timedelta(days=2), max(dates) + timedelta(days=2)
    expediteurs = sorted({l["expediteur"].lower() for l in lignes if l["expediteur"]})

    compte = _compte_complet(args.utilisateur)
    with Lecture(compte) as lecture:
        dossier = lecture.dossiers_speciaux().get("\\All", "INBOX")
        lecture.examiner(dossier)
        fenetre = lecture.chercher("SINCE", date_imap(depuis), "BEFORE", date_imap(jusque))
        avant = lecture.drapeaux(fenetre)

        uids = set()
        for exp in expediteurs:
            uids.update(lecture.chercher("SINCE", date_imap(depuis), "BEFORE", date_imap(jusque),
                                         "FROM", chaine(exp)))
        uids = sorted(uids)
        index = {}
        for uid, octets in lecture.entetes(uids, ("FROM", "DATE")).items():
            m = mail.lire(octets)
            index.setdefault(cle(mail.adresse(m.get("From")), mail.date(m)), []).append(uid)

        retrouves = {}
        for l in lignes:
            trouves = index.get((l["expediteur"].lower(), l["date"]), [])
            if len(trouves) == 1:
                retrouves[l["n"]] = trouves[0]
            else:
                l["_probleme"] = "introuvable" if not trouves else f"{len(trouves)} mails possibles"
        corps = lecture.messages(sorted(set(retrouves.values())))
        apres = lecture.drapeaux(fenetre)
        commandes = sorted(set(lecture.commandes))

    sortie = Path(args.sortie).expanduser()
    sortie.parent.mkdir(parents=True, exist_ok=True)
    descripteur = os.open(sortie, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.chmod(sortie, 0o600)
    with os.fdopen(descripteur, "w", encoding="utf-8") as f:
        for l in lignes:
            uid = retrouves.get(l["n"])
            f.write(bloc(l, mail.lire(corps[uid]) if uid in corps else None) + "\n")

    communs = set(avant) & set(apres)
    changes = [u for u in communs if ("\\Seen" in avant[u]) != ("\\Seen" in apres[u])]
    print(f"Lignes du CSV : {len(lignes)} ; mails retrouvés et exportés : {len(retrouves)} ; "
          f"non retrouvés : {len(lignes) - len(retrouves)}")
    print(f"Fenêtre {date_imap(depuis)} → {date_imap(jusque)} : {len(avant)} mail(s) avant, {len(apres)} après ; "
          f"lus {sum(chr(92) + 'Seen' in v for v in avant.values())} avant, "
          f"{sum(chr(92) + 'Seen' in v for v in apres.values())} après ; \\Seen changé sur {len(changes)}")
    print(f"Commandes IMAP envoyées : {commandes}")
    print(f"Fichier : {sortie}")
    if changes:
        print("❌ ALERTE : drapeau « lu » changé pendant la lecture ; aucune remise en l'état faite par ce script.")
        return 2
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--utilisateur", type=int, required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--env", required=True)
    p.add_argument("--csv", default="~/mesure_boite/mesure.csv")
    p.add_argument("--sortie", default="~/mesure_boite/mails_a_annoter.txt")
    return exporter(p.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
