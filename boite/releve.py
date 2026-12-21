"""
boite/releve.py
===============
Relevé de la boîte de réception (D229) : lit, rattache, trie et décide,
sans rien écrire en base (database.boite_db.appliquer écrit, appelé par
scripts/boite.py --appliquer).

Déroulé :
  1. dossier de réception (« Tous les messages » de Gmail, \\All, sinon
     INBOX) ouvert par EXAMINE ;
  2. recherche CÔTÉ SERVEUR, depuis la date choisie, des seuls mails qui
     citent un envoi noté (In-Reply-To, References), viennent d'une adresse
     ou d'un domaine contactés, ou d'un expéditeur de bounce ; jamais mes
     propres mails. Les autres ne sont jamais lus ;
  3. drapeaux relevés, puis en-têtes seuls ; rattachement ; le corps n'est
     lu (BODY.PEEK[]) que pour un mail rattaché ou un bounce à lire. Un mail
     non rattaché n'est ni gardé, ni journalisé, ni envoyé à l'IA : il ne
     compte que dans un nombre ;
  4. drapeaux relevés de nouveau : différents → alerte et \\Seen remis
     comme avant ;
  5. dossier \\Sent : ma réponse existe-t-elle déjà (In-Reply-To ou
     References qui cite la réponse) ? → « repondue » ;
  6. IA (réponses humaines rattachées seulement) : catégorie, phrase,
     brouillon ; pour « autre », adresse non destinée aux candidatures (D237) ;
  7. actions à faire (D236) : liens de site carrières et adresses de
     recrutement données, relevés par le code dans les réponses humaines
     et automatiques ; adresse qui a reçu une réponse humaine (confirmée).
"""

import hashlib
from datetime import timedelta

from boite import actions, mail, tri
from boite.imap import ErreurImap, Ecriture, Lecture, chaine, date_imap, ou
from boite.rattachement import AMBIGU, AUCUN, Rattacheur, adresse_repondue, adresse_visee, lien_verifiable
from database import boite_db
from database.dates import maintenant_utc
from shared import config


def _rien(*_a, **_k):
    pass


def _identifiant(msg, uid: int) -> str:
    """Message-ID du mail ; à défaut, une empreinte stable de ses en-têtes."""
    mid = mail.message_id(msg)
    if mid:
        return mid
    brut = "|".join(str(msg.get(h) or "") for h in ("From", "Date", "Subject")) + f"|{uid}"
    return f"<sans-id-{hashlib.sha256(brut.encode()).hexdigest()[:24]}@chasseur>"


def criteres(index: dict, depuis, mon_adresse: str) -> tuple[list[str], list[str]]:
    """(préfixe commun, termes) de la recherche côté serveur."""
    prefixe = ["SINCE", date_imap(depuis)]
    if mon_adresse:      # mes propres mails (envoyés, dans « Tous les messages ») ne sont pas des réponses
        prefixe += ["NOT", "FROM", chaine(mon_adresse)]
    termes = []
    for v in index["envois"]:
        termes.append(f"OR HEADER In-Reply-To {chaine(v['message_id'])} HEADER References {chaine(v['message_id'])}")
    plus_ancien = depuis - timedelta(days=config.BOITE_FENETRE_JOURS)
    expediteurs = set()
    for c in index["candidatures"]:
        if not c.get("envoye_le") or c["envoye_le"] < plus_ancien:
            continue
        for a in c["adresses"]:
            expediteurs.add(a if mail.grand_public(a) else mail.domaine(a))
        for d in c.get("domaines", ()):     # candidatures externes (D269) : domaines de leurs mails
            expediteurs.add(d)
    termes += [f"FROM {chaine(x)}" for x in sorted(x for x in expediteurs if x)]
    termes += [f"FROM {chaine('mailer-daemon')}", f"FROM {chaine('postmaster')}"]
    return prefixe, termes


