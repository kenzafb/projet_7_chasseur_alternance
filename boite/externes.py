"""
boite/externes.py
=================
Candidatures faites hors de l'application (D269), repérées au relevé et
proposées dans « À traiter » ; rien n'est créé sans confirmation.

  - accusés de réception : mail non rattaché, reçu après la date de départ
    (CANDIDATURES_EXTERNES_DEPUIS, la date de la migration par défaut),
    dont l'objet ressemble à un accusé (boite.confirmations), quel que soit
    l'expéditeur ;
  - libellé Gmail « Chasseur/À rattacher » : tout mail qui le porte, quelle
    que soit sa date, proposé pour créer une candidature ou le rattacher à
    une existante.

Statut proposé : le texte du mail proposé (lu par BODY.PEEK, drapeaux
relevés avant et après) passe dans le tri du relevé (boite.tri.trier,
phrase justifiée D231) : refus → « Refusée », positive → « Entretien »,
sinon « Envoyée ». Accusés et refus des logiciels de recrutement sont
souvent des envois automatiques : ils sont triés quand même.

Lecture seule : SEARCH (SUBJECT, X-GM-LABELS), en-têtes, puis le corps des
seuls mails proposés. Un mail écarté n'est ni gardé ni journalisé ; seul un
mail proposé est noté (table propositions_externes), une seule fois par
Message-ID. Seule écriture dans la boîte : le libellé « À rattacher »
retiré après traitement (retirer_libelles), s'il est encore là.
"""

from boite import confirmations, mail
from boite.imap import RACINE_LIBELLES, ErreurImap, Ecriture, Lecture, chaine, date_imap, ou, utf7_imap
from boite.rattachement import AUCUN, Rattacheur

A_RATTACHER = f"{RACINE_LIBELLES}/À rattacher"
ACCUSE, LIBELLE = "accuse", "a_rattacher"
# En-têtes lus pour décider (jamais le corps)
ENTETES = mail.ENTETES


def criteres_accuses(depuis, mon_adresse: str) -> list[str]:
    """Recherche côté serveur : depuis la date, pas de moi, objet qui contient un des termes ASCII."""
    prefixe = ["SINCE", date_imap(depuis)]
    if mon_adresse:
        prefixe += ["NOT", "FROM", chaine(mon_adresse)]
    return prefixe + [ou([f"SUBJECT {chaine(t)}" for t in confirmations.TERMES_RECHERCHE])]


def criteres_libelle() -> list[str]:
    return ["X-GM-LABELS", chaine(utf7_imap(A_RATTACHER))]


def examiner(msg, *, identifiant: str, mon_adresse: str, connus: set, rattacheur, depuis=None) -> dict:
    """Ce qu'on fait d'un mail repéré par l'objet : {"statut", "raison"} et,
    s'il est proposé, le pré-remplissage. statut : moi | connu | rattache |
    avant_depart | ecarte | propose."""
    expediteur = mail.adresse(msg.get("From"))
    objet = mail.objet(msg)
    if expediteur == mon_adresse:
        return {"statut": "moi", "raison": "écrit par moi"}
    if identifiant in connus:
        return {"statut": "connu", "raison": "déjà noté"}
    if mail.semble_bounce(msg):
        return {"statut": "ecarte", "raison": "bounce"}
    if rattacheur is not None and rattacheur.rattacher(msg)["statut"] != AUCUN:
        return {"statut": "rattache", "raison": "rattaché par le relevé"}
    recu = mail.date(msg)
    if depuis is not None and recu is not None and recu < depuis:
        return {"statut": "avant_depart", "raison": "reçu avant la date de départ"}
    if raison := confirmations.raison_exclusion(objet):
        return {"statut": "ecarte", "raison": raison}
    if not confirmations.ressemble_a_un_accuse(objet):
        return {"statut": "ecarte", "raison": "objet sans motif d'accusé"}
    return {"statut": "propose", "raison": "", **proposition(msg, identifiant, ACCUSE)}


def nom_expediteur(msg) -> str:
    """Nom affiché de l'expéditeur, décodé (=?UTF-8?...?=)."""
    from email.header import decode_header, make_header
    from email.utils import parseaddr
    brut = str(msg.get("From") or "")
    try:
        brut = str(make_header(decode_header(brut)))
    except Exception:
        pass
    return " ".join(parseaddr(brut)[0].split())


