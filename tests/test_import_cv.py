"""Import d'un CV dans le profil (D255) : texte sans IA (PDF par pdftotext,
DOCX lu directement), rangé par l'IA locale en JSON validé, chaque élément
absent du CV écarté, proposé champ par champ selon le mode, rien
d'enregistré sans validation, fichier jamais gardé."""

import io
import json
import shutil
import zipfile

import pytest

from shared import config, import_cv

CV_TEXTE = ("Alice Martin\nalice@exemple.fr\n\nFORMATION\nBTS SIO option SISR, Lycée Jean Jaurès, 2024-2026\n"
            "Baccalauréat général, 2024\n\nEXPÉRIENCE\nStage technicien support, Mairie de Montreuil, mai 2025 : "
            "installation de postes, gestion des comptes Active Directory\n\nCOMPÉTENCES\nLinux, Python, "
            "Active Directory, Windows Server\n\nLANGUES\nAnglais B2, Espagnol A2\n")

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def docx(paragraphes: list[str], tableau: list[str] = ()) -> bytes:
    corps = "".join(f"<w:p><w:r><w:t xml:space=\"preserve\">{p}</w:t></w:r></w:p>" for p in paragraphes)
    if tableau:
        corps += "<w:tbl><w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t>{c}</w:t><w:tab/><w:t>fin</w:t></w:r></w:p></w:tc>"
                                           for c in tableau) + "</w:tr></w:tbl>"
    xml = f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{W_NS}"><w:body>{corps}</w:body></w:document>'
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", xml)
    return tampon.getvalue()


def pdf(texte: str) -> bytes:
    from weasyprint import HTML
    html = "".join(f"<p>{ligne}</p>" for ligne in texte.splitlines() if ligne)
    return HTML(string=f"<html><body>{html}</body></html>").write_pdf()


REPONSE = {"formation": ["BTS SIO option SISR, Lycée Jean Jaurès, 2024-2026", "Baccalauréat général, 2024",
                         "Master MIAGE, Sorbonne, 2028"],                       # inventé : écarté
           "experiences": ["Stage technicien support, Mairie de Montreuil, mai 2025 : installation de postes, "
                           "gestion des comptes Active Directory"],
           "competences": ["Linux", "Python", "Active Directory", "Windows Server", "Kubernetes", "linux"],
           "langues": ["Anglais B2", "Espagnol A2", "Allemand C1"]}


# ─── Texte du CV ─────────────────────────────────────────────────────────────

@pytest.mark.skipif(not shutil.which("pdftotext"), reason="pdftotext absent")
def test_texte_d_un_pdf():
    texte = import_cv.extraire_texte("Mon CV.PDF", pdf(CV_TEXTE))
    assert "BTS SIO option SISR" in texte and "Anglais B2" in texte and "\f" not in texte


def test_texte_d_un_docx_paragraphes_et_tableau():
    texte = import_cv.extraire_texte("cv.docx", docx(CV_TEXTE.splitlines(), ["Linux", "Python"]))
    assert "Stage technicien support, Mairie de Montreuil" in texte
    assert "Linux fin" in texte and "Python fin" in texte                       # cellules, tabulation


@pytest.mark.parametrize("nom, contenu, message", [
    ("cv.txt", b"%PDF-1.4", "PDF ou en Word"),
    ("cv.pdf", b"PK\x03\x04 pas un pdf", "PDF ou en Word"),                    # extension menteuse
    ("cv.doc", b"\xd0\xcf\x11\xe0", "PDF ou en Word"),                         # ancien Word
    ("cv.docx", b"PK\x03\x04abime", "illisible"),
    ("cv.docx", docx(["Alice"]), "Presque aucun texte"),                       # ou PDF scanné
    ("cv.pdf", b"%PDF-1.4" + b"0" * (import_cv.TAILLE_MAX), "trop volumineux"),
])
def test_fichiers_refuses(nom, contenu, message):
    with pytest.raises(import_cv.ErreurUtilisateur, match=message):
        import_cv.extraire_texte(nom, contenu)


