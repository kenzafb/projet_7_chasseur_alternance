"""
envoyeur.py
===========
Depuis l'application (main.py) :
  from spontanees.envoi import main as env_main
  env_main(limite=10, test=True, stop_event=event, log_fn=log, user_id=user_id)

CLI (--user obligatoire) :
  python -m spontanees.envoi --user 1 --limite 10 --test

Compte d'envoi : uniquement celui de l'utilisateur qui lance le pipeline
(table comptes_envoi), configuré ET vérifié, sinon rien ne part. Aucun
compte commun dans le .env.

Mode test (option du compte d'envoi, ou test=True / --test) : chaque mail
part vers l'adresse d'expédition de l'utilisateur, le vrai destinataire
indiqué dans l'objet. Aucune adresse n'est enregistrée comme contactée et
aucune entreprise n'est marquée comme envoyée. Les mails de test comptent
dans le plafond du jour (ce sont de vrais mails).

Garde-fous :
  - limite par lancement (paramètre limite) ;
  - plafond par utilisateur et par jour (PLAFOND_ENVOIS_JOUR), tous
    lancements et mails de test confondus : arrêt propre en l'atteignant ;
  - identifiants refusés ou serveur injoignable : arrêt immédiat
    (EnvoiInterrompu), sans essayer les entreprises suivantes.

État d'envoi par mode (phase 6a) : seules les entreprises sélectionnées
dans le mode sont visées, et leur état d'envoi (envoyée, date,
destinataires) est celui du mode. Une entreprise contactée dans un autre
mode reste envoyable : la page Spontanées l'indique seulement.

Système de déduplication (par utilisateur et par mode, en base) :
  - Au démarrage : charge les adresses déjà contactées par CET utilisateur
    dans CE mode (table emails_contactes) + les destinataires enregistrés
    sur ses entreprises du même mode (mail_destinataires). Une adresse
    contactée pour une alternance peut l'être pour un job, pas deux fois
    pour une alternance
  - À chaque envoi réussi : enregistre les destinataires immédiatement
  - L'ancien fichier global data/emails_deja_envoyes.json n'est plus lu
  - Si une entreprise a 2 emails et qu'un seul a déjà été contacté,
    le mail est envoyé uniquement à l'autre
"""

import time
import random
import argparse
from database.dates import maintenant_utc
from shared import config, smtp
from shared.config import chemin_piece_jointe
from shared.chiffrement import ChiffrementIndisponible
from shared.compte_envoi import exiger_compte_verifie
from shared.erreurs import ErreurUtilisateur
from shared.destinataire import RAISON_SECOURS, choisir, confirmees_de, donnees_de, permises_de, suivante
from shared.validation_emails import emails_douteux, emails_valides, refus_avant_envoi, site_verifie
from database.boite_db import ORIGINE_INCERTAIN, adresses_invalides, enregistrer_envoi, entreprises_incertaines
from database.compte_envoi_db import liberer_envoi, marquer_verification, reserver_envoi
from database.dedup_db import ajouter_emails_contactes, lire_emails_contactes, normaliser_email
from database.entreprises_db import etat_envoi, lire_entreprises, sauvegarder_entreprises
from shared.journal import journaliser

LIMITE_PAR_RUN    = config.LIMITE_ENVOIS_PAR_LANCEMENT
PAUSE_ENTRE_MAILS = (30, 90)
SAUVEGARDE_TOUS   = 10

# Objet et trame par défaut de chaque mode, quand le profil du mode n'en a
# pas : génériques, sans diplôme, sans accord de genre. Celles du stage
# emploient les balises des dates et de la durée (shared.balises_mail) :
# l'envoi est refusé tant que les dates ne sont pas dans le profil.
OBJETS_PAR_DEFAUT = {
    "alternance": "Candidature spontanée en alternance",
    "job":        "Candidature spontanée",
    "stage":      "Candidature spontanée : stage du {date_debut} au {date_fin}",
}

TRAMES_PAR_DEFAUT = {
    "alternance": """\
Bonjour,

Je me permets de vous adresser ma candidature spontanée pour un contrat en alternance au sein de votre entreprise.

Actuellement en formation, je recherche une entreprise où mettre en pratique mes compétences et m'investir sur la durée. Mon parcours et ma motivation m'amènent à vouloir contribuer concrètement au sein de votre équipe.

Vous trouverez mon CV en pièce jointe. Je reste à votre disposition pour tout échange.

Cordialement,
""",
    "job": """\
Bonjour,

Je me permets de vous adresser ma candidature spontanée pour un emploi au sein de votre entreprise, en contrat court, en intérim ou en renfort saisonnier.

Le sérieux, la ponctualité et le travail en équipe font partie de mes habitudes, et je prends vite mes repères sur un nouveau poste.

Vous trouverez mon CV en pièce jointe, avec mes disponibilités. Je reste à votre disposition pour tout échange.

Cordialement,
""",
    "stage": """\
Bonjour,

Je me permets de vous adresser ma candidature spontanée pour un stage conventionné de {duree_semaines} semaines, du {date_debut} au {date_fin}, au sein de votre entreprise.

Actuellement en formation, je recherche une structure où mettre en pratique mes compétences et contribuer concrètement aux projets de votre équipe.

Vous trouverez mon CV en pièce jointe. Je reste à votre disposition pour tout échange.

Cordialement,
""",
}


