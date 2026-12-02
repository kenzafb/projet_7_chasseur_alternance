"""
scripts/nettoyer_boite_alternance.py
====================================
Nettoyage de la boîte (D233) : met à la Corbeille Gmail les seuls mails
enregistrés par l'archive alternance (D232) : mes envois de candidature
alternance (envois, origine « archive ») et les réponses, bounces et
réponses automatiques rattachés (réponses, état « archive »).

Jamais touchés (exclus, avec la raison dans la liste) :
  - un mail qui n'est pas dans l'archive (non rattaché, stage, job, perso) :
    il n'est même pas cherché ;
  - un mail dont le Message-ID est aussi enregistré en stage ou en job ;
  - un mail daté (en-tête Date ou date de réception) après le 24/11/2026 ;
  - un mail étoilé (\\Flagged, \\Starred) ou marqué important (\\Important) ;
  - un mail portant un libellé posé par l'utilisateur (tout libellé hors
    libellés système, ceux qui commencent par une barre oblique inverse) ;
  - un mail dont les données en base ne correspondent pas (entreprise
    absente ou pas en alternance, destinataires, expéditeur, date) ;
  - un mail introuvable, sans vrai Message-ID, ou en plusieurs exemplaires.

Chaque mail est retrouvé par son Message-ID (UID SEARCH HEADER Message-ID)
dans « Tous les messages » (\\All), où sont aussi les mails envoyés.

Par défaut, lecture seule (EXAMINE, SEARCH, FETCH de FLAGS, INTERNALDATE,
X-GM-LABELS et BODY.PEEK des seuls en-têtes ; drapeaux \\Seen relevés avant
et après) : liste (date, sens, expéditeur ou destinataire, objet) dans un
fichier, nombres par catégorie, mails exclus et pourquoi, empreinte de la
sélection.

    venv/bin/python scripts/nettoyer_boite_alternance.py --utilisateur 1 \\
        --base ~/Bureau/workspace/chasseur/data/chasseur_v2.db --env ~/Bureau/workspace/chasseur/.env

--appliquer --empreinte E : refait la sélection, refuse si elle diffère de
celle validée (empreinte E), puis
  1. sauvegarde .mbox complète de ces mails dans ~/sauvegardes_chasseur/
     (BODY.PEEK[], format mboxrd aux octets exacts, plus un manifeste
     .manifeste.json), relue et vérifiée avant toute écriture : nombre,
     Message-ID, SHA-256 de chaque mail égal à celui de l'original IMAP ;
  2. déplacement dans la Corbeille Gmail (\\Trash) par UID MOVE, après un
     dernier contrôle des libellés et drapeaux dans la même session ;
     jamais EXPUNGE, jamais CLOSE ; aucun autre mail touché ;
  3. vérification : drapeaux \\Seen des autres mails relevés avant et après,
     mails absents de \\All et présents dans la Corbeille ; rapport.
"""

import argparse
import hashlib
import json
import mailbox
import os
import re
import sqlite3
import sys
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from email import message_from_bytes
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent

MODE = "alternance"
FIN = date(2026, 11, 24)
DEBUT_RECHERCHE = date(2026, 5, 20)
ECART_DATE = timedelta(minutes=5)
LOT_CORPS = 20
CATEGORIES = ("envoi", "humaine", "automatique", "bounce")
LIBELLES_SENS = {"envoye": "envoyé", "recu": "reçu"}


def _norm(a) -> str:
    return (a or "").strip().lower()