@pytest.mark.skipif(not shutil.which("pdftotext"), reason="pdftotext absent")
def test_pdf_abime_refuse():
    with pytest.raises(import_cv.ErreurUtilisateur, match="illisible"):
        import_cv.extraire_texte("cv.pdf", b"%PDF-1.4\nrien de valide")


def test_archive_piegee_refusee():
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"<a>" + b" " * (import_cv.XML_MAX + 1) + b"</a>")
    with pytest.raises(import_cv.ErreurUtilisateur, match="trop volumineux"):
        import_cv.extraire_texte("cv.docx", tampon.getvalue())


# ─── IA locale seulement ─────────────────────────────────────────────────────

@pytest.mark.parametrize("url, locale", [
    ("http://localhost:11434", True), ("http://127.0.0.1:11434/v1", True), ("http://[::1]:11434", True),
    ("http://192.168.1.20:11434", True), ("http://pc.local:11434", True), ("http://ollama:11434", True),
    ("https://api.openai.com/v1", False), ("http://8.8.8.8:11434", False), ("https://ollama.example.fr", False),
    ("http://ollama.:11434", False), ("http://[2001:4860::8888]:11434", False),
])
def test_ia_locale(url, locale):
    assert import_cv.ia_locale(url) is locale


def test_ia_distante_refusee_sans_appel(ia, monkeypatch):
    monkeypatch.setenv("IA_BASE_URL", "https://api.openai.com/v1")
    with pytest.raises(import_cv.ErreurUtilisateur, match="IA locale"):
        import_cv.ranger(CV_TEXTE)
    assert ia.appels == [] and ia.demarrages == []


# ─── Anti-invention ──────────────────────────────────────────────────────────

def test_mots_absents():
    cv = import_cv.normaliser(CV_TEXTE)
    assert import_cv.mots_absents("BTS SIO, Lycée Jean Jaurès (2024-2026)", cv) == []
    assert import_cv.mots_absents("Master MIAGE, Sorbonne, 2028", cv) == ["Master", "MIAGE", "Sorbonne", "2028"]
    assert import_cv.mots_absents("Anglais C1", cv) == ["C1"]                  # niveau inventé


# ─── Parcours complet par les routes ─────────────────────────────────────────

@pytest.fixture
def alice(utilisateur, ia):
    client, uid = utilisateur("a@test.fr", prenom="Alice")
    client.post("/api/profil?mode=alternance", json={"competences": ["Python", "Réseaux"], "langues": "Français"})
    ia.reponse = json.dumps(REPONSE, ensure_ascii=False)
    return client, uid, ia


def _lire(client, mode="alternance", nom="cv.docx", contenu=None):
    contenu = contenu or docx(CV_TEXTE.splitlines())
    return client.post(f"/api/profil/cv/lire?mode={mode}", files={"fichier": (nom, contenu)})


def test_propositions_alternance_et_rien_d_enregistre(alice, tmp_path):
    client, uid, ia = alice
    avant = client.get("/api/profil?mode=alternance").json()
    fichiers_avant = sorted(p for p in config.UPLOADS_DIR.rglob("*"))
    r = _lire(client)
    assert r.status_code == 200, r.text
    champs = {c["champ"]: c for c in r.json()["champs"]}
    assert list(champs) == ["formation", "experience", "competences", "langues"]
    f = champs["formation"]
    assert f["propose"] == "- BTS SIO option SISR, Lycée Jean Jaurès, 2024-2026\n- Baccalauréat général, 2024"
    assert f["ecartes"] == [{"texte": "Master MIAGE, Sorbonne, 2028", "absents": ["Master", "MIAGE", "Sorbonne", "2028"]}]
    assert champs["experience"]["propose"].startswith("- Stage technicien support, Mairie de Montreuil")
    c = champs["competences"]
    assert c["actuel"] == ["Python", "Réseaux"]
    assert c["propose"] == ["Linux", "Active Directory", "Windows Server"]       # nouvelles, sans doublon
    assert [e["texte"] for e in c["ecartes"]] == ["Kubernetes"]
    lg = champs["langues"]
    assert (lg["libelle"], lg["actuel"], lg["propose"]) == ("Langues", "Français", "Anglais B2, Espagnol A2")
    # L'IA locale reçoit le texte du CV, avec le modèle de l'usage « cv » et le schéma imposé
    (appel,) = ia.appels
    assert appel["model"] == "ministral-3:8b" and "Mairie de Montreuil" in appel["messages"][-1]["content"]
    assert "formation" in json.dumps(appel.get("format") or appel.get("response_format"))
    # Rien d'enregistré, aucun fichier gardé
    assert client.get("/api/profil?mode=alternance").json() == avant
    assert sorted(p for p in config.UPLOADS_DIR.rglob("*")) == fichiers_avant


