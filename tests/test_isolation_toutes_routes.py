"""Isolation sur toutes les routes (audit phase 12, D135) : B appelle CHAQUE
route de l'API avec les identifiants de A (offre, entreprise, pièce jointe,
mode source de la copie...). Les données de A ne doivent ni changer ni
apparaître dans les réponses de B, et aucune route ne doit planter."""

import json
import sqlite3

import pytest
from fastapi.routing import APIRoute

import main
from database.candidatures_db import ajouter_candidature
from database.entreprises_db import ajouter_entreprises_lba
from database.profil_db import ajouter_piece_jointe, sauvegarder_profil
from shared import config
from tests.conftest import compte_verifie

SECRET_A = "SECRET-ALICE-7f3"   # présent dans toutes les données de A


def _instantane(id_a):
    """Toutes les lignes de A, toutes tables, triées (JSON)."""
    chemin = config.DATABASE_URL.replace("sqlite:///", "")
    cx = sqlite3.connect(chemin)
    try:
        out = {}
        for (t,) in cx.execute("SELECT name FROM sqlite_master WHERE type='table' AND name != 'alembic_version'"):
            cols = [c[1] for c in cx.execute(f"PRAGMA table_info({t})")]
            if t == "users":
                lignes = cx.execute("SELECT * FROM users WHERE id = ?", (id_a,)).fetchall()
            elif "user_id" in cols:
                lignes = cx.execute(f"SELECT * FROM {t} WHERE user_id = ?", (id_a,)).fetchall()
            else:
                continue
            out[t] = sorted(json.dumps(l, default=str) for l in lignes)
        return out
    finally:
        cx.close()


@pytest.fixture
def a_et_b(utilisateur, smtp_simule, monkeypatch):
    client_a, id_a = utilisateur("a@test.fr", prenom="Alice", nom=SECRET_A)
    client_b, id_b = utilisateur("b@test.fr", prenom="Bob", nom="B")
    sauvegarder_profil(id_a, {"competences": [SECRET_A], "lettre_type": f"{SECRET_A} {{paragraphe}}",
                              "email": "alice@exemple.fr"}, mode="alternance")
    sauvegarder_profil(id_a, {"competences": [SECRET_A]}, mode="stage")
    ajouter_candidature(id_a, {"id": "OFFRE-A", "titre": SECRET_A, "entreprise": "ACME", "description": SECRET_A,
                               "statut": "nouveau", "lettre": SECRET_A, "source": "La Bonne Alternance",
                               "lien": "https://labonnealternance.apprentissage.beta.gouv.fr/emploi/offres_emploi_lba/a/b"})
    from tests.faux_lba import entreprise
    import offres.la_bonne_alternance as lba
    e = lba.normaliser_entreprise(entreprise(1))
    e["nom_commercial"] = e["nom"] = SECRET_A
    e["email"] = "rh@secret-alice.fr"
    ajouter_entreprises_lba(id_a, [e])
    ajouter_piece_jointe(id_a, "CV", f"user_{id_a}/cv.pdf")
    compte_verifie(smtp_simule, id_a, "alice@exemple.fr")
    return client_a, id_a, client_b, id_b


def _aplatir(routes):
    for route in routes:
        sous = getattr(route, "original_router", None)
        if sous is not None:
            yield from _aplatir(sous.routes)
        else:
            yield route


def _routes():
    for r in _aplatir(main.app.routes):
        if isinstance(r, APIRoute) and r.path.startswith("/api/"):
            for methode in r.methods:
                yield methode, r.path


# Routes qui lancent un pipeline (réseau) : appelées seulement à vide
LANCEMENTS = {"/api/recherche", "/api/analyse", "/api/spontanees/fetch", "/api/spontanees/scraper",
              "/api/spontanees/envoyer", "/api/spontanees/revalider", "/api/compte_envoi/mail_test",
              "/api/compte_envoi/tester"}


