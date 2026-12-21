"""
database/entreprises_db.py
==========================
Couche d'accès aux entreprises EN BASE, par utilisateur : stats, listing,
et écritures des pipelines spontanées (fetch, scraper, envoyeur, suivi).

Une entreprise est unique par utilisateur (SIRET, puis SIREN, D59) ; ses
données publiques (site, emails, téléphones, contact) sont communes à tous
les modes et ne sont scrapées qu'une fois. La sélection pour un mode,
l'envoi, sa date, les destinataires et le statut de suivi sont propres à
chaque mode (table entreprises_modes, phase 6a). Les fonctions de lecture
et d'envoi ne voient que les entreprises sélectionnées dans le mode
demandé ; un contact dans un autre mode est signalé, jamais bloquant.
"""

import json
from datetime import datetime, timezone

from sqlalchemy.orm import selectinload

from database.connexion import SessionLocal
from database.dates import JOUR, JOUR_HEURE, depuis_base, en_texte, vers_utc
from database.models import EmailContacte, Entreprise, EntrepriseMode
from offres.pages_lba import page_entreprise
from shared.geo import distances, lieu_entreprise, points_du_profil
from shared.emails_exclus import email_exclu, filtrer as filtrer_emails_exclus
from shared.modes import MODE_DEFAUT
from shared.tailles import sans_salarie_unite_legale
from shared.validation_emails import MANUELLE

_TRES_ANCIEN = datetime.min.replace(tzinfo=timezone.utc)


LONGUEUR_CONTACT_RH = 200   # taille de la colonne entreprises.contact_rh

# Sources des entreprises (colonne sources, liste) : Sirene et les
# entreprises à fort potentiel de La Bonne Alternance, traitées et
# affichées ensemble, sans priorité de l'une sur l'autre (décision D44)
SOURCE_LBA = "lba"
SOURCE_SIRENE = "sirene"
SOURCE_LBB = "lbb"           # La Bonne Boîte v2, relue dans Sirene (D262)
SOURCES = (SOURCE_SIRENE, SOURCE_LBA)
PROCHAINES_AFFICHEES = 30
# Statuts de suivi comptés comme une réponse de l'entreprise
STATUTS_REPONSE = {"reponse", "a_repondre", "entretien", "refus", "acceptee"}


def _siren(e) -> str:
    """SIREN d'une entreprise en base : colonne, à défaut début du SIRET."""
    return e.siren or ((e.extra or {}).get("siret") or "")[:9]


def _avec_source(e, source: str) -> bool:
    """Ajoute source à la liste de l'entreprise ; vrai si elle n'y était pas."""
    sources = list(e.sources or [])
    if source in sources:
        return False
    e.sources = sources + [source]
    return True


def normaliser_contact_rh(valeur) -> str:
    """contact_rh sous une seule forme partout : un texte lisible.
    L'IA peut renvoyer une chaîne, une liste de noms ou de dicts, ou un
    dict {prenom, nom, poste} ; d'anciennes lignes contiennent ces structures
    en JSON brut. Tout devient « Prénom Nom (poste), Autre Nom », borné à la
    taille de la colonne."""
    if isinstance(valeur, str):
        texte = valeur.strip()
        if texte[:1] in "[{":
            try:
                valeur = json.loads(texte)   # ancienne écriture en json.dumps
            except ValueError:
                valeur = texte
        else:
            valeur = texte
    if not valeur:
        return ""
    if isinstance(valeur, str):
        resultat = valeur
    elif isinstance(valeur, dict):
        nom = " ".join(str(valeur[k]).strip() for k in ("prenom", "nom") if valeur.get(k)).strip()
        poste = str(valeur.get("poste") or "").strip()
        resultat = f"{nom} ({poste})" if nom and poste else (nom or poste)
    elif isinstance(valeur, (list, tuple)):
        resultat = ", ".join(m for m in (normaliser_contact_rh(v) for v in valeur) if m)
    else:
        resultat = str(valeur)
    return " ".join(resultat.split())[:LONGUEUR_CONTACT_RH]


def _date_envoi(m):
    """Instant d'envoi pour trier, les entreprises sans date en dernier."""
    return depuis_base(m.mail_envoye_le) or _TRES_ANCIEN


def _du_mode(db, user_id: int, mode: str):
    """[(Entreprise, EntrepriseMode)] des entreprises sélectionnées dans ce
    mode, dans l'ordre de sélection."""
    return (db.query(Entreprise, EntrepriseMode)
              .join(EntrepriseMode, EntrepriseMode.entreprise_id == Entreprise.id)
              .filter(Entreprise.user_id == user_id, EntrepriseMode.user_id == user_id,
                      EntrepriseMode.mode == mode)
              .order_by(EntrepriseMode.id).all())


def _selectionner(db, e: Entreprise, mode: str) -> EntrepriseMode:
    """Ligne de l'entreprise dans ce mode, créée si elle n'existe pas."""
    m = next((x for x in e.modes if x.mode == mode), None)
    if m is None:
        m = EntrepriseMode(user_id=e.user_id, mode=mode, mail_envoye=False, statut_suivi="envoye",
                           mail_destinataires=[], mail_note="", historique=False)
        e.modes.append(m)
    return m


def contacts_autres_modes(db, user_id: int, mode: str, entreprises) -> dict[int, list[dict]]:
    """Pour chaque entreprise (id), ses contacts dans les AUTRES modes :
    [{"mode", "date" (AAAA-MM-JJ, vide si inconnue), "historique"}], un par
    mode, triés par mode. Un contact, c'est un envoi enregistré pour
    l'entreprise dans ce mode, ou l'une de ses adresses déjà contactée
    dans ce mode (emails_contactes, import historique compris). Sert
    d'étiquette dans la page Spontanées ; ne bloque jamais l'envoi."""
    entreprises = list(entreprises)
    ids = [e.id for e in entreprises]
    if not ids:
        return {}
    trouves: dict[int, dict[str, dict]] = {}

    def noter(eid, autre, date, historique=False):
        actuel = trouves.setdefault(eid, {}).get(autre)
        date = depuis_base(date)
        if actuel is None:
            trouves[eid][autre] = {"date": date, "historique": historique}
        else:
            if date and (actuel["date"] is None or date < actuel["date"]):
                actuel["date"] = date
            actuel["historique"] = actuel["historique"] or historique

    for m in (db.query(EntrepriseMode)
                .filter(EntrepriseMode.user_id == user_id, EntrepriseMode.mode != mode,
                        EntrepriseMode.mail_envoye.is_(True), EntrepriseMode.entreprise_id.in_(ids))):
        noter(m.entreprise_id, m.mode, m.mail_envoye_le, bool(m.historique))
    par_email = {}
    for c in (db.query(EmailContacte)
                .filter(EmailContacte.user_id == user_id, EmailContacte.mode != mode)):
        par_email.setdefault(c.email, []).append(c)
    if par_email:
        for e in entreprises:
            for adresse in {(a or "").strip().lower() for a in (e.emails_trouves or [])}:
                for c in par_email.get(adresse, []):
                    noter(e.id, c.mode, c.contacte_le)
    return {eid: [{"mode": autre, "date": en_texte(v["date"], JOUR) if v["date"] else "",
                   "historique": v["historique"]} for autre, v in sorted(modes.items())]
            for eid, modes in trouves.items()}


