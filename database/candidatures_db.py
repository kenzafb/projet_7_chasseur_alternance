"""
database/candidatures_db.py
===========================
Couche d'accès aux candidatures EN BASE, par utilisateur.

Remplace charger_candidatures() / sauvegarder_candidatures() qui lisaient
le fichier JSON global. Même format de sortie (liste de dicts avec les mêmes
clés que l'ancien JSON) → le reste du code n'a pas à changer.

Mapping important : en base la clé métier s'appelle ref_offre ; côté app
elle est attendue sous le nom "id" (les routes font c["id"] == body.id).
"""

from database.connexion import SessionLocal
from database.dates import JOUR, depuis_base, en_texte, vers_utc
from database.insertion import inserer_ou_ignorer
from database.models import Candidature
from offres.pages_lba import lien_invente, page_offre
from shared.geo import lieu_enregistre
from shared.liens import lien_http
from shared.marques import etiquettes
from shared.offres import entreprise_connue


# Colonnes simples de la table (hors id technique, user_id, et ref_offre)
_CHAMPS = [
    "titre", "entreprise", "lieu", "zone", "domaine", "lien", "source",
    "description", "score", "verdict", "eligible", "points_forts",
    "points_faibles", "resume_analyse", "lettre", "email_candidature",
    "objet_email", "statut", "raison_archivage", "date_trouvee", "date_candidature", "notes", "vue",
    "marques", "code_rome", "hors_sujet_car", "latitude", "longitude", "precision_lieu",
    "lien_candidature",
]
# Colonnes DateTime, échangées avec l'app sous forme "AAAA-MM-JJ"
_DATES = {"date_trouvee", "date_candidature"}


def _ecrire(c: Candidature, champ: str, valeur):
    setattr(c, champ, vers_utc(valeur) if champ in _DATES else valeur)


def candidature_vers_dict(c: Candidature) -> dict:
    """Transforme une ligne de base en dict au format de l'ancien JSON."""
    d = {champ: getattr(c, champ) for champ in _CHAMPS}
    # Instant complet (ISO, UTC) : « Nouvelle » depuis la dernière visite des Offres (D287)
    trouvee = depuis_base(c.date_trouvee)
    d["trouvee_le"] = trouvee.isoformat() if trouvee else ""
    for champ in _DATES:
        d[champ] = en_texte(d[champ], JOUR)
    d["id"] = c.ref_offre          # la clé "id" attendue par l'app = ref_offre
    # Ancien lien LBA inventé (/emploi/<id>, D128) : ni affiché ni proposé
    # Lien non http(s) déjà en base (D132) ou ancien lien LBA inventé (D128) : rien
    d["lien"] = lien_http(d.get("lien"))
    if lien_invente(d.get("lien")):
        d["lien"] = ""
    # Page de candidature sur La Bonne Alternance, ou "" (D129)
    d["page_lba"] = page_offre(d)
    # Entreprise inconnue : la lettre l'adresse au service recrutement (D138)
    d["entreprise_connue"] = entreprise_connue(d)
    # Marques et indices affichés (D154, D156), calculés à la lecture
    d["marques"] = list(d.get("marques") or [])
    d["etiquettes"] = etiquettes(d)
    # Lieu pour la distance (D220) : coordonnées, sinon d'après le lieu affiché
    d["lieu_geo"] = lieu_enregistre(d)
    return d


def lire_candidatures(user_id: int, mode: str = "alternance") -> list[dict]:
    """Retourne toutes les candidatures d'un utilisateur pour un mode donné."""
    db = SessionLocal()
    try:
        lignes = (db.query(Candidature)
                    .filter_by(user_id=user_id, mode=mode)
                    .order_by(Candidature.score.desc().nullslast())   # non analysées en dernier
                    .all())
        return [candidature_vers_dict(c) for c in lignes]
    finally:
        db.close()


# Offre en attente d'analyse : insérée sans analyse (verdict non_analysee,
# cf. offres.analyse.VERDICT_NON_ANALYSEE) et pas archivée
NON_ANALYSEE = "non_analysee"


def _en_attente(db, user_id: int, mode: str):
    return (db.query(Candidature)
              .filter(Candidature.user_id == user_id, Candidature.mode == mode,
                      Candidature.verdict == NON_ANALYSEE,
                      Candidature.statut != "archive"))