def test_champs_selon_le_mode(alice):
    client, _, _ = alice
    stage = {c["champ"]: c for c in _lire(client, "stage").json()["champs"]}
    assert list(stage) == ["formation", "experience", "competences"]             # pas de langues en stage
    assert stage["formation"]["propose"] == "BTS SIO option SISR, Lycée Jean Jaurès, 2024-2026 ; Baccalauréat général, 2024"
    job = {c["champ"]: c for c in _lire(client, "job").json()["champs"]}
    assert list(job) == ["experience", "competences", "langues"]                 # pas de formation en job
    assert job["langues"]["libelle"] == "Atouts"


def test_appliquer_seulement_ce_qui_est_valide(alice):
    client, _, _ = alice
    r = client.post("/api/profil/cv/appliquer?mode=alternance",
                    json={"champs": {"formation": "- BTS SIO", "competences": ["Linux", "python", "Linux"]}})
    assert r.json() == {"ok": True, "enregistres": ["competences", "formation"]}
    p = client.get("/api/profil?mode=alternance").json()
    assert p["formation"] == "- BTS SIO" and p["langues"] == "Français" and p["experience"] == ""
    assert p["competences"] == ["Python", "Réseaux", "Linux"]                   # ajoutées, sans doublon
    assert client.get("/api/profil?mode=stage").json().get("formation", "") == ""   # autre mode intact


def test_appliquer_refuse_un_champ_hors_du_mode(alice):
    client, _, _ = alice
    r = client.post("/api/profil/cv/appliquer?mode=stage", json={"champs": {"formation": "x", "langues": "Anglais"}})
    assert r.status_code == 400 and "langues" in r.json()["erreur"]
    assert client.get("/api/profil?mode=stage").json().get("formation", "") == ""   # rien d'écrit
    r = client.post("/api/profil/cv/appliquer?mode=alternance", json={"champs": {"prenom": "Bob"}})
    assert r.status_code == 400


def test_reponse_invalide_de_l_ia(alice):
    client, _, ia = alice
    ia.reponse = '{"formation": "pas une liste"}'
    r = _lire(client)
    assert r.status_code >= 400 and "erreur" in r.json()


def test_fichier_refuse_par_la_route(alice):
    client, _, ia = alice
    r = _lire(client, nom="cv.txt", contenu=b"bonjour")
    assert r.status_code == 400 and "PDF ou en Word" in r.json()["erreur"] and ia.appels == []


def test_bloc_dans_la_page():
    from pathlib import Path
    html = Path("templates/partials/profil.html").read_text(encoding="utf-8")
    js = Path("static/js/import_cv.js").read_text(encoding="utf-8")
    assert "data-cv-fichier" in html and "data-cv-appliquer" in html and 'accept=".pdf,.docx' in html
    assert 'value="ignorer" checked' in js                                       # rien de choisi par défaut
    assert "/api/profil/cv/" in Path("static/js/api.js").read_text(encoding="utf-8")
