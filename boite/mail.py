"""
boite/mail.py
=============
Lecture d'un mail reçu, sans IA et sans réseau (D229) : adresses, Message-ID
cités, type (bounce, réponse automatique, réponse humaine), détail d'un
bounce (adresse visée, code SMTP étendu, raison, Message-ID de l'original),
texte de la réponse sans la citation du mail d'origine.

Rien ici n'écrit ni ne journalise : les appelants décident de ce qui est
gardé (un mail non rattaché n'est jamais gardé).
"""

import re
from email import message_from_bytes, policy
from email.message import Message
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from datetime import timezone

# En-têtes lus avant tout rattachement : jamais le corps
# Mails d'essai de l'application (D278) : en-tête posé par l'envoi en mode
# essai, reconnu par toutes les lectures de la boîte (jamais une réponse,
# jamais trié, jamais rattaché ni libellé)
ENTETE_ESSAI = "X-Chasseur-Essai"


def est_essai(msg) -> bool:
    return msg.get(ENTETE_ESSAI) is not None


ENTETES = ("X-CHASSEUR-ESSAI", "FROM", "TO", "DATE", "SUBJECT", "MESSAGE-ID", "IN-REPLY-TO", "REFERENCES",
           "AUTO-SUBMITTED", "X-AUTOREPLY", "X-AUTORESPOND", "X-AUTORESPONDER", "PRECEDENCE",
           "X-FAILED-RECIPIENTS", "CONTENT-TYPE", "LIST-ID", "LIST-UNSUBSCRIBE")

BOUNCE, AUTOMATIQUE, HUMAINE = "bounce", "automatique", "humaine"

# Messageries grand public : le domaine ne désigne pas une entreprise, seule
# l'adresse exacte compte pour le rattachement
DOMAINES_GRAND_PUBLIC = frozenset({
    "gmail.com", "googlemail.com", "outlook.com", "outlook.fr", "hotmail.com", "hotmail.fr", "live.com",
    "live.fr", "msn.com", "yahoo.com", "yahoo.fr", "ymail.com", "icloud.com", "me.com", "mac.com",
    "orange.fr", "wanadoo.fr", "free.fr", "sfr.fr", "neuf.fr", "laposte.net", "bbox.fr", "aol.com",
    "aol.fr", "gmx.fr", "gmx.com", "gmx.de", "proton.me", "protonmail.com", "numericable.fr", "club-internet.fr",
})

_ID = re.compile(r"<[^<>\s]+>")
_CODE = re.compile(r"\b([245])\.(\d{1,3})\.(\d{1,3})\b")
_EXPEDITEURS_BOUNCE = re.compile(r"^(mailer-daemon|postmaster|mail-daemon|mailerdaemon)$", re.I)
_OBJET_AUTO = re.compile(
    r"(r[ée]ponse automatique|automatic reply|auto(?:matic)?[- ]?reply|autoreply|out of (?:the )?office|"
    r"\babsen(?:ce|t|te)\b|\bauto\s*:|accus[ée] de r[ée]ception|message automatique)", re.I)


def lire(octets: bytes) -> Message:
    return message_from_bytes(octets or b"", policy=policy.compat32)


def adresse(valeur) -> str:
    """Adresse seule, en minuscules ; vide si absente."""
    return (parseaddr(str(valeur or ""))[1] or "").strip().lower()


def adresses(msg: Message, entete: str) -> list[str]:
    return [a.strip().lower() for _, a in getaddresses(msg.get_all(entete) or []) if a and "@" in a]


def domaine(adr: str) -> str:
    return adr.rsplit("@", 1)[-1].lower() if "@" in (adr or "") else ""


def grand_public(adr_ou_domaine: str) -> bool:
    d = domaine(adr_ou_domaine) if "@" in adr_ou_domaine else adr_ou_domaine.lower()
    return d in DOMAINES_GRAND_PUBLIC


def meme_organisation(dom_a: str, dom_b: str) -> bool:
    """Même domaine, ou l'un sous-domaine de l'autre (rh.acme.fr, acme.fr)."""
    a, b = dom_a.lower().strip("."), dom_b.lower().strip(".")
    return bool(a and b) and (a == b or a.endswith("." + b) or b.endswith("." + a))


def message_id(msg: Message) -> str:
    m = _ID.search(str(msg.get("Message-ID") or ""))
    return m.group(0) if m else ""