def lire_en_attente(user_id: int, mode: str, limite: int | None = None) -> list[dict]:
    """Offres du mode à analyser, des plus récentes aux plus anciennes
    (date de découverte, puis ordre d'insertion), au plus `limite`."""
    db = SessionLocal()
    try:
        requete = (_en_attente(db, user_id, mode)
                   .order_by(Candidature.date_trouvee.desc().nullslast(), Candidature.id.desc()))
        if limite:
            requete = requete.limit(limite)
        return [candidature_vers_dict(c) for c in requete.all()]
    finally:
        db.close()


def compter_en_attente(user_id: int, mode: str) -> int:
    db = SessionLocal()
    try:
        return _en_attente(db, user_id, mode).count()
    finally:
        db.close()


def lire_candidature(user_id: int, ref_offre: str, mode: str = "alternance") -> dict | None:
    """Retourne une candidature précise (par son id/ref_offre), ou None."""
    db = SessionLocal()
    try:
        c = db.query(Candidature).filter_by(user_id=user_id, ref_offre=ref_offre, mode=mode).first()
        return candidature_vers_dict(c) if c else None
    finally:
        db.close()


def modifier_candidature(user_id: int, ref_offre: str, modifs: dict, mode: str = "alternance") -> bool:
    """
    Met à jour les champs d'une candidature précise.
    modifs = {"statut": "envoye", "lettre": "...", ...}
    Retourne True si trouvée et modifiée, False sinon.
    """
    db = SessionLocal()
    try:
        c = db.query(Candidature).filter_by(user_id=user_id, ref_offre=ref_offre, mode=mode).first()
        if not c:
            return False
        for champ, valeur in modifs.items():
            if champ in _CHAMPS:
                _ecrire(c, champ, valeur)
        db.commit()
        return True
    finally:
        db.close()

def ajouter_candidature(user_id: int, offre: dict, mode: str = "alternance") -> bool:
    """
    Ajoute UNE candidature en base si elle n'existe pas déjà (par ref_offre).
    Utilisé par la recherche pour sauvegarder au fur et à mesure de l'analyse.
    Idempotent : un doublon (même deux insertions simultanées) est ignoré.
    Retourne True si ajoutée, False si déjà présente.
    """
    ligne = {"user_id": user_id, "mode": mode, "ref_offre": offre.get("id", "")}
    for champ in _CHAMPS:
        if champ in offre:
            ligne[champ] = vers_utc(offre[champ]) if champ in _DATES else offre[champ]
    ligne["statut"] = offre.get("statut", "nouveau")
    db = SessionLocal()
    try:
        n = inserer_ou_ignorer(db, Candidature, [ligne], ["user_id", "mode", "ref_offre"])
        db.commit()
        return n == 1
    finally:
        db.close()


def lire_lettre_pdf(user_id: int, ref_offre: str, mode: str = "alternance") -> str:
    """Chemin relatif de la dernière lettre PDF de cette candidature ("" si aucune).
    Filtré par user_id : c'est la vérification du propriétaire."""
    db = SessionLocal()
    try:
        c = db.query(Candidature).filter_by(user_id=user_id, ref_offre=ref_offre, mode=mode).first()
        return (c.lettre_pdf or "") if c else ""
    finally:
        db.close()


def enregistrer_lettre_pdf(user_id: int, ref_offre: str, fichier: str, mode: str = "alternance") -> str | None:
    """Enregistre le PDF de la candidature. Retourne le chemin du PDF qu'il
    remplace ("" si aucun), ou None si la candidature n'existe pas."""
    db = SessionLocal()
    try:
        c = db.query(Candidature).filter_by(user_id=user_id, ref_offre=ref_offre, mode=mode).first()
        if not c:
            return None
        ancien = c.lettre_pdf or ""
        c.lettre_pdf = fichier
        db.commit()
        return ancien
    finally:
        db.close()


def sites_des_offres(user_id: int, db=None) -> dict[str, list[str]]:
    """{nom d'entreprise normalisé: [sites]} lus dans les offres de
    l'utilisateur (ligne « Site de l'entreprise : » des offres France
    Travail et LBA), tous modes : source du scraper des spontanées (D160)."""
    import re
    from shared.offres import LIGNE_SITE
    from spontanees.site_officiel import nom_normalise
    motif = re.compile(re.escape(LIGNE_SITE) + r"(\S+)")
    propre = db is None
    db = db or SessionLocal()
    try:
        out = {}
        for nom, description in (db.query(Candidature.entreprise, Candidature.description)
                                 .filter(Candidature.user_id == user_id,
                                         Candidature.description.contains(LIGNE_SITE))):
            cle = nom_normalise(nom or "")
            for url in motif.findall(description or ""):
                if cle and lien_http(url) and url not in out.setdefault(cle, []):
                    out[cle].append(url)
        return out
    finally:
        if propre:
            db.close()
