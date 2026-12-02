"""
scripts/archiver_alternance.py
==============================
Archive de la période alternance (D232) : envois d'alternance retrouvés
dans la boîte (27/05 → 09/09/2026) et ce qui leur est arrivé (réponses et
bounces reçus jusqu'au 24/11/2026), enregistrés en mode alternance,
marqués « archive ».

Deux temps :

1. Plan, en lecture seule partout (défaut) :
   - base actuelle ouverte en ?mode=ro ; ancienne base v1 (SIREN et nom des
     entreprises contactées) en ?mode=ro ;
   - boîte : EXAMINE, SEARCH, FETCH de FLAGS et BODY.PEEK seulement (classe
     boite.imap.Lecture) ; drapeaux \\Seen relevés avant et après, aucun
     STORE ; les en-têtes d'abord ; le corps n'est lu que pour une réponse
     humaine rattachée (tri par l'IA locale, vérification D231) ou un bounce
     rattaché (adresse et code), et n'est jamais gardé ;
   - sortie : le plan (JSON, droits 600, sans aucun texte de mail) et la
     liste ligne par ligne (texte, droits 600). Le terminal n'affiche que le
     résumé.

       venv/bin/python scripts/archiver_alternance.py --utilisateur 1 \\
           --base ~/Bureau/workspace/chasseur/data/chasseur_v2.db --env ~/Bureau/workspace/chasseur/.env \\
           --v1 ~/sauvegardes_chasseur/archives_v1/chasseur.db --dossier ~/mesure_boite

2. --appliquer --plan FICHIER : écrit le plan en base en une transaction,
   après sauvegarde, sans relire la boîte. Refusé si une campagne, un
   relevé de la boîte ou un envoi tourne (verrous D213).

Règles d'écriture :
  - entreprise retrouvée par SIREN, puis par adresse : fusion, jamais
    recréée ; sinon créée d'après la v1 (nom, SIREN, SIRET, ville, site),
    sans aucun statut ailleurs qu'en alternance, avec ses seules adresses
    confirmées (les autres dans extra.emails_archive : sans confirmée, le
    scraper la traite comme une nouvelle si un autre mode la retrouve) ;
  - mode alternance seulement : ligne « envoyée, historique » créée si
    absente, ou complétée si elle n'était pas envoyée ; statut de suivi
    jamais changé ; rien sur le stage ni le job ;
  - envois (origine « archive », Message-ID), réponses (état « archive »,
    sans texte, sans objet, sans phrase), adresses contactées en alternance
    complétées ;
  - bounce 5.x.x (hors boîte pleine) : adresse invalide, tous modes ;
    réponse humaine : adresse « valide confirmée », tous modes, préférée par
    le choix du destinataire (D228) et gardée sur l'entreprise (le scraper
    ne la rescrape pas) ; une adresse invalide le reste.
"""

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent

MODE = "alternance"
ORIGINE = "archive"
ETAT_REPONSE = "archive"
NOTE = "archive alternance (retrouvée dans la boîte)"
DEBUT_ENVOIS, FIN_ENVOIS, FIN_REPONSES = date(2026, 5, 27), date(2026, 9, 9), date(2026, 11, 24)

HUMAINE, AUTOMATIQUE, BOUNCE, BOUNCE_DEFINITIF, AUCUNE = "humaine", "automatique", "bounce", "bounce_definitif", "aucune"
PRIORITE = {HUMAINE: 0, BOUNCE_DEFINITIF: 1, BOUNCE: 2, AUTOMATIQUE: 3, AUCUNE: 4}
LIBELLES = {HUMAINE: "réponse humaine", BOUNCE_DEFINITIF: "bounce définitif", BOUNCE: "bounce non définitif",
            AUTOMATIQUE: "réponse automatique", AUCUNE: "aucune réponse"}


def _norm(a: str) -> str:
    return (a or "").strip().lower()


# ─── Correspondances (sans réseau, testées) ───────────────────────────────────
def index_v1(lignes: list[dict]) -> dict[str, dict]:
    """Adresse → entreprise de la v1. Priorité : destinataire d'un mail
    marqué envoyé, puis adresse trouvée d'une entreprise envoyée, puis
    adresse d'une autre entreprise."""
    index, rang = {}, {}
    for e in lignes:
        for r, adresses in ((0, e["destinataires"] if e["envoye"] else []),
                            (1 if e["envoye"] else 2, e["emails"])):
            for a in map(_norm, adresses):
                if a and (a not in rang or r < rang[a]):
                    index[a], rang[a] = e, r
    return index


def entreprise_de_l_envoi(destinataires, v1_par_adresse, courantes_par_siren, courantes_par_adresse) -> dict:
    """Entreprise visée par un envoi : {"cle", "entreprise_id", "fusion"
    (siren | adresse | nouvelle | sans_entreprise), "v1"}."""
    v1s = Counter()
    trouvees = {}
    for a in destinataires:
        e = v1_par_adresse.get(a)
        if e:
            v1s[e["id"]] += 1
            trouvees[e["id"]] = e
    v1 = trouvees[v1s.most_common(1)[0][0]] if v1s else None
    if v1 and v1.get("siren") and v1["siren"] in courantes_par_siren:
        eid = courantes_par_siren[v1["siren"]]
        return {"cle": eid, "entreprise_id": eid, "fusion": "siren", "v1": v1}
    par_adresse = [courantes_par_adresse[a] for a in destinataires if a in courantes_par_adresse]
    if par_adresse:
        eid = Counter(par_adresse).most_common(1)[0][0]
        return {"cle": eid, "entreprise_id": eid, "fusion": "adresse", "v1": v1}
    if v1:
        return {"cle": f"v1:{v1.get('siren') or v1['id']}", "entreprise_id": None, "fusion": "nouvelle", "v1": v1}
    return {"cle": f"dom:{destinataires[0].rpartition('@')[2]}", "entreprise_id": None,
            "fusion": "sans_entreprise", "v1": None}


