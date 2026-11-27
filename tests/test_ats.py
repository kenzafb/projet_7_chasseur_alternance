"""Sites carrières des entreprises (D224) : détection du logiciel de
recrutement dans les pages lues, API publiques simulées, offres du mode en
Île-de-France, texte complet, doublons de France Travail."""

import pytest
import requests

from database.candidatures_db import ajouter_candidature, lire_candidatures
from database.connexion import SessionLocal
from database.entreprises_db import entreprises_avec_ats
from database.models import Entreprise
from offres import ats, sources_complementaires


# ─── Détection ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("texte, attendu", [
    ('<a href="https://jobs.lever.co/acme/123">Jobs</a>', ("lever", "acme")),
    ('<a href="https://jobs.eu.lever.co/acme">Jobs</a>', ("lever", "acme")),
    ('<script src="https://boards.greenhouse.io/embed/job_board/js?for=acmeco"></script>', ("greenhouse", "acmeco")),
    ("https://job-boards.greenhouse.io/acmeco/jobs/42", ("greenhouse", "acmeco")),
    ("https://careers.smartrecruiters.com/AcmeGroup", ("smartrecruiters", "AcmeGroup")),
    ("https://jobs.ashbyhq.com/acme.io", ("ashby", "acme.io")),
    ("https://apply.workable.com/acme-sas/", ("workable", "acme-sas")),
    ("https://acme.recruitee.com/o/stage-dev", ("recruitee", "acme")),
])
def test_detection(texte, attendu):
    trouves = ats.detecter([texte])
    assert (trouves[0]["type"], trouves[0]["identifiant"]) == attendu


def test_detection_sans_faux_identifiant_ni_doublon():
    assert ats.detecter(["https://jobs.lever.co/embed", "https://www.workable.com/", "https://api.lever.co/v0/"]) == []
    trouves = ats.detecter_dans_pages({"https://acme.fr/carrieres": '<a href="https://jobs.lever.co/acme">x</a>'},
                                      ["https://jobs.lever.co/acme/1"])
    assert len(trouves) == 1 and trouves[0]["trouve_sur"] == "https://acme.fr/carrieres"
    assert ats.detecter(['<a href="https://jobs.eu.lever.co/acme">'])[0]["region"] == "eu"


# ─── API simulées ─────────────────────────────────────────────────────────────
class Reponse:
    def __init__(self, statut, donnees=None):
        self.status_code, self._d = statut, donnees

    def json(self):
        return self._d

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


LEVER = [
    {"id": "l1", "text": "Stage Développeur Python", "country": "FR", "hostedUrl": "https://jobs.lever.co/acme/l1",
     "categories": {"location": "Paris", "commitment": "Internship"}, "createdAt": 1795000000000,
     "descriptionPlain": "Tu rejoins l'équipe plateforme.", "additionalPlain": "Stage de 10 semaines.",
     "lists": [{"text": "Profil", "content": "<li>Python</li><li>Linux</li>"}]},
    {"id": "l2", "text": "Senior Backend Engineer", "country": "FR", "categories": {"location": "Paris",
                                                                                     "commitment": "Full-time"}},
    {"id": "l3", "text": "Stage Data", "country": "DE", "categories": {"location": "Berlin", "commitment": "Internship"}},
    {"id": "l4", "text": "Stage Marketing", "country": "FR", "categories": {"location": "Lyon", "commitment": "Internship"}},
]
GREENHOUSE = {"jobs": [{"id": 7, "title": "Stagiaire administrateur systèmes (H/F)", "location": {"name": "Nanterre, France"},
                        "content": "&lt;p&gt;Administration &lt;b&gt;Linux&lt;/b&gt;&lt;/p&gt;",
                        "absolute_url": "https://boards.greenhouse.io/acmeco/jobs/7", "first_published": "2026-11-01T10:00:00Z"}]}
