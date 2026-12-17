"""
shared/push.py
==============
Web Push sans bibliothèque de plus (automatisation) : chiffrement du
message (RFC 8291, « aes128gcm » de la RFC 8188) et identification du
serveur par VAPID (RFC 8292, jeton ES256), avec `cryptography` et
`requests`, déjà là.

Clés VAPID : scripts/generer_cles_vapid.py, puis VAPID_CLE_PRIVEE et
VAPID_CLE_PUBLIQUE dans .env (jamais dans le dépôt). VAPID_SUJET : adresse
de contact exigée par Apple (mailto: ou https:), défaut APP_URL.

Sécurité : l'adresse d'abonnement vient du navigateur ; seuls les services
de push connus sont joints (jamais une adresse interne, pas de SSRF).
"""

import base64
import json
import os
import struct
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

TAILLE_ENREGISTREMENT = 4096
DUREE_JETON_S = 12 * 3600          # au plus 24 h (RFC 8292)
TTL_S = 24 * 3600                  # gardée par le service si l'appareil est éteint
DELAI_S = 15
# Services de push des navigateurs (Apple d'abord) : rien d'autre n'est joint
HOTES_PERMIS = ("web.push.apple.com", "fcm.googleapis.com", "updates.push.services.mozilla.com")
SUFFIXES_PERMIS = (".push.apple.com", ".notify.windows.com")


class PushIndisponible(Exception):
    """Clés VAPID absentes ou illisibles."""


def b64(octets: bytes) -> str:
    return base64.urlsafe_b64encode(octets).rstrip(b"=").decode()


def deb64(texte: str) -> bytes:
    texte = (texte or "").strip()
    return base64.urlsafe_b64decode(texte + "=" * (-len(texte) % 4))


def _publique_brute(cle) -> bytes:
    return cle.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def generer_cles() -> tuple[str, str]:
    """(clé privée, clé publique) VAPID en base64url : 32 octets, 65 octets."""
    cle = ec.generate_private_key(ec.SECP256R1())
    return b64(cle.private_numbers().private_value.to_bytes(32, "big")), b64(_publique_brute(cle))


def adresse_permise(endpoint: str) -> bool:
    morceaux = urlsplit(endpoint or "")
    hote = (morceaux.hostname or "").lower()
    return (morceaux.scheme == "https" and morceaux.port in (None, 443)
            and (hote in HOTES_PERMIS or hote.endswith(SUFFIXES_PERMIS)))


# ─── Chiffrement (RFC 8291) ───────────────────────────────────────────────────
def _hkdf(sel: bytes, cle: bytes, info: bytes, longueur: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=longueur, salt=sel, info=info).derive(cle)


def chiffrer(message: bytes, p256dh: str, auth: str, *, cle_ephemere=None, sel: bytes | None = None) -> bytes:
    """Corps chiffré pour l'abonnement (p256dh, auth en base64url). Clé
    éphémère et sel tirés au hasard (fixés seulement par les tests)."""
    ua_publique = deb64(p256dh)
    secret = deb64(auth)
    cle_ephemere = cle_ephemere or ec.generate_private_key(ec.SECP256R1())
    sel = sel or os.urandom(16)
    as_publique = _publique_brute(cle_ephemere)
    partage = cle_ephemere.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(),
                                                                                          ua_publique))
    ikm = _hkdf(secret, partage, b"WebPush: info\x00" + ua_publique + as_publique, 32)
    cek = _hkdf(sel, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(sel, ikm, b"Content-Encoding: nonce\x00", 12)
    if len(message) + 1 + 16 > TAILLE_ENREGISTREMENT:
        raise ValueError("Message trop long pour une notification.")
    entete = sel + struct.pack(">I", TAILLE_ENREGISTREMENT) + bytes([len(as_publique)]) + as_publique
    return entete + AESGCM(cek).encrypt(nonce, message + b"\x02", None)


# ─── VAPID (RFC 8292) ─────────────────────────────────────────────────────────
@dataclass(frozen=True)
class CleVapid:
    privee: str      # base64url, 32 octets
    publique: str    # base64url, 65 octets
    sujet: str       # mailto: ou https:

    def jeton(self, endpoint: str, maintenant: float | None = None) -> str:
        morceaux = urlsplit(endpoint)
        corps = {"aud": f"{morceaux.scheme}://{morceaux.netloc}",
                 "exp": int((maintenant or time.time()) + DUREE_JETON_S), "sub": self.sujet}
        signe = (b64(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode()) + "."
                 + b64(json.dumps(corps, separators=(",", ":")).encode()))
        cle = ec.derive_private_key(int.from_bytes(deb64(self.privee), "big"), ec.SECP256R1())
        r, s = decode_dss_signature(cle.sign(signe.encode(), ec.ECDSA(hashes.SHA256())))
        return signe + "." + b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))


