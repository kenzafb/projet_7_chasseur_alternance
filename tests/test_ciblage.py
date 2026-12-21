"""D292 : adresses régionales, étrangères ou techniques jamais visées
d'office ; relances vers la meilleure adresse ; accusés des plateformes de
recrutement ; rappel de 18 h repris au retour du réseau ; scripts
retirer_de_la_liste et reclasser_accuses."""

from datetime import date, datetime, timezone

import pytest
from sqlalchemy import select

import shared.validation_emails as ve
import spontanees.envoi as envoyeur
from boite import relances, tri
from database.connexion import SessionLocal
from database.entreprises_db import lire_entreprises, sauvegarder_enrichissement
from database.models import Entreprise, EntrepriseMode, HistoriqueStatut, JourneeEnvoi, Relance, ReponseMail
from scripts import reclasser_accuses, retirer_de_la_liste
from shared import programmation as P
from shared.destinataire import choisir, cle_de_rang, reservee
from tests.test_boite import MAINTENANT, boite, entreprise, faire, mail, statut  # noqa: F401  (fixture)
from tests.test_boite_suivi import IL_Y_A_20J, suivi  # noqa: F401  (fixture)
from tests.test_envoyeur import entreprises
from tests.test_programmation import a


# ─── Adresses réservées ───────────────────────────────────────────────────────
@pytest.mark.parametrize("adresse", [
    "contactasia@henner.com", "benelux@generixgroup.com", "benelux@acme.fr", "strasbourg@unofi.fr", "dijon@unofi.fr",
    "contact.larochelle@oteis.fr", "la-rochelle@acme.fr", "vienna@planisware.com", "contact.london@acme.com",
    "contactlyon@acme.fr", "recrutement-toulouse@infotel.com", "infofi@cnp.fr", "compta@acme.fr", "webmaster@acme.fr",
    "support@acme.fr", "gmc.geneve@henner.com"])
def test_reservees(adresse):
    assert reservee(adresse)


@pytest.mark.parametrize("adresse", [
    "contact@acme.fr", "accueil@spirit.net", "info@acme.com", "rh@acme.com", "contact-fr@contentsquare.com",
    "paris-ile-de-france@unofi.fr", "contact.paris@acme.com", "nanterre@europ-net.com", "contactus@acme.com",
    "administration@acme.fr", "information@acme.fr", "claire.dupont@acme.fr", "recrutement.finance@acme.fr",
    "relationsentreprises@supbiotech.fr", "contact@lyon-gestion.fr", "infos@acme.fr"])
def test_pas_reservees(adresse):
    assert not reservee(adresse)


def test_jamais_en_tete_ni_en_secours():
    regionale, contact = "recrutement.lyon@acme.fr", "gerant@acme.fr"
    assert cle_de_rang(contact, "acme.fr") < cle_de_rang(regionale, "acme.fr")
    choix = choisir([regionale, contact], domaine_site="acme.fr")
    assert choix["adresse"] == contact and choix["secours"] == [] and choix["ecartees"][0][0] == regionale
    # Décision à la main : gardée
    assert choisir([regionale], permises={regionale})["adresse"] == regionale
    assert choisir([regionale, contact], choisie=regionale)["adresse"] == regionale


@pytest.mark.parametrize("adresse", ["strasbourg@ent0.fr", "contactasia@ent0.fr", "infofi@ent0.fr", "jobs.zambia@ent0.com"])
def test_seule_adresse_a_valider_puis_part_validee_a_la_main(utilisateur, adresse):
    _, uid = utilisateur("a@test.fr")
    entreprises(uid, 1)
    (e,) = lire_entreprises(uid)
    e.update(emails_trouves=[adresse], validation_emails={adresse: ve.IA})
    sauvegarder_enrichissement(uid, [e])
    (e,) = lire_entreprises(uid)
    assert ve.emails_douteux(e) == [adresse] and ve.emails_valides(e) == []
    assert envoyeur.pretes(uid, "alternance") == []
    e["validation_emails"] = {adresse: ve.MANUELLE}
    sauvegarder_enrichissement(uid, [e])
    (prete,) = envoyeur.pretes(uid, "alternance")
    assert prete["adresses"] == [adresse]


def test_pas_a_valider_si_une_autre_adresse_convient():
    e = {"emails_trouves": ["strasbourg@acme.fr", "contact@acme.fr"], "emails_douteux": [],
         "validation_emails": {"strasbourg@acme.fr": ve.IA, "contact@acme.fr": ve.REGLE}}
    assert ve.emails_douteux(e) == []
    assert envoyeur.adresses_nouvelles({**e, "_extra": e}, set()) == ["contact@acme.fr"]


