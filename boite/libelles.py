"""
boite/libelles.py
=================
Rangement Gmail des mails du Chasseur (D250), hors de la boîte de réception.

Pour chaque mail RATTACHÉ (réponse, bounce, réponse automatique, et mes
envois de candidature), retrouvé par son Message-ID dans « Tous les
messages » : libellé Chasseur/<Mode>/<Catégorie> posé (créé s'il n'existe
pas), puis libellé Boîte de réception retiré (archivé). Catégorie changée :
l'ancien libellé Chasseur est remplacé par le nouveau.

Garde-fous :
  - uniquement par X-GM-LABELS (UID STORE .SILENT), \\Seen relevé avant et
    après chaque lot, aucun changement toléré (boite/imap.py) ; jamais de
    suppression, de Corbeille, d'EXPUNGE ;
  - jamais sur un mail non rattaché (il n'est même pas cherché) ;
  - mail étoilé, important ou qui porte un libellé personnel : le libellé
    Chasseur est ajouté, mais il reste dans la boîte de réception ;
  - archivé une seule fois : un mail que j'ai remis dans la boîte de
    réception y reste, même si sa catégorie change ;
  - lecture seule par défaut (plan) ; écriture avec --appliquer
    (scripts/libelles_gmail.py), ou par le relevé horaire si
    BOITE_LIBELLES_GMAIL est activé. Annulation :
    scripts/annuler_libelles_gmail.py.
"""

from boite import mail
from boite.imap import (BOITE_DE_RECEPTION, RACINE_LIBELLES, Ecriture, ErreurImap, Lecture, chaine, depuis_utf7_imap,
                        libelle_du_chasseur)

MODES = {"stage": "Stage", "job": "Job", "alternance": "Alternance"}
A_REPONDRE, ACTION, POSITIF, REFUS, BOUNCE, AUTOMATIQUE, A_TRIER, ENVOYES, REPONDUE, AUTRE, ACCUSE = (
    "À répondre", "Action à faire", "Positif", "Refus", "Bounce", "Automatique", "À trier", "Envoyés",
    "Répondue", "Autre", "Accusé de réception")
CATEGORIES = (A_REPONDRE, ACTION, POSITIF, REFUS, BOUNCE, AUTOMATIQUE, A_TRIER, ENVOYES, REPONDUE, AUTRE, ACCUSE)


def _rien(*_a, **_k):
    pass


# ─── Catégorie et libellé ─────────────────────────────────────────────────────
def categorie_reponse(r) -> str:
    """Catégorie Gmail d'une réponse enregistrée (ligne de reponses), dans
    l'ordre : bounce ; à trier (seulement une décision à prendre : mode
    inconnu, catégorie incertaine) ; accusé de réception ; positif ; refus (gardés même après ma
    réponse) ; répondue (j'ai déjà répondu, sans action restante) ; action à
    faire (actions restantes, redirection) ; à répondre ; automatique ; autre
    (réponse humaine sans action). Le libellé attendu est recalculé à chaque relevé : si cette
    table change, les mails déjà libellés sont rerangés (D251)."""
    restantes = [a for a in (r.actions or []) if not a.get("faite")]
    if r.type == "bounce":
        return BOUNCE
    if r.etat == "a_trier" or not r.mode:
        return A_TRIER
    if r.type == "humaine" and r.categorie == "accuse":
        return ACCUSE              # accusé de réception (D270) : jamais Positif, ni action, ni réponse à faire
    if r.type == "humaine" and (r.categorie == "positive" or r.statut_apres == "entretien"):
        return POSITIF
    if r.type == "humaine" and r.categorie == "refus":
        return REFUS
    if r.etat == "repondue" and not restantes:
        return REPONDUE
    if restantes or (r.type == "humaine" and r.etat != "repondue" and r.categorie == "redirection"):
        return ACTION
    if r.type == "humaine" and r.etat != "repondue" and (r.categorie == "demande_infos"
                                                          or r.statut_apres == "a_repondre"):
        return A_REPONDRE
    if r.type == "automatique":
        return AUTOMATIQUE
    return AUTRE