def proposition(msg, identifiant: str, origine: str) -> dict:
    """Champs d'une proposition d'après les en-têtes."""
    nom = nom_expediteur(msg)
    expediteur = mail.adresse(msg.get("From"))
    objet = mail.objet(msg)
    return {"message_id": identifiant, "origine": origine, "recu_le": mail.date(msg), "expediteur": expediteur,
            "nom_expediteur": nom[:200], "objet": objet, "type_mail": mail.type_de(msg),
            **confirmations.proposer(nom, expediteur, objet)}


# ─── Statut proposé d'après le tri du relevé (D231) ──────────────────────────
STATUT_PAR_CATEGORIE = {"refus": "refus", "positive": "entretien"}   # accuse (D270) et le reste : « Envoyée »


def trier(texte: str, avec_ia: bool) -> dict:
    """{"categorie", "justification", "raison_a_trier", "statut_propose"}."""
    if not avec_ia:
        return {"categorie": "", "justification": "", "raison_a_trier": "tri par l'IA non demandé",
                "statut_propose": "envoye"}
    from boite import tri
    t = tri.trier(texte)
    statut = STATUT_PAR_CATEGORIE.get(t["categorie"], "envoye") if not t["a_trier"] else "envoye"
    return {"categorie": t["categorie"], "justification": t["justification"], "raison_a_trier": t["a_trier"],
            "statut_propose": statut}


def date_de_depart(user_id: int, maintenant=None):
    """users.externes_depuis ; posée à maintenant si vide (premier relevé d'un nouveau compte)."""
    from database.connexion import SessionLocal
    from database.dates import depuis_base, maintenant_utc
    from database.models import User
    with SessionLocal() as db:
        u = db.get(User, user_id)
        if u.externes_depuis is None:
            u.externes_depuis = maintenant or maintenant_utc()
            db.commit()
        return depuis_base(u.externes_depuis)


def _a_rattacher(msg, identifiant: str, mon_adresse: str, connus: set) -> dict:
    """Mail portant « Chasseur/À rattacher » : proposé quelle que soit sa date.
    Écrit par moi : candidature envoyée hors de l'application, entreprise
    d'après le destinataire."""
    if identifiant in connus:
        return {"statut": "connu", "raison": "déjà noté"}
    p = proposition(msg, identifiant, LIBELLE)
    if p["expediteur"] == mon_adresse:
        dest = [a for a in mail.adresses(msg, "To") + mail.adresses(msg, "Cc") if a != mon_adresse]
        e, _src = confirmations.entreprise("", dest[0], p["objet"]) if dest else ("", "")
        p.update(type_mail="envoye", destinataires=dest, entreprise=e, plateforme="")
    return {"statut": "propose", "raison": "", **p}


