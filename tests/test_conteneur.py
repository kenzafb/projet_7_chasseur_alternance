"""
Conteneur (D272) : sauvegardes et rotation, démarrage (droits, migration
avec sauvegarde, uvicorn sans rechargement), planificateur (un tour par minute,
traitements longs l'un après l'autre, D274), restauration, fichiers
Docker (port sur 127.0.0.1, aucun secret dans l'image).
"""

import os
import sqlite3
import stat
import threading
from collections import deque
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from database.connexion import SessionLocal
from database.models import CompteEnvoi, User
from database.schema import config_alembic, migrer, revision_courante, revision_tete
from scripts import demarrer, restaurer_base
from shared import config, planificateur, sauvegardes
from shared.verrous import Verrou

RACINE = Path(__file__).resolve().parent.parent
PARIS = ZoneInfo("Europe/Paris")


def _base_sqlite(chemin: Path, valeur: str = "a") -> Path:
    con = sqlite3.connect(chemin)
    con.execute("CREATE TABLE t (v TEXT)")
    con.execute("INSERT INTO t VALUES (?)", (valeur,))
    con.commit()
    con.close()
    return chemin


def _valeur(chemin: Path) -> str:
    con = sqlite3.connect(chemin)
    try:
        return con.execute("SELECT v FROM t").fetchone()[0]
    finally:
        con.close()


@pytest.fixture
def base_a_part(monkeypatch, tmp_path):
    """Base SQLite du test, à la place de DATABASE_URL."""
    chemin = tmp_path / "chasseur_v2.db"
    monkeypatch.setattr(config, "DATABASE_URL", f"sqlite:///{chemin}")
    return chemin


# ─── Sauvegardes et rotation ──────────────────────────────────────────────────
def test_dossier_sauvegardes_par_defaut_puis_reglable(monkeypatch, tmp_path):
    assert config.dossier_sauvegardes() == config.DATA_DIR / "sauvegardes"
    monkeypatch.setenv("SAUVEGARDES_DIR", str(tmp_path / "ailleurs"))
    assert config.dossier_sauvegardes() == tmp_path / "ailleurs"


def test_sauvegarde_lisible_par_son_seul_proprietaire(base_a_part, monkeypatch, tmp_path):
    monkeypatch.setenv("SAUVEGARDES_DIR", str(tmp_path / "sauv"))
    _base_sqlite(base_a_part, "contenu")
    cible = sauvegardes.sauvegarder_base()
    assert cible.parent == tmp_path / "sauv"
    assert stat.S_IMODE(cible.stat().st_mode) == 0o600
    assert _valeur(cible) == "contenu"


def test_deux_sauvegardes_dans_la_meme_seconde_ne_s_ecrasent_pas(base_a_part, monkeypatch, tmp_path):
    monkeypatch.setenv("SAUVEGARDES_DIR", str(tmp_path / "sauv"))
    _base_sqlite(base_a_part)

    class Fige(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 14, 14, 0, 0)
    monkeypatch.setattr(sauvegardes, "datetime", Fige)
    a, b = sauvegardes.sauvegarder_base(), sauvegardes.sauvegarder_base()
    assert a != b and a.exists() and b.exists()


def _fichiers(dossier: Path, etiquette: str, n: int, debut: datetime) -> list[Path]:
    dossier.mkdir(parents=True, exist_ok=True)
    out = []
    for i in range(n):
        f = dossier / f"chasseur_v2_avant_{etiquette}_{debut + timedelta(hours=i):%Y%m%d-%H%M%S}.db"
        f.write_bytes(b"x")
        out.append(f)
    return out


def test_rotation_garde_les_14_dernieres_et_jamais_celles_d_avant_migration(tmp_path):
    dossier = tmp_path / "sauv"
    releves = _fichiers(dossier, "boite", 20, datetime(2026, 12, 1))
    migrations = _fichiers(dossier, "migration_0029", 2, datetime(2026, 11, 1))
    restauration = _fichiers(dossier, "restauration", 1, datetime(2026, 11, 2))
    autre = dossier / "copie_a_la_main.db"
    autre.write_bytes(b"x")
    supprimees = sauvegardes.tourner(dossier)
    assert sorted(supprimees) == sorted(releves[:6])
    restantes = set(dossier.iterdir())
    assert set(releves[6:]) <= restantes
    assert set(migrations + restauration) <= restantes
    assert autre in restantes