def test_b_ne_touche_a_rien_de_a_par_aucune_route(a_et_b, ia, monkeypatch):
    client_a, id_a, client_b, id_b = a_et_b
    from database.entreprises_db import lire_entreprises
    eid_a = lire_entreprises(id_a)[0]["_id"]
    avant = _instantane(id_a)
    corps = [
        {}, {"id": "OFFRE-A"}, {"id": eid_a}, {"id": str(eid_a)},
        {"id": "OFFRE-A", "statut": "refus"}, {"id": "OFFRE-A", "raison": "manuel"},
        {"id": "OFFRE-A", "desarchiver": True}, {"id": "OFFRE-A", "lettre": "écrasée", "email_candidature": "x@y.fr"},
        {"id": "OFFRE-A", "paragraphe": "P."}, {"id": "OFFRE-A", "date": "2026-11-01"},
        {"id": "OFFRE-A", "annuler": True},
        {"type": "offre", "id": "OFFRE-A", "statut": "refus"}, {"type": "spontanee", "id": str(eid_a), "statut": "refus"},
        {"id": eid_a, "statut": "refus"}, {"id": eid_a, "adresse": "rh@secret-alice.fr"},
        {"nom": "CV"}, {"source": "stage", "sections": ["competences"], "ecraser": ["competences"]},
        {"user_id": id_a, "id": "OFFRE-A"},
    ]
    vus = []
    for methode, chemin in sorted(set(_routes())):
        chemin_reel = chemin.replace("{ref_offre}", "OFFRE-A")
        for c in ([{}] if chemin in LANCEMENTS else corps):
            if methode == "GET":
                r = client_b.get(chemin_reel, params={k: v for k, v in c.items() if isinstance(v, (str, int))})
            else:
                r = client_b.post(chemin_reel, json=c)
            vus.append((methode, chemin, r.status_code))
            assert r.status_code < 500, (methode, chemin, c, r.text[:300])
            assert SECRET_A not in r.text, (methode, chemin, c, r.text[:300])
            assert "secret-alice" not in r.text, (methode, chemin, c)
    apres = _instantane(id_a)
    for table in avant:
        assert avant[table] == apres[table], f"données de A modifiées dans {table}"
    assert len({(m, p) for m, p, _ in vus}) >= 45      # toutes les routes de l API sont essayées


# ─── Isolation complète (D291) ────────────────────────────────────────────────
# A a une ligne dans CHAQUE table d'un compte ; chaque paramètre de chemin, de
# requête et de corps qui désigne une ligne reçoit tour à tour chacun des vrais
# identifiants de A (avant, les routes à {reponse_id} ou {abonnement_id}
# échouaient en 422 sans être vraiment essayées).
def _lignes_de_a(id_a):
    from datetime import date, datetime, timedelta, timezone
    from boite import a_faire
    from database.connexion import SessionLocal
    from database.entreprises_db import lire_entreprises
    from database.models import (AbonnementPush, Campagne, CompteurEnvoi, EmailContacte, EntrepriseMode, Envoi,
                                 EtatAdresse, HistoriqueStatut, Invitation, JourneeEnvoi, LibelleGmail, OffreVue,
                                 PropositionExterne, Relance, ReponseMail, Trajet)
    eid = lire_entreprises(id_a)[0]["_id"]
    maintenant = datetime.now(timezone.utc)
    with SessionLocal() as db:
        m = db.query(EntrepriseMode).filter_by(user_id=id_a, entreprise_id=eid).first()
        if m is None:
            db.add(EntrepriseMode(user_id=id_a, entreprise_id=eid, mode="stage", mail_envoye=True,
                                  mail_envoye_le=maintenant, statut_suivi="envoye",
                                  mail_destinataires=["rh@secret-alice.fr"], mail_note=SECRET_A))
        else:
            m.mail_envoye, m.mail_envoye_le, m.mail_destinataires = True, maintenant, ["rh@secret-alice.fr"]
        envoi = Envoi(user_id=id_a, entreprise_id=eid, mode="stage", message_id=f"<{SECRET_A}@gmail.com>",
                      destinataires=["rh@secret-alice.fr"], envoye_le=maintenant)
        db.add(envoi)
        db.flush()
        rep = ReponseMail(user_id=id_a, message_id=f"<rep-{SECRET_A}@acme>", envoi_id=envoi.id, entreprise_id=eid,
                          mode="stage", recu_le=maintenant, expediteur="rh@secret-alice.fr", objet=SECRET_A,
                          type="humaine", categorie="positive", justification=SECRET_A, texte=SECRET_A,
                          brouillon=SECRET_A,
                          actions=[a_faire.nouvelle(a_faire.REPONDRE, "", f"<rep-{SECRET_A}@acme>", maintenant)])
        db.add(rep)
        db.flush()
        db.add_all([
            Relance(user_id=id_a, entreprise_id=eid, mode="stage", destinataire="rh@secret-alice.fr", objet=SECRET_A,
                    brouillon=SECRET_A),
            PropositionExterne(user_id=id_a, message_id=f"<ext-{SECRET_A}@x>", origine="accuse", recu_le=maintenant,
                               expediteur="ats@secret-alice.fr", objet=SECRET_A, texte=SECRET_A, entreprise=SECRET_A,
                               poste=SECRET_A, mode="stage"),
            EtatAdresse(user_id=id_a, email="vieux@secret-alice.fr", etat="invalide", reponse_id=rep.id),
            HistoriqueStatut(user_id=id_a, entreprise_id=eid, mode="stage", ancien="envoye", nouveau="a_repondre",
                             source="boite", reponse_id=rep.id),
            JourneeEnvoi(user_id=id_a, mode="stage", jour=date.today(), etat="a_valider",
                         liste=[{"id": eid, "adresses": ["rh@secret-alice.fr"]}], note=SECRET_A),
            LibelleGmail(user_id=id_a, message_id=f"<rep-{SECRET_A}@acme>", libelle=f"Chasseur/{SECRET_A}"),
            OffreVue(user_id=id_a, mode="stage", ref_offre=f"VUE-{SECRET_A}"),
            Trajet(user_id=id_a, depart="75056", arrivee="92050", minutes=30, jour=date.today()),
            AbonnementPush(user_id=id_a, endpoint=f"https://push.example/{SECRET_A}", p256dh="cle", auth="auth",
                           appareil=SECRET_A),
            Invitation(empreinte="0" * 64, cree_par=id_a, expire_le=maintenant + timedelta(days=7)),
            Campagne(user_id=id_a, debut=maintenant, journal=SECRET_A),
            CompteurEnvoi(user_id=id_a, jour=date.today(), nombre=1),
            EmailContacte(user_id=id_a, mode="stage", email="rh@secret-alice.fr"),
        ])
        db.commit()
    ids = {"OFFRE-A"}
    chemin = config.DATABASE_URL.replace("sqlite:///", "")
    cx = sqlite3.connect(chemin)
    try:
        for (t,) in cx.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            cols = [c[1] for c in cx.execute(f"PRAGMA table_info({t})")]
            if t == "invitations":
                ids |= {i for (i,) in cx.execute("SELECT id FROM invitations WHERE cree_par = ?", (id_a,))}
            elif "user_id" in cols:
                vides = [t] if not cx.execute(f"SELECT 1 FROM {t} WHERE user_id = ?", (id_a,)).fetchone() else []
                assert not vides, f"table {t} sans ligne de A : à remplir dans _lignes_de_a"
                ids |= {i for (i,) in cx.execute(f"SELECT id FROM {t} WHERE user_id = ?", (id_a,))}
            elif t == "users":
                ids.add(id_a)
    finally:
        cx.close()
    return ids


