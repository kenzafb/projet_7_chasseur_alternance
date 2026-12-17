"""
auth/invitations.py
===================
Codes d'invitation à usage unique (securite, AUDIT S6), à la place d'un
CODE_INVITATION durable dans le fichier d'environnement.

- Créés par l'administratrice dans Paramètres ; le code n'est affiché qu'une
  fois, seule son empreinte SHA-256 est gardée (16 caractères tirés au
  hasard, environ 79 bits : pas besoin d'un hachage lent).
- Valables INVITATION_JOURS jours ; consommés dans la même transaction que
  la création du compte (UPDATE ... WHERE utilisee_le IS NULL) : deux
  inscriptions simultanées avec le même code, une seule passe.
- Base sans aucun compte (installation neuve) : CODE_INVITATION de
  l'environnement sert une seule fois, pour le premier compte, qui devient
  administratrice. Dès qu'un compte existe, il n'est plus jamais accepté.
"""

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import update

from database.models import Invitation, User
from shared.config import code_invitation as code_environnement

INVITATION_JOURS = 7
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"   # sans 0/o, 1/l/i : dicté ou recopié
GROUPES, TAILLE_GROUPE = 4, 4


def normaliser(code: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (code or "").lower())


def empreinte(code: str) -> str:
    return hashlib.sha256(normaliser(code).encode()).hexdigest()


def _maintenant() -> datetime:
    return datetime.now(timezone.utc)


def _utc(d: datetime | None) -> datetime | None:
    return d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d


def creer(db, admin_id: int) -> tuple[str, Invitation]:
    """Nouveau code (affiché une fois) et sa ligne en base (commit fait)."""
    code = "-".join("".join(secrets.choice(ALPHABET) for _ in range(TAILLE_GROUPE)) for _ in range(GROUPES))
    maintenant = _maintenant()
    invitation = Invitation(empreinte=empreinte(code), cree_par=admin_id, cree_le=maintenant,
                            expire_le=maintenant + timedelta(days=INVITATION_JOURS))
    db.add(invitation)
    db.commit()
    db.refresh(invitation)
    return code, invitation


def etat(invitation: Invitation, maintenant: datetime | None = None) -> str:
    if invitation.utilisee_le is not None:
        return "utilisee"
    return "expiree" if _utc(invitation.expire_le) <= (maintenant or _maintenant()) else "valable"


def lister(db) -> list[dict]:
    """Toutes les invitations, les plus récentes d'abord, avec l'email du
    compte créé (jamais le code)."""
    emails = dict(db.query(User.id, User.email).all())
    return [{"id": i.id, "etat": etat(i), "cree_le": _utc(i.cree_le).isoformat(),
             "expire_le": _utc(i.expire_le).isoformat(),
             "utilisee_le": _utc(i.utilisee_le).isoformat() if i.utilisee_le else None,
             "utilisee_par": emails.get(i.utilisee_par)}
            for i in db.query(Invitation).order_by(Invitation.id.desc()).all()]


def supprimer(db, invitation_id: int) -> bool:
    """Retire une invitation pas encore utilisée ; False sinon."""
    n = db.query(Invitation).filter(Invitation.id == invitation_id, Invitation.utilisee_le.is_(None)) \
        .delete(synchronize_session=False)
    db.commit()
    return n == 1


def inscriptions_ouvertes(db) -> bool:
    """Une invitation valable existe, ou la base est vide et CODE_INVITATION est posé."""
    if db.query(User.id).first() is None:
        return bool(code_environnement())
    return db.query(Invitation.id).filter(Invitation.utilisee_le.is_(None),
                                          Invitation.expire_le > _maintenant()).first() is not None


def consommer(db, code: str, user_id: int) -> bool:
    """Marque l'invitation utilisée par user_id (sans commit) ; False si le
    code est inconnu, déjà utilisé ou expiré."""
    maintenant = _maintenant()
    r = db.execute(update(Invitation)
                   .where(Invitation.empreinte == empreinte(code), Invitation.utilisee_le.is_(None),
                          Invitation.expire_le > maintenant)
                   .values(utilisee_le=maintenant, utilisee_par=user_id))
    return r.rowcount == 1


def code_premier_compte(db, code: str) -> bool:
    """Base vide et code égal à CODE_INVITATION (temps constant)."""
    attendu = code_environnement()
    if not attendu or db.query(User.id).first() is not None:
        return False
    return hmac.compare_digest(code.strip().encode(), attendu.encode())
