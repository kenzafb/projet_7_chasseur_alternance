"""
shared/incertains.py
====================
Mails « a pu partir » (D279) : la connexion a été coupée pendant la remise
du message au serveur, on ne sait pas s'il est parti. Jamais renvoyé
automatiquement sans preuve (D265, D278) ; mais un partage de connexion
instable ne doit pas les laisser bloqués.

Le Message-ID est fixé avant l'envoi (Gmail le garde tel quel : vérifié sur
les 31 envois réels et les 20 mails d'essai du 18 décembre 2026). Au retour
de la connexion, ATTENTE après, le planificateur le cherche dans
« Envoyés », en lecture seule (EXAMINE, SEARCH) :
  - trouvé : noté envoyé, comme un envoi réussi ;
  - absent à CONTROLES contrôles espacés d'ECART : remis dans la file
    (déduplication et plafond rendus), il repartira comme un mail validé ;
  - contrôle impossible (connexion, compte) : rien ne change, il reste
    « a pu partir » et sera cherché de nouveau ECART plus tard.
Les contrôles déjà faits sont gardés en mémoire du planificateur : après un
redémarrage ils recommencent (au pire un contrôle de plus, jamais un renvoi
de trop). À la main : « Il est parti » (confirmer) et « Renvoyer » (remettre).

Où ils sont notés : envoi réel, table envois (origine « incertain ») ;
envoi programmé, aussi dans l'élément de la liste du jour (issue
« incertain », message_id) ; envoi d'essai programmé, seulement là.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

ATTENTE = timedelta(minutes=5)       # après le retour de la connexion (ou la tentative)
ECART = timedelta(minutes=15)        # entre deux contrôles
CONTROLES = 2                        # absent à deux contrôles : remis dans la file
JOURS = 7                            # journées d'envoi relues


@dataclass
class Incertain:
    user_id: int
    mode: str
    entreprise_id: int
    message_id: str
    le: datetime
    nom: str
    destinataires: list = field(default_factory=list)
    essai: bool = False              # mail d'essai : rien n'est noté en base hors de la journée
    jour: date | None = None         # journée d'envoi programmé qui le porte

    def vers_dict(self) -> dict:
        from database.dates import JOUR_HEURE, en_texte
        return {"entreprise_id": self.entreprise_id, "mode": self.mode, "nom": self.nom,
                "destinataires": self.destinataires, "le": en_texte(self.le, JOUR_HEURE), "essai": self.essai,
                "controle": bool(self.message_id)}


def _noms(ids) -> dict[int, str]:
    from database.connexion import SessionLocal
    from database.models import Entreprise
    with SessionLocal() as db:
        from spontanees.noms_entreprise import nom_montre
        return {e.id: (nom_montre(e) or "?")[:50]
                for e in db.query(Entreprise).filter(Entreprise.id.in_(list(ids)))}


def _journees(user_id: int, mode: str | None = None):
    from database.connexion import SessionLocal
    from database.models import JourneeEnvoi
    from shared.programmation import _vers_journee, jour_local
    depuis = jour_local(datetime.now(UTC)) - timedelta(days=JOURS)
    with SessionLocal() as db:
        q = db.query(JourneeEnvoi).filter(JourneeEnvoi.user_id == user_id, JourneeEnvoi.jour >= depuis)
        if mode:
            q = q.filter(JourneeEnvoi.mode == mode)
        return [_vers_journee(j) for j in q.order_by(JourneeEnvoi.jour)]


def lister(user_id: int, mode: str | None = None) -> list[Incertain]:
    """Mails qui ont pu partir, pas encore tranchés, du plus ancien au plus récent."""
    from database.boite_db import envois_incertains
    out: dict[tuple, Incertain] = {}
    for v in envois_incertains(user_id, mode):
        out[(v["mode"], v["entreprise_id"])] = Incertain(user_id, v["mode"], v["entreprise_id"], v["message_id"],
                                                         v["le"], v["nom"], v["destinataires"])
    essais = []
    for j in _journees(user_id, mode):
        for x in j.liste:
            if x.get("issue") != "incertain":
                continue
            cle = (j.mode, x["id"])
            if cle in out:
                out[cle].jour = j.jour
            else:
                essais.append(cle)
                out[cle] = Incertain(user_id, j.mode, x["id"], x.get("message_id", ""),
                                     datetime.fromisoformat(x["le"]), "", list(x.get("adresses") or []),
                                     essai=True, jour=j.jour)
    if essais:
        noms = _noms(i for _, i in essais)
        for cle in essais:
            out[cle].nom = noms.get(cle[1], "?")
    return sorted(out.values(), key=lambda i: i.le)


def trouver(user_id: int, mode: str, entreprise_id: int) -> Incertain | None:
    return next((i for i in lister(user_id, mode) if i.entreprise_id == entreprise_id), None)


def _changer_item(i: Incertain, changer) -> None:
    """Applique changer(journee, element) -> champs à l'élément de la journée qui porte ce mail."""
    from shared.programmation import journee, maj
    if i.jour is None:
        return
    j = journee(i.user_id, i.mode, i.jour)
    if j is None:
        return
    for x in j.liste:
        if x["id"] == i.entreprise_id and x.get("issue") == "incertain":
            champs = changer(j, x)
            maj(j.id, **champs)
            return


