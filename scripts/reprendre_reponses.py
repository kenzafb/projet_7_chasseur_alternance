"""
scripts/reprendre_reponses.py
=============================
Reprise des réponses déjà en base (D235, D236, D237), en deux temps.

1. Plan, en lecture seule partout (par défaut) :

    venv/bin/python scripts/reprendre_reponses.py --utilisateur 1 \\
        --base ~/Bureau/workspace/chasseur/data/chasseur_v2.db --env ~/Bureau/workspace/chasseur/.env

   - chaque réponse en base est relue : d'abord dans les sauvegardes .mbox
     du nettoyage (octets exacts, SHA-256 vérifié contre le manifeste),
     sinon dans la boîte (« Tous les messages », puis la Corbeille) par
     son Message-ID : EXAMINE et BODY.PEEK seulement, drapeaux « lu »
     relevés avant et après ;
   - D235 dates : l'en-tête Date donne l'instant exact ; une date en base
     égale à l'heure de l'expéditeur (et non à l'heure UTC) est à corriger ;
     toute autre différence est signalée « incohérente » et laissée ;
   - D236 actions : liens de site carrières et adresses de recrutement
     données, pour les réponses humaines et automatiques sans action notée ;
   - D237 adresse non destinée : chaque réponse humaine « autre » ou
     « redirection » est relue
     par l'IA locale (phrase vérifiée dans le mail) ; si l'adresse n'était
     pas faite pour les candidatures, elle sera invalidée, et sa
     confirmation par l'archive retirée.

   - D241 liens mal coupés : un lien déjà noté qui prolonge le lien de la
     partie HTML (mot collé à l'URL) est remplacé par le lien juste, la
     case « fait » gardée.

   Sortie : le plan (JSON, droits 600, sans aucun texte de mail) et son
   empreinte. La base est ouverte en lecture seule ; rien n'est écrit.

2. Écriture :

    venv/bin/python scripts/reprendre_reponses.py --utilisateur 1 --appliquer --plan FICHIER --empreinte XXXX

   refusée si l'empreinte ne correspond pas, si une campagne ou un relevé
   tourne, ou si la migration 0022 manque ; sauvegarde de la base, puis
   tout en une transaction. Une date déjà changée depuis le plan n'est pas
   touchée.
"""

import argparse
import glob
import hashlib
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent


def ecrire_prive(chemin: Path, texte: str):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.chmod(chemin, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(texte)


def empreinte(chemin: Path) -> str:
    return hashlib.sha256(Path(chemin).read_bytes()).hexdigest()[:16]


# ─── Dates ────────────────────────────────────────────────────────────────────
def _naif(texte: str) -> datetime:
    d = datetime.fromisoformat(str(texte))
    return (d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo else d).replace(microsecond=0)


def verdict_date(en_base: str, date_mail: datetime | None) -> dict:
    """{"etat": juste | a_corriger | incoherente | sans_date, "apres"}."""
    if date_mail is None:
        return {"etat": "sans_date", "apres": ""}
    stocke = _naif(en_base)
    utc = date_mail.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)
    mur = date_mail.replace(tzinfo=None, microsecond=0)
    if stocke == utc:
        return {"etat": "juste", "apres": ""}
    if stocke == mur:
        return {"etat": "a_corriger", "apres": utc.isoformat(sep=" ")}
    return {"etat": "incoherente", "apres": ""}


