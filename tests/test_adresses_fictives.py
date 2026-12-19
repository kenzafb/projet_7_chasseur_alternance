"""Adresses d'exemple (D291) : « johnedoe@gmail.com », lue sur un site, était
partie avec une vraie candidature (Vinci Construction SI, n° 118). Écartées
même sur le domaine du site ; dans le doute, à valider à la main ; jamais
un nom de famille réel. Script qui annule un tel envoi, lecture seule par
défaut."""

import pytest
from sqlalchemy import select

import shared.validation_emails as ve
import spontanees.envoi as envoyeur
from boite import relances
from database.connexion import SessionLocal
from database.entreprises_db import lire_entreprises, lire_entreprises_envoyees, sauvegarder_enrichissement
from database.models import Entreprise, EntrepriseMode, Envoi, EtatAdresse, HistoriqueStatut, Relance, ReponseMail
from scripts import annuler_envoi_fictif as script
from shared.adresses_fictives import CERTAINE, DOUTE, fictive
from shared.destinataire import choisir
from tests.test_boite import entreprise, boite  # noqa: F401  (fixture)
from tests.test_boite_suivi import IL_Y_A_20J

SITE = "acme.fr"
FAUX = "johnedoe@gmail.com"


# ─── Reconnaissance ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("adresse", [
    FAUX, "john.doe@acme.fr", "johndoe@acme.fr", "john_doe2@acme.fr", "j.doe@acme.fr", "jane.doe@acme.fr",
    "jean.dupont@acme.fr", "jeanne-dupond@acme.fr", "marie.dupont@acme.fr",
    "votre.nom@acme.fr", "votrenom@acme.fr", "nom.prenom@acme.fr", "prenom.nom@acme.fr", "p.nom@acme.fr",
    "prenom@acme.fr", "firstname.lastname@acme.com", "your.name@acme.com", "your.email@acme.com",
    "monadresse@acme.fr", "exemple@acme.fr", "example@acme.fr", "test@acme.fr", "test2@acme.fr", "xxx@acme.fr",
    "contact@example.com", "rh@exemple.fr", "rh@iut.exemple.fr", "rh@votre-societe.com", "rh@domaine.fr",
    "contact@acme.test", "contact@acme.invalid",
])
def test_adresses_d_exemple_certaines(adresse):
    assert fictive(adresse) == CERTAINE


@pytest.mark.parametrize("adresse", [
    "rh.test@acme.fr", "contact.exemple@acme.fr", "doe@acme.fr", "demo@acme.fr", "contact@test.io",
])
def test_dans_le_doute(adresse):
    assert fictive(adresse) == DOUTE


@pytest.mark.parametrize("adresse", [
    "dupont@acme.fr", "claire.dupont@acme.fr", "p.dupont@acme.fr", "pierre.dupont@acme.fr",
    "jean.martin@acme.fr", "julien.testard@acme.fr", "contact@test-entreprise.fr", "rh@test-entreprise.fr",
    "contact@societe-exemple.fr", "f.l@acme.fr", "mail@cabinet.fr", "recrutement@acme.fr", "john@acme.fr",
    "contact@doe-avocats.fr", "nomade@acme.fr",
])
def test_vraies_adresses_jamais_prises_pour_des_exemples(adresse):
    """Faux positifs : une vraie personne peut s'appeler Dupont, et
    contact@test-entreprise.fr est valide."""
    assert fictive(adresse) == ""


# ─── Validation ───────────────────────────────────────────────────────────────
def test_ecartee_meme_sur_le_domaine_du_site():
    assert ve.classer("john.doe@acme.fr", SITE, True)[0] == ve.ECARTE       # déjà dans la liste d'exclusion
    assert ve.classer("johnedoe@acme.fr", SITE, True) == (ve.ECARTE, ve.RAISON_FICTIVE)
    assert ve.classer(FAUX, SITE, True) == (ve.ECARTE, ve.RAISON_FICTIVE)
    assert ve.classer("rh.test@acme.fr", SITE, True) == (ve.DOUTEUX, ve.RAISON_FICTIVE_DOUTE)
    assert ve.classer("contact@test-entreprise.fr", "test-entreprise.fr", True)[0] == ve.VALIDE
    assert ve.classer("claire.dupont@acme.fr", SITE, True) == (ve.DOUTEUX, ve.RAISON_NOMINATIVE)


