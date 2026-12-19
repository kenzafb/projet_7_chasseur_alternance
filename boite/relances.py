"""
boite/relances.py
=================
Relances des candidatures spontanées (D238).

Une candidature spontanée envoyée par l'application est proposée à la
relance selon le cas de sa réponse (D283, boite/regle_relance.py) : sans
réponse ou simple accusé, RELANCE_JOURS jours ouvrés (défaut 10) après
l'envoi ; « à l'étude » ou « transmise », après leur réponse ; « plus
tard », à la période donnée. Jamais :
  - deux relances pour une entreprise (tous modes : une seule, proposée,
    envoyée ou écartée) ;
  - après un refus, un « pas de stage », une demande de postuler sur leur
    site, un bounce, une réponse incertaine, ni si le statut a bougé ;
  - pour une candidature d'avant l'application (historique, archive), une
    candidature déposée sur La Bonne Alternance, ou vers une adresse
    invalide.

Le brouillon est rédigé par l'IA locale, contrôlé contre les inventions
(D221) et mis en typographie française (D222) ; refusé, il reste vide avec
une note. Rien ne part sans validation : envoyer() n'est appelée que par
l'envoi programmé (envoyer_programmee, relance cochée dans la liste du jour,
D280), jamais par le relevé ni la campagne ; plus d'envoi depuis le suivi (D282).
"""

from datetime import datetime

from database.connexion import SessionLocal
from database.dates import depuis_base, fuseau_affichage, maintenant_utc
from database.models import Entreprise, EntrepriseMode, EtatAdresse, Envoi, HistoriqueStatut, Relance, ReponseMail
from boite import regle_relance as regle
from shared import config
from shared.erreurs import ErreurUtilisateur
from spontanees.noms_entreprise import nom_retenu

STATUTS_RELANCABLES = regle.STATUTS_RELANCABLES
PROPOSEE, ENVOYEE, IGNOREE = "proposee", "envoyee", "ignoree"
INCERTAINE = "incertaine"     # envoi programmé coupé pendant l'envoi (D280) : a pu partir, jamais renvoyée


class PlafondAtteint(ErreurUtilisateur):
    """Plafond de mails du jour du compte atteint : la relance attend demain."""
_MODES_TEXTE = {"alternance": "alternance", "stage": "stage", "job": "emploi"}


def _jour_local(instant) -> "datetime.date":
    return depuis_base(instant).astimezone(fuseau_affichage()).date()


def _destinataire(db, user_id: int, e: Entreprise, m: EntrepriseMode, invalides: set[str]) -> str:
    """Adresse donnée par l'entreprise dans une réponse (D236) s'il y en a
    une, sinon celle à qui la candidature est partie ; "" si invalide."""
    from shared.destinataire import donnees_de
    donnees = [a for a in sorted(donnees_de(e.extra)) if a not in invalides]
    if donnees:
        return donnees[0]
    envoyees = [a.strip().lower() for a in m.mail_destinataires or [] if a]
    return envoyees[-1] if envoyees and envoyees[-1] not in invalides else ""


def _invalides(db, user_id: int) -> set[str]:
    return {a for (a,) in db.query(EtatAdresse.email).filter_by(user_id=user_id, etat="invalide")}


def cas_de(db, user_id: int, e: Entreprise, m: EntrepriseMode, invalides: set[str] | None = None,
           reponses: list | None = None) -> regle.Cas:
    """Cas de relance de la candidature (D283), tous modes de l'entreprise."""
    if reponses is None:
        reponses = db.query(ReponseMail).filter_by(user_id=user_id, entreprise_id=e.id).all()
    invalides = _invalides(db, user_id) if invalides is None else invalides
    invalide = not _destinataire(db, user_id, e, m, invalides)
    return regle.calculer(m.statut_suivi or "envoye", reponses, invalide, _jour_local)


REDIGE_AVANT = "brouillon rédigé avant leur réponse"
NOM_ECARTE = "brouillon avec un nom écarté"
A_REDIGER = (REDIGE_AVANT, NOM_ECARTE)


