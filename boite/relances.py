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

Le texte est l'un des trois textes fixes de son cas (D285) : sans réponse,
candidature à l'étude, « revenez plus tard ». Ni l'objet ni le texte ne
citent l'entreprise ; ils citent la recherche du profil du mode et sont
signés comme le mail de candidature. Une relance déjà notée est remise au
texte de son cas quand elle est proposée dans la liste du jour (a_programmer)
et juste avant son envoi. Rien ne part sans validation : envoyer() n'est appelée que par
l'envoi programmé (envoyer_programmee, relance cochée dans la liste du jour,
D280), jamais par le relevé ni la campagne ; plus d'envoi depuis le suivi (D282).
"""

import re
from datetime import datetime

from database.connexion import SessionLocal
from database.dates import depuis_base, fuseau_affichage, maintenant_utc
from database.models import Entreprise, EntrepriseMode, EtatAdresse, Envoi, HistoriqueStatut, Relance, ReponseMail
from boite import regle_relance as regle
from shared import config
from shared.erreurs import ErreurUtilisateur
from shared.validation_emails import refus_avant_envoi
from spontanees.noms_entreprise import nom_montre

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
    une, sinon la meilleure de celles à qui la candidature est partie, selon
    la règle de rang du choix du destinataire (cle_de_rang, D292), jamais la
    dernière de la liste. "" s'il n'en reste aucune à viser d'office :
    invalides, régionales, étrangères ou techniques non validées à la main."""
    from shared.destinataire import choisir, confirmees_de, donnees_de, permises_de
    from shared.validation_emails import mot_ecarte, site_verifie
    extra = e.extra or {}
    donnees, permises = donnees_de(extra), permises_de(extra)
    envoyees = [a for a in _envoyees(m) if a in permises or not mot_ecarte(a)]
    candidates = [a for a in [*sorted(donnees), *envoyees] if a not in invalides]
    return choisir(candidates, extra.get("destinataire_choisi"), confirmees_de(extra), donnees,
                   domaine_site=site_verifie({"site_verifie": extra.get("site_verifie")}), permises=permises)["adresse"] or ""


def _envoyees(m: EntrepriseMode) -> list[str]:
    return [a.strip().lower() for a in m.mail_destinataires or [] if a and a.strip()]


def _toutes_invalides(e: Entreprise, m: EntrepriseMode, invalides: set[str]) -> bool:
    """Plus aucune adresse qui reçoive : ni une envoyée, ni une donnée."""
    from shared.destinataire import donnees_de
    return all(a in invalides for a in {*_envoyees(m), *donnees_de(e.extra)})


def _invalides(db, user_id: int) -> set[str]:
    return {a for (a,) in db.query(EtatAdresse.email).filter_by(user_id=user_id, etat="invalide")}


def cas_de(db, user_id: int, e: Entreprise, m: EntrepriseMode, invalides: set[str] | None = None,
           reponses: list | None = None) -> regle.Cas:
    """Cas de relance de la candidature (D283), tous modes de l'entreprise."""
    if reponses is None:
        reponses = db.query(ReponseMail).filter_by(user_id=user_id, entreprise_id=e.id).all()
    invalides = _invalides(db, user_id) if invalides is None else invalides
    invalide = _toutes_invalides(e, m, invalides)
    return regle.calculer(m.statut_suivi or "envoye", reponses, invalide, _jour_local)


RAISON_ADRESSE_A_LA_MAIN = ("adresse hors du domaine du site de l'entreprise, jamais validée à la main : "
                            "relance à faire toi-même depuis Gmail si tu la juges sûre")