SMART_LISTE = {"content": [
    {"id": "s1", "name": "Stage support informatique", "location": {"city": "Courbevoie", "region": "Île-de-France",
                                                                    "country": "fr"},
     "typeOfEmployment": {"label": "Stage"}, "releasedDate": "2026-11-02T00:00:00Z"},
    {"id": "s2", "name": "Comptable", "location": {"city": "Paris", "country": "fr"}, "typeOfEmployment": {"label": "CDI"}}]}
SMART_DETAIL = {"postingUrl": "https://jobs.smartrecruiters.com/AcmeGroup/s1",
                "jobAd": {"sections": {"jobDescription": {"text": "<p>Support aux utilisateurs.</p>"},
                                       "qualifications": {"text": "<p>Curiosité.</p>"}}}}
ASHBY = {"jobs": [{"id": "a1", "title": "Software Engineering Intern", "employmentType": "Intern",
                   "address": {"postalAddress": {"addressLocality": "Paris 10e", "addressCountry": "France"}},
                   "descriptionPlain": "Build tools.", "jobUrl": "https://jobs.ashbyhq.com/acme.io/a1", "publishedAt": "2026-11-03"},
                  {"id": "a2", "title": "Intern caché", "employmentType": "Intern", "isListed": False,
                   "address": {"postalAddress": {"addressLocality": "Paris"}}}]}
WORKABLE = {"jobs": [{"shortcode": "W1", "title": "Vendeur étudiant week-end", "city": "Boulogne-Billancourt",
                      "country": "France", "employment_type": "Part-time", "description": "<p>Le samedi.</p>",
                      "url": "https://apply.workable.com/acme-sas/j/W1", "published_on": "2026-11-04"}]}


class FauxATS:
    def __init__(self, reponses):
        self.reponses, self.demandes = reponses, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.demandes.append(url)
        r = self.reponses.get(url)
        return r if isinstance(r, Reponse) else Reponse(200, r) if r is not None else Reponse(404)


FAUX = {
    "https://api.lever.co/v0/postings/acme": LEVER,
    "https://boards-api.greenhouse.io/v1/boards/acmeco/jobs": GREENHOUSE,
    "https://api.smartrecruiters.com/v1/companies/AcmeGroup/postings": SMART_LISTE,
    "https://api.smartrecruiters.com/v1/companies/AcmeGroup/postings/s1": SMART_DETAIL,
    "https://api.ashbyhq.com/posting-api/job-board/acme.io": ASHBY,
    "https://www.workable.com/api/accounts/acme-sas": WORKABLE,
    "https://acme.recruitee.com/api/offers/": Reponse(401),
}


def _offres(type_, ident, mode="stage"):
    return ats.offres_de_l_entreprise({"type": type_, "identifiant": ident}, "Acme", mode, session=FauxATS(FAUX))


def test_lever_stage_paris_texte_complet():
    r = _offres("lever", "acme")
    assert r["publiees"] == 4 and len(r["offres"]) == 1          # pas le CDI, ni Berlin, ni Lyon
    o = r["offres"][0]
    assert o["titre"] == "Stage Développeur Python" and o["source"] == "Site carrières (Lever)"
    assert o["entreprise"] == "Acme" and o["zone"] == "Paris" and o["marques"] == []
    assert "Tu rejoins l'équipe plateforme." in o["description"] and "Python\nLinux" in o["description"]
    assert o["lien"] == "https://jobs.lever.co/acme/l1"


def test_greenhouse_html_echappe():
    o = _offres("greenhouse", "acmeco")["offres"][0]
    assert o["description"].startswith("Administration Linux") and o["lieu"] == "92 - Nanterre, France"


def test_smartrecruiters_detail_des_seules_offres_gardees():
    faux = FauxATS(FAUX)
    r = ats.offres_de_l_entreprise({"type": "smartrecruiters", "identifiant": "AcmeGroup"}, "Acme", "stage",
                                   session=faux)
    assert [o["titre"] for o in r["offres"]] == ["Stage support informatique"]
    assert "Support aux utilisateurs." in r["offres"][0]["description"]
    assert not any(u.endswith("/s2") for u in faux.demandes)


