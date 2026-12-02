"""Jooble (D223) : API officielle simulée, extrait marqué « Description
partielle », Île-de-France et mode, quota compté et arrêt propre, clé jamais
journalisée, doublons de France Travail, règles Python sur l'extrait."""

import pytest
import requests

from database.candidatures_db import ajouter_candidature, lire_candidatures
from offres import jooble, sources_complementaires
from shared import config, quotas
from shared.marques import DESCRIPTION_PARTIELLE

CLE = "cle-secrete-jooble"


class Reponse:
    def __init__(self, statut, donnees=None):
        self.status_code, self._donnees = statut, donnees or {}

    def json(self):
        return self._donnees

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def job(n, titre="Stage développeur web", lieu="Nanterre (92)", entreprise="Acme", type_="Stage"):
    return {"id": n, "title": titre, "location": lieu, "company": entreprise, "type": type_,
            "snippet": f"<b>Stage</b> de 2 mois en équipe web, React et Python... ({n})",
            "salary": "", "source": "exemple.fr", "link": f"https://fr.jooble.org/jdp/{n}",
            "updated": "2026-11-20T10:00:00.0000000"}


class FausseJooble:
    """pages : liste de listes de jobs, renvoyées dans l'ordre ; statuts : codes à renvoyer avant."""

    def __init__(self, pages=(), statuts=()):
        self.pages, self.statuts, self.demandes = list(pages), list(statuts), []

    def post(self, url, json=None, timeout=None, headers=None):
        self.demandes.append((url, json))
        self.entetes = headers
        if self.statuts:
            return Reponse(self.statuts.pop(0))
        jobs = self.pages.pop(0) if self.pages else []
        return Reponse(200, {"totalCount": 99, "jobs": jobs})


@pytest.fixture
def cle(monkeypatch):
    monkeypatch.setenv("JOOBLE_API_KEY", CLE)
    monkeypatch.setenv("JOOBLE_PLAFOND_JOUR", "5")


PROFIL = {"recherche": {"sources": ["jooble"], "mots_cles_sources": "stage informatique"}}


def test_normalisation_extrait_marque_lieu_et_mode():
    o = jooble.normaliser(job(1), "stage")
    assert o["source"] == "Jooble" and o["marques"] == [DESCRIPTION_PARTIELLE]
    assert o["lieu"] == "92 - Nanterre" and o["zone"] == "Petite couronne" and o["precision_lieu"] == "commune"
    assert o["description"].startswith("Stage de 2 mois") and "<b>" not in o["description"]
    assert "Annonce publiée sur : exemple.fr (via Jooble)" in o["description"]
    assert o["lien"] == "https://fr.jooble.org/jdp/1"
    assert jooble.normaliser(job(2, lieu="Lyon (69)"), "stage") is None                  # hors Île-de-France
    assert jooble.normaliser(job(3, titre="Développeur web", type_="CDI"), "stage") is None   # pas un stage
    assert jooble.normaliser(job(4, titre="Vendeur temps partiel", type_="Temps partiel"), "job")
    assert jooble.normaliser(job(5, titre="Stage vendeur", type_="Temps partiel"), "job") is None


def test_requete_et_pages(cle):
    faux = FausseJooble(pages=[[job(i) for i in range(20)], [job(20)]])
    bilan = jooble.rechercher(PROFIL, "stage", session=faux)
    assert bilan["requetes"] == 2 and len(bilan["offres"]) == 21 and bilan["arret"] == ""
    url, corps = faux.demandes[0]
    assert url == "https://jooble.org/api/" + CLE
    assert corps == {"keywords": "stage informatique", "location": "Paris", "page": 1, "ResultOnPage": 20}   # D246
    assert faux.demandes[1][1]["page"] == 2
    assert quotas.etat("jooble")["appels"] == 2


def test_plafond_du_jour_compte_entre_les_recherches(cle):
    faux = FausseJooble(pages=[[job(i + 100 * p) for i in range(20)] for p in range(10)])
    journal = []
    b1 = jooble.rechercher(PROFIL, "stage", max_requetes=3, session=faux, log=journal.append)
    b2 = jooble.rechercher(PROFIL, "stage", max_requetes=10, session=faux, log=journal.append)
    assert (b1["requetes"], b2["requetes"]) == (3, 2) and len(faux.demandes) == 5      # plafond 5
    assert "plafond du jour atteint (5 requêtes" in b2["arret"]
    assert all(CLE not in ligne for ligne in journal)