def objet_test(objet: str, vrais_destinataires: list[str]) -> str:
    """Objet d'un mail du mode test : le vrai destinataire en tête."""
    return f"[TEST → {', '.join(vrais_destinataires)}] {objet}"


def objet_et_corps(profil: dict, mode: str) -> tuple[str, str]:
    """Objet et corps du mail : ceux du profil du mode, sinon ceux par défaut
    du mode, signés avec l'identité du profil ; balises remplacées par les
    valeurs du profil. ErreurUtilisateur si une balise est inconnue ou vide
    dans le profil : rien ne doit partir avec un trou dans le texte."""
    from shared.balises_mail import remplir
    from shared.modes import MODE_DEFAUT
    from shared.typographie import typographier
    cle = mode if mode in OBJETS_PAR_DEFAUT else MODE_DEFAUT
    objet = (profil.get("email_objet") or "").strip() or OBJETS_PAR_DEFAUT[cle]
    corps = (profil.get("email_type") or "").strip()
    if not corps:
        nom = f"{profil.get('prenom', '')} {profil.get('nom', '')}".strip()
        signature = [x for x in (nom, (profil.get("telephone") or "").strip(),
                                 (profil.get("email") or "").strip()) if x]
        # La signature n'est pas une trame : ses accolades éventuelles restent telles quelles
        return (typographier(remplir(objet, profil, mode)),
                typographier(remplir(TRAMES_PAR_DEFAUT[cle], profil, mode) + "\n".join(signature)))
    # Typographie française, adresses, liens et balises à l'abri (D222)
    return typographier(remplir(objet, profil, mode)), typographier(remplir(corps, profil, mode))


# ─── Chargement / sauvegarde des entreprises (base) ───────────────────────────

# Utilisateur pour lequel l'envoyeur travaille : passé par l'appelant
# (user_id de la session côté web, --user obligatoire en CLI).
def charger_json(user_id, mode="alternance"):
    """Lit depuis la BASE les entreprises sélectionnées dans le mode, avec
    leur état d'envoi dans ce mode."""
    return lire_entreprises(user_id, mode)


def sauvegarder_json(user_id, data, mode="alternance"):
    """Réécrit l'état d'envoi (mail_envoye, etc.) dans ce mode, en BASE. data :
    les seules entreprises touchées par l'envoi, jamais tout le mode : le reste
    a pu changer dans un autre processus (D213)."""
    sauvegarder_entreprises(user_id, data, mode)


def adresses_deja_contactees(user_id, mode, entreprises) -> set:
    """Adresses à ne plus viser dans ce mode : celles de emails_contactes, et
    les destinataires enregistrés sur les entreprises du mode (au cas où).
    Un contact dans un autre mode ne compte pas : il est seulement signalé
    dans la page Spontanées."""
    deja = lire_emails_contactes(user_id, mode)
    # Adresses invalidées par un bounce définitif, tous modes (D229) : jamais réutilisées
    deja.update(adresses_invalides(user_id))
    for e in entreprises:
        if e.get("mode") == mode and e.get("mail_envoye") and e.get("mail_destinataires"):
            deja.update(normaliser_email(a) for a in e["mail_destinataires"])
    return deja


def choix_destinataire(entreprise) -> dict:
    """Destinataire unique de l'entreprise et ses secours (D228), parmi ses
    adresses validées ; le choix fait à la main d'abord."""
    extra = entreprise.get("_extra") or {}
    return choisir(emails_valides(entreprise), extra.get("destinataire_choisi"), confirmees_de(extra), donnees_de(extra),
                   domaine_site=site_verifie(entreprise), permises=permises_de(extra))


# Adresse donnée par l'entreprise dans une réponse (D247)
RAISON_DONNEE = "adresse donnée par l'entreprise"
# Connexion coupée pendant la remise du message (D265) : il a pu partir ;
# jamais renvoyé automatiquement. Son Message-ID est noté (envois, origine
# « incertain ») et l'entreprise reste à l'écart de la file jusqu'à ce que le
# contrôle dans « Envoyés » ou un clic tranche (shared/incertains.py, D279)
NOTE_INCERTAIN = "envoi incertain : connexion coupée pendant l'envoi, à vérifier dans Envoyés"
INTRO_DONNEE = "Suite à votre réponse, je vous transmets ma candidature."


def a_envoyer_a_l_adresse_donnee(e) -> bool:
    """Candidature déjà envoyée dont une réponse a donné une adresse de
    recrutement (D247), pas encore visée, et pas refusée depuis."""
    return (bool(e.get("mail_envoye")) and bool(e.get("adresse_donnee")) and not e.get("adresse_donnee_envoyee")
            and e.get("statut_suivi") != "refus")


def avec_intro(corps: str) -> str:
    """La phrase d'introduction après la formule d'appel (« Madame, Monsieur, »),
    sinon en tête."""
    tete, _, reste = corps.partition("\n")
    if tete.rstrip().endswith(",") and reste:
        return f"{tete}\n\n{INTRO_DONNEE}\n{reste.lstrip(chr(10))}"
    return f"{INTRO_DONNEE}\n\n{corps}"