def repartition_par_source(paires) -> dict:
    """Pour chaque source : entreprises, emails trouvés, mails envoyés,
    réponses (réponse, entretien, refus) et entretiens, dans un mode
    (paires (Entreprise, EntrepriseMode)). Une entreprise trouvée par les
    deux sources compte dans chacune ; « les_deux » les compte à part."""
    def compter(liste):
        return {
            "entreprises": len(liste),
            "avec_email":  sum(1 for e, _ in liste if e.emails_trouves),
            "envoyes":     sum(1 for _, m in liste if m.mail_envoye and not m.historique),
            "reponses":    sum(1 for _, m in liste if m.mail_envoye and m.statut_suivi in STATUTS_REPONSE),
            "entretiens":  sum(1 for _, m in liste if m.mail_envoye and m.statut_suivi == "entretien"),
        }
    out = {src: compter([(e, m) for e, m in paires if src in (e.sources or [])]) for src in SOURCES}
    out["les_deux"] = compter([(e, m) for e, m in paires if set(SOURCES) <= set(e.sources or [])])
    return out


def noms_affiches(e) -> tuple[str, str]:
    """(nom principal, nom secondaire) d'une entreprise (D192) : la
    dénomination de l'unité légale d'abord (annuaire, ou Sirene), puis le
    nom d'établissement ou l'enseigne s'il est différent. Un ancien nom du
    SIREN n'est pas montré comme nom d'établissement (D285)."""
    from spontanees.noms_entreprise import denomination_connue, noms_montres
    extra = e.extra or {}
    etablissement = (e.nom_commercial or extra.get("nom") or "").strip()
    principal = denomination_connue({"_extra": extra, "sources": list(e.sources or [])}).strip() or etablissement
    secondaire = etablissement if etablissement.casefold() != principal.casefold() and not noms_montres(e)[1] else ""
    return principal or "?", secondaire


def _ancien(e) -> str:
    from spontanees.noms_entreprise import noms_montres
    return noms_montres(e)[1][:60]


def lieu_de_l_entreprise(e: Entreprise) -> dict | None:
    """Lieu de l'établissement (D220) : enregistré à la récupération
    (geopoint LBA, commune Sirene), sinon d'après son code postal."""
    extra = e.extra or {}
    lieu = extra.get("geo")
    if isinstance(lieu, dict) and lieu.get("latitude") is not None:
        return lieu
    return lieu_entreprise(extra.get("code_commune"), e.code_postal, extra.get("departement"))


def entreprises_avec_ats(user_id: int) -> list[dict]:
    """Entreprises de l'utilisateur (tous modes) dont le logiciel de
    recrutement est connu (D224) : détecté par la recherche d'emails, ou
    nommé par la page carrières ou le site vérifié déjà enregistrés.
    [{"id", "nom", "ats"}], dans l'ordre d'insertion."""
    from offres.ats import detecter_dans_pages
    db = SessionLocal()
    try:
        out = []
        for e in db.query(Entreprise).filter_by(user_id=user_id).order_by(Entreprise.id):
            extra = e.extra or {}
            ats = list(extra.get("ats") or []) or detecter_dans_pages(
                {}, [extra.get("page_carrieres") or "", ((extra.get("site_verifie") or {}).get("url") or ""),
                     e.site_web or ""])
            if ats:
                out.append({"id": e.id, "nom": noms_affiches(e)[0], "ats": ats})
        return out
    finally:
        db.close()


def calculer_stats(user_id: int, mode: str = MODE_DEFAUT) -> dict:
    """Statistiques des entreprises sélectionnées dans un mode."""
    db = SessionLocal()
    try:
        paires = _du_mode(db, user_id, mode)
        raw         = len(paires)
        avec_email  = sum(1 for e, _ in paires if e.emails_trouves)
        mail_envoye = sum(1 for _, m in paires if m.mail_envoye and not m.historique)
        historiques = sum(1 for _, m in paires if m.historique)
        prochaines_paires = [(e, m) for e, m in paires if not m.mail_envoye][:PROCHAINES_AFFICHEES]
        # Entreprises LBA sans email mais avec un formulaire LBA : leur moyen de
        # candidature est le bouton « Postuler » (D131) ; toujours listées
        a_postuler_lba = [(e, m) for e, m in paires if not m.mail_envoye and not e.emails_trouves
                          and (candidature_lba(e) or {}).get("formulaire")]
        deja = {e.id for e, _ in prochaines_paires}
        prochaines_paires += [p for p in a_postuler_lba if p[0].id not in deja][:PROCHAINES_AFFICHEES]
        recentes = sorted(((e, m) for e, m in paires if m.mail_envoye),
                          key=lambda p: (_date_envoi(p[1]), p[1].id), reverse=True)[:5]
        ailleurs = contacts_autres_modes(db, user_id, mode, [e for e, _ in prochaines_paires + recentes])
        # Pourquoi chaque entreprise est là (D190), d'après le profil actuel
        from database.profil_db import lire_profil
        from shared.naf import codes_par_origine, origines
        from shared.tailles import grande_entreprise
        profil = lire_profil(user_id, mode=mode)
        codes = codes_par_origine(profil)
        # Distance aux points de départ du profil (D220)
        points = points_du_profil(profil)
        distance = (lambda e: distances(lieu_de_l_entreprise(e), points)) if points else (lambda e: None)

        # 5 dernières entreprises contactées : les plus récentes par date d'envoi
        # (à date égale, la dernière sélectionnée d'abord)
        dernieres = [
            {
                "id":     e.id,
                "nom":    noms_affiches(e)[0][:60],
                "nom_etablissement": noms_affiches(e)[1][:60],
                "ancien_nom": _ancien(e),          # D285 : trouvé par la recherche
                "ville":  e.ville or "",
                "email":  (e.emails_trouves or [""])[0] if e.emails_trouves else "",
                "envoye": True,
                "historique": bool(m.historique),
                "date":   en_texte(m.mail_envoye_le, JOUR_HEURE),
                "sources": list(e.sources or []),
                "origines": origines(e.sources, e.naf_rev2, e.naf_2025, codes),
                "contacts_autres_modes": ailleurs.get(e.id, []),
                "distance": distance(e),
            }
            for e, m in recentes
        ]
        # Prochaines entreprises traitées, dans l'ordre du scraper et de l'envoyeur
        prochaines = [
            {
                "id":        e.id,
                "nom":       noms_affiches(e)[0][:60],
                "nom_etablissement": noms_affiches(e)[1][:60],
                "ancien_nom": _ancien(e),          # D285 : trouvé par la recherche
                "ville":     e.ville or "",
                # Première adresse validée : une adresse à valider ne rend pas l'entreprise prête (D216)
                "email":     _destinataire(e)["adresse"],
                "envoye":    False,
                "sources":   list(e.sources or []),
                "origines":  origines(e.sources, e.naf_rev2, e.naf_2025, codes),
                "email_lba": bool(set(e.emails_trouves or []) & set((e.extra or {}).get("emails_lba") or [])),
                "adresses":  adresses(e),
                "destinataire": _destinataire(e),
                "contacts_autres_modes": ailleurs.get(e.id, []),
                "distance":  distance(e),
                "lba":       candidature_lba(e),
                # Phase 15 : site vérifié (D160), formulaire de contact du site (D161)
                "site":      ((e.extra or {}).get("site_verifie") or {}).get("url") or "",
                "site_non_verifie": bool(e.traite) and ((e.extra or {}).get("site_verifie") or {}).get("verifie") is False,
                "formulaire": (((e.extra or {}).get("formulaires_contact") or [{}])[0]).get("page", ""),
                # Grande entreprise (500 salariés et plus) : son site carrières (D191)
                "carrieres": (e.extra or {}).get("page_carrieres") or "" if grande_entreprise(
                    (e.extra or {}).get("taille"), (e.extra or {}).get("categorie")) else "",
            }
            for e, m in prochaines_paires
        ]
        # Temps de trajet en transports depuis le domicile (D256) : cache seulement
        from shared import trajets
        par_id = {e.id: e for e, _ in recentes + prochaines_paires}
        lignes = dernieres + prochaines
        for ligne, t in zip(lignes, trajets.lire(user_id, points.get("domicile"),
                                                 [lieu_de_l_entreprise(par_id[x["id"]]) for x in lignes]), strict=True):
            ligne["trajet"] = t
        return {
            "raw": raw,
            "avec_email": avec_email,
            "mail_envoye": mail_envoye,
            "historiques": historiques,
            "a_postuler_lba": len(a_postuler_lba),
            "par_source": repartition_par_source(paires),
            "dernieres": dernieres,
            "prochaines": prochaines,
        }
    finally:
        db.close()