# ─── Lecture ──────────────────────────────────────────────────────────────────
def charger(base: Path, user_id: int) -> dict:
    cx = sqlite3.connect(f"file:{base}?mode=ro", uri=True)
    try:
        colonnes = {r[1] for r in cx.execute("pragma table_info(reponses)")}
        avec_actions = "actions" in colonnes
        reponses = []
        for row in cx.execute(
                "select r.id, r.message_id, r.recu_le, r.type, r.categorie, r.entreprise_id, r.mode, r.expediteur, "
                f"r.envoi_id, r.etat, {'r.actions' if avec_actions else chr(39) + '[]' + chr(39)}, "
                "coalesce(e.nom_commercial, ''), coalesce(e.site_web, ''), coalesce(e.extra, '{}'), "
                "coalesce(v.destinataires, ''), coalesce(m.mail_destinataires, '[]') "
                "from reponses r left join entreprises e on e.id = r.entreprise_id "
                "left join envois v on v.id = r.envoi_id "
                "left join entreprises_modes m on m.entreprise_id = r.entreprise_id and m.mode = r.mode "
                "where r.user_id = ? order by r.id", (user_id,)):
            (id_, mid, recu, type_, cat, eid, mode, exp, envoi, etat, actions, nom, site, extra, dest_envoi,
             dest_mode) = row
            extra = json.loads(extra or "{}")
            reponses.append({"id": id_, "message_id": mid, "recu_le": recu, "type": type_, "categorie": cat,
                             "entreprise_id": eid, "mode": mode, "expediteur": exp, "etat": etat,
                             "actions": json.loads(actions or "[]"), "nom": nom,
                             "site": site or extra.get("url_scrapee") or "",
                             "destinataires": json.loads(dest_envoi) if dest_envoi else json.loads(dest_mode or "[]")})
        etats = {e: s for e, s in cx.execute("select email, etat from etats_adresses where user_id = ?", (user_id,))}
        return {"reponses": reponses, "etats": etats, "avec_actions": avec_actions}
    finally:
        cx.close()


def lire_mails(voulus: set[str], mboxes: list[str], compte: dict | None, fabrique=None) -> dict:
    """{"octets": {Message-ID: octets}, "sources", "seen_changes", "commandes"}."""
    from boite import sauvegarde
    from boite.imap import Lecture, chaine
    octets, sources = {}, {"sauvegarde": 0, "boite": 0, "corbeille": 0}
    if mboxes:
        manifeste = {}
        for f in mboxes:
            m = Path(f).with_suffix(".manifeste.json")
            if not m.exists():
                raise SystemExit(f"❌ Manifeste absent pour {f} : sauvegarde non vérifiable, arrêt.")
            manifeste.update({x["message_id"]: x["sha256"] for x in json.loads(m.read_text())})
        for mid, o in sauvegarde.par_message_id(mboxes, voulus).items():
            if mid in manifeste and hashlib.sha256(o).hexdigest() != manifeste[mid]:
                raise SystemExit("❌ Un mail de la sauvegarde ne correspond plus à son manifeste (SHA-256) : arrêt.")
            octets[mid] = o
            sources["sauvegarde"] += 1
    reste = sorted(voulus - set(octets))
    seen, commandes = 0, []
    if reste and compte is not None:
        with Lecture(compte, fabrique) as lecture:
            speciaux = lecture.dossiers_speciaux()
            for cle, dossier in (("boite", speciaux.get("\\All", "INBOX")), ("corbeille", speciaux.get("\\Trash"))):
                if not dossier or not reste:
                    continue
                lecture.examiner(dossier)
                uids = {}
                for mid in reste:
                    trouves = lecture.chercher("HEADER", "Message-ID", chaine(mid))
                    if trouves:
                        uids[trouves[0]] = mid
                if not uids:
                    continue
                avant = lecture.drapeaux(list(uids))
                corps = lecture.messages(list(uids))
                apres = lecture.drapeaux(list(uids))
                seen += sum(("\\Seen" in avant.get(u, ())) != ("\\Seen" in apres.get(u, ())) for u in uids)
                for u, mid in uids.items():
                    if corps.get(u):
                        octets[mid] = corps[u]
                        sources[cle] += 1
                reste = [m for m in reste if m not in octets]
            commandes = sorted(set(lecture.commandes))
    return {"octets": octets, "sources": sources, "seen_changes": seen, "commandes": commandes}


