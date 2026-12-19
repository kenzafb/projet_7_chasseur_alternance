"""Règle de relance par cas de réponse (D283)."""
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from boite import a_faire, relances
from boite import regle_relance as R
from database.connexion import SessionLocal
from database.models import Relance, ReponseMail
from shared.jours_ouvres import ecoules
from tests.test_boite import IL_Y_A_2J, MAINTENANT, entreprise
from tests.test_boite import boite  # noqa: F401  (fixture)
from tests.test_boite_suivi import IL_Y_A_20J, suivi  # noqa: F401  (fixture)

RECU = date(2026, 12, 10)


def rep(type_="humaine", categorie="autre", etat="traitee", texte="", actions=(), recu=RECU):
    return SimpleNamespace(type=type_, categorie=categorie, etat=etat, justification=texte, texte="",
                           actions=list(actions), recu_le=recu)


def cas(*reponses, statut="envoye", invalide=False):
    return R.calculer(statut, list(reponses), invalide, lambda d: d)


# ─── Cas ──────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("reponses, attendu", [
    ((), R.SILENCE),
    ((rep("automatique", ""),), R.SILENCE),                                         # accusé automatique
    ((rep(categorie="accuse", texte="Nous avons bien reçu votre candidature."),), R.SILENCE),
    ((rep(categorie="accuse", texte="Nous reviendrons vers vous ultérieurement."),), R.SILENCE),   # simple accusé
    ((rep(categorie="autre", texte="Votre candidature est actuellement à l'étude."),), R.ETUDE),
    ((rep(categorie="autre", texte="Nous avons transmis votre candidature au service RH."),), R.ETUDE),
    ((rep(categorie="accuse", texte="Votre candidature a été transmise à nos équipes."),), R.ETUDE),
    ((rep(categorie="refus", texte="Nous ne prenons pas de stagiaire en informatique."),), R.PAS_DE_STAGE),
    ((rep(categorie="refus", texte="Nous avons atteint notre capacité maximale d'accueil de stagiaires."),), R.PAS_DE_STAGE),
    ((rep(categorie="refus", texte="Nous ne pouvons donner une suite favorable."),), R.REFUS),
    ((rep(categorie="refus", texte="Pas de place, n'hésitez pas à nous recontacter."),), R.REFUS),   # sans période
    ((rep(categorie="refus", texte="Pas de place : recontactez-nous en septembre."),), R.REFUS),   # refus d'abord
    ((rep(categorie="autre", texte="Revenez vers nous plus tard."),), R.PLUS_TARD),
    ((rep("automatique", "", actions=[{"type": "postuler", "valeur": "https://x.fr"}]),), R.SITE),
    ((rep(categorie="redirection", actions=[{"type": "postuler", "valeur": "https://x.fr"}]),), R.SITE),
    ((rep(categorie="redirection", actions=[{"type": "ecrire", "valeur": "rh@x.fr"}]),), R.INCERTAIN),
    ((rep(categorie="refus", etat="a_trier", texte="Pas de suite."),), R.INCERTAIN),   # à trier : jamais
    ((rep(categorie="autre", texte="Merci de nouveau pour votre message."),), R.INCERTAIN),
    ((rep(categorie="positive", texte="Seriez-vous disponible jeudi ?"),), R.INCERTAIN),
    ((rep("bounce", ""),), R.INVALIDE),
])
def test_cas(reponses, attendu):
    assert cas(*reponses).cas == attendu


def test_statut_et_adresse():
    assert cas(statut="refus").cas == R.REFUS
    assert cas(statut="bounce").cas == R.INVALIDE and cas(invalide=True).cas == R.INVALIDE