def ids_cites(msg: Message) -> list[str]:
    """Message-ID cités par In-Reply-To et References, dans l'ordre, sans doublon."""
    texte = " ".join(str(msg.get(h) or "") for h in ("In-Reply-To", "References"))
    return list(dict.fromkeys(_ID.findall(texte)))


def date(msg: Message):
    try:
        d = parsedate_to_datetime(str(msg.get("Date") or ""))
    except (TypeError, ValueError, IndexError):
        return None
    if d is None:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def objet(msg: Message) -> str:
    from email.header import decode_header, make_header
    try:
        return " ".join(str(make_header(decode_header(str(msg.get("Subject") or "")))).split())[:300]
    except Exception:
        return " ".join(str(msg.get("Subject") or "").split())[:300]


# ─── Type ─────────────────────────────────────────────────────────────────────
def semble_bounce(msg: Message) -> bool:
    """D'après les seuls en-têtes : rapport de remise, expéditeur système,
    X-Failed-Recipients."""
    ct = str(msg.get("Content-Type") or "").lower()
    if "multipart/report" in ct and "delivery-status" in ct:
        return True
    if msg.get("X-Failed-Recipients"):
        return True
    local = adresse(msg.get("From")).split("@", 1)[0]
    return bool(_EXPEDITEURS_BOUNCE.match(local))


def est_automatique(msg: Message) -> bool:
    auto = str(msg.get("Auto-Submitted") or "").strip().lower()
    if auto and auto != "no":
        return True
    if any(msg.get(h) for h in ("X-Autoreply", "X-Autorespond", "X-Autoresponder")):
        return True
    if str(msg.get("Precedence") or "").strip().lower() in ("auto_reply", "bulk", "junk", "list"):
        return True
    if msg.get("List-Id") or msg.get("List-Unsubscribe"):
        return True   # lettre d'information, envoi de masse : jamais une réponse
    return bool(_OBJET_AUTO.search(objet(msg)))


def type_de(msg: Message) -> str:
    if semble_bounce(msg):
        return BOUNCE
    return AUTOMATIQUE if est_automatique(msg) else HUMAINE


# ─── Bounce ───────────────────────────────────────────────────────────────────
RAISONS = {
    ("1", "1"): "inexistante", ("1", "10"): "inexistante", ("1", "6"): "inexistante",
    ("1", "2"): "domaine_introuvable", ("4", "4"): "domaine_introuvable", ("1", "8"): "domaine_introuvable",
    ("2", "2"): "boite_pleine", ("2", "1"): "boite_desactivee", ("7", "1"): "refuse",
}
LIBELLES_RAISON = {"inexistante": "adresse inexistante", "domaine_introuvable": "domaine introuvable",
                   "boite_pleine": "boîte pleine", "boite_desactivee": "boîte désactivée",
                   "refuse": "refusé par le serveur", "autre": "autre", "inconnue": "raison inconnue"}


def raison_du_code(code: str) -> str:
    m = _CODE.fullmatch(code or "")
    if not m:
        return "inconnue"
    return RAISONS.get((m.group(2), m.group(3)), "autre")


def definitif(code: str) -> bool:
    """Seul un 5.x.x invalide une adresse ; boîte pleine (x.2.2) : jamais
    définitive, seulement notée (D229)."""
    return (code or "").startswith("5.") and raison_du_code(code) != "boite_pleine"


def _texte_brut(partie: Message) -> str:
    charge = partie.get_payload(decode=True)
    if charge is None:
        p = partie.get_payload()
        return p if isinstance(p, str) else ""
    return charge.decode(partie.get_content_charset() or "utf-8", errors="replace")