def confirmer(i: Incertain) -> None:
    """Le mail est parti : noté comme un envoi réussi, à l'heure de la tentative."""
    if not i.essai:
        from database.boite_db import changer_origine_envoi
        from spontanees import envoi
        e = next((e for e in envoi.charger_json(i.user_id, i.mode) if e["_id"] == i.entreprise_id), None)
        if e is not None:
            donnee = envoi.a_envoyer_a_l_adresse_donnee(e)
            renvoi = envoi.a_renvoyer(e)
            envoi.noter_envoye(i.user_id, e, i.mode, i.destinataires, i.message_id, donnee=donnee, renvoi=renvoi,
                               instant=i.le, enregistrer_message=False)
            envoi.sauvegarder_json(i.user_id, [e], i.mode)
            changer_origine_envoi(i.user_id, i.message_id, envoi.origine_envoi(donnee))

    def parti(j, x):
        liste = [{**y, "issue": "envoye"} if y is x else y for y in j.liste]
        return {"liste": liste, "envoyes": j.envoyes + 1}
    _changer_item(i, parti)


def remettre(i: Incertain, quand: datetime) -> None:
    """Le mail n'est pas parti : remis dans la file, déduplication et plafond
    rendus. Dans sa journée d'envoi, il redevient un mail validé qui reste ;
    une journée du jour déjà terminée reprend (le planificateur la termine
    de nouveau si sa plage est finie) ; un jour passé : reporté au jour
    d'envoi suivant comme les autres mails validés non partis."""
    from database.compte_envoi_db import liberer_envoi
    from shared.programmation import jour_local
    if not i.essai:
        from database.boite_db import supprimer_envoi_incertain
        from database.dedup_db import retirer_emails_contactes
        retirer_emails_contactes(i.user_id, i.mode, i.destinataires)
        supprimer_envoi_incertain(i.user_id, i.message_id)
    liberer_envoi(i.user_id, jour_local(i.le))

    def en_file(j, x):
        propre = {k: v for k, v in x.items() if k not in ("issue", "le", "message_id")}
        liste = [propre if y is x else y for y in j.liste]
        champs = {"liste": liste, "faits": [f for f in j.faits if f != i.entreprise_id]}
        if j.etat == "terminee" and j.jour == jour_local(quand):
            champs.update(etat="validee", prochain_le=None)
        return champs
    _changer_item(i, en_file)


def chercher_dans_envoyes(user_id: int, message_ids: list[str], fabrique=None) -> set[str]:
    """Message-ID retrouvés dans « Envoyés », en lecture seule. Lève une
    exception si le contrôle est impossible (connexion, compte, dossier)."""
    from boite.imap import ErreurImap, Lecture, chaine
    from shared.compte_envoi import _compte_complet
    with Lecture(_compte_complet(user_id), fabrique) as lecture:
        dossier = lecture.dossiers_speciaux().get("\\Sent")
        if not dossier:
            raise ErreurImap("dossier « Envoyés » introuvable")
        lecture.examiner(dossier)
        return {m for m in message_ids if lecture.chercher("HEADER", "Message-ID", chaine(m))}


def _en_ligne() -> bool:
    from shared import reseau
    return reseau.en_ligne()


class Verification:
    """Contrôle des mails qui ont pu partir, à chaque tour du planificateur.
    Remplaçables pour les tests : chercher(user_id, ids) -> set ; en_ligne()."""

    def __init__(self, *, chercher=chercher_dans_envoyes, en_ligne=_en_ligne, journal=print):
        self.chercher, self.en_ligne, self.journal = chercher, en_ligne, journal
        self.absents: dict[str, tuple[int, datetime]] = {}
        self.en_ligne_depuis: datetime | None = None

    def _du(self, i: Incertain, quand: datetime) -> bool:
        if quand - max(i.le, self.en_ligne_depuis) < ATTENTE:
            return False
        _, dernier = self.absents.get(i.message_id, (0, None))
        return dernier is None or quand - dernier >= ECART

    def tour(self, quand: datetime, comptes) -> None:
        a_voir = {uid: [i for i in lister(uid) if i.message_id] for uid in comptes}
        a_voir = {uid: liste for uid, liste in a_voir.items() if liste}
        if not a_voir:
            return
        if not self.en_ligne():
            self.en_ligne_depuis = None          # l'attente repart au retour de la connexion
            return
        if self.en_ligne_depuis is None:
            self.en_ligne_depuis = quand
        for uid, liste in a_voir.items():
            dus = [i for i in liste if self._du(i, quand)]
            if not dus:
                continue
            try:
                trouves = self.chercher(uid, [i.message_id for i in dus])
            except Exception as e:               # contrôle impossible : ils restent « a pu partir »
                for i in dus:                    # pas compté absent, mais le prochain essai attend ECART
                    self.absents[i.message_id] = (self.absents.get(i.message_id, (0, None))[0], quand)
                self.journal(f"Mails qui ont pu partir, compte {uid} : contrôle impossible ({type(e).__name__}) ; "
                             "nouvel essai plus tard.")
                continue
            for i in dus:
                if i.message_id in trouves:
                    confirmer(i)
                    self.absents.pop(i.message_id, None)
                    self.journal(f"Mails qui ont pu partir, compte {uid}, {i.mode} : entreprise {i.entreprise_id} "
                                 "retrouvée dans « Envoyés », notée envoyée.")
                    continue
                n = self.absents.get(i.message_id, (0, None))[0] + 1
                if n >= CONTROLES:
                    remettre(i, quand)
                    self.absents.pop(i.message_id, None)
                    self.journal(f"Mails qui ont pu partir, compte {uid}, {i.mode} : entreprise {i.entreprise_id} "
                                 f"absente d'« Envoyés » à {n} contrôles, remise dans la file.")
                else:
                    self.absents[i.message_id] = (n, quand)