def resultat(reponses: list[dict]) -> str:
    """Résultat d'un envoi d'après ses réponses rattachées (la plus forte)."""
    if not reponses:
        return AUCUNE
    def nature(r):
        if r["type"] == "bounce":
            return BOUNCE_DEFINITIF if r.get("definitif") else BOUNCE
        return r["type"]
    return min((nature(r) for r in reponses), key=PRIORITE.__getitem__)


def adresse_confirmee(reponse: dict, destinataires: list[str]) -> str | None:
    """Adresse qui a reçu la réponse humaine : l'expéditeur s'il était
    destinataire, sinon le seul destinataire, sinon le seul de son domaine."""
    exp = _norm(reponse["expediteur"])
    if exp in destinataires:
        return exp
    if len(destinataires) == 1:
        return destinataires[0]
    dom = exp.rpartition("@")[2]
    meme = [a for a in destinataires if a.rpartition("@")[2] == dom]
    return meme[0] if len(meme) == 1 else None


# ─── Lecture des bases (lecture seule) ────────────────────────────────────────
def lire_v1(chemin: Path, user_id: int) -> list[dict]:
    cx = sqlite3.connect(f"file:{chemin}?mode=ro", uri=True)
    try:
        out = []
        for id_, nom, siren, ville, cp, site, secteur, emails, envoye, envoye_le, extra in cx.execute(
                "select id, nom_commercial, siren, ville, code_postal, site_web, secteur, emails_trouves, "
                "mail_envoye, mail_envoye_le, extra from entreprises where user_id=?", (user_id,)):
            extra = json.loads(extra or "{}")
            out.append({"id": id_, "nom": nom or extra.get("nom") or "", "siren": (siren or "").strip(),
                        "siret": str(extra.get("siret") or ""), "ville": ville or "", "code_postal": cp or "",
                        "site_web": site or "", "secteur": secteur or "", "envoye": bool(envoye),
                        "envoye_le": envoye_le or "", "emails": json.loads(emails or "[]"),
                        "destinataires": extra.get("mail_destinataires") or []})
        return out
    finally:
        cx.close()


def lire_courante(chemin: Path, user_id: int) -> dict:
    cx = sqlite3.connect(f"file:{chemin}?mode=ro", uri=True)
    try:
        par_siren, par_adresse, noms = {}, {}, {}
        for id_, nom, siren, extra, emails in cx.execute(
                "select id, nom_commercial, siren, extra, emails_trouves from entreprises where user_id=? order by id",
                (user_id,)):
            extra = json.loads(extra or "{}")
            s = (siren or "").strip() or str(extra.get("siret") or "")[:9]
            noms[id_] = nom or ""
            if s:
                par_siren.setdefault(s, id_)
            for a in json.loads(emails or "[]"):
                par_adresse.setdefault(_norm(a), id_)
        modes = {}
        for eid, mode, envoye, dest in cx.execute(
                "select entreprise_id, mode, mail_envoye, mail_destinataires from entreprises_modes where user_id=?",
                (user_id,)):
            modes[(eid, mode)] = bool(envoye)
            for a in json.loads(dest or "[]"):
                par_adresse.setdefault(_norm(a), eid)
        contacts = {_norm(e) for (e,) in cx.execute(
            "select email from emails_contactes where user_id=? and mode=?", (user_id, MODE))}
        etats = {_norm(e): etat for e, etat in cx.execute(
            "select email, etat from etats_adresses where user_id=?", (user_id,))}
        envois = {m for (m,) in cx.execute("select message_id from envois where user_id=?", (user_id,))}
        reponses = {m for (m,) in cx.execute("select message_id from reponses where user_id=?", (user_id,))}
        return {"par_siren": par_siren, "par_adresse": par_adresse, "noms": noms, "modes": modes,
                "contacts": contacts, "etats": etats, "envois": envois, "reponses": reponses}
    finally:
        cx.close()


# ─── Relevé de la boîte (lecture seule) ───────────────────────────────────────
def releve_boite(compte: dict, contacts: set[str], fabrique=None) -> dict:
    """Envois d'alternance de la période : en-têtes du dossier des envoyés seulement."""
    from boite import mail
    from boite.imap import Lecture, date_imap

    jour = timedelta(days=1)
    lecture = Lecture(compte, fabrique)
    drapeaux = {}
    with lecture:
        sp = lecture.dossiers_speciaux()
        # 1. Envois d'alternance : mails envoyés à une adresse contactée en alternance
        lecture.examiner(sp["\\Sent"])
        fen = lecture.chercher("SINCE", date_imap(DEBUT_ENVOIS), "BEFORE", date_imap(FIN_ENVOIS + jour))
        avant_sent = lecture.drapeaux(fen)
        envois, reponses_de_moi, hors = [], 0, 0
        for uid, octets in sorted(lecture.entetes(fen, ("TO", "CC", "DATE", "MESSAGE-ID", "IN-REPLY-TO",
                                                        "REFERENCES")).items()):
            m = mail.lire(octets)
            dest = sorted({a for a in mail.adresses(m, "To") + mail.adresses(m, "Cc")} & contacts)
            if not dest:
                hors += 1
                continue
            if mail.ids_cites(m):
                reponses_de_moi += 1   # ma réponse à un mail reçu : pas une candidature
                continue
            d = mail.date(m)
            envois.append({"message_id": mail.message_id(m) or f"<archive-sent-{uid}@chasseur>",
                           "destinataires": dest, "envoye_le": d.astimezone(timezone.utc).isoformat()})
        drapeaux["\\Sent"] = (avant_sent, lecture.drapeaux(fen))
        envois_compte = {"lus": len(fen), "candidatures": len(envois), "reponses_de_moi": reponses_de_moi,
                         "hors_alternance": hors}
        commandes_sent = list(lecture.commandes)
    return {"envois": envois, "compte_envois": envois_compte, "drapeaux": drapeaux, "commandes": commandes_sent}