def cle_vapid() -> CleVapid:
    """Clés de l'environnement ; PushIndisponible si absentes ou incohérentes."""
    privee = os.getenv("VAPID_CLE_PRIVEE", "").strip()
    publique = os.getenv("VAPID_CLE_PUBLIQUE", "").strip()
    sujet = os.getenv("VAPID_SUJET", "").strip() or os.getenv("APP_URL", "").strip()
    if not privee or not publique:
        raise PushIndisponible("Notifications coupées : VAPID_CLE_PRIVEE et VAPID_CLE_PUBLIQUE manquent dans .env "
                               "(scripts/generer_cles_vapid.py).")
    if not sujet.startswith(("mailto:", "https://")):
        raise PushIndisponible("Notifications coupées : VAPID_SUJET (ou APP_URL) doit commencer par mailto: ou "
                               "https:// (Apple l'exige).")
    try:
        cle = ec.derive_private_key(int.from_bytes(deb64(privee), "big"), ec.SECP256R1())
    except (ValueError, TypeError) as e:
        raise PushIndisponible("Notifications coupées : VAPID_CLE_PRIVEE illisible.") from e
    if b64(_publique_brute(cle)) != publique:
        raise PushIndisponible("Notifications coupées : VAPID_CLE_PUBLIQUE ne correspond pas à la clé privée.")
    return CleVapid(privee, publique, sujet)


# ─── Envoi ────────────────────────────────────────────────────────────────────
@dataclass
class Resultat:
    code: int            # code HTTP ; 0 : pas de réponse (réseau)
    expire: bool         # abonnement à supprimer (404, 410)
    detail: str = ""

    @property
    def ok(self) -> bool:
        return 200 <= self.code < 300


def envoyer(abonnement: dict, donnees: dict, cle: CleVapid, *, poster=None, urgence: str = "normal") -> Resultat:
    """Envoie `donnees` (JSON) à un abonnement {endpoint, p256dh, auth}."""
    endpoint = abonnement["endpoint"]
    if not adresse_permise(endpoint):
        return Resultat(0, True, "adresse d'abonnement refusée")
    corps = chiffrer(json.dumps(donnees, ensure_ascii=False).encode(), abonnement["p256dh"], abonnement["auth"])
    entetes = {"TTL": str(TTL_S), "Urgency": urgence, "Content-Encoding": "aes128gcm",
               "Content-Type": "application/octet-stream",
               "Authorization": f"vapid t={cle.jeton(endpoint)}, k={cle.publique}"}
    if poster is None:
        import requests
        poster = requests.post
    try:
        r = poster(endpoint, data=corps, headers=entetes, timeout=DELAI_S)
    except Exception as e:      # réseau absent, délai : l'abonnement reste
        return Resultat(0, False, type(e).__name__)
    detail = ""
    if not 200 <= r.status_code < 300:
        detail = (getattr(r, "text", "") or "")[:200]
    return Resultat(r.status_code, r.status_code in (404, 410), detail)
