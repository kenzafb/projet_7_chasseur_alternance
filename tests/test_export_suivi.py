"""Export du suivi (D253) : candidatures et réponses, CSV et XLSX, par mode
ou tous modes ; entreprise, adresse visée, date d'envoi, statut, dernière
réponse et sa catégorie, action à faire, relance ; jamais le texte d'un
mail ; jamais une formule ; isolé par utilisateur."""

import csv
import io
import re
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from xml.etree import ElementTree

import pytest

from database.candidatures_db import ajouter_candidature
from database.connexion import SessionLocal
from database.entreprises_db import ajouter_entreprises, lire_entreprises, modifier_statut_suivi, sauvegarder_entreprises
from database.export_suivi import COLONNES, en_xlsx
from database.models import Relance, ReponseMail

NS = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
RECU = datetime(2026, 11, 20, 9, 30, tzinfo=timezone.utc)


def _envoyer(uid, mode, noms, adresses):
    ajouter_entreprises(uid, [{"siret": f"{i:02d}{mode}", "nom": nom} for i, nom in enumerate(noms)], mode=mode)
    liste = lire_entreprises(uid, mode)
    for e, a in zip(liste, adresses, strict=True):
        e.update(mail_envoye=True, mail_envoye_le="2026-11-10 09:00", mail_destinataires=[a])
    sauvegarder_entreprises(uid, liste, mode)
    return [e["_id"] for e in lire_entreprises(uid, mode)]


@pytest.fixture
def alice(utilisateur):
    client, uid = utilisateur("a@test.fr", prenom="Alice")
    ajouter_candidature(uid, {"id": "O1", "titre": "Dev", "entreprise": "Ent O1", "lien": "https://ft/O1",
                              "statut": "nouveau"})
    client.post("/api/offre/postuler", json={"id": "O1", "date": date.today().isoformat()})
    gamma, delta, formule = _envoyer(uid, "alternance", ["Gamma", "Delta", "=HYPERLINK(\"http://x\")"],
                                     ["rh@gamma.fr", "rh@delta.fr", "rh@f.fr"])
    (job,) = _envoyer(uid, "job", ["JobCo"], ["rh@jobco.fr"])
    with SessionLocal() as db:
        db.add_all([
            ReponseMail(user_id=uid, message_id="<a@g>", entreprise_id=gamma, mode="alternance", recu_le=RECU,
                        type="humaine", categorie="demande_infos", texte="TEXTE-SECRET du mail",
                        brouillon="BROUILLON-SECRET", actions=[{"type": "lien", "valeur": "https://gamma.fr/jobs",
                                                                "faite": False}]),
            ReponseMail(user_id=uid, message_id="<b@g>", entreprise_id=gamma, mode="alternance",
                        recu_le=datetime(2026, 11, 12, tzinfo=timezone.utc), type="automatique"),
            ReponseMail(user_id=uid, message_id="<c@d>", entreprise_id=delta, mode="alternance", recu_le=RECU,
                        type="bounce", raison_bounce="inexistante", code_bounce="5.1.1"),
            Relance(user_id=uid, entreprise_id=gamma, mode="alternance", destinataire="rh@gamma.fr",
                    propose_le=RECU, brouillon="RELANCE-SECRETE"),
            Relance(user_id=uid, entreprise_id=job, mode="job", destinataire="rh@jobco.fr", etat="envoyee",
                    envoyee_le=RECU)])
        db.commit()
    modifier_statut_suivi(uid, delta, "bounce", "alternance")                 # comme le relevé l'aurait fait
    return client, uid


def _csv(client, **params):
    r = client.get("/api/suivi/export", params={"format": "csv", **params})
    assert r.status_code == 200
    return r, list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))


def _par_entreprise(lignes):
    return {x[2]: dict(zip(COLONNES, x, strict=True)) for x in lignes[1:]}