def test_429_epuise_jusqu_a_minuit_utc(cle):
    faux = FausseJooble(statuts=[429], pages=[[job(1)]])
    b = jooble.rechercher(PROFIL, "stage", session=faux)
    assert "429" in b["arret"] and quotas.etat("jooble")["epuise"] is True
    b2 = jooble.rechercher(PROFIL, "stage", session=faux)
    assert len(faux.demandes) == 1 and "plafond du jour" in b2["arret"]               # plus aucun appel


def test_cle_refusee_ou_absente(cle, monkeypatch):
    faux = FausseJooble(statuts=[403])
    assert "refusé la requête (403 sur jooble.org)" in jooble.rechercher(PROFIL, "stage", session=faux)["arret"]
    monkeypatch.delenv("JOOBLE_API_KEY")
    faux = FausseJooble()
    assert "JOOBLE_API_KEY manquante" in jooble.rechercher(PROFIL, "stage", session=faux)["arret"]
    assert faux.demandes == []


def test_plafond_jamais_au_dessus_de_100(monkeypatch):
    monkeypatch.setenv("JOOBLE_PLAFOND_JOUR", "500")
    assert config.jooble_plafond_jour() == 100
    monkeypatch.delenv("JOOBLE_PLAFOND_JOUR")
    assert config.jooble_plafond_jour() == 80


def test_mots_cles_du_profil_ou_du_mode():
    assert jooble.mots_cles({"recherche": {"mots_cles_sources": " a , b,,c,d,e,f "}}, "stage") == ["a", "b", "c", "d", "e"]
    assert jooble.mots_cles({}, "job") == jooble.MOTS_CLES_PAR_MODE["job"]


# ─── Dans la recherche ────────────────────────────────────────────────────────
def test_doublon_france_travail_et_offres_deja_en_base(utilisateur, cle):
    _, uid = utilisateur("j@test.fr")
    ajouter_candidature(uid, {"id": "FT1", "titre": "Stage développeur web (H/F)", "entreprise": "ACME SAS",
                              "lieu": "92 - Nanterre", "source": "France Travail"}, mode="stage")
    faux = FausseJooble(pages=[[job(1), job(2, entreprise="Autre"), job(3, entreprise="Autre")]])
    journal = []
    n = sources_complementaires.rechercher(uid, "stage", PROFIL, reste=10, log=journal.append, session=faux)
    assert n == 1                                    # job 1 : doublon de FT1 ; job 3 : même clé que job 2
    offres = {o["source"]: o for o in lire_candidatures(uid, mode="stage")}
    assert offres["Jooble"]["entreprise"] == "Autre" and offres["Jooble"]["verdict"] == "non_analysee"
    assert "Description partielle" in " ".join(offres["Jooble"]["etiquettes"])
    assert any("1 doublons de France Travail écartés" in l for l in journal)
    # Relancée : rien de nouveau
    faux2 = FausseJooble(pages=[[job(2, entreprise="Autre")]])
    assert sources_complementaires.rechercher(uid, "stage", PROFIL, reste=10, log=journal.append, session=faux2) == 0


def test_source_non_cochee_aucun_appel(utilisateur, cle):
    _, uid = utilisateur("nc@test.fr")
    faux = FausseJooble(pages=[[job(1)]])
    assert sources_complementaires.rechercher(uid, "stage", {"recherche": {}}, reste=10, session=faux) == 0
    assert faux.demandes == []


def test_regles_python_sur_l_extrait_sans_information_eligible():
    """Une règle qui ne peut pas décider sur un extrait ne rend pas l'offre inéligible."""
    from shared.eligibilite import raisons_sans_ia
    o = jooble.normaliser(job(1), "stage")
    profil = {"niveau_etudes": "Bac+2", "date_debut": "2027-02-08", "date_fin": "2027-04-18",
              "recherche": {"experience_mois": 0}}
    assert raisons_sans_ia(o, profil, "stage") == []


# ─── D243 : requête comme celle de curl qui répond 200 ────────────────────────
def test_requete_jooble_org_post_json_user_agent_honnete(cle):
    """POST https://jooble.org/api/<clé> (pas fr.jooble.org, qui répond 403),
    corps JSON, Content-Type JSON, User-Agent explicite du Chasseur."""
    import json as json_mod

    import requests as requests_mod
    envoyees = []

    class Session(requests_mod.Session):
        def send(self, requete, **kw):
            envoyees.append(requete)
            r = requests_mod.Response()
            r.status_code, r._content = 200, b'{"totalCount": 0, "jobs": []}'
            return r
    assert jooble.appeler("stage informatique", 1, session=Session()) == {"totalCount": 0, "jobs": []}
    (q,) = envoyees
    assert q.method == "POST" and q.url == f"https://jooble.org/api/{CLE}"
    assert q.headers["Content-Type"] == "application/json" and q.headers["Accept"] == "application/json"
    assert q.headers["User-Agent"].startswith("Chasseur/") and "python-requests/" not in q.headers["User-Agent"].split(" (")[0]
    assert json_mod.loads(q.body) == {"keywords": "stage informatique", "location": "Paris", "page": 1,
                                      "ResultOnPage": 20}


