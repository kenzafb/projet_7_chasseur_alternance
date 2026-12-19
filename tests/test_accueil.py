"""Accueil d'un mode (D144, D286) : ce qui attend et l'avancement du
profil, propres à l'utilisateur et au mode."""

from database.candidatures_db import ajouter_candidature
from routes.accueil import date_en_lettres, phrase_du_mode, salutation


def _offre(uid, ref, score, verdict="bon", statut="nouveau", mode="alternance"):
    ajouter_candidature(uid, {"id": ref, "titre": f"Poste {ref}", "entreprise": f"Ent {ref}", "score": score,
                              "verdict": verdict, "statut": statut}, mode=mode)


def test_a_faire(utilisateur):
    client, uid = utilisateur("a@test.fr", prenom="Alice")
    _offre(uid, "B1", 8)
    _offre(uid, "B2", 6)
    _offre(uid, "M", 5)
    _offre(uid, "N", None, verdict="non_analysee")
    _offre(uid, "X", 9, statut="archive")                # écartée : ni à faire, ni à regarder
    client.post("/api/offre/postuler", json={"id": "M", "date": "2026-01-05"})   # une offre n'est jamais à relancer (D282)
    d = client.get("/api/accueil").json()
    assert d["prenom"] == "Alice" and d["salutation"] in ("Bonjour", "Bonsoir")
    offre, a_noter = d["a_faire"]
    assert offre["titre"] == "2 offres te correspondent bien" and offre["id"] == "B1"
    assert "Poste B1, notée 8/10" in offre["texte"] and offre["page"] == "offres"
    assert a_noter["genre"] == "a_noter" and a_noter["nombre"] == 1 and a_noter["titre"] == "1 nouvelle offre à noter"
    assert "en_bref" not in d                                         # « Ta recherche en bref » retirée (D286)
    assert d["profil"]["total"] == 5 and len(d["profil"]["parties"]) == 5


def test_relance_une_seule_regle_celle_de_l_envoi_programme():
    """D282 : la carte de l'accueil renvoie à la liste de l'envoi programmé,
    jamais à un mail écrit à la main ; même délai que l'envoi programmé."""
    from routes.accueil import _relances
    from shared import config
    assert _relances([{"statut": "envoye"}]) is None
    une = _relances([{"statut": "a_relancer", "id": "7", "entreprise": "Ent M", "date": "2026-01-05"}])
    assert une["titre"] == "Relance Ent M" and f"{config.RELANCE_JOURS} jours ouvrés" in une["texte"]
    assert "envoi programmé" in une["texte"] and "petit mail" not in une["texte"]
    deux = _relances([{"statut": "a_relancer", "id": str(i)} for i in range(2)])
    assert deux["titre"] == "2 candidatures à relancer" and "semaine" not in deux["texte"]


def test_isole_par_utilisateur_et_par_mode(utilisateur):
    _, a = utilisateur("a@test.fr")
    _offre(a, "A1", 9)
    _offre(a, "S1", 9, mode="stage")
    client_b, _ = utilisateur("b@test.fr")
    assert client_b.get("/api/accueil").json()["a_faire"] == []
    client_a, _ = utilisateur("c@test.fr")
    assert client_a.get("/api/accueil?mode=stage").json()["a_faire"] == []


def test_sans_ia_pas_de_notation_proposee(utilisateur, monkeypatch):
    from shared import config
    client, uid = utilisateur("a@test.fr")
    _offre(uid, "N", None, verdict="non_analysee")
    monkeypatch.setattr(config, "analyse_ia_active", lambda: False)
    assert client.get("/api/accueil").json()["a_faire"] == []


def test_salutation_dates_et_phrase():
    assert [salutation(h) for h in (4, 5, 17, 18)] == ["Bonsoir", "Bonjour", "Bonjour", "Bonsoir"]
    assert date_en_lettres("2027-02-08") == "8 février 2027"
    assert date_en_lettres("2027-04-01", annee=False) == "1er avril"
    assert date_en_lettres("n'importe quoi") == ""
    assert phrase_du_mode({"date_debut": "2027-02-08", "date_fin": "2027-04-18"}, "stage") == \
        "Ton stage : du 8 février au 18 avril 2027."
    assert phrase_du_mode({"recherche": {"disponibilite": "septembre 2027"}}, "alternance") == \
        "Ton alternance : à partir de septembre 2027."
    assert phrase_du_mode({}, "job") == ""


def test_ligne_candidatures_meme_calcul_que_a_faire(utilisateur, monkeypatch):
    """D286 : « Candidatures : N actions » vers l'onglet « À faire », avec le
    nombre de cet onglet (actions ouvertes du mode et faites ailleurs)."""
    import routes.accueil as A
    client, uid = utilisateur("a@test.fr")
    assert client.get("/api/accueil").json()["a_faire"] == []
    monkeypatch.setattr(A, "nombre_a_faire", lambda u, m: 12)
    (ligne,) = client.get("/api/accueil").json()["a_faire"]
    assert ligne["titre"] == "Candidatures : 12 actions" and ligne["page"] == "a-faire"
    monkeypatch.setattr(A, "nombre_a_faire", lambda u, m: 1)
    assert client.get("/api/accueil").json()["a_faire"][0]["titre"] == "Candidatures : 1 action"


def test_nombre_a_faire_comme_la_page(utilisateur, monkeypatch):
    import database.boite_db as B
    import database.externes_db as X
    from routes.reponses import nombre_a_faire
    monkeypatch.setattr(B, "actions_ouvertes", lambda u, m: [{}] * 9)
    monkeypatch.setattr(X, "lire_propositions", lambda u: {"propositions": [{}] * 3, "existantes": []})
    assert nombre_a_faire(1, "stage") == 12


def test_relances_seulement_si_envoi_programme_active(utilisateur, monkeypatch):
    import routes.accueil as A
    from shared import programmation
    client, uid = utilisateur("a@test.fr")
    monkeypatch.setattr(A, "lire_suivi", lambda u, m: [{"statut": "a_relancer", "id": "1"}, {"statut": "a_relancer", "id": "2"}])
    monkeypatch.setattr(programmation, "actifs", lambda: [])
    assert all(x["genre"] != "relance" for x in client.get("/api/accueil").json()["a_faire"])   # désactivé : rien
    monkeypatch.setattr(programmation, "actifs", lambda: [(uid, "alternance", {})])
    monkeypatch.setattr(programmation, "resume", lambda u, m: {"texte": "Envoi prêt.", "a_valider": False})
    assert any(x["genre"] == "relance" for x in client.get("/api/accueil").json()["a_faire"])


def test_carte_profil_sans_balise_brute():
    from shared.completude_profil import completude
    textes = " ".join(p["manque"] or "" for p in completude({}, "stage")["parties"])
    assert "{" not in textes