def nom_ecarte_cite(e: Entreprise | None, brouillon: str) -> str:
    """Nom connu de l'entreprise, écarté par la règle D285 (ancien nom,
    enseigne contredite par le site vérifié), que le brouillon cite ; "" sinon.
    Une forme plus longue ou plus courte du nom retenu n'est pas écartée
    (KONICA MINOLTA BUSINESS SOLUTIONS FRANCE pour KONICA MINOLTA)."""
    from spontanees.noms_entreprise import _champs, _compact, _plat, nom_retenu, raison_sociale
    if e is None or not (brouillon or "").strip():
        return ""
    retenu = _compact(nom_retenu(e)[0])
    commercial, extra, _ = _champs(e)
    texte = f" {_plat(brouillon)} "
    for n in dict.fromkeys(x.strip() for x in (commercial, raison_sociale(e), *(extra.get("autres_noms") or [])) if x):
        c = _compact(n)
        if len(c) < 3 or c in retenu or retenu in c:
            continue
        if f" {_plat(n)} " in texte:
            return n
    return ""


def motif(db, user_id: int, e: Entreprise, m: EntrepriseMode, aujourd_hui, jours: int | None = None,
          rel: Relance | None = None, c: regle.Cas | None = None) -> str:
    """"" si la candidature est à relancer aujourd'hui, sinon pourquoi.
    rel : relance déjà proposée (rédigée avant leur réponse : à refaire)."""
    from database.entreprises_db import NOTE_LBA
    from database.externes_db import NOTES_HORS_APPLICATION
    if (m.historique or not m.mail_envoye or not m.mail_envoye_le or (m.mail_note or "") == NOTE_LBA
            or (m.mail_note or "") in NOTES_HORS_APPLICATION):
        return "candidature d'avant l'application ou déposée ailleurs"
    if (m.statut_suivi or "envoye") not in STATUTS_RELANCABLES:
        return "le statut de la candidature a changé"
    c = c or cas_de(db, user_id, e, m)
    quand = regle.prevue_le(c, _jour_local(m.mail_envoye_le), jours or config.RELANCE_JOURS)
    if quand is None:
        return regle.RAISONS.get(c.cas, "pas de relance")
    if quand > aujourd_hui:
        return "pas encore le moment"
    if rel is not None and c.recu is not None and depuis_base(rel.propose_le) < depuis_base(c.recu):
        return REDIGE_AVANT
    if rel is not None and nom_ecarte_cite(e, rel.brouillon):
        return NOM_ECARTE          # ancien nom dans le brouillon : rédigé à nouveau avant l'envoi (D285)
    return ""


def eligibles(user_id: int, maintenant: datetime | None = None, jours: int | None = None) -> list[dict]:
    """Candidatures spontanées à relancer maintenant, une par entreprise
    (la plus ancienne si l'entreprise a été contactée dans plusieurs modes).
    Une relance proposée avant une réponse arrivée depuis revient, pour
    être rédigée à nouveau selon le nouveau cas (relance_id)."""
    maintenant = maintenant or maintenant_utc()
    aujourd_hui = maintenant.astimezone(fuseau_affichage()).date()
    db = SessionLocal()
    try:
        deja = {r.entreprise_id: r for r in db.query(Relance).filter_by(user_id=user_id)}
        invalides = _invalides(db, user_id)
        lignes = (db.query(Entreprise, EntrepriseMode)
                    .join(EntrepriseMode, EntrepriseMode.entreprise_id == Entreprise.id)
                    .filter(EntrepriseMode.user_id == user_id, EntrepriseMode.mail_envoye.is_(True),
                            EntrepriseMode.historique.is_(False), EntrepriseMode.mail_envoye_le.isnot(None))
                    .order_by(EntrepriseMode.mail_envoye_le))
        out, vues = [], set()
        for e, m in lignes:
            rel = deja.get(e.id)
            if e.id in vues or (rel is not None and rel.etat != PROPOSEE) or not m.mail_destinataires:
                continue
            c = cas_de(db, user_id, e, m, invalides)
            raison = motif(db, user_id, e, m, aujourd_hui, jours, rel, c)
            if rel is not None and raison not in A_REDIGER:
                continue          # déjà proposée, toujours valable (ou plus relançable : a_programmer l'écarte)
            if rel is None and raison:
                continue
            dest = _destinataire(db, user_id, e, m, invalides)
            envoi = (db.query(Envoi).filter_by(user_id=user_id, entreprise_id=e.id, mode=m.mode)
                       .order_by(Envoi.envoye_le.desc()).first())
            vues.add(e.id)
            out.append({"entreprise_id": e.id, "mode": m.mode, "nom": nom_retenu(e)[0][:80],
                        "destinataire": dest, "envoye_le": depuis_base(m.mail_envoye_le),
                        "message_id": envoi.message_id if envoi else "", "cas": c.cas,
                        "reponse_le": c.reponse_le, "extrait": c.extrait, "periode": c.periode,
                        "relance_id": rel.id if rel is not None else None})
        return out
    finally:
        db.close()