# ─── Plan ─────────────────────────────────────────────────────────────────────
def construire_plan(base: Path, user_id: int, compte: dict | None, mboxes: list[str], fabrique=None,
                    avec_ia: bool = True, preciser: dict | None = None) -> dict:
    """preciser : {id de réponse: adresse} pour une réponse « non destinée »
    dont l'adresse visée ne se déduit pas (plusieurs adresses envoyées,
    toutes citées) ; l'adresse doit être l'une des adresses envoyées."""
    preciser = preciser or {}
    from boite import actions as actions_mod
    from boite import mail, tri
    from boite.rattachement import adresse_visee
    donnees = charger(base, user_id)
    reponses = donnees["reponses"]
    lus = lire_mails({r["message_id"] for r in reponses}, mboxes, compte, fabrique)
    plan = {"utilisateur": user_id, "cree_le": datetime.now().isoformat(timespec="seconds"),
            "sources": lus["sources"], "seen_changes": lus["seen_changes"], "commandes": lus["commandes"],
            "dates": [], "dates_resume": {}, "actions": [], "liens_corriges": [], "non_destinees": [], "autres_examinees": 0,
            "ia_erreurs": 0, "introuvables": 0}
    resume = {"juste": 0, "a_corriger": 0, "incoherente": 0, "sans_date": 0, "introuvable": 0}
    for r in reponses:
        o = lus["octets"].get(r["message_id"])
        if o is None:
            resume["introuvable"] += 1
            continue
        msg = mail.lire(o)
        v = verdict_date(r["recu_le"], mail.date(msg))
        resume[v["etat"]] += 1
        if v["etat"] == "a_corriger":
            plan["dates"].append({"id": r["id"], "avant": _naif(r["recu_le"]).isoformat(sep=" "), "apres": v["apres"]})
        if r["type"] not in ("humaine", "automatique"):
            continue
        texte = mail.texte(msg)
        trouvees = actions_mod.extraire(texte, deja_visees=r["destinataires"], mon_adresse=(compte or {}).get("adresse", ""),
                                        site=r["site"], html=mail.texte_html(msg)) if r["entreprise_id"] else []
        if r["actions"]:
            # D241 : lien déjà noté mais mal coupé (mot collé à l'URL) → le lien juste, « fait » gardé
            nouveaux = [a["valeur"] for a in trouvees if a["type"] == "lien"]
            for i, a in enumerate(r["actions"]):
                if a.get("type") != "lien" or a["valeur"] in nouveaux:
                    continue
                justes = [n for n in nouveaux if a["valeur"].startswith(n) and len(n) < len(a["valeur"])]
                if len(justes) == 1:
                    plan["liens_corriges"].append({"id": r["id"], "nom": r["nom"], "index": i,
                                                   "avant": a["valeur"], "apres": justes[0]})
        elif r["entreprise_id"]:
            if trouvees:
                plan["actions"].append({"id": r["id"], "entreprise_id": r["entreprise_id"], "nom": r["nom"],
                                        "mode": r["mode"], "type": r["type"], "actions": trouvees})
        if avec_ia and r["type"] == "humaine" and r["categorie"] in tri.CATEGORIES_NON_DESTINEE and r["entreprise_id"]:
            plan["autres_examinees"] += 1
            nd = tri.adresse_non_destinee(texte)
            if nd["erreur"] and nd["erreur"] != "phrase absente du mail":
                plan["ia_erreurs"] += 1
            if nd["non_destinee"]:
                adresse = adresse_visee(r["expediteur"], r["destinataires"], mail.texte_complet(msg)) or ""
                precisee = False
                if not adresse and r["id"] in preciser:
                    voulue = preciser[r["id"]].strip().lower()
                    if voulue not in [a.strip().lower() for a in r["destinataires"]]:
                        raise SystemExit(f"❌ --preciser {r['id']}={voulue} : pas une adresse visée par cette candidature.")
                    adresse, precisee = voulue, True
                plan["non_destinees"].append({"id": r["id"], "entreprise_id": r["entreprise_id"], "nom": r["nom"],
                                              "mode": r["mode"], "adresse": adresse, "precisee": precisee,
                                              "etat_avant": donnees["etats"].get(adresse, "")})
    plan["dates_resume"] = resume
    plan["introuvables"] = resume["introuvable"]
    return plan