A_FAIRE_LIBELLE = f"{RACINE_LIBELLES}/À faire"
A_RATTACHER_LIBELLE = f"{RACINE_LIBELLES}/À rattacher"     # posé par la personne (D269) : jamais retiré ici
VU_EN_RECEPTION, HORS_RECEPTION = "a_faire", "a_faire_hors"
PAR_ARCHIVE, PAR_SANS_OBJET, PAR_LIBELLE = "archive", "sans_objet", "libelle"   # boite.a_faire (fermetures)
EN_ECRITURE = "ecriture"       # ligne notée juste avant un archivage, pas encore confirmé (reprise après coupure)
DOMAINE_SEUL = "rattaché par le domaine seulement : reste dans la boîte de réception"


def libelle_vise(mode: str, action_ouverte: bool) -> str:
    """Libellé Gmail d'un mail rattaché (D280) : « Chasseur/À faire » tant
    qu'une action est ouverte (il reste dans la boîte de réception),
    « Chasseur/Stage », « Chasseur/Job »... pour tout le reste (sorti de la
    boîte de réception). La catégorie détaillée ne vit plus que dans l'application."""
    if action_ouverte or mode not in MODES:
        return A_FAIRE_LIBELLE
    return f"{RACINE_LIBELLES}/{MODES[mode]}"


def libelle(mode: str, categorie: str) -> str:
    """« Chasseur/Stage/À répondre » ; sans mode (candidature à choisir) : « Chasseur/À trier »."""
    return f"{RACINE_LIBELLES}/{MODES[mode]}/{categorie}" if mode in MODES else f"{RACINE_LIBELLES}/{A_TRIER}"


def vrai_message_id(mid: str) -> bool:
    """Message-ID retrouvable dans la boîte (pas une empreinte faite par le relevé)."""
    return bool(mid) and mid.startswith("<") and mid.endswith(">") and not mid.endswith("@chasseur>")


def raison_de_garder(infos: dict) -> str:
    """Étoilé, important ou libellé personnel : le mail reste dans la boîte
    de réception ("" sinon). Les libellés du Chasseur ne sont pas personnels."""
    drapeaux, libelles = set(infos.get("drapeaux") or ()), list(infos.get("libelles") or [])
    if "\\Flagged" in drapeaux or "\\Starred" in libelles:
        return "étoilé"
    if "\\Important" in libelles:
        return "marqué important"
    perso = [x for x in libelles if not x.startswith("\\") and not libelle_du_chasseur(x)]
    return f"libellé personnel « {perso[0]} »" if perso else ""


# ─── Base ─────────────────────────────────────────────────────────────────────
def mails_rattaches(user_id: int) -> list[dict]:
    """Mails rattachés en base : [{message_id, date, entreprise, mode, sens, libelle}],
    avec leur rangement déjà fait (deja : {libelle, etat, archive} ou None)."""
    from database.connexion import SessionLocal
    from database.models import Entreprise, Envoi, LibelleGmail, ReponseMail
    db = SessionLocal()
    try:
        deja = {x.message_id: {"libelle": x.libelle, "etat": x.etat, "archive": x.archive}
                for x in db.query(LibelleGmail).filter_by(user_id=user_id)}
        envois = db.query(Envoi).filter_by(user_id=user_id).all()
        # Adresses écrites : critère « adresse » (D280) ; celles d'un envoi, et toutes celles notées contactées
        from database.models import EmailContacte
        toutes = {(x or "").strip().lower() for (x,) in db.query(EmailContacte.email).filter_by(user_id=user_id)}
        contactees = {}
        for e in envois:
            contactees.setdefault(e.entreprise_id, set()).update(a.lower() for a in e.destinataires or [])
        reponses = db.query(ReponseMail).filter_by(user_id=user_id).all()
        ids = {e.entreprise_id for e in envois} | {r.entreprise_id for r in reponses if r.entreprise_id}
        from spontanees.noms_entreprise import nom_montre
        noms = {e.id: nom_montre(e) for e in db.query(Entreprise).filter(Entreprise.id.in_(ids))} if ids else {}
        from boite import a_faire
        out = [{"message_id": e.message_id, "date": e.envoye_le, "entreprise": noms.get(e.entreprise_id, ""),
                "mode": e.mode, "sens": "envoyé", "libelle": libelle_vise(e.mode, False), "reponse_id": None}
               for e in envois]
        out += [{"message_id": r.message_id, "date": r.recu_le, "entreprise": noms.get(r.entreprise_id, ""),
                 "mode": r.mode, "sens": r.type, "libelle": libelle_vise(r.mode, a_faire.ouverte(r)),
                 "reponse_id": r.id, "fort": lien_fort(r, contactees.get(r.entreprise_id, set()) | toutes),
                 # « Annuler » après « J'ai postulé » (D288) : à remettre où il était
                 "remettre_demande": bool((a_faire.action(r) or {}).get(a_faire.REMETTRE))}
                for r in reponses]
        for m in out:
            m["deja"] = deja.get(m["message_id"])
        return out
    finally:
        db.close()