def message_cite(user_id, entreprise_id, mode) -> str:
    """Message-ID de la dernière candidature envoyée dans ce mode ("" sans)."""
    from database.connexion import SessionLocal
    from database.models import Envoi
    db = SessionLocal()
    try:
        envoi = (db.query(Envoi).filter_by(user_id=user_id, entreprise_id=entreprise_id, mode=mode)
                   .order_by(Envoi.envoye_le.desc()).first())
        return envoi.message_id if envoi else ""
    finally:
        db.close()


def a_renvoyer(e) -> bool:
    """Entreprise envoyée dont l'adresse est revenue invalide (bounce) : son
    adresse de secours suivante peut être visée (D228)."""
    return bool(e.get("mail_envoye")) and e.get("statut_suivi") == "bounce" and not e.get("historique")


def _retenue_invalide(choix, invalides) -> bool:
    return bool(choix["adresse"]) and normaliser_email(choix["adresse"]) in invalides


def adresses_nouvelles(entreprise, deja, invalides=frozenset()) -> list[str]:
    """Destinataire de cet envoi, une seule adresse validée (D228), ou [] :
    l'adresse retenue si elle n'est pas déjà contactée dans le mode ; après
    un bounce, le secours suivant pas encore visé. Une adresse douteuse
    (non validée) n'est jamais visée. Adresse retenue invalidée par un bounce
    définitif lu dans la boîte (invalides, D229) : le secours suivant ni
    invalide ni déjà contacté, comme après un bounce."""
    choix = choix_destinataire(entreprise)
    if a_envoyer_a_l_adresse_donnee(entreprise):
        donnee = normaliser_email(entreprise["adresse_donnee"])
        return [donnee] if donnee not in deja and donnee not in invalides else []
    if a_renvoyer(entreprise):
        vues = {normaliser_email(a) for a in entreprise.get("mail_destinataires") or []} | set(deja)
        adresse = suivante(choix, vues)
    elif _retenue_invalide(choix, invalides):
        adresse = suivante(choix, set(deja) | set(invalides))
    else:
        adresse = choix["adresse"] if choix["adresse"] and normaliser_email(choix["adresse"]) not in deja else None
    return [normaliser_email(adresse)] if adresse else []


def raison_destinataire(entreprise, invalides=frozenset()) -> str:
    if a_envoyer_a_l_adresse_donnee(entreprise):
        return RAISON_DONNEE
    if a_renvoyer(entreprise) or _retenue_invalide(choix_destinataire(entreprise), invalides):
        return RAISON_SECOURS
    return choix_destinataire(entreprise)["raison"]


def toutes_invalides(entreprise, invalides) -> bool:
    """Toutes les adresses que D228 pourrait viser (retenue et secours) sont
    invalidées par un bounce définitif (D229) : l'entreprise attend une
    nouvelle adresse, sans être marquée envoyée."""
    choix = choix_destinataire(entreprise)
    visables = [normaliser_email(a) for a in [choix["adresse"], *choix["secours"]] if a]
    return bool(visables) and all(a in invalides for a in visables)


def envoyable(e) -> bool:
    """Entreprise que l'envoyeur peut viser : pas encore envoyée, et au moins
    un email validé (par les règles, l'IA ou à la main), ou revenue
    « adresse invalide » avec un secours pas encore visé (D228). Les emails
    non validés ne partent jamais automatiquement (décision D15)."""
    if not emails_valides(e):
        return False
    # Adresse donnée dans une réponse (D247) : plus jamais envoyée par l'application (D280),
    # l'action « écrire à une autre adresse » laisse un brouillon dans Gmail
    return not e.get("mail_envoye") or (a_renvoyer(e) and bool(adresses_nouvelles(e, set())))


def _partiraient(e, adresses) -> bool:
    """Des adresses à viser, toutes acceptées par le dernier contrôle (D290)."""
    return bool(adresses) and not any(refus_avant_envoi(a, e) for a in adresses)


def compter_a_envoyer(user_id, mode) -> int:
    """Entreprises avec email, pas encore envoyées, dont au moins une adresse
    n'a pas été contactée dans ce mode : le maximum utile d'un envoi."""
    entreprises = charger_json(user_id, mode)
    deja = adresses_deja_contactees(user_id, mode, entreprises)
    invalides = adresses_invalides(user_id)
    incertaines = entreprises_incertaines(user_id, mode)
    return sum(1 for e in entreprises
               if envoyable(e) and e["_id"] not in incertaines and _partiraient(e, adresses_nouvelles(e, deja, invalides)))


