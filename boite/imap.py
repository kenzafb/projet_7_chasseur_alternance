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
  - Ecriture : trois opérations, et seulement elles : remettre le drapeau
    \\Seen tel qu'il était (si un passage l'a changé malgré EXAMINE),
    déposer un brouillon (APPEND dans le dossier \\Drafts), ce dernier
    coupé tant que BOITE_BROUILLONS_GMAIL n'est pas activé, déplacer
    dans la Corbeille (UID MOVE vers \\Trash) des mails choisis par le
    nettoyage (D233), et poser ou retirer les libellés Gmail du Chasseur
    (« Chasseur/... ») et le libellé Boîte de réception (\\Inbox) par
    X-GM-LABELS, sans toucher \\Seen (D250). Jamais de STORE d'un autre
    drapeau, COPY, EXPUNGE ni envoi.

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
# Libellés Gmail : lus seulement par le nettoyage (D233), pour ne jamais
# toucher un mail portant un libellé posé par l'utilisateur
_FETCH_PERMIS_LIBELLES = re.compile(
    r"^\((?:\s*(?:UID|FLAGS|INTERNALDATE|RFC822\.SIZE|X-GM-LABELS|X-GM-THRID|BODY\.PEEK\[[^\]]*\](?:<\d+\.\d+>)?))+\s*\)$")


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


# Libellés que le rangement (D250) peut poser ou retirer, et seulement eux
RACINE_LIBELLES = "Chasseur"
BOITE_DE_RECEPTION = "\\Inbox"
LOT_LIBELLES = 50          # UID par STORE de libellés ; \Seen contrôlé après chaque lot


def utf7_imap(texte: str) -> str:
    """Nom de dossier ou de libellé en UTF-7 modifié (RFC 3501, 5.1.3), tel
    que Gmail l'attend et le rend (« À répondre » → « &AMA- r&AOk-pondre »)."""
    import base64
    out, buf = [], []

    def vider():
        if buf:
            b64 = base64.b64encode("".join(buf).encode("utf-16-be")).decode().rstrip("=").replace("/", ",")
            out.append(f"&{b64}-")
            buf.clear()
    for c in texte:
        if 0x20 <= ord(c) <= 0x7E:
            vider()
            out.append("&-" if c == "&" else c)
        else:
            buf.append(c)
    vider()
    return "".join(out)


def depuis_utf7_imap(texte: str) -> str:
    """Inverse de utf7_imap ; un nom mal formé est rendu tel quel."""
    import base64
    try:
        def bloc(m):
            if m.group(1) == "":
                return "&"
            b64 = m.group(1).replace(",", "/")
            return base64.b64decode(b64 + "=" * (-len(b64) % 4)).decode("utf-16-be")
        return re.sub(r"&([A-Za-z0-9+,]*)-", bloc, texte)
    except (ValueError, UnicodeDecodeError):
        return texte


def libelle_du_chasseur(nom: str) -> bool:
    """« Chasseur » ou « Chasseur/... » (nom décodé)."""
    return nom == RACINE_LIBELLES or nom.startswith(RACINE_LIBELLES + "/")


_UIDVALIDITY = re.compile(rb"UIDVALIDITY\s+(\d+)")
_DATE_INTERNE = re.compile(rb'INTERNALDATE\s+"([^"]+)"')


def _uidvalidity(conn) -> str | None:
    try:
        _, data = conn.response("UIDVALIDITY")
        valeur = (data or [None])[-1]
        return valeur.decode() if isinstance(valeur, bytes) else valeur
    except Exception:
        return None


def _liste_entre_parentheses(texte: str) -> list[str]:
    """Éléments d'une liste IMAP « (a "b c" \\d) » : guillemets et
    échappements compris."""
    out, i = [], 0
    while i < len(texte):
        c = texte[i]
        if c in " ":
            i += 1
        elif c == '"':
            j, buf = i + 1, []
            while j < len(texte) and texte[j] != '"':
                if texte[j] == "\\" and j + 1 < len(texte):
                    j += 1
                buf.append(texte[j])
                j += 1
            out.append("".join(buf))
            i = j + 1
        else:
            j = i
            while j < len(texte) and texte[j] != " ":
                j += 1
            out.append(texte[i:j])
            i = j
    return out