def test_ashby_non_listee_ignoree_et_workable_job():
    assert [o["titre"] for o in _offres("ashby", "acme.io")["offres"]] == ["Software Engineering Intern"]
    job = _offres("workable", "acme-sas", mode="job")["offres"]
    assert [o["titre"] for o in job] == ["Vendeur étudiant week-end"] and _offres("workable", "acme-sas")["offres"] == []


def test_recruitee_jeton_exige_signale():
    r = _offres("recruitee", "acme")
    assert r["offres"] == [] and "401" in r["erreur"]


def test_identifiant_faux_signale():
    assert "404" in _offres("lever", "inconnue")["erreur"]


# ─── Dans la recherche ────────────────────────────────────────────────────────
def _entreprise(uid, nom, extra):
    db = SessionLocal()
    try:
        db.add(Entreprise(user_id=uid, nom_commercial=nom, extra=extra, sources=["sirene"]))
        db.commit()
    finally:
        db.close()


def test_entreprises_avec_ats_detectees_ou_deduites(utilisateur):
    _, uid = utilisateur("ats@test.fr")
    _entreprise(uid, "Acme", {"ats": [{"type": "lever", "identifiant": "acme", "trouve_sur": "x"}]})
    _entreprise(uid, "Beta", {"page_carrieres": "https://jobs.ashbyhq.com/acme.io"})
    _entreprise(uid, "Gamma", {"page_carrieres": "https://gamma.fr/carrieres"})
    assert [(e["nom"], e["ats"][0]["type"]) for e in entreprises_avec_ats(uid)] == [("Acme", "lever"), ("Beta", "ashby")]


def test_recherche_ats_doublon_ft_et_pause(utilisateur, monkeypatch):
    _, uid = utilisateur("ats2@test.fr")
    _entreprise(uid, "Acme", {"ats": [{"type": "lever", "identifiant": "acme"}]})
    _entreprise(uid, "Acme Co", {"ats": [{"type": "greenhouse", "identifiant": "acmeco"}]})
    ajouter_candidature(uid, {"id": "FT9", "titre": "Stagiaire administrateur systèmes", "entreprise": "Acme Co",
                              "lieu": "92 - Nanterre", "source": "France Travail"}, mode="stage")
    pauses = []
    monkeypatch.setattr(ats.time, "sleep", pauses.append)
    journal = []
    n = sources_complementaires.rechercher(uid, "stage", {"recherche": {"sources": ["ats"]}}, reste=10,
                                           log=journal.append, session=FauxATS(FAUX))
    assert n == 1 and pauses                                 # Greenhouse : doublon de FT9
    sources = sorted(o["source"] for o in lire_candidatures(uid, mode="stage"))
    assert sources == ["France Travail", "Site carrières (Lever)"]
    assert any("1 doublons de France Travail écartés" in l for l in journal)


def test_detection_par_la_recherche_d_emails():
    """La recherche d'emails note le logiciel nommé par une page lue ou un lien « recrutement »."""
    from spontanees.recherche_emails import _ats_des_pages
    liens = ({"recrutement": ["https://boards.greenhouse.io/acmeco"]}, {"recrutement": []})
    assert [a["identifiant"] for a in _ats_des_pages({"https://acme.fr": "<html></html>"}, liens)] == ["acmeco"]


def test_job_pas_d_apres_un_mot_isole_du_texte():
    from shared.sources_offres import offre_du_mode
    assert not offre_du_mode("Expert Observabilité", "Nos équipes accueillent des étudiants.", "CDI", "job")
    assert offre_du_mode("Expert Observabilité", "Poste à temps partiel.", "CDI", "job")
    assert offre_du_mode("Équipier", "", "Part-time", "job")
    assert not offre_du_mode("Stagiaire vendeur", "temps partiel", "", "job")