def pretes(user_id, mode, maximum=None, invalides_en_plus=frozenset()) -> list[dict]:
    """Entreprises que main() viserait maintenant, dans son ordre et avec son
    anti-doublon : [{"id", "nom", "ville", "adresses" (une seule, D228),
    "raison", "secours"}]. Une adresse partagée par deux entreprises ne
    compte qu'une fois. invalides_en_plus : adresses écartées en mémoire
    seulement (DNS en mode test, D252)."""
    entreprises = charger_json(user_id, mode)
    deja = adresses_deja_contactees(user_id, mode, entreprises)
    invalides = adresses_invalides(user_id) | set(invalides_en_plus)
    incertaines = entreprises_incertaines(user_id, mode)
    out = []
    for e in entreprises:
        if maximum is not None and len(out) >= maximum:
            break
        nouvelles = adresses_nouvelles(e, deja, invalides) if envoyable(e) and e["_id"] not in incertaines else []
        if _partiraient(e, nouvelles):
            deja.update(nouvelles)
            choix = choix_destinataire(e)
            out.append({"id": e["_id"], "nom": (e.get("nom_commercial") or e.get("nom") or "?")[:50],
                        "ville": e.get("ville") or "", "adresses": nouvelles,
                        "raison": raison_destinataire(e, invalides),
                        "secours": [a for a in choix["secours"] if a not in nouvelles]})
    return out


def verifier_dns(user_id, adresses, *, noter=True, log=print) -> dict[str, str]:
    """Vérification DNS du domaine de chaque adresse (D252, shared/verif_mx) :
    {adresse: raison} de celles dont le domaine ne peut pas recevoir de
    courrier (NXDOMAIN, MX nul, ni MX ni A/AAAA). noter : invalidées en base
    pour tous les modes, comme après un bounce définitif (jamais en mode
    test). Une panne DNS ne rend jamais une adresse invalide."""
    from shared import verif_mx
    mauvaises, inconnus = {}, set()
    for a in dict.fromkeys(normaliser_email(x) for x in adresses if x):
        v = verif_mx.verifier_adresse(a)
        if v["etat"] == verif_mx.INVALIDE:
            mauvaises[a] = v["raison"]
        elif v["etat"] == verif_mx.INCONNU and verif_mx.domaine_de(a) not in inconnus:
            inconnus.add(verif_mx.domaine_de(a))
            log(f"  ℹ️  {verif_mx.domaine_de(a)} : {v['detail']}, domaine non vérifié, l'adresse reste visée")
    for a, raison in mauvaises.items():
        log(f"  ⚠️  {a} : {verif_mx.libelle(raison)} → adresse invalide, jamais visée"
            + ("" if noter else " (mode test : rien n'est noté)"))
    if noter and mauvaises:
        from database.boite_db import invalider_adresse
        from database.connexion import SessionLocal
        db = SessionLocal()
        try:
            for a, raison in mauvaises.items():
                invalider_adresse(db, user_id, a, verif_mx.CODE, raison, None)
            db.commit()
        finally:
            db.close()
    return mauvaises


def pretes_verifiees(user_id, mode, maximum=None, *, noter=True, log=print) -> list[dict]:
    """pretes(), après vérification DNS des adresses visées (D252) : une
    adresse invalide est écartée et le secours suivant pris, comme l'envoi
    le fera. Sert au résumé de la campagne : seules des adresses vérifiées
    (ou au DNS injoignable) sont proposées."""
    ecartees = set()
    for _ in range(10):
        liste = pretes(user_id, mode, maximum, invalides_en_plus=ecartees)
        mauvaises = verifier_dns(user_id, [a for x in liste for a in x["adresses"]], noter=noter, log=log)
        if not mauvaises:
            return liste
        ecartees |= set(mauvaises)
    return pretes(user_id, mode, maximum, invalides_en_plus=ecartees)


def secours_apres_bounce(user_id, mode, entreprise_id, adresse) -> str:
    """Adresse que le prochain envoi viserait si ce bounce définitif est
    enregistré (statut « bounce », adresse invalidée), "" sans secours ; mêmes
    règles que l'envoi. Lecture seule : sert à l'aperçu de la boîte (D229)."""
    entreprises = charger_json(user_id, mode)
    e = next((x for x in entreprises if x["_id"] == entreprise_id), None)
    if e is None:
        return ""
    e = {**e, "statut_suivi": "bounce"}
    invalides = adresses_invalides(user_id) | {normaliser_email(adresse)}
    deja = adresses_deja_contactees(user_id, mode, entreprises) | invalides
    nouvelles = adresses_nouvelles(e, deja, invalides) if a_renvoyer(e) else []
    return nouvelles[0] if nouvelles else ""


RAISON_SANS_SECOURS = ("toutes ses adresses validées sont invalides (bounce définitif ou domaine sans courrier) : "
                       "à compléter à la main")


def visees_apres_invalides(user_id, mode) -> dict:
    """Pour l'interface : entreprises dont l'adresse retenue (D228) est
    invalidée par un bounce définitif (D229), ou revenues « adresse
    invalide » : {id: {"id", "nom", "envoyee", "adresse" réellement visée au
    prochain envoi (le secours, "" sans secours), "raison", "invalides"}}.
    Mêmes règles que l'envoi (adresses_nouvelles) : ce qui est affiché est ce
    qui partira. Rien n'est écrit ni envoyé."""
    entreprises = charger_json(user_id, mode)
    deja = adresses_deja_contactees(user_id, mode, entreprises)
    invalides = adresses_invalides(user_id)
    from database.boite_db import raisons_invalides
    raisons = raisons_invalides(user_id)
    out = {}
    for e in entreprises:
        choix = choix_destinataire(e)
        renvoi = a_renvoyer(e)
        if not renvoi and (e.get("mail_envoye") or not _retenue_invalide(choix, invalides)):
            continue
        nouvelles = adresses_nouvelles(e, deja, invalides) if emails_valides(e) else []
        visees = [choix["adresse"], *choix["secours"], *(e.get("mail_destinataires") or [] if renvoi else [])]
        mauvaises = list(dict.fromkeys(normaliser_email(a) for a in visees if a and normaliser_email(a) in invalides))
        if renvoi:   # statut « adresse invalide » : la ou les adresses déjà visées
            mauvaises = list(dict.fromkeys([*mauvaises, *(normaliser_email(a) for a in e.get("mail_destinataires") or [])]))
        out[e["_id"]] = {"id": e["_id"], "nom": (e.get("nom_commercial") or e.get("nom") or "?")[:50],
                         "envoyee": bool(e.get("mail_envoye")), "adresse": nouvelles[0] if nouvelles else "",
                         "raison": RAISON_SECOURS if nouvelles else RAISON_SANS_SECOURS, "invalides": mauvaises,
                         "raisons_invalides": {a: raisons[a] for a in mauvaises if a in raisons}}
    return out


