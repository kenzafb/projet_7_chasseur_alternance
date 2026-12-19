"""
database/boite_db.py
====================
Boîte de réception en base (D229) : envois et leur Message-ID, index de
rattachement, réponses rattachées, historique des statuts et état des
adresses.

Règles de statut (D229) :
  - une réponse ne change qu'une candidature spontanée (entreprise, mode) ;
  - la boîte ne change un statut que s'il vaut envoye, a_relancer ou
    relancee (étapes du suivi), ou a_repondre posé par la boîte elle-même ;
    tout autre statut (posé à la main, entretien, refus, acceptee...) est
    protégé : la réponse passe « à trier à la main » ;
  - un statut ne recule jamais : depuis a_repondre, seulement entretien ou
    refus ;
  - chaque changement est écrit dans historique_statuts, et s'annule.
"""

from spontanees.noms_entreprise import nom_montre
from datetime import datetime

from database.connexion import SessionLocal
from database.dates import depuis_base, fuseau_affichage, maintenant_utc, vers_utc
from database.dedup_db import normaliser_email
from boite import a_faire
from database.models import (Entreprise, EntrepriseMode, Envoi, EtatAdresse, HistoriqueStatut,
                             ReponseMail)

STATUTS_LIBRES = ("envoye", "a_relancer", "relancee")   # étapes du suivi : la boîte peut les faire avancer
STATUT_PAR_CATEGORIE = {"positive": "entretien", "refus": "refus",
                        "demande_infos": "a_repondre", "redirection": "a_repondre"}
SUITES_DE_A_REPONDRE = ("entretien", "refus")
INVALIDE, VALIDE_CONFIRMEE = "invalide", "valide_confirmee"


# ─── Envois ───────────────────────────────────────────────────────────────────
# Mail coupé pendant sa remise : il a pu partir (D279). Son Message-ID est
# noté sous cette origine jusqu'à ce que le contrôle dans « Envoyés » ou un
# clic tranche : origine changée (parti) ou ligne supprimée (remis en file).
ORIGINE_INCERTAIN = "incertain"


def entreprises_incertaines(user_id: int, mode: str) -> set[int]:
    """Entreprises dont un mail a pu partir, pas encore tranché : hors de la file."""
    with SessionLocal() as db:
        return {i for (i,) in db.query(Envoi.entreprise_id).filter_by(user_id=user_id, mode=mode,
                                                                       origine=ORIGINE_INCERTAIN)}


def envois_incertains(user_id: int, mode: str | None = None) -> list[dict]:
    """[{message_id, entreprise_id, mode, destinataires, le, nom}] des mails qui ont pu partir."""
    with SessionLocal() as db:
        q = (db.query(Envoi, Entreprise).join(Entreprise, Entreprise.id == Envoi.entreprise_id)
               .filter(Envoi.user_id == user_id, Envoi.origine == ORIGINE_INCERTAIN))
        if mode:
            q = q.filter(Envoi.mode == mode)
        return [{"message_id": v.message_id, "entreprise_id": v.entreprise_id, "mode": v.mode,
                 "destinataires": list(v.destinataires or []), "le": depuis_base(v.envoye_le),
                 "nom": (nom_montre(e) or "?")[:50]} for v, e in q.order_by(Envoi.envoye_le)]


def changer_origine_envoi(user_id: int, message_id: str, origine: str) -> bool:
    with SessionLocal() as db:
        n = (db.query(Envoi).filter_by(user_id=user_id, message_id=message_id, origine=ORIGINE_INCERTAIN)
               .update({"origine": origine}))
        db.commit()
        return bool(n)


def supprimer_envoi_incertain(user_id: int, message_id: str) -> bool:
    with SessionLocal() as db:
        n = db.query(Envoi).filter_by(user_id=user_id, message_id=message_id, origine=ORIGINE_INCERTAIN).delete()
        db.commit()
        return bool(n)


def enregistrer_envoi(user_id: int, entreprise_id: int, mode: str, message_id: str, destinataires,
                      instant: datetime | None = None, origine: str = "application", db=None) -> bool:
    """Note un mail de candidature envoyé et son Message-ID. False si ce
    Message-ID est déjà noté (rien n'est modifié)."""
    if not message_id:
        return False
    propre = db is None
    db = db or SessionLocal()
    try:
        if db.query(Envoi.id).filter_by(user_id=user_id, message_id=message_id).first():
            return False
        db.add(Envoi(user_id=user_id, entreprise_id=entreprise_id, mode=mode, message_id=message_id,
                     destinataires=[normaliser_email(a) for a in destinataires or []],
                     envoye_le=instant or maintenant_utc(), origine=origine))
        if propre:
            db.commit()
        return True
    finally:
        if propre:
            db.close()


def adresses_invalides(user_id: int) -> set[str]:
    """Adresses invalidées par un bounce définitif, tous modes confondus :
    jamais réutilisées."""
    db = SessionLocal()
    try:
        return {e for (e,) in db.query(EtatAdresse.email).filter_by(user_id=user_id, etat=INVALIDE)}
    finally:
        db.close()


def raisons_invalides(user_id: int) -> dict[str, str]:
    """{adresse invalide: raison lisible} : bounce définitif, adresse non
    destinée aux candidatures (D237), domaine sans courrier (DNS, D252)."""
    from boite.mail import LIBELLES_RAISON
    from shared import verif_mx
    db = SessionLocal()
    try:
        out = {}
        for email, code, raison in db.query(EtatAdresse.email, EtatAdresse.code, EtatAdresse.raison).filter_by(
                user_id=user_id, etat=INVALIDE):
            if code == verif_mx.CODE:
                out[email] = verif_mx.libelle(raison)
            elif raison == "non_destinee":
                out[email] = "adresse non destinée aux candidatures"
            else:
                out[email] = "bounce : " + LIBELLES_RAISON.get(raison, raison or "raison inconnue")
        return out
    finally:
        db.close()