def lien_fort(r, adresses: set[str]) -> bool:
    """Réponse rattachée par le fil (Message-ID d'un envoi cité) ou venue
    d'une adresse écrite (bounce : qui vise une adresse écrite). Sinon (domaine contacté et vocabulaire de
    candidature seulement), l'application ne la sort jamais de la boîte de
    réception (D280). La conversation Gmail d'un envoi compte aussi
    (planifier)."""
    if r.envoi_id is not None:
        return True
    de = (r.adresse if r.type == "bounce" else r.expediteur) or ""     # bounce : l'adresse visée
    return de.strip().lower() in adresses


def noter(user_id: int, lignes: list[dict]):
    """Rangement noté (une ligne par Message-ID) : libellé, état, archivé."""
    from database.connexion import SessionLocal
    from database.dates import maintenant_utc
    from database.models import LibelleGmail
    lignes = [x for x in lignes if x["message_id"]]          # mails non rattachés (passage D280) : rien à noter
    if not lignes:
        return
    db = SessionLocal()
    try:
        existants = {x.message_id: x for x in db.query(LibelleGmail).filter(
            LibelleGmail.user_id == user_id, LibelleGmail.message_id.in_([x["message_id"] for x in lignes]))}
        for x in lignes:
            ligne = existants.get(x["message_id"]) or LibelleGmail(user_id=user_id, message_id=x["message_id"])
            ligne.libelle, ligne.etat, ligne.range_le = x["libelle"], x["etat"], maintenant_utc()
            # \\Inbox remis par l'application : plus « archivé par nous », un archivage suivant sera celui de la personne
            if x.get("constate") is not None:       # état vu dans Gmail : \\Inbox retiré par nous et toujours absent
                ligne.archive = bool(x["constate"])
            else:
                ligne.archive = False if x.get("remis") else bool(ligne.archive) or bool(x.get("archive"))
            db.add(ligne)
        db.commit()
    finally:
        db.close()


# ─── Plan (lecture seule) ─────────────────────────────────────────────────────
def _retrouver(lecture: Lecture, message_ids: list[str]) -> dict[str, list[int]]:
    """{Message-ID: [uid...]} dans le dossier ouvert, par HEADER Message-ID
    puis comparaison exacte de l'en-tête (la recherche IMAP est une sous-chaîne)."""
    if not message_ids:
        return {}
    uids = lecture.chercher_par_lots([], [f"HEADER Message-ID {chaine(m)}" for m in message_ids])
    voulus, out = set(message_ids), {}
    for uid, octets in lecture.entetes(uids, ["MESSAGE-ID"]).items():
        mid = mail.message_id(mail.lire(octets))
        if mid in voulus:
            out.setdefault(mid, []).append(uid)
    return out


def ancien_libelle(nom: str) -> str:
    """Libellé d'avant D280 (« Chasseur/Stage/Refus », « Chasseur/À trier ») :
    le libellé du mode qui le remplace ; "" si ce n'en est pas un."""
    parties = nom.split("/")
    if nom == f"{RACINE_LIBELLES}/{A_TRIER}":
        return A_FAIRE_LIBELLE
    if len(parties) == 3 and parties[0] == RACINE_LIBELLES and parties[1] in MODES.values():
        return f"{RACINE_LIBELLES}/{parties[1]}"
    return ""