RAISON_ADRESSE_RESERVEE = ("adresse d'une autre région, d'un autre pays ou d'un autre service, jamais validée à la "
                           "main : relance à faire toi-même depuis Gmail si tu la juges sûre")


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
        return "brouillon rédigé avant leur réponse"
    # Dernier contrôle (D290), revu aussi juste avant le mail (envoyer) : un webmail ou une
    # adresse hors du domaine du site vérifié ne reçoit une relance que validé à la main
    dest = _destinataire(db, user_id, e, m, _invalides(db, user_id))
    if not dest:
        return RAISON_ADRESSE_RESERVEE
    if refus_avant_envoi(dest, {k: (e.extra or {}).get(k) for k in
                                         ("validation_emails", "emails_lba", "site_verifie")}):
        return RAISON_ADRESSE_A_LA_MAIN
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
            if rel is not None and raison != "brouillon rédigé avant leur réponse":
                continue          # déjà proposée, toujours valable (ou plus relançable : a_programmer l'écarte)
            if rel is None and raison:
                continue
            dest = _destinataire(db, user_id, e, m, invalides)
            envoi = (db.query(Envoi).filter_by(user_id=user_id, entreprise_id=e.id, mode=m.mode)
                       .order_by(Envoi.envoye_le.desc()).first())
            vues.add(e.id)
            out.append({"entreprise_id": e.id, "mode": m.mode, "nom": (nom_montre(e) or "?")[:80],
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


# ─── Texte (D285) : trois textes fixes, sans nom d'entreprise ───────────────
TEXTES = {
    regle.SILENCE: """\
Bonjour,

Je me permets de revenir vers vous au sujet de ma candidature spontanée pour {demande}, envoyée le {envoi}.

Ma recherche est toujours en cours et votre entreprise m'intéresse. Vous trouverez à nouveau mon CV en pièce jointe.

Je reste disponible pour un échange.

Cordialement,
""",
    regle.ETUDE: """\
Bonjour,

Merci pour votre réponse au sujet de ma candidature pour {demande}.

Avez-vous pu avancer sur votre décision ? Je suis toujours disponible et peux vous transmettre tout document utile.

Cordialement,
""",
    regle.PLUS_TARD: """\
Bonjour,

Vous m'aviez proposé de vous recontacter à cette période au sujet de ma candidature pour {demande}.

Ma recherche est toujours en cours. Auriez-vous désormais une possibilité ? Vous trouverez à nouveau mon CV en pièce jointe.

Cordialement,
""",
}
DEMANDE = {"alternance": "un contrat en alternance", "job": "un emploi"}


def demande_du_mode(mode: str, profil: dict) -> str:
    """[recherche] des textes (D288) : « un stage du 8 février au 18 avril
    2027 » (les dates du profil, comme l'objet des candidatures ; sans durée
    calculée), « un contrat en alternance », « un emploi ». Stage sans dates
    lisibles : « un stage », plutôt qu'un trou dans le texte."""
    from shared.stage import MOIS, date_en_lettres, lire_date
    if mode != "stage":
        return DEMANDE.get(mode, "un emploi")
    try:
        debut, fin = lire_date(profil.get("date_debut")), lire_date(profil.get("date_fin"))
    except ErreurUtilisateur:
        debut = fin = None
    if not (debut and fin):
        return "un stage"
    jour = "1er" if debut.day == 1 else str(debut.day)
    debut_txt = f"{jour} {MOIS[debut.month - 1]}" if debut.year == fin.year else date_en_lettres(debut)
    return f"un stage du {debut_txt} au {date_en_lettres(fin)}"


def texte_relance(cas: str, mode: str, profil: dict, envoye_le: datetime | None) -> str:
    """Texte fixe du cas (D285, définitif D288), rempli avec le profil du
    mode et signé comme le mail de candidature (prénom et nom, téléphone, email)."""
    from shared.stage import date_en_lettres
    from shared.typographie import typographier
    envoi = date_en_lettres(envoye_le.astimezone(fuseau_affichage()).date()) if envoye_le else ""
    trame = TEXTES.get(cas, TEXTES[regle.SILENCE])
    if not envoi:
        trame = trame.replace(", envoyée le {envoi}", "")
    nom = f"{profil.get('prenom') or ''} {profil.get('nom') or ''}".strip()
    signature = [x for x in (nom, (profil.get("telephone") or "").strip(), (profil.get("email") or "").strip()) if x]
    return typographier(trame.replace("{demande}", demande_du_mode(mode, profil)).replace("{envoi}", envoi)
                        + "\n".join(signature))


_CV = re.compile(r"(?<![a-z])cv(?![a-z])", re.IGNORECASE)


def cv_du_mode(profil: dict) -> list[tuple[str, bytes]]:
    """Le CV joint à la relance (D288) : la pièce jointe du profil du mode
    dont le nom contient « CV » (le premier), lue sur le disque ; [] sinon."""
    from spontanees.envoi import charger_pieces_jointes
    cv = [pj for pj in profil.get("pieces_jointes") or [] if _CV.search(str(pj.get("nom") or pj.get("fichier") or ""))]
    return charger_pieces_jointes(cv[:1], log_fn=lambda m: None)


def objet_relance(profil: dict, mode: str) -> str:
    from spontanees.envoi import objet_et_corps
    try:
        objet = objet_et_corps(profil, mode)[0]
    except ErreurUtilisateur:
        objet = ""
    return f"Re: {objet}" if objet else "Relance de ma candidature spontanée"


def proposer(user_id: int, maintenant: datetime | None = None, journal=None) -> list[dict]:
    """Note une relance « proposée » (brouillon compris) pour chaque
    candidature à relancer. Rien n'est envoyé. Retourne les nouvelles."""
    from database.profil_db import lire_profil
    nouvelles, profils = [], {}
    for c in eligibles(user_id, maintenant):
        if c["mode"] not in profils:
            profils[c["mode"]] = lire_profil(user_id, mode=c["mode"])
        profil = profils[c["mode"]]
        b = {"brouillon": texte_relance(c["cas"], c["mode"], profil, c["envoye_le"]), "note": ""}
        db = SessionLocal()
        try:
            existante = db.query(Relance).filter_by(user_id=user_id, entreprise_id=c["entreprise_id"]).first()
            if existante is not None:
                if existante.id != c["relance_id"] or existante.etat != PROPOSEE:
                    continue   # proposée entre-temps
                # rédigée avant leur réponse : rédigée à nouveau pour le nouveau cas (D283)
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
    candidature toujours à relancer selon son cas (D283), notées après leur
    dernière réponse ; chacune remise au texte fixe de son cas (D285). Ordre (D283) : celles qui
    ont dit étudier la candidature (ou de revenir), puis les silencieuses, de
    la plus ancienne candidature à la plus récente. Éléments de
    la liste du jour : {"id": "r<id>", "relance", "entreprise_id", "nom", "adresses"}."""
    from database.profil_db import lire_profil
    aujourd_hui = (maintenant or maintenant_utc()).astimezone(fuseau_affichage()).date()
    profil = None
    with SessionLocal() as db:
        out = []
        for rel, e in (db.query(Relance, Entreprise).join(Entreprise, Entreprise.id == Relance.entreprise_id)
                       .filter(Relance.user_id == user_id, Relance.mode == mode, Relance.etat == PROPOSEE)
                       .order_by(Relance.propose_le)):
            m = db.query(EntrepriseMode).filter_by(user_id=user_id, entreprise_id=e.id, mode=mode).first()
            if m is None:
                continue
            c = cas_de(db, user_id, e, m)
            if motif(db, user_id, e, m, aujourd_hui, rel=rel, c=c):
                continue
            profil = profil if profil is not None else lire_profil(user_id, mode=mode)
            _au_texte(rel, c.cas, m, profil)
            _a_la_bonne_adresse(db, rel, e, m)
            out.append(({regle.ETUDE: 0, regle.PLUS_TARD: 1}.get(c.cas, 2), str(m.mail_envoye_le or ""), rel.id,
                        {"id": f"r{rel.id}", "relance": rel.id, "entreprise_id": e.id, "cas": c.cas,
                         "nom": (nom_montre(e) or "?")[:50], "adresses": [rel.destinataire]}))
        db.commit()
        return [x for *_, x in sorted(out, key=lambda t: t[:3])]


def _au_texte(rel: Relance, cas: str, m: EntrepriseMode, profil: dict) -> None:
    """Remet la relance au texte fixe de son cas et à l'objet du profil
    (D285) : les brouillons écrits par l'IA, qui pouvaient citer un ancien
    nom, sont refaits au moment où ils sont proposés."""
    texte, objet = texte_relance(cas, rel.mode, profil, depuis_base(m.mail_envoye_le)), objet_relance(profil, rel.mode)[:300]
    if (rel.brouillon, rel.objet, rel.brouillon_note) != (texte, objet, ""):
        rel.brouillon, rel.objet, rel.brouillon_note = texte, objet, ""


def _a_la_bonne_adresse(db, rel: Relance, e: Entreprise, m: EntrepriseMode) -> None:
    """Relance proposée avant D292, vers la dernière adresse de la liste :
    remise à la meilleure, au moment où elle est proposée ou envoyée."""
    dest = _destinataire(db, rel.user_id, e, m, _invalides(db, rel.user_id))
    if dest and dest != rel.destinataire:
        rel.destinataire = dest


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
    from database.profil_db import lire_profil
    with SessionLocal() as db:
        rel = db.query(Relance).filter_by(user_id=user_id, id=relance_id).first()
        m = rel and db.query(EntrepriseMode).filter_by(user_id=user_id, entreprise_id=rel.entreprise_id,
                                                       mode=rel.mode).first()
        e = rel and db.get(Entreprise, rel.entreprise_id)
        if rel is not None and rel.etat == PROPOSEE and m is not None and e is not None:
            _au_texte(rel, cas_de(db, user_id, e, m).cas, m, lire_profil(user_id, mode=rel.mode))   # D285
            _a_la_bonne_adresse(db, rel, e, m)
            db.commit()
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
    # CV du mode joint (D288) ; le texte l'annonce : sans CV dans le profil, rien ne part
    from database.profil_db import lire_profil
    pieces = cv_du_mode(lire_profil(user_id, mode=mode))
    if not pieces and "pièce jointe" in texte:
        raise ErreurUtilisateur("Relance non envoyée : aucun CV dans les pièces jointes du profil "
                                f"{mode} (un fichier dont le nom contient « CV »).")
    vers = [compte["adresse"]] if test else [destinataire]
    jour = reserver_envoi(user_id, config.PLAFOND_ENVOIS_JOUR)
    if jour is None:
        raise PlafondAtteint("Plafond de mails du jour atteint : relance à envoyer demain.")
    message = smtp.construire_message(compte, vers, objet_test(objet, [destinataire]) if test else objet, texte,
                                      pieces)
    if cite:   # dans le fil de la candidature : son Message-ID, et l'objet « Re: » du sien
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