def test_rotation_apres_chaque_sauvegarde_du_dossier_par_defaut(base_a_part, monkeypatch, tmp_path):
    dossier = tmp_path / "sauv"
    monkeypatch.setenv("SAUVEGARDES_DIR", str(dossier))
    _base_sqlite(base_a_part)
    anciennes = _fichiers(dossier, "boite", config.SAUVEGARDES_GARDEES, datetime(2026, 1, 1))
    nouvelle = sauvegardes.sauvegarder_base()
    assert nouvelle.exists() and not anciennes[0].exists()
    assert len(list(dossier.glob("*.db"))) == config.SAUVEGARDES_GARDEES


def test_sauvegarde_dans_un_autre_dossier_sans_rotation(base_a_part, tmp_path):
    _base_sqlite(base_a_part)
    dossier = tmp_path / "manuel"
    anciennes = _fichiers(dossier, "boite", 20, datetime(2026, 1, 1))
    sauvegardes.sauvegarder_base(dossier)
    assert all(f.exists() for f in anciennes)


def test_protegee():
    assert sauvegardes.protegee("chasseur_v2_avant_migration_0029_20261214-010000.db")
    assert sauvegardes.protegee("chasseur_v2_avant_migration_aucune_20261214-010000-1.db")
    assert sauvegardes.protegee("chasseur_v2_avant_restauration_20261214-010000.db")
    assert not sauvegardes.protegee("chasseur_v2_avant_boite_20261214-010000.db")
    assert not sauvegardes.protegee("chasseur_v2_avant_migrations_20261214-010000.db")


# ─── Démarrage ────────────────────────────────────────────────────────────────
def test_preparer_dossier_droits_700(tmp_path):
    dossier = tmp_path / "donnees"
    dossier.mkdir(mode=0o755)
    demarrer.preparer_dossier(dossier)
    assert stat.S_IMODE(dossier.stat().st_mode) == 0o700


def test_preparer_dossier_refuse_un_dossier_d_un_autre(monkeypatch, tmp_path):
    monkeypatch.setattr(demarrer.os, "geteuid", lambda: os.getuid() + 1)
    with pytest.raises(demarrer.DossierInutilisable, match="HEBERGEMENT"):
        demarrer.preparer_dossier(tmp_path)


def test_migration_base_neuve_sans_sauvegarde(base_a_part, monkeypatch, tmp_path):
    monkeypatch.setenv("SAUVEGARDES_DIR", str(tmp_path / "sauv"))
    assert demarrer.migrer_avec_sauvegarde(journal=lambda _: None) is None
    assert revision_courante(config.DATABASE_URL) == revision_tete()
    assert not (tmp_path / "sauv").exists()


def test_base_sans_compte_signalee_au_demarrage(base_a_part, monkeypatch, tmp_path):
    """Restauration ratée : l'application démarre sur une base vide, mais le
    journal le dit en clair, à chaque démarrage tant qu'aucun compte n'existe."""
    monkeypatch.setenv("SAUVEGARDES_DIR", str(tmp_path / "sauv"))
    lignes = []
    demarrer.migrer_avec_sauvegarde(journal=lignes.append)
    assert "Base absente : création d'une base VIDE." in lignes
    assert demarrer.AVERTISSEMENT_BASE_VIDE in lignes
    lignes.clear()
    demarrer.migrer_avec_sauvegarde(journal=lignes.append)
    assert demarrer.AVERTISSEMENT_BASE_VIDE in lignes
    con = sqlite3.connect(base_a_part)
    con.execute("INSERT INTO users (email, mot_de_passe_hash, mot_de_passe_temporaire) VALUES ('a@b.fr', 'x', 0)")
    con.commit()
    con.close()
    lignes.clear()
    demarrer.migrer_avec_sauvegarde(journal=lignes.append)
    assert "Base : 1 compte(s)." in lignes and demarrer.AVERTISSEMENT_BASE_VIDE not in lignes


