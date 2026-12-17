"""Services utilisateur du portable (D274, D275) : application et
planificateur, plus aucun minuteur ni ancien chasseur.service."""

from pathlib import Path

from shared import config

SYSTEMD = Path(config.BASE_DIR) / "deploy" / "systemd"


def _unite(nom: str) -> dict[str, list[str]]:
    lignes = [l.strip() for l in (SYSTEMD / nom).read_text(encoding="utf-8").splitlines()]
    out: dict[str, list[str]] = {}
    for l in lignes:
        if l and not l.startswith("#") and "=" in l:
            cle, _, valeur = l.partition("=")
            out.setdefault(cle, []).append(valeur)
    return out


def test_seulement_les_deux_services():
    assert sorted(f.name for f in SYSTEMD.iterdir()) == ["chasseur-app.service", "chasseur-planificateur.service"]


def test_application_un_processus_sans_rechargement_sur_127():
    u = _unite("chasseur-app.service")
    (cmd,) = u["ExecStart"]
    assert "uvicorn main:app" in cmd and "--reload" not in cmd and "--workers" not in cmd
    assert "--host 127.0.0.1 --port 5002" in cmd and "--forwarded-allow-ips 127.0.0.1" in cmd
    assert u["Restart"] == ["on-failure"] and u["WantedBy"] == ["default.target"]
    assert u["MemoryMax"] == ["1G"] and u["WorkingDirectory"] == ["%h/Bureau/workspace/chasseur"]


def test_planificateur_demarre_aussi_avec_la_session():
    u = _unite("chasseur-planificateur.service")
    assert u["WantedBy"] == ["default.target"] and u["MemoryMax"] == ["2G"]
