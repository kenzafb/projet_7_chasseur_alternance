"""Catégorie « accusé de réception » du tri (D270) : règle puis IA ; ni
brouillon, ni action à faire, statut inchangé (« Envoyée »), libellé Gmail
« Accusé de réception », pas une réponse pour les relances ni les
statistiques ; mesure en lecture seule. Textes tirés des mails de la mesure
(OHana, Enedis, LATMOS, Diptick), noms changés."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from boite import libelles as L
from boite import tri
from database import boite_db
from database.connexion import SessionLocal
from database.models import ReponseMail
from tests.conftest import reponse_chat
from tests.test_boite import IL_Y_A_10J, MAINTENANT, boite, entreprise, faire, mail, statut  # noqa: F401

OHANA = ("Bonjour Kenza, merci d'avoir postulé au poste de Stage Développeur Logiciel (H/F) chez OHana Entreprise. "
         "Nous apprécions votre intérêt à rejoindre notre équipe. Notre équipe de recrutement examine actuellement "
         "votre candidature et vous contactera prochainement pour vous informer des prochaines étapes.")
ENEDIS = ("Bonjour, nous vous remercions pour votre candidature. Nous allons l'étudier avec la plus grande attention "
          "et nous ne manquerons pas de vous contacter si votre profil correspond à nos besoins.")
LATMOS = ("Bonjour Madame, Nous avons bien reçu votre candidature et vous en remercions. "
          "Êtes-vous toujours à la recherche d'une alternance ? Cordialement")
DIPTICK = ("Bonjour Kenza, je vous remercie pour l'intérêt que vous portez à notre offre. Je vous joins la fiche de "
           "poste complète. Si ce périmètre vous correspond, n'hésitez pas à me le confirmer par retour de mail.")
REFUS_APRES_ACCUSE = ("Nous avons bien reçu votre candidature. Malheureusement, nous ne pouvons pas y donner "
                      "une suite favorable.")
ENTRETIEN = "Nous avons bien reçu votre candidature. Pouvons-nous convenir d'un entretien jeudi ?"
# Réponses réelles de la mesure du 10/12 que la première version prenait pour des accusés
FONE = ("Merci pour votre message. Nous avons bien reçu votre CV, néanmoins, notre équipe est au complet et nous "
        "n'avons actuellement aucun poste à pourvoir dans ce domaine là. Nous vous souhaitons une bonne continuation.")
NEOSILVER = ("Nous avons bien reçu votre candidature spontanée pour une alternance en tant que DevOps. Nous ne recrutons "
             "pas sur votre fonction. Je vous souhaite une très bonne continuation dans vos recherches.")
ENIOKA = ("Je vous remercie pour votre candidature spontanée. Malheureusement, nous n'avons pas de poste à pourvoir en "
          "alternance. Je ne manquerai pas de revenir vers vous si nous avons une opportunité correspondant à votre profil.")
OKEIRO = ("Merci beaucoup pour votre candidature. Nous n'avons pas de recrutement en cours qui corresponde à votre "
          "profil actuellement. Mais, avec votre accord, nous aimerions garder votre candidature pour revenir vers vous.")
CORUM = ("Vous venez de prendre contact avec CORUM, nous accusons bonne réception de votre demande. "
         "Nos équipes vous recontacteront dans les meilleurs délais.")
SUPPORT = ("Pour faire suite à notre échange, je tiens à vous informer de la clôture de cette conversation. "
           "Si besoin, vous pouvez la rouvrir à tout moment en répondant à ce message.")
INFOMIL = ("Chez Infomil, nous traitons avec soin toutes les candidatures reçues. Votre candidature ne peut pas être "
           "retenue aujourd'hui pour ce poste, mais si nos besoins évoluent, nous ne manquerons pas de vous contacter.")
OHANA_LIGNES = ("Bonjour Kenza,\nNotre équipe de recrutement examine actuellement votre\ncandidature et vous contactera "
                "prochainement pour vous informer des\nprochaines étapes.\n\nL'équipe OHana")
ANGLAIS = "Thank you for applying to Acme. We have received your application and our team will review your application."


@pytest.mark.parametrize("texte,phrase", [
    (OHANA, "Notre équipe de recrutement examine actuellement votre candidature"),
    (ENEDIS, "nous ne manquerons pas de vous contacter"),
    (ANGLAIS, "Thank you for applying to Acme."),
    ("Votre candidature a bien été enregistrée.\nL'équipe RH", "Votre candidature a bien été enregistrée."),
    ("Nous accusons réception de votre candidature pour le poste de technicien.", "Nous accusons réception"),
])
def test_regle_accuse(texte, phrase):
    trouvee = tri.regle_accuse(texte)
    assert phrase in trouvee and tri.phrase_presente(trouvee, texte)


@pytest.mark.parametrize("texte", [LATMOS, DIPTICK, REFUS_APRES_ACCUSE, ENTRETIEN, FONE, NEOSILVER, ENIOKA, OKEIRO,
                                   CORUM, SUPPORT, INFOMIL, "Merci pour votre message.",
                                   "Unfortunately we received many applications.", ""])
def test_pas_un_simple_accuse(texte):
    assert tri.regle_accuse(texte) == ""


def test_phrase_entiere_malgre_les_retours_a_la_ligne():
    phrase = tri.regle_accuse(OHANA_LIGNES)
    assert phrase.endswith("Notre équipe de recrutement examine actuellement votre candidature et vous contactera "
                           "prochainement pour vous informer des prochaines étapes.")
    assert tri.phrase_presente(phrase, OHANA_LIGNES)


def test_regle_avant_l_ia_puis_ia_avec_la_categorie(ia):
    appels = []

    def repondre(corps):
        if "TEST DE DÉMARRAGE" in corps["messages"][-1]["content"]:
            return None
        appels.append(corps)
        return reponse_chat(json.dumps({"categorie": "accuse", "phrase": "Votre dossier de candidature suit son cours."}))
    ia.panne = repondre
    assert tri.trier(OHANA)["categorie"] == "accuse" and appels == []          # règle : pas d'IA
    r = tri.trier("Bonjour, votre dossier de candidature suit son cours. Bonne journée.")
    assert (r["categorie"], r["a_trier"], len(appels)) == ("accuse", "", 1)    # l'IA a la catégorie
    assert "- accuse : simple accusé de réception" in appels[0]["messages"][-1]["content"]


@pytest.mark.parametrize("texte,categorie", [(ENIOKA, "refus"), (OKEIRO, "refus"), (SUPPORT, "autre"),
                                             (CORUM, "autre")])   # Corum : ne parle d'aucune candidature
def test_accuse_de_l_ia_contredit_par_le_mail_retrie_sans_la_categorie(ia, texte, categorie):
    consignes = []

    def repondre(corps):
        contenu = corps["messages"][-1]["content"]
        if "TEST DE DÉMARRAGE" in contenu:
            return None
        consignes.append(contenu)
        phrase = texte.split(". ")[1].rstrip(".")
        return reponse_chat(json.dumps({"categorie": "accuse" if "- accuse" in contenu else categorie, "phrase": phrase}))
    ia.panne = repondre
    r = tri.trier(texte)
    assert (r["categorie"], r["a_trier"]) == (categorie, "")
    assert len(consignes) == 2 and "- accuse" in consignes[0] and "- accuse" not in consignes[1]


def test_accuse_de_l_ia_garde_s_il_parle_de_candidature(ia):
    consignes = []

    def repondre(corps):
        contenu = corps["messages"][-1]["content"]
        if "TEST DE DÉMARRAGE" in contenu:
            return None
        consignes.append(contenu)
        return reponse_chat(json.dumps({"categorie": "accuse", "phrase": "Votre dossier de candidature suit son cours"}))
    ia.panne = repondre
    r = tri.trier("Bonjour, votre dossier de candidature suit son cours. Bonne journée.")
    assert (r["categorie"], len(consignes)) == ("accuse", 1)


def test_releve_accuse_sans_brouillon_ni_action_ni_statut(boite):   # noqa: F811
    uid, serveur, ia = boite
    eid, ids = entreprise(uid, "Ohana", ["rh@ohana.fr"])
    serveur.ajouter(mail("RH <rh@ohana.fr>", "Re: candidature",
                         OHANA + "\nSuivez votre candidature sur https://ohana.fr/carrieres/suivi", repond_a=ids["stage"]))
    r = faire(uid, serveur)
    (d,) = r["decisions"]
    assert (d["categorie"], d["brouillon"], d["actions"], d["statut_vise"], d["etat"]) == ("accuse", "", [], None, "traitee")
    assert not any("Écris la réponse" in t for t in ia.recus)                 # aucun brouillon demandé
    boite_db.appliquer(uid, r["decisions"])
    assert statut(uid, eid) == "envoye"
    with SessionLocal() as db:
        rep = db.scalars(select(ReponseMail)).one()
        assert L.categorie_reponse(rep) == L.ACCUSE == "Accusé de réception"
        assert L.libelle("stage", L.categorie_reponse(rep)) == "Chasseur/Stage/Accusé de réception"
        from boite.a_traiter import demande_action
        assert not demande_action(rep)
    client = serveur.client
    client.mode = "stage"
    assert [x["categorie"] for x in client.get("/api/reponses", params={"categorie": "accuse"}).json()["reponses"]] == ["accuse"]


def test_accuse_ne_bloque_pas_la_relance_et_n_est_pas_une_reponse(boite):   # noqa: F811
    uid, serveur, _ = boite
    from boite import relances
    from database.statistiques_db import statistiques
    eid, ids = entreprise(uid, "Ohana", ["rh@ohana.fr"], quand=MAINTENANT - timedelta(days=30))
    serveur.ajouter(mail("rh@ohana.fr", "Re: candidature", ENEDIS, repond_a=ids["stage"], quand=IL_Y_A_10J))
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    from database.models import Entreprise, EntrepriseMode
    with SessionLocal() as db:
        e = db.get(Entreprise, eid)
        m = db.query(EntrepriseMode).filter_by(user_id=uid, entreprise_id=eid, mode="stage").first()
        assert relances.cas_de(db, uid, e, m).cas == "silence"        # D283 : simple accusé, relance après l'envoi
    s = statistiques(uid)["total"]
    assert (s["humaines"], s["automatiques"]) == (0, 1)


def test_proposition_externe_accuse_reste_envoyee():
    from boite.externes import trier
    assert trier(OHANA, True)["statut_propose"] == trier(ENEDIS, True)["statut_propose"] == "envoye"


def test_mesure_lecture_seule_et_plan(boite, tmp_path, capsys):   # noqa: F811
    uid, serveur, _ = boite
    from scripts import mesurer_accuses
    eid, ids = entreprise(uid, "Ohana", ["rh@ohana.fr"])
    serveur.ajouter(mail("rh@ohana.fr", "Re: candidature", ENEDIS, repond_a=ids["stage"]))
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    with SessionLocal() as db:   # enregistrée « positive » par l'ancien tri, texte effacé (comme l'archive)
        db.query(ReponseMail).update({ReponseMail.categorie: "positive", ReponseMail.texte: ""})
        db.commit()
    avant = {u: serveur.drapeaux(u) for u in serveur.uids()}
    m = mesurer_accuses.mesurer(uid, avec_ia=False, fabrique=serveur.fabrique)
    (r,) = m["reponses"]
    assert (r["source_texte"], r["categorie"], r["nouveau"]["categorie"]) == ("boîte", "positive", "accuse")
    assert m["drapeaux_inchanges"] and {u: serveur.drapeaux(u) for u in serveur.uids()} == avant
    with SessionLocal() as db:
        assert db.scalars(select(ReponseMail.categorie)).all() == ["positive"]   # rien de reclassé