def relever(user_id: int, *, compte: dict | None = None, fabrique=None, depuis_jours: int | None = None,
            avec_ia: bool = True, journal=None, maintenant=None) -> dict:
    """Relevé complet, sans écriture en base. Retourne
    {"decisions": [...], "compteurs": {...}, "alertes": [...], "commandes": [...]}."""
    from database.profil_db import lire_profil
    from shared.compte_envoi import _compte_complet
    log = journal or _rien
    compte = compte or _compte_complet(user_id)
    maintenant = maintenant or maintenant_utc()
    depuis = maintenant - timedelta(days=depuis_jours or config.BOITE_FENETRE_JOURS)
    index = boite_db.charger_index(user_id)
    rattacheur = Rattacheur(index)
    mon_adresse = (compte.get("adresse") or "").lower()
    compteurs = {"lus": 0, "non_rattaches": 0, "deja_notes": 0, "rattaches": 0, "bounces": 0, "automatiques": 0,
                 "humaines": 0, "a_trier": 0, "repondues": 0}
    alertes, decisions = [], []

    lecture = Lecture(compte, fabrique)
    with lecture:
        speciaux = lecture.dossiers_speciaux()
        dossier = speciaux.get("\\All", "INBOX")
        lecture.examiner(dossier)
        prefixe, termes = criteres(index, depuis, mon_adresse)
        uids = lecture.chercher_par_lots(prefixe, termes)
        avant = lecture.drapeaux(uids)
        compteurs["lus"] = len(uids)
        entetes = lecture.entetes(uids, mail.ENTETES)

        retenus, a_lire_bounce = [], []
        for uid in uids:
            msg = mail.lire(entetes.get(uid, b""))
            if mail.est_essai(msg):          # mail d'essai de l'application (D278) : jamais une réponse
                compteurs["essais"] = compteurs.get("essais", 0) + 1
                continue
            if mail.adresse(msg.get("From")) == mon_adresse:
                compteurs["non_rattaches"] += 1
                continue
            if _identifiant(msg, uid) in index["reponses_connues"]:
                compteurs["deja_notes"] += 1
                continue
            if mail.semble_bounce(msg):
                a_lire_bounce.append(uid)
                continue
            r = rattacheur.rattacher(msg)
            if r["statut"] == AUCUN:
                compteurs["non_rattaches"] += 1   # rien d'autre : ni gardé, ni journalisé
                continue
            retenus.append((uid, r))

        bounces = []
        corps_bounces = lecture.messages(a_lire_bounce)
        for uid in a_lire_bounce:
            msg = mail.lire(corps_bounces.get(uid, b""))
            infos = mail.lire_bounce(msg)
            r = rattacheur.rattacher_bounce(infos, mail.date(msg) or maintenant)
            if r["statut"] == AUCUN:
                compteurs["non_rattaches"] += 1
                continue
            bounces.append((uid, msg, infos, r))
        del corps_bounces

        corps = lecture.messages([uid for uid, _ in retenus])
        apres = lecture.drapeaux(uids)

        # Réponses déjà faites par moi (dossier des envoyés)
        envoyes = speciaux.get("\\Sent")
        repondues = set()
        if envoyes and retenus:
            ids = [_identifiant(mail.lire(corps.get(uid, b"")), uid) for uid, _ in retenus]
            lecture.examiner(envoyes)
            for mid in ids:
                if lecture.chercher("SINCE", date_imap(depuis),
                                    ou([f"HEADER In-Reply-To {chaine(mid)}", f"HEADER References {chaine(mid)}"])):
                    repondues.add(mid)
        elif retenus:
            alertes.append("Dossier des mails envoyés introuvable : « déjà répondu » non vérifié.")
        commandes = list(lecture.commandes)

    # Drapeaux : jamais changés par la lecture ; sinon alerte et remise en l'état
    retires = [u for u in uids if "\\Seen" in avant.get(u, ()) and "\\Seen" not in apres.get(u, avant.get(u, ()))]
    poses = [u for u in uids if "\\Seen" not in avant.get(u, ()) and "\\Seen" in apres.get(u, ())]
    if retires or poses:
        alertes.append(f"ALERTE : drapeau « lu » changé pendant la lecture ({len(poses)} marqué(s) lu(s), "
                       f"{len(retires)} non lu(s)) : remise en l'état d'origine.")
        try:
            with Ecriture(compte, fabrique) as ecriture:
                ecriture.restaurer_vu(dossier, a_retirer=poses, a_remettre=retires)
                commandes += ecriture.commandes
            alertes.append("Drapeaux remis comme avant la lecture.")
        except ErreurImap as e:
            alertes.append(f"Remise en l'état impossible : {e}")

    # ── Décisions ────────────────────────────────────────────────────────────
    invalides = boite_db.adresses_invalides(user_id)
    for uid, msg, infos, r in bounces:
        compteurs["rattaches"] += 1
        compteurs["bounces"] += 1
        c = r["candidature"]
        adresses_c = set(c["adresses"]) if c else set()
        echec = next((e for e in infos["echecs"] if not c or e["adresse"] in adresses_c), None) \
            or (infos["echecs"][0] if infos["echecs"] else {"adresse": "", "code": ""})
        code = echec.get("code", "")
        d = _base(uid, msg, mail.BOUNCE, r, maintenant)
        d.update(adresse=echec["adresse"], code_bounce=code, raison_bounce=mail.raison_du_code(code),
                 invalider=bool(c) and bool(echec["adresse"]) and mail.definitif(code))
        if d["invalider"] and c and set(c["adresses"]) <= (invalides | {echec["adresse"]}):
            d["statut_vise"] = "bounce"
        decisions.append(d)

    profils = {}
    for uid, r in retenus:
        msg = mail.lire(corps.get(uid, b""))
        # Règle D280 : critère vérifiable par le code, jamais l'IA seule ; sinon le mail reste intact
        if lien_verifiable(r, msg, mail.objet(msg), mail.texte(msg)):
            compteurs["non_rattaches"] += 1
            compteurs["sans_lien_verifiable"] = compteurs.get("sans_lien_verifiable", 0) + 1
            continue
        compteurs["rattaches"] += 1
        type_ = mail.AUTOMATIQUE if mail.est_automatique(msg) else mail.HUMAINE
        d = _base(uid, msg, type_, r, maintenant)
        c = r["candidature"]
        d["actions"] = actions.extraire(mail.texte(msg), deja_visees=c["adresses"] if c else (),
                                        mon_adresse=mon_adresse, site=c.get("site", "") if c else "",
                                        html=mail.texte_html(msg))
        if type_ == mail.AUTOMATIQUE:
            compteurs["automatiques"] += 1
            decisions.append(d)
            continue
        compteurs["humaines"] += 1
        d["texte"] = mail.texte(msg)
        if avec_ia:
            t = tri.trier(d["texte"])
            if t["categorie"] == "redirection" and tri.accuse_par_objet(d.get("objet", ""), d["texte"]):
                t = {"categorie": "accuse", "justification": (d.get("objet") or "")[:300], "a_trier": ""}   # D292
            d.update(categorie=t["categorie"], justification=t["justification"])
            if t["a_trier"]:
                d.update(etat="a_trier", raison_a_trier=t["a_trier"])
        else:
            d.update(etat="a_trier", raison_a_trier="tri par l'IA non demandé")
        if d["categorie"] == "accuse":
            d["actions"] = []      # accusé de réception (D270) : ni action à faire, ni brouillon, statut inchangé
        if avec_ia and d["categorie"] in tri.CATEGORIES_NON_DESTINEE and d["etat"] != "a_trier" and c:
            nd = tri.adresse_non_destinee(d["texte"])
            if nd["non_destinee"]:
                # « Adresse non destinée à ça » (D237) : invalidée pour les envois futurs, jamais confirmée
                visee = adresse_visee(d["expediteur"], c["adresses"], mail.texte_complet(msg))
                d.update(non_destinee=nd["phrase"], adresse=visee or "", invalider=bool(visee),
                         raison_invalide="non_destinee")
        if c and d["etat"] != "a_trier" and d["categorie"] in tri.CATEGORIES_CONFIRMANT and not d.get("non_destinee"):
            d["adresse_confirmee"] = adresse_repondue(d["expediteur"], c["adresses"]) or ""
        if d["message_id"] in repondues:
            d["etat"] = "repondue"   # catégorie notée, rien d'autre
        elif d["etat"] == "traitee":
            d["statut_vise"] = boite_db.STATUT_PAR_CATEGORIE.get(d["categorie"])
            if d["categorie"] in tri.CATEGORIES_AVEC_BROUILLON and avec_ia:
                if d["mode"] not in profils:
                    profils[d["mode"]] = lire_profil(user_id, mode=d["mode"])
                b = tri.brouillon(d["texte"], d["categorie"], profils[d["mode"]], d.get("nom", ""))
                d.update(brouillon=b["brouillon"], brouillon_note=b["note"])
        decisions.append(d)

    for d in decisions:
        if d["etat"] == "a_trier":
            compteurs["a_trier"] += 1
        if d["etat"] == "repondue":
            compteurs["repondues"] += 1
        if d.get("statut_vise") and d["etat"] == "traitee":
            choix = boite_db.apercu_statut(user_id, d["entreprise_id"], d["mode"], d["statut_vise"])
            d.update(statut_avant=choix["avant"], statut_apres=choix["apres"], raison_statut=choix["raison"])
        if d["type"] == mail.BOUNCE and d.get("statut_vise") == "bounce" and d["etat"] == "traitee" \
                and "bounce" in (d.get("statut_apres"), d.get("statut_avant")):
            # Prête à renvoyer au secours suivant (D228) : la boîte n'envoie rien, l'envoi s'en chargera
            from spontanees.envoi import secours_apres_bounce
            d["secours_vise"] = secours_apres_bounce(user_id, d["mode"], d["entreprise_id"], d["adresse"])
    log(f"Boîte : {compteurs['lus']} mail(s) correspondant aux critères, {compteurs['rattaches']} rattaché(s), "
        f"{compteurs['non_rattaches']} écarté(s) sans être gardé(s), {compteurs['deja_notes']} déjà noté(s).")
    return {"decisions": decisions, "compteurs": compteurs, "alertes": alertes, "commandes": commandes}


def _base(uid, msg, type_, r, maintenant) -> dict:
    c = r["candidature"]
    ambigu = r["statut"] == AMBIGU
    return {"uid": uid, "message_id": _identifiant(msg, uid), "recu_le": mail.date(msg) or maintenant,
            "expediteur": mail.adresse(msg.get("From")), "objet": mail.objet(msg), "type": type_,
            "categorie": "", "justification": "", "texte": "", "brouillon": "", "brouillon_note": "",
            "etat": "a_trier" if ambigu else "traitee",
            "raison_a_trier": "plusieurs candidatures possibles" if ambigu else "",
            "candidats": r["candidats"] if ambigu else [], "par": r["par"],
            "entreprise_id": c["entreprise_id"] if c else None, "mode": c["mode"] if c else "",
            "nom": c["nom"] if c else "", "envoi_id": r["envoi_id"], "adresse": "", "code_bounce": "",
            "raison_bounce": "", "invalider": False, "statut_vise": None, "actions": [],
            "non_destinee": "", "raison_invalide": "", "adresse_confirmee": "",
            "statut_avant": "", "statut_apres": "", "raison_statut": ""}
