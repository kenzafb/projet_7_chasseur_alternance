"""D290 : un webmail ou une adresse hors du domaine du site vérifié n'est
jamais validé par l'IA, ne passe jamais en tête, et ne part (candidature ou
relance) que validé à la main. Exemple de l'audit : une page du site vérifié
de « Société Exemple » contient « Mon cousin vend des vélos :
recrutement.societe.exemple@gmail.com »."""

import pytest
from sqlalchemy import select

import shared.validation_emails as ve
import spontanees.envoi as envoyeur
from boite import relances
from database.connexion import SessionLocal
from database.entreprises_db import lire_entreprises, sauvegarder_enrichissement
from database.models import Entreprise, Relance
from scripts import repasser_adresses
from shared.destinataire import RECRUTEMENT, GENERIQUE, choisir, cle_de_rang
from shared.erreurs import ErreurUtilisateur
from spontanees.recherche_emails import meilleurs_emails
from tests.conftest import compte_verifie
from tests.test_boite_suivi import IL_Y_A_20J, suivi  # noqa: F401  (fixture)
from tests.test_boite import boite, entreprise  # noqa: F401  (fixture)
from tests.test_envoyeur import entreprises

SITE = "societe-exemple.fr"
GMAIL = "recrutement.societe.exemple@gmail.com"
CONTACT = f"contact@{SITE}"
PAGE = f"Nous contacter : {CONTACT}. Mon cousin vend des vélos : {GMAIL}"


@pytest.fixture(autouse=True)
def sans_pause(monkeypatch):
    monkeypatch.setattr(envoyeur, "PAUSE_ENTRE_MAILS", (0, 0))


# ─── 1. Jamais validée par l'IA ───────────────────────────────────────────────
def test_exemple_de_l_audit_l_ia_n_est_pas_consultee(ia):
    ia.reponse = f'{{"valides": ["{GMAIL}"], "meilleur_contact": "{GMAIL}"}}'
    tri = ve.trier([CONTACT, GMAIL], SITE, nom="SOCIETE EXEMPLE", texte=PAGE, verifie=True)
    assert tri["valides"] == [CONTACT] and tri["provenance"] == {CONTACT: ve.REGLE}
    assert tri["douteux"] == [GMAIL] and GMAIL in tri["contextes"]       # à valider à la main
    assert ia.appels == [] and tri["meilleur_contact"] is None


def test_autre_domaine_et_meme_nom_douteux_jamais_juges_par_l_ia(ia):
    def dns(adresse):
        from shared import verif_mx
        return verif_mx.INCONNU                                          # DNS sans réponse : douteuse
    tri = ve.trier(["jobs@societe-exemple.com", "x@agence.fr"], SITE, verifie=True, dns=dns)
    assert tri["douteux"] == ["jobs@societe-exemple.com"] and ia.appels == []
    assert ("x@agence.fr", "autre domaine que le site vérifié") in tri["ecartes"]


def test_seules_les_adresses_du_domaine_sont_soumises(ia):
    ia.reponse = f'{{"valides": ["gerant@{SITE}"], "meilleur_contact": null}}'
    tri = ve.trier([f"gerant@{SITE}", GMAIL], SITE, texte=f"Le gérant : gerant@{SITE}. {PAGE}", verifie=True)
    assert tri["valides"] == [f"gerant@{SITE}"] and tri["douteux"] == [GMAIL]
    proprietes = ia.appels[0]["format"]["properties"]
    assert proprietes["valides"]["items"]["enum"] == [f"gerant@{SITE}"]
    assert GMAIL not in proprietes["meilleur_contact"]["enum"]


def test_avis_ia_refuse_un_webmail_meme_soumis(ia):
    ia.reponse = f'{{"valides": ["{GMAIL}"], "meilleur_contact": null}}'
    assert ve.avis_ia("SOCIETE EXEMPLE", SITE, [GMAIL], [])[0] == []


def test_meme_nom_autre_extension_toujours_tranche_en_python(ia):
    """D276 inchangée : jobs@ au même nom, domaine qui reçoit du courrier : validée par la règle."""
    from shared import verif_mx
    tri = ve.trier(["jobs@societe-exemple.com"], SITE, verifie=True, ia=False, dns=lambda a: verif_mx.VALIDE)
    assert tri["valides"] == ["jobs@societe-exemple.com"] and tri["provenance"] == {"jobs@societe-exemple.com": ve.REGLE}