def analyser_fetch(entete: bytes) -> dict:
    """Drapeaux, libellés Gmail et date interne d'une réponse FETCH."""
    texte = entete.decode("utf-8", "replace")
    drapeaux = _FLAGS.search(entete)
    libelles = re.search(r"X-GM-LABELS \(((?:[^()\"]|\"(?:[^\"\\\\]|\\\\.)*\")*)\)", texte)
    date_interne = _DATE_INTERNE.search(entete)
    fil = re.search(r"X-GM-THRID (\d+)", texte)
    return {"fil": format(int(fil.group(1)), "x") if fil else "", "drapeaux": frozenset(drapeaux.group(1).decode("ascii", "replace").split()) if drapeaux else frozenset(),
            "libelles": _liste_entre_parentheses(libelles.group(1)) if libelles else [],
            "date_interne": _date_interne(date_interne.group(1).decode()) if date_interne else None}


def _date_interne(texte: str):
    """« 26-Nov-2026 10:00:00 +0100 » → datetime avec fuseau (None si illisible)."""
    try:
        return datetime.strptime(texte.strip(), "%d-%b-%Y %H:%M:%S %z")
    except ValueError:
        return None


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

    def libelles_existants(self) -> set[str]:
        """Noms (décodés) des dossiers et libellés de la boîte (LIST)."""
        noms = set()
        for ligne in self._appel("LIST", self._conn.list) or []:
            if isinstance(ligne, bytes) and (m := _LISTE.match(ligne)):
                nom = m.group("nom").decode("ascii", "replace").strip()
                noms.add(depuis_utf7_imap(nom[1:-1] if nom.startswith('"') else nom))
        return noms


# ─── Lecture seule ────────────────────────────────────────────────────────────
class Lecture(_Base):
    """Connexion en lecture seule (voir le module). libelles=True : permet
    aussi de lire les libellés Gmail (X-GM-LABELS), pour le nettoyage seul."""

    def __init__(self, compte: dict, fabrique=None, libelles: bool = False):
        super().__init__(compte, fabrique)
        self._libelles = libelles
        self.uidvalidity: str | None = None

    def _verifier(self, commande: str, *args):
        if commande not in COMMANDES_LECTURE:
            raise CommandeInterdite(f"Commande {commande} refusée : la lecture de la boîte est en lecture seule.")
        permis = _FETCH_PERMIS_LIBELLES if self._libelles else _FETCH_PERMIS
        if commande == "FETCH" and not permis.match(args[1].upper()):
            raise CommandeInterdite(f"FETCH {args[1]} refusé : seuls FLAGS et BODY.PEEK sont permis.")

    def examiner(self, dossier: str) -> int:
        """EXAMINE (jamais SELECT) ; retourne le nombre de mails du dossier."""
        self._verifier("EXAMINE")
        nom = dossier if dossier.startswith('"') else chaine(dossier)
        data = self._appel("EXAMINE", self._conn.select, nom, True)
        if not getattr(self._conn, "is_readonly", True):
            raise ErreurImap("Le dossier ne s'est pas ouvert en lecture seule : arrêt.")
        self.uidvalidity = _uidvalidity(self._conn)
        try:
            return int(data[0])
        except (TypeError, ValueError, IndexError):
            return 0

    def chercher(self, *criteres: str) -> list[int]:
        self._verifier("SEARCH")
        data = self._appel("SEARCH", self._conn.uid, "SEARCH", *criteres)
        return sorted({int(x) for x in (data[0] or b"").split()}) if data else []

    def chercher_libelle(self, nom: str, *avant: str) -> list[int]:
        """UID des mails qui portent le libellé Gmail `nom` (et vérifient
        `avant`). Gmail ne trouve rien pour un nom accentué écrit en UTF-7
        (« Chasseur/&AMA- faire ») : le nom part en UTF-8, en littéral, à la
        fin de la commande (CHARSET UTF-8), vérifié sur Gmail."""
        self._verifier("SEARCH")
        self._conn.literal = nom.encode("utf-8")
        try:
            data = self._appel("SEARCH", self._conn.uid, "SEARCH", "CHARSET", "UTF-8", *avant, "X-GM-LABELS")
        finally:
            self._conn.literal = None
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

    def drapeaux_et_libelles(self, uids: list[int]) -> dict[int, dict]:
        """{uid: {"drapeaux", "libelles", "date_interne", "fil"}} : FETCH FLAGS,
        X-GM-LABELS, INTERNALDATE et X-GM-THRID (conversation, en hexadécimal
        comme dans les liens de Gmail) ; ne change rien. Connexion ouverte
        avec libelles=True seulement."""
        if not self._libelles:
            raise CommandeInterdite("Libellés Gmail non demandés pour cette connexion.")
        out = {}
        for ligne in self._fetch(uids, "(UID FLAGS INTERNALDATE X-GM-LABELS X-GM-THRID)") if uids else []:
            entete = ligne[0] if isinstance(ligne, tuple) else ligne
            if isinstance(entete, bytes) and _uid(entete) is not None:
                out[_uid(entete)] = analyser_fetch(entete)
        return out

    def entetes(self, uids: list[int], champs) -> dict[int, bytes]:
        """En-têtes choisis seulement, sans le corps (BODY.PEEK[HEADER.FIELDS (...)])."""
        return self._contenus(uids, f"HEADER.FIELDS ({' '.join(champs)})")

    def messages(self, uids: list[int]) -> dict[int, bytes]:
        """Mails entiers (BODY.PEEK[]) : seulement pour des mails rattachés."""
        return self._contenus(uids, "")