def _orphelins(lecture: Lecture, connus: set[int]) -> list[dict]:
    """Mails qui portent un ancien libellé de catégorie sans être rattachés
    (candidatures d'avant le Message-ID noté, mails d'une conversation
    libellée dans Gmail) : l'ancien libellé remplacé par celui du mode, rien
    d'autre (jamais déplacés)."""
    anciens = sorted(x for x in lecture.libelles_existants() if ancien_libelle(x))
    uids = set()
    for nom in anciens:
        uids.update(lecture.chercher_libelle(nom))
    uids = sorted(uids - connus)
    infos = lecture.drapeaux_et_libelles(uids)
    out = []
    for u in uids:
        actuels = [depuis_utf7_imap(x) for x in (infos.get(u) or {}).get("libelles", [])]
        vieux = [x for x in actuels if ancien_libelle(x)]
        nouveaux = sorted({ancien_libelle(x) for x in vieux})
        out.append({"uid": u, "message_id": "", "date": None, "entreprise": "", "mode": "", "sens": "non rattaché",
                    "libelle": nouveaux[0], "ajouter": [x for x in nouveaux if x not in actuels], "retirer": vieux,
                    "archive": False, "garde": "", "exclu": "", "libelles_avant": actuels, "orphelin": True,
                    "etat": "range", "fermer": "", "remettre": False, "reponse_id": None,
                    "fil": (infos.get(u) or {}).get("fil", "")})
    return out


def planifier(user_id: int, *, compte: dict | None = None, fabrique=None, seulement_a_faire: bool = False,
              passage: bool = False, revenir=None) -> dict:
    """Ce que le rangement ferait, sans rien changer (EXAMINE, FETCH
    X-GM-LABELS). seulement_a_faire : les seuls mails dont le libellé visé
    n'est pas encore noté (relevé horaire) ; aucune connexion s'il n'y en a
    pas. Retourne {"mails": [...], "dossier", "uidvalidity", "commandes"} ;
    chaque mail : date, entreprise, mode, sens, libelle, uid, ajouter,
    retirer, archive (bool), garde (raison de rester dans la boîte de
    réception), exclu (raison de ne rien faire)."""
    from shared.compte_envoi import _compte_complet
    mails = mails_rattaches(user_id)
    if seulement_a_faire:      # « À faire » relu à chaque relevé : archivé par la personne ? (D280)
        mails = [m for m in mails if not m["deja"] or m["deja"]["libelle"] != m["libelle"]
                 or m["libelle"] == A_FAIRE_LIBELLE]
    plan = {"mails": mails, "dossier": None, "uidvalidity": None, "commandes": []}
    for m in mails:
        m.update(uid=None, ajouter=[], retirer=[], archive=False, garde="", exclu="", libelles_avant=[])
    if not mails and not passage:
        return plan
    par_mid = {}
    for m in mails:
        par_mid.setdefault(m["message_id"], []).append(m)
    for mid, groupe in par_mid.items():
        if len(groupe) > 1:
            for m in groupe:
                m["exclu"] = "Message-ID noté deux fois en base"
        elif not vrai_message_id(mid):
            groupe[0]["exclu"] = "sans vrai Message-ID"
    cherches = [m["message_id"] for m in mails if not m["exclu"]]
    lecture = Lecture(compte or _compte_complet(user_id), fabrique, libelles=True)
    with lecture:
        dossier = lecture.dossiers_speciaux().get("\\All")
        if not dossier:
            raise ErreurImap("Dossier « Tous les messages » (\\All) introuvable : rien n'est rangé.")
        lecture.examiner(dossier)
        plan.update(dossier=dossier, uidvalidity=lecture.uidvalidity)
        trouves = _retrouver(lecture, cherches)
        infos = lecture.drapeaux_et_libelles(sorted({u for us in trouves.values() for u in us}))
        orphelins = _orphelins(lecture, {u for us in trouves.values() for u in us}) if passage else []
        plan["commandes"] = list(lecture.commandes)
    for m in mails:
        if m["exclu"]:
            continue
        uids = trouves.get(m["message_id"], [])
        if not uids:
            m["exclu"] = "introuvable dans « Tous les messages »"
            continue
        if len(uids) > 1:
            m["exclu"] = f"{len(uids)} mails avec ce Message-ID"
            continue
        m["uid"] = uid = uids[0]
        i = dict(infos.get(uid) or {})
        i["libelles"] = [depuis_utf7_imap(x) for x in i.get("libelles", [])]
        m["libelles_avant"], m["fil"] = i["libelles"], i.get("fil", "")
        m["revenir"] = frozenset(revenir) if passage and revenir is not None else None
        m["_infos"] = i
    # Même conversation Gmail qu'un de mes envois : lien fort, comme le fil cité (D280)
    fils_envois = {m["fil"] for m in mails if m["sens"] == "envoyé" and m.get("fil") and "_infos" in m}
    for m in mails:
        if "_infos" in m:
            if not m.get("fort", True) and m["fil"] in fils_envois:
                m["fort"] = True
            m.update(changement(m, m.pop("_infos")))
    # Non rattaché (D280) : touché seulement dans la conversation d'un mail rattaché (critère du fil),
    # jamais déplacé ; sinon laissé intact
    fils = {m["fil"] for m in mails if m.get("fil") and not m["exclu"]}
    for o in orphelins:
        if not o["fil"] or o["fil"] not in fils:
            o.update(exclu="non rattaché, hors d'une conversation suivie : laissé intact", ajouter=[], retirer=[])
    plan["mails"] += orphelins
    return plan