def releve_reponses(compte: dict, index: dict, avec_ia: bool = True, fabrique=None) -> dict:
    """Réponses et bounces rattachés aux envois de l'index (même format que
    boite_db.charger_index). Le corps n'est lu que pour les rattachés."""
    from boite import mail, tri
    from boite.imap import Lecture, chaine, date_imap
    from boite.rattachement import AMBIGU, AUCUN, Rattacheur

    moi = _norm(compte.get("adresse"))
    jour = timedelta(days=1)
    rattacheur = Rattacheur(index, fenetre_jours=(FIN_REPONSES - DEBUT_ENVOIS).days + 1)
    compteurs = Counter()
    ambigus, decisions = [], []
    lecture = Lecture(compte, fabrique)
    with lecture:
        sp = lecture.dossiers_speciaux()
        lecture.examiner(sp.get("\\All", "INBOX"))
        fen = lecture.chercher("SINCE", date_imap(DEBUT_ENVOIS), "BEFORE", date_imap(FIN_REPONSES + jour))
        avant = lecture.drapeaux(fen)
        termes = [f"OR HEADER In-Reply-To {chaine(v['message_id'])} HEADER References {chaine(v['message_id'])}"
                  for v in index["envois"]]
        expediteurs = set()
        for c in index["candidatures"]:
            for a in c["adresses"]:
                expediteurs.add(a if mail.grand_public(a) else mail.domaine(a))
        termes += [f"FROM {chaine(x)}" for x in sorted(x for x in expediteurs if x)]
        termes += [f"FROM {chaine('mailer-daemon')}", f"FROM {chaine('postmaster')}"]
        prefixe = ["SINCE", date_imap(DEBUT_ENVOIS), "BEFORE", date_imap(FIN_REPONSES + jour)]
        if moi:
            prefixe += ["NOT", "FROM", chaine(moi)]
        uids = lecture.chercher_par_lots(prefixe, termes)
        compteurs["lus"] = len(uids)
        entetes = lecture.entetes(uids, mail.ENTETES)
        a_lire, retenus = [], []
        for uid in uids:
            m = mail.lire(entetes.get(uid, b""))
            if mail.adresse(m.get("From")) == moi:
                compteurs["non_rattaches"] += 1
                continue
            if mail.semble_bounce(m):
                # Rattaché d'après les en-têtes seuls (original cité, adresse en échec) ; corps lu ensuite
                r = rattacheur.par_ids(mail.ids_cites(m))
                if r["statut"] == AUCUN:
                    for adr in mail.adresses(m, "X-Failed-Recipients"):
                        r = rattacheur.par_adresse(adr, mail.date(m), domaine_permis=False)
                        if r["statut"] != AUCUN:
                            break
                genre = "bounce"
            else:
                r = rattacheur.rattacher(m)
                genre = mail.AUTOMATIQUE if mail.est_automatique(m) else mail.HUMAINE
            if r["statut"] == AUCUN:
                compteurs["non_rattaches" if genre != "bounce" else "bounces_non_rattaches"] += 1
                continue
            if r["statut"] == AMBIGU:
                compteurs["ambigus"] += 1
                ambigus.append({"recu_le": mail.date(m).isoformat() if mail.date(m) else "", "type": genre,
                                "expediteur": mail.adresse(m.get("From")),
                                "candidats": [c["entreprise_id"] for c in r["candidats"]]})
                continue
            retenus.append((uid, genre, r))
            if genre != mail.AUTOMATIQUE:
                a_lire.append(uid)
        corps = lecture.messages(a_lire)
        apres = lecture.drapeaux(fen)
        commandes = list(lecture.commandes)

    for uid, genre, r in retenus:
        m = mail.lire(corps.get(uid) or entetes.get(uid, b""))
        c = r["candidature"]
        d = {"message_id": mail.message_id(m) or f"<archive-recu-{uid}@chasseur>", "cle": c["entreprise_id"],
             "envoi": r["envoi_id"], "recu_le": (mail.date(m) or datetime.now(timezone.utc)).isoformat(),
             "expediteur": mail.adresse(m.get("From")), "type": genre, "par": r["par"], "categorie": "",
             "verifiee": False, "raison": "", "adresse": "", "code": "", "raison_bounce": "", "definitif": False}
        if genre == "bounce":
            infos = mail.lire_bounce(m)
            echec = next((e for e in infos["echecs"] if e["adresse"] in c["adresses"]), None) \
                or (infos["echecs"][0] if infos["echecs"] else {"adresse": "", "code": ""})
            d.update(adresse=echec["adresse"], code=echec.get("code", ""),
                     raison_bounce=mail.raison_du_code(echec.get("code", "")),
                     definitif=bool(echec["adresse"]) and mail.definitif(echec.get("code", "")))
            if not d["envoi"]:
                ids = [i for i in infos["ids_origine"] if i in rattacheur.envois]
                d["envoi"] = ids[0] if ids else None
        elif genre == mail.HUMAINE:
            texte = mail.texte(m)
            if avec_ia:
                t = tri.trier(texte)
                d.update(categorie=t["categorie"], verifiee=not t["a_trier"], raison=t["a_trier"])
            else:
                d.update(raison="tri par l'IA non demandé")
            del texte
        decisions.append(d)
        compteurs[genre] += 1
    del corps
    return {"reponses": decisions, "ambigus": ambigus, "compteurs": dict(compteurs),
            "drapeaux": {"\\All": (avant, apres)}, "commandes": commandes}


