"""
boite/imap.py
=============
Accès IMAP à la boîte de l'utilisateur (D229), avec le compte d'envoi
(même adresse, même mot de passe d'application Gmail) : rien de nouveau
dans le .env.

Deux classes, jamais mélangées :
  - Lecture : EXAMINE seulement (dossier ouvert en lecture seule), SEARCH
    côté serveur, FETCH de FLAGS et de BODY.PEEK[...] (ne marque jamais un
    mail comme lu). Toute autre commande est refusée AVANT d'atteindre le
    serveur (liste blanche, _verifier). Aucun libellé lu (X-GM-LABELS
    refusé). La recherche se fait sur le serveur : un mail qui ne
    correspond à aucun critère (pub, perso) n'est jamais lu, même ses
    en-têtes ;
  - Ecriture : deux opérations, et seulement elles : remettre le drapeau
    \\Seen tel qu'il était (si un passage l'a changé malgré EXAMINE) et
    déposer un brouillon (APPEND dans le dossier \\Drafts), ce dernier
    coupé tant que BOITE_BROUILLONS_GMAIL n'est pas activé. Jamais de
    STORE d'un autre drapeau, COPY, MOVE, EXPUNGE ni envoi.

Les erreurs deviennent ErreurImap, dont le message ne contient jamais le
mot de passe.
"""

import imaplib
import re
import ssl
import time
from datetime import date, datetime

from shared import config

HOTE_GMAIL = "imap.gmail.com"
PORT = 993
DELAI_S = 30
LOT_FETCH = 200            # UID par commande FETCH
LOT_RECHERCHE = 25         # critères réunis par OR dans une commande SEARCH

COMMANDES_LECTURE = frozenset({"CAPABILITY", "LOGIN", "LIST", "EXAMINE", "SEARCH", "FETCH", "LOGOUT", "NOOP"})
# Éléments FETCH permis : jamais BODY[...] sans PEEK, RFC822 ni RFC822.TEXT
# (ils posent \Seen), jamais X-GM-LABELS (libellés)
_FETCH_PERMIS = re.compile(r"^\((?:\s*(?:UID|FLAGS|INTERNALDATE|RFC822\.SIZE|BODY\.PEEK\[[^\]]*\](?:<\d+\.\d+>)?))+\s*\)$")


class ErreurImap(Exception):
    """Échec IMAP ; le message ne contient jamais le mot de passe."""


class CommandeInterdite(ErreurImap):
    """Commande hors de la liste blanche : jamais envoyée au serveur."""


def hote_imap(compte: dict) -> str:
    """Serveur IMAP du compte : Gmail seulement (préréglage du compte d'envoi)."""
    if compte.get("preset") == "gmail" or (compte.get("serveur") or "").lower() == "smtp.gmail.com":
        return HOTE_GMAIL
    raise ErreurImap("Lecture de la boîte : seul un compte d'envoi Gmail est pris en charge.")


def connexion_gmail(compte: dict) -> imaplib.IMAP4:
    return imaplib.IMAP4_SSL(hote_imap(compte), PORT, ssl_context=ssl.create_default_context(), timeout=DELAI_S)


def date_imap(d: date | datetime) -> str:
    mois = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    return f"{d.day:02d}-{mois[d.month - 1]}-{d.year}"


def chaine(valeur: str) -> str:
    """Chaîne IMAP entre guillemets ; refuse les retours à la ligne."""
    if any(c in valeur for c in "\r\n\0"):
        raise ErreurImap("Critère de recherche invalide.")
    return '"' + valeur.replace("\\", "\\\\").replace('"', '\\"') + '"'


def ou(criteres: list[str]) -> str:
    """Disjonction IMAP de critères (OR a OR b c)."""
    if not criteres:
        raise ValueError("aucun critère")
    texte = criteres[-1]
    for c in reversed(criteres[:-1]):
        texte = f"OR {c} {texte}"
    return texte


_LISTE = re.compile(rb'^\((?P<attributs>[^)]*)\)\s+(?:"(?:[^"\\]|\\.)*"|NIL)\s+(?P<nom>.+)$')
_UID = re.compile(rb"\bUID\s+(\d+)")
_FLAGS = re.compile(rb"\bFLAGS\s+\(([^)]*)\)")