# ─── Écritures permises ───────────────────────────────────────────────────────
class Ecriture(_Base):
    """Les seules écritures (voir le module), chacune dans sa méthode."""

    def restaurer_vu(self, dossier: str, a_retirer: list[int], a_remettre: list[int]):
        """Remet \\Seen comme avant le passage : retiré des mails qu'il a
        marqués lus, remis à ceux qu'il aurait marqués non lus. Rien d'autre."""
        nom = dossier if dossier.startswith('"') else chaine(dossier)
        self._appel("SELECT", self._conn.select, nom, False)
        if a_retirer:
            self._appel("STORE", self._conn.uid, "STORE", ",".join(map(str, a_retirer)), "-FLAGS.SILENT", "(\\Seen)")
        if a_remettre:
            self._appel("STORE", self._conn.uid, "STORE", ",".join(map(str, a_remettre)), "+FLAGS.SILENT", "(\\Seen)")
        # Jamais CLOSE : il effacerait pour de bon tout mail déjà marqué \Deleted dans ce dossier (D233)
        self._liberer()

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

    def deplacer_vers_corbeille(self, dossier: str, uids: list[int], uidvalidity: str | None,
                                controle=None) -> dict:
        """Déplace ces mails (UID du dossier) dans la Corbeille (\\Trash) par
        UID MOVE (RFC 6851), et rien d'autre (D233) : jamais STORE \\Deleted,
        EXPUNGE ni CLOSE (qui effacerait pour de bon un mail déjà marqué
        \\Deleted). Refusé si le serveur n'offre pas MOVE, si le dossier a
        changé de numérotation (UIDVALIDITY) depuis la lecture, ou si
        controle(infos par uid) écarte un mail au dernier moment (relu dans
        la même session, sans rien changer). Retourne {"deplaces", "ecartes"}."""
        if not uids:
            return {"deplaces": [], "ecartes": {}}
        if "MOVE" not in {c.upper() for c in getattr(self._conn, "capabilities", ())}:
            raise CommandeInterdite("Le serveur n'offre pas MOVE : rien n'est déplacé.")
        corbeille = self.dossiers_speciaux().get("\\Trash")
        if not corbeille:
            raise ErreurImap("Corbeille (\\Trash) introuvable sur le serveur : rien n'est déplacé.")
        if dossier == corbeille:
            raise CommandeInterdite("Les mails sont déjà dans la corbeille.")
        nom = dossier if dossier.startswith('"') else chaine(dossier)
        self._appel("SELECT", self._conn.select, nom, False)
        if uidvalidity is None or _uidvalidity(self._conn) != uidvalidity:
            self._liberer()
            raise ErreurImap("La numérotation du dossier a changé depuis la lecture (UIDVALIDITY) : rien n'est déplacé.")
        ecartes = {}
        if controle is not None:
            infos = {}
            lot_uid = ",".join(map(str, uids))
            for ligne in self._appel("FETCH", self._conn.uid, "FETCH", lot_uid, "(UID FLAGS X-GM-LABELS)") or []:
                entete = ligne[0] if isinstance(ligne, tuple) else ligne
                if isinstance(entete, bytes) and _uid(entete) is not None:
                    infos[_uid(entete)] = analyser_fetch(entete)
            for u in uids:
                raison = "introuvable" if u not in infos else controle(infos[u])
                if raison:
                    ecartes[u] = raison
        a_deplacer = [u for u in uids if u not in ecartes]
        cible = corbeille if corbeille.startswith('"') else chaine(corbeille)
        for i in range(0, len(a_deplacer), LOT_FETCH):
            self._appel("MOVE", self._conn.uid, "MOVE", ",".join(map(str, a_deplacer[i:i + LOT_FETCH])), cible)
        self._liberer()
        return {"deplaces": a_deplacer, "ecartes": ecartes}

    def creer_libelles(self, noms) -> list[str]:
        """Crée (CREATE) ceux des libellés du Chasseur qui n'existent pas,
        parents compris. Retourne les noms créés."""
        noms = sorted(set(noms))
        if any(not libelle_du_chasseur(n) for n in noms):
            raise CommandeInterdite("Seuls les libellés « Chasseur/... » peuvent être créés.")
        existants, crees = self.libelles_existants(), []
        for nom in noms:
            parties = nom.split("/")
            for i in range(1, len(parties) + 1):
                chemin = "/".join(parties[:i])
                if chemin not in existants:
                    self._appel("CREATE", self._conn.create, chaine(utf7_imap(chemin)))
                    existants.add(chemin)
                    crees.append(chemin)
        return crees

    def modifier_libelles(self, dossier: str, uidvalidity: str | None, changements: dict, controle=None,
                          avant_lot=None, apres_lot=None) -> dict:
        """Pose et retire des libellés Gmail par UID STORE ±X-GM-LABELS.SILENT
        (D250), et rien d'autre : seulement des libellés du Chasseur et
        \\Inbox (archiver, remettre dans la boîte de réception). changements :
        {uid: {"ajouter": [...], "retirer": [...]}} (noms décodés). Refusé si
        la numérotation du dossier a changé (UIDVALIDITY). controle(uid,
        infos relues juste avant) rend le changement à faire (éventuellement
        réduit) ou une raison (str) de ne rien faire. \\Seen relevé avant et
        après chaque lot : un changement est remis comme avant et tout
        s'arrête (ErreurImap). avant_lot(changements du lot), juste avant ses
        STORE, et apres_lot(changements faits), juste après : la base suit
        lot par lot (une coupure n'en laisse qu'un en suspens). Retourne
        {"faits": {uid: changement}, "ecartes": {uid: raison}}."""
        for ch in changements.values():
            for nom in (*ch.get("ajouter", ()), *ch.get("retirer", ())):
                if nom != BOITE_DE_RECEPTION and not libelle_du_chasseur(nom):
                    raise CommandeInterdite(f"Libellé « {nom} » refusé : seuls Chasseur/... et \\Inbox sont permis.")
        if not changements:
            return {"faits": {}, "ecartes": {}}
        nom_dossier = dossier if dossier.startswith('"') else chaine(dossier)
        self._appel("SELECT", self._conn.select, nom_dossier, False)
        if uidvalidity is None or _uidvalidity(self._conn) != uidvalidity:
            self._liberer()
            raise ErreurImap("La numérotation du dossier a changé depuis la lecture (UIDVALIDITY) : rien n'est changé.")
        faits, ecartes = {}, {}
        try:
            uids = sorted(changements)
            for i in range(0, len(uids), LOT_LIBELLES):
                lot = uids[i:i + LOT_LIBELLES]
                infos = self._infos(lot)
                avant = {u: "\\Seen" in infos[u]["drapeaux"] for u in lot if u in infos}
                a_faire = {}
                for u in lot:
                    ch = changements[u] if u in infos else "introuvable"
                    if controle is not None and u in infos:
                        ch = controle(u, infos[u])
                    if isinstance(ch, str):
                        ecartes[u] = ch
                    elif ch and (ch.get("ajouter") or ch.get("retirer")):
                        a_faire[u] = ch
                if avant_lot is not None and a_faire:
                    avant_lot(a_faire)
                for (signe, nom), groupe in self._groupes(a_faire).items():
                    valeur = nom if nom == BOITE_DE_RECEPTION else chaine(utf7_imap(nom))
                    self._appel("STORE", self._conn.uid, "STORE", ",".join(map(str, groupe)),
                                f"{signe}X-GM-LABELS.SILENT", f"({valeur})")
                apres = self._infos(lot)
                changes = [u for u in avant if ("\\Seen" in apres.get(u, {}).get("drapeaux", ())) != avant[u]]
                if changes:
                    for u in changes:
                        self._appel("STORE", self._conn.uid, "STORE", str(u),
                                    "+FLAGS.SILENT" if avant[u] else "-FLAGS.SILENT", "(\\Seen)")
                    raise ErreurImap(f"Drapeau « lu » changé sur {len(changes)} mail(s) : remis comme avant, "
                                     "rangement arrêté.")
                faits.update(a_faire)
                if apres_lot is not None and a_faire:
                    apres_lot(a_faire)
        finally:
            self._liberer()
        return {"faits": faits, "ecartes": ecartes}

    def _infos(self, uids: list[int]) -> dict[int, dict]:
        out = {}
        for ligne in self._appel("FETCH", self._conn.uid, "FETCH", ",".join(map(str, uids)),
                                 "(UID FLAGS X-GM-LABELS)") or []:
            entete = ligne[0] if isinstance(ligne, tuple) else ligne
            if isinstance(entete, bytes) and _uid(entete) is not None:
                infos = analyser_fetch(entete)
                infos["libelles"] = [depuis_utf7_imap(x) for x in infos["libelles"]]
                out[_uid(entete)] = infos
        return out

    @staticmethod
    def _groupes(a_faire: dict) -> dict:
        """{("+"|"-", libellé): [uid...]}, dans l'ordre sûr en cas de coupure :
        poser d'abord (\\Inbox compris : remettre), puis retirer, et sortir
        de la boîte de réception en tout dernier. Coupé en route, un mail
        garde au pire un libellé de trop et reste dans la boîte de réception."""
        groupes = {}
        for u, ch in a_faire.items():
            for nom in ch.get("retirer", ()):
                groupes.setdefault(("-", nom), []).append(u)
            for nom in ch.get("ajouter", ()):
                groupes.setdefault(("+", nom), []).append(u)
        rang = lambda kv: (0 if kv[0][0] == "+" else 2 if kv[0][1] == BOITE_DE_RECEPTION else 1)   # noqa: E731
        return dict(sorted(groupes.items(), key=rang))

    def _liberer(self):
        """Quitte le dossier sans rien effacer : UNSELECT si le serveur
        l'offre, sinon rien (la déconnexion n'efface rien) ; jamais CLOSE."""
        if "UNSELECT" in {c.upper() for c in getattr(self._conn, "capabilities", ())}:
            self._appel("UNSELECT", self._conn.unselect)