# ─── Lecture/écriture complète pour l'envoyeur (CLI + crontab) ────────────────

# Champs rangés dans la colonne "extra", que l'envoyeur et le scraper
# attendent au niveau racine du dict.
_CHAMPS_EXTRA_REMONTES = ["nom", "url_scrapee", "source_recherche"]
# Champs du scraper gardés dans extra (bug 5 : ils étaient perdus)
# emails_non_valides : l'entreprise a des adresses douteuses pas encore validées ;
# emails_douteux : lesquelles (absent : entreprise d'avant la phase 7, toutes
# ses adresses le sont si emails_non_valides) ; contextes_emails : texte de la
# page autour de chacune, pour la validation par l'IA plus tard
# (shared/validation_emails.py)
_CHAMPS_EXTRA_SCRAPER = ("telephone", "url_scrapee", "source_recherche", "tentatives_site",
                         "emails_non_valides", "emails_douteux", "contextes_emails", "meilleur_contact",
                         "validation_emails", "emails_ecartes_ia",
                         # Phase 15 : site vérifié (D160) et essais, formulaires de contact (D161)
                         "site_verifie", "essais_site", "formulaires_contact",
                         "coupee",        # D276 : coupée par le plafond de temps

                         "autres_noms",   # D167 : sigle, dénominations usuelles, enseignes
                         "denomination",  # D192 : dénomination de l'unité légale (annuaire)
                         "adresse_siege",  # D173 : preuve du site par l'adresse
                         "page_carrieres",  # D191 : site carrières des grandes entreprises
                         "erreur_recherche",  # D265 : recherche d'emails arrêtée sur une erreur
                         "ats")             # D224 : logiciel de recrutement (Lever, Greenhouse...)


def _codes_naf(d: dict) -> dict:
    """{naf_rev2, naf_2025} d'une entreprise reçue (Sirene ou LBA, D112)."""
    from shared.naf import deux_codes
    return deux_codes(d.get("naf_rev2"), d.get("naf_2025"), d.get("code_naf"))


def _completer_naf(e, d: dict):
    """Entreprise déjà en base retrouvée : codes NAF manquants complétés."""
    for champ, code in _codes_naf(d).items():
        if code and not getattr(e, champ):
            setattr(e, champ, code)


def candidature_lba(e: Entreprise) -> dict | None:
    """Page de l'entreprise sur La Bonne Alternance, pour une entreprise
    trouvée par LBA : {url, formulaire}. formulaire : LBA a un contact
    (apply.recipient_id), la page permet de candidater ; sinon elle dit
    « pas de contact » (D127, D129). None : pas de LBA, ou URL indéterminable."""
    if SOURCE_LBA not in (e.sources or []):
        return None
    extra = e.extra or {}
    infos = extra.get("lba") or {}
    url = page_entreprise(extra.get("siret") or "", e.nom_commercial or extra.get("nom") or "",
                          infos.get("candidature_url") or "")
    return {"url": url, "formulaire": bool(infos.get("candidature_id"))} if url else None


# Note d'envoi d'une candidature déposée sur La Bonne Alternance (D130)
NOTE_LBA = "Candidature sur La Bonne Alternance"


def marquer_postule_lba(user_id: int, entreprise_id: int, instant, mode: str = MODE_DEFAUT) -> bool:
    """« J'ai postulé » sur La Bonne Alternance : l'entreprise du mode passe
    « Envoyée » à instant (UTC), sans email ni destinataire, note NOTE_LBA.
    False si elle n'est pas dans le mode, déjà envoyée, ou sans formulaire LBA."""
    db = SessionLocal()
    try:
        m = (db.query(EntrepriseMode).filter_by(user_id=user_id, entreprise_id=entreprise_id, mode=mode).first())
        e = db.query(Entreprise).filter_by(id=entreprise_id, user_id=user_id).first()
        lba = candidature_lba(e) if e else None
        if not m or not e or m.mail_envoye or not (lba and lba["formulaire"]):
            return False
        m.mail_envoye, m.mail_envoye_le = True, instant
        m.statut_suivi, m.mail_destinataires, m.mail_note = "envoye", [], NOTE_LBA
        db.commit()
        return True
    finally:
        db.close()