def changement(m: dict, infos: dict) -> dict:
    """{ajouter, retirer, archive, garde, etat, fermer, remettre} pour ce
    mail, d'après ses libellés actuels (D280).
    « À faire » : il reste dans la boîte de réception. Vu dedans par
    l'application avec le libellé « Chasseur/À faire », puis absent sans
    qu'elle l'en ait sorti et portant toujours ce libellé : la personne l'a
    archivé, l'action est fermée (fermer) et il prend le libellé du mode.
    Un archivage ne ferme rien sans ce libellé. Libellé « À faire » posé et
    noté par l'application puis retiré, le mail dans la boîte ou non : la
    personne a fermé l'action (PAR_LIBELLE), le mail reste où il est.
    L'application ne retire ce libellé qu'une action déjà fermée.
    Sorti par l'application avant D280 : jamais remis tout seul. Au passage
    (scripts/passer_libelles.py), remis dans la boîte de réception s'il est
    choisi (revenir), sinon son action est jugée sans objet et fermée ; sans
    choix, laissé où il est. Jamais vu dedans (filtre de la personne,
    archivé avant le relevé) : laissé où il est, l'action reste ouverte.
    Libellé du mode : sorti de la boîte de réception, sauf étoilé,
    important, libellé personnel, remis dedans par la personne après un
    premier rangement, ou rattaché par le domaine seul (lien_fort)."""
    actuels = list(infos.get("libelles") or [])
    deja = m.get("deja") or {}
    vise = m.setdefault("libelle_origine", m["libelle"])    # relu avant d'écrire : même point de départ
    sortie = {"etat": "range", "fermer": "", "remettre": False, "a_choisir": False}
    dans_reception = BOITE_DE_RECEPTION in actuels
    laisser = False
    if (vise == A_FAIRE_LIBELLE and m.get("remettre_demande") and not dans_reception and deja.get("archive")
            and m.get("reponse_id")):
        # « Annuler » après « J'ai postulé » (D288) : sorti par l'application, il revient dans la
        # boîte de réception avec « À faire », exactement où il était avant le clic
        sortie.update(remettre=True, etat=VU_EN_RECEPTION)
    elif (vise == A_FAIRE_LIBELLE and A_FAIRE_LIBELLE not in actuels and m.get("reponse_id")
            and deja.get("libelle") == A_FAIRE_LIBELLE and deja.get("etat") in (VU_EN_RECEPTION, HORS_RECEPTION)):
        # « À faire » posé et noté par l'application, puis retiré : c'est la personne (l'application ne
        # le retire qu'une action déjà fermée, notée avant d'écrire). Fermée ; le mail reste où il est.
        vise = libelle_vise(m["mode"], False)
        sortie["fermer"], laisser = PAR_LIBELLE, True
    elif vise == A_FAIRE_LIBELLE and not dans_reception:
        if (deja.get("etat") == VU_EN_RECEPTION and deja.get("libelle") == A_FAIRE_LIBELLE
                and A_FAIRE_LIBELLE in actuels and not deja.get("archive") and m.get("reponse_id")):
            vise = libelle_vise(m["mode"], False)               # archivé par la personne : c'est fait
            sortie["fermer"] = PAR_ARCHIVE
        elif deja.get("archive") and m.get("reponse_id") and m.get("revenir") is not None:
            if m["reponse_id"] in m["revenir"]:                 # passage : choisie, elle revient
                sortie.update(remettre=True, etat=VU_EN_RECEPTION)
            else:                                               # passage : jugée sans objet
                vise = libelle_vise(m["mode"], False)
                sortie["fermer"] = PAR_SANS_OBJET
        else:
            sortie.update(etat=HORS_RECEPTION, a_choisir=bool(deja.get("archive") and m.get("reponse_id")))
    elif vise == A_FAIRE_LIBELLE:
        sortie["etat"] = VU_EN_RECEPTION
    m["libelle"] = vise
    chasseur = [x for x in actuels if libelle_du_chasseur(x) and x != A_RATTACHER_LIBELLE]
    ajouter = [] if vise in chasseur else [vise]
    retirer = [x for x in chasseur if x != vise]
    archive, garde = False, ""
    if sortie["remettre"]:
        ajouter.append(BOITE_DE_RECEPTION)
    elif vise != A_FAIRE_LIBELLE and dans_reception:
        if laisser:
            garde = "action fermée en retirant « À faire » : reste où il est"
        elif deja.get("etat") == "range":
            garde = "déjà rangé une fois : remis dans la boîte de réception, il y reste"
        elif not m.get("fort", True):
            garde = DOMAINE_SEUL
        elif raison := raison_de_garder(infos):
            garde = raison
        else:
            archive = True
            retirer.append(BOITE_DE_RECEPTION)
    return {"ajouter": ajouter, "retirer": retirer, "archive": archive, "garde": garde, **sortie}