def verifier_avant_envoi(user_id, mode) -> dict:
    """Refus clair AVANT tout envoi (interface et campagne) : pas de clé, pas
    de compte ou compte jamais vérifié, plafond du jour atteint, balise
    inconnue ou vide dans le profil. Retourne le compte d'envoi."""
    from database.compte_envoi_db import envois_du_jour
    from database.profil_db import lire_profil
    compte = exiger_compte_verifie(user_id)
    if envois_du_jour(user_id) >= config.PLAFOND_ENVOIS_JOUR:
        raise ErreurUtilisateur(f"Plafond de {config.PLAFOND_ENVOIS_JOUR} mails par jour atteint : "
                                "les envois reprendront demain.")
    objet_et_corps(lire_profil(user_id, mode=mode), mode)
    return compte


# ─── Envoi mail ───────────────────────────────────────────────────────────────

class EnvoiInterrompu(Exception):
    """Arrêt du pipeline sur un problème de compte (identifiants refusés,
    serveur injoignable) : message sûr, sans mot de passe."""


def charger_pieces_jointes(pieces_jointes, log_fn=journaliser) -> list[tuple[str, bytes]]:
    """Pièces jointes du profil lues une fois : [(nom affiché, octets)]."""
    pieces = []
    for pj in (pieces_jointes or []):
        chemin = chemin_piece_jointe(pj.get("fichier", ""))
        if not chemin or not chemin.is_file():
            log_fn(f"    [!] Pièce '{pj.get('nom','?')}' introuvable — ignorée")
            continue
        base = (pj.get("nom", "document") or "document").strip().replace(" ", "_")
        nom_affiche = base if base.lower().endswith(".pdf") else base + ".pdf"
        pieces.append((nom_affiche, chemin.read_bytes()))
    return pieces


def envoyer_mail(compte: dict, destinataires: list[str], objet: str, corps: str, pieces=(), cite: str = "",
                 essai: bool = False) -> str:
    """Envoie un mail avec le compte de l'utilisateur ; retourne son
    Message-ID (noté en base pour rattacher les réponses, D229). cite :
    Message-ID du mail auquel il répond (In-Reply-To, References, D247).
    Lève smtp.ErreurSmtp."""
    message = smtp.construire_message(compte, destinataires, objet, corps, pieces)
    if cite:
        message["In-Reply-To"] = message["References"] = cite
    if essai:          # mode essai (D278) : reconnu et laissé de côté par le relevé de la boîte
        from boite.mail import ENTETE_ESSAI
        message[ENTETE_ESSAI] = "1"
    try:
        smtp.envoyer_message(compte, message, destinataires)
    except smtp.ErreurSmtp as erreur:      # fixé avant l'envoi : le mail a pu partir sous cet identifiant (D279)
        erreur.message_id = str(message["Message-ID"])
        raise
    return str(message["Message-ID"])


def noter_envoye(user_id, e: dict, mode: str, destinataires: list[str], message_id: str, *, donnee: bool,
                 renvoi: bool, instant=None, enregistrer_message: bool = True):
    """Candidature partie : l'entreprise (dict de charger_json, modifié ici,
    à réécrire par sauvegarder_json), la déduplication et le Message-ID.
    instant : heure de l'envoi (celle de la tentative pour un mail retrouvé
    dans « Envoyés », D279). enregistrer_message faux : le Message-ID est
    déjà noté, son origine est changée par l'appelant."""
    instant = instant or maintenant_utc()
    if donnee:
        # Candidature reprise à l'adresse donnée : une seule fois, statut inchangé
        e["mail_destinataires"] = [*(e.get("mail_destinataires") or []), *destinataires]
        e["adresse_donnee_envoyee_le"] = instant
        e["mail_note"] = RAISON_DONNEE
    elif renvoi:
        # Secours après un bounce : l'adresse invalide reste notée
        e["mail_destinataires"] = [*(e.get("mail_destinataires") or []), *destinataires]
        e["statut_suivi_nouveau"] = "envoye"
        e["mail_note"] = RAISON_SECOURS
    else:
        e["mail_destinataires"] = destinataires
    e["mail_envoye"] = True
    if not donnee:   # la date de la candidature reste celle du premier envoi (relances, D238)
        e["mail_envoye_le"] = instant
    # Mise à jour immédiate de la déduplication (en base)
    ajouter_emails_contactes(user_id, mode, destinataires)
    # Message-ID noté : une réponse s'y rattachera (D229)
    if enregistrer_message:
        enregistrer_envoi(user_id, e["_id"], mode, message_id, destinataires,
                          e.get("adresse_donnee_envoyee_le") if donnee else e["mail_envoye_le"],
                          origine=origine_envoi(donnee))