def infos_suivi(user_id: int, couples, maintenant: datetime | None = None) -> dict:
    """Pour le suivi (D283) : {entreprise_id: {"cas", "prevue_le" (AAAA-MM-JJ
    ou ""), "maintenant" (à relancer aujourd'hui), "relance" (état de la
    relance notée, ou "")}} ; couples : (Entreprise, EntrepriseMode)."""
    from collections import defaultdict
    maintenant = maintenant or maintenant_utc()
    aujourd_hui = maintenant.astimezone(fuseau_affichage()).date()
    with SessionLocal() as db:
        reps = defaultdict(list)
        for r in db.query(ReponseMail).filter(ReponseMail.user_id == user_id, ReponseMail.entreprise_id.isnot(None)):
            reps[r.entreprise_id].append(r)
        notees = {r.entreprise_id: r.etat for r in db.query(Relance).filter_by(user_id=user_id)}
        invalides = _invalides(db, user_id)
        out = {}
        for e, m in couples:
            if m.historique or not m.mail_envoye_le:
                continue
            c = cas_de(db, user_id, e, m, invalides, reps.get(e.id, []))
            quand = regle.prevue_le(c, _jour_local(m.mail_envoye_le), config.RELANCE_JOURS)
            notee = notees.get(e.id, "")
            out[e.id] = {"cas": c.cas, "prevue_le": quand.isoformat() if quand and notee in ("", PROPOSEE) else "",
                         "relance": notee,
                         "maintenant": bool(quand and quand <= aujourd_hui and notee in ("", PROPOSEE)
                                            and not motif(db, user_id, e, m, aujourd_hui, c=c))}
        return out


# ─── Brouillon ────────────────────────────────────────────────────────────────
_CONTEXTE = {
    regle.SILENCE: "et n'a pas eu de réponse (au plus un accusé de réception).",
    regle.ETUDE: "et l'entreprise a répondu le {reponse} que la candidature était à l'étude ou transmise "
                 "en interne. Leur phrase : « {extrait} ».",
    regle.PLUS_TARD: "et l'entreprise a répondu le {reponse} de revenir vers elle plus tard. "
                     "Leur phrase : « {extrait} ».",
}
_CONSIGNE = {
    regle.SILENCE: "il rappelle la candidature envoyée à cette date, demande si elle a pu être étudiée et redit "
                   "l'intérêt pour l'entreprise, sans insister.",
    regle.ETUDE: "il remercie pour leur réponse, demande poliment où en est l'étude de la candidature et redit "
                 "l'intérêt pour l'entreprise, sans insister ; il ne dit jamais qu'il n'y a pas eu de réponse.",
    regle.PLUS_TARD: "il rappelle leur message (revenir vers eux à cette période), redit l'intérêt pour "
                     "l'entreprise et demande si une place est maintenant possible, sans insister ; il ne dit "
                     "jamais qu'il n'y a pas eu de réponse.",
}


def messages_relance(nom: str, mode: str, envoye_le: str, profil: dict, interdits=(), cas: str = regle.SILENCE,
                     reponse_le: str = "", extrait: str = "") -> list[dict]:
    """Consigne de la relance, adaptée au cas (D283) : on ne relance pas une
    entreprise qui a répondu comme une entreprise silencieuse."""
    from boite.tri import _identite
    cas = cas if cas in _CONTEXTE else regle.SILENCE
    contexte = _CONTEXTE[cas].format(reponse=reponse_le or "?", extrait=" ".join((extrait or "").split())[:300])
    consigne = (
        f"La personne a envoyé une candidature spontanée ({_MODES_TEXTE.get(mode, mode)}) à l'entreprise "
        f"{nom or 'nom inconnu'} le {envoye_le}, par mail, {contexte}\n\n"
        f"=== CE QUE LE PROFIL DIT DE LA PERSONNE (rien d'autre) ===\n{_identite(profil) or '(vide)'}\n\n"
        f"Écris un mail de relance court (70 mots au plus), poli, à la première personne : {_CONSIGNE[cas]}\n"
        "- aucun fait, outil, diplôme, date ou disponibilité absents du profil ;\n"
        "- ne parle d'aucune pièce jointe ;\n"
        "- commence par « Bonjour, » ;\n"
        "- termine par une formule de politesse et le prénom et nom du profil ;\n"
        "- texte brut, sans objet, sans markdown.\n"
        + (f"\nIMPORTANT : n'emploie aucun de ces termes, absents du profil : {', '.join(interdits)}.\n" if interdits else "")
        + '\nRéponds uniquement avec cet objet JSON : {"texte": "<mail>"}')
    return [{"role": "system", "content": "Tu rédiges des mails en français pour la personne candidate. Tu réponds "
                                          "uniquement par un objet JSON valide, sans texte autour."},
            {"role": "user", "content": consigne}]


