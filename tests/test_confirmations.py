"""Accusés de réception de candidature (D269) : motifs d'objet figés,
exclusions, extraction de l'entreprise, du poste et du mode. Les objets
viennent de la mesure en lecture seule du 10 décembre 2026 (noms des
personnes changés)."""

import pytest

from boite import confirmations as c


@pytest.mark.parametrize("objet", [
    "Votre candidature au poste d'Alternant QA - DIPTICK",
    "Votre candidature sur l'offre Enedis 2026-167184",
    "INSERM : Votre candidature au poste de Apprentissage Gestionnaire d'application métier - H/F",
    "Recrutement Carrefour : votre candidature",
    'BPCE - Votre candidature pour le poste "Alternance – Développeur Java F/H - Paris - BPCE05882"',
    "Merci pour votre candidature chez OHana Entreprise",
    "Votre candidature spontanée – IWF",
    "Nous avons bien reçu votre candidature",
    "Candidature bien reçue",
    "Accusé de réception de votre candidature",
    "Thank you for applying",
    "Your application to Doctolib",
    # Suites élargies : elles prouvent aussi une candidature
    "Suite à votre candidature au poste de Alternance - Product Owner F/H",
    "Kenza x Lucca : Retour sur votre candidature spontanée",
    "À propos de votre candidature",
    "An update on your application from Idylliq",
    "Réponse à votre candidature",
])
def test_objets_proposes(objet):
    assert c.ressemble_a_un_accuse(objet), objet


@pytest.mark.parametrize("objet,raison", [
    ("Re: Candidature alternance DevOps / Sysadmin — septembre 2026", "réponse dans un fil"),
    ("RE: Votre candidature au poste d'Alternant QA - DIPTICK", "réponse dans un fil"),
    ("TR: votre candidature", "réponse dans un fil"),
    ("Veuillez confirmer votre adresse mail pour finaliser votre candidature", "vérification d'adresse ou de compte"),
    ("Confirmez votre adresse e-mail", "vérification d'adresse ou de compte"),
    ("Alerte emploi : 12 nouvelles offres pour votre candidature", "alerte d'offres ou newsletter"),
    ("Jobs for you based on your application", "alerte d'offres ou newsletter"),
    ("votre candidature en BUT2 info à l'IUT de Villetaneuse", "admission ou inscription scolaire"),
    ("Votre dossier d'inscription : votre candidature", "admission ou inscription scolaire"),
    ("Parcoursup : votre candidature", "admission ou inscription scolaire"),
    ("eCandidat - votre candidature en master", "admission ou inscription scolaire"),
    ("Admission : votre candidature", "admission ou inscription scolaire"),
    ("Complétez votre candidature", "candidature à compléter"),
    ("Finish your application", "candidature à compléter"),
])
def test_objets_ecartes(objet, raison):
    assert c.raison_exclusion(objet) == raison
    assert not c.ressemble_a_un_accuse(objet)


@pytest.mark.parametrize("objet", [
    "Réponse automatique : Candidature alternance DevOps",
    "Candidature alternance DevOps / Sysadmin — septembre 2026",
    "Accusé de réception de votre demande RGPD",
    "Nouvelle offre : développeur Python",
])
def test_objets_sans_motif(objet):
    assert not c.ressemble_a_un_accuse(objet)