# ─── Relances ─────────────────────────────────────────────────────────────────
GENERIX = ["contact_romania@generix.com", "contact@generix.com", "info-italia@generix.com", "benelux@generix.com"]


def _relance(uid):
    with SessionLocal() as db:
        return db.scalars(select(Relance).where(Relance.user_id == uid)).one()


def test_relance_vers_la_meilleure_adresse(suivi):  # noqa: F811
    uid, *_ = suivi
    entreprise(uid, "GENERIX", GENERIX, quand=IL_Y_A_20J)
    relances.proposer(uid, MAINTENANT)
    assert _relance(uid).destinataire == "contact@generix.com"


def test_relance_deja_proposee_remise_a_la_meilleure_adresse(suivi, smtp_simule):  # noqa: F811
    uid, *_ = suivi
    entreprise(uid, "IT LINK", ["contact.dpo@itlink.fr", "info@itlink.fr", "wmaster@itlink.fr"], quand=IL_Y_A_20J)
    relances.proposer(uid, MAINTENANT)
    with SessionLocal() as db:                       # proposée avant D292
        db.scalars(select(Relance)).one().destinataire = "wmaster@itlink.fr"
        db.commit()
    (x,) = relances.a_programmer(uid, "stage", MAINTENANT)
    assert x["adresses"] == ["info@itlink.fr"] and _relance(uid).destinataire == "info@itlink.fr"


def test_relance_jamais_vers_une_seule_adresse_reservee(suivi):  # noqa: F811
    uid, *_ = suivi
    eid, _ = entreprise(uid, "HENNER", ["contactasia@henner.com"], quand=IL_Y_A_20J)
    assert relances.proposer(uid, MAINTENANT) == []
    with SessionLocal() as db:
        e = db.get(Entreprise, eid)
        m = db.scalars(select(EntrepriseMode).where(EntrepriseMode.entreprise_id == eid)).one()
        assert relances.motif(db, uid, e, m, MAINTENANT.date()) == relances.RAISON_ADRESSE_RESERVEE
        e.extra = {**(e.extra or {}), "validation_emails": {"contactasia@henner.com": ve.MANUELLE}}
        db.commit()
    assert len(relances.proposer(uid, MAINTENANT)) == 1


# ─── Accusés des plateformes ──────────────────────────────────────────────────
OBJET = "Devoteam N Platform France - Thank you for applying for the position of Stage ServiceNow H/F"
DEVOTEAM = ("Dear Kenza,&nbsp;\nThank you for submitting your application for the position of Stage ServiceNow H/F.&nbsp;\n"
            "We will review your application and contact you within 5 days: keep your phone close by!\n"
            "To continue to discover the Devoteam group, do not hesitate to visit our sites.\n\n"
            "Accéder à ma candidature: https://link.recruitment.devoteam.com/c/eJinterviewxsupport\n\n"
            "Si vous ne vous attendiez pas à recevoir ce message, vous pouvez signaler toute activité suspecte à "
            "SmartRecruiters, An SAP company (contactsupport@smartrecruiters.com).")


def test_accuse_d_une_plateforme_reconnu_par_la_regle():
    assert tri.regle_accuse(DEVOTEAM).startswith("Dear Kenza")


@pytest.mark.parametrize("objet, texte, attendu", [
    (OBJET, "Your profile is now in our system. Accéder : https://jobs.acme.com/x", True),
    (OBJET, "Merci. Postulez sur notre site carrières : https://jobs.acme.com", False),
    (OBJET, "Unfortunately we will not move forward.", False),
    ("Re: Candidature spontanée", "Voici notre site : https://jobs.acme.com", False),
])
def test_accuse_par_l_objet(objet, texte, attendu):
    assert tri.accuse_par_objet(objet, texte) is attendu


def test_releve_accuse_devoteam_sans_action(suivi):  # noqa: F811
    uid, serveur, _ = suivi
    eid, ids = entreprise(uid, "Devoteam", ["contact@devoteam.com"])
    serveur.ajouter(mail("Devoteam <notification@devoteam.com>", OBJET, DEVOTEAM, repond_a=ids["stage"]))
    (d,) = faire(uid, serveur)["decisions"]
    assert d["categorie"] == "accuse" and d["actions"] == [] and not d["statut_vise"]
    assert statut(uid, eid) == "envoye"