def texte_plan(plan: dict) -> str:
    d = plan["dates_resume"]
    t = [f"Reprise des réponses — plan du {plan['cree_le']} (lecture seule, rien n'est écrit)",
         f"Mails relus : {plan['sources']} ; introuvables : {plan['introuvables']} ; "
         f"\\Seen changé : {plan['seen_changes']} ; commandes IMAP : {plan['commandes'] or 'aucune'}",
         f"D235 dates : {d.get('a_corriger', 0)} à corriger (heure de l'expéditeur → UTC), {d.get('juste', 0)} justes, "
         f"{d.get('incoherente', 0)} incohérentes (laissées), {d.get('sans_date', 0)} sans en-tête Date (laissées)",
         f"D236 actions : {len(plan['actions'])} réponse(s) avec au moins une action"]
    for a in plan["actions"]:
        t.append(f"  - {a['nom'] or '?'} [{a['mode']} {a['type']}] : "
                 + " ; ".join(f"{x['type']} {x['valeur'] or '(site de l’entreprise inconnu)'}" for x in a["actions"]))
    t.append(f"D241 liens mal coupés déjà en base : {len(plan.get('liens_corriges', []))}")
    for c in plan.get("liens_corriges", []):
        t.append(f"  - {c['nom'] or '?'} : {c['avant']} → {c['apres']}")
    t.append(f"D237 adresse non destinée : {plan['autres_examinees']} réponse(s) « autre » ou « redirection » relue(s) par l'IA, "
             f"{len(plan['non_destinees'])} à invalider" + (f", {plan['ia_erreurs']} erreur(s) d'IA" if plan["ia_erreurs"] else ""))
    for n in plan["non_destinees"]:
        avant = {"valide_confirmee": "confirmée à tort, confirmation retirée", "invalide": "déjà invalide"}.get(
            n["etat_avant"], "non confirmée")
        t.append(f"  - réponse {n['id']}, {n['nom'] or '?'} [{n['mode']}] : "
                 + (f"{n['adresse']} ({avant}{', précisée à la main' if n.get('precisee') else ''})" if n["adresse"]
                    else "adresse non déterminée (plusieurs adresses envoyées) : rien, sauf --preciser ID=adresse"))
    return "\n".join(t)


def preparer(args, fabrique=None) -> int:
    base = Path(args.base).expanduser().resolve()
    os.environ["CHASSEUR_ENV_FILE"] = str(Path(args.env).expanduser())
    os.environ["DATABASE_URL"] = f"sqlite:///file:{base}?mode=ro&uri=true"
    sys.path.insert(0, str(RACINE))
    from shared import config
    if "mode=ro" not in str(config.DATABASE_URL):
        raise SystemExit("❌ La base ne serait pas ouverte en lecture seule : arrêt.")
    from shared.compte_envoi import _compte_complet
    mboxes = sorted(glob.glob(str(Path(args.sauvegardes).expanduser() / "boite_alternance_*.mbox")))
    preciser = {}
    for x in args.preciser or []:
        id_, _, adresse = x.partition("=")
        if not (id_.isdigit() and "@" in adresse):
            raise SystemExit(f"❌ --preciser attend ID=adresse, reçu « {x} ».")
        preciser[int(id_)] = adresse
    plan = construire_plan(base, args.utilisateur, _compte_complet(args.utilisateur), mboxes, fabrique,
                           avec_ia=not args.sans_ia, preciser=preciser)
    if plan["seen_changes"]:
        print(f"⚠️  ALERTE : drapeau « lu » changé sur {plan['seen_changes']} mail(s) pendant la lecture.")
    chemin = Path(args.dossier).expanduser() / f"reprise_reponses_{datetime.now():%Y%m%d-%H%M%S}.json"
    ecrire_prive(chemin, json.dumps(plan, ensure_ascii=False, indent=1))
    print(texte_plan(plan))
    print(f"Plan : {chemin}\nEmpreinte : {empreinte(chemin)}")
    return 0


