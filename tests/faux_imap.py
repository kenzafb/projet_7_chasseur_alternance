"""
Faux serveur IMAP pour les tests de la boîte (D229).

Parle le vrai protocole à imaplib, par une paire de sockets (aucune
connexion réseau) : LOGIN, CAPABILITY, LIST (attributs RFC 6154), EXAMINE,
SELECT, UID SEARCH (SINCE, NOT, OR, FROM, HEADER ; X-GM-LABELS : un nom
accentué en UTF-7 ne trouve rien, comme Gmail ; CHARSET UTF-8 et nom en
littéral, oui), UID FETCH (UID, FLAGS,
BODY.PEEK[...], BODY[...] qui pose \\Seen, INTERNALDATE, X-GM-LABELS),
UID STORE, UID MOVE (si avec_move), APPEND, CLOSE, UNSELECT, LOGOUT. Toute commande reçue est notée (commandes), avec ses arguments ;
les UID dont il a envoyé les en-têtes ou le corps sont notés (lus).

marque_lu_au_peek=True : serveur fautif qui pose \\Seen même sur PEEK, pour
tester l'alerte et la remise en l'état.

Libellés Gmail (D250) : `libelles` d'un mail tels que Gmail les rend (UTF-7
modifié, \\Inbox...) ; CREATE crée un libellé (rendu par LIST) ; UID STORE
±X-GM-LABELS[.SILENT] refusé pour un libellé qui n'existe pas ; UID SEARCH
X-GM-LABELS. marque_lu_au_store=True : serveur fautif qui pose \\Seen sur
un STORE de libellés.
"""

import imaplib
import re
import socket
import threading
from datetime import datetime
from email import message_from_bytes
from email.utils import parsedate_to_datetime

RECEPTION = "[Gmail]/Tous les messages"
ENVOYES = "[Gmail]/Messages envoy&AOk-s"
BROUILLONS = "[Gmail]/Brouillons"
CORBEILLE = "[Gmail]/Corbeille"
SPECIAUX = {RECEPTION: "\\All", ENVOYES: "\\Sent", BROUILLONS: "\\Drafts", CORBEILLE: "\\Trash"}