# ─── Plan ─────────────────────────────────────────────────────────────────────
def construire_plan(envois: list[dict], v1: list[dict], courante: dict) -> dict:
    """Envois → entreprises (fusion ou création) et index de rattachement."""
    v1_index = index_v1(v1)
    entreprises, lignes = {}, []
    for v in sorted(envois, key=lambda x: x["envoye_le"]):
        if v["message_id"] in courante["envois"]:
            continue   # déjà noté
        cible = entreprise_de_l_envoi(v["destinataires"], v1_index, courante["par_siren"], courante["par_adresse"])
        cle = str(cible["cle"])
        e = entreprises.setdefault(cle, {
            "cle": cle, "entreprise_id": cible["entreprise_id"], "fusion": cible["fusion"],
            "nom": (courante["noms"].get(cible["entreprise_id"]) if cible["entreprise_id"] else "")
                   or (cible["v1"] or {}).get("nom") or cle.split(":", 1)[-1],
            "v1": {k: (cible["v1"] or {}).get(k, "") for k in ("siren", "siret", "ville", "code_postal", "site_web",
                                                              "secteur")},
            "emails_v1": sorted({_norm(a) for a in (cible["v1"] or {}).get("emails", [])}),
            "adresses": [], "premier_envoi": v["envoye_le"], "dernier_envoi": v["envoye_le"],
            "alternance_deja_envoyee": bool(cible["entreprise_id"]
                                            and courante["modes"].get((cible["entreprise_id"], MODE))),
            "alternance_existante": bool(cible["entreprise_id"]
                                         and (cible["entreprise_id"], MODE) in courante["modes"])})
        e["adresses"] = sorted(set(e["adresses"]) | set(v["destinataires"]))
        e["dernier_envoi"] = max(e["dernier_envoi"], v["envoye_le"])
        lignes.append({**v, "cle": cle})
    index = {
        "envois": [{"id": v["message_id"], "entreprise_id": v["cle"], "mode": MODE, "message_id": v["message_id"],
                    "destinataires": v["destinataires"], "envoye_le": datetime.fromisoformat(v["envoye_le"])}
                   for v in lignes],
        "candidatures": [{"entreprise_id": e["cle"], "mode": MODE, "nom": e["nom"][:80], "adresses": e["adresses"],
                          "envoye_le": datetime.fromisoformat(e["premier_envoi"]), "statut": "envoye",
                          "historique": True} for e in entreprises.values()],
        "reponses_connues": set()}
    return {"entreprises": entreprises, "envois": lignes, "index": index}


def completer_plan(plan: dict, reponses: list[dict], courante: dict) -> dict:
    """Résultat par envoi, adresses invalidées et confirmées, contacts."""
    par_envoi = defaultdict(list)
    envois_par_cle = defaultdict(list)
    for v in plan["envois"]:
        envois_par_cle[v["cle"]].append(v)
    nouvelles = [r for r in reponses if r["message_id"] not in courante["reponses"]]
    for r in nouvelles:
        if not r["envoi"]:   # rattachée par adresse ou domaine : l'envoi de cette entreprise le plus proche avant
            avant = [v for v in envois_par_cle[r["cle"]] if v["envoye_le"] <= r["recu_le"]] or envois_par_cle[r["cle"]]
            r["envoi"] = max(avant, key=lambda v: v["envoye_le"])["message_id"] if avant else None
        par_envoi[r["envoi"]].append(r)
    invalider, confirmer = {}, {}
    visees = {a for v in plan["envois"] for a in v["destinataires"]}
    for r in nouvelles:
        r["hors_destinataires"] = r["type"] == "bounce" and bool(r["adresse"]) and r["adresse"] not in visees
        # Seule une adresse réellement visée est invalidée (un renvoi chez l'entreprise : noté seulement)
        if r["type"] == "bounce" and r["definitif"] and r["adresse"] and not r["hors_destinataires"]:
            invalider.setdefault(r["adresse"], {"adresse": r["adresse"], "code": r["code"],
                                                "raison": r["raison_bounce"], "reponse": r["message_id"],
                                                "cle": r["cle"]})
    for r in nouvelles:
        if r["type"] == HUMAINE:
            v = next((x for x in plan["envois"] if x["message_id"] == r["envoi"]), None)
            a = adresse_confirmee(r, v["destinataires"] if v else [])
            r["confirmee"] = a or ""
            if a and a not in invalider and courante["etats"].get(a) != "invalide":
                confirmer.setdefault(a, {"adresse": a, "reponse": r["message_id"], "cle": r["cle"],
                                         "categorie": r["categorie"]})
    for v in plan["envois"]:
        v["resultat"] = resultat(par_envoi.get(v["message_id"], []))
        v["reponses"] = [r["message_id"] for r in par_envoi.get(v["message_id"], [])]
    contacts = {}
    for v in plan["envois"]:
        for a in v["destinataires"]:
            if a not in courante["contacts"]:
                contacts.setdefault(a, v["envoye_le"])
    plan.update(reponses=nouvelles, invalider=list(invalider.values()), confirmer=list(confirmer.values()),
                contacts_nouveaux=[{"adresse": a, "contacte_le": d} for a, d in sorted(contacts.items())],
                deja_invalides=sorted(a for a in invalider if courante["etats"].get(a) == "invalide"))
    return plan