def test_migration_en_retard_sauvegarde_protegee_avant(base_a_part, monkeypatch, tmp_path):
    from alembic import command
    monkeypatch.setenv("SAUVEGARDES_DIR", str(tmp_path / "sauv"))
    command.upgrade(config_alembic(config.DATABASE_URL), "0029")
    sauvegarde = demarrer.migrer_avec_sauvegarde(journal=lambda _: None)
    assert sauvegarde is not None and "_avant_migration_0029_" in sauvegarde.name
    assert sauvegardes.protegee(sauvegarde.name)
    assert revision_courante(f"sqlite:///{sauvegarde}") == "0029"
    assert revision_courante(config.DATABASE_URL) == revision_tete()
    # Déjà à jour : ni migration ni sauvegarde
    assert demarrer.migrer_avec_sauvegarde(journal=lambda _: None) is None
    assert len(list((tmp_path / "sauv").glob("*.db"))) == 1


def test_main_app_migre_puis_uvicorn_un_processus_sans_rechargement(base_a_part, monkeypatch, tmp_path):
    monkeypatch.setenv("SAUVEGARDES_DIR", str(tmp_path / "sauv"))
    lance = []
    monkeypatch.setattr(demarrer.os, "chdir", lambda _: None)
    monkeypatch.setattr(demarrer.os, "umask", lambda m: lance.append(("umask", m)))
    assert demarrer.main(["app"], executer=lambda prog, cmd: lance.append(cmd)) == 0
    assert ("umask", 0o077) in lance
    cmd = lance[-1]
    assert cmd[1:4] == ["-m", "uvicorn", "main:app"]
    assert "--reload" not in cmd and cmd[cmd.index("--workers") + 1] == "1"
    assert revision_courante(config.DATABASE_URL) == revision_tete()
    for dossier in (config.DATA_DIR, tmp_path / "sauv"):
        assert stat.S_IMODE(dossier.stat().st_mode) == 0o700


def test_main_planificateur_ne_migre_jamais(base_a_part, monkeypatch, tmp_path):
    monkeypatch.setenv("SAUVEGARDES_DIR", str(tmp_path / "sauv"))
    monkeypatch.setattr(demarrer.os, "chdir", lambda _: None)
    monkeypatch.setattr(demarrer.os, "umask", lambda m: None)
    monkeypatch.setattr(demarrer, "migrer_avec_sauvegarde", lambda: pytest.fail("migration lancée"))
    lance = []
    assert demarrer.main(["planificateur"], executer=lambda prog, cmd: lance.append(cmd)) == 0
    assert lance[-1][-1].endswith("scripts/planificateur.py")
    assert not base_a_part.exists()


def test_main_role_inconnu(capsys):
    assert demarrer.main(["autre"], executer=lambda *a: pytest.fail("lancé")) == 1


def test_main_dossier_inutilisable(monkeypatch, capsys):
    monkeypatch.setattr(demarrer.os, "umask", lambda m: None)
    monkeypatch.setattr(demarrer.os, "geteuid", lambda: os.getuid() + 1)
    assert demarrer.main(["app"], executer=lambda *a: pytest.fail("lancé")) == 1
    assert "HEBERGEMENT" in capsys.readouterr().err


# ─── Planificateur (D274) : un tour par minute ────────────────────────────────
def test_anciennes_variables_refusees(monkeypatch, capsys):
    from scripts import planificateur as script
    assert planificateur.variables_refusees() == []
    monkeypatch.setenv("PLANIFICATEUR_CAMPAGNE", "")
    assert planificateur.variables_refusees() == []
    monkeypatch.setenv("PLANIFICATEUR_CAMPAGNE_MODES", "stage,job")
    assert planificateur.variables_refusees() == ["PLANIFICATEUR_CAMPAGNE_MODES"]
    assert script.main() == 1
    assert "Paramètres" in capsys.readouterr().err


