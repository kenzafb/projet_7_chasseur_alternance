"""Garde-fou de la suite (phase 15) : empreinte de data/ comparée avant et après ;
une suite qui modifie data/ ou DATA_DIR échoue avec un code de sortie non nul,
même si tous ses tests passent (D241, vérifié dans un processus à part, DATA_DIR
temporaire : rien n'est jamais écrit dans le vrai data/)."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.conftest import differences, dossiers_proteges, empreinte


def test_empreinte_voit_creation_modification_suppression(tmp_path):
    (tmp_path / "a.db").write_text("x")
    (tmp_path / "sous").mkdir()
    (tmp_path / "sous" / "b.json").write_text("{}")
    avant = empreinte(tmp_path)
    assert set(avant) == {"a.db", "sous/b.json"}
    time.sleep(0.01)
    (tmp_path / "a.db").write_text("xy")
    (tmp_path / "sous" / "b.json").unlink()
    (tmp_path / "c.gz").write_bytes(b"1")
    assert differences(avant, empreinte(tmp_path)) == ["créé : c.gz", "supprimé : sous/b.json", "modifié : a.db"]
    assert differences(avant, avant) == []


def test_le_vrai_data_est_surveille():
    assert (Path(__file__).resolve().parent.parent / "data").resolve() in dossiers_proteges()

RACINE = Path(__file__).resolve().parent.parent


def _suite(tmp_path, corps: str) -> subprocess.CompletedProcess:
    fichier = tmp_path / "test_interne.py"
    fichier.write_text(corps, encoding="utf-8")
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "tests.conftest",
                           "--rootdir", str(tmp_path), "-c", "/dev/null", str(fichier)],
                          cwd=RACINE, capture_output=True, text=True, timeout=300,
                          env={k: v for k, v in os.environ.items()
                               if k not in ("DATA_DIR", "DATABASE_URL", "CHASSEUR_ENV_FILE")})


@pytest.mark.parametrize("ecrit", [True, False])
def test_la_suite_echoue_si_data_change(tmp_path, ecrit):
    corps = ("from shared import config\n\n"
             "def test_passe():\n"
             "    assert str(config.DATA_DIR) != str(config.BASE_DIR / 'data')\n"
             + ("    d = __import__('pathlib').Path(__import__('os').environ['DATA_DIR'])\n"
                "    d.mkdir(parents=True, exist_ok=True)\n"
                "    (d / 'fuite.db').write_text('x')\n" if ecrit else ""))
    r = _suite(tmp_path, corps)
    assert "1 passed" in r.stdout, r.stdout + r.stderr
    if ecrit:
        assert r.returncode == 1 and "ÉCHEC : data/ modifié par les tests" in r.stdout and "fuite.db" in r.stdout
    else:
        assert r.returncode == 0 and "data/ modifié" not in r.stdout
