"""Sources des candidatures spontanées du job (D259) : codes NAF des
grands domaines et exclusions du job, syndicats de copropriété et unités
sans salarié écartés, 10 à 249 salariés d'abord, une part égale par
département ; recherche web réduite pour les moins de 10 salariés ;
retrait des entreprises déjà en base hors de ces filtres."""

import json
import sqlite3

import pytest

import spontanees.recuperation as fetch
from database.entreprises_db import lire_entreprises
from database.profil_db import sauvegarder_profil
from scripts import retirer_job_hors_filtres as retrait
from shared import naf
from spontanees import site_officiel as S
from tests.faux_sirene import FausseSirene, etablissement
from tests.test_sirene import Journal, sirene  # noqa: F401

DOMAINES_JOB = ["D", "H", "K", "M", "N"]


def profil_job(secteurs=("52", "81"), tailles=(), departements=("75", "92", "93", "94"), inconnue=False):
    return {"recherche": {"domaines": DOMAINES_JOB, "secteurs": list(secteurs), "tailles_spontanees": list(tailles),
                          "taille_inconnue_spontanees": inconnue, "departements": list(departements)}}


# ─── Codes NAF ───────────────────────────────────────────────────────────────

def test_grands_domaines_apportent_leurs_divisions_en_job_seulement():
    assert naf.divisions_grands_domaines(DOMAINES_JOB)[:2] == ["47", "10"]
    assert naf.divisions_grands_domaines(["M18"]) == []                    # un domaine : pas une lettre
    job = naf.secteurs_sirene(DOMAINES_JOB, ["52"], "NAFRev2", job=True)
    autre = naf.secteurs_sirene(DOMAINES_JOB, ["52"], "NAFRev2")
    assert "47.11F" in job["secteurs"] and "47.11F" not in autre["secteurs"]
    assert job["divisions"][0] == "52" and job["coeurs"] == []             # secteurs choisis d'abord, pas de cœurs (D227)
    assert "62.01Z" not in job["secteurs"]                                 # M n'apporte pas l'informatique


def test_n_sans_transports_terrestres():
    """D260 : pas de permis, la division 49 (surtout des chauffeurs) n'est pas cherchée."""
    assert naf.divisions_grands_domaines(["N"]) == ["52", "53"]
    codes = naf.secteurs_sirene(["N"], [], "NAFRev2", job=True)["secteurs"]
    assert "52.29A" in codes and "53.20Z" in codes and not any(c.startswith("49.") for c in codes)


def test_exclusions_du_job():
    rev2, n25 = naf.exclus_job("NAFRev2"), naf.exclus_job("NAF2025")
    assert {"56.30Z", "47.25Z", "47.26Z", "92.00Z", "10.13A", "49.42Z", "64.19Z", "43.99C"} <= rev2
    assert {"56.30Y", "10.13G", "10.13H"} <= n25 and "10.89Y" not in n25   # cible d'une autre classe : gardée
    # Charcuterie industrielle et commerce de boucherie-charcuterie (D260)
    assert {"10.13A", "10.13B", "10.11Z", "47.22Z"} <= rev2
    codes = naf.secteurs_sirene(["H"], [], "NAFRev2", job=True)["secteurs"]
    assert "10.13A" not in codes and "10.13B" not in codes and "10.12Z" in codes
    codes = naf.secteurs_sirene(["G"], ["56", "47"], "NAFRev2", job=True)["secteurs"]
    assert "56.30Z" not in codes and "56.10A" in codes and "47.25Z" not in codes
    assert "56.30Z" in naf.secteurs_sirene(["G"], ["56"], "NAFRev2")["secteurs"]   # hors job : inchangé


# ─── Plan ────────────────────────────────────────────────────────────────────

