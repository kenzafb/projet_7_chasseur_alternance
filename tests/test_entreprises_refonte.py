"""Entreprises à contacter (D148) : plafonds dans les réglages avancés du
mode, repris quand le lancement n'en demande pas ; page en trois étapes."""

from routes.commun import limite_appliquee
from shared import config


def test_plafonds_des_entreprises_dans_les_reglages(utilisateur):
    client, uid = utilisateur("a@test.fr")
    r = client.post("/api/reglages", json={"entreprises": 10**6, "scrapees": 7, "mails": 999, "revalidations": 0}).json()
    assert (r["entreprises"], r["scrapees"], r["mails"], r["revalidations"]) == (5000, 7, 50, 1)
    # Sans valeur demandée : le réglage du mode, borné par ce qui est disponible
    assert limite_appliquee("scrapees", None, 100, user_id=uid, mode="alternance") == (7, "")
    assert limite_appliquee("scrapees", None, 3, user_id=uid, mode="alternance")[0] == 3
    assert limite_appliquee("scrapees", None, 100, user_id=uid, mode="stage")[0] == config.LIMITES_LANCEMENT["scrapees"]["defaut"]
    # Une valeur demandée l'emporte
    assert limite_appliquee("scrapees", 12, 100, user_id=uid, mode="alternance")[0] == 12


def test_page_en_trois_etapes(utilisateur):
    client, _ = utilisateur("a@test.fr")
    page = client.get("/alternance").text
    debut = page.index('data-page-content="spontanees"')
    entreprises = page[debut:page.index("</section>\n", page.index('data-par-source', debut))]
    for texte in ("Trouver des entreprises", "Trouver leurs emails", "Envoyer ta candidature", "Prêtes à envoyer",
                  "Via La Bonne Alternance", "Sans contact", "déjà contactées : voir dans Candidatures"):
        assert texte in entreprises, texte
    # D286 : un seul bouton de recherche visible, étapes et filtres repliés, plus d'onglet « Déjà contactées »
    assert 'data-filter="faites"' not in entreprises and 'href="#candidatures"' in entreprises
    assert entreprises.index("data-etapes-replie") < entreprises.index('data-step="fetch"')
    assert "<summary>Filtrer et trier</summary>" in entreprises
    assert "data-limite=" not in entreprises            # les plafonds sont dans Paramètres
    assert 'data-reglage="mails"' in page and "Scraper" not in entreprises
    # D287 : « Prêtes à envoyer » d'abord, avec l'envoi dans la même carte ; la recherche dessous, sur le mode
    # en cours, les autres modes repliés
    liste = entreprises[entreprises.index('class="ent-liste"'):entreprises.index('data-campagne-bloc')]
    assert 'data-step="envoyer"' in liste and 'data-sp-bouton="envoyer"' in liste
    assert entreprises.index('data-filter="pretes"') < entreprises.index('id="recherche-auto-titre"')
    recherche = entreprises[entreprises.index("data-campagne-bloc"):]
    assert '<input type="checkbox" data-campagne-mode value="alternance" checked hidden>' in recherche
    autres = recherche[recherche.index("recherche-auto__autres"):recherche.index("</details>", recherche.index("recherche-auto__autres"))]
    assert 'value="stage"' in autres and 'value="job"' in autres and 'value="alternance"' not in autres


def test_postule_ailleurs_dans_candidatures(utilisateur):
    """D286 : « J'ai postulé ailleurs » quitte les lignes d'Entreprises à
    contacter pour Candidatures, qui liste les entreprises pas encore contactées."""
    from pathlib import Path
    from database.entreprises_db import ajouter_entreprises
    client, uid = utilisateur("a@test.fr")
    ajouter_entreprises(uid, [{"siret": "12345678900011", "nom": "ZETA", "ville": "Paris"},
                              {"siret": "98765432100022", "nom": "ALPHA", "ville": "Massy"}], mode="alternance")
    noms = client.get("/api/spontanees/non_contactees").json()["entreprises"]
    assert [x["nom"] for x in noms] == ["ALPHA", "ZETA"]
    assert client.post("/api/spontanees/postule", json={"id": noms[0]["id"], "date": ""}).status_code == 200
    assert [x["nom"] for x in client.get("/api/spontanees/non_contactees").json()["entreprises"]] == ["ZETA"]
    assert client.get("/api/spontanees/non_contactees?mode=stage").json()["entreprises"] == []
    page = client.get("/alternance").text
    suivi = page[page.index('data-page-content="candidatures"'):]
    assert "data-ailleurs" in suivi and "J'ai postulé ailleurs" in suivi
    js = (Path(__file__).resolve().parent.parent / "static/js/spontanees.js").read_text(encoding="utf-8")
    assert "data-postule=" not in js and "postuleAilleurs" not in js