def _entreprise_vers_dict(e, m, ailleurs=()) -> dict:
    """Une entreprise et son état dans un mode → dict au format attendu par
    l'envoyeur et le scraper (comme l'ancien JSON)."""
    extra = e.extra or {}
    d = {
        "mode":           m.mode,
        "nom_commercial": e.nom_commercial,
        "ville":          e.ville,
        "code_postal":    e.code_postal,
        "siren":          e.siren,
        "site_web":       e.site_web,
        "secteur":        e.secteur,
        "naf_rev2":       e.naf_rev2 or "",
        "naf_2025":       e.naf_2025 or "",
        "emails_trouves": e.emails_trouves or [],
        "telephones":     e.telephones or [],
        "contact_rh":     normaliser_contact_rh(e.contact_rh),
        "traite":         bool(e.traite),
        "mail_envoye":    bool(m.mail_envoye),
        "mail_envoye_le": en_texte(m.mail_envoye_le, JOUR_HEURE),
        "mail_destinataires": list(m.mail_destinataires or []),
        "mail_note":      m.mail_note or "",
        "plateforme":     m.plateforme or "",
        "poste":          m.poste or "",
        "lien_candidature": m.lien_candidature or "",
        "historique":     bool(m.historique),
        "statut_suivi":   m.statut_suivi or "envoye",
        # Adresse donnée par l'entreprise (D247) : à viser une fois, en réponse au fil
        "adresse_donnee": m.adresse_donnee or "",
        "adresse_donnee_envoyee": m.adresse_donnee_envoyee_le is not None,
        "sources":        list(e.sources or []),
        "emails_lba":     list(extra.get("emails_lba") or []),
        "lba":            candidature_lba(e),
        "contacts_autres_modes": list(ailleurs),
    }
    # On remonte les champs utiles depuis extra
    for champ in _CHAMPS_EXTRA_REMONTES:
        d[champ] = extra.get(champ, "")
    d["tentatives_site"] = int(extra.get("tentatives_site") or 0)
    d["emails_non_valides"] = bool(extra.get("emails_non_valides"))
    d["emails_douteux"] = extra.get("emails_douteux")   # None : avant la phase 7
    d["contextes_emails"] = dict(extra.get("contextes_emails") or {})
    d["meilleur_contact"] = extra.get("meilleur_contact")
    d["validation_emails"] = dict(extra.get("validation_emails") or {})
    d["emails_ecartes_ia"] = list(extra.get("emails_ecartes_ia") or [])
    d["site_verifie"] = extra.get("site_verifie")          # None : pas (encore) vérifié (D160)
    d["formulaires_contact"] = list(extra.get("formulaires_contact") or [])   # D161
    d["page_carrieres"] = extra.get("page_carrieres") or ""                     # D191
    d["erreur_recherche"] = extra.get("erreur_recherche")                      # D265 : None sans erreur
    d["coupee"] = extra.get("coupee")                                          # D276 : None si jamais coupée
    from spontanees.noms_entreprise import noms_montres
    d["nom_montre"], d["ancien_nom"] = noms_montres(e)                         # D285
    # On garde extra complet aussi, au cas où
    d["_extra"] = extra
    d["_id"] = e.id   # id technique en base, pour réécrire précisément
    return d


ERREURS_RECHERCHE_MAX = 2    # D265 : une entreprise en erreur est reprise une fois, un autre jour


def _jour_local() -> str:
    from database.dates import maintenant_affichage
    return maintenant_affichage().date().isoformat()


# Plafond de temps par entreprise (D276) : une entreprise coupée repasse une
# seule fois (reprise) ; coupée deux fois, elle est traitée comme un échec
COUPURES_MAX = 2


def en_erreur_bloquante(erreur: dict | None, jour: str | None = None) -> bool:
    """Recherche d'emails arrêtée sur une erreur (D265) : pas reprise le même
    jour, ni après ERREURS_RECHERCHE_MAX erreurs."""
    if not erreur:
        return False
    return int(erreur.get("nombre") or 0) >= ERREURS_RECHERCHE_MAX or erreur.get("jour") == (jour or _jour_local())


def sans_salarie_exclu(mode: str | None) -> bool:
    """Le mode écarte les unités sans salarié (stage et job, D259, D276)."""
    from shared.modes import get_mode
    return bool(mode) and bool((get_mode(mode).get("sirene") or {}).get("sans_salarie_exclu"))


def a_scraper(e: dict, jour: str | None = None, mode: str | None = None, reprise: bool = False) -> bool:
    """Entreprise que le scraper doit encore traiter (données communes à
    tous les modes : une entreprise déjà scrapée ne l'est plus). En erreur
    (D265) : reprise une fois, un autre jour. mode : unité sans salarié
    écartée si le mode les exclut (D276). Coupée par le plafond de temps
    (D276) : jamais au premier passage, une seule fois à la reprise
    (reprise=True : seulement elles)."""
    if e.get("traite") or e.get("emails_trouves") or e.get("mail_envoye"):
        return False
    if mode and sans_salarie_exclu(mode) and sans_salarie_unite_legale(e.get("_extra") or {}):
        return False
    coupee = e.get("coupee") or (e.get("_extra") or {}).get("coupee") or {}
    if reprise != bool(coupee) or int(coupee.get("nombre") or 0) >= COUPURES_MAX:
        return False
    return not en_erreur_bloquante(e.get("erreur_recherche"), jour)


def compter_a_scraper(user_id: int, mode: str = MODE_DEFAUT, reprise: bool = False) -> int:
    """Nombre d'entreprises du mode à scraper : le maximum utile d'un
    lancement (reprise=True : celles coupées par le plafond de temps)."""
    db = SessionLocal()
    try:
        jour = _jour_local()
        return sum(1 for e, m in _du_mode(db, user_id, mode)
                   if a_scraper({"traite": e.traite, "emails_trouves": e.emails_trouves,
                                 "mail_envoye": m.mail_envoye, "_extra": e.extra or {},
                                 "erreur_recherche": (e.extra or {}).get("erreur_recherche")},
                                jour, mode, reprise))
    finally:
        db.close()


def _douteux(e: Entreprise) -> list[str]:
    """Adresses douteuses de l'entreprise, pas encore validées (phase 7)."""
    from shared.validation_emails import emails_douteux
    extra = e.extra or {}
    return emails_douteux({"emails_trouves": e.emails_trouves or [],
                           **{c: extra.get(c) for c in ("emails_douteux", "emails_non_valides", "site_verifie",
                                                        "validation_emails", "emails_lba",
                                                        "destinataire_choisi")}})


def _destinataire(e: Entreprise) -> dict:
    """Adresse retenue pour l'envoi, pourquoi, et les secours (D228)."""
    from shared.destinataire import choisir, confirmees_de, donnees_de, permises_de
    douteux = set(_douteux(e))
    from shared.validation_emails import mot_ecarte
    valides = [a for a in e.emails_trouves or [] if a not in douteux and not mot_ecarte(a)]
    from shared.validation_emails import site_verifie
    choix = choisir(valides, (e.extra or {}).get("destinataire_choisi"), confirmees_de(e.extra), donnees_de(e.extra),
                    domaine_site=site_verifie({"site_verifie": (e.extra or {}).get("site_verifie")}),
                    permises=permises_de(e.extra))
    return {"adresse": choix["adresse"] or "", "raison": choix["raison"], "manuel": choix["rang"] == "manuel",
            "secours": choix["secours"], "choix_possibles": [a.lower() for a in valides],
            "ecartees": [{"adresse": a, "raison": r} for a, r in choix["ecartees"]]}