def test_programmation_coupee_par_l_essai(monkeypatch):
    assert planificateur.programmation_active()
    monkeypatch.setenv("PROGRAMMATION_ACTIVE", "non")
    assert not planificateur.programmation_active()


def test_prochaine_heure_pleine_et_minute():
    m = datetime(2026, 12, 14, 13, 59, 59, tzinfo=UTC)
    assert planificateur.prochaine_heure_pleine(m) == datetime(2026, 12, 14, 14, tzinfo=UTC)
    assert planificateur.prochaine_heure_pleine(datetime(2026, 12, 14, 14, tzinfo=UTC)) == \
        datetime(2026, 12, 14, 15, tzinfo=UTC)
    assert planificateur.prochaine_minute(m) == datetime(2026, 12, 14, 14, tzinfo=UTC)


def _compte(email: str, avec_envoi: bool) -> int:
    db = SessionLocal()
    try:
        u = User(email=email, mot_de_passe_hash="x")
        db.add(u)
        db.flush()
        if avec_envoi:
            db.add(CompteEnvoi(user_id=u.id, adresse=email, preset="gmail", serveur="smtp.gmail.com", port=465,
                               chiffrement="ssl", identifiant=email, mot_de_passe_chiffre="x"))
        db.commit()
        return u.id
    finally:
        db.close()


def test_comptes_configures_seulement_ceux_qui_ont_un_compte_d_envoi():
    a = _compte("a@test.fr", True)
    _compte("b@test.fr", False)
    c = _compte("c@test.fr", True)
    assert planificateur.comptes_configures() == [a, c]


class Processus:
    """Faux processus : `tours` sondages « en cours », puis `code`."""

    def __init__(self, code=0, tours=0):
        self.code, self.reste, self.signaux = code, tours, []

    def poll(self):
        if "kill" in self.signaux:
            return -9
        if self.reste > 0:
            self.reste -= 1
            return None
        return self.code

    def terminate(self):
        self.signaux.append("term")

    def kill(self):
        self.signaux.append("kill")

    def wait(self, timeout=None):
        return self.poll()


class Lanceur:
    """Faux lancement : note les commandes ; jamais deux traitements à la fois."""

    def __init__(self, codes=None, tours=0):
        self.cmds, self.codes, self.tours, self.actif = [], dict(codes or {}), tours, None

    def __call__(self, cmd):
        assert self.actif is None or self.actif.poll() is not None, "deux traitements en parallèle"
        self.cmds.append(cmd)
        uid = int(cmd[cmd.index("--utilisateur") + 1])
        code = self.codes.get(uid, 0)
        if isinstance(code, Exception):
            raise code
        self.actif = Processus(code, self.tours)
        return self.actif

    def noms(self):
        return [(c[1].rsplit("/", 1)[-1], int(c[c.index("--utilisateur") + 1])) for c in self.cmds]


class FausseProgrammation:
    def __init__(self, recherches=None):
        self.recherches = list(recherches or [])
        self.ouvertes, self.apres, self.avances = [], [], []

    def recherches_dues(self, maintenant):
        ouvertes = {r.user_id for r in self.ouvertes}
        return [r for r in self.recherches if r.user_id not in ouvertes and maintenant < r.fin]

    def ouvrir_recherche(self, rech, maintenant):
        self.ouvertes.append(rech)

    def apres_recherche(self, user_id, maintenant):
        self.apres.append(user_id)

    def avancer(self, maintenant, occupes):
        self.avances.append(set(occupes))

    def lignes_du_matin(self, user_id, maintenant):
        return [("liste_prete", f"liste {user_id}", "/")]


class Horloge:
    """Horloge simulée : attendre(s) la fait avancer."""

    def __init__(self, debut):
        self.t = debut

    def __call__(self):
        return self.t

    def attendre(self, secondes):
        self.t += timedelta(seconds=secondes)
        return False


