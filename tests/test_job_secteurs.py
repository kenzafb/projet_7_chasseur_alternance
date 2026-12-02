"""Bugs de la campagne du 02/12 (D227) : grand domaine sans cœurs
informatique, sites Wikidata en .fr d'abord, mots écartés dans toutes les
langues courantes, adresses nominatives à valider à la main, échappements
JSON des pages."""

import json

import pytest

import shared.validation_emails as ve
import spontanees.site_officiel as S
import spontanees.wikidata as W
from shared.naf import secteurs_sirene, sirene_pour_profil
from spontanees.recherche_emails import extraire_emails_html
from tests.faux_web import FauxWeb, brancher, site


# ─── 1. Mode job : secteurs choisis seulement ─────────────────────────────────
def test_profil_job_du_02_12_ne_cherche_que_ses_secteurs():
    profil = {"recherche": {"domaines": ["D", "H", "K", "M", "N"], "departements": ["75"],
                            "secteurs": ["47", "52", "53", "78", "80", "81", "82", "91", "93"]}}
    for nomenclature in ("NAFRev2", "NAF2025"):
        c = secteurs_sirene(profil["recherche"]["domaines"], profil["recherche"]["secteurs"], nomenclature)
        assert c["coeurs"] == [] and c["transverses"] == []
        assert c["sans_correspondance"] == ["D", "H", "K", "M", "N"] and c["secteurs"]
    assert not sirene_pour_profil(profil)["rien_a_chercher"]


def test_grand_domaine_seul_sans_secteur_ne_cherche_rien():
    p = sirene_pour_profil({"recherche": {"domaines": ["M"]}})
    assert p["rien_a_chercher"] and "secteurs d'entreprise" in p["avertissement"]


def test_domaine_informatique_choisi_garde_ses_coeurs():
    c = secteurs_sirene(["M18"], [], "NAFRev2")
    assert "62.01Z" in c["coeurs"] and c["transverses"]
    # M18 choisi avec un grand domaine : cœurs de M18 seulement, secteurs pour le reste
    c = secteurs_sirene(["M18", "N"], ["52"], "NAFRev2")
    assert "62.01Z" in c["coeurs"] and c["secteurs"][0].startswith("52.")


# ─── 3. Wikidata : le site en .fr d'abord ─────────────────────────────────────
def test_sites_wikidata_en_fr_d_abord(monkeypatch):
    monkeypatch.setattr(W, "_cache", {"794598813": ["https://www.doctolib.de/", "https://www.doctolib.fr/",
                                                    "https://www.doctolib.it/"]})
    assert W.sites_wikidata({"siren": "794598813"}) == ["https://www.doctolib.fr/", "https://www.doctolib.de/",
                                                        "https://www.doctolib.it/"]


def test_doctolib_fr_retenu_plutot_que_de(monkeypatch):
    pages = {**site(nom="Doctolib", siren="000000000", racine="https://www.doctolib.de", emails=("kontakt@doctolib.de",)),
             **site(nom="Doctolib", siren="000000000", racine="https://www.doctolib.fr", emails=("contact@doctolib.fr",))}
    web = brancher(monkeypatch, FauxWeb(pages))
    monkeypatch.setattr(W, "_cache", {"794598813": ["https://www.doctolib.de/", "https://www.doctolib.fr/"]})
    v, _ = S.identifier({"nom": "DOCTOLIB", "siren": "794598813"}, {}, None, sites_export={})
    assert (v.domaine, v.preuve) == ("doctolib.fr", "wikidata")
    assert not web.demandes_de("https://www.doctolib.de")