def _devoteam_en_base(uid, eid, statut_avant="envoye", texte=DEVOTEAM):
    with SessionLocal() as db:
        action = {"type": "postuler", "valeur": "https://x", "faite": True, "etat": "fermee", "fermee_par": "bouton"}
        r = ReponseMail(user_id=uid, message_id="<d@x>", entreprise_id=eid, mode="stage", type="humaine", objet=OBJET,
                        recu_le=datetime.now(timezone.utc), categorie="redirection", etat="traitee", texte=texte,
                        actions=[action], statut_avant=statut_avant, statut_apres="a_repondre")
        db.add(r)
        db.flush()
        db.scalars(select(EntrepriseMode).where(EntrepriseMode.entreprise_id == eid)).one().statut_suivi = "a_repondre"
        db.add(HistoriqueStatut(user_id=uid, entreprise_id=eid, mode="stage", ancien="envoye", nouveau="a_repondre",
                                source="boite", reponse_id=r.id, le=datetime.now(timezone.utc)))
        db.commit()


def test_reclasser_affiche_puis_applique(suivi, monkeypatch):  # noqa: F811
    uid, *_ = suivi
    eid, _ = entreprise(uid, "Devoteam", ["contact@devoteam.com"])
    _devoteam_en_base(uid, eid)
    sortie, args = [], ["--utilisateur", str(uid)]
    assert reclasser_accuses.main(args, sortie.append) == 0
    assert "Devoteam" in sortie[0] and "Lecture seule" in sortie[-1] and statut(uid, eid) == "a_repondre"
    import remettre_a_zero
    monkeypatch.setattr(remettre_a_zero, "application_lancee", lambda base: ["processus 1"])
    assert reclasser_accuses.main([*args, "--appliquer"], sortie.append) == 1 and statut(uid, eid) == "a_repondre"
    monkeypatch.setattr(remettre_a_zero, "application_lancee", lambda base: [])
    assert reclasser_accuses.main([*args, "--appliquer"], sortie.append) == 0
    with SessionLocal() as db:
        r = db.scalars(select(ReponseMail)).one()
        assert (r.categorie, r.actions, r.statut_apres) == ("accuse", [], "")
    assert statut(uid, eid) == "envoye" and reclasser_accuses.a_reclasser(uid) == []


def test_reclasser_laisse_une_vraie_redirection(suivi):  # noqa: F811
    uid, *_ = suivi
    eid, _ = entreprise(uid, "Acme", ["contact@acme.fr"])
    _devoteam_en_base(uid, eid, texte="Merci. Postulez sur notre site carrières : https://jobs.acme.fr")
    assert reclasser_accuses.a_reclasser(uid) == []


# ─── Rappel de 18 h ───────────────────────────────────────────────────────────
class _Prog:
    def __init__(self):
        self.reseau = False

    def en_ligne(self):
        return self.reseau


def _planificateur(prog, rappel, journal=None):
    from shared import planificateur
    return planificateur.Planificateur(
        demarrer=lambda *x, **k: None, comptes=lambda: [1, 2], base_prete=lambda: True,
        journal=(journal if journal is not None else []).append, horloge=lambda: None, attendre=lambda s: False,
        programmation=prog, evenements=lambda u, j: None, matin=lambda *x: None, rappel=rappel, verification=object())


def test_rappel_repris_au_retour_du_reseau():
    from shared.evenements import RappelNonParti
    prog, partis, essais, journal = _Prog(), [], [], []

    def rappel(uid):
        essais.append(uid)
        if not prog.reseau:
            raise RappelNonParti
        partis.append(uid)
    p = _planificateur(prog, rappel, journal)
    for heure in ("18:00", "18:01", "19:37"):
        p._rappel_du_soir(a(heure))
    assert partis == [] and essais == [1, 2] and len(journal) == 2          # sans réseau : un seul essai
    prog.reseau = True
    for heure in ("19:38", "19:39", "21:59"):
        p._rappel_du_soir(a(heure))
    assert partis == [1, 2]                                                 # une seule fois


def test_rappel_abandonne_a_22_h():
    from shared.evenements import RappelNonParti
    prog, essais = _Prog(), []

    def rappel(uid):
        essais.append(uid)
        raise RappelNonParti
    p = _planificateur(prog, rappel)
    p._rappel_du_soir(a("18:00"))
    prog.reseau = True
    p._rappel_du_soir(a("22:00"))
    p._rappel_du_soir(a("07:30", date(2026, 12, 19)))
    assert essais == [1, 2] and not p.rappels_restants