def _planif(lanceur, comptes=(1, 2, 3), debut=datetime(2026, 12, 18, 9, 59, tzinfo=UTC), recherches=(), **k):
    journal, evenements, h = [], [], Horloge(debut)
    prog = FausseProgrammation(recherches)
    k.setdefault("matin", lambda uid, quand, lignes: evenements.append(("matin", uid, quand, tuple(lignes))))
    k.setdefault("rappel", lambda uid: None)
    p = planificateur.Planificateur(demarrer=lanceur, comptes=lambda: list(comptes), base_prete=lambda: True,
                                    journal=journal.append, horloge=h, attendre=h.attendre, programmation=prog,
                                    evenements=lambda uid, _j: evenements.append(uid), **k)
    return p, journal, h, prog, evenements


def test_releve_de_chaque_compte_l_un_apres_l_autre_une_erreur_n_arrete_pas_les_autres():
    lanceur = Lanceur({1: 1, 2: OSError("plus de mémoire"), 3: 0, 4: 3})
    p, journal, h, _, evenements = _planif(lanceur, comptes=(1, 2, 3, 4))
    p.boucle(tours=6)                         # 10:59 UTC -> 10:00 : relevés, un par minute
    assert lanceur.noms() == [("boite.py", 1), ("boite.py", 2), ("boite.py", 3), ("boite.py", 4)]
    cmd = lanceur.cmds[0]
    assert "--appliquer" in cmd and p.file == deque() and p.en_cours is None
    assert any("compte 1 : échec (code 1)" in x for x in journal)
    assert any("compte 2 : non lancé" in x for x in journal)
    assert any("compte 4 : déjà en cours ailleurs" in x for x in journal)
    assert [e for e in evenements if not isinstance(e, tuple)] == [1, 2, 3, 4]   # après chaque relevé
    assert [e[1] for e in evenements if isinstance(e, tuple)] == [1, 2, 3, 4]    # matin : une fois par compte


def test_prochain_releve_quart_d_heure_le_jour_heure_pleine_la_nuit():
    """D277 : tous les quarts d'heure de 7:00 à 22:00 (Paris), toutes les heures sinon."""
    def p(h, m):
        return datetime(2026, 12, 18, h, m, tzinfo=PARIS)
    r = planificateur.prochain_releve
    assert r(p(9, 1)) == p(9, 15) and r(p(9, 15)) == p(9, 30) and r(p(21, 46)) == p(22, 0)
    assert r(p(22, 0)) == p(23, 0) and r(p(3, 10)) == p(4, 0) and r(p(6, 0)) == p(7, 0)
    assert r(p(6, 50)) == p(7, 0) and r(p(7, 0)) == p(7, 15)


def test_pas_de_releve_pendant_la_recherche_de_la_nuit():
    """D277 : la campagne fait le seul relevé de la nuit ; le planificateur n'en ajoute pas."""
    from shared.programmation import Recherche
    minuit = datetime(2026, 12, 18, 0, 0, tzinfo=PARIS)
    lanceur = Lanceur(tours=10_000)
    p, journal, h, prog, _ = _planif(lanceur, comptes=(1, 2), debut=minuit.astimezone(UTC),
                                     recherches=[Recherche(1, [("stage", 30)], minuit + timedelta(hours=7))])
    p.boucle(tours=3 * 60)
    assert lanceur.noms() == [("campagne.py", 1)]
    assert [t.user_id for t in p.file] == [2]             # l'autre compte attend son relevé, pas le compte 1


def test_releve_toutes_les_heures_pas_de_doublon_ni_de_rattrapage(monkeypatch):
    monkeypatch.setattr(planificateur, "DELAI_RELEVE_S", 4 * 3600)
    lanceur = Lanceur(tours=150)               # un relevé de deux heures et demie
    p, journal, h, _, _ = _planif(lanceur, comptes=(1,))
    p.boucle(tours=200)
    assert lanceur.noms() == [("boite.py", 1), ("boite.py", 1)]   # celui en file n'est pas doublé
    assert sum(1 for t in p.file if t.quoi == "releve") <= 1


def test_rien_tant_que_la_base_n_est_pas_migree():
    lanceur = Lanceur()
    p, journal, h, prog, _ = _planif(lanceur)
    p.base_prete = lambda: False
    p.boucle(tours=5)
    assert lanceur.cmds == [] and prog.avances == []
    assert sum("migration" in x for x in journal) == 1


