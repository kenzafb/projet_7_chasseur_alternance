"""Aucune page ne dépasse la largeur du téléphone, à 375 et 430 px (D286).

Chrome sans tête, piloté par tests/outils/largeur.mjs (Node 22, sans
dépendance) contre l'application servie par uvicorn sur un port libre, avec
un compte de test et des contenus longs. Un élément qui défile dans sa propre
boîte (barre d'onglets, tableau) ne compte pas : seule la page ne doit pas
défiler de côté. Ignoré si Chrome ou Node manque."""
import json
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

CHROME = next((c for c in ("google-chrome", "chromium", "chromium-browser") if shutil.which(c)), None)
NODE = shutil.which("node")
PAGES = ["accueil", "offres", "candidatures", "spontanees", "profil", "parametres"]

pytestmark = pytest.mark.skipif(not (CHROME and NODE), reason="Chrome ou Node absent")


def _port_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def serveur():
    import uvicorn
    import main
    port = _port_libre()
    srv = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
    fil = threading.Thread(target=srv.run, daemon=True)
    fil.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    fil.join(timeout=5)


def _contenus_longs(uid):
    """Des noms, titres et adresses longs : ce qui fait dépasser une page."""
    from database.candidatures_db import ajouter_candidature
    from database.entreprises_db import ajouter_entreprises
    long = "Développeuse ou développeur full stack JavaScript TypeScript React Node.js et PostgreSQL"
    for i in range(3):
        ajouter_candidature(uid, {"id": f"L{i}", "titre": f"{long} {i}", "entreprise": "Entreprise au nom vraiment très long " * 2,
                                  "score": 8, "verdict": "bon", "statut": "nouveau",
                                  "lieu": "Saint-Quentin-en-Yvelines (Montigny-le-Bretonneux)"}, mode="stage")
    ajouter_entreprises(uid, [{"siret": f"5550000000{i:04d}", "nom": "SOCIETE ANONYME DES ETABLISSEMENTS " * 3,
                               "ville": "Boulogne-Billancourt", "emails_trouves": ["recrutement.stages.informatique@" + "a" * 40 + ".fr"]}
                              for i in range(3)], mode="stage")


def test_aucune_page_ne_depasse_375_et_430(serveur, utilisateur):
    client, uid = utilisateur("largeur@test.fr", prenom="Maximilienne-Alexandrine")
    _contenus_longs(uid)
    cookie = next(c for c in client.cookies.jar)
    cfg = {"chrome": shutil.which(CHROME), "base": serveur, "cookie": {"name": cookie.name, "value": cookie.value},
           "pages": PAGES, "largeurs": [375, 430]}
    script = Path(__file__).resolve().parent / "outils" / "largeur.mjs"
    r = subprocess.run([NODE, str(script), json.dumps(cfg)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    mesures = json.loads(r.stdout)
    assert len(mesures) == len(PAGES) * 2
    trop_larges = [m for m in mesures if m["scroll"] > m["client"] + 1 or m["depassent"]]
    assert not trop_larges, "\n".join(f"{m['page']} à {m['largeur']} px : page {m['scroll']} px, "
                                      f"dépassent {', '.join(m['depassent']) or 'rien'}" for m in trop_larges)