# ─── Dates ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("texte, attendu", [
    ("Recontactez-nous en septembre.", date(2027, 9, 1)),
    ("N'hésitez pas à revenir vers nous à la rentrée.", date(2027, 9, 1)),
    ("Vous pourrez nous recontacter dans trois mois.", date(2027, 3, 1)),
    ("Revenez vers nous en 2027.", date(2027, 1, 4)),                    # 1er janvier férié, puis week-end
    ("Recontactez-nous à partir de mars 2027.", date(2027, 3, 1)),
    ("Votre stage du 8 février au 18 avril ne peut être accueilli.", None),   # date citée, pas de « plus tard »
    ("Nous vous recontacterons.", None),
    ("Nous vous recontacterons en septembre.", None),                    # eux, pas « revenez »
])
def test_periode(texte, attendu):
    assert R.periode(texte, RECU) == attendu


def test_jours_ouvres_apres_comme_ecoules():
    for d in (date(2026, 12, 10), date(2026, 12, 24), date(2027, 4, 30), date(2027, 5, 7)):
        assert ecoules(d, R.apres_ouvres(d, 10)) == 10 and ecoules(d, R.apres_ouvres(d, 10) - timedelta(days=1)) < 10


def test_dates_de_relance():
    envoi = date(2026, 11, 25)
    assert R.prevue_le(cas(), envoi, 10) == date(2026, 12, 9)
    etude = cas(rep(texte="Votre dossier est à l'étude."))
    assert R.prevue_le(etude, envoi, 10) == R.apres_ouvres(RECU, 10)               # après leur réponse
    assert R.prevue_le(cas(rep(texte="Revenez plus tard.")), envoi, 10) is None     # pas de période : aucune
    for c in (R.SITE, R.REFUS, R.PAS_DE_STAGE, R.INVALIDE, R.INCERTAIN):
        assert R.prevue_le(R.Cas(c), envoi, 10) is None


# ─── Avec la base ─────────────────────────────────────────────────────────────
def _repondre(uid, eid, texte, categorie="autre", type_="humaine", quand=IL_Y_A_2J, actions=()):
    with SessionLocal() as db:
        db.add(ReponseMail(user_id=uid, message_id=f"<{texte[:8]}{quand}@x.fr>", entreprise_id=eid, mode="stage",
                           recu_le=quand, type=type_, categorie=categorie, etat="traitee", justification=texte,
                           texte=texte, notifiee_le=quand, actions=list(actions)))
        db.commit()


def test_a_l_etude_relancee_dix_jours_ouvres_apres_leur_reponse(suivi):  # noqa: F811
    uid, _, ia = suivi
    eid, _ = entreprise(uid, "Gamma", ["rh@gamma.fr"], quand=IL_Y_A_20J)
    _repondre(uid, eid, "Votre candidature est actuellement à l'étude par nos équipes.")
    assert relances.eligibles(uid, maintenant=MAINTENANT) == []                   # avant D283 : jamais
    plus_tard = MAINTENANT + timedelta(days=20)
    (c,) = relances.eligibles(uid, maintenant=plus_tard)
    assert c["cas"] == R.ETUDE and "à l'étude" in c["extrait"]
    (n,) = relances.proposer(uid, maintenant=plus_tard)
    with SessionLocal() as db:
        texte = db.get(Relance, n["id"]).brouillon
    assert "Merci encore pour votre réponse" in texte and "Gamma" not in texte   # texte du cas (D285)


def test_relance_redigee_avant_leur_reponse_refaite_pour_le_nouveau_cas(suivi):  # noqa: F811
    uid, _, ia = suivi
    eid, _ = entreprise(uid, "Gamma", ["rh@gamma.fr"], quand=IL_Y_A_20J)
    (n,) = relances.proposer(uid, maintenant=MAINTENANT)
    assert [x["relance"] for x in relances.a_programmer(uid, "stage", maintenant=MAINTENANT)] == [n["id"]]
    with SessionLocal() as db:                                         # proposée hier, leur réponse ce matin
        db.get(Relance, n["id"]).propose_le = MAINTENANT - timedelta(days=1)
        db.commit()
    _repondre(uid, eid, "Nous avons transmis votre candidature au service concerné.", quand=MAINTENANT)
    assert relances.a_programmer(uid, "stage", maintenant=MAINTENANT) == []     # ancien texte : jamais proposé
    plus_tard = MAINTENANT + timedelta(days=20)
    (refaite,) = relances.proposer(uid, maintenant=plus_tard)
    assert refaite["id"] == n["id"] and refaite["cas"] == R.ETUDE                # une seule relance, refaite
    with SessionLocal() as db:
        assert db.query(Relance).count() == 1
    assert [x["relance"] for x in relances.a_programmer(uid, "stage", maintenant=plus_tard)] == [n["id"]]
    assert relances.proposer(uid, maintenant=plus_tard) == []