def test_recherche_de_la_nuit_avant_les_releves_et_nuit_partagee():
    from shared.programmation import Recherche
    minuit = datetime(2026, 12, 18, 0, 0, tzinfo=PARIS)
    fin = datetime(2026, 12, 18, 7, 58, tzinfo=PARIS)
    lanceur = Lanceur(tours=3)
    p, journal, h, prog, evenements = _planif(
        lanceur, comptes=(1, 2), debut=minuit.astimezone(UTC),
        recherches=[Recherche(1, [("stage", 30), ("job", 20)], fin), Recherche(2, [("stage", 10)], fin)])
    p.boucle(tours=12)
    assert lanceur.noms()[:2] == [("campagne.py", 1), ("campagne.py", 2)]
    cmd = lanceur.cmds[0]
    assert cmd[cmd.index("--modes") + 1] == "stage,job" and cmd[cmd.index("--cibles") + 1] == "stage=30,job=20"
    assert "--preparation" in cmd
    assert cmd[cmd.index("--fin-recherche") + 1] == "03:59"      # la moitié de la nuit : un autre compte attend
    assert lanceur.cmds[1][lanceur.cmds[1].index("--fin-recherche") + 1] == "07:58"
    assert prog.apres == [1, 2] and not [e for e in evenements if not isinstance(e, tuple)]   # heures calmes
    assert prog.avances[0] == {1, 2} and {2} in prog.avances   # recherche en file ou en cours : pas d'envoi


def test_recherche_trop_tardive_passee():
    from shared.programmation import Recherche
    lanceur = Lanceur(tours=10)
    debut = datetime(2026, 12, 18, 6, 50, tzinfo=UTC)        # relevé de 10 min juste avant
    p, journal, h, prog, _ = _planif(lanceur, comptes=(1,), debut=debut,
                                     recherches=[Recherche(1, [("stage", 30)], debut + timedelta(minutes=12))])
    p.boucle(tours=3)
    assert lanceur.noms() == [("campagne.py", 1)]
    p2, journal2, _, _, _ = _planif(Lanceur(), comptes=(1,), debut=debut)
    p2.file.append(planificateur.Traitement("recherche", 1, [], recherche=Recherche(1, [("stage", 30)], debut)))
    p2.boucle(tours=1)
    assert any("plus le temps" in x for x in journal2)


def test_delai_depasse_terme_puis_kill(monkeypatch):
    lanceur = Lanceur(tours=10_000)
    monkeypatch.setattr(planificateur, "DELAI_RELEVE_S", 120)
    p, journal, h, _, _ = _planif(lanceur, comptes=(1,))
    p.boucle(tours=8)
    assert lanceur.actif.signaux[:2] == ["term", "kill"]
    assert any("délai de 2 min dépassé" in x for x in journal)


def test_programmation_coupee_releves_seulement(monkeypatch):
    from shared.programmation import Recherche
    monkeypatch.setenv("PROGRAMMATION_ACTIVE", "non")
    lanceur = Lanceur()
    p, journal, h, prog, _ = _planif(lanceur, comptes=(1,), recherches=[
        Recherche(1, [("stage", 30)], datetime(2026, 12, 19, tzinfo=UTC))])
    p.boucle(tours=3)
    assert lanceur.noms() == [("boite.py", 1)] and prog.avances == [] and prog.ouvertes == []
    assert "coupé" in journal[0]


def test_arret_pendant_l_attente():
    p = planificateur.Planificateur(demarrer=Lanceur(), comptes=lambda: [], base_prete=lambda: True,
                                    journal=(journal := []).append, programmation=FausseProgrammation())
    minuteur = threading.Timer(0.1, p.arreter)
    minuteur.start()
    p.boucle()
    assert p.arrete and journal[-1] == "arrêté."