def test_dans_le_doute_jamais_jugee_par_l_ia(ia):
    ia.reponse = '{"valides": ["rh.test@acme.fr"], "meilleur_contact": "rh.test@acme.fr"}'
    tri = ve.trier(["rh.test@acme.fr"], SITE, verifie=True, texte="Écrire à rh.test@acme.fr")
    assert tri["valides"] == [] and tri["douteux"] == ["rh.test@acme.fr"] and ia.appels == []
    ia.reponse = '{"valides": ["johnedoe@acme.fr"], "meilleur_contact": "johnedoe@acme.fr"}'
    assert ve.avis_ia("ACME", SITE, ["johnedoe@acme.fr"], ["johnedoe@acme.fr"]) == ([], None)   # même soumise


@pytest.mark.parametrize("adresse, provenance, part", [
    ("john.doe@acme.fr", ve.IA, False), ("john.doe@acme.fr", ve.REGLE, False), ("john.doe@acme.fr", None, False),
    ("rh.test@acme.fr", ve.IA, False), ("john.doe@acme.fr", ve.MANUELLE, True), ("rh.test@acme.fr", ve.MANUELLE, True),
    ("claire.dupont@acme.fr", ve.IA, True), ("contact@acme.fr", ve.REGLE, True),
])
def test_jamais_envoyee_sans_validation_a_la_main(adresse, provenance, part):
    e = {"validation_emails": {adresse: provenance} if provenance else {}, "site_verifie": {"domaine": SITE}}
    assert (ve.refus_avant_envoi(adresse, e) is None) is part


def test_adresse_d_exemple_jamais_en_tete():
    c = choisir(["recrutement@acme.fr", "john.doe@acme.fr"], domaine_site=SITE)
    assert c["adresse"] == "recrutement@acme.fr"
    assert choisir(["john.doe@acme.fr", "contact@acme.fr"], domaine_site=SITE)["adresse"] == "contact@acme.fr"


# ─── Script : envoi parti à une adresse d'exemple ────────────────────────────
@pytest.fixture
def vinci(boite):  # noqa: F811
    """Cas réel : candidature de stage partie à une adresse d'exemple
    validée par l'IA, relance proposée."""
    uid, _, _ = boite
    eid, ids = entreprise(uid, "VINCI CONSTRUCTION SI", [FAUX], quand=IL_Y_A_20J)
    with SessionLocal() as db:
        e = db.get(Entreprise, eid)
        e.extra = {**(e.extra or {}), "validation_emails": {}, "emails_douteux": [FAUX], "emails_non_valides": True,
                   "site_verifie": {"url": "https://vinci-construction.fr", "domaine": "vinci-construction.fr",
                                    "preuve": "siren"}}
        db.add(Relance(user_id=uid, entreprise_id=eid, mode="stage", destinataire=FAUX, objet="Relance"))
        db.commit()
    return uid, eid, ids["stage"]


def _args(uid, eid, *autres, adresse=FAUX):
    return ["--utilisateur", str(uid), "--entreprise", str(eid), "--mode", "stage", "--adresse", adresse, *autres]


def _ligne(uid, eid):
    with SessionLocal() as db:
        m = db.scalars(select(EntrepriseMode).where(EntrepriseMode.entreprise_id == eid,
                                                    EntrepriseMode.mode == "stage")).one()
        return m.mail_envoye, m.mail_destinataires, m.statut_suivi


def test_script_affiche_sans_rien_ecrire(vinci):
    uid, eid, _ = vinci
    sortie = []
    assert script.main(_args(uid, eid), afficher_=sortie.append) == 0
    texte = "\n".join(sortie)
    assert "VINCI CONSTRUCTION SI" in texte and "notée invalide" in texte and "Lecture seule" in texte
    assert "1 relance(s) proposée(s) écartée(s)" in texte
    assert _ligne(uid, eid)[0] is True
    with SessionLocal() as db:
        assert db.scalars(select(EtatAdresse)).all() == []