def resume(plan: dict) -> dict:
    ent = plan["entreprises"].values()
    return {
        "envois": len(plan["envois"]),
        "entreprises": len(plan["entreprises"]),
        "fusionnees_siren": sum(e["fusion"] == "siren" for e in ent),
        "fusionnees_adresse": sum(e["fusion"] == "adresse" for e in ent),
        "nouvelles": sum(e["fusion"] == "nouvelle" for e in ent),
        "sans_entreprise_v1": sum(e["fusion"] == "sans_entreprise" for e in ent),
        "lignes_alternance_creees": sum(not e["alternance_existante"] for e in ent),
        "lignes_alternance_completees": sum(e["alternance_existante"] and not e["alternance_deja_envoyee"] for e in ent),
        "lignes_alternance_intactes": sum(e["alternance_deja_envoyee"] for e in ent),
        "resultats": dict(Counter(v["resultat"] for v in plan["envois"])),
        "reponses": len(plan["reponses"]),
        "reponses_par_type": dict(Counter(r["type"] for r in plan["reponses"])),
        "categories": dict(Counter((r["categorie"] or "?") + ("" if r["verifiee"] else " (non vérifiée)")
                                   for r in plan["reponses"] if r["type"] == HUMAINE)),
        "adresses_invalidees": len(plan["invalider"]) - len(plan["deja_invalides"]),
        "adresses_deja_invalides": len(plan["deja_invalides"]),
        "adresses_confirmees": len(plan["confirmer"]),
        "reponses_humaines_sans_adresse_determinee": sum(r["type"] == HUMAINE and not r.get("confirmee")
                                                         for r in plan["reponses"]),
        "bounces_hors_destinataires_notes_seulement": sum(bool(r.get("hors_destinataires")) for r in plan["reponses"]),
        "confirmees_categorie_autre": sum(c["categorie"] == "autre" for c in plan["confirmer"]),
        "contacts_nouveaux": len(plan["contacts_nouveaux"]),
        "ambigus": len(plan.get("ambigus", [])),
    }


def ecrire_liste(plan: dict, chemin: Path):
    ent = plan["entreprises"]
    rep = {r["message_id"]: r for r in plan["reponses"]}
    inval = {i["adresse"] for i in plan["invalider"]}
    conf = {c["adresse"] for c in plan["confirmer"]}
    t = [f"Archive alternance — plan du {plan['cree_le']} (lecture seule, rien n'est écrit)", ""]
    t += [f"{k} : {v}" for k, v in plan["resume"].items()] + [""]
    t.append("=== Envois (date | entreprise | SIREN | fusion | adresses | résultat | détail) ===")
    for v in plan["envois"]:
        e = ent[v["cle"]]
        fusion = {"siren": f"fusion par SIREN (id {e['entreprise_id']})",
                  "adresse": f"fusion par adresse (id {e['entreprise_id']})",
                  "nouvelle": "nouvelle entreprise (v1)", "sans_entreprise": "nouvelle, absente de la v1"}[e["fusion"]]
        details = []
        for mid in v["reponses"]:
            r = rep[mid]
            if r["type"] == "bounce":
                details.append(f"bounce {r['adresse']} {r['code'] or 'sans code'}"
                               + (" → invalidée" if r["adresse"] in inval else
                                  " (adresse jamais visée : notée seulement)" if r.get("hors_destinataires") else
                                  " (non définitif : noté seulement)" if not r["definitif"] else ""))
            elif r["type"] == HUMAINE:
                details.append(f"humaine {r['recu_le'][:10]} de {r['expediteur']} : {r['categorie'] or '?'}"
                               + ("" if r["verifiee"] else f" (non vérifiée : {r['raison']})")
                               + ("" if r.get("confirmee") else " ; adresse non déterminée (plusieurs destinataires)"))
            else:
                details.append(f"automatique {r['recu_le'][:10]}")
        adresses = ", ".join(a + (" [confirmée]" if a in conf else "") + (" [invalidée]" if a in inval else "")
                             for a in v["destinataires"])
        t.append(f"{v['envoye_le'][:10]} | {e['nom']} | {e['v1']['siren'] or '-'} | {fusion} | {adresses} | "
                 f"{LIBELLES[v['resultat']]} | {' ; '.join(details) or '-'}")
    t += ["", "=== Adresses invalidées (bounce 5.x.x, tous modes) ==="]
    t += [f"{i['adresse']} | {i['code']} {i['raison']}" + (" | déjà invalide" if i["adresse"] in plan["deja_invalides"] else "")
          for i in plan["invalider"]] or ["(aucune)"]
    t += ["", "=== Adresses confirmées (réponse humaine, tous modes) ==="]
    t += [f"{c['adresse']} | {ent[c['cle']]['nom']} | catégorie {c['categorie'] or '?'}" for c in plan["confirmer"]] or ["(aucune)"]
    t += ["", "=== Entreprises nouvelles ==="]
    t += [f"{e['nom']} | SIREN {e['v1']['siren'] or '-'} | {', '.join(e['adresses'])}"
          for e in ent.values() if e["fusion"] in ("nouvelle", "sans_entreprise")] or ["(aucune)"]
    t += ["", "=== Réponses rattachées à plusieurs entreprises (non enregistrées) ==="]
    t += [f"{a['recu_le'][:10]} | {a['type']} | {a['expediteur']} | {', '.join(ent.get(str(c), {}).get('nom', str(c)) for c in a['candidats'])}"
          for a in plan.get("ambigus", [])] or ["(aucune)"]
    _ecrire_prive(chemin, "\n".join(t) + "\n")