class FauxServeurImap:
    def __init__(self, identifiant="moi@gmail.com", mot_de_passe="mdp"):
        self.identifiant, self.mot_de_passe = identifiant, mot_de_passe
        self.dossiers = {"INBOX": [], RECEPTION: [], ENVOYES: [], BROUILLONS: [], CORBEILLE: []}
        self.commandes: list[tuple[str, str]] = []
        self.lus: set[tuple[str, int]] = set()      # (dossier, uid) dont un contenu est parti
        self.entetes_lus: set[tuple[str, int]] = set()
        self.marque_lu_au_peek = False
        self.avec_move = True
        self.marque_lu_au_store = False
        # Coupure réseau au n-ième UID STORE (1 = le premier) : connexion fermée sans réponse,
        # le STORE fait (réponse perdue) si coupe_apres_ecriture, sinon pas fait
        self.couper_au_store: int | None = None
        self.coupe_apres_ecriture = True
        self.libelles_crees: list[str] = []        # noms encodés, dans l'ordre de création
        self.uidvalidity = 7
        self._uid = 0

    # ── Données ──────────────────────────────────────────────────────────────
    def ajouter(self, octets: bytes, dossier=RECEPTION, drapeaux=(), libelles=()) -> int:
        self._uid += 1
        self.dossiers[dossier].append({"uid": self._uid, "octets": octets, "drapeaux": set(drapeaux),
                                       "libelles": list(libelles)})
        return self._uid

    def uids(self, dossier=RECEPTION) -> list[int]:
        return [m["uid"] for m in self.dossiers[dossier]]

    def message_ids(self, dossier=RECEPTION) -> set[str]:
        return {str(message_from_bytes(m["octets"]).get("Message-ID") or "").strip() for m in self.dossiers[dossier]}

    def drapeaux(self, uid, dossier=RECEPTION) -> set:
        return next(m["drapeaux"] for m in self.dossiers[dossier] if m["uid"] == uid)

    def noms(self) -> list[str]:
        return [c for c, _ in self.commandes]

    def fabrique(self, _compte=None):
        return _Client(self)

    # ── Protocole ────────────────────────────────────────────────────────────
    def servir(self, sock: socket.socket):
        f = sock.makefile("rwb")
        etat = {"dossier": None, "lecture_seule": True}

        def ecrire(ligne: bytes):
            f.write(ligne + b"\r\n")
            f.flush()

        ecrire(b"* OK faux IMAP pret")
        try:
            while True:
                ligne = f.readline()
                if not ligne:
                    return
                ligne = ligne.rstrip(b"\r\n")
                # Littéral en fin de ligne (APPEND) : continuation, puis lecture
                litteral = None
                m = re.search(rb"\{(\d+)\}$", ligne)
                if m:
                    ecrire(b"+ pret")
                    litteral = f.read(int(m.group(1)))
                    f.readline()
                    ligne = ligne[:m.start()].rstrip()
                tag, _, reste = ligne.decode("utf-8", "replace").partition(" ")
                commande, _, args = reste.partition(" ")
                commande = commande.upper()
                if commande == "UID":
                    sous, _, args = args.partition(" ")
                    commande = f"UID {sous.upper()}"
                self.commandes.append((commande, args))
                if commande == "UID STORE" and self.couper_au_store is not None:
                    self.couper_au_store -= 1
                    if self.couper_au_store <= 0:
                        self.couper_au_store = None
                        if self.coupe_apres_ecriture:
                            self._traiter(commande, args, litteral, etat, lambda _ligne: None, tag)
                        return          # connexion coupée, sans réponse
                if self._traiter(commande, args, litteral, etat, ecrire, tag) == "fin":
                    return
        except (OSError, ValueError):
            return
        finally:
            try:
                f.close()
                sock.close()
            except OSError:
                pass

    def _traiter(self, commande, args, litteral, etat, ecrire, tag):
        ok = lambda texte="fait": ecrire(f"{tag} OK {texte}".encode())   # noqa: E731
        if commande == "CAPABILITY":
            ecrire(b"* CAPABILITY IMAP4rev1 SPECIAL-USE" + (b" MOVE UNSELECT" if self.avec_move else b""))
            return ok()
        if commande == "LOGIN":
            ident, mdp = _jetons(args)[:2]
            if (ident, mdp) != (self.identifiant, self.mot_de_passe):
                return ecrire(f"{tag} NO [AUTHENTICATIONFAILED] Invalid credentials".encode())
            return ok()
        if commande == "LOGOUT":
            ecrire(b"* BYE au revoir")
            ok()
            return "fin"
        if commande == "NOOP":
            return ok()
        if commande == "LIST":
            for nom in self.dossiers:
                attr = SPECIAUX.get(nom, "")
                ecrire(f'* LIST (\\HasNoChildren{" " + attr if attr else ""}) "/" "{nom}"'.encode())
            for nom in self.libelles_crees:
                ecrire(f'* LIST (\\HasNoChildren) "/" "{nom}"'.encode())
            return ok()
        if commande == "CREATE":
            nom = _jetons(args)[0]
            if nom in self.libelles_crees or nom in self.dossiers:
                return ecrire(f"{tag} NO [ALREADYEXISTS] existe".encode())
            self.libelles_crees.append(nom)
            return ok()
        if commande in ("EXAMINE", "SELECT"):
            nom = _jetons(args)[0]
            if nom not in self.dossiers:
                return ecrire(f"{tag} NO dossier inconnu".encode())
            etat.update(dossier=nom, lecture_seule=commande == "EXAMINE")
            ecrire(f"* {len(self.dossiers[nom])} EXISTS".encode())
            ecrire(f"* OK [UIDVALIDITY {self.uidvalidity}] ok".encode())
            return ok("[READ-ONLY] fait" if commande == "EXAMINE" else "[READ-WRITE] fait")
        if commande in ("CLOSE", "UNSELECT"):
            etat["dossier"] = None
            return ok()
        if commande == "APPEND":
            jetons = _jetons(args)
            dossier = jetons[0]
            drapeaux = re.findall(r"\\\w+", args.split('"', 2)[-1].split(")")[0]) if "(" in args else []
            self.ajouter(litteral or b"", dossier, drapeaux)
            return ok()
        boite = self.dossiers.get(etat["dossier"]) if etat["dossier"] else None
        if boite is None:
            return ecrire(f"{tag} BAD aucun dossier ouvert".encode())
        if commande == "UID SEARCH":
            jetons = _jetons(args)
            if jetons[:2] == ["CHARSET", "UTF-8"]:
                jetons = jetons[2:]
            if litteral is not None:          # libellé en UTF-8, en littéral à la fin (comme Gmail le comprend)
                jetons.append("\x00utf8:" + litteral.decode("utf-8"))
            trouves = [m["uid"] for m in boite if _verifie(jetons, m)]
            ecrire(("* SEARCH " + " ".join(map(str, trouves))).strip().encode())
            return ok()
        if commande == "UID FETCH":
            ensemble, _, elements = args.partition(" ")
            uids = {int(x) for x in ensemble.split(",") if x}
            for i, m in enumerate(boite, 1):
                if m["uid"] in uids:
                    self._fetch(etat, i, m, elements, ecrire)
            return ok()
        if commande == "UID STORE":
            if etat["lecture_seule"]:
                return ecrire(f"{tag} NO dossier en lecture seule".encode())
            ensemble, operation, drapeaux = args.split(" ", 2)
            if "X-GM-LABELS" in operation.upper():
                noms = _jetons(drapeaux.strip()[1:-1])
                inconnus = [n for n in noms if not n.startswith("\\") and n not in self.libelles_crees]
                if inconnus and operation.startswith("+"):
                    return ecrire(f"{tag} NO libelle inconnu {inconnus[0]}".encode())
                for m in boite:
                    if str(m["uid"]) in ensemble.split(","):
                        if operation.startswith("-"):
                            m["libelles"] = [x for x in m["libelles"] if x not in noms]
                        else:
                            m["libelles"] += [n for n in noms if n not in m["libelles"]]
                        if self.marque_lu_au_store:
                            m["drapeaux"].add("\\Seen")
                return ok()
            noms = set(re.findall(r"\\\w+", drapeaux))
            for m in boite:
                if str(m["uid"]) in ensemble.split(","):
                    if operation.startswith("-"):
                        m["drapeaux"] -= noms
                    else:
                        m["drapeaux"] |= noms
            return ok()
        if commande == "UID MOVE" and self.avec_move:
            if etat["lecture_seule"]:
                return ecrire(f"{tag} NO dossier en lecture seule".encode())
            ensemble, cible = args.split(" ", 1)
            cible = _jetons(cible)[0]
            uids = {int(x) for x in ensemble.split(",") if x}
            for m in [m for m in boite if m["uid"] in uids]:
                boite.remove(m)
                self._uid += 1
                self.dossiers[cible].append({**m, "uid": self._uid, "libelles": []})
            return ok()
        return ecrire(f"{tag} BAD commande inconnue {commande}".encode())

    def _fetch(self, etat, numero, m, elements, ecrire):
        e = elements.upper()
        parties = [f"UID {m['uid']}"]
        litteral = None
        section = re.search(r"BODY(\.PEEK)?\[([^\]]*)\]", e)
        if section:
            peek, quoi = bool(section.group(1)), section.group(2)
            msg = message_from_bytes(m["octets"])
            if quoi.startswith("HEADER.FIELDS"):
                champs = re.findall(r"[\w-]+", quoi.split("(", 1)[1])
                litteral = "".join(f"{k}: {v}\r\n" for k, v in msg.items() if k.upper() in champs).encode() + b"\r\n"
                self.entetes_lus.add((etat["dossier"], m["uid"]))
            else:
                litteral = m["octets"]
                self.lus.add((etat["dossier"], m["uid"]))
            if (not peek and not etat["lecture_seule"]) or (peek and self.marque_lu_au_peek):
                m["drapeaux"].add("\\Seen")
        if "FLAGS" in e:
            parties.append(f"FLAGS ({' '.join(sorted(m['drapeaux']))})")
        if "INTERNALDATE" in e:
            d = parsedate_to_datetime(message_from_bytes(m["octets"])["Date"])
            parties.append(f'INTERNALDATE "{d.strftime("%d-%b-%Y %H:%M:%S %z")}"')
        if "X-GM-LABELS" in e:
            libelles = " ".join(x if x.startswith("\\") else '"' + x.replace("\\", "\\\\").replace('"', '\\"') + '"'
                                for x in m.get("libelles", []))
            parties.append(f"X-GM-LABELS ({libelles})")
        if "X-GM-THRID" in e:          # conversation : celle du premier mail du fil (D280)
            parties.append(f"X-GM-THRID {m.get('fil') or 1000 + m['uid']}")
        if litteral is not None:
            nom = section.group(0).replace(".PEEK", "")
            tete = f"* {numero} FETCH ({' '.join(parties)} {nom} {{{len(litteral)}}}".encode()
            ecrire(tete)
            ecrire(litteral + b")")   # le littéral brut, puis la fin de la réponse
            return
        ecrire(f"* {numero} FETCH ({' '.join(parties)})".encode())