def test_relance_proposee_puis_redirection_vers_le_site_jamais_envoyee(suivi, smtp_simule):  # noqa: F811
    uid, _, _ = suivi
    eid, _ = entreprise(uid, "Gamma", ["rh@gamma.fr"], quand=IL_Y_A_20J)
    (n,) = relances.proposer(uid, maintenant=MAINTENANT)
    _repondre(uid, eid, "Postulez sur notre site.", categorie="", type_="automatique",
              actions=[a_faire.nouvelle("postuler", "https://jobs.gamma.fr", "<p@x.fr>", IL_Y_A_2J)])
    assert relances.a_programmer(uid, "stage", maintenant=MAINTENANT) == []
    from shared.erreurs import ErreurUtilisateur
    with pytest.raises(ErreurUtilisateur, match="site"):
        relances.envoyer(uid, n["id"], "Bonjour")
    with SessionLocal() as db:
        assert db.get(Relance, n["id"]).etat == "proposee"            # gardée en base, jamais proposée


def test_suivi_dit_le_cas_et_la_date(suivi):  # noqa: F811
    uid, serveur, _ = suivi
    eid, _ = entreprise(uid, "Gamma", ["rh@gamma.fr"], quand=IL_Y_A_20J)
    _repondre(uid, eid, "Pas de place pour le moment : recontactez-nous en septembre.")
    autre, _ = entreprise(uid, "Delta", ["rh@delta.fr"], quand=IL_Y_A_20J)
    _repondre(uid, autre, "Nous ne prenons pas de stagiaire.", categorie="refus")
    serveur.client.mode = "stage"
    lignes = {l["entreprise"]: l for l in serveur.client.get("/api/suivi").json() if l["type"] == "spontanee"}
    gamma, delta = lignes["Gamma"]["relance"], lignes["Delta"]["relance"]
    assert gamma["cas"] == R.PLUS_TARD and gamma["prevue_le"].endswith("-09-01")
    assert lignes["Gamma"]["statut"] == "envoye"                      # pas encore à relancer
    assert (delta["cas"], delta["prevue_le"]) == (R.PAS_DE_STAGE, "")


def test_interface_range_selon_le_cas():
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "static/js/candidatures.js").read_text(encoding="utf-8")
    assert '["refus", "pas_de_stage"].includes(casDe(c))) return "fini"' in js
    assert '"Postulé sur leur site"' in js and 'postuleSurLeSite(c)) return "attente"' in js
    assert '!["bounce", "relancee"].includes(v)' in js                 # offre : jamais « Relancée » à choisir
    assert "relance prévue ${quand}" in js and "Ils ont dit de revenir vers eux plus tard" in js


# ─── Un refus ou un « pas de stage » l'emporte toujours (D283) ───────────────
J1, J2, J3 = date(2026, 11, 26), date(2026, 11, 27), date(2026, 12, 2)