def test_csv_du_mode_colonnes_et_valeurs(alice):
    client, _ = alice
    r, lignes = _csv(client)
    assert r.content.startswith(b"\xef\xbb\xbf") and r.headers["content-type"].startswith("text/csv")
    assert re.fullmatch(r'attachment; filename="chasseur_suivi_alternance_\d{4}-\d{2}-\d{2}\.csv"',
                        r.headers["content-disposition"])
    assert tuple(lignes[0]) == COLONNES
    par = _par_entreprise(lignes)
    g = par["Gamma"]
    assert (g["Mode"], g["Type"], g["Adresse visée"], g["Date d'envoi"]) == ("alternance", "Entreprise", "rh@gamma.fr",
                                                                             "2026-11-10")
    assert g["Dernière réponse"] == "2026-11-20 10:30"                            # heure de Paris
    assert g["Catégorie de la réponse"] == "demande d'informations"
    assert g["Action à faire"] == ("répondre à la demande (brouillon prêt) ; site carrières : https://gamma.fr/jobs ; "
                                   "relance proposée, à valider dans Candidatures (« À traiter »)")
    assert g["Relance"] == "proposée le 2026-11-20"
    d = par["Delta"]
    assert (d["Statut"], d["Catégorie de la réponse"], d["Action à faire"]) == (
        "Adresse invalide", "bounce : adresse inexistante", "")
    o = par["Ent O1"]
    assert (o["Type"], o["Poste"], o["Date d'envoi"], o["Statut"]) == ("Offre", "Dev", date.today().isoformat(), "Postulée")
    assert "JobCo" not in par                                                    # autre mode


def test_jamais_le_texte_du_mail_ni_les_brouillons(alice):
    client, _ = alice
    for format_ in ("csv", "xlsx"):
        contenu = client.get("/api/suivi/export", params={"format": format_, "tous_modes": "true"}).content
        texte = contenu.decode("utf-8", "replace") if format_ == "csv" else _xml_feuille(contenu)
        assert "SECRET" not in texte


def test_jamais_une_formule_en_csv(alice):
    client, _ = alice
    _, lignes = _csv(client)
    assert any(x[2] == "'=HYPERLINK(\"http://x\")" for x in lignes)


def test_tous_les_modes(alice):
    client, _ = alice
    r, lignes = _csv(client, tous_modes="true")
    assert "chasseur_suivi_tous_modes_" in r.headers["content-disposition"]
    par = _par_entreprise(lignes)
    assert par["JobCo"]["Mode"] == "job" and par["JobCo"]["Relance"] == "envoyée le 2026-11-20"
    assert [x[0] for x in lignes[1:]] == sorted([x[0] for x in lignes[1:]], key=("alternance", "stage", "job").index)


def _xml_feuille(contenu: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(contenu)) as z:
        return z.read("xl/worksheets/sheet1.xml").decode("utf-8")


def _cellules(contenu: bytes) -> list[list[str]]:
    racine = ElementTree.fromstring(_xml_feuille(contenu))
    return [[c.findtext("x:is/x:t", "", NS) for c in row.findall("x:c", NS)] for row in racine.iter(f"{{{NS['x']}}}row")]


def test_xlsx_valide_memes_lignes_que_le_csv(alice):
    client, _ = alice
    r = client.get("/api/suivi/export", params={"format": "xlsx", "tous_modes": "true"})
    assert r.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert r.headers["content-disposition"].endswith('.xlsx"')
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert z.testzip() is None
        assert set(z.namelist()) == {"[Content_Types].xml", "_rels/.rels", "xl/workbook.xml",
                                     "xl/_rels/workbook.xml.rels", "xl/styles.xml", "xl/worksheets/sheet1.xml"}
        for nom in z.namelist():
            ElementTree.fromstring(z.read(nom))                                  # XML bien formé
    _, lignes = _csv(client, tous_modes="true")
    attendu = [[v[1:] if v.startswith("'=") else v for v in x] for x in lignes]   # le XLSX n'a pas d'apostrophe
    assert _cellules(r.content) == attendu
    feuille = _xml_feuille(r.content)
    assert 't="inlineStr" s="1"' in feuille and 'state="frozen"' in feuille and "<autoFilter" in feuille
    assert "<f>" not in feuille                                                  # aucune formule


def test_xlsx_caracteres_de_controle_retires_et_echappement():
    contenu = en_xlsx([["stage", "Entreprise", "A & B <x>\x01\x0b", "", "", "", "", "", "", "", ""]])
    assert _cellules(contenu)[1][2] == "A & B <x>"


def test_format_inconnu_refuse_et_isolation(alice, utilisateur):
    client, _ = alice
    assert client.get("/api/suivi/export", params={"format": "pdf"}).status_code == 422
    autre, _ = utilisateur("b@test.fr", prenom="Bob")
    _, lignes = _csv(autre, tous_modes="true")
    assert lignes == [list(COLONNES)]


def test_bouton_dans_la_page():
    html = Path("templates/partials/candidatures.html").read_text(encoding="utf-8")
    js = Path("static/js/candidatures.js").read_text(encoding="utf-8")
    assert 'data-export="csv"' in html and 'data-export="xlsx"' in html and "data-export-tous" in html
    assert "/api/suivi/export?" in js and 'p.set("tous_modes", "true")' in js
