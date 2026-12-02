"""Extension réelle à l'extraction des adresses (D254) : liste de l'IANA
figée dans le dépôt, sans appel réseau ; extension collée à un mot suivant
coupée quand une extension plus courte et valide la précède ; adresse sans
extension réelle refusée. Et (D253) tabulation et retour chariot en début de
cellule neutralisés dans l'export CSV."""

import csv
import io
import socket

import pytest

from boite import actions
from database.export_suivi import en_csv
from scripts.lister_adresses_mal_coupees import corrections
from shared.tld import FICHIER, couper_extension, tld_reel, tlds
from spontanees.recherche_emails import deobfusquer_emails_texte, est_email_valide, extraire_emails_html


@pytest.fixture(autouse=True)
def sans_reseau(monkeypatch):
    def interdit(*a, **k):
        raise AssertionError("appel réseau")
    monkeypatch.setattr(socket, "create_connection", interdit)
    monkeypatch.setattr(socket.socket, "connect", interdit)


def test_liste_iana_figee_dans_le_depot():
    assert FICHIER.read_text(encoding="ascii").startswith("# Version ")
    assert {"com", "fr", "paris", "io", "ae", "uk", "xn--p1ai"} <= tlds()
    assert not {"the", "he", "since", "ea", "nous", "png"} & tlds()
    assert tld_reel("acme.FR") and tld_reel("acme.co.uk.") and not tld_reel("akur8.the") and not tld_reel("localhost")


@pytest.mark.parametrize("brute, attendue", [
    ("rh@acme.fr", "rh@acme.fr"),
    ("RH@Acme.COM", "rh@acme.com"),
    ("rh@acme.co.uk", "rh@acme.co.uk"),
    ("rh@acme.frNous", "rh@acme.fr"),                 # extension collée au mot suivant
    ("positions@akur8.com.The", "positions@akur8.com"),
    ("rh@acme.fr.Merci", "rh@acme.fr"),
    ("positions@akur8.the", ""),                      # aucune extension réelle : refusée
    ("partnerships@front.since", ""),
    ("contact@digitalcook.ea", ""),
    ("rh@acme.comptable", ""),                        # pas de majuscule : on ne devine pas
    ("x@localhost", ""),
    ("sans-arobase.fr", ""),
])
def test_couper_extension(brute, attendue):
    assert couper_extension(brute) == attendue


def test_extraction_html_coupe_et_refuse():
    html = ("<p>Écrivez à rh@akur8.The team, ou à jobs@acme.frNous répondons vite. "
            "Contact : contact@acme.fr. <a href='mailto:talent@acme.io'>ici</a></p>")
    assert sorted(extraire_emails_html(html)) == ["contact@acme.fr", "jobs@acme.fr", "talent@acme.io"]
    assert not est_email_valide("positions@akur8.the") and not est_email_valide("rh@front.since")
    assert est_email_valide("rh@acme.paris")


def test_deobfuscation_coupe_et_refuse():
    assert deobfusquer_emails_texte("rh [at] acme [dot] frNous") == ["rh@acme.fr"]
    assert deobfusquer_emails_texte("is at risk.The market") == []


def test_adresse_donnee_dans_une_reponse():
    texte = "Envoyez votre CV à recrutement@acme.frMerci ou à jobs@front.since longtemps."
    assert [a["valeur"] for a in actions.extraire(texte) if a["type"] == "adresse"] == ["recrutement@acme.fr"]


def test_corrections_du_script_depuis_les_donnees_gardees():
    connues = ["contact@digitalcook.ea", "contact@digitalcook.fr", "hello@autre.fr"]
    assert corrections("contact@digitalcook.ea", connues, "https://www.digitalcook.fr/x", tld_reel) == [
        ("contact@digitalcook.fr", "même adresse, autre extension, parmi les adresses gardées de l'entreprise")]
    assert corrections("positions@akur8.the", [], "https://www.akur8.com/faq", tld_reel) == [
        ("positions@akur8.com", "même partie locale sur le domaine du site de l'entreprise")]
    assert corrections("is@risk.the", [], "https://careers.deriv.com", tld_reel) == []


def test_export_csv_tabulation_et_retour_chariot_neutralises():
    lignes = [["stage", "Entreprise", "\tTab", "\rRetour", "=1+1", "+33", "-x", "@a", "ok", "a\tb", ""]]
    (ligne,) = list(csv.reader(io.StringIO(en_csv(lignes).decode("utf-8-sig")), delimiter=";"))[1:]
    assert ligne[2:10] == ["'\tTab", "'\rRetour", "'=1+1", "'+33", "'-x", "'@a", "ok", "a\tb"]