def adresses(e: Entreprise) -> list[dict]:
    """Chaque adresse de l'entreprise et comment elle a été validée :
    regle, ia, manuelle, lba (fournie par La Bonne Alternance), inconnue
    (validée avant la phase 7), douteuse (pas encore validée), ou
    ecartee_ia (écartée par l'IA, jamais envoyée, validable à la main) ;
    meilleur : désignée par l'IA comme meilleur contact."""
    extra = e.extra or {}
    douteux = set(_douteux(e))
    provenance = extra.get("validation_emails") or {}
    lba = set(extra.get("emails_lba") or [])
    return [{"adresse": a,
             "validation": "douteuse" if a in douteux else provenance.get(a) or ("lba" if a in lba else "inconnue"),
             "meilleur": a == extra.get("meilleur_contact")}
            for a in e.emails_trouves or []] + [
            {"adresse": a, "validation": "ecartee_ia", "meilleur": False}
            for a in extra.get("emails_ecartes_ia") or [] if a not in (e.emails_trouves or [])]


def _en_attente_de_validation(e: Entreprise, m: EntrepriseMode) -> bool:
    """Adresses douteuses pas encore validées, entreprise pas encore envoyée
    dans ce mode (D15)."""
    return bool(_douteux(e)) and not m.mail_envoye


def _ecartees_ia(e: Entreprise) -> list[str]:
    return [a for a in (e.extra or {}).get("emails_ecartes_ia") or [] if a not in (e.emails_trouves or [])]


def _rejetees(e: Entreprise) -> list[str]:
    """Adresses rejetées à la main (D216) : jamais envoyées ni reprises par le scraper."""
    return [a for a in (e.extra or {}).get("emails_rejetes") or [] if a not in (e.emails_trouves or [])]


def lire_a_valider(user_id: int, mode: str = MODE_DEFAUT) -> list[dict]:
    """Entreprises du mode, pas encore envoyées, qui ont des adresses
    douteuses (à valider à la main ou par l'IA), écartées par l'IA ou
    rejetées à la main (visibles, validables quand même). La validation et
    le rejet valent pour tous les modes. a_la_main : l'IA n'y touche pas
    (site vérifié par son titre seul, D216)."""
    from shared.validation_emails import titre_seul
    db = SessionLocal()
    try:
        return [{"id": e.id, "nom": noms_affiches(e)[0],
                 "ville": e.ville or "", "site": e.site_web or "", "emails": _douteux(e),
                 "valides": [a for a in e.emails_trouves or [] if a not in _douteux(e)],
                 "ecartees_ia": _ecartees_ia(e), "adresses": adresses(e),
                 "rejetees": _rejetees(e),
                 "preuve_site": ((e.extra or {}).get("site_verifie") or {}).get("detail") or "",
                 "a_la_main": titre_seul((e.extra or {}).get("site_verifie"))}
                for e, m in _du_mode(db, user_id, mode)
                if _en_attente_de_validation(e, m) or ((_ecartees_ia(e) or _rejetees(e)) and not m.mail_envoye)]
    finally:
        db.close()


def compter_a_valider(user_id: int, mode: str = MODE_DEFAUT) -> int:
    """Entreprises aux adresses douteuses (le maximum d'une revalidation)."""
    return sum(1 for e in lire_a_valider(user_id, mode) if e["emails"] and not e["a_la_main"])


def valider_adresse(user_id: int, entreprise_id: int, adresse: str) -> bool:
    """Validation manuelle d'une seule adresse, douteuse, écartée par l'IA ou
    rejetée à la main (elle rejoint alors les adresses envoyées). False si l'entreprise n'est
    pas à l'utilisateur ou si l'adresse n'attend rien."""
    adresse = (adresse or "").strip().lower()
    db = SessionLocal()
    try:
        e = db.query(Entreprise).filter_by(user_id=user_id, id=entreprise_id).first()
        if not e:
            return False
        extra = dict(e.extra or {})
        douteux = _douteux(e)
        if adresse in douteux:
            restantes = [a for a in douteux if a != adresse]
            extra["emails_douteux"] = restantes
            extra["contextes_emails"] = {a: t for a, t in (extra.get("contextes_emails") or {}).items()
                                         if a in restantes}
            extra["emails_non_valides"] = bool(restantes)
        elif adresse in _ecartees_ia(e) or adresse in _rejetees(e):
            for champ in ("emails_ecartes_ia", "emails_rejetes"):
                if champ in extra:
                    extra[champ] = [a for a in extra[champ] if a != adresse]
            e.emails_trouves = list(e.emails_trouves or []) + [adresse]
            if "emails_douteux" not in extra:   # entreprise d'avant : ses autres adresses restent en l'état
                extra["emails_douteux"] = douteux
        else:
            return False
        extra["validation_emails"] = {**(extra.get("validation_emails") or {}), adresse: MANUELLE}
        e.extra = extra
        db.commit()
        return True
    finally:
        db.close()


def rejeter_adresse(user_id: int, entreprise_id: int, adresse: str) -> bool:
    """Rejet manuel d'une adresse, douteuse ou écartée par l'IA : retirée de
    l'entreprise et notée dans extra.emails_rejetes, aucune recherche ne la
    reprend (D216). False si l'entreprise n'est pas à l'utilisateur ou si
    l'adresse n'attend rien."""
    adresse = (adresse or "").strip().lower()
    db = SessionLocal()
    try:
        e = db.query(Entreprise).filter_by(user_id=user_id, id=entreprise_id).first()
        if not e:
            return False
        douteux = _douteux(e)
        if adresse not in douteux and adresse not in _ecartees_ia(e):
            return False
        extra = dict(e.extra or {})
        extra["emails_rejetes"] = list(dict.fromkeys([*(extra.get("emails_rejetes") or []), adresse]))
        restantes = [a for a in douteux if a != adresse]
        if adresse in douteux:
            extra["emails_douteux"], extra["emails_non_valides"] = restantes, bool(restantes)
            extra["contextes_emails"] = {a: t for a, t in (extra.get("contextes_emails") or {}).items() if a in restantes}
        e.emails_trouves, extra = _sans_rejetees(list(e.emails_trouves or []), extra)
        e.extra = extra
        db.commit()
        return True
    finally:
        db.close()


