"""PDF de lettre : contenu piégé échappé, aucune ressource chargée, fichiers
par utilisateur au nom unique, téléchargement réservé au propriétaire."""

import pytest

import lettres.pdf as pdf
from database.candidatures_db import ajouter_candidature

PIEGES = [
    '<img src="file:///etc/passwd">',
    "<script>alert(1)</script>",
    '<link rel="stylesheet" href="http://evil.test/x.css">',
    "<style>@import url(file:///etc/passwd);</style>",
]
LETTRE_PIEGEE = "Madame, Monsieur,\n\n" + "\n".join(PIEGES) + "\n\nCordialement."
PROFIL_PIEGE = {"prenom": PIEGES[0], "nom": "Lovelace", "email": "ada@test.fr",
                "ville": PIEGES[2], "telephone": PIEGES[1], "github": PIEGES[3]}
OFFRE_PIEGEE = {"id": "OFFRE-1", "titre": PIEGES[3], "entreprise": PIEGES[0], "lieu": PIEGES[2]}


@pytest.fixture
def ressources(monkeypatch):
    """Espionne le url_fetcher : toute demande de ressource est notée (et refusée)."""
    demandees = []
    refuser = pdf.refuser_ressource

    def espion(url, *args, **kwargs):
        demandees.append(url)
        return refuser(url)

    monkeypatch.setattr(pdf, "refuser_ressource", espion)
    return demandees


def test_contenu_piege_echappe():
    document = pdf.construire_html(OFFRE_PIEGEE, LETTRE_PIEGEE, PROFIL_PIEGE)
    for balise in ("<img", "<script", "<link"):
        assert balise not in document
    assert document.count("<style>") == 1   # celle du gabarit seulement
    assert "&lt;img src=&quot;file:///etc/passwd&quot;&gt;" in document
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in document


def test_aucune_ressource_chargee_pour_une_lettre_piegee(utilisateur, ressources, tmp_path):
    client, user_id = utilisateur("ada@test.fr")
    client.post("/api/profil", json=PROFIL_PIEGE)
    ajouter_candidature(user_id, dict(OFFRE_PIEGEE))
    r = client.post("/api/telecharger_pdf", json={"id": "OFFRE-1", "lettre": LETTRE_PIEGEE})
    assert r.status_code == 200
    assert ressources == []
    contenu = client.get(r.json()["url"]).content
    assert contenu.startswith(b"%PDF")
    assert b"root:" not in contenu


def test_url_fetcher_refuse_fichier_et_reseau(ressources, tmp_path):
    """Même du HTML brut (non échappé) ne peut rien charger."""
    brut = ('<html><head><link rel="stylesheet" href="http://evil.test/x.css">'
            '<style>body { background: url(file:///etc/hostname); }</style></head>'
            '<body><img src="file:///etc/passwd"><img src="https://evil.test/a.png">'
            '<p>texte</p></body></html>')
    pdf.rendre_pdf(brut, tmp_path / "brut.pdf")
    assert (tmp_path / "brut.pdf").read_bytes().startswith(b"%PDF")
    assert set(ressources) == {"http://evil.test/x.css", "file:///etc/hostname",
                               "file:///etc/passwd", "https://evil.test/a.png"}


@pytest.fixture
def serveur_local():
    """Vrai serveur HTTP sur 127.0.0.1 : compte toute requête reçue."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    recues = []

    class Gestion(BaseHTTPRequestHandler):
        def do_GET(self):
            recues.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/css")
            self.end_headers()
            self.wfile.write(b"body { background: red; }")

        def log_message(self, *args):
            pass

    serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestion)
    fil = threading.Thread(target=serveur.serve_forever, daemon=True)
    fil.start()
    yield f"http://127.0.0.1:{serveur.server_address[1]}", recues
    serveur.shutdown()
    serveur.server_close()


def test_aucune_ressource_par_aucun_chemin(ressources, serveur_local, tmp_path, monkeypatch):
    """Dépendances (PYSEC-2026-3940, 4311, 3412) : ni le réseau, ni un fichier
    local, ni une URI data: (image EPS comprise), ni le chargeur par défaut de
    WeasyPrint, quelle que soit la façon de demander la ressource."""
    import base64
    import weasyprint.urls
    base, recues = serveur_local
    par_defaut = []
    monkeypatch.setattr(weasyprint.urls.URLFetcher, "fetch",
                        lambda self, url, *a, **k: par_defaut.append(url) or (_ for _ in ()).throw(OSError(url)))
    local = tmp_path / "local.css"
    local.write_text("body { background: red; }")
    eps = base64.b64encode(b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\nshowpage\n").decode()
    svg = base64.b64encode(f'<svg xmlns="http://www.w3.org/2000/svg"><image href="{base}/svg.png" '
                           'width="5" height="5"/></svg>'.encode()).decode()
    brut = f"""<html><head>