def origine_envoi(donnee: bool) -> str:
    return "adresse_donnee" if donnee else "application"


# ─── Main ─────────────────────────────────────────────────────────────────────

def main(user_id, limite=LIMITE_PAR_RUN, test=False, stop_event=None, log_fn=None, on_progress=None, mode="alternance",
         pause=None, autorises=None, reseau=None, reprise=None):
    """Envoie les candidatures spontanées de l'utilisateur avec SON compte.
    Retourne {"envoyes", "echecs", "arret"} ; arret vaut None (file vidée),
    "limite", "plafond" ou "stop". Lève EnvoiInterrompu sur un problème
    de compte, ErreurUtilisateur ou ChiffrementIndisponible avant tout envoi.
    pause : (min, max) secondes entre deux mails (défaut PAUSE_ENTRE_MAILS).
    autorises : {id d'entreprise: adresses} ; rien d'autre ne part (liste
    approuvée de la campagne, D213). None : toutes les entreprises.
    reseau (shared.reseau.Reseau, campagne) : serveur injoignable parce que
    la connexion est coupée : pause, puis le même mail (D218).
    reprise(erreur, essai) (campagne, D265) : erreur SMTP passagère avant la
    remise du message ; vrai après une attente, et le même mail est
    réessayé ; faux : arrêt comme avant. Coupée pendant la remise : le mail a
    pu partir, l'entreprise est marquée « envoi incertain » (jamais de doublon)."""
    _log = log_fn or journaliser
    plafond = config.PLAFOND_ENVOIS_JOUR

    # Compte d'envoi de CET utilisateur, configuré et vérifié (sinon : erreur)
    compte = exiger_compte_verifie(user_id)
    test = bool(test or compte.get("mode_test"))

    _log(f"Envoyeur | mode={mode} | limite={limite} | plafond du jour={plafond} | test={test}")
    _log(f"Compte d'envoi : {compte['adresse']}")
    if test:
        _log(f"🧪 MODE TEST : chaque mail part vers {compte['adresse']}, le vrai destinataire "
             "dans l'objet. Aucune adresse enregistrée comme contactée, aucune entreprise "
             "marquée comme envoyée.")

    # Profil du mode : objet et trame du mail (défauts du mode sinon)
    from database.profil_db import lire_profil
    _profil = lire_profil(user_id, mode=mode)
    objet_mail, corps_mail = objet_et_corps(_profil, mode)
    pieces = charger_pieces_jointes(_profil.get("pieces_jointes", []), log_fn=_log)

    bilan = {"envoyes": 0, "echecs": 0, "arret": None}   # + "incertains" s'il y en a (D265)

    entreprises = charger_json(user_id, mode)

    # ── Déduplication : adresses contactées + champ mail_destinataires ───────
    nb_contactes = len(lire_emails_contactes(user_id, mode))
    invalides = adresses_invalides(user_id)
    emails_deja_envoyes = adresses_deja_contactees(user_id, mode, entreprises)

    _log(f"Déduplication : {nb_contactes} adresses déjà contactées + "
         f"{len(emails_deja_envoyes) - nb_contactes} depuis les entreprises et les adresses invalides "
         f"= {len(emails_deja_envoyes)} total")

    # ── Queue ─────────────────────────────────────────────────────────────────
    # « A pu partir » (D279) : à l'écart tant que ce n'est pas tranché, jamais deux fois
    incertaines = entreprises_incertaines(user_id, mode)
    a_envoyer = [e for e in entreprises if envoyable(e) and e["_id"] not in incertaines
                 and (autorises is None or e["_id"] in autorises)]
    non_valides = sum(1 for e in entreprises
                      if emails_douteux(e) and not emails_valides(e) and not e.get("mail_envoye"))
    if non_valides:
        _log(f"ℹ️  {non_valides} entreprise(s) aux emails non validés ignorée(s) : à valider dans la page Spontanées.")

    deja_envoyes = sum(1 for e in entreprises if e.get("mail_envoye"))
    _log(f"Queue : {len(a_envoyer)} à envoyer | {deja_envoyes} déjà envoyés")

    if not a_envoyer:
        _log("✅ Rien à envoyer.")
        return bilan

    envoyes = 0
    echecs  = 0
    traites = 0

    touchees = []      # entreprises modifiées, pas encore écrites

    def enregistrer():
        if touchees:
            sauvegarder_json(user_id, touchees, mode)
            touchees.clear()

    def bilan_final(arret):
        bilan.update(envoyes=envoyes, echecs=echecs, arret=arret)
        return bilan

    for e in entreprises:
        if stop_event and stop_event.is_set():
            _log("⏹️  Arrêt — sauvegarde en cours...")
            enregistrer()
            return bilan_final("stop")

        if envoyes >= limite:
            _log(f"⏹️  Limite de {limite} mails atteinte.")
            bilan["arret"] = "limite"
            break

        if not envoyable(e) or e["_id"] in incertaines or (autorises is not None and e["_id"] not in autorises):
            continue
        envoyee, statut = etat_envoi(user_id, e["_id"], mode)
        renvoi = a_renvoyer(e)
        donnee = a_envoyer_a_l_adresse_donnee(e)
        if envoyee and not (renvoi and statut == "bounce") and not (donnee and statut != "refus"):
            continue   # contactée entre-temps, dans un autre processus

        nom = (e.get("nom_commercial") or e.get("nom", "?"))[:50]

        # ── Déduplication : ne garder que les emails pas encore contactés ─────
        emails_uniques = list(dict.fromkeys(
            normaliser_email(addr) for addr in e.get("emails_trouves", [])
            if addr and addr.strip()
        ))
        emails_nouveaux = adresses_nouvelles(e, emails_deja_envoyes, invalides)
        if autorises is not None and emails_nouveaux:
            emails_nouveaux = [a for a in emails_nouveaux if a in autorises[e["_id"]]]
            if not emails_nouveaux:
                continue   # ses adresses ne sont plus celles approuvées

        # Domaine de l'adresse visée vérifié par le DNS juste avant l'envoi (D252) :
        # invalide → notée, et le secours suivant est pris, comme après un bounce
        ecartee_dns = False
        for _ in range(10):
            mauvaises = verifier_dns(user_id, emails_nouveaux, noter=not test, log=_log) if emails_nouveaux else {}
            if not mauvaises:
                break
            ecartee_dns = True
            invalides.update(mauvaises)
            emails_nouveaux = adresses_nouvelles(e, emails_deja_envoyes, invalides)
            if autorises is not None:
                emails_nouveaux = [a for a in emails_nouveaux if a in autorises[e["_id"]]]
        if ecartee_dns and autorises is not None and not emails_nouveaux and not toutes_invalides(e, invalides):
            _log(f"  ⏭️  {nom} — adresse approuvée invalide (DNS), son secours n'était pas dans la liste validée : skip")
            continue

        if not emails_nouveaux and toutes_invalides(e, invalides):
            _log(f"  ⏭️  {nom} — adresses invalides (bounce définitif ou domaine sans courrier) : sans contact, skip")
            continue   # jamais marquée envoyée : elle attend une nouvelle adresse

        if not emails_nouveaux:
            _log(f"  ⏭️  {nom} — tous les emails déjà contactés, skip")
            if test:
                continue   # mode test : l'entreprise n'est jamais marquée
            # Marquer quand même comme traité pour ne plus y revenir
            e["mail_envoye"]        = True
            e["mail_envoye_le"]     = maintenant_utc()
            e["mail_destinataires"] = []
            e["mail_note"]          = "skip — tous emails déjà contactés"
            touchees.append(e)
            continue

        # Dernier contrôle (D290) : un webmail ou une adresse hors du domaine du
        # site vérifié ne part que validé à la main ; l'entreprise attend, non marquée
        if refus := next((r for r in (refus_avant_envoi(a, e) for a in emails_nouveaux) if r), None):
            _log(f"  ⏭️  {nom} — {refus} : à valider toi-même dans Spontanées, skip")
            continue

        nb_secours = len(emails_uniques) - len(emails_nouveaux)
        if nb_secours > 0:
            _log(f"  ℹ️  {nb_secours} autre(s) adresse(s) non visée(s) : une seule par entreprise (D228)")

        destinataires = [compte["adresse"]] if test else emails_nouveaux
        objet = objet_test(objet_mail, emails_nouveaux) if test else objet_mail

        # Plafond quotidien : réservé avant l'envoi, rendu si le mail ne part pas
        jour = reserver_envoi(user_id, plafond)
        if jour is None:
            _log(f"⏹️  Plafond de {plafond} mails par jour atteint : arrêt, "
                 "les envois reprendront demain.")
            bilan["arret"] = "plafond"
            break

        idx   = deja_envoyes + traites + 1
        total = deja_envoyes + len(a_envoyer)
        raison = raison_destinataire(e, invalides)
        if test:
            _log(f"[{idx}/{total}] 🧪 [TEST] {nom} → {compte['adresse']} "
                 f"(vrai destinataire : {', '.join(emails_nouveaux)}, {raison})")
        else:
            _log(f"[{idx}/{total}] {nom} → {', '.join(destinataires)} ({raison})")

        # Adresse donnée par l'entreprise (D247) : en réponse au fil de la candidature, avec une introduction
        corps = avec_intro(corps_mail) if donnee else corps_mail
        cite = message_cite(user_id, e["_id"], mode) if donnee else ""
        essais = 0
        while True:
            try:
                message_id = envoyer_mail(compte, destinataires, objet, corps, pieces, cite=cite, essai=test)
                ok = True
                break
            except smtp.ErreurSmtp as erreur:
                # Coupure pendant l'étape « envoi » : le mail a pu partir. Jamais
                # renvoyé automatiquement, quel que soit le lancement (D265, D278)
                if erreur.categorie == smtp.SERVEUR and erreur.passagere and erreur.etape == "envoi":
                    ok, message_id = None, getattr(erreur, "message_id", "")
                    break
                # Connexion coupée (campagne, D218) : pause, puis le même mail
                if erreur.categorie == smtp.SERVEUR and reseau is not None and not reseau.en_ligne():
                    if reseau.attendre("envoi"):
                        continue
                    liberer_envoi(user_id, jour)
                    enregistrer()
                    bilan_final("erreur")
                    raise EnvoiInterrompu(f"pas d'accès internet, envoi arrêté après {envoyes} mail(s).") from None
                # Coupure passagère (campagne, D265) : le même mail plus tard, sauf s'il a pu partir
                if erreur.categorie == smtp.SERVEUR and erreur.passagere and reprise is not None:
                    essais += 1
                    if reprise(erreur, essais):
                        continue
                liberer_envoi(user_id, jour)
                if erreur.categorie != smtp.MESSAGE:
                    # Problème de compte ou de serveur : inutile d'essayer les suivantes
                    if erreur.categorie == smtp.AUTH:
                        marquer_verification(user_id, False)
                    enregistrer()
                    bilan_final("erreur")
                    conseil = (" Vérifie le compte d'envoi dans ton profil, puis relance "
                               "« Tester la connexion »." if erreur.categorie == smtp.AUTH else "")
                    _log(f"⏹️  Envoi arrêté après {envoyes} mail(s) : problème de compte ou de serveur.")
                    raise EnvoiInterrompu(f"{erreur}{conseil}") from None
                _log(f"    [❌] {erreur}")
                ok = False
                break

        if ok is None:
            # Le mail a pu partir : compté dans le plafond, jamais renvoyé
            # automatiquement. Son Message-ID est noté ; l'entreprise n'est pas
            # marquée, mais elle reste à l'écart de la file (D265, D279)
            _log(f"  ❔ {nom} : connexion coupée pendant l'envoi, le mail a pu partir. Pas renvoyé : "
                 "il sera cherché dans les messages envoyés.")
            bilan["incertains"] = bilan.get("incertains", 0) + 1
            bilan.setdefault("incertains_ids", []).append(message_id)
            if not test:
                ajouter_emails_contactes(user_id, mode, destinataires)
                if not enregistrer_envoi(user_id, e["_id"], mode, message_id, destinataires, maintenant_utc(),
                                         origine=ORIGINE_INCERTAIN):
                    # Sans Message-ID, rien à chercher : marquée comme avant D279, à vérifier à la main
                    e.update(mail_destinataires=destinataires, mail_envoye=True, mail_envoye_le=maintenant_utc(),
                             mail_note=NOTE_INCERTAIN)
                    touchees.append(e)
                    enregistrer()
                incertaines.add(e["_id"])
            emails_deja_envoyes.update(emails_nouveaux)
        elif ok:
            _log(f"  ✅ Envoyé à {len(destinataires)} adresse(s)")
            if not test:
                noter_envoye(user_id, e, mode, destinataires, message_id, donnee=donnee, renvoi=renvoi)
                touchees.append(e)
                enregistrer()
            # En mémoire seulement en mode test : le lancement reste fidèle à un
            # envoi réel (une adresse partagée n'est visée qu'une fois)
            emails_deja_envoyes.update(emails_nouveaux)

            envoyes += 1
            _total_envoi = min(len(a_envoyer), limite)
            if on_progress and _total_envoi:
                _pct = round(envoyes / _total_envoi * 100)
                on_progress(min(_pct, 100), f"{envoyes}/{_total_envoi} mails envoyés")
        else:
            _log("  ❌ Échec envoi")
            echecs += 1

        traites += 1

        if traites % SAUVEGARDE_TOUS == 0:
            _log(f"  💾 {envoyes} envoyés, {echecs} échecs")

        if envoyes < limite and traites < len(a_envoyer):
            if not (stop_event and stop_event.is_set()):
                duree = random.uniform(*(pause or PAUSE_ENTRE_MAILS))
                _log(f"  ⏸️  Pause {duree:.0f}s...")
                # Interrompue tout de suite par une demande d'arrêt
                stop_event.wait(duree) if stop_event else time.sleep(duree)

    enregistrer()
    _log(f"✅ Envoi terminé — {envoyes} envoyés, {echecs} échecs")
    if test:
        _log("🧪 Mode test : tous les mails sont partis vers l'adresse d'expédition, rien n'est enregistré.")
    _log(f"   Emails dans la base de dédup : {len(emails_deja_envoyes)}")
    return bilan_final(bilan["arret"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limite", type=int, default=LIMITE_PAR_RUN)
    parser.add_argument("--test",   action="store_true")
    parser.add_argument("--user",   type=int, required=True,
                        help="ID de l'utilisateur pour lequel envoyer")
    parser.add_argument("--mode",   choices=sorted(OBJETS_PAR_DEFAUT), default="alternance",
                        help="profil (objet, trame, pièces jointes) et dédoublonnage utilisés")
    args = parser.parse_args()
    try:
        main(limite=args.limite, test=args.test, user_id=args.user, mode=args.mode)
    except (ErreurUtilisateur, ChiffrementIndisponible, EnvoiInterrompu) as e:
        raise SystemExit(f"❌ {e}") from e