def test_403_sur_fr_jooble_dit_quoi_changer_sans_la_cle(cle, monkeypatch):
    monkeypatch.setenv("JOOBLE_URL", "https://fr.jooble.org/api/")
    with pytest.raises(jooble.CleRefusee) as e:
        jooble.appeler("stage", 1, session=FausseJooble(statuts=[403]))
    assert "fr.jooble.org" in str(e.value) and "laisse JOOBLE_URL vide" in str(e.value) and CLE not in str(e.value)


# ─── D244 : filtre rejoué sur les réponses enregistrées le 2026-12-02 ──────────
from pathlib import Path  # noqa: E402

BRUT = Path(__file__).parent / "donnees" / "jooble_brut_20261202"


def test_reponses_enregistrees_raisons_du_rejet():
    from scripts.rejouer_jooble import lire_brut
    par_mode = lire_brut(BRUT)
    assert {m: len(j) for m, j in par_mode.items()} == {"stage": 30, "job": 17}
    # Jooble (jooble.org, lieu « Île-de-France ») renvoie des offres situées « France », sans commune :
    # aucune ne peut être placée en Île-de-France, ni par le champ, ni par le titre, ni par l'extrait
    assert {j["location"] for js in par_mode.values() for j in js} == {"France"}
    raisons = {m: [jooble.raison_du_rejet(j, m) for j in js] for m, js in par_mode.items()}
    assert all("lieu : lieu « France » sans commune" in r for rs in raisons.values() for r in rs)
    # Mode : les trois stages sont reconnus (titre « Stage… », type « Internship ») ; aucun job étudiant
    du_mode = [j["title"] for j in par_mode["stage"] if "mode :" not in jooble.raison_du_rejet(j, "stage")]
    assert sorted(du_mode) == ["Stage - Contrôleur / Contrôleuse de Gestion (H/F)",
                               "Stage Ingénieur Infrastructure & DevOps H/F",
                               "[STAGE] - Ingénieur risques industriels (H/F) - 6 mois"]
    assert all("mode :" in r for r in raisons["job"])
    # « Deux-Sèvres » n'est pas Sèvres (92)
    assert all(jooble.normaliser(j, m) is None for m, js in par_mode.items() for j in js)


def test_rejeu_compte_par_mode_et_juge_l_eligibilite(tmp_path):
    from scripts.rejouer_jooble import lire_brut, rejouer
    profil = {"niveau_actuel": "Bac+2", "niveau_vise": "Bac+3", "recherche": {}}
    r = rejouer(lire_brut(BRUT), {"stage": profil, "job": profil})
    assert r["stage"]["bilan"]["recues"] == 30 and r["stage"]["bilan"]["du_mode"] == 3
    assert r["stage"]["bilan"].get("gardees", 0) == 0 and r["job"]["bilan"].get("du_mode", 0) == 0
    jugees = [o for o in r["stage"]["offres"] if o["eligible"] is not None]
    assert len(jugees) == 3      # les offres du mode sont jugées même hors lieu, à titre indicatif


@pytest.mark.parametrize("lieu,titre,extrait,attendu", [
    ("France", "Stage développeur", "Poste basé à Nanterre, proche RER.", "92 - Nanterre"),
    ("France", "Stage développeur", "Adresse : 12 rue X, 75010 Paris", "75 - Paris"),
    ("France", "Stage à Boulogne-Billancourt (92)", "", "92 - Boulogne-Billancourt"),
    ("France", "Stage", "Locaux en Île-de-France", "Île de France"),
    ("France", "Stage", "Siège à Issy-les-Moulineaux", "92 - Issy les Moulineaux"),
    ("", "Stage", "Saint-Maur-des-Fossés", "94 - Saint Maur des Fossés"),
    ("France", "Support (Charente / Deux-Sèvres)", "", None),     # pas Sèvres (92)
    ("France", "Stage", "Vert, Us, Baby", None),                   # communes trop courtes sans code
    ("Lyon (69)", "Stage", "Mission à Paris", None),               # le champ lieu décide
    ("France", "Stage", "Bureaux à Lyon", None),
])
def test_lieu_par_commune_code_postal_departement_ou_mention(lieu, titre, extrait, attendu):
    from shared.sources_offres import localiser_offre
    trouve, raison = localiser_offre(lieu, titre, extrait)
    assert (trouve or {}).get("lieu") == attendu and bool(raison) == (attendu is None)