def rediger(nom: str, mode: str, envoye_le: datetime, profil: dict, cas: str = regle.SILENCE,
            reponse_le=None, extrait: str = "") -> dict:
    """{"brouillon", "note"} : contrôlé (D221), typographié (D222) ; vide
    avec une note si l'IA invente deux fois ou est en panne."""
    from boite.tri import _lignes_en_phrases
    from shared.anti_invention import inventions, message_refus
    from shared.ia import ErreurIA, appeler_structure
    from shared.schemas_ia import RelanceMail
    from shared.typographie import typographier
    date_txt = f"{envoye_le.astimezone(fuseau_affichage()):%d/%m/%Y}"
    reponse_txt = f"{reponse_le:%d/%m/%Y}" if reponse_le else ""
    identite = " ".join(str(profil.get(k) or "") for k in ("prenom", "nom", "telephone", "email_contact", "ville",
                                                            "etablissement", "disponibilite", "linkedin"))
    source = {"entreprise": nom, "description": f"{nom} {date_txt} {reponse_txt} {extrait} "
                                                f"{_MODES_TEXTE.get(mode, mode)} {identite}",
              "titre": "", "lieu": ""}
    interdits, trouvees = [], []
    for _ in range(2):
        try:
            r = appeler_structure(messages_relance(nom, mode, date_txt, profil, interdits, cas, reponse_txt, extrait),
                                  RelanceMail, usage="reponses", temperature=0.4)
        except ErreurIA as e:
            return {"brouillon": "", "note": f"Brouillon non rédigé : IA indisponible ({type(e).__name__}). "
                                             "Écris la relance à la main."}
        trouvees = inventions(_lignes_en_phrases(r.texte), profil, source)
        if not trouvees:
            return {"brouillon": typographier(r.texte.strip()), "note": ""}
        interdits = [f"« {t['terme']} »" for t in trouvees]
    return {"brouillon": "", "note": message_refus(trouvees).replace("Paragraphe refusé", "Brouillon refusé")
            + " Écris la relance à la main."}


def objet_relance(profil: dict, mode: str) -> str:
    from spontanees.envoi import objet_et_corps
    try:
        objet = objet_et_corps(profil, mode)[0]
    except ErreurUtilisateur:
        objet = ""
    return f"Re: {objet}" if objet else "Relance de ma candidature spontanée"


def proposer(user_id: int, maintenant: datetime | None = None, avec_ia: bool = True, journal=None) -> list[dict]:
    """Note une relance « proposée » (brouillon compris) pour chaque
    candidature à relancer. Rien n'est envoyé. Retourne les nouvelles."""
    from database.profil_db import lire_profil
    nouvelles, profils = [], {}
    for c in eligibles(user_id, maintenant):
        if c["mode"] not in profils:
            profils[c["mode"]] = lire_profil(user_id, mode=c["mode"])
        profil = profils[c["mode"]]
        b = rediger(c["nom"], c["mode"], c["envoye_le"], profil, c["cas"], c["reponse_le"], c["extrait"]) if avec_ia else \
            {"brouillon": "", "note": "Brouillon non rédigé (IA non demandée) : écris la relance à la main."}
        db = SessionLocal()
        try:
            existante = db.query(Relance).filter_by(user_id=user_id, entreprise_id=c["entreprise_id"]).first()
            if existante is not None:
                if existante.id != c["relance_id"] or existante.etat != PROPOSEE:
                    continue   # proposée entre-temps
                # rédigée avant leur réponse (D283) ou avec un nom écarté (D285) : rédigée à nouveau
                existante.mode, existante.destinataire = c["mode"], c["destinataire"]
                existante.objet = objet_relance(profil, c["mode"])[:300]
                existante.brouillon, existante.brouillon_note = b["brouillon"], b["note"]
                existante.propose_le = maintenant_utc()
                db.commit()
                nouvelles.append({**c, "id": existante.id})
                if journal:
                    journal(f"  🔁 relance rédigée à nouveau après leur réponse : {c['nom']} [{c['mode']}]")
                continue
            rel = Relance(user_id=user_id, entreprise_id=c["entreprise_id"], mode=c["mode"],
                          destinataire=c["destinataire"], objet=objet_relance(profil, c["mode"])[:300],
                          brouillon=b["brouillon"], brouillon_note=b["note"], etat=PROPOSEE,
                          propose_le=maintenant_utc())
            db.add(rel)
            db.commit()
            nouvelles.append({**c, "id": rel.id})
        finally:
            db.close()
        if journal:
            journal(f"  🔁 relance proposée : {c['nom']} [{c['mode']}] → {c['destinataire']}")
    return nouvelles