def _ecrire_prive(chemin: Path, texte: str):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.chmod(chemin, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(texte)


def _drapeaux_changes(paires: dict) -> dict:
    out = {}
    for nom, (avant, apres) in paires.items():
        out[nom] = {"mails": len(avant), "changes": sum(("\\Seen" in avant[u]) != ("\\Seen" in apres.get(u, avant[u]))
                                                       for u in avant)}
    return out


def preparer(args) -> int:
    base = Path(args.base).expanduser().resolve()
    os.environ["CHASSEUR_ENV_FILE"] = str(Path(args.env).expanduser())
    os.environ["DATABASE_URL"] = f"sqlite:///file:{base}?mode=ro&uri=true"
    sys.path.insert(0, str(RACINE))
    from shared import config
    from shared.compte_envoi import _compte_complet
    if "mode=ro" not in str(config.DATABASE_URL):
        raise SystemExit("❌ La base ne serait pas ouverte en lecture seule : arrêt.")

    courante = lire_courante(base, args.utilisateur)
    v1 = lire_v1(Path(args.v1).expanduser(), args.v1_utilisateur)
    compte = _compte_complet(args.utilisateur)
    sent = releve_boite(compte, courante["contacts"])
    plan = construire_plan(sent["envois"], v1, courante)
    recus = releve_reponses(compte, plan.pop("index"), avec_ia=not args.sans_ia)
    plan = completer_plan(plan, recus["reponses"], courante)
    drapeaux = _drapeaux_changes({**sent["drapeaux"], **recus["drapeaux"]})
    plan.update(ambigus=recus["ambigus"], cree_le=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                utilisateur=args.utilisateur, compteurs_envois=sent["compte_envois"], compteurs_recus=recus["compteurs"],
                drapeaux=drapeaux, commandes_imap=sorted(set(sent["commandes"] + recus["commandes"])))
    plan["resume"] = resume(plan)
    dossier = Path(args.dossier).expanduser()
    chemin_plan, chemin_liste = dossier / "archive_alternance_plan.json", dossier / "archive_alternance_liste.txt"
    _ecrire_prive(chemin_plan, json.dumps(plan, ensure_ascii=False, indent=1, default=str))
    ecrire_liste(plan, chemin_liste)

    print(f"Boîte, envoyés : {sent['compte_envois']}")
    print(f"Boîte, reçus : {recus['compteurs']}")
    for k, v in plan["resume"].items():
        print(f"  {k} : {v}")
    for nom, d in drapeaux.items():
        print(f"Drapeaux {nom} : \\Seen changé sur {d['changes']} / {d['mails']}")
    print(f"Commandes IMAP envoyées : {plan['commandes_imap']}")
    print(f"Plan : {chemin_plan}\nListe : {chemin_liste}")
    print(f"Empreinte du plan : {empreinte(chemin_plan)}")
    if any(d["changes"] for d in drapeaux.values()):
        print("❌ ALERTE : drapeau « lu » changé pendant la lecture ; aucune remise en l'état faite par ce script.")
        return 2
    return 0


def recalculer(args) -> int:
    """Refait le plan d'après le précédent (envois et réponses déjà relevés)
    et l'état actuel de la base (lecture seule), sans relire la boîte."""
    base = Path(args.base).expanduser().resolve()
    chemin_plan = Path(args.recalculer).expanduser()
    ancien = json.loads(chemin_plan.read_text(encoding="utf-8"))
    courante = lire_courante(base, args.utilisateur)
    v1 = lire_v1(Path(args.v1).expanduser(), args.v1_utilisateur)
    envois = [{k: v[k] for k in ("message_id", "destinataires", "envoye_le")} for v in ancien["envois"]]
    plan = construire_plan(envois, v1, courante)
    plan.pop("index")
    anciennes_cles = {v["message_id"]: v["cle"] for v in ancien["envois"]}
    nouvelles_cles = {v["message_id"]: v["cle"] for v in plan["envois"]}
    reponses = []
    for r in ancien["reponses"]:
        r = {k: v for k, v in r.items() if k not in ("hors_destinataires", "confirmee")}
        mid = r["envoi"] or next((m for m, c in anciennes_cles.items() if c == r["cle"]), None)
        r["cle"] = nouvelles_cles.get(mid, r["cle"])
        reponses.append(r)
    plan = completer_plan(plan, reponses, courante)
    for cle in ("ambigus", "utilisateur", "compteurs_envois", "compteurs_recus", "drapeaux", "commandes_imap"):
        plan[cle] = ancien[cle]
    plan["cree_le"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    plan["recalcule_depuis"] = ancien["cree_le"]
    plan["resume"] = resume(plan)
    _ecrire_prive(chemin_plan, json.dumps(plan, ensure_ascii=False, indent=1, default=str))
    chemin_liste = chemin_plan.with_name("archive_alternance_liste.txt")
    ecrire_liste(plan, chemin_liste)
    for k, v in plan["resume"].items():
        print(f"  {k} : {v}")
    print(f"Plan : {chemin_plan}\nListe : {chemin_liste}\nEmpreinte du plan : {empreinte(chemin_plan)}")
    return 0


def empreinte(chemin: Path) -> str:
    return hashlib.sha256(Path(chemin).read_bytes()).hexdigest()[:16]


# ─── Écriture ─────────────────────────────────────────────────────────────────
def appliquer_plan(user_id: int, plan: dict) -> dict:
    """Écrit le plan en UNE transaction. Retourne le bilan."""
    from database.boite_db import INVALIDE, VALIDE_CONFIRMEE
    from database.connexion import SessionLocal
    from database.dates import vers_utc
    from database.entreprises_db import _index_entreprises
    from database.models import EmailContacte, Entreprise, EntrepriseMode, Envoi, EtatAdresse, ReponseMail
    from shared.validation_emails import CONFIRMEE

    bilan = Counter()
    db = SessionLocal()
    try:
        _, par_siren, _ = _index_entreprises(db, user_id)
        ids = {}
        confirmees_par_cle = defaultdict(set)
        for c in plan["confirmer"]:
            confirmees_par_cle[c["cle"]].add(c["adresse"])
        invalides = {i["adresse"] for i in plan["invalider"]}
        for cle, p in plan["entreprises"].items():
            e = db.get(Entreprise, p["entreprise_id"]) if p["entreprise_id"] else None
            if p["entreprise_id"] and (e is None or e.user_id != user_id):
                raise SystemExit(f"❌ Entreprise {p['entreprise_id']} ({p['nom']}) disparue depuis le plan : "
                                 "rien n'est écrit, refais le plan.")
            if e is None and p["v1"]["siren"] and p["v1"]["siren"] in par_siren:
                e = par_siren[p["v1"]["siren"]]   # apparue depuis le plan : fusion, jamais recréée
                bilan["fusionnees_depuis_le_plan"] += 1
            confirmees = confirmees_par_cle.get(cle, set())
            if e is None:
                autres = [a for a in dict.fromkeys(p["adresses"] + p["emails_v1"]) if a not in invalides]
                # Adresses : les seules confirmées (réutilisées sans rescraper) ; les autres
                # adresses de l'archive sont notées à part, et sans confirmée l'entreprise
                # reste à scraper si un autre mode la retrouve
                e = Entreprise(user_id=user_id, nom_commercial=p["nom"], siren=p["v1"]["siren"],
                               ville=p["v1"]["ville"], code_postal=p["v1"]["code_postal"],
                               site_web=p["v1"]["site_web"], secteur=p["v1"]["secteur"], sources=[],
                               emails_trouves=sorted(confirmees), telephones=[], traite=bool(confirmees),
                               extra={"siret": p["v1"]["siret"], "nom": p["nom"], "archive_alternance": True,
                                      "emails_archive": [a for a in autres if a not in confirmees],
                                      "validation_emails": {a: CONFIRMEE for a in confirmees}})
                db.add(e)
                db.flush()
                bilan["entreprises_creees"] += 1
            else:
                extra = dict(e.extra or {})
                trouves = list(e.emails_trouves or [])
                validation = dict(extra.get("validation_emails") or {})
                douteux = list(extra.get("emails_douteux") or []) if extra.get("emails_douteux") is not None else None
                for a in sorted(confirmees):
                    if a not in trouves:
                        trouves.append(a)
                    validation[a] = CONFIRMEE
                    if douteux is not None and a in douteux:
                        douteux.remove(a)
                if confirmees:
                    extra["validation_emails"] = validation
                    if douteux is not None:
                        extra["emails_douteux"] = douteux
                    e.emails_trouves, e.extra = trouves, extra
                bilan["entreprises_fusionnees"] += 1
            ids[cle] = e.id
            m = db.query(EntrepriseMode).filter_by(entreprise_id=e.id, mode=MODE).first()
            premier, dernier = datetime.fromisoformat(p["premier_envoi"]), datetime.fromisoformat(p["dernier_envoi"])
            if m is None:
                db.add(EntrepriseMode(entreprise_id=e.id, user_id=user_id, mode=MODE, selectionnee_le=premier,
                                      mail_envoye=True, mail_envoye_le=dernier, statut_suivi="envoye",
                                      mail_destinataires=p["adresses"], mail_note=NOTE, historique=True))
                bilan["lignes_alternance_creees"] += 1
            elif not m.mail_envoye:
                m.mail_envoye, m.mail_envoye_le, m.historique = True, dernier, True
                m.mail_destinataires, m.mail_note = p["adresses"], NOTE   # statut de suivi inchangé
                bilan["lignes_alternance_completees"] += 1
            else:
                bilan["lignes_alternance_intactes"] += 1
        contacts = {c for (c,) in db.query(EmailContacte.email).filter_by(user_id=user_id, mode=MODE)}
        for c in plan["contacts_nouveaux"]:
            if c["adresse"] not in contacts:
                db.add(EmailContacte(user_id=user_id, mode=MODE, email=c["adresse"],
                                     contacte_le=datetime.fromisoformat(c["contacte_le"])))
                bilan["contacts_ajoutes"] += 1
        envoi_ids = {}
        for v in plan["envois"]:
            existant = db.query(Envoi).filter_by(user_id=user_id, message_id=v["message_id"]).first()
            if existant is None:
                existant = Envoi(user_id=user_id, entreprise_id=ids[v["cle"]], mode=MODE, message_id=v["message_id"],
                                 destinataires=v["destinataires"], envoye_le=datetime.fromisoformat(v["envoye_le"]),
                                 origine=ORIGINE)
                db.add(existant)
                db.flush()
                bilan["envois"] += 1
            envoi_ids[v["message_id"]] = existant.id
        reponse_ids = {}
        for r in plan["reponses"]:
            if db.query(ReponseMail.id).filter_by(user_id=user_id, message_id=r["message_id"]).first():
                bilan["reponses_deja_notees"] += 1
                continue
            x = ReponseMail(user_id=user_id, message_id=r["message_id"], envoi_id=envoi_ids.get(r["envoi"]),
                            entreprise_id=ids[r["cle"]], mode=MODE, recu_le=vers_utc(r["recu_le"]),   # D235
                            expediteur=r["expediteur"], objet="", type=r["type"], categorie=r["categorie"],
                            justification="", texte="", brouillon="", brouillon_note="", etat=ETAT_REPONSE,
                            raison_a_trier=r["raison"], candidats=[], adresse=r["adresse"], code_bounce=r["code"],
                            raison_bounce=r["raison_bounce"], statut_avant="", statut_apres="")
            db.add(x)
            db.flush()
            reponse_ids[r["message_id"]] = x.id
            bilan["reponses"] += 1
        for i in plan["invalider"]:
            etat = db.query(EtatAdresse).filter_by(user_id=user_id, email=i["adresse"]).first()
            if etat is None:
                db.add(EtatAdresse(user_id=user_id, email=i["adresse"], etat=INVALIDE, code=i["code"],
                                   raison=i["raison"], reponse_id=reponse_ids.get(i["reponse"])))
                bilan["adresses_invalidees"] += 1
            elif etat.etat != INVALIDE:   # une adresse morte l'est partout, même confirmée avant
                etat.etat, etat.code, etat.raison = INVALIDE, i["code"], i["raison"]
                etat.reponse_id = reponse_ids.get(i["reponse"])
                bilan["adresses_invalidees"] += 1
        for c in plan["confirmer"]:
            etat = db.query(EtatAdresse).filter_by(user_id=user_id, email=c["adresse"]).first()
            if etat is None:
                db.add(EtatAdresse(user_id=user_id, email=c["adresse"], etat=VALIDE_CONFIRMEE,
                                   reponse_id=reponse_ids.get(c["reponse"])))
                bilan["adresses_confirmees"] += 1
            else:
                bilan["confirmations_ignorees_etat_existant"] += 1
        db.commit()
        return dict(bilan)
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def appliquer(args) -> int:
    sys.path.insert(0, str(RACINE))
    from scripts.boite import VERROU_BOITE, sauvegarder_base
    from shared.verrous import CAMPAGNE, Verrou, nom_pipeline, occupes
    chemin = Path(args.plan).expanduser()
    plan = json.loads(chemin.read_text(encoding="utf-8"))
    if plan.get("utilisateur") != args.utilisateur:
        raise SystemExit("❌ Le plan a été fait pour un autre utilisateur.")
    if any(d["changes"] for d in plan["drapeaux"].values()):
        raise SystemExit("❌ Le plan signale un drapeau « lu » changé : refusé.")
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
        print(f"Plan {chemin} (empreinte {empreinte(chemin)}, fait le {plan['cree_le']})")
        print(f"Sauvegarde : {sauvegarder_base()}")
        bilan = appliquer_plan(args.utilisateur, plan)
        for k, v in sorted(bilan.items()):
            print(f"  {k} : {v}")
        return 0
    finally:
        for v in verrous:
            v.liberer()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Archive de la période alternance (lecture seule par défaut)")
    p.add_argument("--utilisateur", type=int, required=True)
    p.add_argument("--base", help="base actuelle (plan)")
    p.add_argument("--env", help=".env (plan)")
    p.add_argument("--v1", default="~/sauvegardes_chasseur/archives_v1/chasseur.db")
    p.add_argument("--v1-utilisateur", type=int, default=1)
    p.add_argument("--dossier", default="~/mesure_boite")
    p.add_argument("--sans-ia", action="store_true")
    p.add_argument("--appliquer", action="store_true", help="écrire le plan en base (après sauvegarde)")
    p.add_argument("--plan", help="avec --appliquer : le plan à écrire")
    p.add_argument("--recalculer", metavar="PLAN", help="refaire le plan sans relire la boîte (base en lecture seule)")
    args = p.parse_args(argv)
    if args.recalculer:
        if not args.base:
            p.error("--recalculer demande --base")
        return recalculer(args)
    if args.appliquer:
        if not args.plan:
            p.error("--appliquer demande --plan")
        return appliquer(args)
    if not (args.base and args.env):
        p.error("le plan demande --base et --env")
    return preparer(args)


if __name__ == "__main__":
    raise SystemExit(main())