def _sans_rejetees(emails: list, extra: dict) -> tuple[list, dict]:
    """(emails, extra) sans les adresses de extra.emails_rejetes."""
    rejetes = set(extra.get("emails_rejetes") or [])
    if not rejetes:
        return emails, extra
    extra = dict(extra)
    for champ in ("emails_douteux", "emails_ecartes_ia"):
        if extra.get(champ):
            extra[champ] = [a for a in extra[champ] if a not in rejetes]
    for champ in ("contextes_emails", "validation_emails"):
        if extra.get(champ):
            extra[champ] = {a: v for a, v in extra[champ].items() if a not in rejetes}
    if extra.get("meilleur_contact") in rejetes:
        extra["meilleur_contact"] = None
    if extra.get("emails_douteux") == []:
        extra["emails_non_valides"] = False
    return [a for a in emails if a not in rejetes], extra


def valider_emails(user_id: int, entreprise_id: int) -> bool:
    """Validation manuelle des emails d'une entreprise de l'utilisateur
    (donnée commune à tous les modes). False si l'entreprise n'existe pas
    (ou n'est pas à lui) ou n'attend rien."""
    db = SessionLocal()
    try:
        e = db.query(Entreprise).filter_by(user_id=user_id, id=entreprise_id).first()
        if not e or not _douteux(e):
            return False
        extra = dict(e.extra or {})
        extra["validation_emails"] = {**(extra.get("validation_emails") or {}),
                                      **{a: MANUELLE for a in _douteux(e)}}
        e.extra = {**extra, "emails_non_valides": False, "emails_douteux": [], "contextes_emails": {}}
        db.commit()
        return True
    finally:
        db.close()


def lire_entreprises(user_id: int, mode: str = MODE_DEFAUT) -> list[dict]:
    """Entreprises sélectionnées dans un mode, format dict (comme l'ancien
    JSON), dans l'ordre de sélection, toutes sources confondues (D44), avec
    leurs contacts dans les autres modes."""
    db = SessionLocal()
    try:
        paires = _du_mode(db, user_id, mode)
        ailleurs = contacts_autres_modes(db, user_id, mode, [e for e, _ in paires])
        return [_entreprise_vers_dict(e, m, ailleurs.get(e.id, [])) for e, m in paires]
    finally:
        db.close()


def sauvegarder_entreprises(user_id: int, liste: list[dict], mode: str = MODE_DEFAUT):
    """
    Réécrit en base les modifications faites par l'envoyeur, dans ce mode :
    mail_envoye, mail_envoye_le, mail_destinataires et mail_note. On
    retrouve chaque ligne par l'id technique de l'entreprise (_id).
    """
    db = SessionLocal()
    try:
        for d in liste:
            m = (db.query(EntrepriseMode)
                   .filter_by(entreprise_id=d.get("_id"), user_id=user_id, mode=mode).first())
            if not m:
                continue
            m.mail_envoye    = bool(d.get("mail_envoye", False))
            # Une date relue (texte en heure d'affichage) et non modifiée n'est
            # pas réécrite : seule une nouvelle valeur (datetime) l'est.
            date = d.get("mail_envoye_le")
            if not (isinstance(date, str) and date and date == en_texte(m.mail_envoye_le, JOUR_HEURE)):
                m.mail_envoye_le = vers_utc(date)
            if "mail_destinataires" in d:
                m.mail_destinataires = list(d["mail_destinataires"] or [])
            if "mail_note" in d:
                m.mail_note = str(d["mail_note"] or "")[:200]
            if d.get("statut_suivi_nouveau"):          # renvoi au secours après un bounce (D228)
                m.statut_suivi = d["statut_suivi_nouveau"]
            if d.get("adresse_donnee_envoyee_le"):     # envoyée à l'adresse donnée (D247) : plus jamais
                m.adresse_donnee_envoyee_le = d["adresse_donnee_envoyee_le"]
        db.commit()
    finally:
        db.close()

def deja_envoyee(user_id: int, entreprise_id: int, mode: str) -> bool:
    """État d'envoi relu en base : l'entreprise est-elle déjà contactée dans
    ce mode, peut-être depuis un autre processus (D213) ?"""
    db = SessionLocal()
    try:
        return bool(db.query(EntrepriseMode.mail_envoye).filter_by(
            entreprise_id=entreprise_id, user_id=user_id, mode=mode).scalar())
    finally:
        db.close()


def etat_envoi(user_id: int, entreprise_id: int, mode: str) -> tuple[bool, str]:
    """(envoyée, statut de suivi) relus en base, avant un envoi (D213, D228)."""
    db = SessionLocal()
    try:
        m = db.query(EntrepriseMode).filter_by(entreprise_id=entreprise_id, user_id=user_id, mode=mode).first()
        return (bool(m.mail_envoye), m.statut_suivi or "envoye") if m else (False, "envoye")
    finally:
        db.close()


def choisir_destinataire(user_id: int, entreprise_id: int, adresse: str) -> bool:
    """Destinataire choisi à la main (D228), parmi les adresses validées de
    l'entreprise ; adresse vide : retour au choix automatique."""
    from shared.validation_emails import emails_valides
    db = SessionLocal()
    try:
        e = db.query(Entreprise).filter_by(id=entreprise_id, user_id=user_id).first()
        if e is None:
            return False
        adresse = (adresse or "").strip().lower()
        extra = dict(e.extra or {})
        if adresse:
            valides = emails_valides({"emails_trouves": e.emails_trouves or [],
                                      **{c: extra.get(c) for c in ("emails_douteux", "emails_non_valides",
                                                                   "site_verifie", "validation_emails")}})
            if adresse not in [a.lower() for a in valides]:
                return False
            extra["destinataire_choisi"] = adresse
        else:
            extra.pop("destinataire_choisi", None)
        e.extra = extra
        db.commit()
        return True
    finally:
        db.close()


def sauvegarder_enrichissement(user_id: int, liste: list[dict]):
    """
    Réécrit en base les enrichissements faits par le scraper d'emails :
    site_web, emails_trouves, telephones, contact_rh (texte normalisé),
    traite, et dans extra telephone, url_scrapee, source_recherche et
    tentatives_site. On retrouve chaque ligne par son _id technique.
    """
    db = SessionLocal()
    try:
        for d in liste:
            e = db.query(Entreprise).filter_by(id=d.get("_id"), user_id=user_id).first()
            if not e:
                continue
            if "emails_trouves" in d:
                # Dernier rempart : aucune adresse technique ou factice enregistrée (D47)
                e.emails_trouves = filtrer_emails_exclus(d["emails_trouves"])
            if "telephones" in d:
                e.telephones = d["telephones"] or []
            if "site_web" in d:
                e.site_web = d["site_web"] or ""
            if "contact_rh" in d:
                e.contact_rh = normaliser_contact_rh(d["contact_rh"])
            if "traite" in d:
                e.traite = bool(d["traite"])
            # Champs sans colonne : dans extra (une valeur vide n'est écrite
            # que pour remplacer une valeur existante)
            extra = dict(e.extra or {})
            for champ in _CHAMPS_EXTRA_SCRAPER:
                if champ in d and (d[champ] or champ in extra):
                    extra[champ] = d[champ]
            # Une adresse rejetée à la main ne revient pas (D216), même relue
            # par un autre processus qui avait l'ancienne liste
            gardes, extra = _sans_rejetees(list(e.emails_trouves or []), extra)
            if gardes != list(e.emails_trouves or []):
                e.emails_trouves = gardes
            if extra != (e.extra or {}):
                e.extra = extra
        db.commit()
    finally:
        db.close()


