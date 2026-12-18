"""
boite/rattachement.py
=====================
Rattachement d'un mail reçu à une candidature spontanée, sans IA (D229).

Dans l'ordre :
  1. Message-ID : In-Reply-To ou References cite un envoi noté → son
     entreprise et son mode, et eux seuls ;
  2. adresse exacte de l'expéditeur parmi les adresses d'une candidature
     envoyée au plus BOITE_FENETRE_JOURS (90) jours avant ;
  3. domaine de l'expéditeur (ou sous-domaine) égal à celui d'une adresse
     contactée dans la même fenêtre, sauf messagerie grand public ;
  4. candidature externe (D269) : domaine de l'expéditeur égal à celui d'un
     mail déjà rattaché à elle ; sur le domaine commun d'une plateforme
     (myworkday.com, softy.pro...), il faut en plus le nom de l'entreprise
     (nom de l'expéditeur, objet, adresse).
Plusieurs candidatures possibles (deux entreprises, ou la même dans deux
modes) : « ambigu », jamais de choix au hasard. Un bounce se rattache par le
Message-ID de l'original qu'il contient, sinon par l'adresse en échec
(exacte seulement).

Le mode vient toujours de la candidature rattachée, jamais de l'IA.

Règle de D280 (la boîte est aussi la boîte personnelle) : un mail n'est
retenu que s'il est lié à une candidature par un critère vérifiable par le
code, jamais par l'avis de l'IA seul (lien_verifiable, appelé par le relevé
une fois le texte lu) :
  - fil (Message-ID cité) : toujours ;
  - adresse exacte contactée : sauf lettre d'information (List-Unsubscribe,
    List-Id) ;
  - domaine contacté, candidature externe : en plus, un vocabulaire de
    candidature dans l'objet ou le texte (banque, opérateur, école d'un
    domaine contacté : écartés sinon).
Écarté, le mail reste intact : ni gardé, ni libellé, ni archivé, ni
brouillon, ni notification.
"""

import re
from datetime import timedelta

from boite import mail
from shared import config

UNIQUE, AMBIGU, AUCUN = "unique", "ambigu", "aucun"

# Vocabulaire d'une candidature (français, anglais), cherché par le code : jamais l'IA
_CANDIDATURE = re.compile(
    r"candidat|stagiaire|\bstages?\b|alternan|apprenti|\bcv\b|curriculum|recrut|recruit|embauche|"
    r"offres? d'emploi|postes? à pourvoir|carri[eè]res?|careers?|internship|\binterns?\b|\bjobs?\b|"
    r"\bapply\b|hiring|talent acquisition|ressources humaines|\brh\b",
    re.IGNORECASE)


def lettre_d_information(msg) -> bool:
    """Envoi de masse déclaré (List-Unsubscribe, List-Id). Precedence: bulk
    n'en est pas un signe : les réponses automatiques d'Exchange le posent."""
    return bool(msg.get("List-Unsubscribe") or msg.get("List-Id"))


def contexte_de_candidature(objet: str, texte: str) -> bool:
    return bool(_CANDIDATURE.search(f"{objet or ''}\n{texte or ''}"))


def lien_verifiable(r: dict, msg, objet: str, texte: str) -> str:
    """"" si le rattachement r tient (règle D280), sinon la raison de l'écarter."""
    par = r.get("par", "")
    if par == "message_id":
        return ""
    if lettre_d_information(msg):
        return "lettre d'information"
    if par in ("domaine", "externe") and not contexte_de_candidature(objet, texte):
        return "domaine contacté sans contexte de candidature"
    return ""