# ─── Index de rattachement ────────────────────────────────────────────────────
def charger_index(user_id: int) -> dict:
    """Ce qu'il faut pour rattacher une réponse, lu en une fois :
    envois (Message-ID), candidatures (entreprise × mode envoyée, adresses,
    date, statut), Message-ID des réponses déjà notées."""
    db = SessionLocal()
    try:
        envois = [{"id": v.id, "entreprise_id": v.entreprise_id, "mode": v.mode, "message_id": v.message_id,
                   "destinataires": list(v.destinataires or []), "envoye_le": depuis_base(v.envoye_le)}
                  for v in db.query(Envoi).filter_by(user_id=user_id)]
        candidatures = {}
        lignes = (db.query(Entreprise, EntrepriseMode)
                    .join(EntrepriseMode, EntrepriseMode.entreprise_id == Entreprise.id)
                    .filter(EntrepriseMode.user_id == user_id, EntrepriseMode.mail_envoye.is_(True)))
        for e, m in lignes:
            candidatures[(e.id, m.mode)] = {
                "entreprise_id": e.id, "mode": m.mode, "nom": (e.nom_commercial or "?")[:80],
                "adresses": sorted({normaliser_email(a) for a in (m.mail_destinataires or []) if a}),
                "envoye_le": depuis_base(m.mail_envoye_le), "statut": m.statut_suivi or "envoye",
                "historique": bool(m.historique),
                "site": e.site_web or (e.extra or {}).get("url_scrapee") or ""}
        for v in envois:   # adresses et date des envois notés (relances comprises)
            c = candidatures.get((v["entreprise_id"], v["mode"]))
            if c is not None:
                c["adresses"] = sorted(set(c["adresses"]) | set(v["destinataires"]))
                if not c["envoye_le"] or v["envoye_le"] > c["envoye_le"]:
                    c["envoye_le"] = v["envoye_le"]
        connus = {r for (r,) in db.query(ReponseMail.message_id).filter_by(user_id=user_id)}
        # Candidatures externes (D269) : domaines des mails qui leur sont rattachés
        from database.externes_db import NOTE_EXTERNE
        for e, m in lignes:
            c = candidatures[(e.id, m.mode)]
            c["externe"] = (m.mail_note or "") == NOTE_EXTERNE
            c["plateforme"] = m.plateforme or ""
            c["domaines"] = []
        externes = {k for k, c in candidatures.items() if c["externe"]}
        if externes:
            for eid, mode, exp in db.query(ReponseMail.entreprise_id, ReponseMail.mode, ReponseMail.expediteur).filter(
                    ReponseMail.user_id == user_id, ReponseMail.entreprise_id.in_({k[0] for k in externes})):
                c = candidatures.get((eid, mode))
                dom = exp.rpartition("@")[2].lower() if exp and "@" in exp else ""
                if c is not None and c["externe"] and dom and dom not in c["domaines"]:
                    c["domaines"].append(dom)
        return {"envois": envois, "candidatures": list(candidatures.values()), "reponses_connues": connus}
    finally:
        db.close()


# ─── Statuts ──────────────────────────────────────────────────────────────────
def _pose_par_la_boite(db, user_id: int, entreprise_id: int, mode: str, statut: str) -> bool:
    dernier = (db.query(HistoriqueStatut)
                 .filter_by(user_id=user_id, entreprise_id=entreprise_id, mode=mode)
                 .order_by(HistoriqueStatut.id.desc()).first())
    return bool(dernier and dernier.nouveau == statut and dernier.source == "boite" and not dernier.annule_le)


def decider_statut(db, user_id: int, entreprise_id: int, mode: str, nouveau: str | None) -> dict:
    """{"avant", "apres", "raison"} : apres vide si le statut ne change pas,
    raison dit pourquoi (protégé, recul...)."""
    m = db.query(EntrepriseMode).filter_by(user_id=user_id, entreprise_id=entreprise_id, mode=mode).first()
    if m is None:
        return {"avant": "", "apres": "", "raison": "candidature introuvable"}
    avant = m.statut_suivi or "envoye"
    if not nouveau or nouveau == avant:
        return {"avant": avant, "apres": "", "raison": ""}
    if avant in STATUTS_LIBRES:
        return {"avant": avant, "apres": nouveau, "raison": ""}
    if avant == "a_repondre" and _pose_par_la_boite(db, user_id, entreprise_id, mode, avant):
        if nouveau in SUITES_DE_A_REPONDRE:
            return {"avant": avant, "apres": nouveau, "raison": ""}
        return {"avant": avant, "apres": "", "raison": f"le statut ne recule pas ({avant} → {nouveau})"}
    return {"avant": avant, "apres": "", "raison": f"statut « {avant} » protégé (posé à la main ou définitif)"}


def noter_changement_manuel(db, user_id: int, entreprise_id: int, mode: str, ancien: str, nouveau: str):
    """Appelé par modifier_statut_suivi : un statut posé à la main est noté,
    donc protégé."""
    if ancien != nouveau:
        db.add(HistoriqueStatut(user_id=user_id, entreprise_id=entreprise_id, mode=mode, ancien=ancien or "",
                                nouveau=nouveau, source="manuel", le=maintenant_utc()))


def statuts_actuels(user_id: int) -> dict:
    db = SessionLocal()
    try:
        return {(m.entreprise_id, m.mode): m.statut_suivi or "envoye"
                for m in db.query(EntrepriseMode).filter_by(user_id=user_id, mail_envoye=True)}
    finally:
        db.close()


def apercu_statut(user_id: int, entreprise_id: int, mode: str, nouveau: str | None) -> dict:
    db = SessionLocal()
    try:
        return decider_statut(db, user_id, entreprise_id, mode, nouveau)
    finally:
        db.close()


