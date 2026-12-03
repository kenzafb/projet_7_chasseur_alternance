"""Filtre « Moins de N min » et tri par temps de trajet (D263), offres et
Spontanées : logique de static/js/trajet.js exécutée par Node ; une ligne
sans durée connue reste visible par défaut ; branchement des pages.
Aucune note automatique : rien ne change côté serveur."""

import json
import shutil
import subprocess

import pytest

from shared import config

JS = config.STATIC_DIR / "js"
node = shutil.which("node")
avec_node = pytest.mark.skipif(node is None, reason="Node absent")


def executer(code: str):
    script = f"import * as T from {json.dumps((JS / 'trajet.js').as_uri())};\n{code}"
    r = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


LIGNES = [{"id": "a", "trajet": {"minutes": 52}}, {"id": "b"}, {"id": "c", "trajet": {"minutes": 18}},
          {"id": "d", "trajet": {"minutes": None, "texte": "pas de trajet en transports"}},
          {"id": "e", "trajet": {"minutes": 30}}]


@avec_node
def test_filtre_et_tri():
    r = executer(f"""
const L = {json.dumps(LIGNES)};
const ids = l => l.map(x => x.id);
console.log(JSON.stringify({{
  tous: ids(L.filter(x => T.dansLeTemps(x, "all"))),
  moins30: ids(L.filter(x => T.dansLeTemps(x, "30"))),
  moins30_connues: ids(L.filter(x => T.dansLeTemps(x, "30", false))),
  defaut: ids(L.filter(x => T.dansLeTemps(x, "30", undefined))),
  tri: ids([...L].sort(T.parTrajet)),
  minutes: L.map(T.minutesDe),
}}));""")
    assert r["tous"] == ["a", "b", "c", "d", "e"]
    assert r["moins30"] == ["b", "c", "d", "e"]                  # sans durée connue : visible par défaut
    assert r["defaut"] == r["moins30"]
    assert r["moins30_connues"] == ["c", "e"]
    assert r["tri"] == ["c", "e", "a", "b", "d"]                 # sans durée à la fin, ordre gardé
    assert r["minutes"] == [52, None, 18, None, 30]


@avec_node
@pytest.mark.parametrize("fichier", ["offres.js", "spontanees.js", "trajet.js"])
def test_syntaxe_des_modules(tmp_path, fichier):
    copie = tmp_path / (fichier[:-3] + ".mjs")
    copie.write_text((JS / fichier).read_text(encoding="utf-8"), encoding="utf-8")
    r = subprocess.run([node, "--check", str(copie)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr


def test_branchement_des_pages():
    offres = (JS / "offres.js").read_text(encoding="utf-8")
    sp = (JS / "spontanees.js").read_text(encoding="utf-8")
    for js in (offres, sp):
        assert 'import { dansLeTemps, parTrajet } from "./trajet.js";' in js
    assert "dansLeTemps(o, filtres.trajet, filtres.sansDuree)" in offres and 'tri === "trajet"' in offres
    assert "dansLeTemps(e, trajetMax, garderSansDuree)" in sp and 'triSp === "trajet"' in sp
    gabarits = config.BASE_DIR / "templates" / "partials"
    for nom, filtre, case in (("offres.html", 'data-foffre="trajet"', "data-foffre-sans-duree"),
                              ("spontanees.html", "data-sp-trajet", "data-sp-sans-duree")):
        html = (gabarits / nom).read_text(encoding="utf-8")
        assert filtre in html and f'<input type="checkbox" checked {case}' in html
        assert '<option value="trajet">Trajet le plus court</option>' in html
        assert '<option value="45">Moins de 45 min</option>' in html


def test_aucune_note_automatique():
    trajet = (JS / "trajet.js").read_text(encoding="utf-8")
    assert "score" not in trajet and "note" not in trajet.replace("Aucune note automatique", "")
