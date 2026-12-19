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
    ((rep(categorie="refus", texte="Pas de place : recontactez-nous en septembre."),), R.PLUS_TARD),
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
    relances.proposer(uid, maintenant=plus_tard)
    consigne = next(t for t in ia.recus if "mail de relance" in t)
    assert "à l'étude" in consigne and "jamais qu'il n'y a pas eu de réponse" in consigne   # texte adapté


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
