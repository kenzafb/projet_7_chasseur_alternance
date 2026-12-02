"""scripts/archiver_alternance.py (D232) : correspondances, plan et écriture."""
import importlib.util
from datetime import datetime, timezone
from pathlib import Path

from database.connexion import SessionLocal
from database.models import EmailContacte, Entreprise, EntrepriseMode, Envoi, EtatAdresse, ReponseMail
from shared.destinataire import choisir, confirmees_de

_spec = importlib.util.spec_from_file_location(
    "archiver_alternance", Path(__file__).resolve().parent.parent / "scripts" / "archiver_alternance.py")
A = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(A)

V1 = [
    {"id": 1, "nom": "ACME", "siren": "111111111", "siret": "11111111100011", "ville": "Paris", "code_postal": "75001",
     "site_web": "https://acme.fr", "secteur": "", "envoye": True, "envoye_le": "2026-06-01",
     "emails": ["contact@acme.fr", "rh@acme.fr"], "destinataires": ["rh@acme.fr"]},
    {"id": 2, "nom": "BETA", "siren": "222222222", "siret": "22222222200022", "ville": "", "code_postal": "",
     "site_web": "", "secteur": "", "envoye": True, "envoye_le": "2026-06-02",
     "emails": ["jobs@beta.fr"], "destinataires": ["jobs@beta.fr"]},
    {"id": 3, "nom": "AUTRE", "siren": "333333333", "siret": "", "ville": "", "code_postal": "", "site_web": "",
     "secteur": "", "envoye": False, "envoye_le": "", "emails": ["rh@acme.fr"], "destinataires": []},
]


# ─── Correspondances ──────────────────────────────────────────────────────────
def test_index_v1_prefere_le_destinataire_d_un_envoi():
    idx = A.index_v1(V1)
    assert idx["rh@acme.fr"]["id"] == 1 and idx["jobs@beta.fr"]["id"] == 2 and idx["contact@acme.fr"]["id"] == 1


def test_entreprise_par_siren_puis_adresse_puis_nouvelle():
    idx = A.index_v1(V1)
    assert A.entreprise_de_l_envoi(["rh@acme.fr"], idx, {"111111111": 7}, {})["fusion"] == "siren"
    r = A.entreprise_de_l_envoi(["rh@acme.fr"], idx, {}, {"rh@acme.fr": 9})
    assert (r["fusion"], r["entreprise_id"]) == ("adresse", 9)
    r = A.entreprise_de_l_envoi(["jobs@beta.fr"], idx, {}, {})
    assert (r["fusion"], r["entreprise_id"], r["cle"]) == ("nouvelle", None, "v1:222222222")
    assert A.entreprise_de_l_envoi(["x@inconnu.fr"], idx, {}, {})["fusion"] == "sans_entreprise"


def test_resultat_le_plus_fort():
    assert A.resultat([]) == A.AUCUNE
    assert A.resultat([{"type": "automatique"}, {"type": "bounce", "definitif": False}]) == A.BOUNCE
    assert A.resultat([{"type": "bounce", "definitif": True}, {"type": "humaine"}]) == A.HUMAINE


def test_adresse_confirmee():
    assert A.adresse_confirmee({"expediteur": "RH@acme.fr"}, ["rh@acme.fr", "contact@acme.fr"]) == "rh@acme.fr"
    assert A.adresse_confirmee({"expediteur": "marie@acme.fr"}, ["rh@acme.fr"]) == "rh@acme.fr"
    assert A.adresse_confirmee({"expediteur": "marie@acme.fr"}, ["rh@acme.fr", "contact@acme.fr"]) is None
    assert A.adresse_confirmee({"expediteur": "marie@acme.fr"}, ["rh@acme.fr", "x@gmail.com"]) == "rh@acme.fr"


# ─── Choix du destinataire (D228) ─────────────────────────────────────────────
def test_adresse_confirmee_preferee_au_recrutement():
    c = choisir(["rh@acme.fr", "marie.durand@acme.fr"], confirmees={"marie.durand@acme.fr"})
    assert c["adresse"] == "marie.durand@acme.fr" and c["rang"] == "confirmee" and c["secours"] == ["rh@acme.fr"]
    # le choix fait à la main reste premier
    assert choisir(["rh@acme.fr", "marie.durand@acme.fr"], "rh@acme.fr", {"marie.durand@acme.fr"})["adresse"] == "rh@acme.fr"
    # une confirmée n'est jamais écartée comme variante étrangère
    assert choisir(["contact@acme.fr", "jobs@acme.de"], confirmees={"jobs@acme.de"})["adresse"] == "jobs@acme.de"
    assert confirmees_de({"validation_emails": {"A@x.fr": "confirmee", "b@x.fr": "regle"}}) == {"a@x.fr"}