def _index_entreprises(db, user_id: int):
    """Entreprises de l'utilisateur par SIRET, par SIREN et par identifiant LBA."""
    par_siret, par_siren, par_identifiant = {}, {}, {}
    for e in (db.query(Entreprise).filter_by(user_id=user_id)
                .options(selectinload(Entreprise.modes)).order_by(Entreprise.id)):
        extra = e.extra or {}
        if extra.get("siret"):
            par_siret[extra["siret"]] = e
        if _siren(e):
            par_siren.setdefault(_siren(e), e)
        if (extra.get("lba") or {}).get("identifiant"):
            par_identifiant[extra["lba"]["identifiant"]] = e
    return par_siret, par_siren, par_identifiant


def _dans_le_mode(e: Entreprise, mode: str) -> bool:
    return any(m.mode == mode for m in e.modes)


def ajouter_entreprises(user_id: int, liste: list[dict], mode: str = MODE_DEFAUT) -> int:
    """
    Sélectionne dans le mode les NOUVELLES entreprises trouvées par Sirene.
    Une entreprise déjà en base dans un autre mode (même SIRET, puis même
    SIREN, D59) n'est pas dupliquée : elle est sélectionnée dans ce mode,
    avec ses données déjà scrapées, et la source « sirene » y est notée.
    Celles déjà dans le mode ne sont pas touchées.
    Retourne le nombre d'entreprises ajoutées au mode.
    """
    db = SessionLocal()
    ajoutees = 0
    try:
        par_siret, par_siren, _ = _index_entreprises(db, user_id)
        for d in liste:
            siret = d.get("siret", "")
            siren = d.get("siren") or siret[:9]
            e = (par_siret.get(siret) if siret else None) or (par_siren.get(siren) if siren else None)
            if e is not None:
                _completer_naf(e, d)
                if _dans_le_mode(e, mode):
                    continue  # déjà dans le mode (la source est notée par noter_source)
                for source in d.get("_sources") or [SOURCE_SIRENE]:
                    _avec_source(e, source)
                _selectionner(db, e, mode)
                ajoutees += 1
                continue
            # Champs connus → colonnes ; le reste → extra
            extra = {
                "siret":       siret,
                "nom":         d.get("nom", ""),
                "code_naf":    d.get("code_naf", ""),
                "adresse":     d.get("adresse", ""),
                "departement": d.get("departement", ""),
                "taille":      d.get("taille", ""),
                **({"tranche_ul": d["tranche_ul"]} if "tranche_ul" in d else {}),   # D276
                "categorie":   d.get("categorie", ""),
                "dirigeant":   d.get("dirigeant", ""),
                # Sirene (D159) : catégorie juridique (7xxx : public), établissement siège ou non
                "categorie_juridique": d.get("categorie_juridique", ""),
                "siege":       d.get("siege"),
                "autres_noms": d.get("autres_noms") or [],   # D167
                **({"anciens_noms": d["anciens_noms"]} if "anciens_noms" in d else {}),   # D285
                "code_commune": d.get("code_commune", ""),
                "geo":         d.get("geo"),                  # D220
                **({"la_bonne_boite": d["la_bonne_boite"]} if d.get("la_bonne_boite") else {}),   # D262
            }
            e = Entreprise(
                user_id        = user_id,
                nom_commercial = d.get("nom_commercial") or d.get("nom", ""),
                ville          = d.get("ville", ""),
                code_postal    = d.get("code_postal", ""),
                siren          = d.get("siren", ""),
                site_web       = d.get("site_web") or "",
                secteur        = d.get("code_naf", ""),
                **_codes_naf(d),
                sources        = list(d.get("_sources") or [SOURCE_SIRENE]),
                extra          = extra,
            )
            db.add(e)
            _selectionner(db, e, mode)
            if siret:
                par_siret[siret] = e
            if siren:
                par_siren.setdefault(siren, e)
            ajoutees += 1
        db.commit()
    finally:
        db.close()
    return ajoutees


def cles_connues(user_id: int, mode: str = MODE_DEFAUT) -> frozenset:
    """SIRET, SIREN et identifiants LBA des entreprises déjà sélectionnées
    dans le mode (une entreprise d'un autre mode reste à sélectionner)."""
    db = SessionLocal()
    try:
        cles = set()
        for e, _ in _du_mode(db, user_id, mode):
            extra = e.extra or {}
            cles.update(c for c in (extra.get("siret"), _siren(e), (extra.get("lba") or {}).get("identifiant")) if c)
        return frozenset(cles)
    finally:
        db.close()


def noter_source(user_id: int, sirets, source: str, sirens=()) -> int:
    """Ajoute source aux entreprises déjà en base retrouvées par une autre
    source : même SIRET, ou même SIREN (D59). Retourne le nombre
    d'entreprises complétées."""
    sirets, sirens = set(s for s in sirets if s), set(s for s in sirens if s)
    if not (sirets or sirens):
        return 0
    db = SessionLocal()
    try:
        n = sum(1 for e in db.query(Entreprise).filter_by(user_id=user_id)
                if ((e.extra or {}).get("siret") in sirets or _siren(e) in sirens) and _avec_source(e, source))
        db.commit()
        return n
    finally:
        db.close()


def completer_codes_naf(user_id: int, par_siret: dict) -> int:
    """Codes NAF manquants des entreprises déjà en base que Sirene a
    retrouvées (SIRET -> infos Sirene), D112. Retourne le nombre
    d'entreprises complétées."""
    par_siret = {s: d for s, d in par_siret.items() if s}
    if not par_siret:
        return 0
    db = SessionLocal()
    try:
        n = 0
        for e in db.query(Entreprise).filter_by(user_id=user_id):
            d = par_siret.get((e.extra or {}).get("siret"))
            if d is not None:
                avant = (e.naf_rev2, e.naf_2025)
                _completer_naf(e, d)
                n += (e.naf_rev2, e.naf_2025) != avant
        db.commit()
        return n
    finally:
        db.close()


def _fusionner_lba(e: Entreprise, infos_lba: dict, email: str) -> bool:
    """Entreprise déjà en base retrouvée par LBA : identifiants LBA notés,
    source « lba » ajoutée, email fourni par LBA ajouté s'il est nouveau et
    qu'elle n'a été contactée dans aucun mode. True si elle avait déjà une
    autre source (comptée « deux sources »)."""
    extra = dict(e.extra or {})
    extra["lba"] = infos_lba
    deux_sources = _avec_source(e, SOURCE_LBA)
    envoyee = any(m.mail_envoye for m in e.modes)
    if email and not envoyee and email not in (e.emails_trouves or []) and email not in _rejetees(e):
        e.emails_trouves = list(e.emails_trouves or []) + [email]
    if email:
        extra["emails_lba"] = sorted(set(extra.get("emails_lba") or []) | {email})
    e.extra = extra
    return deux_sources