# ─── 4. Adresses qui ne servent pas à candidater ──────────────────────────────
@pytest.mark.parametrize("email", [
    "datenschutz@doctolib.de", "datenschutzbeauftragter@acme.de", "contact-rgpd@acme.fr", "fr.privacy@acme.fr",
    "privacidad@acme.es", "privacidade@acme.pt", "dpo.france@acme.fr", "gdpr@acme.com", "dsgvo@acme.de",
    "data.protection@acme.com", "legal@acme.fr", "service.juridique@acme.fr", "abuse@acme.fr",
    "no-reply@acme.fr", "info.noreply@acme.fr", "do-not-reply@acme.fr", "webmaster@acme.fr",
    "unsubscribe@acme.fr", "desabonnement@acme.fr", "protection-donnees@acme.fr", "presse@acme.fr",
])
def test_adresses_qui_ne_servent_pas_a_candidater(email):
    domaine = email.split("@")[1]
    assert ve.classer(email, domaine, verifie=True) == (ve.ECARTE, "adresse qui ne sert pas à candidater")


@pytest.mark.parametrize("email", ["kontakt@acme.de", "contact@acme.fr", "recrutement@acme.fr",
                                   "rh.paris@acme.fr", "legrand@acme.fr", "hello@acme.fr"])
def test_adresses_utiles_non_ecartees(email):
    assert ve.classer(email, "acme.fr" if email.endswith(".fr") else "acme.de", verifie=True)[0] != ve.ECARTE


def test_mot_ecarte_ne_part_jamais_meme_valide_avant():
    e = {"emails_trouves": ["kontakt@doctolib.de", "datenschutz@doctolib.de"], "emails_douteux": []}
    assert ve.emails_valides(e) == ["kontakt@doctolib.de"]


def test_echappement_json_decode():
    html = '<script>{"t":"\\u003edatenschutz@doctolib.de"}</script> écrire à rh\\u0040acme.fr'
    trouves = extraire_emails_html(html)
    assert "datenschutz@doctolib.de" in trouves and "rh@acme.fr" in trouves
    assert not any(a.startswith("u003e") for a in trouves)


# ─── 5. Adresses nominatives : à valider à la main, jamais par l'IA ───────────
@pytest.mark.parametrize("email, nominative", [
    ("samuel.radat@hartsolutionsystem.com", True), ("alain.broustail@talan.com", True),
    ("jean-marc.dupont@acme.fr", True), ("s.radat@acme.fr", True), ("rh.paris@acme.fr", False),
    ("contact@acme.fr", False), ("dsi@acme.fr", False), ("people2.ops@acme.fr", False),
])
def test_forme_nominative(email, nominative):
    assert ve.nominative(email) is nominative


def test_nominative_jamais_envoyee_a_l_ia(ia):
    ia.reponse = '{"valides": ["dsi@hartsolutionsystem.com"], "meilleur_contact": null}'
    tri = ve.trier(["samuel.radat@hartsolutionsystem.com", "dsi@hartsolutionsystem.com"],
                   "hartsolutionsystem.com", nom="HART", verifie=True)
    assert tri["valides"] == ["dsi@hartsolutionsystem.com"]
    assert tri["douteux"] == ["samuel.radat@hartsolutionsystem.com"]
    assert "samuel.radat" not in ia.textes(0).split("Adresses à juger")[1]


def test_nominative_seule_aucun_appel(ia):
    tri = ve.trier(["alain.broustail@talan.com"], "talan.com", verifie=True)
    assert tri["douteux"] == ["alain.broustail@talan.com"] and ia.appels == []


def test_nominative_validee_par_l_ia_avant_redevient_a_valider():
    e = {"emails_trouves": ["samuel.radat@hartsolutionsystem.com", "contact@hartsolutionsystem.com"],
         "emails_douteux": [], "validation_emails": {"samuel.radat@hartsolutionsystem.com": ve.IA,
                                                      "contact@hartsolutionsystem.com": ve.REGLE}}
    assert ve.emails_douteux(e) == ["samuel.radat@hartsolutionsystem.com"]
    assert ve.emails_valides(e) == ["contact@hartsolutionsystem.com"]
    # Validée à la main : elle part
    e["validation_emails"]["samuel.radat@hartsolutionsystem.com"] = ve.MANUELLE
    assert "samuel.radat@hartsolutionsystem.com" in ve.emails_valides(e)