# ─── Application d'un relevé ──────────────────────────────────────────────────
_CHAMPS_REPONSE = ("message_id", "expediteur", "objet", "type", "categorie", "justification", "texte",
                   "brouillon", "brouillon_note", "etat", "raison_a_trier", "candidats", "adresse",
                   "code_bounce", "raison_bounce")


def _entreprise(db, user_id: int, entreprise_id: int | None) -> Entreprise | None:
    """L'entreprise de CE compte seulement (D291, défense en profondeur :
    un identifiant d'un autre compte ne donne rien)."""
    if not entreprise_id:
        return None
    return db.query(Entreprise).filter_by(id=entreprise_id, user_id=user_id).first()


def _adresses_restantes(db, user_id: int, entreprise_id: int) -> list[str]:
    e = _entreprise(db, user_id, entreprise_id)
    invalides = {x for (x,) in db.query(EtatAdresse.email).filter_by(user_id=user_id, etat=INVALIDE)}
    return [a for a in {normaliser_email(x) for x in (e.emails_trouves or []) if x} if a not in invalides] if e else []


def _validation(e: Entreprise) -> dict:
    return dict((e.extra or {}).get("validation_emails") or {})


def _poser_validation(e: Entreprise, validation: dict):
    e.extra = {**(e.extra or {}), "validation_emails": validation}   # nouvel objet : SQLAlchemy voit le changement


def invalider_adresse(db, user_id: int, adresse: str, code: str, raison: str, reponse_id: int | None,
                      entreprise_id: int | None = None) -> bool:
    """Adresse invalide pour tous les modes (bounce définitif, ou « non
    destinée » D237) ; plus jamais confirmée. Vrai si elle ne l'était pas."""
    adresse = normaliser_email(adresse)
    etat = db.query(EtatAdresse).filter_by(user_id=user_id, email=adresse).first()
    change = False
    if etat is None:
        db.add(EtatAdresse(user_id=user_id, email=adresse, etat=INVALIDE, code=code or "", raison=raison or "",
                           reponse_id=reponse_id, note_le=maintenant_utc()))
        change = True
    elif etat.etat != INVALIDE:
        etat.etat, etat.code, etat.raison, etat.reponse_id = INVALIDE, code or "", raison or "", reponse_id
        change = True
    if entreprise_id:
        e = _entreprise(db, user_id, entreprise_id)
        validation = _validation(e) if e else {}
        if e and validation.get(adresse) in ("confirmee", "donnee"):
            validation.pop(adresse)
            _poser_validation(e, validation)
    return change


def confirmer_adresse(db, user_id: int, entreprise_id: int, adresse: str, reponse_id: int) -> int:
    """Adresse qui a reçu une réponse humaine (D237) : valide confirmée,
    préférée par le choix du destinataire. Jamais une adresse invalide."""
    from shared.validation_emails import CONFIRMEE, DONNEE
    adresse = normaliser_email(adresse)
    etat = db.query(EtatAdresse).filter_by(user_id=user_id, email=adresse).first()
    if etat is not None and etat.etat == INVALIDE:
        return 0
    nouveau = etat is None
    if nouveau:
        db.add(EtatAdresse(user_id=user_id, email=adresse, etat=VALIDE_CONFIRMEE, reponse_id=reponse_id,
                           note_le=maintenant_utc()))
    e = _entreprise(db, user_id, entreprise_id)
    if e is not None and adresse in {normaliser_email(a) for a in e.emails_trouves or []}:
        validation = _validation(e)
        if validation.get(adresse) not in (CONFIRMEE, DONNEE):
            validation[adresse] = CONFIRMEE
            _poser_validation(e, validation)
    return int(nouveau)


def noter_adresses_donnees(db, user_id: int, entreprise_id: int, actions: list[dict]) -> int:
    """Adresses de recrutement données par l'entreprise (D236) : ajoutées à
    ses adresses, validées « donnée », donc la prochaine adresse visée
    (D228). Rien n'est envoyé. Jamais une adresse invalide."""
    from shared.validation_emails import DONNEE
    e = _entreprise(db, user_id, entreprise_id)
    if e is None:
        return 0
    invalides = {x for (x,) in db.query(EtatAdresse.email).filter_by(user_id=user_id, etat=INVALIDE)}
    trouves = list(e.emails_trouves or [])
    validation = _validation(e)
    n = 0
    for a in actions or []:
        adresse = normaliser_email(a.get("valeur") or "") if a.get("type") == "adresse" else ""
        if not adresse or adresse in invalides or validation.get(adresse) == DONNEE:
            continue
        if adresse not in {normaliser_email(x) for x in trouves}:
            trouves.append(adresse)
        validation[adresse] = DONNEE
        n += 1
    if n:
        e.emails_trouves = trouves
        _poser_validation(e, validation)
    return n


def proposer_adresse_donnee(db, user_id: int, r) -> bool:
    """Réponse r qui donne une adresse de recrutement (D247) : posée sur la
    candidature de son mode, déjà envoyée, pour être proposée UNE fois à la
    campagne suivante (en réponse au fil). Jamais pour un refus, jamais une
    adresse invalide, jamais une deuxième fois. Vrai si posée."""
    if not r.entreprise_id or not r.mode or (r.type == "humaine" and r.categorie == "refus"):
        return False
    adresse = next((normaliser_email(a.get("valeur") or "") for a in r.actions or []
                    if a.get("type") == "adresse" and not a.get("faite") and a.get("valeur")), "")
    if not adresse or db.query(EtatAdresse.id).filter_by(user_id=user_id, email=adresse, etat=INVALIDE).first():
        return False
    m = db.query(EntrepriseMode).filter_by(user_id=user_id, entreprise_id=r.entreprise_id, mode=r.mode).first()
    if m is None or not m.mail_envoye or m.adresse_donnee or m.adresse_donnee_envoyee_le:
        return False
    if adresse in {normaliser_email(a) for a in m.mail_destinataires or []}:
        return False                     # c'est déjà l'adresse écrite
    m.adresse_donnee, m.adresse_donnee_reponse_id = adresse, r.id
    return True