def test_plan_job_paliers_departements_et_filtres(monkeypatch):
    monkeypatch.setenv("NOMENCLATURE_NAF", "NAFRev2")
    plan = fetch.plan_sirene(profil_job(tailles=["sans_salarie", "moins_10", "10_49", "50_249"], inconnue=True),
                             Journal(), "job")
    assert plan.repartir and len(plan) == len(plan.paliers)
    premiers = [q for (_, q), p in zip(plan, plan.paliers, strict=True) if p == 0]
    assert len(premiers) % 4 == 0 and all(q.count("codePostalEtablissement:") == 1 for q, in [(x,) for x in premiers])
    assert all("trancheEffectifsUniteLegale:(11 OR 12 OR 21 OR 22 OR 31)" in q for q in premiers)
    assert all("-categorieJuridiqueUniteLegale:(91* OR 7*)" in q for _, q in plan)
    assert not any("NN" in q or " 00 " in q or "(00 " in q for _, q in plan)       # sans salarié : jamais en job
    ensuite = [q for (_, q), p in zip(plan, plan.paliers, strict=True) if p == 1]
    assert any("trancheEffectifsUniteLegale:(01 OR 02 OR 03)" in q for q in ensuite)
    assert any("-trancheEffectifsUniteLegale:*" in q for q in ensuite)              # inconnus après
    assert plan.paliers == sorted(plan.paliers)


def test_plan_hors_job_inchange(monkeypatch):
    monkeypatch.setenv("NOMENCLATURE_NAF", "NAFRev2")
    p = {"recherche": {"domaines": ["M18"], "departements": ["75", "92"]}}
    assert fetch.plan_sirene(p, Journal()) == fetch.plan_sirene(p, Journal(), "alternance")
    # Stage : même plan, sans les unités sans salarié (D276 : ni NN ni 00)
    stage, defaut = fetch.plan_sirene(p, Journal(), "stage"), fetch.plan_sirene(p, Journal())
    assert [q.replace("00 OR ", "") for _, q in defaut] == [q for _, q in stage] != [q for _, q in defaut]
    plan = stage
    assert not plan.repartir and set(plan.paliers) == {0}
    assert not any("categorieJuridique" in q for _, q in plan)
    assert [x[2] for x in fetch._etapes(plan)] == [None] * len(plan)


def test_etapes_une_part_par_departement_puis_complement():
    cp = "codePostalEtablissement"
    q = {k: f"x:{k[0]} AND {cp}:{k[1:]}*" for k in ("a75", "a92", "b75", "b92", "c75")}
    plan = fetch.PlanSirene([("s", q["a75"]), ("s", q["a92"]), ("s", q["b75"]), ("s", q["b92"]), ("t", q["c75"])],
                            [0, 0, 0, 0, 1], repartir=True)
    assert list(fetch._etapes(plan)) == [
        ("s", q["a75"], ((0, "75*"), 2)), ("s", q["b75"], ((0, "75*"), 2)),      # 75 : une part pour ses deux requêtes
        ("s", q["a92"], ((0, "92*"), 1)), ("s", q["b92"], ((0, "92*"), 1)),
        ("s", q["a75"], None), ("s", q["b75"], None), ("s", q["a92"], None), ("s", q["b92"], None),
        ("t", q["c75"], ((1, "75*"), 1))]


# ─── Recherche contre l'API simulée ──────────────────────────────────────────

def _jeu_job():
    out, n = [], 0
    for cp in ("75001", "92100", "93100", "94100"):
        for i in range(10):
            n += 1
            out.append(etablissement(n, naf="52.29A", cp=cp, tranche="12" if i < 6 else "02"))
    out += [etablissement(101, naf="81.10Z", cp="75001", tranche="11", categorie_juridique="9110"),  # copropriété
            etablissement(102, naf="52.29A", cp="75001", tranche="00"),                            # 0 salarié
            etablissement(103, naf="52.29A", cp="75001", tranche="NN"),                            # non employeuse
            etablissement(104, naf="56.30Z", cp="75001", tranche="12"),                            # débit de boissons
            etablissement(105, naf="52.29A", cp="75001", tranche="12", categorie_juridique="7361")]  # CCAS
    return out