# ─── Plan ─────────────────────────────────────────────────────────────────────
def _courante(**k):
    base = {"par_siren": {}, "par_adresse": {}, "noms": {}, "modes": {}, "contacts": set(), "etats": {},
            "envois": set(), "reponses": set()}
    return {**base, **k}


def _envois():
    return [{"message_id": "<e1@x>", "destinataires": ["rh@acme.fr"], "envoye_le": "2026-06-01T08:00:00+00:00"},
            {"message_id": "<e2@x>", "destinataires": ["jobs@beta.fr"], "envoye_le": "2026-06-02T08:00:00+00:00"},
            {"message_id": "<e3@x>", "destinataires": ["rh@acme.fr"], "envoye_le": "2026-09-01T08:00:00+00:00"}]


def _rep(mid, cle, type_, **k):
    return {"message_id": mid, "cle": cle, "envoi": None, "recu_le": "2026-06-10T08:00:00+00:00",
            "expediteur": "rh@acme.fr", "type": type_, "par": "adresse", "categorie": "", "verifiee": False,
            "raison": "", "adresse": "", "code": "", "raison_bounce": "", "definitif": False, **k}


def test_plan_resultats_invalides_confirmees():
    courante = _courante(par_siren={"111111111": 5}, noms={5: "ACME SAS"}, contacts={"rh@acme.fr"},
                         modes={(5, "stage"): True})
    plan = A.construire_plan(_envois(), V1, courante)
    assert set(plan["entreprises"]) == {"5", "v1:222222222"}
    assert plan["entreprises"]["5"]["nom"] == "ACME SAS" and not plan["entreprises"]["5"]["alternance_existante"]
    assert len(plan.pop("index")["candidatures"]) == 2
    reponses = [_rep("<r1@x>", "5", "humaine", categorie="refus", verifiee=True),
                _rep("<r2@x>", "v1:222222222", "bounce", adresse="jobs@beta.fr", code="5.1.1",
                     raison_bounce="inexistante", definitif=True, expediteur="mailer-daemon@googlemail.com")]
    plan = A.completer_plan(plan, reponses, courante)
    res = {v["message_id"]: v["resultat"] for v in plan["envois"]}
    # réponse de juin rattachée à l'envoi de juin, pas à celui de septembre
    assert res == {"<e1@x>": A.HUMAINE, "<e2@x>": A.BOUNCE_DEFINITIF, "<e3@x>": A.AUCUNE}
    assert [i["adresse"] for i in plan["invalider"]] == ["jobs@beta.fr"]
    assert [c["adresse"] for c in plan["confirmer"]] == ["rh@acme.fr"]
    assert [c["adresse"] for c in plan["contacts_nouveaux"]] == ["jobs@beta.fr"]
    r = A.resume({**plan, "ambigus": []})
    assert (r["fusionnees_siren"], r["nouvelles"], r["adresses_invalidees"], r["adresses_confirmees"]) == (1, 1, 1, 1)


def test_adresse_invalide_jamais_confirmee():
    courante = _courante(etats={"rh@acme.fr": "invalide"})
    plan = A.construire_plan(_envois()[:1], V1, courante)
    plan.pop("index")
    plan = A.completer_plan(plan, [_rep("<r1@x>", "v1:111111111", "humaine")], courante)
    assert plan["confirmer"] == []