def test_domaine_a_deux_niveaux_compte_sur_trois():
    assert ve.meme_domaine("rh.acme.co.uk", "acme.co.uk") and not ve.meme_domaine("autre.co.uk", "acme.co.uk")
    assert ve.classer("contact@autre.co.uk", "acme.co.uk", True)[0] == ve.ECARTE
    assert not ve.meme_domaine("gmail.com", "gmail.com")                # un webmail n'est jamais « le site »


# ─── 2. Jamais en tête, une seule règle de rang ───────────────────────────────
def test_hors_domaine_jamais_en_tete_quel_que_soit_son_debut():
    c = choisir([GMAIL, CONTACT], domaine_site=SITE)
    assert c["adresse"] == CONTACT and c["rang"] == GENERIQUE and c["secours"] == [GMAIL]
    assert choisir(["recrutement@agence-rh.fr", CONTACT], domaine_site=SITE)["adresse"] == CONTACT
    # Donnée dans une réponse mais hors domaine : après celles du domaine aussi
    assert choisir([GMAIL, CONTACT], donnees=[GMAIL], domaine_site=SITE)["adresse"] == CONTACT
    # Même nom, autre extension (D276) : compte comme le site
    assert choisir(["jobs@societe-exemple.com", CONTACT], domaine_site=SITE)["rang"] == RECRUTEMENT
    # Choisie à la main : toujours respectée
    assert choisir([GMAIL, CONTACT], choisie=GMAIL, domaine_site=SITE)["adresse"] == GMAIL
    # Sans site connu : l'ordre d'avant
    assert choisir([GMAIL, CONTACT])["adresse"] == GMAIL


def test_meme_regle_dans_la_recherche_et_le_choix():
    adresses = [GMAIL, "info@societe-exemple.fr", f"rh@{SITE}", "contact@agence.fr", CONTACT]
    ordre = meilleurs_emails(adresses, SITE)
    assert ordre[0] == f"rh@{SITE}" and ordre.index(GMAIL) > ordre.index(CONTACT)
    assert ordre == sorted(ordre, key=lambda a: (*cle_de_rang(a, SITE), adresses.index(a)))
    assert choisir(ordre, domaine_site=SITE)["secours"] == ordre[1:]


# ─── 3. Dernier contrôle avant l'envoi ────────────────────────────────────────
def _e(provenance, adresse=GMAIL, site=SITE, lba=()):
    return {"validation_emails": {adresse: provenance} if provenance else {}, "emails_lba": list(lba),
            "site_verifie": {"domaine": site} if site else None}


@pytest.mark.parametrize("adresse, provenance, site, lba, part", [
    (GMAIL, ve.IA, SITE, (), False),
    (GMAIL, ve.MANUELLE, SITE, (), True),               # décision de la personne
    (GMAIL, "confirmee", SITE, (), False),
    (GMAIL, "donnee", SITE, (), False),
    (GMAIL, None, SITE, (), False),                     # d'avant la phase 7
    (GMAIL, None, SITE, (GMAIL,), True),                # fournie par La Bonne Alternance
    (GMAIL, ve.IA, None, (), False),                    # webmail : refusé même sans site
    ("rh@agence.fr", None, None, (), True),             # sans site vérifié, rien à comparer
    ("rh@agence.fr", ve.IA, SITE, (), False),
    (f"gerant@{SITE}", ve.IA, SITE, (), True),          # du domaine : l'IA garde ce rôle
    ("jobs@societe-exemple.com", ve.REGLE, SITE, (), True),   # même nom (D276), règle Python
    ("jobs@societe-exemple.com", ve.IA, SITE, (), False),
])
def test_refus_avant_envoi(adresse, provenance, site, lba, part):
    assert (ve.refus_avant_envoi(adresse, _e(provenance, adresse, site, lba)) is None) == part


@pytest.fixture
def alice(utilisateur, smtp_simule):
    client, user_id = utilisateur("a@test.fr", prenom="Alice")
    compte_verifie(smtp_simule, user_id, "alice@gmail.com")
    entreprises(user_id, 1)
    liste = lire_entreprises(user_id)
    liste[0].update(emails_trouves=[GMAIL], emails_douteux=[], validation_emails={GMAIL: ve.IA},
                    site_verifie={"url": f"https://{SITE}", "domaine": SITE, "preuve": "siren"})
    sauvegarder_enrichissement(user_id, liste)
    return client, user_id, liste[0]["_id"]