def _valeur(nom: str, schema: dict, ident, defs: dict):
    """Valeur valide d'un champ ; l'identifiant essayé pour tout ce qui
    désigne une ligne, une adresse de A pour une adresse."""
    if "$ref" in schema:
        schema = defs.get(schema["$ref"].rsplit("/", 1)[-1], {})
    variantes = [defs.get(s["$ref"].rsplit("/", 1)[-1], {}) if "$ref" in s else s
                 for s in schema.get("anyOf", []) if isinstance(s, dict) and s.get("type") != "null"]
    if variantes and "type" not in schema and "enum" not in schema:
        schema = variantes[0]
    types = {schema.get("type")}
    if nom == "id" or nom.endswith("_id") or nom.endswith("_ids") or nom in ("ref_offre", "ref", "ids"):
        if "array" in types:
            return [ident]
        return str(ident) if "string" in types else ident
    if "enum" in schema or "const" in schema:
        return (schema.get("enum") or [schema.get("const")])[0]
    if "boolean" in types:
        return False
    if "integer" in types or "number" in types:
        return max(1, schema.get("minimum", 1))
    if "array" in types:
        return [_valeur(nom, schema.get("items") or {}, ident, defs)] * max(1, schema.get("minItems", 1))
    if "object" in types or "properties" in schema:
        return {k: _valeur(k, s, ident, defs) for k, s in (schema.get("properties") or {}).items()}
    if "adresse" in nom or "email" in nom or nom == "valeur":
        return "rh@secret-alice.fr"
    if nom == "endpoint":
        return "https://push.example/appareil-de-b"     # même appareil : passe au compte qui s'abonne (voulu)
    return "texte-1"[:schema.get("maxLength", 7)]


def _corps_pour(route, ident) -> dict:
    corps = {}
    for champ in route.dependant.body_params:
        modele = getattr(champ, "type_", None) or champ.field_info.annotation
        schema = modele.model_json_schema() if hasattr(modele, "model_json_schema") else {}
        for nom, s in (schema.get("properties") or {}).items():
            corps[nom] = _valeur(nom, s, ident, schema.get("$defs", {}))
    return corps