@pytest.mark.parametrize("reponses, attendu", [
    # accusé avant, absence après : le refus reste
    ((rep("automatique", "", recu=J1), rep(categorie="refus", texte="Pas de suite favorable.", recu=J2),
      rep("automatique", "", recu=J3)), R.REFUS),
    # « à l'étude » puis refus, ou refus puis « à l'étude » : refus
    ((rep(texte="Votre candidature est à l'étude.", recu=J1), rep(categorie="refus", texte="Non retenue.", recu=J2)),
     R.REFUS),
    ((rep(categorie="refus", texte="Non retenue.", recu=J1), rep(texte="Votre candidature est à l'étude.", recu=J2)),
     R.REFUS),
    # refus puis « revenez en septembre » : refus
    ((rep(categorie="refus", texte="Non retenue.", recu=J1), rep(texte="Recontactez-nous en septembre.", recu=J2)),
     R.REFUS),
    # refus puis lien vers leur site : refus (jamais « Postulé sur leur site »)
    ((rep(categorie="refus", texte="Non retenue.", recu=J1),
      rep(categorie="redirection", actions=[{"type": "postuler", "valeur": "https://x.fr"}], recu=J2)), R.REFUS),
    # « pas de stage » puis accusé, ou accusé puis « pas de stage »
    ((rep(categorie="refus", texte="Nous ne prenons pas de stagiaire.", recu=J1), rep("automatique", "", recu=J2)),
     R.PAS_DE_STAGE),
    ((rep(categorie="accuse", texte="Bien reçu.", recu=J1), rep(categorie="autre", texte="Pas de stage cette année.",
                                                                recu=J2)), R.PAS_DE_STAGE),
    # refus noté sur le statut seulement (à la main)
    ((rep("automatique", "", recu=J1),), "statut_refus"),
])
def test_refus_ou_pas_de_stage_l_emporte(reponses, attendu):
    if attendu == "statut_refus":
        assert cas(*reponses, statut="refus").cas == R.REFUS
        return
    c = cas(*reponses)
    assert c.cas == attendu and R.prevue_le(c, J1, 10) is None


def test_phrase_en_gras_ou_avec_un_lien_reconnue():
    from boite.tri import phrase_presente
    texte = ("Bonjour, après étude, nous ne sommes malheureusement pas en mesure de donner une suite favorable "
             "à votre demande. Avez-vous regardé nos offres <https://jobs.exemple.fr/x?utm_source=a&_gl=1*abc> ? "
             "Bonne journée.")
    assert phrase_presente("**Nous ne sommes malheureusement pas en mesure de donner une suite favorable.**", texte)
    assert phrase_presente("Avez-vous regardé nos offres <https://jobs.exemple.fr/x?utm_medium=b&_gl=2*zz> ?", texte)
    assert not phrase_presente("Merci de consulter https://a.fr/x", "Bonjour, autre chose https://a.fr/x")


# ─── Réponses « à trier » revérifiées (D283) ─────────────────────────────────
def _a_trier(uid, eid, categorie, justification, texte, actions=()):
    from database.boite_db import RAISON_JUSTIFICATION
    with SessionLocal() as db:
        r = ReponseMail(user_id=uid, message_id=f"<t{eid}{categorie}@x.fr>", entreprise_id=eid, mode="stage",
                        recu_le=IL_Y_A_2J, type="humaine", categorie=categorie, etat="a_trier",
                        raison_a_trier=RAISON_JUSTIFICATION, justification=justification, texte=texte,
                        notifiee_le=IL_Y_A_2J,
                        actions=[{**a_faire.nouvelle("verifier", "", f"<t{eid}@x.fr>", IL_Y_A_2J), "extraites": list(actions)}])
        db.add(r)
        db.commit()
        return r.id