# ─── 6. Correction de la base (scripts/corriger_job_secteurs.py) ──────────────
def _base(tmp_path):
    import sqlite3
    chemin = tmp_path / "b.db"
    cx = sqlite3.connect(chemin)
    cx.executescript("""
        CREATE TABLE entreprises (id INTEGER PRIMARY KEY, user_id INT, nom_commercial TEXT, siren TEXT,
            site_web TEXT, emails_trouves JSON, traite BOOLEAN, extra JSON);
        CREATE TABLE entreprises_modes (id INTEGER PRIMARY KEY, entreprise_id INT REFERENCES entreprises(id)
            ON DELETE CASCADE, user_id INT, mode TEXT, selectionnee_le DATETIME, mail_envoye BOOLEAN);
        CREATE TABLE emails_contactes (id INTEGER PRIMARY KEY, user_id INT, email TEXT);
        INSERT INTO entreprises VALUES
          (1, 1, 'HART', '100000066', 'https://hart.com', '["samuel.radat@hart.com"]', 1, '{}'),
          (2, 1, 'STAGE AUSSI', '100000001', NULL, '[]', 0, '{}'),
          (3, 1, 'ENVOYEE', '100000002', NULL, '["rh@env.fr"]', 1, '{}'),
          (4, 1, 'VIEILLE', '100000003', NULL, '[]', 0, '{}'),
          (5, 1, 'DOCTOLIB', '794598813', 'https://www.doctolib.de', '["kontakt@doctolib.de"]', 1,
           '{"siret": "79459881300010", "site_verifie": {"domaine": "doctolib.de"}, "validation_emails": {}}'),
          (6, 1, 'CONTACTEE', '100000004', NULL, '["rh@contactee.fr"]', 1, '{}');
        INSERT INTO entreprises_modes VALUES
          (1, 1, 1, 'job', '2026-12-02 09:42:31', 0), (2, 2, 1, 'job', '2026-12-02 09:42:31', 0),
          (3, 2, 1, 'stage', '2026-11-20', 0), (4, 3, 1, 'job', '2026-12-02 09:42:31', 1),
          (5, 4, 1, 'job', '2026-11-30', 0), (6, 5, 1, 'stage', '2026-11-20', 0),
          (7, 6, 1, 'job', '2026-12-02 09:42:31', 0);
        INSERT INTO emails_contactes VALUES (1, 1, 'RH@contactee.fr');
    """)
    cx.commit()
    cx.close()
    return chemin


def test_correction_lecture_seule_puis_appliquee(tmp_path, capsys):
    import sqlite3
    from scripts import corriger_job_secteurs as C
    base = _base(tmp_path)
    avant = base.read_bytes()
    assert C.main(["--base", str(base)]) == 0
    sortie = capsys.readouterr().out
    assert "1 entreprise(s) à retirer" in sortie and "1 HART" in sortie and "Lecture seule" in sortie
    assert base.read_bytes() == avant                                   # rien d'écrit
    assert C.main(["--base", str(base), "--appliquer"]) == 0
    cx = sqlite3.connect(base)
    assert [r[0] for r in cx.execute("SELECT id FROM entreprises ORDER BY id")] == [2, 3, 4, 5, 6]
    assert cx.execute("SELECT count(*) FROM entreprises_modes WHERE entreprise_id = 1").fetchone()[0] == 0
    assert cx.execute("SELECT mode FROM entreprises_modes WHERE entreprise_id = 2 ORDER BY mode").fetchall() \
        == [("job",), ("stage",)]                                       # stage jamais touché
    site, emails, traite, extra = cx.execute(
        "SELECT site_web, emails_trouves, traite, extra FROM entreprises WHERE id = 5").fetchone()
    assert (site, emails, traite) == (None, "[]", 0)
    assert json.loads(extra) == {"siret": "79459881300010"}


def test_correction_refusee_si_la_base_a_change(tmp_path):
    from scripts import corriger_job_secteurs as C
    base = _base(tmp_path)
    r = C.appliquer(base, 1, "2026-12-02", ("794598813",), [1, 99], [5])
    assert r["ecrit"] is False