def test_webmail_valide_par_l_ia_avant_d290_ne_part_pas(alice, smtp_simule):
    _, user_id, ident = alice
    assert envoyeur.pretes(user_id, "alternance") == [] and envoyeur.compter_a_envoyer(user_id, "alternance") == 0
    logs = []
    assert envoyeur.main(user_id, limite=10, log_fn=logs.append)["envoyes"] == 0
    assert envoyeur.main(user_id, limite=10, autorises={ident: [GMAIL]})["envoyes"] == 0
    assert smtp_simule.messages == []
    assert lire_entreprises(user_id)[0]["mail_envoye"] is False           # elle attend, non marquée
    # Validée à la main : elle part
    with SessionLocal() as db:
        e = db.get(Entreprise, ident)
        e.extra = {**e.extra, "validation_emails": {GMAIL: ve.MANUELLE}}
        db.commit()
    assert envoyeur.main(user_id, limite=10)["envoyes"] == 1
    assert [to for _, _, to, _ in smtp_simule.messages] == [[GMAIL]]


def test_controle_juste_avant_le_mail(alice, smtp_simule, monkeypatch):
    """Même si la liste l'a laissée passer, l'envoi la refuse au dernier moment."""
    _, user_id, ident = alice
    monkeypatch.setattr(envoyeur, "_partiraient", lambda e, adresses: bool(adresses))
    logs = []
    assert envoyeur.main(user_id, limite=10, log_fn=logs.append)["envoyes"] == 0
    assert smtp_simule.messages == [] and any("messagerie grand public" in l for l in logs)


def _hors_domaine(eid, provenance=ve.IA):
    with SessionLocal() as db:
        e = db.get(Entreprise, eid)
        e.extra = {**(e.extra or {}), "validation_emails": {GMAIL: provenance},
                   "site_verifie": {"url": f"https://{SITE}", "domaine": SITE, "preuve": "siren"}}
        db.commit()


def test_relance_jamais_proposee_ni_envoyee_vers_un_webmail(suivi, smtp_simule):  # noqa: F811
    uid, _, _ = suivi
    eid, _ = entreprise(uid, "Exemple", [GMAIL], quand=IL_Y_A_20J)
    _hors_domaine(eid)
    assert relances.proposer(uid) == []
    # Relance déjà proposée avant D290 (cas réel) : jamais envoyée
    _hors_domaine(eid, ve.MANUELLE)
    assert len(relances.proposer(uid)) == 1
    _hors_domaine(eid)
    avant = len(smtp_simule.messages)
    with pytest.raises(ErreurUtilisateur, match="jamais validée à la main"):
        relances.envoyer(uid, _relance(uid), "Bonjour,\nrelance.\nAlice")
    assert len(smtp_simule.messages) == avant
    assert relances.envoyer_programmee(uid, _relance(uid)) == "ecarte"
    assert len(smtp_simule.messages) == avant


def _relance(uid):
    with SessionLocal() as db:
        return db.scalars(select(Relance.id).where(Relance.user_id == uid)).one()


# ─── 4. Script de reprise (lecture seule par défaut) ──────────────────────────
def test_script_liste_puis_repasse_a_valider(alice, capsys):
    _, user_id, ident = alice
    r = repasser_adresses.a_repasser(user_id, "alternance")
    assert r["contactees"] == [] and [x["id"] for x in r["pretes"]] == [ident]   # prête avant D290
    assert r["pretes"][0]["adresses"][0][:2] == (GMAIL, ve.IA)
    assert repasser_adresses.main(["--utilisateur", str(user_id), "--mode", "alternance"]) == 0
    assert "Lecture seule" in capsys.readouterr().out
    assert ve.emails_valides(lire_entreprises(user_id)[0]) == [GMAIL]       # rien n'a changé
    assert repasser_adresses.repasser(user_id, ident, [GMAIL])
    e = lire_entreprises(user_id)[0]
    assert ve.emails_valides(e) == [] and ve.emails_douteux(e) == [GMAIL] and e["emails_non_valides"] is True
    assert not repasser_adresses.repasser(user_id, ident, [GMAIL])          # déjà à valider
