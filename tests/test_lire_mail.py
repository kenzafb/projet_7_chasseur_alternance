"""« Lire le mail » (D288) : texte pas gardé en base, lu dans Gmail à la
demande, en lecture seule (jamais marqué lu, jamais enregistré) ; message
clair si Gmail ne répond pas. Faux serveur IMAP."""

from boite import lire_mail
from database.connexion import SessionLocal
from database.models import ReponseMail
from tests.test_boite import boite  # noqa: F401
from tests.test_libelles_gmail import drapeaux, ecritures, monde  # noqa: F401


def _sans_texte_en_base(uid):
    with SessionLocal() as db:
        r = db.query(ReponseMail).one()
        r.texte = ""
        db.commit()
        return r.id


def test_texte_lu_dans_gmail_sans_marquer_lu_ni_enregistrer(monde):  # noqa: F811
    s = monde.serveur
    rid = _sans_texte_en_base(monde.uid)
    avant = drapeaux(s)
    r = lire_mail.texte_du_mail(monde.uid, rid, fabrique=s.fabrique)
    assert r == {"texte": "nous ne donnerons pas suite", "source": "gmail"}
    assert drapeaux(s) == avant and ecritures(s) == []              # ni \Seen, ni aucune écriture
    commandes = {c for c, _ in s.commandes}
    assert "EXAMINE" in commandes and "SELECT" not in commandes      # dossier ouvert en lecture seule
    with SessionLocal() as db:
        assert db.get(ReponseMail, rid).texte == ""                   # jamais enregistré


def test_texte_en_base_sans_connexion(monde):  # noqa: F811
    s = monde.serveur
    with SessionLocal() as db:
        r = db.query(ReponseMail).one()
        r.texte = "Texte gardé."
        db.commit()
        rid = r.id
    s.commandes.clear()
    assert lire_mail.texte_du_mail(monde.uid, rid, fabrique=s.fabrique) == {"texte": "Texte gardé.", "source": "base"}
    assert s.commandes == []


def test_gmail_injoignable_message_clair(monde):  # noqa: F811
    import pytest

    from shared.erreurs import ErreurUtilisateur
    rid = _sans_texte_en_base(monde.uid)

    def coupee(_compte=None):
        raise OSError("réseau coupé")
    with pytest.raises(ErreurUtilisateur, match="Gmail ne répond pas"):
        lire_mail.texte_du_mail(monde.uid, rid, fabrique=coupee)


def test_route_lire_le_mail(monde, monkeypatch, utilisateur):  # noqa: F811
    s = monde.serveur
    rid = _sans_texte_en_base(monde.uid)
    vraie = lire_mail.texte_du_mail
    monkeypatch.setattr(lire_mail, "texte_du_mail", lambda u, i: vraie(u, i, fabrique=s.fabrique))
    s.client.mode = "stage"
    assert s.client.get(f"/api/actions/{rid}/texte").json()["texte"] == "nous ne donnerons pas suite"

    def coupee(_compte=None):
        raise OSError("réseau coupé")
    monkeypatch.setattr(lire_mail, "texte_du_mail", lambda u, i: vraie(u, i, fabrique=coupee))
    r = s.client.get(f"/api/actions/{rid}/texte")
    assert r.status_code == 502 and r.json()["erreur"] == lire_mail.INJOIGNABLE
    autre, _ = utilisateur("b@test.fr")
    assert autre.get(f"/api/actions/{rid}/texte").status_code == 404     # le mail d'un autre compte : rien