@pytest.mark.parametrize("titre,extrait,type_,mode,attendu", [
    ("Développeur web", "Stage de 6 mois au sein de l'équipe.", "Full-time", "stage", True),
    ("Data analyst", "Internship based in Paris.", "", "stage", True),
    ("Développeur", "Convention de stage obligatoire.", "", "stage", True),
    ("Développeur", "Vous avez déjà fait un stage.", "", "stage", False),
    ("Senior Engineer", "Nous accueillons aussi des stagiaires.", "", "stage", False),
    ("Développeur web", "Stage de 2 mois en équipe.", "CDI", "stage", False),    # le type l'emporte
    ("Chargé de communication", "Poste en alternance, rythme 3 jours / 2 jours.", "", "alternance", True),
    ("Équipier", "Contrat à temps partiel, 15 h par semaine.", "", "job", True),
    ("Stagiaire vendeur", "temps partiel", "", "job", False),
])
def test_mode_par_le_titre_le_type_et_l_extrait(titre, extrait, type_, mode, attendu):
    from shared.sources_offres import offre_du_mode
    assert offre_du_mode(titre, extrait, type_, mode) is attendu


# ─── D246 : lieux de la recherche (JOOBLE_LIEUX, défaut Paris), 3 requêtes au plus ─
def test_lieux_par_defaut_paris_et_reglage(monkeypatch):
    assert config.jooble_lieux() == ["Paris"]
    monkeypatch.setenv("JOOBLE_LIEUX", " Paris , Nanterre,,Paris ")
    assert config.jooble_lieux() == ["Paris", "Nanterre"]


def test_recherche_trois_requetes_au_plus_tous_lieux_confondus(cle, monkeypatch):
    monkeypatch.setenv("JOOBLE_PLAFOND_JOUR", "80")
    monkeypatch.setenv("JOOBLE_LIEUX", "Paris,Nanterre")
    profil = {"recherche": {"mots_cles_sources": "stage informatique, stage développeur"}}
    faux = FausseJooble(pages=[[job(i + 100 * p) for i in range(20)] for p in range(10)])
    b = jooble.rechercher(profil, "stage", session=faux)
    assert b["requetes"] == 3 == len(faux.demandes) and b["lieux"] == ["Paris", "Nanterre"]
    assert [d[1]["location"] for d in faux.demandes] == ["Paris"] * 3      # pages pleines : on reste sur le premier
    faux2 = FausseJooble(pages=[[job(1)], [job(2)], [job(3)], [job(4)]])
    b2 = jooble.rechercher(profil, "stage", session=faux2)
    assert [(d[1]["location"], d[1]["keywords"]) for d in faux2.demandes] == [
        ("Paris", "stage informatique"), ("Paris", "stage développeur"), ("Nanterre", "stage informatique")]
    assert b2["requetes"] == 3 and quotas.etat("jooble")["appels"] == 6


def test_recherche_respecte_le_plafond_du_jour(cle):
    quotas.prendre("jooble", 5) and quotas.prendre("jooble", 5) and quotas.prendre("jooble", 5) \
        and quotas.prendre("jooble", 5)                               # 4 sur 5 déjà pris aujourd'hui
    profil = {"recherche": {"mots_cles_sources": "stage informatique, stage développeur, stage réseaux"}}
    faux = FausseJooble(pages=[[job(1)], [job(2)], [job(3)]])
    b = jooble.rechercher(profil, "stage", session=faux)
    assert b["requetes"] == 1 == len(faux.demandes) and "plafond du jour atteint" in b["arret"]


def test_meme_filtre_que_la_mesure_sur_les_reponses_paris(cle):
    """Une offre « France » qui nomme une commune d'Île-de-France dans l'extrait est gardée,
    une offre « France » sans lieu ne l'est pas : le filtre de normaliser (D244)."""
    situee = {**job(1, lieu="France"), "snippet": "Stage de 6 mois, poste basé à Nanterre."}
    vague = {**job(2, lieu="France"), "snippet": "Stage de 6 mois, télétravail possible."}
    b = jooble.rechercher(PROFIL, "stage", session=FausseJooble(pages=[[situee, vague]]))
    assert [o["lieu"] for o in b["offres"]] == ["92 - Nanterre"] and b["hors_mode_ou_lieu"] == 1