# ─── Écriture ─────────────────────────────────────────────────────────────────
class Coupure(ErreurImap):
    """Écriture interrompue (connexion coupée...) : ce qui était fait est noté."""

    def __init__(self, message: str, sortie: dict):
        super().__init__(message)
        self.sortie = sortie


def _avant_archivage(user_id: int, message_ids: list[str]) -> None:
    """Noté AVANT de sortir des mails de la boîte de réception : « archivé
    par l'application ». Coupé avant l'écriture, le mail est encore dans la
    boîte : la reprise le voit et refait ou le laisse (jamais un geste de la
    personne). Ligne nouvelle : état EN_ECRITURE, sans libellé noté."""
    from database.connexion import SessionLocal
    from database.dates import maintenant_utc
    from database.models import LibelleGmail
    with SessionLocal() as db:
        existants = {x.message_id: x for x in db.query(LibelleGmail).filter(
            LibelleGmail.user_id == user_id, LibelleGmail.message_id.in_(message_ids))}
        for mid in message_ids:
            ligne = existants.get(mid) or LibelleGmail(user_id=user_id, message_id=mid, libelle="",
                                                       etat=EN_ECRITURE, range_le=maintenant_utc())
            ligne.archive = True
            db.add(ligne)
        db.commit()


def appliquer(user_id: int, plan: dict, *, compte: dict | None = None, fabrique=None, journal=_rien) -> dict:
    """Écrit le plan : libellés créés, posés, retirés, mails archivés ;
    chaque mail relu juste avant (étoilé ou libellé personnel entre-temps :
    il reste dans la boîte de réception). Rangement noté en base, même pour
    un mail déjà bien rangé ou introuvable (le relevé horaire ne le refait
    pas). Retourne {"ranges", "archives", "remis", "gardes", "fermees",
    "ecartes", "crees", "commandes"}.
    Coupure en route (D280) : la base suit Gmail lot par lot. Avant les
    écritures d'un lot : actions fermées par un geste de la personne (vrai
    quoi qu'il arrive à l'écriture) et archivages à venir notés ; après :
    le rangement du lot noté. Les écritures vont dans l'ordre sûr (poser,
    retirer, sortir de la boîte de réception en dernier). Relancer reprend
    sans risque : le plan est refait d'après Gmail. Une coupure lève
    Coupure, avec ce qui était fait."""
    from database import boite_db
    from database.dates import maintenant_utc
    from shared.compte_envoi import _compte_complet
    mails = plan["mails"]
    par_uid = {m["uid"]: m for m in mails if m["uid"] is not None and not m["exclu"]}
    changements = {u: {"ajouter": m["ajouter"], "retirer": m["retirer"]} for u, m in par_uid.items()
                   if m["ajouter"] or m["retirer"]}
    sortie = {"ranges": 0, "archives": 0, "remis": 0, "gardes": 0, "fermees": 0, "ecartes": {}, "crees": [],
              "commandes": []}

    def constate(m):           # « archivé par nous » d'après Gmail : retiré par nous et toujours absent
        return bool((m.get("deja") or {}).get("archive")) and BOITE_DE_RECEPTION not in m["libelles_avant"]

    a_noter = [{"message_id": m["message_id"], "libelle": m["libelle"], "etat": "introuvable", "archive": False}
               for m in mails if m["exclu"].startswith("introuvable")]
    a_noter += [{"message_id": m["message_id"], "libelle": m["libelle"], "etat": m.get("etat", "range"),
                 "constate": constate(m)} for u, m in par_uid.items() if u not in changements]

    def fermer(m):
        if m.get("fermer") and not m.get("fermee") and m.get("reponse_id"):
            m["fermee"] = True
            if boite_db.fermer_action(user_id, m["reponse_id"], m["fermer"], maintenant_utc()):
                sortie["fermees"] += 1

    def controle(uid, infos):
        m = par_uid[uid]
        if m.get("orphelin"):          # non rattaché : l'ancien libellé seulement, jamais déplacé
            actuels = [depuis_utf7_imap(x) for x in infos.get("libelles", [])]
            return {"ajouter": [x for x in m["ajouter"] if x not in actuels],
                    "retirer": [x for x in m["retirer"] if x in actuels]}
        relu = changement(m, {**infos, "libelles": infos.get("libelles", [])})
        if relu["garde"] and m["archive"]:
            m.update(archive=False, garde=relu["garde"] + " (vu au dernier moment)")
        return {"ajouter": relu["ajouter"], "retirer": relu["retirer"]}

    def avant_lot(lot):
        for u in lot:
            fermer(par_uid[u])          # geste de la personne déjà vu : fermé avant d'écrire
        sortants = [par_uid[u]["message_id"] for u, ch in lot.items()
                    if BOITE_DE_RECEPTION in ch.get("retirer", ()) and par_uid[u]["message_id"]]
        if sortants:
            _avant_archivage(user_id, sortants)

    def apres_lot(lot):
        lignes = []
        for u, ch in lot.items():
            m = par_uid[u]
            archive = BOITE_DE_RECEPTION in ch.get("retirer", ())
            remis = BOITE_DE_RECEPTION in ch.get("ajouter", ())
            lignes.append({"message_id": m["message_id"], "libelle": m["libelle"], "etat": m.get("etat", "range"),
                           "archive": archive, "remis": remis})
            sortie["ranges"] += 1
            sortie["archives"] += archive
            sortie["remis"] += remis
            if remis and m.get("remettre_demande") and m.get("reponse_id"):
                boite_db.remis_en_reception(user_id, m["reponse_id"])
        noter(user_id, lignes)

    if changements:
        try:
            with Ecriture(compte or _compte_complet(user_id), fabrique) as ecriture:
                sortie["crees"] = ecriture.creer_libelles({par_uid[u]["libelle"] for u in changements})
                r = ecriture.modifier_libelles(plan["dossier"], plan["uidvalidity"], changements, controle,
                                               avant_lot=avant_lot, apres_lot=apres_lot)
                sortie["commandes"] = list(ecriture.commandes)
        except ErreurImap as e:
            noter(user_id, a_noter)       # déjà bien rangés : vrai sans écriture
            raise Coupure(str(e), sortie) from None
        sortie["ecartes"] = r["ecartes"]
        for u in changements:
            if u not in r["faits"] and u not in r["ecartes"]:      # rien à faire au dernier moment : déjà bien rangé
                m = par_uid[u]
                a_noter.append({"message_id": m["message_id"], "libelle": m["libelle"],
                                "etat": m.get("etat", "range"), "constate": constate(m)})
    sortie["gardes"] = sum(1 for m in par_uid.values() if m["garde"])
    # Fermetures sans écriture (déjà bien rangé) ; conversation notée pour « Ouvrir dans Gmail »
    for m in par_uid.values():
        if not m.get("orphelin") and (m["uid"] not in changements or m["uid"] in sortie["ecartes"]):
            fermer(m)
        if m.get("fil") and m.get("reponse_id"):
            boite_db.noter_fil(user_id, m["message_id"], m["fil"])
    noter(user_id, a_noter)
    journal(resume_rangement(sortie))
    return sortie


