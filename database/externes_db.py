"""
database/externes_db.py
=======================
Candidatures faites hors de l'application (D269) : propositions du relevé
(accusés, mails « Chasseur/À rattacher »), confirmées ou ignorées dans
« À faire » du suivi ; rien n'est créé sans confirmation.

Une candidature externe vit là où vivent les candidatures que suit la
boîte : une entreprise (créée, ou retrouvée par son nom) et sa ligne du
mode, « envoyée » à la date du mail, sans destinataire (jamais de relance
par mail), note NOTE_EXTERNE, plateforme et poste. Le mail confirmé y est
rattaché (réponse, ou envoi d'archive pour un mail que j'ai écrit) : les
réponses suivantes de la même plateforme et de la même entreprise s'y
rattachent au relevé (boite.rattachement), et le rangement Gmail le range.
"""

import re
import unicodedata

from spontanees.noms_entreprise import nom_montre
from database.connexion import SessionLocal
from database.dates import depuis_base, en_texte, fuseau_affichage, maintenant_utc
from database.models import Entreprise, EntrepriseMode, Envoi, HistoriqueStatut, PropositionExterne, ReponseMail

NOTE_EXTERNE = "Candidature externe"
NOTE_SITE = "Candidature sur le site"
NOTES_HORS_APPLICATION = (NOTE_EXTERNE, NOTE_SITE)
ORIGINES = {"accuse": "Accusé de réception ou suite de candidature", "a_rattacher": "Libellé « À rattacher »"}


def cle_nom(nom: str) -> str:
    """Nom comparable : minuscules, sans accents ni ponctuation ni forme juridique."""
    t = unicodedata.normalize("NFKD", nom or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"\b(sas|sasu|sa|sarl|eurl|groupe|group|france|inc|ltd|gmbh)\b", " ", t)
    return re.sub(r"[^a-z0-9]", "", t)