class Rattacheur:
    def __init__(self, index: dict, fenetre_jours: int | None = None):
        self.fenetre = timedelta(days=fenetre_jours or config.BOITE_FENETRE_JOURS)
        self.envois = {v["message_id"]: v for v in index["envois"]}
        self.candidatures = {(c["entreprise_id"], c["mode"]): c for c in index["candidatures"]}

    # Candidature d'un envoi (l'entreprise peut ne plus être marquée envoyée)
    def _de_l_envoi(self, v: dict) -> dict:
        return self.candidatures.get((v["entreprise_id"], v["mode"])) or {
            "entreprise_id": v["entreprise_id"], "mode": v["mode"], "nom": "?", "adresses": v["destinataires"],
            "envoye_le": v["envoye_le"], "statut": "", "historique": False}

    def _resultat(self, trouvees: list[dict], par: str, envoi_id=None) -> dict:
        uniques = {(c["entreprise_id"], c["mode"]): c for c in trouvees}
        candidats = [{"entreprise_id": c["entreprise_id"], "mode": c["mode"], "nom": c["nom"]}
                     for c in uniques.values()]
        if not uniques:
            return {"statut": AUCUN, "candidature": None, "candidats": [], "par": "", "envoi_id": None}
        if len(uniques) == 1:
            return {"statut": UNIQUE, "candidature": next(iter(uniques.values())), "candidats": candidats,
                    "par": par, "envoi_id": envoi_id}
        return {"statut": AMBIGU, "candidature": None, "candidats": candidats, "par": par, "envoi_id": None}

    def _dans_la_fenetre(self, c: dict, recu_le) -> bool:
        if not c.get("envoye_le") or recu_le is None:
            return False
        ecart = recu_le - c["envoye_le"]
        return timedelta(minutes=-5) <= ecart <= self.fenetre

    def par_ids(self, ids) -> dict:
        envois = [self.envois[i] for i in ids if i in self.envois]
        if not envois:
            return self._resultat([], "")
        cands = [self._de_l_envoi(v) for v in envois]
        return self._resultat(cands, "message_id", envois[0]["id"] if len({(v["entreprise_id"], v["mode"]) for v in envois}) == 1 else None)

    def par_adresse(self, adr: str, recu_le, domaine_permis: bool = True) -> dict:
        adr = (adr or "").lower()
        if not adr:
            return self._resultat([], "")
        proches = [c for c in self.candidatures.values() if self._dans_la_fenetre(c, recu_le)]
        exactes = [c for c in proches if adr in c["adresses"]]
        if exactes:
            return self._resultat(exactes, "adresse")
        if not domaine_permis or mail.grand_public(adr):
            return self._resultat([], "")
        dom = mail.domaine(adr)
        meme = [c for c in proches
                if any(not mail.grand_public(a) and mail.meme_organisation(dom, mail.domaine(a)) for a in c["adresses"])]
        return self._resultat(meme, "domaine")

    def rattacher(self, msg) -> dict:
        """Réponse (humaine ou automatique) d'après ses en-têtes seuls."""
        r = self.par_ids(mail.ids_cites(msg))
        if r["statut"] != AUCUN:
            return r
        r = self.par_adresse(mail.adresse(msg.get("From")), mail.date(msg))
        if r["statut"] != AUCUN:
            return r
        return self.par_externe(msg)

    def par_externe(self, msg) -> dict:
        """Candidature externe (D269) : même domaine que ses mails, et même entreprise sur une plateforme commune."""
        from boite import confirmations
        from boite.externes import nom_expediteur
        from database.externes_db import cle_nom, memes_noms
        adr = mail.adresse(msg.get("From"))
        dom = mail.domaine(adr)
        if not dom or mail.grand_public(dom):
            return self._resultat([], "")
        recu = mail.date(msg)
        proches = [c for c in self.candidatures.values()
                   if c.get("externe") and dom in c.get("domaines", ()) and self._dans_la_fenetre(c, recu)]
        if not proches:
            return self._resultat([], "")
        commun = bool(confirmations.plateforme(adr)) and not confirmations._sous_domaine(adr)
        if commun:
            nom, objet = nom_expediteur(msg), mail.objet(msg)
            extraite, _ = confirmations.entreprise(nom, adr, objet)
            lu = cle_nom(f"{nom} {objet} {adr.partition('@')[0]}")
            proches = [c for c in proches if memes_noms(c["nom"], extraite)
                       or (len(cle_nom(c["nom"])) >= 3 and cle_nom(c["nom"]) in lu)]
        return self._resultat(proches, "externe")

    def rattacher_bounce(self, infos: dict, recu_le) -> dict:
        """Bounce lu en entier (mail.lire_bounce) : original cité, sinon
        adresse en échec exacte (jamais par domaine)."""
        r = self.par_ids(infos["ids_origine"])
        if r["statut"] != AUCUN:
            return r
        trouves = [self.par_adresse(e["adresse"], recu_le, domaine_permis=False) for e in infos["echecs"]]
        cands = [c for t in trouves for c in ([t["candidature"]] if t["candidature"] else [])]
        ambigus = [t for t in trouves if t["statut"] == AMBIGU]
        if ambigus:
            return ambigus[0]
        return self._resultat(cands, "adresse")


def adresse_repondue(expediteur: str, destinataires) -> str | None:
    """Adresse qui a reçu la réponse humaine (D232, D237) : l'expéditeur
    s'il était destinataire, sinon le seul destinataire, sinon le seul de
    son domaine ; None si on ne peut pas savoir."""
    exp = (expediteur or "").strip().lower()
    destinataires = [a.strip().lower() for a in destinataires or [] if a]
    if exp in destinataires:
        return exp
    if len(destinataires) == 1:
        return destinataires[0]
    dom = exp.rpartition("@")[2]
    meme = [a for a in destinataires if a.rpartition("@")[2] == dom]
    return meme[0] if len(meme) == 1 else None


def adresse_visee(expediteur: str, destinataires, texte: str = "") -> str | None:
    """Adresse à qui la réponse répond (D237) : adresse_repondue, sinon la
    seule des adresses envoyées que le mail cite (citation de mon mail
    comprise) ; None si on ne peut pas savoir."""
    trouvee = adresse_repondue(expediteur, destinataires)
    if trouvee:
        return trouvee
    bas = (texte or "").lower()
    citees = [a.strip().lower() for a in destinataires or [] if a and a.strip().lower() in bas]
    return citees[0] if len(citees) == 1 else None