def test_script_applique(vinci, monkeypatch):
    uid, eid, message_id = vinci
    import remettre_a_zero
    monkeypatch.setattr(remettre_a_zero, "application_lancee", lambda base: [])
    assert script.main(_args(uid, eid, "--appliquer"), afficher_=lambda *_: None) == 0
    # Jamais vraiment contactée : plus comptée, plus de relance
    assert _ligne(uid, eid) == (False, [], "envoye")
    assert lire_entreprises_envoyees(uid, "stage") == []
    assert relances.eligibles(uid) == [] and relances.proposer(uid) == []
    with SessionLocal() as db:
        assert db.scalars(select(Relance.etat)).all() == ["ignoree"]
        (etat,) = db.scalars(select(EtatAdresse)).all()
        assert (etat.email, etat.etat, etat.raison) == (FAUX, "invalide", "fictive")
        # Trace de l'envoi gardée
        assert [v.message_id for v in db.scalars(select(Envoi))] == [message_id]
        (h,) = db.scalars(select(HistoriqueStatut)).all()
        assert (h.ancien, h.nouveau, h.source) == ("envoye", "non_envoye", "correction")
        extra = db.get(Entreprise, eid).extra
    assert FAUX not in extra["emails_douteux"]                          # invalide, plus « à valider »
    (trace,) = extra["envois_annules"]
    assert trace["adresses"] == [FAUX] and trace["raison"] == "adresse d'exemple" and trace["message_ids"] == [message_id]
    # Recontactable dès qu'une bonne adresse est trouvée
    assert envoyeur.pretes(uid, "stage") == []
    e = lire_entreprises(uid, "stage")[0]
    e.update(emails_trouves=[FAUX, "recrutement@vinci-construction.fr"],
             validation_emails={"recrutement@vinci-construction.fr": ve.REGLE})
    sauvegarder_enrichissement(uid, [e])
    (prete,) = envoyeur.pretes(uid, "stage")
    assert prete["id"] == eid and prete["adresses"] == ["recrutement@vinci-construction.fr"]
    # Une seconde fois : rien à annuler
    assert script.main(_args(uid, eid, "--appliquer"), afficher_=lambda *_: None) == 1


@pytest.mark.parametrize("cas, message", [
    ("vraie", "n'est pas une adresse d'exemple"),
    ("reponse", "réponse(s) humaine(s)"),
    ("autre_destinataire", "aussi partie à"),
])
def test_script_refuse(vinci, cas, message):
    uid, eid, _ = vinci
    adresse = FAUX
    with SessionLocal() as db:
        m = db.scalars(select(EntrepriseMode).where(EntrepriseMode.entreprise_id == eid)).one()
        if cas == "vraie":
            adresse = "rh@vinci-construction.fr"
            m.mail_destinataires = [adresse]
        elif cas == "reponse":
            from datetime import datetime, timezone
            db.add(ReponseMail(user_id=uid, message_id="<r@x>", entreprise_id=eid, mode="stage",
                               recu_le=datetime.now(timezone.utc), type="humaine"))
        else:
            m.mail_destinataires = [FAUX, "rh@vinci-construction.fr"]
        db.commit()
    sortie = []
    assert script.main(_args(uid, eid, adresse=adresse), afficher_=sortie.append) == 1
    assert message in sortie[-1] and _ligne(uid, eid)[0] is True


def test_script_appliquer_refuse_si_l_application_tourne(vinci, monkeypatch):
    uid, eid, _ = vinci
    import remettre_a_zero
    monkeypatch.setattr(remettre_a_zero, "application_lancee", lambda base: ["processus 1 : uvicorn main:app"])
    sortie = []
    assert script.main(_args(uid, eid, "--appliquer"), afficher_=sortie.append) == 1
    assert "arrête les services" in sortie[-1] and _ligne(uid, eid)[0] is True