def _uid(entete: bytes) -> int | None:
    m = _UID.search(entete)
    return int(m.group(1)) if m else None


class _Base:
    def __init__(self, compte: dict, fabrique=None):
        self._compte = compte
        self._fabrique = fabrique or connexion_gmail
        self._conn = None
        self.commandes: list[str] = []   # noms des commandes envoyées, pour les tests et le rapport

    def _sans_secret(self, texte) -> str:
        texte = str(texte)
        mdp = self._compte.get("mot_de_passe") or ""
        return texte.replace(mdp, "***") if mdp else texte

    def _appel(self, nom: str, fn, *args):
        self.commandes.append(nom)
        try:
            typ, data = fn(*args)
        except imaplib.IMAP4.error as e:
            raise ErreurImap(f"Le serveur IMAP a refusé {nom} : {self._sans_secret(e)}") from None
        except (OSError, ssl.SSLError) as e:
            raise ErreurImap(f"Serveur IMAP injoignable ou connexion coupée pendant {nom} "
                             f"({type(e).__name__}).") from None
        if typ != "OK":
            raise ErreurImap(f"Le serveur IMAP a refusé {nom} : {self._sans_secret(data)}")
        return data

    def ouvrir(self):
        try:
            self._conn = self._fabrique(self._compte)
        except (OSError, ssl.SSLError) as e:
            raise ErreurImap(f"Serveur IMAP injoignable ({type(e).__name__}).") from None
        self._appel("LOGIN", self._conn.login, self._compte["identifiant"], self._compte["mot_de_passe"])
        return self

    def fermer(self):
        if self._conn is not None:
            try:
                self.commandes.append("LOGOUT")
                self._conn.logout()
            except Exception:
                pass
            self._conn = None

    def __enter__(self):
        return self.ouvrir()

    def __exit__(self, *exc):
        self.fermer()

    def dossiers_speciaux(self) -> dict[str, str]:
        """{attribut: nom tel que le serveur l'écrit} : \\All, \\Sent,
        \\Drafts, \\Trash (RFC 6154), et INBOX."""
        out = {"\\Inbox": "INBOX"}
        for ligne in self._appel("LIST", self._conn.list) or []:
            if not isinstance(ligne, bytes):
                continue
            m = _LISTE.match(ligne)
            if not m:
                continue
            nom = m.group("nom").decode("ascii", "replace").strip()
            for attribut in m.group("attributs").decode("ascii", "replace").split():
                if attribut in ("\\All", "\\Sent", "\\Drafts", "\\Trash", "\\Junk"):
                    out.setdefault(attribut, nom)
        return out


