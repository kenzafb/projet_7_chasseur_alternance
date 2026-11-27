"""Anti-invention du paragraphe de lettre (D221) : termes relevés, profil et
offre comme sources, second essai avec consigne, refus lisible."""

import json

import pytest

from database.candidatures_db import ajouter_candidature
from shared.anti_invention import est_technique, inventions, message_refus, present, termes_cites

PROFIL = {"competences": ["Python", "Linux", "Docker", "Power BI"],
          "experience": "Stage au Garage Numérique : configuration de serveurs Linux, documentation",
          "formation": "BUT Informatique, IUT de Paris",
          "projets": [{"nom": "Chasseur", "description": "outil Python avec l'API France Travail et Node.js"}]}
OFFRE = {"titre": "Stage développeur web React", "entreprise": "Acme", "lieu": "75 - Paris",
         "description": "Vous développerez des interfaces en React et TypeScript, avec une base PostgreSQL."}


def test_termes_reperes():
    t = termes_cites("Votre équipe Acme utilise React, TypeScript, le C++ et AWS ; j'ai pratiqué python et "
                     "Node.js. Madame, Monsieur, en janvier à Paris.")
    assert {"Acme", "React", "TypeScript", "C++", "AWS", "python", "Node.js"} <= set(t)
    assert not {"Madame", "Monsieur", "janvier", "Paris", "Votre"} & set(t)
    assert "node" not in [x.lower() for x in t]          # contenu dans « Node.js »


@pytest.mark.parametrize("terme, source, attendu", [
    ("powerbi", "power bi, excel", True),               # sans espace
    ("Node.js", "nodejs et python", True),
    ("APIs", "une api rest", True),                     # pluriel
    ("Java", "javascript", False),                      # pas un morceau de mot
    ("C", "c++", False),
])
def test_present(terme, source, attendu):
    assert present(terme, source) is attendu


def test_paragraphe_honnete_rien_releve():
    p = ("La mission sur React chez Acme m'attire, car je veux développer des interfaces utiles. "
         "Mes projets en Python sous Linux m'ont donné envie de découvrir TypeScript en équipe.")
    assert inventions(p, PROFIL, OFFRE) == []


def test_entreprise_et_outil_absents():
    p = "Mon expérience chez Capgemini avec Kubernetes me prépare à ce stage chez Acme."
    assert inventions(p, PROFIL, OFFRE) == [{"terme": "Kubernetes", "sorte": "absent"},
                                             {"terme": "Capgemini", "sorte": "absent"}]


def test_outil_de_l_offre_que_la_personne_s_attribue():
    p = "Ma maîtrise de React et de PostgreSQL me permettra de contribuer rapidement chez Acme."
    assert {(t["terme"], t["sorte"]) for t in inventions(p, PROFIL, OFFRE)} == {("React", "attribue"),
                                                                                ("PostgreSQL", "attribue")}
    # L'entreprise de l'offre n'est jamais « attribuée »
    assert est_technique("Acme") is False and est_technique("PostgreSQL") is True


def test_revendication_pres_du_terme_seulement():
    from shared.anti_invention import revendique
    assert revendique("React", "Ma maîtrise de React me prépare.")
    assert revendique("full-stack", "Approfondir mon expérience en administration système et en développement full-stack.")
    assert revendique("React", "React, que je maîtrise, est au cœur du poste.")
    # « compétences » loin du terme : l'outil de l'offre n'est pas attribué (banc, offre CRM)
    assert not revendique("CRM", "Le déploiement d'un outil CRM, avec son aspect technique et relationnel, correspond "
                                 "à une mise en pratique concrète des compétences en administration système.")


def test_apprendre_un_outil_de_l_offre_permis():
    p = "J'aimerais apprendre React et me former à PostgreSQL au sein de votre équipe."
    assert inventions(p, PROFIL, OFFRE) == []


def test_lettre_type_et_certifications_comptent_comme_profil():
    p = "Ma certification Cisco CCNA rejoint vos besoins."
    assert inventions(p, {**PROFIL, "recherche": {"certifications": ["CCNA"]}}, OFFRE, "Je connais Cisco.") == []


def test_message_de_refus():
    m = message_refus([{"terme": "Kubernetes", "sorte": "absent"}, {"terme": "React", "sorte": "attribue"}])
    assert "« Kubernetes », absent de ton profil et de l'offre" in m
    assert "il t'attribue « React »" in m and "ajoute-le à ton profil" in m


# ─── Dans l'application ───────────────────────────────────────────────────────
PROFIL_LETTRE = {"prenom": "Ada", "nom": "Lovelace", "email": "ada@test.fr", "competences": ["Python"],
                 "lettre_type": "{contact_entreprise}\nLe {date}\nObjet : {poste}\n{paragraphe}\nCordialement."}


@pytest.fixture
def ada(utilisateur):
    from database.profil_db import sauvegarder_profil
    client, user_id = utilisateur("ada2@test.fr")
    sauvegarder_profil(user_id, PROFIL_LETTRE)
    ajouter_candidature(user_id, {"id": "OFFRE-1", "titre": "Développeuse React", "entreprise": "ACME",
                                  "lieu": "75 - Paris", "description": "Interfaces en React."})
    return client


def _p(texte):
    return json.dumps({"paragraphe": texte}, ensure_ascii=False)


def test_second_essai_propre_accepte(ada, ia):
    ia.file = [_p("Mon expérience sur Kubernetes chez ACME me plaît."), _p("La mission sur React chez ACME m'attire.")]
    r = ada.post("/api/lettre/paragraphe", json={"id": "OFFRE-1"})
    assert r.status_code == 200 and r.json()["paragraphe"] == "La mission sur React chez ACME m\u2019attire."   # typographie (D222)
    assert len(ia.appels) == 2
    second = ia.appels[1]["messages"][-1]["content"]
    assert "ta réponse précédente citait « Kubernetes »" in second
    assert "Kubernetes" not in ia.appels[0]["messages"][-1]["content"]


def test_inventions_deux_fois_refus_lisible(ada, ia):
    ia.file = [_p("Ma maîtrise de React me prépare."), _p("Mon stage chez Thales en C++ me prépare.")]
    r = ada.post("/api/lettre/paragraphe", json={"id": "OFFRE-1"})
    assert r.status_code == 400 and len(ia.appels) == 2
    erreur = r.json()["erreur"]
    assert erreur.startswith("Paragraphe refusé, même après un second essai")
    assert "« C++ »" in erreur and "« Thales »" in erreur


def test_paragraphe_propre_un_seul_appel(ada, ia):
    ia.reponse = _p("La mission sur React chez ACME m'attire, je veux progresser en Python.")
    r = ada.post("/api/lettre/paragraphe", json={"id": "OFFRE-1"})
    assert r.status_code == 200 and len(ia.appels) == 1 and r.json()["avertissement"] == ""


def test_trop_long_puis_invente_refuse(ada, ia):
    long = " ".join(["mot"] * 90) + "."
    ia.file = [_p(long), _p("Mon expérience en Rust me prépare.")]
    r = ada.post("/api/lettre/paragraphe", json={"id": "OFFRE-1"})
    assert r.status_code == 400 and "« Rust »" in r.json()["erreur"]
