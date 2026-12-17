"""Branche securite : en-têtes de sécurité (CSP avec nonce), en-têtes de
proxy crus du seul proxy de confiance, cookie sécurisé dans le conteneur,
invitations à usage unique créées par l'administratrice, avertissement à
l'inscription."""

import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command

from auth import entetes, invitations
from database.connexion import SessionLocal
from database.models import Invitation, User
from database.schema import config_alembic
from scripts import demarrer
from shared import config
from tests.conftest import CODE, MOT_DE_PASSE, ClientDeMode, code_pour_inscription

RACINE = Path(__file__).resolve().parent.parent


def _inscrire(client, code, email="nouveau@test.fr", **champs):
    data = {"email": email, "mot_de_passe": MOT_DE_PASSE, "code_invitation": code, "compris": "oui", **champs}
    return client.post("/register", data=data, follow_redirects=False)


def _user(email):
    db = SessionLocal()
    try:
        return db.query(User).filter_by(email=email).first()
    finally:
        db.close()


def _nonce(reponse):
    return re.search(r"'nonce-([^']+)'", reponse.headers["content-security-policy"]).group(1)


# ─── En-têtes de sécurité ─────────────────────────────────────────────────────
def test_entetes_sur_pages_api_statiques_et_refus(client, utilisateur):
    connecte, _ = utilisateur("a@test.fr")
    reponses = [client.get("/login"), client.get("/register"), connecte.get("/alternance"),
                connecte.get("/api/compte"), client.get("/api/compte"),
                client.get("/static/css/base.css"),
                connecte.post("/api/compte/email", json={}, headers={"Origin": "http://ailleurs.example"})]
    assert reponses[-1].status_code == 403
    for r in reponses:
        assert r.headers["x-frame-options"] == "DENY"
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["referrer-policy"] == "same-origin"
        csp = r.headers["content-security-policy"]
        assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
        assert "object-src 'none'" in csp and "'unsafe-inline'" not in csp.split("style-src")[0]


def test_chaque_script_en_ligne_porte_le_nonce_de_sa_reponse(client, utilisateur):
    connecte, _ = utilisateur("a@test.fr")
    pages = [connecte.get("/alternance"), connecte.get("/", params={"ancien": "1"}), client.get("/login"),
             client.get("/register"), client.get("/register", params={"etape": "formulaire"})]
    nonces = set()
    for r in pages:
        assert r.status_code == 200
        nonce = _nonce(r)
        nonces.add(nonce)
        for balise in re.findall(r"<script\b[^>]*>", r.text):
            if "src=" not in balise:
                assert f'nonce="{nonce}"' in balise, balise
    assert len(nonces) == len(pages)           # un nonce neuf à chaque réponse


def test_aucun_script_en_ligne_sans_nonce_dans_les_gabarits():
    for gabarit in (RACINE / "templates").rglob("*.html"):
        for balise in re.findall(r"<script\b[^>]*>", gabarit.read_text(encoding="utf-8")):
            assert "src=" in balise or "csp_nonce" in balise, (gabarit, balise)
    for js in (RACINE / "static" / "js").glob("*.js"):
        texte = js.read_text(encoding="utf-8")
        assert not re.search(r"\son[a-z]+=\"", texte) and "eval(" not in texte, js


def test_docs_politique_a_part():
    docs = dict(entetes.entetes("n", "/docs"))[b"content-security-policy"].decode()
    assert "cdn.jsdelivr.net" in docs and "frame-ancestors 'none'" in docs
    page = dict(entetes.entetes("n", "/alternance"))[b"content-security-policy"].decode()
    assert "cdn.jsdelivr.net" not in page and "'nonce-n'" in page


# ─── Proxy de confiance et cookie ─────────────────────────────────────────────
def test_en_tetes_de_proxy_jamais_crus_sans_proxy_de_confiance(monkeypatch):
    monkeypatch.delenv("PROXY_DE_CONFIANCE", raising=False)
    assert demarrer.options_proxy() == ["--no-proxy-headers"]
    monkeypatch.setenv("PROXY_DE_CONFIANCE", " 172.31.250.1 , ")
    assert demarrer.options_proxy() == ["--proxy-headers", "--forwarded-allow-ips", "172.31.250.1"]
    assert demarrer.commande("app")[-3:] == ["--proxy-headers", "--forwarded-allow-ips", "172.31.250.1"]


