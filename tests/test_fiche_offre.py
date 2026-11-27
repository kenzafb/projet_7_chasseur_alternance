"""Fiche de l'offre sans IA (D225) : compétences demandées, trouvées et
manquantes, missions, éléments, note ; affichage ; variante C du jugement,
jamais par défaut."""

import json

import pytest

from database.candidatures_db import ajouter_candidature
from shared import fiche_offre as F

PROFIL = {"competences": ["Python", "Linux", "Docker", "Git"], "experience": "Stage : administration de serveurs",
          "missions": "administration système et développement web", "niveau_etudes": "Bac+2",
          "criteres_eviter": "la vente", "types_jobs_eviter": ""}
OFFRE = {"titre": "Stage développeur Python (H/F)", "code_rome": "M1805",
         "description": "Au sein de l'équipe, vous développerez des outils internes en Python et Django.\n"
                        "- Administrer les serveurs Linux\n- Rédiger la documentation technique\n"
                        "Vous maintiendrez les conteneurs Kubernetes. Une connaissance de React est un plus.\n"
                        "Stage de 3 mois. Esprit d'équipe."}


def test_referentiel_lisible_et_competences_trouvees():
    assert len(F.referentiel()) > 50
    noms = [n for n, _ in F.competences_dans("Administration de serveurs Linux, scripts Bash, Power BI, caisse")]
    assert {"Linux", "Administration système", "Scripts et automatisation", "Data et BI", "Encaissement"} <= set(noms)
    assert F.competences_dans("Le développement durable") == []          # « développement » seul n'est rien


def test_correspondance_avec_le_profil():
    f = F.fiche(OFFRE, PROFIL, "stage")
    c = f["competences"]
    assert {"Python", "Linux", "Conteneurs"} <= set(c["trouvees"])
    assert {"Documentation technique", "JavaScript"} <= set(c["manquantes"])        # React -> JavaScript
    assert "Git" in c["en_plus"] and "Travail en équipe" in c["manquantes"]
    assert f["mesures"]["competences_metier"] >= 5 and 0 < f["mesures"]["couverture"] < 1


def test_missions_verbes_et_objets():
    m = F.missions(OFFRE)
    assert m[:4] == ["developperez des outils internes en python et django.", "administrer les serveurs linux",
                     "rediger la documentation technique", "maintiendrez les conteneurs kubernetes."]
    assert F.missions({"description": "Nos services. Le développement durable. Maintenant."}) == []


def test_elements_deja_calcules():
    e = F.fiche(OFFRE, {**PROFIL, "date_debut": "2027-02-08", "date_fin": "2027-04-18"}, "stage")["elements"]
    assert e["code_rome"] == "M1805" and e["duree_mois"] == 3


def test_note_et_categorie():
    assert F.note(1.0, 0.0, True, nombre=8) == 10 and F.note(0.0, 0.0, True, nombre=8) == 3
    assert F.note(1.0, 0.0, True, nombre=2) < F.note(1.0, 0.0, True, nombre=8)       # peu de compétences : moins sûr
    assert F.note(0.5, 0.5, False) == 3                                                # rien de reconnu : Faible
    assert [F.categorie_de_la_note(n) for n in (10, 7, 5, 3, 1)] == ["Très bien", "Bien", "Moyen", "Faible", "Hors sujet"]


def test_poste_a_eviter_note_1():
    f = F.fiche({"titre": "Vendeur en boutique", "description": "Vente et conseil."}, PROFIL, "job")
    assert f["a_eviter"] == ["Vente"] and f["note"] == 1


def test_texte_pour_le_jugement():
    t = F.texte_pour_le_jugement(F.fiche(OFFRE, PROFIL, "stage"))
    assert "Compétences demandées que le profil a : Python" in t and "Note préparée sans IA" in t


# ─── Affichage et variante C ──────────────────────────────────────────────────
def test_api_fiche_de_l_offre(utilisateur):
    from database.profil_db import sauvegarder_profil
    client, uid = utilisateur("fiche@test.fr")
    sauvegarder_profil(uid, {"competences": ["Python"]}, mode="stage")
    ajouter_candidature(uid, {"id": "O1", **OFFRE}, mode="stage")
    r = client.get("/api/offre/fiche", params={"id": "O1", "mode": "stage"})
    assert r.status_code == 200 and "Python" in r.json()["competences"]["trouvees"]
    assert "Linux" in r.json()["competences"]["manquantes"] and r.json()["missions"]
    assert client.get("/api/offre/fiche", params={"id": "AUTRE", "mode": "stage"}).status_code == 404


EXTRACTION = json.dumps({"niveau_requis": "non_precise", "niveau_exigence": "non_precise", "duree_mois": None,
                         "date_debut_offre": None, "alternance_seulement": False, "experience_exigee_annees": None,
                         "experience_exigee_domaine": None, "permis_exige": None, "certifications_exigees": [],
                         "diplome_etat_exige": False})
JUGEMENT = json.dumps({"categorie": "Bien", "hors_sujet_car": "aucune", "points_forts": [], "points_faibles": [],
                       "domaine": "Développement", "resume": "Stage"})


@pytest.mark.parametrize("avec_fiche", [False, True])
def test_fiche_envoyee_au_jugement_seulement_si_demandee(ia, avec_fiche):
    from offres.analyse_v2 import analyser_offre_v2
    ia.file = [EXTRACTION, JUGEMENT]
    res = analyser_offre_v2({"id": "x", **OFFRE}, {**PROFIL, "prenom": "A", "nom": "B", "email": "a@b.fr"}, "stage",
                            avec_fiche=avec_fiche)
    jugement = ia.appels[1]["messages"][-1]["content"]
    assert ("=== FICHE PRÉPARÉE PAR LE CHASSEUR ===" in jugement) is avec_fiche
    assert ("Le texte de l'offre fait foi" in jugement) is avec_fiche
    assert "FICHE" not in ia.appels[0]["messages"][-1]["content"]                       # extraction : jamais
    assert res["categorie"] == "Bien"


def test_defaut_de_l_application_inchange():
    """La fiche n'entre pas dans l'analyse de l'application tant que tu n'as pas décidé (D225)."""
    import inspect

    from offres import analyse
    source = inspect.getsource(analyse)
    assert "avec_fiche" not in source and "fiche_offre" not in source