<link rel="stylesheet" href="{base}/lien.css"><link rel="stylesheet" href="{local.as_uri()}">
<link rel="attachment" href="{local.as_uri()}">
<style>@import url({base}/import.css);
@font-face {{ font-family: X; src: url({base}/police.ttf); }}
p {{ font-family: X; background: url({local.as_uri()}); }}
h1 {{ background-image: url({base}/fond.png); list-style-image: url({base}/puce.png); }}
</style></head>
<body background="{base}/attribut.png"><h1>Titre</h1><p>texte</p>
<img src="{base}/image.png"><img src="{local.as_uri()}"><img src="local.css">
<img src="data:application/postscript;base64,{eps}"><img src="data:image/svg+xml;base64,{svg}">
<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><image href="{base}/svg2.png" width="5" height="5"/></svg>
<object data="{base}/objet.pdf"></object><embed src="{base}/embed.png">
<a rel="attachment" href="{base}/piece.txt">pièce</a>
</body></html>"""
    pdf.rendre_pdf(brut, tmp_path / "brut.pdf")
    assert (tmp_path / "brut.pdf").read_bytes().startswith(b"%PDF")
    assert recues == []                 # aucune requête n'a atteint le serveur
    assert par_defaut == []             # le chargeur par défaut n'a jamais servi
    assert f"{base}/lien.css" in ressources and f"{base}/image.png" in ressources
    assert local.as_uri() in ressources
    assert any(u.startswith("data:application/postscript") for u in ressources)


def test_rendu_sans_options_de_chargement():
    """rendre_pdf ne passe ni stylesheets, ni xmp_metadata, ni
    presentational_hints à WeasyPrint (PYSEC-2026-3940 et 3412)."""
    import inspect
    source = inspect.getsource(pdf.rendre_pdf)
    for option in ("stylesheets", "xmp_metadata", "presentational_hints", "attachments"):
        assert option not in source


def test_refuser_ressource_leve_toujours():
    with pytest.raises(pdf.RessourceInterdite):
        pdf.refuser_ressource("file:///etc/passwd")


# ─── Rangement et téléchargement ──────────────────────────────────────────────
@pytest.fixture
def homonymes(utilisateur):
    """A et B portent le même nom et ont chacun une offre de même référence."""
    clients = []
    for email in ("a@test.fr", "b@test.fr"):
        client, user_id = utilisateur(email)
        client.post("/api/profil", json={"prenom": "Ada", "nom": "Lovelace", "email": email})
        ajouter_candidature(user_id, {"id": "OFFRE-1", "titre": "Dev", "entreprise": "ACME"})
        clients.append((client, user_id))
    return clients


def _generer(client, texte="Madame, Monsieur,\n\nTexte."):
    r = client.post("/api/telecharger_pdf", json={"id": "OFFRE-1", "lettre": texte})
    assert r.status_code == 200, r.text
    return r.json()


def test_homonymes_ne_s_ecrasent_pas(homonymes, tmp_path):
    (client_a, id_a), (client_b, id_b) = homonymes
    _generer(client_a, "Madame, Monsieur,\n\nLettre de A.")
    _generer(client_b, "Madame, Monsieur,\n\nLettre de B.")
    assert len(list((tmp_path / "pdf" / f"user_{id_a}").glob("*.pdf"))) == 1
    assert len(list((tmp_path / "pdf" / f"user_{id_b}").glob("*.pdf"))) == 1


def test_telechargement_par_le_proprietaire(homonymes):
    (client_a, _), _ = homonymes
    reponse = _generer(client_a)
    r = client_a.get(reponse["url"])
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == 'attachment; filename="Lettre_de_motivation_Ada_Lovelace_ACME.pdf"'
    assert r.content.startswith(b"%PDF")
    assert "chemin" not in reponse   # plus de chemin serveur renvoyé au navigateur


def test_pdf_de_b_refuse_a_a(utilisateur):
    client_a, _ = utilisateur("a@test.fr")
    client_b, id_b = utilisateur("b@test.fr")
    client_b.post("/api/profil", json={"prenom": "Bob", "nom": "B", "email": "b@test.fr"})
    ajouter_candidature(id_b, {"id": "OFFRE-B", "titre": "Dev", "entreprise": "ACME"})
    url = client_b.post("/api/telecharger_pdf", json={"id": "OFFRE-B", "lettre": "Madame, Monsieur,"}).json()["url"]
    assert client_b.get(url).status_code == 200

    r = client_a.get(url)
    assert r.status_code == 404
    assert not r.content.startswith(b"%PDF")
    for detour in ("/api/lettre_pdf/..%2Fuser_2%2Flettre.pdf", "/api/lettre_pdf/%2Fetc%2Fpasswd"):
        assert client_a.get(detour).status_code == 404


def test_regeneration_remplace_l_ancien_fichier(homonymes, tmp_path):
    (client_a, id_a), _ = homonymes
    _generer(client_a, "Madame, Monsieur,\n\nV1.")
    _generer(client_a, "Madame, Monsieur,\n\nV2.")
    assert len(list((tmp_path / "pdf" / f"user_{id_a}").iterdir())) == 1