def test_trancher_a_trier_affiche_puis_applique(suivi):  # noqa: F811
    from database.boite_db import trancher_a_trier
    from database.models import EntrepriseMode, HistoriqueStatut
    from tests.test_boite import statut
    uid, _, _ = suivi
    refus, _ = entreprise(uid, "Ciril", ["rh@ciril.fr"], quand=IL_Y_A_20J)
    site, _ = entreprise(uid, "Sfeir", ["rh@sfeir.fr"], quand=IL_Y_A_20J)
    poste, _ = entreprise(uid, "Poste", ["rh@poste.fr"], quand=IL_Y_A_20J)
    _a_trier(uid, refus, "refus", "**Nous ne pouvons pas donner une suite favorable à votre demande.**",
             "Bonjour, nous ne pouvons pas donner une suite favorable à votre demande. Cordialement")
    _a_trier(uid, site, "redirection", "**Consultez nos offres sur notre page Carrières.**",
             "Bonjour, consultez nos offres sur notre page Carrières : https://sfeir.fr/carrieres",
             [{"type": "lien", "valeur": "https://sfeir.fr/carrieres"}])
    _a_trier(uid, poste, "redirection", "**Pour joindre le service client, écrivez à client@poste.fr.**",
             "Pour joindre le service client, écrivez à client@poste.fr.", [{"type": "adresse", "valeur": "client@poste.fr"}])
    lignes = {x["entreprise"]: x for x in trancher_a_trier(uid)}
    assert (lignes["Ciril"]["decision"], lignes["Ciril"]["statut_apres"]) == ("refus", "refus")
    assert lignes["Sfeir"]["decision"].startswith("postuler") and lignes["Poste"]["decision"] == ""
    assert statut(uid, refus) == "envoye"                                     # lecture seule : rien d'écrit
    trancher_a_trier(uid, appliquer=True)
    assert statut(uid, refus) == "refus" and statut(uid, site) == "a_repondre" and statut(uid, poste) == "envoye"
    with SessionLocal() as db:
        etats = {r.entreprise_id: (r.etat, a_faire.action(r)["type"]) for r in db.query(ReponseMail)}
        assert etats[refus][0] == "traitee" and etats[site] == ("traitee", "postuler") and etats[poste][0] == "a_trier"
        assert db.query(HistoriqueStatut).filter_by(entreprise_id=refus, source="boite").count() == 1
        e, m = db.get(__import__("database.models", fromlist=["Entreprise"]).Entreprise, refus), \
            db.query(EntrepriseMode).filter_by(entreprise_id=refus).first()
        assert relances.cas_de(db, uid, e, m).cas == R.REFUS
    assert [x["decision"] for x in trancher_a_trier(uid) if x["decision"]] == []   # rien à refaire


# ─── Ordre des relances et 10 par jour (D283) ─────────────────────────────────
def test_relances_etude_d_abord_puis_les_plus_anciennes(suivi):  # noqa: F811
    uid, _, _ = suivi
    recente, _ = entreprise(uid, "Recente", ["rh@recente.fr"], quand=MAINTENANT - timedelta(days=20))
    ancienne, _ = entreprise(uid, "Ancienne", ["rh@ancienne.fr"], quand=MAINTENANT - timedelta(days=40))
    etude, _ = entreprise(uid, "Etude", ["rh@etude.fr"], quand=MAINTENANT - timedelta(days=10))
    _repondre(uid, etude, "Votre candidature est à l'étude.", quand=MAINTENANT - timedelta(days=30))
    with SessionLocal() as db:
        for eid in (recente, ancienne, etude):
            db.add(Relance(user_id=uid, entreprise_id=eid, mode="stage", destinataire="rh@x.fr", objet="Relance",
                           brouillon="Bonjour, relance.", etat="proposee", propose_le=MAINTENANT))
        db.commit()
    assert [x["nom"] for x in relances.a_programmer(uid, "stage", maintenant=MAINTENANT + timedelta(days=30))] == [
        "Etude", "Ancienne", "Recente"]


def test_dix_relances_par_jour_au_plus_jamais_cochees(monkeypatch):
    from shared import programmation as P
    prog = P.Programmation(relances=lambda u, m: [{"id": f"r{i}", "relance": i, "entreprise_id": i, "nom": f"E{i}",
                                                     "adresses": ["a@x.fr"]} for i in range(15)])
    monkeypatch.setattr(prog, "relances_du_jour", lambda u, j: 3)
    assert [x["relance"] for x in prog.relances_a_valider(None, 1, "stage")] == list(range(7))   # 10 − 3 déjà validées
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "static/js/spontanees.js").read_text(encoding="utf-8")
    ligne = next(x for x in js.splitlines() if 'data-prog-relance="' in x)
    assert "checked" not in ligne                                            # aucune cochée d'avance