# ─── Interface ────────────────────────────────────────────────────────────────
def a_programmer(user_id: int, mode: str, maintenant: datetime | None = None) -> list[dict]:
    """Relances du mode pour la liste de l'envoi programmé (D280) : proposées,
    brouillon écrit, candidature toujours à relancer selon son cas (D283),
    brouillon rédigé après leur dernière réponse. Ordre (D283) : celles qui
    ont dit étudier la candidature (ou de revenir), puis les silencieuses, de
    la plus ancienne candidature à la plus récente. Éléments de
    la liste du jour : {"id": "r<id>", "relance", "entreprise_id", "nom", "adresses"}."""
    aujourd_hui = (maintenant or maintenant_utc()).astimezone(fuseau_affichage()).date()
    with SessionLocal() as db:
        out = []
        for rel, e in (db.query(Relance, Entreprise).join(Entreprise, Entreprise.id == Relance.entreprise_id)
                       .filter(Relance.user_id == user_id, Relance.mode == mode, Relance.etat == PROPOSEE)
                       .order_by(Relance.propose_le)):
            m = db.query(EntrepriseMode).filter_by(user_id=user_id, entreprise_id=e.id, mode=mode).first()
            if not (rel.brouillon or "").strip() or m is None:
                continue
            c = cas_de(db, user_id, e, m)
            if motif(db, user_id, e, m, aujourd_hui, rel=rel, c=c):
                continue
            out.append(({regle.ETUDE: 0, regle.PLUS_TARD: 1}.get(c.cas, 2), str(m.mail_envoye_le or ""), rel.id,
                        {"id": f"r{rel.id}", "relance": rel.id, "entreprise_id": e.id, "cas": c.cas,
                         "nom": (e.nom_commercial or e.nom or "?")[:50], "adresses": [rel.destinataire]}))
        return [x for *_, x in sorted(out, key=lambda t: t[:3])]


def envoyer_programmee(user_id: int, relance_id: int) -> str:
    """Envoi programmé d'une relance validée (D280), avec son brouillon.
    Mode essai du compte : elle part vers ma propre adresse et rien n'est
    noté (relances.envoyer) ; elle reste proposée.
    Issue : "envoye", "incertain" (connexion coupée pendant l'envoi : notée
    incertaine, comptée dans le plafond, jamais renvoyée), "ecarte" (plus
    lieu d'être). Lève PlafondAtteint, ou smtp.ErreurSmtp (passagère avant
    l'envoi : à reprendre ; définitive : échec)."""
    from database.compte_envoi_db import reserver_envoi
    from shared import smtp
    from shared.compte_envoi import _compte_complet
    essai = bool(_compte_complet(user_id).get("mode_test"))   # mode essai : jamais notée faite, ni incertaine
    with SessionLocal() as db:
        rel = db.query(Relance).filter_by(user_id=user_id, id=relance_id).first()
        texte = rel.brouillon if rel is not None else ""
    try:
        envoyer(user_id, relance_id, texte)
    except PlafondAtteint:
        raise
    except ErreurUtilisateur:
        return "ecarte"
    except smtp.ErreurSmtp as e:
        if not (e.passagere and e.etape == "envoi"):
            raise
        if essai:
            return "incertain"
        reserver_envoi(user_id, config.PLAFOND_ENVOIS_JOUR)          # il a pu partir : compté
        with SessionLocal() as db:
            rel = db.query(Relance).filter_by(user_id=user_id, id=relance_id).first()
            if rel is not None and rel.etat == PROPOSEE:
                rel.etat = INCERTAINE
                db.commit()
        return "incertain"
    return "envoye"


