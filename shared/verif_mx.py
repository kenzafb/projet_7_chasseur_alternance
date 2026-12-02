"""
shared/verif_mx.py
==================
Vérification DNS du domaine d'une adresse, avant tout envoi (D252).

Règles (RFC 5321, 5.1 ; RFC 7505) :
  - le domaine a un MX : valide ;
  - pas de MX, mais une adresse A ou AAAA : valide (le courrier va à cette
    adresse, « MX implicite » de RFC 5321) ;
  - NXDOMAIN (domaine inexistant) : invalide ;
  - MX nul (« 0 . », RFC 7505) : invalide, le domaine refuse tout courrier ;
  - ni MX, ni A, ni AAAA : invalide ;
  - panne DNS (délai dépassé, serveur injoignable, réponse SERVFAIL...) :
    inconnu, JAMAIS invalide ; le mail part comme avant.

Jamais de test SMTP (ni connexion au serveur de l'entreprise, ni RCPT TO) :
seulement des requêtes DNS, par le résolveur du système (dnspython).

Cache par domaine (table domaines_mx), DUREE_CACHE_JOURS : un verdict valide
ou invalide n'est redemandé qu'après 30 jours ; un « inconnu » n'est pas
gardé (redemandé au prochain envoi).
"""

from datetime import timedelta

VALIDE, INVALIDE, INCONNU = "valide", "invalide", "inconnu"
DOMAINE_INEXISTANT, MX_NUL, SANS_MX = "domaine_inexistant", "mx_nul", "sans_mx"
LIBELLES = {DOMAINE_INEXISTANT: "domaine inexistant (DNS)",
            MX_NUL: "le domaine refuse tout courrier (MX nul)",
            SANS_MX: "domaine sans serveur de courrier (ni MX, ni A/AAAA)"}
CODE = "dns"                 # etats_adresses.code d'une adresse invalidée par le DNS
DUREE_CACHE_JOURS = 30
DELAI_S = 2.0                # par serveur interrogé
DUREE_MAX_S = 5.0            # par question


def domaine_de(adresse: str) -> str:
    return (adresse or "").rsplit("@", 1)[-1].strip().strip(".").lower() if "@" in (adresse or "") else ""


# ─── Questions DNS ────────────────────────────────────────────────────────────
def _resoudre(domaine: str, type_: str):
    """("ok", [enregistrements]) | ("nxdomain", None) | ("vide", None) | ("panne", raison).
    Seul point qui parle au réseau (remplacé dans les tests)."""
    import dns.exception
    import dns.name
    import dns.resolver
    try:
        r = dns.resolver.Resolver()
        r.timeout, r.lifetime = DELAI_S, DUREE_MAX_S
        return "ok", list(r.resolve(domaine, type_, search=False))
    except dns.resolver.NXDOMAIN:
        return "nxdomain", None
    except dns.resolver.NoAnswer:
        return "vide", None
    except (dns.name.EmptyLabel, dns.name.LabelTooLong, dns.name.NameTooLong, dns.name.BadEscape):
        return "nxdomain", None              # nom de domaine impossible : aucun courrier possible
    except dns.exception.Timeout:
        return "panne", "délai dépassé"
    except dns.resolver.NoNameservers:
        return "panne", "aucun serveur DNS n'a répondu (SERVFAIL ou refus)"
    except (dns.resolver.NoResolverConfiguration, dns.exception.DNSException, OSError) as e:
        return "panne", type(e).__name__


def _mx_nul(enregistrements) -> bool:
    """Tous les MX sont « 0 . » (RFC 7505)."""
    import dns.name
    return bool(enregistrements) and all(getattr(x, "exchange", None) == dns.name.root for x in enregistrements)


def interroger(domaine: str) -> dict:
    """{"etat", "raison", "detail"} pour ce domaine, sans cache."""
    if not domaine or "." not in domaine:
        return {"etat": INVALIDE, "raison": DOMAINE_INEXISTANT, "detail": "nom de domaine incomplet"}
    quoi, mx = _resoudre(domaine, "MX")
    if quoi == "panne":
        return {"etat": INCONNU, "raison": "", "detail": f"DNS en panne ({mx})"}
    if quoi == "nxdomain":
        return {"etat": INVALIDE, "raison": DOMAINE_INEXISTANT, "detail": "NXDOMAIN"}
    if quoi == "ok":
        if _mx_nul(mx):
            return {"etat": INVALIDE, "raison": MX_NUL, "detail": "MX nul « 0 . » (RFC 7505)"}
        return {"etat": VALIDE, "raison": "", "detail": "MX"}
    for type_ in ("A", "AAAA"):          # pas de MX : l'hôte lui-même (RFC 5321, 5.1)
        quoi, info = _resoudre(domaine, type_)
        if quoi == "ok":
            return {"etat": VALIDE, "raison": "", "detail": f"sans MX, {type_}"}
        if quoi == "nxdomain":
            return {"etat": INVALIDE, "raison": DOMAINE_INEXISTANT, "detail": "NXDOMAIN"}
        if quoi == "panne":
            return {"etat": INCONNU, "raison": "", "detail": f"DNS en panne ({info})"}
    return {"etat": INVALIDE, "raison": SANS_MX, "detail": "ni MX, ni A, ni AAAA"}


# ─── Cache ────────────────────────────────────────────────────────────────────
def verifier_domaine(domaine: str, *, maintenant=None, cache: bool = True) -> dict:
    """Verdict du domaine, pris dans le cache s'il a moins de 30 jours.
    cache=False : ni lu, ni écrit (mesure en lecture seule)."""
    from database.connexion import SessionLocal
    from database.dates import depuis_base, maintenant_utc
    from database.models import DomaineMx
    domaine = (domaine or "").strip().strip(".").lower()
    maintenant = maintenant or maintenant_utc()
    if not cache:
        return interroger(domaine)
    db = SessionLocal()
    try:
        ligne = db.query(DomaineMx).filter_by(domaine=domaine).first()
        if ligne is not None and depuis_base(ligne.verifie_le) > maintenant - timedelta(days=DUREE_CACHE_JOURS):
            return {"etat": ligne.etat, "raison": ligne.raison, "detail": ligne.detail, "cache": True}
        v = interroger(domaine)
        if v["etat"] != INCONNU:        # une panne n'est jamais gardée
            ligne = ligne or DomaineMx(domaine=domaine)
            ligne.etat, ligne.raison, ligne.detail, ligne.verifie_le = v["etat"], v["raison"], v["detail"], maintenant
            db.add(ligne)
            db.commit()
        return v
    finally:
        db.close()


def verifier_adresse(adresse: str, **k) -> dict:
    return verifier_domaine(domaine_de(adresse), **k)


def libelle(raison: str) -> str:
    return LIBELLES.get(raison, raison)