def resume_rangement(sortie: dict) -> str:
    return (f"Gmail : {sortie['ranges']} mail(s) rangé(s) ; {sortie['archives']} sorti(s) de la boîte de réception, "
            f"{sortie['remis']} remis dedans, {sortie['gardes']} laissé(s) dedans (étoilé, important, libellé "
            f"personnel, rattaché par le domaine seul...) ; {sortie['fermees']} action(s) fermée(s).")


def ranger_au_fil_de_l_eau(user_id: int, *, fabrique=None, journal=_rien) -> dict | None:
    """Relevé horaire : range les seuls mails nouveaux ou de catégorie
    changée, si BOITE_LIBELLES_GMAIL est activé (None sinon)."""
    from shared import config
    if not config.libelles_gmail_actifs():
        return None
    plan = planifier(user_id, fabrique=fabrique, seulement_a_faire=True)
    if not plan["mails"]:
        return {"ranges": 0, "archives": 0, "gardes": 0, "ecartes": {}, "crees": [], "commandes": []}
    return appliquer(user_id, plan, fabrique=fabrique, journal=journal)


# ─── Annulation ───────────────────────────────────────────────────────────────
def planifier_annulation(user_id: int, *, compte: dict | None = None, fabrique=None) -> dict:
    """Mails qui portent un libellé du Chasseur, et mails que le rangement a
    archivés : libellés Chasseur à retirer, \\Inbox à remettre (seulement
    s'il l'a retiré). Lecture seule."""
    from database.connexion import SessionLocal
    from database.models import LibelleGmail
    from shared.compte_envoi import _compte_complet
    db = SessionLocal()
    try:
        archives = {x.message_id for x in db.query(LibelleGmail).filter_by(user_id=user_id, archive=True)}
    finally:
        db.close()
    lecture = Lecture(compte or _compte_complet(user_id), fabrique, libelles=True)
    with lecture:
        dossier = lecture.dossiers_speciaux().get("\\All")
        if not dossier:
            raise ErreurImap("Dossier « Tous les messages » (\\All) introuvable.")
        nos_libelles = sorted(x for x in lecture.libelles_existants() if libelle_du_chasseur(x))
        lecture.examiner(dossier)
        uids = set()
        for nom in nos_libelles:
            uids.update(lecture.chercher_libelle(nom))
        par_mid = _retrouver(lecture, sorted(m for m in archives if vrai_message_id(m)))
        uids.update(u for us in par_mid.values() for u in us)
        uids = sorted(uids)
        infos = lecture.drapeaux_et_libelles(uids)
        mids = {u: mail.message_id(mail.lire(o)) for u, o in lecture.entetes(uids, ["MESSAGE-ID"]).items()}
        commandes = list(lecture.commandes)
    mails = []
    for u in uids:
        actuels = [depuis_utf7_imap(x) for x in (infos.get(u) or {}).get("libelles", [])]
        retirer = [x for x in actuels if libelle_du_chasseur(x)]
        remettre = mids.get(u) in archives and BOITE_DE_RECEPTION not in actuels
        if retirer or remettre:
            mails.append({"uid": u, "message_id": mids.get(u, ""), "retirer": retirer, "remettre": remettre})
    return {"mails": mails, "dossier": dossier, "uidvalidity": lecture.uidvalidity, "libelles": nos_libelles,
            "commandes": commandes}


def annuler(user_id: int, plan: dict, *, compte: dict | None = None, fabrique=None) -> dict:
    """Retire les libellés du Chasseur, remet dans la boîte de réception les
    mails que le rangement en a sortis, puis oublie le rangement en base
    (les libellés vides restent dans Gmail : rien n'est supprimé)."""
    from database.connexion import SessionLocal
    from database.models import LibelleGmail
    from shared.compte_envoi import _compte_complet
    changements = {m["uid"]: {"retirer": m["retirer"], "ajouter": [BOITE_DE_RECEPTION] if m["remettre"] else []}
                   for m in plan["mails"]}
    r = {"faits": {}, "ecartes": {}}
    if changements:
        with Ecriture(compte or _compte_complet(user_id), fabrique) as ecriture:
            r = ecriture.modifier_libelles(plan["dossier"], plan["uidvalidity"], changements)
    db = SessionLocal()
    try:
        db.query(LibelleGmail).filter_by(user_id=user_id).delete()
        db.commit()
    finally:
        db.close()
    return {"retires": len(r["faits"]), "remis": sum(1 for ch in r["faits"].values() if ch.get("ajouter")),
            "ecartes": r["ecartes"]}