def appliquer(user_id: int, decisions: list[dict]) -> dict:
    """Écrit les décisions d'un relevé en UNE transaction (tout ou rien).
    Chaque statut est redécidé ici, sur l'état de la base au moment de
    l'écriture. Retourne le bilan de ce qui a été écrit."""
    bilan = {"reponses": 0, "statuts": 0, "invalidees": 0, "deja_notees": 0, "sans_contact": [], "a_renvoyer": [],
             "confirmees": 0, "adresses_donnees": 0, "proposees_au_fil": 0}
    db = SessionLocal()
    try:
        for d in decisions:
            if db.query(ReponseMail.id).filter_by(user_id=user_id, message_id=d["message_id"]).first():
                bilan["deja_notees"] += 1
                continue
            # Instant converti en UTC (D235) : sinon SQLite garde l'heure de l'expéditeur, relue comme UTC
            r = ReponseMail(user_id=user_id, recu_le=vers_utc(d["recu_le"]), envoi_id=d.get("envoi_id"),
                            entreprise_id=d.get("entreprise_id"), mode=d.get("mode") or "",
                            note_le=maintenant_utc(), **{k: d.get(k) if d.get(k) is not None else ""
                                                        for k in _CHAMPS_REPONSE if k != "candidats"},
                            candidats=d.get("candidats") or [], actions=a_faire.de_la_decision(d, maintenant_utc()))
            db.add(r)
            db.flush()
            bilan["reponses"] += 1
            if d.get("entreprise_id"):
                # Adresse donnée : notée sur l'entreprise ; plus jamais envoyée par l'application (D280) :
                # l'action « écrire à une autre adresse » laisse un brouillon dans Gmail
                bilan["adresses_donnees"] += noter_adresses_donnees(db, user_id, d["entreprise_id"], d.get("actions"))
                if not a_faire.action(r) and _rouvre(d):
                    if rouverte := _derniere_fermee(db, user_id, d["entreprise_id"]):
                        r.actions = [a_faire.rouvrir(rouverte, r.message_id, r.recu_le)]
                        bilan["rouvertes"] = bilan.get("rouvertes", 0) + 1
            if d.get("invalider") and d.get("adresse"):
                raison = d.get("raison_bounce") or d.get("raison_invalide") or ""
                if invalider_adresse(db, user_id, d["adresse"], d.get("code_bounce", ""), raison, r.id,
                                     d.get("entreprise_id")):
                    bilan["invalidees"] += 1
                db.flush()
                # Sans contact : plus aucune adresse, ou aucune que l'envoi viserait (D228 : secours vide)
                if d.get("entreprise_id") and (not _adresses_restantes(db, user_id, d["entreprise_id"])
                                               or d.get("secours_vise") == ""):
                    bilan["sans_contact"].append(d.get("nom") or str(d["entreprise_id"]))
            if d.get("adresse_confirmee") and d.get("entreprise_id"):
                bilan["confirmees"] += confirmer_adresse(db, user_id, d["entreprise_id"], d["adresse_confirmee"], r.id)
            if d.get("statut_vise") and d.get("entreprise_id") and d.get("mode") and r.etat == "traitee":
                choix = decider_statut(db, user_id, d["entreprise_id"], d["mode"], d["statut_vise"])
                r.statut_avant = choix["avant"]
                if choix["apres"]:
                    m = db.query(EntrepriseMode).filter_by(user_id=user_id, entreprise_id=d["entreprise_id"],
                                                           mode=d["mode"]).first()
                    m.statut_suivi = choix["apres"]
                    r.statut_apres = choix["apres"]
                    db.add(HistoriqueStatut(user_id=user_id, entreprise_id=d["entreprise_id"], mode=d["mode"],
                                            ancien=choix["avant"], nouveau=choix["apres"], source="boite",
                                            reponse_id=r.id, le=maintenant_utc()))
                    bilan["statuts"] += 1
                    if choix["apres"] == "bounce" and d.get("secours_vise"):
                        bilan["a_renvoyer"].append(f"{d.get('nom') or d['entreprise_id']} → {d['secours_vise']}")
                elif choix["raison"]:
                    r.etat, r.raison_a_trier = "a_trier", choix["raison"]
        db.commit()
        return bilan
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# ─── Actions à faire (D280) ───────────────────────────────────────────────────
def _rouvre(d: dict) -> bool:
    """Un nouveau mail de l'entreprise peut-il rouvrir son action fermée ?"""
    return (d.get("type") == "humaine" and d.get("categorie") not in ("refus", "accuse")
            and d.get("etat") == "traitee")


def _derniere_fermee(db, user_id: int, entreprise_id: int) -> dict | None:
    fermees = []
    for r in db.query(ReponseMail).filter_by(user_id=user_id, entreprise_id=entreprise_id):
        a = a_faire.action(r)
        if a and a["etat"] == a_faire.FERMEE:
            fermees.append((r.recu_le, a))
    return max(fermees, key=lambda x: x[0])[1] if fermees else None


def convertir_actions(user_id: int) -> int:
    """Actions d'avant D280 écrites au nouveau format (une par réponse).
    Déjà notifiées par l'ancien relevé : jamais renotifiées."""
    n = 0
    with SessionLocal() as db:
        for r in db.query(ReponseMail).filter_by(user_id=user_id):
            actions = r.actions or []
            if actions and "etat" in actions[0]:
                continue
            a = a_faire.action(r)
            extraites = [x for x in actions if x.get("type") in ("lien", "adresse", "site")]
            if a is None and not extraites:
                continue
            r.actions = [{**a, "extraites": extraites}] if a else [{"type": "", "etat": "", "faite": True,
                                                                    "extraites": extraites}]
            if r.notifiee_le is None:
                r.notifiee_le = maintenant_utc()
            n += 1
        db.commit()
    return n