class _Client(imaplib.IMAP4):
    """imaplib.IMAP4 relié au faux serveur par une paire de sockets."""

    def __init__(self, serveur: FauxServeurImap):
        self._serveur = serveur
        super().__init__("faux-imap", 993, timeout=10)

    def open(self, host="", port=993, timeout=None):
        self.host, self.port = host, port
        client, cote_serveur = socket.socketpair()
        client.settimeout(timeout)
        threading.Thread(target=self._serveur.servir, args=(cote_serveur,), daemon=True).start()
        self.sock = client
        self.file = client.makefile("rb")


# ─── Recherche ────────────────────────────────────────────────────────────────
def _jetons(texte: str) -> list[str]:
    out, i = [], 0
    while i < len(texte):
        c = texte[i]
        if c == " ":
            i += 1
        elif c == '"':
            j, buf = i + 1, []
            while texte[j] != '"':
                if texte[j] == "\\":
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


def _verifie(jetons: list[str], m: dict) -> bool:
    msg = message_from_bytes(m["octets"])
    pile = list(jetons)

    def critere() -> bool:
        cle = pile.pop(0).upper()
        if cle == "NOT":
            return not critere()
        if cle == "OR":
            a = critere()
            b = critere()
            return a or b
        if cle in ("SINCE", "BEFORE"):
            jour = datetime.strptime(pile.pop(0), "%d-%b-%Y").date()
            try:
                d = parsedate_to_datetime(msg["Date"]).date()
            except (TypeError, ValueError):
                return True
            return d >= jour if cle == "SINCE" else d < jour
        if cle in ("FROM", "TO", "SUBJECT"):
            valeur = pile.pop(0).lower()
            return valeur in str(msg.get(cle.capitalize()) or "").lower()
        if cle == "HEADER":
            nom, valeur = pile.pop(0), pile.pop(0).lower()
            return valeur in str(msg.get(nom) or "").lower()
        if cle == "ALL":
            return True
        if cle == "X-GM-LABELS":
            from boite.imap import depuis_utf7_imap
            nom = pile.pop(0)
            if nom.startswith("\x00utf8:"):
                return nom[len("\x00utf8:"):] in [depuis_utf7_imap(x) for x in m.get("libelles", [])]
            if re.search(r"&[A-Za-z0-9+,]+-", nom):
                return False       # comme Gmail : un nom accentué en UTF-7 ne trouve rien
            return nom in m.get("libelles", [])
        raise ValueError(f"critère non pris en charge : {cle}")

    resultat = True
    while pile:
        resultat = critere() and resultat
    return resultat