@pytest.mark.parametrize("nom,adresse,objet,entreprise,source", [
    # Les trois cas mal extraits par la mesure
    ("Laure GUÉRIN", "laure.guerin@diptick.fr", "Votre candidature au poste d'Alternant QA - DIPTICK", "DIPTICK", "objet"),
    ("Laure GUÉRIN", "laure.guerin@diptick.fr", "Votre candidature", "diptick", "domaine"),
    ("", "noreply@talent.icims.eu", "Recrutement Carrefour : votre candidature", "Carrefour", "objet"),
    ("Lucian Martin", "lucian.martin@gmail.com", "Votre candidature", "", ""),
    # Les autres
    ("INSERM", "noreply@softy.pro", "INSERM : Votre candidature au poste de Apprentissage", "INSERM", "objet"),
    ("JOIN", "noreply@join.com", "Merci pour votre candidature chez OHana Entreprise", "OHana Entreprise", "objet"),
    ("", "x@talent-soft.com", "Votre candidature sur l'offre Enedis 2026-167184", "Enedis", "objet"),
    ("Saint-Gobain", "noreply@saint-gobain.recruitmail.com", "Votre candidature", "Saint-Gobain", "expéditeur"),
    ("noreply", "noreply@saint-gobain.recruitmail.com", "Votre candidature", "saint-gobain", "sous-domaine"),
    ("Eiffage via Workday", "noreply@myworkday.com", "Thank you for applying", "Eiffage", "expéditeur"),
    ("Workday", "eiffage@myworkday.com", "Thank you for applying", "eiffage", "adresse"),
    ("Indeed", "x@indeedemail.com", "Candidature envoyée", "", ""),
    ("Lucca", "noreply@ilucca.net", "Kenza x Lucca : Retour sur votre candidature spontanée", "Lucca", "objet"),
    ("Valophis", "rh@cap-carriere.groupevalophis.fr", "Votre candidature", "Valophis", "expéditeur"),
    ("", "rh@nrj.fr", "Votre candidature sur le poste AUDIOAD042026", "nrj", "domaine"),
    ("Paul", "paul@delta.fr", "Re: Candidature alternance DevOps", "delta", "domaine"),
    ("", "a@iwf.werecruit.io", "Votre candidature spontanée – IWF", "IWF", "objet"),
])
def test_entreprise(nom, adresse, objet, entreprise, source):
    assert c.entreprise(nom, adresse, objet) == (entreprise, source)


@pytest.mark.parametrize("objet,poste", [
    ("INSERM : Votre candidature au poste de Apprentissage Gestionnaire d'application métier - H/F",
     "Apprentissage Gestionnaire d'application métier"),
    ('BPCE - Votre candidature pour le poste "Alternance – Développeur Java F/H - Paris - BPCE05882"',
     "Alternance – Développeur Java F/H - Paris"),
    ("Votre candidature pour le poste Alternance – Informaticien régional F/H - JR2026-3195 au sein d'Eiffage",
     "Alternance – Informaticien régional F/H"),
    ("Votre candidature : Alternance - Technicien support", "Alternance – Technicien support"),
    ("Votre candidature pour Développeur Python chez Doctolib", "Développeur Python"),
    ('Suite à votre candidature à notre annonce "Apprenti en traitement de données satellitaires"',
     "Apprenti en traitement de données satellitaires"),
    ("Votre candidature sur l'offre Enedis 2026-167184", ""),              # référence seule
    ("Votre candidature sur le poste AUDIOAD042026", ""),                 # référence seule
    ("Votre candidature au poste de Candidature spontanée Infomil", ""),
    ("Merci pour votre candidature chez OHana Entreprise", ""),
])
def test_poste(objet, poste):
    assert c.poste(objet) == poste


@pytest.mark.parametrize("objet,mode", [
    ("Votre candidature au poste de Stage Développeur", "stage"),
    ("Thank you for applying to the internship", "stage"),
    ("Votre candidature au poste de Apprentissage Chargé de sécurité", "alternance"),
    ("Votre candidature au poste d'Alternant QA", "alternance"),
    ("Votre candidature au poste de Technicien support", "job"),
])
def test_mode(objet, mode):
    assert c.mode(objet) == mode


def test_plateformes_citees_dans_la_liste_figee():
    for nom in ("Workday", "Teamtailor", "Welcome to the Jungle", "SmartRecruiters", "Lever", "Greenhouse", "Indeed",
                "LinkedIn", "Recruitmail", "Softy", "Gestmax", "Werecruit", "JOIN", "Taleez", "Talentsoft"):
        assert nom in c.PLATEFORMES
    assert c.plateforme("x@wd3.myworkday.com") == "Workday"
    assert c.plateforme("rh@acme.fr") == ""