def test_vrai_processus():
    import sys
    import time as _time
    proc = planificateur.Planificateur._demarrer_processus([sys.executable, "-c", "raise SystemExit(3)"])
    fin = _time.monotonic() + 20
    while proc.poll() is None and _time.monotonic() < fin:
        _time.sleep(0.05)
    assert proc.poll() == 3


# ─── Restauration ─────────────────────────────────────────────────────────────
def test_restauration_lecture_seule_puis_appliquee(base_a_part, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("SAUVEGARDES_DIR", str(tmp_path / "sauv"))
    _base_sqlite(base_a_part, "actuelle")
    ancienne = _base_sqlite(tmp_path / "ancienne.db", "ancienne")
    assert restaurer_base.main([str(ancienne)]) == 0
    assert _valeur(base_a_part) == "actuelle"
    assert restaurer_base.main([str(ancienne), "--appliquer"]) == 0
    assert _valeur(base_a_part) == "ancienne"
    (avant,) = (tmp_path / "sauv").glob("*.db")
    assert sauvegardes.protegee(avant.name) and _valeur(avant) == "actuelle"


def test_restauration_refusee(base_a_part, tmp_path, capsys):
    _base_sqlite(base_a_part, "actuelle")
    faux = tmp_path / "faux.db"
    faux.write_bytes(b"pas une base" * 100)
    assert restaurer_base.main([str(faux), "--appliquer"]) == 1
    assert restaurer_base.main([str(tmp_path / "absent.db"), "--appliquer"]) == 1
    assert restaurer_base.main([str(base_a_part), "--appliquer"]) == 1
    ancienne = _base_sqlite(tmp_path / "ancienne.db", "ancienne")
    verrou = Verrou("boite_1")
    assert verrou.prendre()
    try:
        assert restaurer_base.main([str(ancienne), "--appliquer"]) == 1
    finally:
        verrou.liberer()
    assert _valeur(base_a_part) == "actuelle"
    assert "Traitement en cours" in capsys.readouterr().err


def _copie_wal(source: Path, copie: Path) -> Path:
    """Copie par l'API de sauvegarde d'une base en WAL : la copie garde le
    mode WAL dans son en-tête (cas de l'essai du 14/12/2026)."""
    con = sqlite3.connect(source)
    con.execute("PRAGMA journal_mode=WAL")
    con.close()
    s, d = sqlite3.connect(source), sqlite3.connect(copie)
    s.backup(d)
    d.close()
    s.close()
    assert copie.read_bytes()[18:20] == b"\x02\x02"
    return copie


def test_restauration_d_une_base_wal_sur_un_montage_en_lecture_seule(base_a_part, monkeypatch, tmp_path, capsys):
    """Montage :ro : SQLite ne peut créer ni -shm ni -wal à côté de la copie."""
    monkeypatch.setenv("SAUVEGARDES_DIR", str(tmp_path / "sauv"))
    import_ = tmp_path / "import"
    import_.mkdir()
    copie = _copie_wal(_base_sqlite(tmp_path / "portable.db", "portable"), import_ / "chasseur_v2.db")
    copie.chmod(0o400)
    import_.chmod(0o500)
    try:
        con = sqlite3.connect(copie.as_uri() + "?mode=ro", uri=True)
        with pytest.raises(sqlite3.OperationalError):
            con.execute("SELECT v FROM t").fetchone()
        con.close()
        assert restaurer_base.main([str(copie), "--appliquer"]) == 0
    finally:
        import_.chmod(0o700)
    assert _valeur(base_a_part) == "portable"
    assert sorted(p.name for p in import_.iterdir()) == ["chasseur_v2.db"]
    assert base_a_part.stat().st_mode & 0o777 == 0o600
    assert "Base remplacée" in capsys.readouterr().out


def test_restauration_refusee_si_un_journal_wal_non_vide_est_a_cote(base_a_part, tmp_path, capsys):
    """Le mode immuable ignorerait le -wal : des écritures récentes manqueraient."""
    source = tmp_path / "vivante.db"
    con = sqlite3.connect(source)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_autocheckpoint=0")
    con.execute("CREATE TABLE t (v TEXT)")
    con.execute("INSERT INTO t VALUES ('recente')")
    con.commit()
    try:
        assert restaurer_base.main([str(source), "--appliquer"]) == 1
    finally:
        con.close()
    assert "non vidé" in capsys.readouterr().err
    assert not base_a_part.exists()


def test_restauration_dit_le_nombre_de_comptes(base_a_part, tmp_path, capsys):
    migrer(f"sqlite:///{tmp_path / 'deux.db'}")
    con = sqlite3.connect(tmp_path / "deux.db")
    con.executemany("INSERT INTO users (email, mot_de_passe_hash, mot_de_passe_temporaire) VALUES (?, 'x', 0)",
                    [("a@b.fr",), ("c@d.fr",)])
    con.commit()
    con.close()
    assert restaurer_base.main([str(tmp_path / "deux.db")]) == 0
    assert "2 compte(s)" in capsys.readouterr().out


def test_restauration_d_une_sauvegarde_migree(base_a_part, tmp_path):
    migrer(f"sqlite:///{tmp_path / 'migree.db'}")
    assert restaurer_base.verifier(tmp_path / "migree.db") == revision_tete()


# ─── Fichiers Docker ──────────────────────────────────────────────────────────
def test_compose_heure_de_paris_pour_les_trois_services():
    texte = (RACINE / "compose.yaml").read_text()
    assert texte.count("TZ: Europe/Paris") == 1          # ancre commune à app et planificateur
    assert "TZ: CET-1CEST,M3.5.0,M10.5.0/3" in texte     # ollama, sans tzdata
    assert "tzdata" in (RACINE / "Dockerfile").read_text()


def test_compose_port_sur_127_0_0_1_et_volumes_separes():
    texte = (RACINE / "compose.yaml").read_text()
    assert '"127.0.0.1:${CHASSEUR_PORT:-5002}:5002"' in texte
    assert "0.0.0.0:" not in texte
    assert "- donnees:/donnees" in texte and "- sauvegardes:/sauvegardes" in texte
    assert "IA_BASE_URL: http://ollama:11434" in texte
    assert "--reload" not in texte and "replicas" not in texte


def test_image_sans_secret_ni_donnees_et_non_root():
    ignore = (RACINE / ".dockerignore").read_text().splitlines()
    for motif in (".env", "data/", "venv/", ".git/", "*.db"):
        assert motif in ignore
    dockerfile = (RACINE / "Dockerfile").read_text()
    assert "USER chasseur" in dockerfile
    assert "install -d -o chasseur -g chasseur -m 700 /donnees /sauvegardes" in dockerfile
    for paquet in ("libpango-1.0-0", "poppler-utils", "fonts-crosextra-carlito"):
        assert paquet in dockerfile


def test_veille_du_pc_notee_au_journal():
    """D278 : le 18/12, PC en veille de 16:02 à 20:24 sans une ligne au journal."""
    p, journal, h, _, _ = _planif(Lanceur(), comptes=(), debut=datetime(2026, 12, 18, 15, 2, tzinfo=UTC))
    p.tour()
    h.t = datetime(2026, 12, 18, 19, 24, tzinfo=UTC)
    p.tour()
    assert any("aucun tour de 16:02 à 20:24 (PC en veille ou arrêté)" in x for x in journal)
    h.t += timedelta(minutes=1)
    p.tour()
    assert sum("aucun tour" in x for x in journal) == 1


def test_matin_une_fois_apres_les_heures_calmes():
    """D278 : rien de 22 h à 7 h ; au premier tour après 7 h, une notification regroupée par compte."""
    debut = datetime(2026, 12, 18, 6, 57, tzinfo=PARIS).astimezone(UTC)
    p, journal, h, prog, evenements = _planif(Lanceur(), comptes=(1,), debut=debut)
    p.boucle(tours=6)                                       # 6:57 → 7:02
    matins = [e for e in evenements if isinstance(e, tuple)]
    assert len(matins) == 1 and matins[0][2] == datetime(2026, 12, 18, 7, 0, tzinfo=PARIS)
    assert matins[0][3] == (("liste_prete", "liste 1", "/"),)