def memes_noms(a: str, b: str) -> bool:
    """Même entreprise d'après le nom : égaux, ou l'un contient l'autre (4 caractères au moins)."""
    ka, kb = cle_nom(a), cle_nom(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    court, long_ = sorted((ka, kb), key=len)
    return len(court) >= 4 and court in long_


# ─── Propositions ─────────────────────────────────────────────────────────────
def message_ids(user_id: int) -> set[str]:
    with SessionLocal() as db:
        return {m for (m,) in db.query(PropositionExterne.message_id).filter_by(user_id=user_id)}


CHAMPS = ("origine", "recu_le", "expediteur", "nom_expediteur", "destinataires", "objet", "type_mail", "texte",
          "plateforme", "entreprise", "poste", "mode", "categorie", "justification", "raison_a_trier", "statut_propose")


def noter_propositions(user_id: int, propositions: list[dict]) -> int:
    """Propositions nouvelles notées (un Message-ID déjà noté est ignoré). Retourne leur nombre."""
    if not propositions:
        return 0
    with SessionLocal() as db:
        deja = {m for (m,) in db.query(PropositionExterne.message_id).filter_by(user_id=user_id)}
        n = 0
        for p in propositions:
            if p["message_id"] in deja:
                continue
            valeurs = {k: p.get(k) for k in CHAMPS if p.get(k) is not None}
            valeurs["entreprise"] = (valeurs.get("entreprise") or "")[:300]
            valeurs["poste"] = (valeurs.get("poste") or "")[:300]
            db.add(PropositionExterne(user_id=user_id, message_id=p["message_id"], cree_le=maintenant_utc(), **valeurs))
            deja.add(p["message_id"])
            n += 1
        db.commit()
        return n


def _iso(quand) -> str:
    """Instant en ISO, heure d'affichage (D282 : l'interface l'écrit lisiblement)."""
    dt = depuis_base(quand)
    return dt.astimezone(fuseau_affichage()).isoformat() if dt else ""


def _vers_dict(p: PropositionExterne) -> dict:
    return {"id": p.id, "origine": p.origine, "origine_texte": ORIGINES.get(p.origine, p.origine),
            "recu_le": _iso(p.recu_le), "expediteur": p.expediteur, "nom_expediteur": p.nom_expediteur,
            "destinataires": list(p.destinataires or []), "objet": p.objet, "ecrit_par_moi": p.type_mail == "envoye",
            "plateforme": p.plateforme, "entreprise": p.entreprise, "poste": p.poste, "mode": p.mode,
            "categorie": p.categorie, "justification": p.justification, "raison_a_trier": p.raison_a_trier,
            "statut_propose": p.statut_propose, "etat": p.etat}


def lire_propositions(user_id: int) -> dict:
    """Propositions à traiter (les plus récentes d'abord) et candidatures
    existantes auxquelles rattacher un mail (tous modes)."""
    with SessionLocal() as db:
        props = (db.query(PropositionExterne).filter_by(user_id=user_id, etat="a_traiter")
                   .order_by(PropositionExterne.recu_le.desc()).all())
        lignes = (db.query(Entreprise, EntrepriseMode)
                    .join(EntrepriseMode, EntrepriseMode.entreprise_id == Entreprise.id)
                    .filter(EntrepriseMode.user_id == user_id, EntrepriseMode.mail_envoye.is_(True))
                    .order_by(Entreprise.nom_commercial).all())
        existantes = [{"entreprise_id": e.id, "mode": m.mode, "nom": nom_montre(e) or "?",
                       "poste": m.poste or "", "envoye_le": en_texte(m.mail_envoye_le, "%d/%m/%Y")}
                      for e, m in lignes]
        return {"propositions": [_vers_dict(p) for p in props], "existantes": existantes}


def ignorer(user_id: int, proposition_id: int) -> bool:
    with SessionLocal() as db:
        p = db.query(PropositionExterne).filter_by(user_id=user_id, id=proposition_id, etat="a_traiter").first()
        if p is None:
            return False
        p.etat, p.traitee_le = "ignoree", maintenant_utc()
        db.commit()
        return True


def _entreprise_par_nom(db, user_id: int, nom: str) -> Entreprise | None:
    cle = cle_nom(nom)
    if not cle:
        return None
    for e in db.query(Entreprise).filter_by(user_id=user_id):
        if cle_nom(e.nom_commercial) == cle:
            return e
    return None


def _changer_statut(db, user_id: int, m: EntrepriseMode, statut: str, reponse_id: int | None):
    ancien = m.statut_suivi or "envoye"
    if statut and statut != ancien:
        m.statut_suivi = statut
        db.add(HistoriqueStatut(user_id=user_id, entreprise_id=m.entreprise_id, mode=m.mode, ancien=ancien,
                                nouveau=statut, source="manuel", reponse_id=reponse_id, le=maintenant_utc()))


def confirmer(user_id: int, proposition_id: int, *, entreprise: str = "", poste: str = "", mode: str = "",
              statut: str = "", entreprise_id: int | None = None, lien: str = "") -> dict:
    """Crée la candidature (ou rattache à une existante : entreprise_id et
    mode), puis y rattache le mail. Lève ValueError (message affichable)."""
    from database.suivi_db import STATUTS_SUIVI
    from shared.modes import MODES
    if mode not in MODES:
        raise ValueError("Mode inconnu.")
    if statut and statut not in STATUTS_SUIVI:
        raise ValueError("Statut inconnu.")
    with SessionLocal() as db:
        p = db.query(PropositionExterne).filter_by(user_id=user_id, id=proposition_id, etat="a_traiter").first()
        if p is None:
            raise ValueError("Proposition introuvable ou déjà traitée.")
        if db.query(ReponseMail).filter_by(user_id=user_id, message_id=p.message_id).first() or \
                db.query(Envoi).filter_by(user_id=user_id, message_id=p.message_id).first():
            raise ValueError("Ce mail est déjà rattaché à une candidature.")
        recu = depuis_base(p.recu_le)
        cree = False
        if entreprise_id is not None:              # rattacher à une candidature existante
            m = db.query(EntrepriseMode).filter_by(user_id=user_id, entreprise_id=entreprise_id, mode=mode,
                                                   mail_envoye=True).first()
            if m is None:
                raise ValueError("Candidature introuvable.")
            e = db.get(Entreprise, entreprise_id)
        else:                                      # créer (ou retrouver l'entreprise par son nom)
            nom = " ".join((entreprise or "").split())[:300]
            if not nom:
                raise ValueError("Nom de l'entreprise manquant.")
            e = _entreprise_par_nom(db, user_id, nom)
            if e is None:
                e = Entreprise(user_id=user_id, nom_commercial=nom, sources=[], extra={"externe": True})
                db.add(e)
                db.flush()
            m = db.query(EntrepriseMode).filter_by(user_id=user_id, entreprise_id=e.id, mode=mode).first()
            if m is None:
                m = EntrepriseMode(user_id=user_id, entreprise_id=e.id, mode=mode, statut_suivi="envoye")
                db.add(m)
            if not m.mail_envoye:                  # nouvelle candidature, hors de l'application
                m.mail_envoye, m.mail_envoye_le, m.mail_destinataires = True, recu, []
                m.mail_note, m.statut_suivi = NOTE_EXTERNE, "envoye"
                m.plateforme, m.poste = (p.plateforme or "")[:60], " ".join((poste or "").split())[:300]
                m.lien_candidature = (lien or "").strip()[:2000]
                cree = True
            db.flush()
        reponse_id = None
        if p.type_mail == "envoye":                # mail que j'ai écrit : envoi d'archive (Message-ID)
            db.add(Envoi(user_id=user_id, entreprise_id=e.id, mode=mode, message_id=p.message_id,
                         destinataires=list(p.destinataires or []), envoye_le=recu, origine="archive"))
        else:
            r = ReponseMail(user_id=user_id, message_id=p.message_id, entreprise_id=e.id, mode=mode, recu_le=recu,
                            expediteur=p.expediteur, objet=p.objet,
                            type="humaine" if p.type_mail == "humaine" else "automatique",
                            categorie=p.categorie if p.type_mail == "humaine" else "",
                            justification=p.justification, texte=p.texte, etat="traitee",
                            statut_avant=m.statut_suivi or "envoye", statut_apres=statut or (m.statut_suivi or "envoye"),
                            note_le=maintenant_utc())
            db.add(r)
            db.flush()
            reponse_id = r.id
        _changer_statut(db, user_id, m, statut, reponse_id)
        p.etat, p.traitee_le, p.entreprise_id = "confirmee", maintenant_utc(), e.id
        db.commit()
        return {"entreprise_id": e.id, "mode": mode, "cree": cree, "statut": m.statut_suivi}


# ─── Libellé « À rattacher » retiré après traitement ─────────────────────────
def libelles_a_retirer(user_id: int) -> list[str]:
    with SessionLocal() as db:
        return [m for (m,) in db.query(PropositionExterne.message_id).filter(
            PropositionExterne.user_id == user_id, PropositionExterne.origine == "a_rattacher",
            PropositionExterne.etat != "a_traiter", PropositionExterne.libelle_retire_le.is_(None))]


def noter_libelles_retires(user_id: int, message_ids_: list[str], quand):
    with SessionLocal() as db:
        for p in db.query(PropositionExterne).filter(PropositionExterne.user_id == user_id,
                                                     PropositionExterne.message_id.in_(message_ids_)):
            p.libelle_retire_le = quand
        db.commit()


# ─── « J'ai postulé » sur une entreprise (D269) ──────────────────────────────
def marquer_postule(user_id: int, entreprise_id: int, instant, lien: str = "", mode: str = "stage") -> bool:
    """L'entreprise du mode passe « Envoyée » à instant (UTC), sans mail ni
    destinataire, note NOTE_SITE, lien facultatif. False si elle n'est pas
    dans le mode ou déjà envoyée."""
    with SessionLocal() as db:
        m = db.query(EntrepriseMode).filter_by(user_id=user_id, entreprise_id=entreprise_id, mode=mode).first()
        if m is None or m.mail_envoye:
            return False
        m.mail_envoye, m.mail_envoye_le, m.mail_destinataires = True, instant, []
        m.statut_suivi, m.mail_note, m.lien_candidature = "envoye", NOTE_SITE, (lien or "").strip()[:2000]
        db.commit()
        return True