def test_compose_cookie_securise_et_proxy_de_confiance_la_passerelle():
    texte = (RACINE / "compose.yaml").read_text()
    assert "COOKIE_SECURE: ${COOKIE_SECURE:-true}" in texte
    assert "PROXY_DE_CONFIANCE: ${CHASSEUR_PASSERELLE:-172.31.250.1}" in texte
    assert "gateway: ${CHASSEUR_PASSERELLE:-172.31.250.1}" in texte
    assert "COOKIE_SECURE: ${COOKIE_SECURE:-false}" in (RACINE / "compose.portable.yaml").read_text()


def test_avertissement_cookie_au_demarrage(base_sqlite_a_part, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("SAUVEGARDES_DIR", str(tmp_path / "sauv"))
    monkeypatch.setattr(demarrer.os, "chdir", lambda _: None)
    monkeypatch.setattr(demarrer.os, "umask", lambda m: None)
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    assert demarrer.main(["app"], executer=lambda *_: None) == 0
    assert "COOKIE_SECURE=false" in capsys.readouterr().out
    monkeypatch.setattr(config, "COOKIE_SECURE", True)
    assert demarrer.main(["app"], executer=lambda *_: None) == 0
    assert "COOKIE_SECURE=false" not in capsys.readouterr().out


@pytest.fixture
def base_sqlite_a_part(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", f"sqlite:///{tmp_path / 'chasseur_v2.db'}")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "donnees")


# ─── Invitations ──────────────────────────────────────────────────────────────
def test_premier_compte_par_code_d_environnement_devient_administratrice(client, code_invitation):
    assert _inscrire(client, CODE).status_code == 303
    assert _user("nouveau@test.fr").administrateur is True
    # Un compte existe : le code de l'environnement ne sert plus jamais
    client.cookies.clear()
    assert _inscrire(client, CODE, email="deux@test.fr").status_code == 403
    assert _user("deux@test.fr") is None


def test_administratrice_cree_un_code_qui_ne_sert_qu_une_fois(utilisateur):
    admin, admin_id = utilisateur("admin@test.fr")
    r = admin.post("/api/invitations")
    assert r.status_code == 200
    code = r.json()["code"]
    assert re.fullmatch(r"([a-z2-9]{4}-){3}[a-z2-9]{4}", code)
    # En base : l'empreinte seulement
    db = SessionLocal()
    try:
        ligne = db.query(Invitation).one()
        assert ligne.empreinte == invitations.empreinte(code) and code not in ligne.empreinte
        assert ligne.cree_par == admin_id
    finally:
        db.close()
    assert code not in admin.get("/api/invitations").text
    nouveau = ClientDeMode(admin.app)
    # Saisie tolérante (majuscules, espaces) ; usage unique
    assert _inscrire(nouveau, f"  {code.upper()} ").status_code == 303
    assert _user("nouveau@test.fr").administrateur is False
    autre = ClientDeMode(admin.app)
    assert _inscrire(autre, code, email="autre@test.fr").status_code == 403
    assert _user("autre@test.fr") is None
    (ligne,) = admin.get("/api/invitations").json()["invitations"]
    assert ligne["etat"] == "utilisee" and ligne["utilisee_par"] == "nouveau@test.fr"
    # Une invitation utilisée ne se retire pas
    assert admin.post(f"/api/invitations/{ligne['id']}/supprimer").status_code == 400


def test_invitations_reservees_a_l_administratrice(utilisateur):
    utilisateur("admin@test.fr")
    simple, _ = utilisateur("b@test.fr")
    assert simple.get("/api/compte").json()["administrateur"] is False
    assert simple.get("/api/invitations").status_code == 403
    assert simple.post("/api/invitations").status_code == 403
    assert simple.post("/api/invitations/1/supprimer").status_code == 403
    assert "data-invitations" not in simple.get("/alternance").text


def test_carte_invitations_pour_l_administratrice(utilisateur):
    admin, _ = utilisateur("admin@test.fr")
    assert admin.get("/api/compte").json()["administrateur"] is True
    assert "data-invitations" in admin.get("/alternance").text


def test_code_expire_ou_retire_refuse(utilisateur):
    admin, _ = utilisateur("admin@test.fr")
    expire = admin.post("/api/invitations").json()
    retire = admin.post("/api/invitations").json()
    db = SessionLocal()
    try:
        db.query(Invitation).filter_by(id=expire["id"]).update(
            {"expire_le": datetime.now(timezone.utc) - timedelta(minutes=1)})
        db.commit()
    finally:
        db.close()
    assert admin.post(f"/api/invitations/{retire['id']}/supprimer").json() == {"ok": True}
    etats = {i["id"]: i["etat"] for i in admin.get("/api/invitations").json()["invitations"]}
    assert etats == {expire["id"]: "expiree"}
    for code in (expire["code"], retire["code"]):
        assert _inscrire(ClientDeMode(admin.app), code).status_code == 403
    assert _user("nouveau@test.fr") is None


def test_deux_inscriptions_un_seul_code_une_seule_passe(utilisateur):
    admin, _ = utilisateur("admin@test.fr")
    code = admin.post("/api/invitations").json()["code"]
    db = SessionLocal()
    try:
        assert invitations.consommer(db, code, None) is True
        assert invitations.consommer(db, code, None) is False
        db.rollback()
    finally:
        db.close()


def test_inscriptions_fermees_sans_invitation_valable(client, utilisateur, monkeypatch):
    utilisateur("admin@test.fr")
    anonyme = ClientDeMode(client.app)
    page = anonyme.get("/register")
    assert "inscriptions sont fermées" in page.text and 'name="mot_de_passe"' not in page.text
    assert _inscrire(anonyme, "nimporte").status_code == 403
    code_pour_inscription()                                  # une invitation valable
    assert "Avant de créer ton compte" in anonyme.get("/register").text


def test_base_vide_sans_code_d_environnement_fermee(client, monkeypatch):
    monkeypatch.delenv("CODE_INVITATION", raising=False)
    assert "inscriptions sont fermées" in client.get("/register").text
    assert _inscrire(client, "").status_code == 403


# ─── Avertissement à l'inscription ────────────────────────────────────────────
def test_avertissement_avant_le_formulaire(client, code_invitation):
    page = client.get("/register")
    assert "Avant de créer ton compte" in page.text
    assert "mot de passe d'application" in page.text and "clé qu'elle détient" in page.text
    assert 'name="mot_de_passe"' not in page.text and 'href="/register?etape=formulaire"' in page.text
    formulaire = client.get("/register", params={"etape": "formulaire"})
    assert 'name="compris"' in formulaire.text and "required" in formulaire.text


def test_inscription_refusee_sans_avoir_coche_l_avertissement(client, code_invitation):
    r = _inscrire(client, CODE, compris="")
    assert r.status_code == 400 and "Avant de créer ton compte" in r.text
    assert _user("nouveau@test.fr") is None


# ─── Migration ────────────────────────────────────────────────────────────────
def test_migration_0031_premier_compte_administratrice(tmp_path):
    chemin = tmp_path / "v30.db"
    cfg = config_alembic(f"sqlite:///{chemin}")
    command.upgrade(cfg, "0030")
    cx = sqlite3.connect(chemin)
    cx.executemany("INSERT INTO users (id, email, mot_de_passe_hash) VALUES (?, ?, 'x')",
                   [(3, "c@test.fr"), (1, "a@test.fr"), (4, "d@test.fr")])
    cx.execute("INSERT INTO profils (user_id, mode, prenom) VALUES (1, 'alternance', 'Ada')")
    cx.commit()
    cx.close()
    command.upgrade(cfg, "0031")
    cx = sqlite3.connect(chemin)
    assert cx.execute("SELECT id, administrateur FROM users ORDER BY id").fetchall() == [(1, 1), (3, 0), (4, 0)]
    assert cx.execute("SELECT prenom FROM profils").fetchall() == [("Ada",)]   # rien d'effacé
    assert cx.execute("SELECT count(*) FROM invitations").fetchone() == (0,)
    cx.close()
    command.downgrade(cfg, "0030")
    command.upgrade(cfg, "0031")