def accuses_recus(user_id: int) -> list[dict]:
    """Accusés de réception qui peuvent fermer une action « postuler » (D280) :
      - rattachés à l'entreprise (catégorie « accusé », ou réponse
        automatique dont l'objet est celui d'un accusé) ;
      - envoyés par une plateforme de recrutement, non rattachés
        (propositions de candidatures externes, D269), avec le nom de
        l'entreprise et l'intitulé du poste tirés de l'objet.
    [{"recu", "entreprise_id" | None, "textes": [...]}]."""
    from boite.confirmations import ressemble_a_un_accuse
    from database.models import PropositionExterne
    out = []
    with SessionLocal() as db:
        for eid, recu, t, cat, objet in (db.query(ReponseMail.entreprise_id, ReponseMail.recu_le, ReponseMail.type,
                                                  ReponseMail.categorie, ReponseMail.objet)
                                         .filter(ReponseMail.user_id == user_id, ReponseMail.entreprise_id.isnot(None))):
            if (t == "humaine" and cat == "accuse") or (t == "automatique" and ressemble_a_un_accuse(objet or "")):
                out.append({"recu": depuis_base(recu), "entreprise_id": eid, "textes": []})
        for p in db.query(PropositionExterne).filter_by(user_id=user_id, origine="accuse"):
            out.append({"recu": depuis_base(p.recu_le), "entreprise_id": None,
                        "entreprise": p.entreprise or "",
                        "textes": [p.poste or "", p.objet or "", p.nom_expediteur or "",
                                   (p.expediteur or "").partition("@")[0]]})
    return out