def _instant(valeur) -> datetime | None:
    """Date de la base (texte, UTC si sans fuseau) → datetime avec fuseau."""
    if not valeur:
        return None
    d = valeur if isinstance(valeur, datetime) else datetime.fromisoformat(str(valeur).replace(" ", "T"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _texte_date(d: datetime | None) -> str:
    """Date affichée, heure de Paris."""
    from zoneinfo import ZoneInfo
    return d.astimezone(ZoneInfo("Europe/Paris")).isoformat() if d else ""


def limite() -> datetime:
    """Fin du 24/11/2026, heure de Paris."""
    from zoneinfo import ZoneInfo
    return datetime.combine(FIN, time(23, 59, 59), tzinfo=ZoneInfo("Europe/Paris"))


# ─── Base (lecture seule) ─────────────────────────────────────────────────────
def charger_base(chemin: Path, user_id: int) -> dict:
    """Mails attendus de l'archive et ce qui sert à les vérifier."""
    cx = sqlite3.connect(f"file:{chemin}?mode=ro", uri=True)
    try:
        en_alternance = {eid for (eid,) in cx.execute(
            "select entreprise_id from entreprises_modes where user_id=? and mode=? and mail_envoye=1",
            (user_id, MODE))}
        noms = {i: n or "" for i, n in cx.execute("select id, nom_commercial from entreprises where user_id=?",
                                                  (user_id,))}
        autres_modes = {m for (m,) in cx.execute(
            "select message_id from envois where user_id=? and mode!=? union "
            "select message_id from reponses where user_id=? and mode!=?", (user_id, MODE, user_id, MODE))}
        attendus = []
        for mid, eid, dest, le in cx.execute(
                "select message_id, entreprise_id, destinataires, envoye_le from envois "
                "where user_id=? and mode=? and origine='archive'", (user_id, MODE)):
            attendus.append({"message_id": mid, "sens": "envoye", "categorie": "envoi", "entreprise_id": eid,
                             "adresses": [_norm(a) for a in json.loads(dest or "[]")], "date": _instant(le)})
        for mid, eid, exp, le, type_ in cx.execute(
                "select message_id, entreprise_id, expediteur, recu_le, type from reponses "
                "where user_id=? and mode=? and etat='archive'", (user_id, MODE)):
            attendus.append({"message_id": mid, "sens": "recu", "categorie": type_, "entreprise_id": eid,
                             "adresses": [_norm(exp)], "date": _instant(le)})
        return {"attendus": attendus, "en_alternance": en_alternance, "noms": noms, "autres_modes": autres_modes}
    finally:
        cx.close()


def vrai_message_id(mid: str) -> bool:
    return bool(re.fullmatch(r"<[^<>\s]+>", mid or "")) and not mid.endswith("@chasseur>")


# ─── Règles d'exclusion (sans réseau, testées) ────────────────────────────────
def raison_libelles(infos: dict) -> str | None:
    """Étoilé, important ou libellé personnel : raison d'exclure, sinon None."""
    drapeaux, libelles = set(infos.get("drapeaux") or ()), list(infos.get("libelles") or [])
    if "\\Flagged" in drapeaux or "\\Starred" in libelles:
        return "étoilé"
    if "\\Important" in libelles:
        return "marqué important"
    perso = [x for x in libelles if not x.startswith("\\")]
    if perso:
        return f"libellé personnel « {perso[0]} »"
    return None


def raison_exclusion(attendu: dict, uids: list[int], infos: dict | None, msg, base: dict) -> str | None:
    """Pourquoi ce mail de l'archive ne doit pas être touché, ou None."""
    from boite import mail
    if not vrai_message_id(attendu["message_id"]):
        return "sans vrai Message-ID (retrouvé par son seul numéro)"
    if attendu["message_id"] in base["autres_modes"]:
        return "aussi enregistré en stage ou en job"
    if attendu["entreprise_id"] not in base["en_alternance"]:
        return "données absentes en base (entreprise pas envoyée en alternance)"
    if not uids:
        return "introuvable dans la boîte"
    if len(uids) > 1:
        return f"{len(uids)} mails avec ce Message-ID"
    infos = infos or {}
    date_entete, date_interne = mail.date(msg), infos.get("date_interne")
    if any(d and d > limite() for d in (date_entete, date_interne)):
        return "daté après le 24/11"
    if raison := raison_libelles(infos):
        return raison
    if not meme_date(date_entete, attendu["date"]):
        return "données en base différentes (date)"
    if attendu["sens"] == "envoye":
        dest = set(mail.adresses(msg, "To") + mail.adresses(msg, "Cc"))
        if not set(attendu["adresses"]) <= dest:
            return "données en base différentes (destinataires)"
    elif mail.adresse(msg.get("From")) != attendu["adresses"][0]:
        return "données en base différentes (expéditeur)"
    return None


def meme_date(entete: datetime | None, en_base: datetime | None) -> bool:
    """Date de l'en-tête égale (à ECART_DATE près) à celle de la base. La
    boîte (D229, D232) a enregistré les réceptions à l'heure du fuseau de
    l'expéditeur, relue comme UTC : les deux lectures sont acceptées."""
    if entete is None or en_base is None:
        return False
    return abs(entete - en_base) <= ECART_DATE or \
        abs(entete.replace(tzinfo=None) - en_base.replace(tzinfo=None)) <= ECART_DATE


def empreinte(selection: list[dict], uidvalidity) -> str:
    texte = f"{uidvalidity}|" + "|".join(sorted(f"{s['message_id']}:{s['uid']}" for s in selection))
    return hashlib.sha256(texte.encode()).hexdigest()[:16]


# ─── Sélection (lecture seule) ────────────────────────────────────────────────
def selectionner(lecture, base: dict) -> dict:
    """Retrouve les mails attendus dans \\All et les trie en sélection et
    exclusions. La connexion doit avoir été ouverte avec libelles=True."""
    from boite import mail
    from boite.imap import chaine, date_imap
    sp = lecture.dossiers_speciaux()
    dossier = sp.get("\\All")
    if not dossier:
        raise SystemExit("❌ Dossier « Tous les messages » (\\All) introuvable : rien n'est fait.")
    lecture.examiner(dossier)
    uidvalidity = lecture.uidvalidity
    fenetre = lecture.chercher("SINCE", date_imap(DEBUT_RECHERCHE))
    avant = lecture.drapeaux(fenetre)   # avant toute lecture d'en-têtes
    ids = [a["message_id"] for a in base["attendus"] if vrai_message_id(a["message_id"])]
    uids = lecture.chercher_par_lots(["SINCE", date_imap(DEBUT_RECHERCHE)],
                                     [f"HEADER Message-ID {chaine(m)}" for m in ids]) if ids else []
    entetes = {u: mail.lire(o) for u, o in lecture.entetes(uids, ("MESSAGE-ID", "FROM", "TO", "CC", "DATE",
                                                                    "SUBJECT")).items()}
    par_id = {}
    for u, m in entetes.items():
        par_id.setdefault(mail.message_id(m), []).append(u)
    infos = lecture.drapeaux_et_libelles(uids)
    selection, exclus = [], []
    for a in base["attendus"]:
        trouves = sorted(par_id.get(a["message_id"], []))
        msg = entetes.get(trouves[0]) if len(trouves) == 1 else None
        raison = raison_exclusion(a, trouves, infos.get(trouves[0]) if len(trouves) == 1 else None,
                                  msg if msg is not None else mail.lire(b""), base)
        ligne = {"message_id": a["message_id"], "sens": a["sens"], "categorie": a["categorie"],
                 "entreprise": base["noms"].get(a["entreprise_id"], "?"),
                 "date": _texte_date((mail.date(msg) if msg is not None else None) or a["date"]),
                 "qui": ", ".join(mail.adresses(msg, "To")) if (msg is not None and a["sens"] == "envoye")
                 else (mail.adresse(msg.get("From")) if msg is not None else ", ".join(a["adresses"])),
                 "objet": mail.objet(msg) if msg is not None else "", "uid": trouves[0] if len(trouves) == 1 else None}
        if raison:
            exclus.append({**ligne, "raison": raison})
        else:
            selection.append(ligne)
    return {"dossier": dossier, "uidvalidity": uidvalidity, "fenetre": fenetre, "avant": avant, "selection": selection,
            "exclus": exclus, "empreinte": empreinte(selection, uidvalidity)}


def compter(sel: dict) -> dict:
    return {"attendus": len(sel["selection"]) + len(sel["exclus"]), "selectionnes": len(sel["selection"]),
            "par_categorie": {c: sum(s["categorie"] == c for s in sel["selection"]) for c in CATEGORIES},
            "exclus": len(sel["exclus"]), "exclus_par_raison": dict(Counter(e["raison"] for e in sel["exclus"]))}


def ecrire_liste(sel: dict, chemin: Path, titre: str):
    n = compter(sel)
    t = [titre, f"Empreinte de la sélection : {sel['empreinte']}", ""]
    t.append(f"Mails de l'archive : {n['attendus']} ; sélectionnés : {n['selectionnes']} ; exclus : {n['exclus']}")
    t += [f"  {c} : {v}" for c, v in n["par_categorie"].items()]
    t += ["", "=== Sélectionnés (date | sens | expéditeur ou destinataire | objet | catégorie | entreprise) ==="]
    for s in sorted(sel["selection"], key=lambda x: x["date"]):
        t.append(f"{s['date'][:16].replace('T', ' ')} | {LIBELLES_SENS[s['sens']]} | {s['qui']} | {s['objet']} | "
                 f"{s['categorie']} | {s['entreprise']}")
    t += ["", "=== Exclus (jamais touchés) : raison | date | sens | expéditeur ou destinataire | objet | entreprise ==="]
    for e in sorted(sel["exclus"], key=lambda x: (x["raison"], x["date"])):
        t.append(f"{e['raison']} | {e['date'][:16].replace('T', ' ')} | {LIBELLES_SENS[e['sens']]} | {e['qui']} | "
                 f"{e['objet']} | {e['entreprise']}")
    ecrire_prive(chemin, "\n".join(t) + "\n")


def ecrire_prive(chemin: Path, texte: str):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.chmod(chemin, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(texte)


def seen_changes(avant: dict, apres: dict, ignores=()) -> int:
    ignores = set(ignores)
    return sum(("\\Seen" in avant[u]) != ("\\Seen" in apres[u]) for u in avant if u in apres and u not in ignores)


# ─── Sauvegarde .mbox ─────────────────────────────────────────────────────────
_LIGNE_FROM = re.compile(rb"(?m)^(>*From )")
SEPARATEUR = b"From MAILER-DAEMON Thu Jan  1 00:00:00 1970\n"


class SauvegardeInvalide(SystemExit):
    """La sauvegarde ne se relit pas à l'identique : rien n'est déplacé."""


def echapper(octets: bytes) -> bytes:
    """mboxrd : une ligne qui commence par « From » (après des « > »
    éventuels) reçoit un « > » de plus ; rien d'autre ne change (fins de
    ligne CRLF gardées)."""
    return _LIGNE_FROM.sub(rb">\1", octets)


def _desechapper_ligne(ligne: bytes) -> bytes:
    return ligne[1:] if ligne.startswith(b">") and ligne.lstrip(b">").startswith(b"From ") else ligne


def ecrire_mboxrd(f, octets: bytes):
    """Un mail tel quel (octets exacts, seul l'échappement mboxrd), précédé
    de sa ligne « From » et suivi d'un saut de ligne séparateur."""
    f.write(SEPARATEUR)
    f.write(echapper(octets))
    f.write(b"\n")


def empreintes_mboxrd(chemin: Path) -> list[str]:
    """Relit le fichier ligne à ligne (sans tout charger) et rend le SHA-256
    de chaque mail après annulation de l'échappement et retrait du
    séparateur : égal à celui des octets IMAP si rien n'a changé."""
    out, h, precedente = [], None, None
    with open(chemin, "rb") as f:
        for ligne in f:
            if ligne.startswith(b"From "):
                if h is not None:
                    if precedente is None or not precedente.endswith(b"\n"):
                        raise SauvegardeInvalide("❌ Sauvegarde : séparateur manquant : rien n'est déplacé.")
                    h.update(_desechapper_ligne(precedente)[:-1])
                    out.append(h.hexdigest())
                h, precedente = hashlib.sha256(), None
                continue
            if h is None:
                raise SauvegardeInvalide("❌ Sauvegarde : début de fichier illisible : rien n'est déplacé.")
            if precedente is not None:
                h.update(_desechapper_ligne(precedente))
            precedente = ligne
    if h is not None:
        if precedente is None or not precedente.endswith(b"\n"):
            raise SauvegardeInvalide("❌ Sauvegarde : fin de fichier tronquée : rien n'est déplacé.")
        h.update(_desechapper_ligne(precedente)[:-1])
        out.append(h.hexdigest())
    return out


def sauvegarder_mbox(lecture, selection: list[dict], chemin: Path) -> dict:
    """Mails entiers (BODY.PEEK[]) dans un .mbox au format mboxrd qui garde
    leurs octets exacts (droits 600), plus un manifeste (Message-ID, UID,
    taille, SHA-256). Puis relu : nombre, Message-ID (lecture par le module
    mailbox, comme un client mail) et SHA-256 de chaque mail comparé à celui
    des octets IMAP. Le moindre écart lève SauvegardeInvalide : rien n'est
    déplacé."""
    from boite import mail
    chemin.parent.mkdir(parents=True, exist_ok=True)
    manifeste = []
    fd = os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        uids = [s["uid"] for s in selection]
        for i in range(0, len(uids), LOT_CORPS):
            corps = lecture.messages(uids[i:i + LOT_CORPS])
            for u in uids[i:i + LOT_CORPS]:
                octets = corps.get(u)
                if not octets:
                    raise SauvegardeInvalide(f"❌ Mail {u} illisible pendant la sauvegarde : rien n'est déplacé.")
                manifeste.append({"message_id": mail.message_id(message_from_bytes(octets)), "uid": u,
                                  "taille": len(octets), "sha256": hashlib.sha256(octets).hexdigest()})
                ecrire_mboxrd(f, octets)
            del corps
        f.flush()
        os.fsync(f.fileno())
    os.chmod(chemin, 0o600)
    ecrire_prive(chemin.with_suffix(".manifeste.json"), json.dumps(manifeste, ensure_ascii=False, indent=1))
    verifier_sauvegarde(chemin, manifeste, {s["message_id"] for s in selection})
    return {"chemin": str(chemin), "mails": len(manifeste), "octets": chemin.stat().st_size,
            "manifeste": str(chemin.with_suffix(".manifeste.json"))}


def verifier_sauvegarde(chemin: Path, manifeste: list[dict], ids_selection: set[str]):
    """Nombre, Message-ID et SHA-256 de chaque mail relu : tout ou rien."""
    from boite import mail
    if len(manifeste) != len(ids_selection) or {m["message_id"] for m in manifeste} != ids_selection:
        raise SauvegardeInvalide("❌ La sauvegarde ne contient pas exactement la sélection : rien n'est déplacé.")
    relue = mailbox.mbox(chemin, create=False)
    try:
        ids_relus = [mail.message_id(message_from_bytes(relue.get_bytes(k))) for k in relue.iterkeys()]
    finally:
        relue.close()
    if ids_relus != [m["message_id"] for m in manifeste]:
        raise SauvegardeInvalide("❌ La sauvegarde ne se relit pas à l'identique (nombre ou Message-ID) : "
                                 "rien n'est déplacé.")
    empreintes = empreintes_mboxrd(chemin)
    ecarts = len(empreintes) != len(manifeste) or \
        sum(e != m["sha256"] for e, m in zip(empreintes, manifeste))
    if ecarts:
        raise SauvegardeInvalide(f"❌ Sauvegarde : contenu différent de l'original pour "
                                 f"{ecarts if ecarts is not True else 'plusieurs'} mail(s) (SHA-256) : "
                                 "rien n'est déplacé.")


# ─── Lancement ────────────────────────────────────────────────────────────────
def _preparer_env(args):
    base = Path(args.base).expanduser().resolve()
    os.environ["CHASSEUR_ENV_FILE"] = str(Path(args.env).expanduser())
    os.environ["DATABASE_URL"] = f"sqlite:///file:{base}?mode=ro&uri=true"
    sys.path.insert(0, str(RACINE))
    from shared import config
    if "mode=ro" not in str(config.DATABASE_URL):
        raise SystemExit("❌ La base ne serait pas ouverte en lecture seule : arrêt.")
    return base


def lister(args, fabrique=None) -> int:
    base_chemin = _preparer_env(args)
    from shared.compte_envoi import _compte_complet
    r = executer_liste(base_chemin, args.utilisateur, _compte_complet(args.utilisateur),
                       Path(args.liste).expanduser(), fabrique)
    n = r["nombres"]
    print(f"Mails de l'archive : {n['attendus']} ; sélectionnés : {n['selectionnes']} ; exclus : {n['exclus']}")
    print(f"  par catégorie : {n['par_categorie']}")
    print(f"  exclus par raison : {n['exclus_par_raison']}")
    print(f"Drapeaux \\All (depuis le {DEBUT_RECHERCHE:%d/%m}) : \\Seen changé sur {r['seen_changes']} / {r['fenetre']}")
    print(f"Commandes IMAP envoyées : {r['commandes']}")
    print(f"Liste : {r['liste']}")
    print(f"Empreinte de la sélection : {r['empreinte']}")
    return 0 if not r["seen_changes"] else 2


def executer_liste(base_chemin: Path, user_id: int, compte: dict, chemin_liste: Path, fabrique=None) -> dict:
    from boite.imap import Lecture
    base = charger_base(base_chemin, user_id)
    with Lecture(compte, fabrique, libelles=True) as lecture:
        sel = selectionner(lecture, base)
        apres = lecture.drapeaux(sel["fenetre"])
        commandes = sorted(set(lecture.commandes))
    ecrire_liste(sel, chemin_liste, "Nettoyage de la boîte, archive alternance — LECTURE SEULE, rien n'est déplacé")
    return {"nombres": compter(sel), "seen_changes": seen_changes(sel["avant"], apres), "fenetre": len(sel["avant"]),
            "commandes": commandes, "liste": str(chemin_liste), "empreinte": sel["empreinte"], "selection": sel}


def appliquer(args, fabrique=None) -> int:
    base_chemin = _preparer_env(args)
    from scripts.boite import VERROU_BOITE
    from shared.compte_envoi import _compte_complet
    from shared.verrous import Verrou
    verrou = Verrou(VERROU_BOITE.format(args.utilisateur))
    if not verrou.prendre():
        print("❌ Un relevé de la boîte est en cours : --appliquer refusé.", file=sys.stderr)
        return 3
    try:
        r = executer_appliquer(base_chemin, args.utilisateur, _compte_complet(args.utilisateur), args.empreinte,
                               Path(args.sauvegardes).expanduser(), fabrique)
    finally:
        verrou.liberer()
    if r.get("refus"):
        print(f"❌ {r['refus']}", file=sys.stderr)
        return 1
    if not r.get("sauvegarde"):
        print("Rien à déplacer.")
        return 0
    s = r["sauvegarde"]
    print(f"Sauvegarde : {s['chemin']} ({s['mails']} mails, {s['octets']} octets), relue et vérifiée")
    print(f"Déplacés dans la Corbeille : {r['deplaces']} / {r['selectionnes']}")
    if r["ecartes"]:
        print(f"Écartés au dernier contrôle : {len(r['ecartes'])} ({dict(Counter(r['ecartes'].values()))})")
    print(f"Encore dans « Tous les messages » : {r['restes']} ; trouvés dans la Corbeille : {r['en_corbeille']}")
    print(f"Autres mails : \\Seen changé sur {r['seen_changes']} / {r['autres']} ; disparus : {r['autres_disparus']}")
    print(f"Commandes IMAP envoyées : {r['commandes']}")
    return 0 if r["ok"] else 2


def executer_appliquer(base_chemin: Path, user_id: int, compte: dict, empreinte_validee: str,
                       dossier_sauvegardes: Path, fabrique=None) -> dict:
    from boite.imap import Ecriture, Lecture, chaine, date_imap
    base = charger_base(base_chemin, user_id)
    chemin_mbox = dossier_sauvegardes / f"boite_alternance_{datetime.now():%Y%m%d-%H%M%S}.mbox"
    # 1. Sélection refaite et comparée à celle validée ; sauvegarde relue
    with Lecture(compte, fabrique, libelles=True) as lecture:
        sel = selectionner(lecture, base)
        if sel["empreinte"] != empreinte_validee:
            return {"refus": f"La sélection a changé depuis la liste validée (empreinte {sel['empreinte']} au lieu "
                             f"de {empreinte_validee}) : rien n'est fait. Refais la liste."}
        if not sel["selection"]:
            return {}
        sauvegarde = sauvegarder_mbox(lecture, sel["selection"], chemin_mbox)
        commandes = list(lecture.commandes)
    # 2. Déplacement, dernier contrôle dans la même session
    uids = [s["uid"] for s in sel["selection"]]
    with Ecriture(compte, fabrique) as ecriture:
        r = ecriture.deplacer_vers_corbeille(sel["dossier"], uids, sel["uidvalidity"], controle=raison_libelles)
        commandes += ecriture.commandes
    deplaces = set(r["deplaces"])
    # 3. Vérification
    ids = [s["message_id"] for s in sel["selection"] if s["uid"] in deplaces]
    with Lecture(compte, fabrique) as lecture:
        sp = lecture.dossiers_speciaux()
        lecture.examiner(sel["dossier"])
        apres = lecture.drapeaux(lecture.chercher("SINCE", date_imap(DEBUT_RECHERCHE)))
        termes = [f"HEADER Message-ID {chaine(m)}" for m in ids]
        restes = lecture.chercher_par_lots(["SINCE", date_imap(DEBUT_RECHERCHE)], termes) if ids else []
        lecture.examiner(sp["\\Trash"])
        en_corbeille = lecture.chercher_par_lots(["ALL"], termes) if ids else []
        commandes += lecture.commandes
    autres = {u: f for u, f in sel["avant"].items() if u not in deplaces}
    return {"sauvegarde": sauvegarde, "selectionnes": len(uids), "deplaces": len(deplaces), "ecartes": r["ecartes"],
            "restes": len(restes), "en_corbeille": len(en_corbeille), "seen_changes": seen_changes(autres, apres),
            "autres": len(autres), "autres_disparus": len(set(autres) - set(apres)),
            "commandes": sorted(set(commandes)), "ok": not restes and len(en_corbeille) >= len(deplaces)}


def main(argv=None, fabrique=None) -> int:
    p = argparse.ArgumentParser(description="Nettoyage de la boîte : archive alternance (lecture seule par défaut)")
    p.add_argument("--utilisateur", type=int, required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--env", required=True)
    p.add_argument("--liste", default="~/mesure_boite/nettoyage_alternance_liste.txt")
    p.add_argument("--sauvegardes", default="~/sauvegardes_chasseur")
    p.add_argument("--appliquer", action="store_true", help="sauvegarde .mbox puis Corbeille")
    p.add_argument("--empreinte", help="avec --appliquer : empreinte de la liste validée")
    args = p.parse_args(argv)
    if args.appliquer:
        if not args.empreinte:
            p.error("--appliquer demande --empreinte (celle de la liste validée)")
        return appliquer(args, fabrique)
    return lister(args, fabrique)


if __name__ == "__main__":
    raise SystemExit(main())