# ─── Écriture ─────────────────────────────────────────────────────────────────
def appliquer_plan(user_id: int, plan: dict) -> dict:
    from database import boite_db
    from database.connexion import SessionLocal
    from database.models import ReponseMail
    bilan = {"dates": 0, "dates_changees_depuis": 0, "actions": 0, "adresses_donnees": 0, "invalidees": 0,
             "confirmations_retirees": 0, "liens_corriges": 0}
    db = SessionLocal()
    try:
        for d in plan["dates"]:
            r = db.get(ReponseMail, d["id"])
            if r is None or r.user_id != user_id or _naif(r.recu_le.isoformat()) != _naif(d["avant"]):
                bilan["dates_changees_depuis"] += 1
                continue
            r.recu_le = datetime.fromisoformat(d["apres"]).replace(tzinfo=timezone.utc)
            bilan["dates"] += 1
        for a in plan["actions"]:
            r = db.get(ReponseMail, a["id"])
            if r is None or r.user_id != user_id or r.actions:
                continue
            r.actions = a["actions"]
            bilan["actions"] += 1
            if r.entreprise_id:
                bilan["adresses_donnees"] += boite_db.noter_adresses_donnees(db, user_id, r.entreprise_id, r.actions)
        for c in plan.get("liens_corriges", []):
            r = db.get(ReponseMail, c["id"])
            acts = [dict(a) for a in (r.actions or [])] if r is not None and r.user_id == user_id else []
            if c["index"] < len(acts) and acts[c["index"]].get("valeur") == c["avant"]:
                acts[c["index"]]["valeur"] = c["apres"]
                r.actions = acts
                bilan["liens_corriges"] += 1
        for n in plan["non_destinees"]:
            r = db.get(ReponseMail, n["id"])
            if r is None or r.user_id != user_id or not n["adresse"]:
                continue
            bilan["confirmations_retirees"] += n["etat_avant"] == "valide_confirmee"
            if boite_db.invalider_adresse(db, user_id, n["adresse"], "", "non_destinee", r.id, r.entreprise_id):
                bilan["invalidees"] += 1
            r.adresse = n["adresse"]
        db.commit()
        return bilan
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def appliquer(args) -> int:
    sys.path.insert(0, str(RACINE))
    from boite.lancement import VERROU_BOITE, chemin_sqlite, sauvegarder_base
    from shared.verrous import CAMPAGNE, Verrou, nom_pipeline, occupes
    chemin = Path(args.plan).expanduser()
    if empreinte(chemin) != args.empreinte:
        raise SystemExit(f"❌ Empreinte du plan différente ({empreinte(chemin)}) : refusé.")
    plan = json.loads(chemin.read_text(encoding="utf-8"))
    if plan.get("utilisateur") != args.utilisateur:
        raise SystemExit("❌ Le plan a été fait pour un autre utilisateur.")
    if plan.get("seen_changes"):
        raise SystemExit("❌ Le plan signale un drapeau « lu » changé : refusé.")
    base = chemin_sqlite()
    if base is not None:
        cx = sqlite3.connect(base)
        try:
            if "actions" not in {r[1] for r in cx.execute("pragma table_info(reponses)")}:
                raise SystemExit("❌ Migration 0022 absente : lance d'abord « venv/bin/alembic upgrade head ».")
        finally:
            cx.close()
    if CAMPAGNE in occupes():
        print("❌ Une campagne tourne : --appliquer refusé (relance après sa fin).", file=sys.stderr)
        return 3
    verrous = []
    try:
        for nom in (VERROU_BOITE.format(args.utilisateur), nom_pipeline("spontanees", args.utilisateur)):
            v = Verrou(nom)
            if not v.prendre():
                print(f"❌ Verrou « {nom} » occupé (relevé ou envoi en cours) : --appliquer refusé.", file=sys.stderr)
                return 3
            verrous.append(v)
        print(f"Plan {chemin} (empreinte {args.empreinte}, fait le {plan['cree_le']})")
        print(f"Sauvegarde : {sauvegarder_base(etiquette='reprise_reponses')}")
        for k, v in appliquer_plan(args.utilisateur, plan).items():
            print(f"  {k} : {v}")
        return 0
    finally:
        for v in verrous:
            v.liberer()


def main(argv=None, fabrique=None) -> int:
    p = argparse.ArgumentParser(description="Reprise des réponses en base : dates, actions, adresses non destinées")
    p.add_argument("--utilisateur", type=int, required=True)
    p.add_argument("--base", help="base (plan, ouverte en lecture seule)")
    p.add_argument("--env", help=".env (plan)")
    p.add_argument("--sauvegardes", default="~/sauvegardes_chasseur", help="dossier des .mbox du nettoyage")
    p.add_argument("--dossier", default="~/mesure_boite", help="où écrire le plan")
    p.add_argument("--sans-ia", action="store_true", help="pas de relecture des réponses « autre » par l'IA")
    p.add_argument("--preciser", action="append", metavar="ID=ADRESSE",
                   help="adresse visée d'une réponse « non destinée » qu'on ne peut pas déduire (répétable)")
    p.add_argument("--appliquer", action="store_true")
    p.add_argument("--plan")
    p.add_argument("--empreinte")
    args = p.parse_args(argv)
    if args.appliquer:
        if not (args.plan and args.empreinte):
            p.error("--appliquer demande --plan et --empreinte")
        return appliquer(args)
    if not (args.base and args.env):
        p.error("le plan demande --base et --env")
    return preparer(args, fabrique)


if __name__ == "__main__":
    raise SystemExit(main())