def noms_entreprises(user_id: int, ids) -> dict[int, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    with SessionLocal() as db:
        return {e.id: nom_montre(e) for e in
                db.query(Entreprise).filter(Entreprise.user_id == user_id, Entreprise.id.in_(ids))}


def fermer_action(user_id: int, reponse_id: int, par: str, quand, adresse: str = "") -> bool:
    """Action constatée faite (D280). Répondu dans le fil : la réponse passe
    « répondue ». Écrit à l'adresse donnée : adresse notée contactée."""
    from database.dedup_db import ajouter_emails_contactes
    with SessionLocal() as db:
        r = db.query(ReponseMail).filter_by(user_id=user_id, id=reponse_id).first()
        a = a_faire.action(r) if r else None
        if a is None or a["etat"] != a_faire.OUVERTE:
            return False
        r.actions = [{**a_faire.fermer(a, par, quand), "extraites": a_faire.extraites(r)}]
        if par == a_faire.PAR_REPONSE and r.type == "humaine" and r.etat == "traitee":
            r.etat = "repondue"
        db.commit()
        mode = r.mode
    if adresse and mode:
        ajouter_emails_contactes(user_id, mode, [adresse])
    return True


def postule(user_id: int, reponse_id: int, quand) -> bool:
    """« J'ai postulé » (D287) : ferme l'action « postuler » ouverte de la
    réponse. Son mail passe sous le libellé du mode au rangement suivant."""
    with SessionLocal() as db:
        r = db.query(ReponseMail).filter_by(user_id=user_id, id=reponse_id).first()
        a = a_faire.action(r) if r else None
        if a is None or a["type"] != a_faire.POSTULER or a["etat"] != a_faire.OUVERTE:
            return False
    return fermer_action(user_id, reponse_id, a_faire.PAR_BOUTON, quand)


def annuler_postule(user_id: int, reponse_id: int) -> bool:
    """« Annuler » après « J'ai postulé » : l'action fermée par le bouton est
    rouverte ; une fermeture constatée autrement (accusé...) reste."""
    with SessionLocal() as db:
        r = db.query(ReponseMail).filter_by(user_id=user_id, id=reponse_id).first()
        a = a_faire.action(r) if r else None
        if a is None or a["etat"] != a_faire.FERMEE or a.get("fermee_par") != a_faire.PAR_BOUTON:
            return False
        r.actions = [a_faire.rouvrir_apres_bouton(r.actions[0])]
        db.commit()
        return True


def ligne_reponse(user_id: int, reponse_id: int) -> dict | None:
    """{"message_id", "texte"} d'une réponse de cet utilisateur (« Lire le mail », D288)."""
    with SessionLocal() as db:
        r = db.query(ReponseMail).filter_by(user_id=user_id, id=reponse_id).first()
        return {"message_id": r.message_id or "", "texte": r.texte or ""} if r else None


def remis_en_reception(user_id: int, reponse_id: int) -> None:
    """Mail revenu dans la boîte de réception après « Annuler » (D288) : demande effacée."""
    with SessionLocal() as db:
        r = db.query(ReponseMail).filter_by(user_id=user_id, id=reponse_id).first()
        if r is not None and r.actions and r.actions[0].get(a_faire.REMETTRE):
            r.actions = [{k: v for k, v in r.actions[0].items() if k != a_faire.REMETTRE}, *r.actions[1:]]
            db.commit()


def recalculer_actions(user_id: int, mon_adresse: str = "", appliquer: bool = False) -> list[dict]:
    """Actions « répondre » ouvertes d'une redirection, recalculées avec les
    règles du jour (boite/actions.py) : un lien pour postuler ou une adresse
    trouvés maintenant changent le type, la date d'ouverture et le fil
    restent. Rien n'est écrit sans appliquer. Un brouillon déjà déposé dans
    Gmail est signalé (brouillon_gmail), jamais supprimé.
    [{"reponse_id", "avant", "apres", "valeur", "brouillon_gmail"}]."""
    from boite import actions as A
    out = []
    with SessionLocal() as db:
        contactees = {}
        for e in db.query(Envoi).filter_by(user_id=user_id):
            contactees.setdefault(e.entreprise_id, set()).update(x.lower() for x in e.destinataires or [])
        for r in db.query(ReponseMail).filter_by(user_id=user_id, type="humaine", categorie="redirection"):
            a = a_faire.action(r)
            if not a or a["etat"] != a_faire.OUVERTE or a["type"] != a_faire.REPONDRE:
                continue
            extraites = A.extraire(r.texte or "", deja_visees=contactees.get(r.entreprise_id, ()),
                                   mon_adresse=mon_adresse)
            t = a_faire.type_pour(r.type, r.categorie, r.etat, extraites)
            if t is None or t[0] == a_faire.REPONDRE:
                continue
            out.append({"reponse_id": r.id, "avant": a["type"], "apres": t[0], "valeur": t[1],
                        "brouillon_gmail": r.brouillon_gmail_le is not None})
            if appliquer:
                r.actions = [{**a, "type": t[0], "valeur": t[1] or "", "extraites": extraites}]
        if appliquer:
            db.commit()
    return out


RAISON_JUSTIFICATION = "justification absente du mail : catégorie non vérifiable"


def trancher_a_trier(user_id: int, mon_adresse: str = "", appliquer: bool = False) -> list[dict]:
    """Réponses « à trier » faute de justification vérifiable, revérifiées
    avec le contrôle du jour (boite/tri.phrase_presente : phrase mise en gras
    ou lien recopié, D283), sans nouvel appel à l'IA. Seulement deux cas
    tranchés, ceux dont le sens est sûr :
      - refus : le statut passe « refus » (s'il n'est pas protégé), l'action
        « vérifier » se ferme ;
      - redirection avec un lien pour postuler : l'action « vérifier »
        devient « postuler » (même état, même date, même fil), statut
        « à répondre » comme une redirection triée.
    Le reste (adresse donnée, service client, plusieurs candidatures
    possibles...) reste à trier, avec la raison. Rien n'est écrit sans
    appliquer ; le statut se décide comme au relevé (decider_statut), noté
    dans l'historique pour pouvoir être annulé.
    [{"reponse_id", "entreprise", "mode", "categorie", "decision", "statut_avant", "statut_apres", "raison"}]."""
    from boite import actions as A
    from boite.tri import phrase_presente
    out = []
    with SessionLocal() as db:
        contactees = {}
        for e in db.query(Envoi).filter_by(user_id=user_id):
            contactees.setdefault(e.entreprise_id, set()).update(x.lower() for x in e.destinataires or [])
        noms = {e.id: nom_montre(e) for e in db.query(Entreprise).filter_by(user_id=user_id)}
        for r in (db.query(ReponseMail).filter_by(user_id=user_id, type="humaine", etat="a_trier")
                  .order_by(ReponseMail.recu_le)):
            ligne = {"reponse_id": r.id, "entreprise": noms.get(r.entreprise_id, "") or r.expediteur, "mode": r.mode,
                     "categorie": r.categorie, "decision": "", "statut_avant": "", "statut_apres": "", "raison": ""}
            out.append(ligne)
            if r.raison_a_trier != RAISON_JUSTIFICATION or not r.entreprise_id or not r.mode:
                ligne["raison"] = r.raison_a_trier or "à trier"
                continue
            if not phrase_presente(r.justification or "", r.texte or ""):
                ligne["raison"] = "justification toujours introuvable dans le mail"
                continue
            # Liens et adresses relevés au relevé (sur le mail entier, HTML compris), sinon relus dans le texte
            extraites = a_faire.extraites(r) or A.extraire(r.texte or "", deja_visees=contactees.get(r.entreprise_id, ()),
                                                          mon_adresse=mon_adresse)
            apres = a_faire.type_pour(r.type, r.categorie, "traitee", extraites)
            if r.categorie == "refus":
                ligne["decision"], vise = "refus", "refus"
            elif r.categorie == "redirection" and apres and apres[0] == a_faire.POSTULER:
                ligne["decision"], vise = f"postuler sur {apres[1] or 'leur site'}", "a_repondre"
            else:
                ligne["raison"] = ("adresse ou service à vérifier (pas de lien pour postuler)"
                                   if r.categorie == "redirection" else f"catégorie « {r.categorie} » laissée à trier")
                continue
            choix = decider_statut(db, user_id, r.entreprise_id, r.mode, vise)
            ligne["statut_avant"], ligne["statut_apres"] = choix["avant"], choix["apres"]
            ligne["raison"] = choix["raison"]
            if not appliquer:
                continue
            a = a_faire.action(r)
            maintenant = maintenant_utc()
            if r.categorie == "refus":
                if a and a["etat"] == a_faire.OUVERTE:
                    a = a_faire.fermer(a, "main", maintenant)
                r.actions = [{**a, "extraites": extraites}] if a else r.actions
            else:
                base = a or a_faire.nouvelle(apres[0], apres[1], r.message_id, r.recu_le)
                r.actions = [{**base, "type": apres[0], "valeur": apres[1] or "", "extraites": extraites}]
            r.etat, r.raison_a_trier, r.statut_avant = "traitee", "", choix["avant"]
            if choix["apres"]:
                m = db.query(EntrepriseMode).filter_by(user_id=user_id, entreprise_id=r.entreprise_id, mode=r.mode).first()
                m.statut_suivi = r.statut_apres = choix["apres"]
                db.add(HistoriqueStatut(user_id=user_id, entreprise_id=r.entreprise_id, mode=r.mode, ancien=choix["avant"],
                                        nouveau=choix["apres"], source="boite", reponse_id=r.id, le=maintenant))
        if appliquer:
            db.commit()
    return out


def noter_fil(user_id: int, message_id: str, fil: str) -> None:
    """Identifiant Gmail de la conversation (X-GM-THRID), pour « Ouvrir dans Gmail »."""
    with SessionLocal() as db:
        r = db.query(ReponseMail).filter_by(user_id=user_id, message_id=message_id).first()
        if r and r.actions and r.actions[0].get("etat") and r.actions[0].get("fil") != fil:
            r.actions = [{**r.actions[0], "fil": fil}]
            db.commit()


def actions_ouvertes(user_id: int, mode: str | None = None) -> list[dict]:
    """Une ligne par action ouverte, la plus ancienne d'abord (liste « À faire »)."""
    with SessionLocal() as db:
        lignes = [r for r in db.query(ReponseMail).filter_by(user_id=user_id) if a_faire.ouverte(r)]
        if mode:
            lignes = [r for r in lignes if r.mode == mode
                      or (not r.mode and any(c.get("mode") == mode for c in r.candidats or []))]
        ids = {r.entreprise_id for r in lignes if r.entreprise_id}
        noms = {e.id: nom_montre(e) for e in db.query(Entreprise).filter(Entreprise.id.in_(ids))}
        out = []
        for r in lignes:
            a = a_faire.action(r)
            out.append({"id": r.id, "type": a["type"], "libelle": a_faire.TYPES[a["type"]],
                        "detail": (a_faire.SANS_BROUILLON if a_faire.sans_brouillon(a["type"], r.brouillon)
                                   else a_faire.DETAILS[a["type"]] if r.brouillon_gmail_le or a["type"]
                                   not in a_faire.AVEC_BROUILLON else ""), "valeur": a.get("valeur", ""),
                        "sans_brouillon": a_faire.sans_brouillon(a["type"], r.brouillon),
                        "entreprise": noms.get(r.entreprise_id, "") or r.expediteur, "mode": r.mode,
                        "recu_le": _iso(r.recu_le), "objet": r.objet, "message_id": r.message_id,
                        # D287 : expéditeur et texte gardé (sans la citation, coupé à 4000 caractères ;
                        # vide pour un mail automatique ou repris d'avant), lus dans le détail
                        "expediteur": r.expediteur or "", "texte": r.texte or "",
                        "entreprise_id": r.entreprise_id, "justification": r.justification or "",
                        # raison en quelques mots (D282), sans nouvel appel à l'IA : ce que le tri a déjà noté
                        "categorie": r.categorie or "",
                        "raison": r.raison_a_trier or "" if r.etat == "a_trier" else "",
                        "candidats": r.candidats or [] if r.etat == "a_trier" else [],
                        "fil": a.get("fil", ""), "ouverte_le": a["ouverte_le"],
                        "notifiee": r.notifiee_le is not None})
        return sorted(out, key=lambda x: x["ouverte_le"])


# ─── Interface ────────────────────────────────────────────────────────────────
def _iso(quand) -> str:
    """Instant relu en base, en ISO avec fuseau (D282 : l'interface l'écrit lisiblement)."""
    dt = depuis_base(quand)
    return dt.astimezone(fuseau_affichage()).isoformat() if dt else ""


def _vers_dict(r: ReponseMail, noms: dict) -> dict:
    return {"id": r.id, "recu_le": _iso(r.recu_le), "expediteur": r.expediteur, "objet": r.objet,
            "type": r.type, "categorie": r.categorie, "justification": r.justification, "texte": r.texte,
            "brouillon": r.brouillon, "brouillon_note": r.brouillon_note, "etat": r.etat,
            "raison_a_trier": r.raison_a_trier, "candidats": r.candidats or [], "mode": r.mode,
            "entreprise_id": r.entreprise_id, "entreprise": noms.get(r.entreprise_id, ""),
            "adresse": r.adresse, "code_bounce": r.code_bounce, "raison_bounce": r.raison_bounce,
            "statut_avant": r.statut_avant, "statut_apres": r.statut_apres,
            "annulable": bool(r.statut_apres) or bool(r.adresse),
            "actions": r.actions or [], "action": a_faire.action(r),
            "brouillon_gmail_le": _iso(r.brouillon_gmail_le)}


def lire_reponses(user_id: int, mode: str | None = None, categorie: str | None = None) -> list[dict]:
    """Réponses rattachées, les plus récentes d'abord. mode : celles de ce
    mode, plus celles à trier qui l'ont parmi leurs candidates."""
    db = SessionLocal()
    try:
        q = db.query(ReponseMail).filter_by(user_id=user_id)
        if categorie == "a_trier":
            q = q.filter(ReponseMail.etat == "a_trier")
        elif categorie in ("bounce", "automatique"):
            q = q.filter(ReponseMail.type == categorie)
        elif categorie and categorie != "actions":
            q = q.filter(ReponseMail.categorie == categorie)
        lignes = q.order_by(ReponseMail.recu_le.desc()).all()
        if categorie == "actions":   # actions à faire (D236) : il en reste au moins une
            lignes = [r for r in lignes if a_faire.ouverte(r)]
        if mode:
            lignes = [r for r in lignes if r.mode == mode
                      or (not r.mode and any(c.get("mode") == mode for c in r.candidats or []))]
        ids = {r.entreprise_id for r in lignes if r.entreprise_id}
        noms = {e.id: nom_montre(e) for e in db.query(Entreprise).filter(Entreprise.id.in_(ids))} if ids else {}
        return [_vers_dict(r, noms) for r in lignes]
    finally:
        db.close()


def modifier_brouillon(user_id: int, reponse_id: int, texte: str) -> bool:
    db = SessionLocal()
    try:
        r = db.query(ReponseMail).filter_by(user_id=user_id, id=reponse_id).first()
        if r is None:
            return False
        r.brouillon = texte
        db.commit()
        return True
    finally:
        db.close()


def brouillons_a_deposer(user_id: int) -> list[dict]:
    """Réponses dont l'action ouverte appelle un brouillon (D280) : répondre
    (texte proposé par le tri) ou écrire à une autre adresse (candidature
    du mode), pas encore déposées dans Gmail (D267 : jamais deux)."""
    db = SessionLocal()
    try:
        lignes = (db.query(ReponseMail)
                  .filter(ReponseMail.user_id == user_id, ReponseMail.type.in_(("humaine", "automatique")),
                          ReponseMail.etat.notin_(("a_trier", "repondue")), ReponseMail.brouillon_gmail_le.is_(None))
                  .order_by(ReponseMail.recu_le).all())
        garder = []
        for r in lignes:
            a = a_faire.action(r)
            if not a or a["etat"] != a_faire.OUVERTE or a["type"] not in a_faire.AVEC_BROUILLON:
                continue
            if a["type"] == a_faire.REPONDRE and not (r.brouillon or "").strip():
                continue
            if a["type"] == a_faire.ECRIRE and not (a.get("valeur") and r.mode):
                continue
            garder.append((r, a))
        ids = {r.entreprise_id for r, _ in garder if r.entreprise_id}
        noms = {e.id: nom_montre(e) for e in db.query(Entreprise).filter(Entreprise.id.in_(ids))} if ids else {}
        return [{**_vers_dict(r, noms), "message_id": r.message_id, "type_action": a["type"],
                 "adresse_action": a.get("valeur", "")} for r, a in garder]
    finally:
        db.close()


def noter_brouillon_gmail(user_id: int, reponse_id: int, quand) -> bool:
    """Brouillon déposé (ou déjà présent) dans Gmail : plus jamais déposé."""
    db = SessionLocal()
    try:
        r = db.query(ReponseMail).filter_by(user_id=user_id, id=reponse_id).first()
        if r is None:
            return False
        if r.brouillon_gmail_le is None:
            r.brouillon_gmail_le = quand
            db.commit()
        return True
    finally:
        db.close()


def lire_reponse(user_id: int, reponse_id: int) -> dict | None:
    db = SessionLocal()
    try:
        r = db.query(ReponseMail).filter_by(user_id=user_id, id=reponse_id).first()
        if r is None:
            return None
        d = _vers_dict(r, {})
        d["message_id"] = r.message_id
        return d
    finally:
        db.close()


def rattacher_a_la_main(user_id: int, reponse_id: int, entreprise_id: int, mode: str) -> bool:
    """Réponse à trier : la candidature choisie parmi les candidates. Le
    statut n'est pas changé : il se change dans Candidatures."""
    db = SessionLocal()
    try:
        r = db.query(ReponseMail).filter_by(user_id=user_id, id=reponse_id, etat="a_trier").first()
        if r is None or not any(c.get("entreprise_id") == entreprise_id and c.get("mode") == mode
                                for c in r.candidats or []):
            return False
        r.entreprise_id, r.mode, r.etat, r.raison_a_trier = entreprise_id, mode, "traitee", ""
        extraites = a_faire.extraites(r)
        noter_adresses_donnees(db, user_id, entreprise_id, extraites)
        t = a_faire.type_pour(r.type, r.categorie, r.etat, extraites)       # « vérifier » remplacé (D280)
        ancienne = a_faire.action(r)
        r.actions = ([{**a_faire.nouvelle(*t, r.message_id, ancienne["ouverte_le"] if ancienne else r.recu_le),
                       "extraites": extraites}] if t else [])
        db.commit()
        return True
    finally:
        db.close()


def annuler(user_id: int, reponse_id: int) -> dict:
    """Défait ce que la réponse a changé : le statut revient à l'ancien (si
    personne ne l'a changé depuis), l'adresse invalidée redevient
    utilisable. Retourne {"ok", "message"}."""
    db = SessionLocal()
    try:
        r = db.query(ReponseMail).filter_by(user_id=user_id, id=reponse_id).first()
        if r is None:
            return {"ok": False, "message": "Réponse introuvable."}
        fait = []
        if r.statut_apres and r.entreprise_id and r.mode:
            m = db.query(EntrepriseMode).filter_by(user_id=user_id, entreprise_id=r.entreprise_id, mode=r.mode).first()
            if m is None or (m.statut_suivi or "envoye") != r.statut_apres:
                return {"ok": False, "message": "Le statut a changé depuis : rien n'est annulé."}
            m.statut_suivi = r.statut_avant
            for h in db.query(HistoriqueStatut).filter_by(user_id=user_id, reponse_id=r.id, annule_le=None):
                h.annule_le = maintenant_utc()
            db.add(HistoriqueStatut(user_id=user_id, entreprise_id=r.entreprise_id, mode=r.mode, ancien=r.statut_apres,
                                    nouveau=r.statut_avant, source="annulation", reponse_id=r.id, le=maintenant_utc()))
            fait.append(f"statut remis à « {r.statut_avant} »")
            r.statut_apres = ""
        etat = db.query(EtatAdresse).filter_by(user_id=user_id, reponse_id=r.id, etat=INVALIDE).first()
        if etat is not None:
            db.delete(etat)
            fait.append(f"adresse {etat.email} de nouveau utilisable")
        db.commit()
        return {"ok": bool(fait), "message": " ; ".join(fait).capitalize() + "." if fait else "Rien à annuler."}
    finally:
        db.close()


def compter_nouvelles(user_id: int) -> dict:
    """Pour le bilan de campagne : réponses notées par catégorie et par type."""
    db = SessionLocal()
    try:
        out = {}
        for r in db.query(ReponseMail).filter_by(user_id=user_id):
            cle = r.categorie or r.type
            out[cle] = out.get(cle, 0) + 1
        return out
    finally:
        db.close()

