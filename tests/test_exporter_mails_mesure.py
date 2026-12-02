"""scripts/exporter_mails_mesure.py : texte sans citation, rapport de bounce limité."""
import importlib.util
from pathlib import Path

from boite import mail

_spec = importlib.util.spec_from_file_location(
    "exporter_mails_mesure", Path(__file__).resolve().parent.parent / "scripts" / "exporter_mails_mesure.py")
X = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(X)

LIGNE = {"n": "1", "date": "2026-11-26 10:00", "expediteur": "rh@acme.fr", "entreprise": "ACME", "mode": "stage",
         "type": "humaine", "categorie_proposee": "refus", "etat": "traitee"}


def _msg(corps: str, ct="text/plain"):
    return mail.lire(f"From: RH <rh@acme.fr>\r\nSubject: Re: Candidature\r\nContent-Type: {ct}; charset=utf-8\r\n\r\n{corps}".encode())


def test_citation_gmail_sur_deux_lignes_coupee():
    m = _msg("Bonjour,\nNon merci.\n\nLe mar. 26 nov. 2026 a 10:00, Moi <\nmoi@gmail.com> a écrit :\n> Ma lettre\n")
    t = X.nettoyer(mail.texte(m))
    assert "Non merci." in t and "Ma lettre" not in t and "écrit" not in t


def test_citation_outlook_coupee():
    m = _msg("Bonjour,\nTransmis au service RH.\n\nDe : Moi\nEnvoyé : mardi\nObjet : Candidature\nMa lettre\n")
    t = X.nettoyer(mail.texte(m))
    assert "Transmis" in t and "Ma lettre" not in t


def test_html_et_coupe_a_1500():
    m = _msg("<p>" + "mot " * 1000 + "</p>", "text/html")
    t = X.nettoyer(mail.texte(m))
    assert "<p>" not in t and len(t) <= X.TAILLE_TEXTE + 4 and t.endswith("[…]")


def test_bounce_code_adresse_et_dix_lignes():
    brut = (
        "From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>\r\n"
        "Content-Type: multipart/report; report-type=delivery-status; boundary=B\r\n\r\n"
        "--B\r\nContent-Type: text/plain\r\n\r\n" + "\r\n".join(f"ligne {i}" for i in range(1, 16)) + "\r\n"
        "--B\r\nContent-Type: message/delivery-status\r\n\r\nReporting-MTA: dns; x\r\n\r\n"
        "Final-Recipient: rfc822; contact@acme.fr\r\nAction: failed\r\nStatus: 5.1.1\r\n\r\n"
        "--B\r\nContent-Type: message/rfc822\r\n\r\nSubject: Ma lettre\r\n\r\nTexte de ma lettre\r\n--B--\r\n")
    texte = X.bloc(dict(LIGNE, type="bounce", categorie_proposee="bounce"), mail.lire(brut.encode()))
    assert "contact@acme.fr ; code : 5.1.1" in texte
    assert "ligne 10" in texte and "ligne 11" not in texte and "Texte de ma lettre" not in texte


def test_ligne_non_retrouvee_sans_contenu():
    t = X.bloc(dict(LIGNE, _probleme="introuvable"), None)
    assert "Mail non retrouvé (introuvable)" in t and "Texte" not in t