def _requete_pour(route, ident) -> dict:
    out = {}
    for p in route.dependant.query_params:
        if p.name == "mode":
            continue
        annotation = p.field_info.annotation
        choix = getattr(annotation, "__args__", None)
        out[p.name] = (ident if p.name == "id" or p.name.endswith("_id") else "true" if annotation is bool
                       else "1" if annotation is int else choix[0] if choix and isinstance(choix[0], str) else "x")
    return out


STATUTS = []
# Sans identifiant de ligne : fichier envoyé (multipart) ou lancement en arrière-plan
SANS_IDENTIFIANT = {"/api/profil/upload", "/api/profil/cv/lire", "/api/spontanees/campagne/lancer"}


def test_isolation_complete_toutes_tables_tous_identifiants(a_et_b, ia, monkeypatch):
    import re as _re
    client_a, id_a, client_b, id_b = a_et_b
    ids = _lignes_de_a(id_a)
    avant = _instantane(id_a)
    from database.connexion import SessionLocal
    from database.models import Invitation
    with SessionLocal() as db:
        invitations_avant = [(i.id, i.utilisee_le) for i in db.query(Invitation)]
    essais, vues = 0, set()
    for route in _aplatir(main.app.routes):
        if not (isinstance(route, APIRoute) and route.path.startswith("/api/")) or route.path in LANCEMENTS \
                or route.path in SANS_IDENTIFIANT:
            continue
        for methode in route.methods:
            for ident in sorted(ids, key=str):
                chemin = _re.sub(r"\{[^}]+\}", str(ident), route.path)
                params = _requete_pour(route, ident)
                corps = _corps_pour(route, ident)
                if methode == "GET":
                    r = client_b.get(chemin, params=params)
                else:
                    r = client_b.post(chemin, params=params, json=corps)
                envoye = json.dumps([chemin, params, corps])
                essais += 1
                STATUTS.append((r.status_code, methode, route.path))
                vues.add((methode, route.path))
                assert r.status_code < 500, (methode, chemin, r.text[:300])
                # Ce que B a lui-même envoyé (l'adresse de A, essayée) peut revenir ; rien d'autre de A
                assert SECRET_A not in r.text, (methode, chemin, r.text[:300])
                assert "secret-alice" not in r.text or "secret-alice" in envoye, (methode, chemin, r.text[:300])
    # Chaque route a été vraiment essayée : au moins une demande passée la validation
    jamais = sorted({(m, p) for _, m, p in STATUTS} - {(m, p) for s, m, p in STATUTS if s != 422})
    assert not jamais, f"routes jamais essayées au-delà de la validation (422) : {jamais}"
    apres = _instantane(id_a)
    for table in avant:
        assert avant[table] == apres[table], f"données de A modifiées dans {table}"
    with SessionLocal() as db:
        assert [(i.id, i.utilisee_le) for i in db.query(Invitation)] == invitations_avant
    assert len(vues) >= 45 and essais >= 45 * len(ids)


def test_fonctions_internes_filtrent_par_compte(a_et_b):
    """D291 (A2 n° 2) : avec l'identifiant d'une entreprise de A, les
    fonctions internes de la boîte ne lisent ni n'écrivent rien pour B."""
    from database import boite_db
    from database.connexion import SessionLocal
    from database.entreprises_db import lire_entreprises
    from database.models import Entreprise
    _, id_a, _, id_b = a_et_b
    eid_a = lire_entreprises(id_a)[0]["_id"]
    avant = _instantane(id_a)
    with SessionLocal() as db:
        assert boite_db._adresses_restantes(db, id_b, eid_a) == []
        boite_db.confirmer_adresse(db, id_b, eid_a, "c@secret-alice.fr", None)
        assert boite_db.noter_adresses_donnees(db, id_b, eid_a, [{"type": "adresse", "valeur": "x@secret-alice.fr"}]) == 0
        boite_db.invalider_adresse(db, id_b, "rh@secret-alice.fr", "5.1.1", "inexistante", None, entreprise_id=eid_a)
        assert boite_db._entreprise(db, id_a, eid_a) is not None and boite_db._entreprise(db, id_b, eid_a) is None
        db.commit()
    apres = _instantane(id_a)
    for table in avant:
        assert avant[table] == apres[table], f"données de A modifiées dans {table}"
    with SessionLocal() as db:
        assert (db.get(Entreprise, eid_a).extra or {}).get("validation_emails", {}).get("x@secret-alice.fr") is None
