"""Script de changement de mot de passe (securite) et règles d'un nouveau
mot de passe : 12 caractères, liste figée de mots de passe courants."""

import sqlite3
import sys

import pytest

from auth import securite
from auth.securite import verifier_mot_de_passe, verifier_nouveau_mot_de_passe
from database.connexion import SessionLocal
from database.models import User
from scripts import changer_mot_de_passe as script

NOUVEAU = "cheval pile agrafe batterie"


def _lancer(email, saisies, dossier):
    reste, sorties = list(saisies), []
    code = script.main([email, "--dossier-sauvegarde", str(dossier)],
                       saisir=lambda _: reste.pop(0), afficher=sorties.append)
    return code, sorties


def _user(email):
    db = SessionLocal()
    try:
        return db.query(User).filter_by(email=email).one()
    finally:
        db.close()


# ─── Règles ───────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("refuse", [
    "onze-caract", "password1234", "Azertyuiop2026!", "1234Motdepasse", "motdepasse123",
    "123456789012", "aaaaaaaaaaaaaa", "abababababab", "!!Bonjour2026!!", "qwertyuiop12",
])
def test_mots_de_passe_refuses(refuse):
    assert verifier_nouveau_mot_de_passe(refuse)


@pytest.mark.parametrize("accepte", [NOUVEAU, "Lumiere-Ocre-Tabouret", "x7#Kp2!vQ9zL"])
def test_mots_de_passe_acceptes(accepte):
    assert verifier_nouveau_mot_de_passe(accepte) is None


def test_liste_figee_dans_le_depot_sans_reseau():
    courants = securite.mots_de_passe_courants()
    assert len(courants) > 10_000
    assert {"password", "azerty", "motdepasse", "soleil"} <= courants
    assert all(m == m.lower() and not m.startswith("#") for m in courants)


# ─── Script ───────────────────────────────────────────────────────────────────
def test_script_change_le_mot_de_passe_apres_sauvegarde(utilisateur, tmp_path):
    utilisateur("ada@test.fr")
    code, sorties = _lancer("ADA@test.fr ", [NOUVEAU, NOUVEAU], tmp_path / "sauv")
    assert code == 0
    (sauvegarde,) = (tmp_path / "sauv").glob("*_avant_mot_de_passe_*.db")
    assert sauvegarde.stat().st_mode & 0o777 == 0o600
    # La sauvegarde a l'ancien hash, la base le nouveau
    con = sqlite3.connect(sauvegarde)
    ancien = con.execute("SELECT mot_de_passe_hash FROM users WHERE email='ada@test.fr'").fetchone()[0]
    con.close()
    user = _user("ada@test.fr")
    assert ancien != user.mot_de_passe_hash
    assert verifier_mot_de_passe(NOUVEAU, user.mot_de_passe_hash)
    assert NOUVEAU not in user.mot_de_passe_hash
    assert user.mot_de_passe_temporaire is False
    assert not any(NOUVEAU in s for s in sorties)
    assert any("relancer l'application" in s for s in sorties)


def test_connexion_avec_le_nouveau_et_anciennes_sessions_fermees(utilisateur, tmp_path):
    client, _ = utilisateur("ada@test.fr")
    assert client.get("/api/compte").status_code == 200
    assert _lancer("ada@test.fr", [NOUVEAU, NOUVEAU], tmp_path)[0] == 0
    assert client.get("/api/compte").status_code == 401
    client.cookies.clear()
    r = client.post("/login", data={"email": "ada@test.fr", "mot_de_passe": NOUVEAU}, follow_redirects=False)
    assert r.status_code == 303


def test_script_refus_sans_rien_ecrire(utilisateur, tmp_path):
    utilisateur("ada@test.fr")
    avant = _user("ada@test.fr").mot_de_passe_hash
    assert _lancer("inconnu@test.fr", [], tmp_path)[0] == 1
    # Trois essais ratés : trop court, courant, deux saisies différentes
    code, sorties = _lancer("ada@test.fr", ["court", "password1234", NOUVEAU, NOUVEAU + "x"], tmp_path)
    assert code == 1 and "Abandon" in sorties[-1]
    assert any("trop court" in s for s in sorties) and any("courant" in s for s in sorties)
    assert any("diffèrent" in s for s in sorties)
    assert _user("ada@test.fr").mot_de_passe_hash == avant
    assert not tmp_path.exists() or not list(tmp_path.glob("*.db"))


def test_script_refuse_une_base_absente_sans_la_creer(monkeypatch, tmp_path):
    from shared import config
    absente = tmp_path / "data" / "chasseur_v2.db"
    monkeypatch.setattr(config, "DATABASE_URL", f"sqlite:///{absente}")
    sorties = []
    assert script.main(["ada@test.fr", "--dossier-sauvegarde", str(tmp_path / "sauv")],
                       saisir=lambda _: pytest.fail("saisie"), afficher=sorties.append) == 1
    assert "Base introuvable" in sorties[0] and not absente.exists()


def test_script_ctrl_c_n_ecrit_rien(utilisateur, tmp_path):
    utilisateur("ada@test.fr")
    avant = _user("ada@test.fr").mot_de_passe_hash

    def interrompre(_):
        raise KeyboardInterrupt
    assert script.main(["ada@test.fr", "--dossier-sauvegarde", str(tmp_path)], saisir=interrompre,
                       afficher=lambda _: None) == 1
    assert _user("ada@test.fr").mot_de_passe_hash == avant


def test_mot_de_passe_jamais_en_argument():
    with pytest.raises(SystemExit):
        script.main(["ada@test.fr", NOUVEAU], saisir=lambda _: pytest.fail("saisie"), afficher=lambda _: None)
    assert "getpass" in sys.modules