def _nouvelle_entreprise_lba(user_id: int, d: dict, infos_lba: dict, email: str) -> Entreprise:
    """Entreprise à fort potentiel de LBA pas encore en base, source « lba »."""
    extra = {
        "siret":       d.get("siret", ""),
        "nom":         d.get("nom", ""),
        "code_naf":    d.get("code_naf", ""),
        "adresse":     d.get("adresse", ""),
        "departement": d.get("departement", ""),
        "taille":      d.get("taille", ""),
        "lba":         infos_lba,
        "geo":         d.get("geo"),                          # D220
    }
    if email:
        extra["emails_lba"] = [email]
    return Entreprise(
        user_id        = user_id,
        sources        = [SOURCE_LBA],
        nom_commercial = d.get("nom_commercial") or d.get("nom", ""),
        ville          = d.get("ville", ""),
        code_postal    = d.get("code_postal", ""),
        siren          = d.get("siren", ""),
        site_web       = d.get("site_web") or "",
        secteur        = d.get("code_naf", ""),
        **_codes_naf(d),
        emails_trouves = [email] if email else [],
        telephones     = [d["telephone"]] if d.get("telephone") else [],
        extra          = extra,
    )


def ajouter_entreprises_lba(user_id: int, liste: list[dict], maximum: int | None = None,
                            mode: str = MODE_DEFAUT) -> dict:
    """Entreprises à fort potentiel de La Bonne Alternance (normalisées par
    offres.la_bonne_alternance) dans les candidatures spontanées du mode
    (alternance), source « lba ». Dédoublonnage par SIRET avec toutes les
    entreprises de l'utilisateur (Sirene comprises, tous modes), puis par
    SIREN (un autre établissement de la même entreprise, D59), à défaut par
    identifiant LBA. Une entreprise déjà connue garde ses données et ajoute
    « lba » à ses sources (D44) ; connue seulement dans un autre mode, elle
    est sélectionnée dans celui-ci (comptée parmi les ajoutées, dans la
    limite). Un email fourni par LBA est ajouté à ses emails s'il n'y est
    pas et qu'elle n'a encore été contactée dans aucun mode. Les emails
    fournis par LBA sont notés dans extra["emails_lba"]. maximum :
    nouvelles entreprises du mode au plus (None : toutes). Retourne
    {"ajoutees", "deja_connues", "deux_sources" (déjà connues d'une autre
    source), "avec_email", "non_ajoutees"}."""
    bilan = {"ajoutees": 0, "deja_connues": 0, "deux_sources": 0, "avec_email": 0, "non_ajoutees": 0}
    db = SessionLocal()
    try:
        par_siret, par_siren, par_identifiant = _index_entreprises(db, user_id)
        for d in liste:
            infos_lba = {k: d.get(k, "") for k in ("identifiant", "candidature_id", "candidature_url", "libelle_naf",
                                                   "site_web")}   # site_web : source du scraper (D160)
            email = d.get("email") or ""
            email = "" if email_exclu(email) else email
            e = ((par_siret.get(d["siret"]) if d.get("siret") else None)
                 or (par_siren.get(d["siren"]) if d.get("siren") else None)
                 or (par_identifiant.get(infos_lba["identifiant"]) if infos_lba["identifiant"] else None))
            if e is not None:
                _completer_naf(e, d)
                if not _dans_le_mode(e, mode):
                    if maximum is not None and bilan["ajoutees"] >= maximum:
                        bilan["non_ajoutees"] += 1
                        continue
                    _selectionner(db, e, mode)
                    bilan["ajoutees"] += 1
                else:
                    bilan["deja_connues"] += 1
                if _fusionner_lba(e, infos_lba, email):
                    bilan["deux_sources"] += 1
                continue
            if maximum is not None and bilan["ajoutees"] >= maximum:
                bilan["non_ajoutees"] += 1
                continue
            if email:
                bilan["avec_email"] += 1
            e = _nouvelle_entreprise_lba(user_id, d, infos_lba, email)
            db.add(e)
            _selectionner(db, e, mode)
            if d.get("siret"):
                par_siret[d["siret"]] = e
            if d.get("siren"):
                par_siren.setdefault(d["siren"], e)
            if infos_lba["identifiant"]:
                par_identifiant[infos_lba["identifiant"]] = e
            bilan["ajoutees"] += 1
        db.commit()
    finally:
        db.close()
    return bilan


def lire_entreprises_envoyees(user_id: int, mode: str = MODE_DEFAUT) -> list[dict]:
    """
    Entreprises où un mail a été envoyé dans ce mode, pour le tableau de
    suivi (contactées avant la refonte comprises, notées « historique »).
    « À relancer » et date de relance prévue : une seule règle, celle de
    l'envoi programmé, selon le cas de la réponse (D283, boite/relances.py).
    """
    from boite.relances import infos_suivi
    db = SessionLocal()
    try:
        envoyees = [(e, m) for e, m in _du_mode(db, user_id, mode) if m.mail_envoye]
        ailleurs = contacts_autres_modes(db, user_id, mode, [e for e, _ in envoyees])
        relance = infos_suivi(user_id, envoyees)
        resultat = []
        for e, m in envoyees:
            statut = m.statut_suivi or "envoye"
            info = relance.get(e.id)
            if statut == "envoye" and info and info["maintenant"]:
                statut = "a_relancer"
            d = _entreprise_vers_dict(e, m, ailleurs.get(e.id, []))
            d["statut_suivi"] = statut
            d["relance"] = info or {}
            resultat.append((depuis_base(m.mail_envoye_le) or _TRES_ANCIEN, d))
        # Tri sur l'instant UTC (pas sur le texte affiché) : les plus récentes en premier
        resultat.sort(key=lambda paire: paire[0], reverse=True)
        return [d for _, d in resultat]
    finally:
        db.close()


def modifier_statut_suivi(user_id: int, entreprise_id: int, statut: str, mode: str = MODE_DEFAUT) -> bool:
    """Change le statut de suivi d'une entreprise dans ce mode (statuts de suivi, D107 et D146)."""
    from database.suivi_db import STATUTS_SUIVI
    valides = set(STATUTS_SUIVI)
    if statut not in valides:
        return False
    db = SessionLocal()
    try:
        m = (db.query(EntrepriseMode)
               .filter_by(user_id=user_id, entreprise_id=entreprise_id, mode=mode).first())
        if not m:
            return False
        from database.boite_db import noter_changement_manuel
        noter_changement_manuel(db, user_id, entreprise_id, mode, m.statut_suivi or "envoye", statut)
        m.statut_suivi = statut
        db.commit()
        return True
    finally:
        db.close()