# ─── Lecture seule ────────────────────────────────────────────────────────────
class Lecture(_Base):
    """Connexion en lecture seule (voir le module)."""

    def _verifier(self, commande: str, *args):
        if commande not in COMMANDES_LECTURE:
            raise CommandeInterdite(f"Commande {commande} refusée : la lecture de la boîte est en lecture seule.")
        if commande == "FETCH" and not _FETCH_PERMIS.match(args[1].upper()):
            raise CommandeInterdite(f"FETCH {args[1]} refusé : seuls FLAGS et BODY.PEEK sont permis.")

    def examiner(self, dossier: str) -> int:
        """EXAMINE (jamais SELECT) ; retourne le nombre de mails du dossier."""
        self._verifier("EXAMINE")
        nom = dossier if dossier.startswith('"') else chaine(dossier)
        data = self._appel("EXAMINE", self._conn.select, nom, True)
        if not getattr(self._conn, "is_readonly", True):
            raise ErreurImap("Le dossier ne s'est pas ouvert en lecture seule : arrêt.")
        try:
            return int(data[0])
        except (TypeError, ValueError, IndexError):
            return 0

    def chercher(self, *criteres: str) -> list[int]:
        self._verifier("SEARCH")
        data = self._appel("SEARCH", self._conn.uid, "SEARCH", *criteres)
        return sorted({int(x) for x in (data[0] or b"").split()}) if data else []

    def chercher_par_lots(self, prefixe: list[str], termes: list[str]) -> list[int]:
        """UID des mails qui vérifient `prefixe` et au moins un des termes,
        en commandes de LOT_RECHERCHE termes au plus."""
        uids = set()
        for i in range(0, len(termes), LOT_RECHERCHE):
            uids.update(self.chercher(*prefixe, ou(termes[i:i + LOT_RECHERCHE])))
        return sorted(uids)

    def _fetch(self, uids: list[int], elements: str) -> list:
        self._verifier("FETCH", None, elements)
        sortie = []
        for i in range(0, len(uids), LOT_FETCH):
            lot = ",".join(str(u) for u in uids[i:i + LOT_FETCH])
            sortie.extend(self._appel("FETCH", self._conn.uid, "FETCH", lot, elements) or [])
        return sortie

    def drapeaux(self, uids: list[int]) -> dict[int, frozenset]:
        """{uid: drapeaux} (FETCH FLAGS : ne change rien)."""
        out = {}
        for ligne in self._fetch(uids, "(UID FLAGS)") if uids else []:
            entete = ligne[0] if isinstance(ligne, tuple) else ligne
            if not isinstance(entete, bytes):
                continue
            uid, m = _uid(entete), _FLAGS.search(entete)
            if uid is not None and m:
                out[uid] = frozenset(m.group(1).decode("ascii", "replace").split())
        return out

    def _contenus(self, uids: list[int], section: str) -> dict[int, bytes]:
        out = {}
        for ligne in self._fetch(uids, f"(UID BODY.PEEK[{section}])") if uids else []:
            if isinstance(ligne, tuple) and len(ligne) >= 2:
                uid = _uid(ligne[0])
                if uid is not None:
                    out[uid] = ligne[1]
        return out

    def entetes(self, uids: list[int], champs) -> dict[int, bytes]:
        """En-têtes choisis seulement, sans le corps (BODY.PEEK[HEADER.FIELDS (...)])."""
        return self._contenus(uids, f"HEADER.FIELDS ({' '.join(champs)})")

    def messages(self, uids: list[int]) -> dict[int, bytes]:
        """Mails entiers (BODY.PEEK[]) : seulement pour des mails rattachés."""
        return self._contenus(uids, "")


# ─── Écritures permises ───────────────────────────────────────────────────────
class Ecriture(_Base):
    """Les deux seules écritures (voir le module), chacune dans sa méthode."""

    def restaurer_vu(self, dossier: str, a_retirer: list[int], a_remettre: list[int]):
        """Remet \\Seen comme avant le passage : retiré des mails qu'il a
        marqués lus, remis à ceux qu'il aurait marqués non lus. Rien d'autre."""
        nom = dossier if dossier.startswith('"') else chaine(dossier)
        self._appel("SELECT", self._conn.select, nom, False)
        if a_retirer:
            self._appel("STORE", self._conn.uid, "STORE", ",".join(map(str, a_retirer)), "-FLAGS.SILENT", "(\\Seen)")
        if a_remettre:
            self._appel("STORE", self._conn.uid, "STORE", ",".join(map(str, a_remettre)), "+FLAGS.SILENT", "(\\Seen)")
        self._appel("CLOSE", self._conn.close)   # CLOSE n'efface rien sans \Deleted, jamais posé ici

    def deposer_brouillon(self, message: bytes) -> str:
        """APPEND dans le dossier \\Drafts ; refusé si BOITE_BROUILLONS_GMAIL
        n'est pas activé. Retourne le nom du dossier."""
        if not config.brouillons_gmail_actifs():
            raise CommandeInterdite("Brouillons Gmail désactivés : réglage BOITE_BROUILLONS_GMAIL absent ou faux.")
        dossier = self.dossiers_speciaux().get("\\Drafts")
        if not dossier:
            raise ErreurImap("Dossier des brouillons introuvable sur le serveur.")
        nom = dossier if dossier.startswith('"') else chaine(dossier)
        self._appel("APPEND", self._conn.append, nom, "(\\Draft)", imaplib.Time2Internaldate(time.time()), message)
        return dossier