def _sirens(uid):
    return [int(e["_extra"]["siret"][:9]) for e in lire_entreprises(uid, "job")]


def test_part_egale_par_departement_10_249_d_abord(utilisateur, sirene):  # noqa: F811
    _, uid = utilisateur("j@test.fr", prenom="Jade")
    sirene(FausseSirene(_jeu_job()))
    sauvegarder_profil(uid, profil_job(tailles=["sans_salarie", "moins_10", "10_49", "50_249"]), mode="job")
    logs = Journal()
    fetch.main(uid, max_entreprises=12, log_fn=logs, mode="job")
    s = _sirens(uid)
    assert len(s) == 12
    par_dept = [sum(1 for x in s if (x - 1) // 10 == d) for d in range(4)]
    assert par_dept == [3, 3, 3, 3]                                        # une part égale par département
    assert all((x - 1) % 10 < 6 for x in s)                                # 10 à 249 d'abord


def test_complement_puis_autres_tailles_et_filtres(utilisateur, sirene):  # noqa: F811
    _, uid = utilisateur("k@test.fr", prenom="Kim")
    sirene(FausseSirene(_jeu_job()))
    sauvegarder_profil(uid, profil_job(tailles=["sans_salarie", "moins_10", "10_49", "50_249"]), mode="job")
    fetch.main(uid, max_entreprises=500, log_fn=Journal(), mode="job")
    s = set(_sirens(uid))
    assert s == set(range(1, 41))                                          # tout le jeu utile, petites comprises
    assert not s & {101, 102, 103, 104, 105}


def test_ecartee_a_la_reception_meme_si_la_requete_laisse_passer(utilisateur, sirene, monkeypatch):  # noqa: F811
    _, uid = utilisateur("l@test.fr", prenom="Lou")
    sirene(FausseSirene(_jeu_job()))
    monkeypatch.setattr(fetch, "_ou", fetch._ou)
    reel = fetch.plan_sirene

    def sans_clauses(profil, log=None, mode=None):              # requête sans les clauses du job
        p = reel(profil, log or Journal(), mode)
        return fetch.PlanSirene([(g, q.replace(" AND -categorieJuridiqueUniteLegale:(91* OR 7*)", ""))
                                 for g, q in p],
                                p.paliers, p.repartir)
    monkeypatch.setattr(fetch, "plan_sirene", sans_clauses)
    sauvegarder_profil(uid, profil_job(secteurs=("52", "81"), tailles=["10_49"]), mode="job")
    logs = Journal()
    fetch.main(uid, max_entreprises=500, log_fn=logs, mode="job")
    assert not {101, 105} & set(_sirens(uid))
    assert "écartés à la réception" in logs.texte()


def test_ecartee():
    r = fetch.reglages_sirene("job")
    assert fetch.ecartee({"categorie_juridique": "9110", "taille": "20-49"}, r) == "catégorie juridique 9110"
    assert fetch.ecartee({"categorie_juridique": "7361", "taille": "20-49"}, r) == "catégorie juridique 7361"
    assert fetch.ecartee({"categorie_juridique": "5710", "taille": "0"}, r) == "sans salarié"
    assert fetch.ecartee({"categorie_juridique": "5710", "taille": "1-2"}, r) == ""
    assert fetch.ecartee({"categorie_juridique": "5710", "taille": "0", "tranche_ul": ""}, r) == ""   # inconnu (D276)
    assert fetch.reglages_sirene("stage") == {"sans_salarie_exclu": True} and fetch.reglages_sirene(None) == {}


# ─── Moins de 10 salariés : recherche web réduite ────────────────────────────

def test_recherche_web_reduite_pour_les_tres_petites():
    assert S.tres_petite({"taille": "3-5"}) and not S.tres_petite({"taille": "10-19"}) and not S.tres_petite({})
    e = {"nom": "Zorglub Logistique", "nom_commercial": "Zorglub Logistique", "siren": "123456789"}

    def recherche(_):
        return [f"https://site{i}.example" for i in range(20)]
    web = lambda m: [u for u, src in S.candidats(e, {}, recherche, max_recherche=m) if src == S.RECHERCHE]  # noqa: E731
    assert len(web(2)) == 2 and len(web(None)) == S.MAX_CANDIDATS_RECHERCHE


# ─── Retrait des entreprises déjà en base ────────────────────────────────────

@pytest.fixture
def base_job(tmp_path):
    chemin = tmp_path / "b.db"
    cx = sqlite3.connect(chemin)
    cx.executescript("""
        CREATE TABLE entreprises (id INTEGER PRIMARY KEY, user_id INTEGER, nom_commercial TEXT, extra JSON,
                                  emails_trouves JSON);
        CREATE TABLE entreprises_modes (id INTEGER PRIMARY KEY, entreprise_id INTEGER REFERENCES entreprises(id)
                                        ON DELETE CASCADE, user_id INTEGER, mode TEXT, mail_envoye BOOLEAN DEFAULT 0,
                                        mail_envoye_le DATETIME, adresse_donnee TEXT, historique BOOLEAN DEFAULT 0);
        CREATE TABLE emails_contactes (email TEXT, user_id INTEGER);
    """)

    def ajouter(eid, cj="5710", taille="20-49", modes=("job",), envoye=False, emails=()):
        cx.execute("INSERT INTO entreprises VALUES (?, 1, ?, ?, ?)",
                   (eid, f"E{eid}", json.dumps({"categorie_juridique": cj, "taille": taille}), json.dumps(list(emails))))
        for m in modes:
            cx.execute("INSERT INTO entreprises_modes (entreprise_id, user_id, mode, mail_envoye) VALUES (?, 1, ?, ?)",
                       (eid, m, int(envoye and m == "job")))
    ajouter(1, cj="9110")                                    # copropriété : retirée
    ajouter(2, taille="0")                                   # sans salarié : retirée
    ajouter(3)                                               # gardée
    ajouter(4, cj="9110", envoye=True)                       # contactée : jamais touchée
    ajouter(5, taille="0", emails=["rh@e5.fr"])              # adresse déjà contactée : jamais touchée
    ajouter(6, cj="9110", modes=("job", "stage"))            # retirée du job, gardée en stage
    ajouter(7, cj="7361")                                    # administration publique : retirée (D260)
    ajouter(8, cj="7210", modes=("stage",))                  # hors du job : jamais touchée
    cx.execute("INSERT INTO emails_contactes VALUES ('RH@e5.fr', 1)")
    cx.commit()
    cx.close()
    return chemin


def test_retrait_plan_en_lecture_seule_puis_appliquer(base_job, capsys):
    base = base_job
    avant = base.read_bytes()
    assert retrait.main(["--base", str(base), "--detail"]) == 0
    sortie = capsys.readouterr().out
    assert "à retirer : 4 (2 syndicat de copropriété, 1 sans salarié, 1 administration publique)" in sortie
    assert "dont 3 supprimée(s)" in sortie and "1 gardée(s) dans un autre mode" in sortie
    assert base.read_bytes() == avant                                     # rien d'écrit
    assert retrait.main(["--base", str(base), "--appliquer"]) == 0
    assert "'ecrit': True" in capsys.readouterr().out
    cx = sqlite3.connect(base)
    assert [r[0] for r in cx.execute("SELECT id FROM entreprises ORDER BY id")] == [3, 4, 5, 6, 8]
    assert sorted(cx.execute("SELECT entreprise_id, mode FROM entreprises_modes")) == [
        (3, "job"), (4, "job"), (5, "job"), (6, "stage"), (8, "stage")]


def test_retrait_refuse_si_la_base_a_change(base_job):
    base = base_job
    assert retrait.appliquer(base, 1, [1, 2]) == {"ecrit": False,
                                                   "raison": "la base a changé depuis le plan : relancer sans --appliquer"}
    cx = sqlite3.connect(base)
    assert cx.execute("SELECT COUNT(*) FROM entreprises").fetchone()[0] == 8