# ─── Écriture ─────────────────────────────────────────────────────────────────
def test_appliquer_fusion_creation_sans_toucher_au_stage(utilisateur):
    _, uid = utilisateur("a@test.fr")
    with SessionLocal() as db:
        e = Entreprise(user_id=uid, nom_commercial="ACME SAS", siren="111111111", emails_trouves=["contact@acme.fr"],
                       extra={"siret": "11111111100011", "validation_emails": {"contact@acme.fr": "regle"}}, traite=True)
        db.add(e)
        db.flush()
        db.add(EntrepriseMode(entreprise_id=e.id, user_id=uid, mode="stage", mail_envoye=True,
                              mail_envoye_le=datetime(2026, 11, 26, tzinfo=timezone.utc), statut_suivi="refus",
                              mail_destinataires=["contact@acme.fr"]))
        db.add(EtatAdresse(user_id=uid, email="jobs@beta.fr", etat="valide_confirmee"))
        db.commit()
        acme = e.id
    courante = _courante(par_siren={"111111111": acme}, noms={acme: "ACME SAS"}, modes={(acme, "stage"): True},
                         etats={"jobs@beta.fr": "valide_confirmee"})
    plan = A.construire_plan(_envois(), V1, courante)
    plan.pop("index")
    reponses = [_rep("<r1@x>", str(acme), "humaine", categorie="refus", verifiee=True),
                _rep("<r2@x>", "v1:222222222", "bounce", adresse="jobs@beta.fr", code="5.1.1",
                     raison_bounce="inexistante", definitif=True)]
    plan = A.completer_plan(plan, reponses, courante)
    bilan = A.appliquer_plan(uid, plan)
    assert bilan["entreprises_creees"] == 1 and bilan["entreprises_fusionnees"] == 1
    assert bilan["envois"] == 3 and bilan["reponses"] == 2
    with SessionLocal() as db:
        assert db.query(Entreprise).filter_by(user_id=uid).count() == 2
        e = db.get(Entreprise, acme)
        assert "rh@acme.fr" in e.emails_trouves and confirmees_de(e.extra) == {"rh@acme.fr"}
        stage = db.query(EntrepriseMode).filter_by(entreprise_id=acme, mode="stage").one()
        assert stage.statut_suivi == "refus" and stage.mail_destinataires == ["contact@acme.fr"]
        alt = db.query(EntrepriseMode).filter_by(entreprise_id=acme, mode="alternance").one()
        assert alt.mail_envoye and alt.historique and alt.statut_suivi == "envoye"
        beta = db.query(Entreprise).filter_by(user_id=uid, siren="222222222").one()
        assert beta.extra["archive_alternance"] and beta.emails_trouves == [] and not beta.traite
        assert beta.extra["emails_archive"] == []   # seule adresse, invalidée
        assert {v.origine for v in db.query(Envoi).filter_by(user_id=uid)} == {"archive"}
        assert {(r.etat, r.texte, r.objet, r.justification) for r in db.query(ReponseMail)} == {("archive", "", "", "")}
        etats = {x.email: x.etat for x in db.query(EtatAdresse).filter_by(user_id=uid)}
        assert etats == {"jobs@beta.fr": "invalide", "rh@acme.fr": "valide_confirmee"}   # morte l'emporte
        assert {c.email for c in db.query(EmailContacte).filter_by(user_id=uid, mode="alternance")} == \
            {"rh@acme.fr", "jobs@beta.fr"}
    # Relancer : aucun doublon
    plan2 = A.completer_plan(A.construire_plan(_envois(), V1, courante) | {}, reponses, courante)
    plan2.pop("index")
    bilan2 = A.appliquer_plan(uid, plan2)
    assert bilan2.get("entreprises_creees", 0) == 0 and bilan2.get("envois", 0) == 0 and bilan2.get("reponses", 0) == 0
    with SessionLocal() as db:
        assert db.query(Entreprise).filter_by(user_id=uid).count() == 2
        assert db.query(EntrepriseMode).filter_by(mode="alternance").count() == 2


def test_choix_du_destinataire_de_l_envoi_prefere_la_confirmee():
    import spontanees.envoi as envoyeur
    e = {"emails_trouves": ["rh@acme.fr", "marie.durand@acme.fr"],
         "_extra": {"validation_emails": {"rh@acme.fr": "regle", "marie.durand@acme.fr": "confirmee"}}}
    assert envoyeur.choix_destinataire(e)["adresse"] == "marie.durand@acme.fr"


def test_bounce_d_une_adresse_jamais_visee_note_seulement():
    courante = _courante()
    plan = A.construire_plan(_envois()[:1], V1, courante)
    plan.pop("index")
    r = _rep("<r9@x>", "v1:111111111", "bounce", adresse="marie@acme-groupe.com", code="5.1.1", definitif=True)
    plan = A.completer_plan(plan, [r], courante)
    assert plan["invalider"] == [] and plan["reponses"][0]["hors_destinataires"]
    assert A.resume({**plan, "ambigus": []})["bounces_hors_destinataires_notes_seulement"] == 1


def test_nouvelle_entreprise_garde_ses_seules_adresses_confirmees(utilisateur):
    from database.entreprises_db import a_scraper
    _, uid = utilisateur("b@test.fr")
    envois = [{"message_id": "<e1@x>", "destinataires": ["rh@acme.fr"], "envoye_le": "2026-06-01T08:00:00+00:00"},
              {"message_id": "<e2@x>", "destinataires": ["jobs@beta.fr"], "envoye_le": "2026-06-02T08:00:00+00:00"}]
    plan = A.construire_plan(envois, V1, _courante())
    plan.pop("index")
    plan = A.completer_plan(plan, [_rep("<r1@x>", "v1:111111111", "humaine", categorie="refus", verifiee=True)],
                            _courante())
    A.appliquer_plan(uid, plan)
    with SessionLocal() as db:
        acme = db.query(Entreprise).filter_by(user_id=uid, siren="111111111").one()
        beta = db.query(Entreprise).filter_by(user_id=uid, siren="222222222").one()
        assert acme.emails_trouves == ["rh@acme.fr"] and acme.traite and acme.extra["emails_archive"] == ["contact@acme.fr"]
        assert beta.emails_trouves == [] and beta.extra["emails_archive"] == ["jobs@beta.fr"]
    assert not a_scraper({"traite": acme.traite, "emails_trouves": acme.emails_trouves})
    assert a_scraper({"traite": beta.traite, "emails_trouves": beta.emails_trouves})