def envoyer(user_id: int, relance_id: int, texte: str) -> dict:
    """Envoie la relance validée dans l'envoi programmé. Revérifie d'abord qu'elle a encore
    lieu d'être (statut, réponse reçue entre-temps, adresse invalidée).
    Mode test du compte : le mail part vers ma propre adresse et rien n'est
    noté. Lève ErreurUtilisateur (refus) ou smtp.ErreurSmtp."""
    from database.boite_db import enregistrer_envoi
    from database.compte_envoi_db import liberer_envoi, reserver_envoi
    from shared import smtp
    from shared.compte_envoi import _compte_complet
    from spontanees.envoi import objet_test
    texte = (texte or "").strip()
    if not texte:
        raise ErreurUtilisateur("Le brouillon est vide : écris la relance avant de l'envoyer.")
    db = SessionLocal()
    try:
        rel = db.query(Relance).filter_by(user_id=user_id, id=relance_id).first()
        if rel is None or rel.etat != PROPOSEE:
            raise ErreurUtilisateur("Relance introuvable, déjà envoyée ou écartée.")
        m = db.query(EntrepriseMode).filter_by(user_id=user_id, entreprise_id=rel.entreprise_id, mode=rel.mode).first()
        if m is None or (m.statut_suivi or "envoye") not in STATUTS_RELANCABLES:
            raise ErreurUtilisateur("Le statut de la candidature a changé : relance annulée.")
        aujourd_hui = maintenant_utc().astimezone(fuseau_affichage()).date()
        if raison := motif(db, user_id, db.get(Entreprise, rel.entreprise_id), m, aujourd_hui, rel=rel):
            raise ErreurUtilisateur(f"Relance annulée : {raison}.")
        if db.query(EtatAdresse.id).filter_by(user_id=user_id, email=rel.destinataire, etat="invalide").first():
            raise ErreurUtilisateur(f"Relance annulée : {rel.destinataire} est invalide.")
        envoi = (db.query(Envoi).filter_by(user_id=user_id, entreprise_id=rel.entreprise_id, mode=rel.mode)
                   .order_by(Envoi.envoye_le.desc()).first())
        destinataire, objet, mode = rel.destinataire, rel.objet, rel.mode
        cite = envoi.message_id if envoi else ""
    finally:
        db.close()

    compte = _compte_complet(user_id)
    test = bool(compte.get("mode_test"))
    from spontanees.envoi import verifier_dns
    if raison := verifier_dns(user_id, [destinataire], noter=not test, log=lambda m: None).get(destinataire):
        from shared.verif_mx import libelle
        raise ErreurUtilisateur(f"Relance annulée : {destinataire}, {libelle(raison)}.")   # DNS, D252
    vers = [compte["adresse"]] if test else [destinataire]
    jour = reserver_envoi(user_id, config.PLAFOND_ENVOIS_JOUR)
    if jour is None:
        raise PlafondAtteint("Plafond de mails du jour atteint : relance à envoyer demain.")
    message = smtp.construire_message(compte, vers, objet_test(objet, [destinataire]) if test else objet, texte)
    if cite:   # dans le fil de la candidature
        message["In-Reply-To"] = message["References"] = cite
    try:
        smtp.envoyer_message(compte, message, vers)
    except smtp.ErreurSmtp:
        liberer_envoi(user_id, jour)
        raise
    if test:
        return {"ok": True, "message": f"Mode test : relance envoyée à {compte['adresse']}, rien n'est noté."}

    db = SessionLocal()
    try:
        maintenant = maintenant_utc()
        rel = db.get(Relance, relance_id)
        rel.etat, rel.brouillon, rel.message_id, rel.envoyee_le = ENVOYEE, texte, str(message["Message-ID"]), maintenant
        m = db.query(EntrepriseMode).filter_by(user_id=user_id, entreprise_id=rel.entreprise_id, mode=mode).first()
        ancien = m.statut_suivi or "envoye"
        if ancien in STATUTS_RELANCABLES:
            m.statut_suivi = "relancee"
            db.add(HistoriqueStatut(user_id=user_id, entreprise_id=rel.entreprise_id, mode=mode, ancien=ancien,
                                    nouveau="relancee", source="relance", le=maintenant))
        # Noté comme un envoi : une réponse à la relance se rattache par son Message-ID (D229)
        enregistrer_envoi(user_id, rel.entreprise_id, mode, rel.message_id, [destinataire], maintenant,
                          origine="relance", db=db)
        db.commit()
    finally:
        db.close()
    return {"ok": True, "message": f"Relance envoyée à {destinataire}."}