@pytest.mark.parametrize("envoyees, sans_reponse, a_refaire", [(0, 1, True), (1, 1, False), (0, 0, False)])
def test_rappel_sait_qu_il_n_est_pas_parti(monkeypatch, envoyees, sans_reponse, a_refaire):
    from database import boite_db
    from shared import evenements
    from shared.notifications import Bilan
    monkeypatch.setattr(boite_db, "actions_ouvertes",
                        lambda uid: [{"type": "repondre", "entreprise": "Acme", "mode": "stage"}])

    def notifier(uid, n):
        return Bilan(envoyees=envoyees, sans_reponse=sans_reponse)
    if a_refaire:
        with pytest.raises(evenements.RappelNonParti):
            evenements.rappel(1, notifier=notifier)
    else:
        assert evenements.rappel(1, notifier=notifier) == 1


# ─── Retirer des mails validés ────────────────────────────────────────────────
@pytest.fixture
def reportes(utilisateur):
    _, uid = utilisateur("a@test.fr")
    entreprises(uid, 3)
    ids = [e["_id"] for e in lire_entreprises(uid)]
    with SessionLocal() as db:
        liste = [{"id": i, "adresses": [f"rh{n}@ent{n}.fr"], "valide": True, "essai": False} for n, i in enumerate(ids)]
        db.add(JourneeEnvoi(user_id=uid, mode="alternance", jour=date(2026, 12, 21), etat="terminee", liste=liste,
                            faits=[], pretes=3))
        db.commit()
    return uid, ids


def _reportes(uid):
    return [x["id"] for x in P.reportes(uid, "alternance", date(2026, 12, 22), False, 30)]


def test_retirer_affiche_puis_applique(reportes, monkeypatch):
    uid, ids = reportes
    sortie, args = [], ["--utilisateur", str(uid), "--entreprise", str(ids[1])]
    assert _reportes(uid) == ids
    assert retirer_de_la_liste.main(args, sortie.append) == 0
    assert "rh1@ent1.fr" in sortie[0] and "Resteraient en alternance : 2" in sortie[2] and _reportes(uid) == ids
    import remettre_a_zero
    monkeypatch.setattr(remettre_a_zero, "application_lancee", lambda base: ["processus 1"])
    assert retirer_de_la_liste.main([*args, "--appliquer"], sortie.append) == 1 and _reportes(uid) == ids
    monkeypatch.setattr(remettre_a_zero, "application_lancee", lambda base: [])
    assert retirer_de_la_liste.main([*args, "--appliquer"], sortie.append) == 0
    assert _reportes(uid) == [ids[0], ids[2]]
    e = next(e for e in lire_entreprises(uid) if e["_id"] == ids[1])
    assert not e.get("mail_envoye") and ve.emails_douteux(e) == ["rh1@ent1.fr"]      # pas contactée, à valider
    assert [x["id"] for x in envoyeur.pretes(uid, "alternance")] == [ids[0], ids[2]]
    assert retirer_de_la_liste.main([*args, "--appliquer"], sortie.append) == 0      # une seconde fois : rien
    assert any("déjà retirée" in x for x in sortie)


def test_retirer_d_une_liste_deja_reportee_au_lendemain(reportes, monkeypatch):
    uid, ids = reportes
    with SessionLocal() as db:
        db.add(JourneeEnvoi(user_id=uid, mode="alternance", jour=date(2026, 12, 22), etat="validee", faits=[], pretes=3,
                            liste=[{"id": i, "adresses": [f"rh{n}@ent{n}.fr"], "valide": True, "essai": False}
                                   for n, i in enumerate(ids)]))
        db.commit()
    import remettre_a_zero
    monkeypatch.setattr(remettre_a_zero, "application_lancee", lambda base: [])
    assert retirer_de_la_liste.main(["--utilisateur", str(uid), "--entreprise", str(ids[0]), "--appliquer"],
                                    lambda t: None) == 0
    with SessionLocal() as db:
        for j in db.scalars(select(JourneeEnvoi)):
            assert [x["id"] for x in j.liste] == ids[1:]


@pytest.mark.parametrize("cas", ["inconnue", "autre_compte", "contactee"])
def test_retirer_refuse(reportes, utilisateur, cas):
    uid, ids = reportes
    cible, compte = ids[0], uid
    if cas == "inconnue":
        cible = 99999
    elif cas == "autre_compte":
        _, compte = utilisateur("b@test.fr")
    else:
        with SessionLocal() as db:
            db.scalars(select(EntrepriseMode).where(EntrepriseMode.entreprise_id == cible)).one().mail_envoye = True
            db.commit()
    sortie = []
    assert retirer_de_la_liste.main(["--utilisateur", str(compte), "--entreprise", str(cible)], sortie.append) == 1
    assert sortie[-1].startswith("Refus")