def reperer(user_id: int, *, compte: dict | None = None, fabrique=None, avec_ia: bool = True, maintenant=None,
            journal=None) -> dict:
    """Accusés et mails « À rattacher » repérés, triés, notés comme propositions.
    Retourne {"proposees", "accuses", "a_rattacher", "alertes"}."""
    from database import boite_db, externes_db
    from database.dates import maintenant_utc
    from boite.releve import _identifiant
    from shared.compte_envoi import _compte_complet
    log = journal or (lambda *_a, **_k: None)
    compte = compte or _compte_complet(user_id)
    maintenant = maintenant or maintenant_utc()
    mon_adresse = (compte.get("adresse") or "").lower()
    depuis = date_de_depart(user_id, maintenant)
    index = boite_db.charger_index(user_id)
    rattacheur = Rattacheur(index)
    connus = index["reponses_connues"] | {v["message_id"] for v in index["envois"]} | externes_db.message_ids(user_id)
    alertes, retenus = [], []
    with Lecture(compte, fabrique) as lecture:
        speciaux = lecture.dossiers_speciaux()
        dossier = speciaux.get("\\All", "INBOX")
        lecture.examiner(dossier)
        uids_a = lecture.chercher(*criteres_accuses(depuis, mon_adresse))
        uids_l = []
        if "\\All" in speciaux:          # libellés : Gmail seulement
            try:
                uids_l = lecture.chercher(*criteres_libelle())
            except ErreurImap as e:
                alertes.append(f"Libellé « {A_RATTACHER} » non cherché : {e}")
        uids = sorted(set(uids_a) | set(uids_l))
        avant = lecture.drapeaux(uids)
        entetes = lecture.entetes(uids, ENTETES)
        for uid in uids:
            msg = mail.lire(entetes.get(uid, b""))
            if mail.est_essai(msg):          # mail d'essai de l'application (D278), même libellé
                continue
            ident = _identifiant(msg, uid)
            if uid in uids_l:
                r = _a_rattacher(msg, ident, mon_adresse, connus)
            else:
                r = examiner(msg, identifiant=ident, mon_adresse=mon_adresse, connus=connus,
                             rattacheur=rattacheur, depuis=depuis)
            if r["statut"] == "propose":
                connus.add(ident)
                retenus.append((uid, r))
        corps = lecture.messages([uid for uid, r in retenus if r["type_mail"] != "envoye"])
        apres = lecture.drapeaux(uids)
    changes = [u for u in uids if ("\\Seen" in avant.get(u, ())) != ("\\Seen" in apres.get(u, avant.get(u, ())))]
    if changes:
        alertes.append(f"ALERTE : drapeau « lu » changé sur {len(changes)} mail(s) pendant la lecture : remise en l'état.")
        poses = [u for u in changes if "\\Seen" in apres.get(u, ())]
        with Ecriture(compte, fabrique) as ecriture:
            ecriture.restaurer_vu(dossier, a_retirer=poses, a_remettre=[u for u in changes if u not in poses])
    propositions = []
    for uid, r in retenus:
        if r["type_mail"] != "envoye":
            texte = mail.texte(mail.lire(corps.get(uid, b"")))
            r.update(texte=texte, **trier(texte, avec_ia))
        else:
            r.update(texte="", categorie="", justification="", raison_a_trier="", statut_propose="envoye")
        r["recu_le"] = r["recu_le"] or maintenant
        propositions.append(r)
    notees = externes_db.noter_propositions(user_id, propositions)
    n_a = sum(1 for p in propositions if p["origine"] == ACCUSE)
    log(f"Candidatures externes : {n_a} accusé(s) et {len(propositions) - n_a} mail(s) « À rattacher » "
        f"proposé(s) dans « À traiter » (reçus depuis le {depuis:%d/%m/%Y} pour les accusés).")
    return {"proposees": notees, "accuses": n_a, "a_rattacher": len(propositions) - n_a, "alertes": alertes}


def retirer_libelles(user_id: int, *, compte: dict | None = None, fabrique=None, journal=None) -> dict:
    """Après traitement d'un mail « À rattacher » : libellé retiré s'il est
    encore là (le rangement Gmail, s'il est activé, l'a déjà remplacé par le
    libellé habituel). Retourne {"retires", "notes"}."""
    from database import externes_db
    from database.dates import maintenant_utc
    from shared.compte_envoi import _compte_complet
    from boite.libelles import _retrouver
    log = journal or (lambda *_a, **_k: None)
    a_faire = externes_db.libelles_a_retirer(user_id)
    if not a_faire:
        return {"retires": 0, "notes": 0}
    compte = compte or _compte_complet(user_id)
    with Lecture(compte, fabrique, libelles=True) as lecture:
        dossier = lecture.dossiers_speciaux().get("\\All")
        if not dossier:
            return {"retires": 0, "notes": 0}
        lecture.examiner(dossier)
        uidvalidity = lecture.uidvalidity
        trouves = _retrouver(lecture, a_faire)
        uids = sorted({u for us in trouves.values() for u in us})
        infos = lecture.drapeaux_et_libelles(uids)
    from boite.imap import depuis_utf7_imap
    changements = {}
    for mid, us in trouves.items():
        for u in us:
            libelles = [depuis_utf7_imap(x) for x in (infos.get(u) or {}).get("libelles", [])]
            if A_RATTACHER in libelles:
                changements[u] = {"retirer": [A_RATTACHER]}
    faits = {}
    if changements:
        def controle(_uid, i):
            libelles = [depuis_utf7_imap(x) for x in i.get("libelles", [])]
            return {"retirer": [A_RATTACHER]} if A_RATTACHER in libelles else "déjà retiré"
        with Ecriture(compte, fabrique) as ecriture:
            faits = ecriture.modifier_libelles(dossier, uidvalidity, changements, controle)["faits"]
    externes_db.noter_libelles_retires(user_id, a_faire, maintenant_utc())
    if faits:
        log(f"Gmail : libellé « {A_RATTACHER} » retiré de {len(faits)} mail(s) traité(s).")
    return {"retires": len(faits), "notes": len(a_faire)}