def lire_bounce(msg: Message) -> dict:
    """{"echecs": [{"adresse", "code", "action"}], "ids_origine": [...]}.
    Code : champ Status du rapport (RFC 3464), sinon premier code x.y.z
    du texte ; vide si aucun."""
    echecs, ids = [], []
    for adr in adresses(msg, "X-Failed-Recipients"):
        echecs.append({"adresse": adr, "code": "", "action": "failed"})
    textes = []
    for partie in msg.walk():
        ct = partie.get_content_type()
        if ct == "message/delivery-status":
            blocs = partie.get_payload()
            for bloc in blocs if isinstance(blocs, list) else []:
                dest = str(bloc.get("Final-Recipient") or bloc.get("Original-Recipient") or "")
                adr = adresse(dest.split(";", 1)[-1])
                if not adr:
                    continue
                code_m = _CODE.search(str(bloc.get("Status") or ""))
                code = code_m.group(0) if code_m else ""
                action = str(bloc.get("Action") or "").strip().lower()
                existant = next((e for e in echecs if e["adresse"] == adr), None)
                if existant:
                    existant.update(code=existant["code"] or code, action=action or existant["action"])
                else:
                    echecs.append({"adresse": adr, "code": code, "action": action})
        elif ct in ("message/rfc822", "message/global"):
            charge = partie.get_payload()
            for sous in charge if isinstance(charge, list) else []:
                if message_id(sous):
                    ids.append(message_id(sous))
        elif ct in ("text/rfc822-headers", "text/plain"):
            texte = _texte_brut(partie)
            textes.append(texte)
            if ct == "text/rfc822-headers":
                mid = message_id(lire(texte.encode("utf-8", "replace")))
                if mid:
                    ids.append(mid)
    corps = "\n".join(textes)
    for m in re.finditer(r"^Message-ID:\s*(<[^<>\s]+>)", corps, re.I | re.M):
        ids.append(m.group(1))
    code_texte = _CODE.search(corps)
    for e in echecs:
        if not e["code"] and code_texte and code_texte.group(1) in "45":
            e["code"] = code_texte.group(0)
    if not echecs:   # bounce en texte seul (sans rapport ni X-Failed-Recipients)
        for adr in re.findall(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+", corps):
            adr = adr.lower()
            if not _EXPEDITEURS_BOUNCE.match(adr.split("@")[0]) and adr not in [e["adresse"] for e in echecs]:
                echecs.append({"adresse": adr, "code": code_texte.group(0) if code_texte else "", "action": ""})
    return {"echecs": echecs, "ids_origine": list(dict.fromkeys(ids))}


# ─── Texte d'une réponse ──────────────────────────────────────────────────────
_DEBUT_CITATION = re.compile(
    r"^\s*(?:le .{3,120}a [ée]crit\s*:|on .{3,160}wrote\s*:|-{2,}\s*(?:original message|message d'origine|"
    r"message original)\s*-{2,}|_{5,}|de\s*:\s.+|from\s*:\s.+|envoy[ée] par\s*:.*)\s*$", re.I)
TAILLE_MAX_TEXTE = 4000


def _sans_html(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</tr>", "\n", html)
    html = re.sub(r"(?is)<blockquote.*?</blockquote>", "\n", html)
    texte = re.sub(r"<[^>]+>", " ", html)
    import html as _html
    return _html.unescape(texte)


def texte_html(msg: Message) -> str:
    """Texte de la première partie HTML ("" sans HTML), balises remplacées
    par des blancs : sert à couper les liens au bon endroit (D241), la
    partie texte générée par certains logiciels collant le mot suivant à
    l'URL. Jamais gardé."""
    for partie in msg.walk():
        if partie.get_content_type() == "text/html" and not str(partie.get("Content-Disposition") or "").startswith("attachment"):
            return _sans_html(_texte_brut(partie))
    return ""


def texte_complet(msg: Message) -> str:
    """Tout le texte du mail, citation comprise (jamais gardé : sert à
    retrouver l'adresse visée, D237)."""
    morceaux = []
    for partie in msg.walk():
        if partie.get_content_maintype() == "multipart" or str(partie.get("Content-Disposition") or "").startswith("attachment"):
            continue
        if partie.get_content_type() in ("text/plain", "text/html"):
            morceaux.append(_texte_brut(partie))
    return "\n".join(morceaux)


def texte(msg: Message) -> str:
    """Texte de la réponse, sans la citation de mon mail, réduit à
    TAILLE_MAX_TEXTE caractères."""
    brut, html = "", ""
    for partie in msg.walk():
        if partie.get_content_maintype() == "multipart" or str(partie.get("Content-Disposition") or "").startswith("attachment"):
            continue
        if partie.get_content_type() == "text/plain" and not brut:
            brut = _texte_brut(partie)
        elif partie.get_content_type() == "text/html" and not html:
            html = _texte_brut(partie)
    contenu = brut or _sans_html(html)
    lignes = []
    for ligne in contenu.replace("\r\n", "\n").split("\n"):
        if ligne.lstrip().startswith(">") or _DEBUT_CITATION.match(ligne):
            if lignes and any(l.strip() for l in lignes):
                break
            continue
        lignes.append(ligne.rstrip())
    sortie = re.sub(r"\n{3,}", "\n\n", "\n".join(lignes)).strip()
    return sortie[:TAILLE_MAX_TEXTE]
