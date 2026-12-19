"""Rangement Gmail (D250) : libellé Chasseur/<Mode>/<Catégorie> sur les mails
rattachés, archivage, jamais \\Seen changé, jamais de suppression, jamais
un mail non rattaché ; étoilé, important ou libellé personnel gardés dans la
boîte de réception ; lecture seule par défaut ; relevé horaire si
BOITE_LIBELLES_GMAIL ; annulation. Faux serveur IMAP avec libellés."""

from email.message import EmailMessage
from email.utils import format_datetime
from types import SimpleNamespace

import pytest

from boite import libelles as L
from boite.imap import CommandeInterdite, Ecriture, ErreurImap, depuis_utf7_imap, utf7_imap
from boite.lancement import relever_et_appliquer
from database import boite_db
from database.connexion import SessionLocal
from database.dates import maintenant_utc
from database.models import LibelleGmail, ReponseMail
from tests.faux_imap import RECEPTION
from tests.test_boite import IL_Y_A_10J, MOI, PERSO, boite, entreprise, faire, mail  # noqa: F401

INBOX = "\\Inbox"
REFUS = ENVOYES = "Chasseur/Stage"        # D280 : un libellé par mode, la catégorie reste dans l'application
A_FAIRE = "Chasseur/À faire"


def envoye(mid, a="rh@gamma.fr") -> bytes:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Date"], m["Message-ID"] = MOI, a, "Candidature", format_datetime(IL_Y_A_10J), mid
    m.set_content("Ma candidature.")
    return m.as_bytes()


def libelles_de(serveur, uid):
    m = next(x for x in serveur.dossiers[RECEPTION] if x["uid"] == uid)
    return [depuis_utf7_imap(x) for x in m["libelles"]]


@pytest.fixture
def monde(boite):  # noqa: F811
    """Gamma : candidature stage envoyée, refus reçu (boîte de réception), et
    un mail personnel jamais rattaché ; relevé appliqué en base."""
    uid, serveur, _ = boite
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"])
    u_envoi = serveur.ajouter(envoye(ids["stage"]), libelles=["\\Sent"], drapeaux=["\\Seen"])
    u_refus = serveur.ajouter(mail("RH <rh@gamma.fr>", "Re: candidature", "nous ne donnerons pas suite",
                                   repond_a=ids["stage"]), libelles=[INBOX])
    u_perso = serveur.ajouter(mail("ami@exemple.fr", "Samedi", PERSO), libelles=[INBOX])
    boite_db.appliquer(uid, faire(uid, serveur)["decisions"])
    serveur.commandes.clear()
    serveur.entetes_lus.clear()
    serveur.lus.clear()
    return SimpleNamespace(uid=uid, serveur=serveur, eid=eid, ids=ids, envoi=u_envoi, refus=u_refus, perso=u_perso)


def drapeaux(serveur):
    return {m["uid"]: set(m["drapeaux"]) for m in serveur.dossiers[RECEPTION]}


def ecritures(serveur):
    return [(c, a) for c, a in serveur.commandes if c in ("UID STORE", "CREATE", "SELECT", "APPEND", "UID MOVE",
                                                         "EXPUNGE", "CLOSE", "DELETE", "UID COPY")]


# ─── Lecture seule ────────────────────────────────────────────────────────────
def test_plan_lecture_seule_rien_ne_change(monde):
    s = monde.serveur
    plan = L.planifier(monde.uid, fabrique=s.fabrique)
    par = {m["uid"]: m for m in plan["mails"]}
    assert (par[monde.refus]["libelle"], par[monde.refus]["archive"]) == (REFUS, True)
    assert (par[monde.envoi]["libelle"], par[monde.envoi]["archive"]) == (ENVOYES, False)
    assert monde.perso not in par                                   # jamais cherché
    assert ecritures(s) == [] and libelles_de(s, monde.refus) == [INBOX]
    assert (RECEPTION, monde.perso) not in s.entetes_lus and (RECEPTION, monde.perso) not in s.lus
    with SessionLocal() as db:
        assert db.query(LibelleGmail).count() == 0


def test_script_lecture_seule_liste_sans_objet_ni_texte(monde, capsys):
    from scripts import libelles_gmail as script
    assert script.main(["--utilisateur", str(monde.uid)], fabrique=monde.serveur.fabrique) == 0
    out = capsys.readouterr().out
    assert "Gamma · stage · humaine · Chasseur/Stage (posé) · archivé : oui" in out
    assert "Gamma · stage · envoyé · Chasseur/Stage (posé) · archivé : non (pas dans la boîte de réception)" in out
    assert "Lecture seule" in out and "Re: candidature" not in out and "ne donnerons" not in out and "Samedi" not in out
    assert ecritures(monde.serveur) == []


# ─── Écriture ─────────────────────────────────────────────────────────────────
def test_appliquer_libelle_cree_pose_archive_et_seen_inchange(monde, capsys):
    from scripts import libelles_gmail as script
    s = monde.serveur
    avant = drapeaux(s)
    assert script.main(["--utilisateur", str(monde.uid), "--appliquer"], fabrique=s.fabrique) == 0
    assert "Fait : 2 mail(s) rangé(s), 1 archivé(s)" in capsys.readouterr().out
    assert libelles_de(s, monde.refus) == [REFUS]                    # archivé : plus de \Inbox
    assert libelles_de(s, monde.envoi) == ["\\Sent", ENVOYES]
    assert libelles_de(s, monde.perso) == [INBOX]                   # non rattaché : jamais touché
    assert drapeaux(s) == avant
    assert {depuis_utf7_imap(n) for n in s.libelles_crees} == {"Chasseur", "Chasseur/Stage"}
    stores = [a for c, a in s.commandes if c == "UID STORE"]
    assert stores and all("X-GM-LABELS.SILENT" in a for a in stores)
    assert not any(c in ("EXPUNGE", "UID MOVE", "CLOSE", "DELETE", "UID COPY") for c, _ in s.commandes)
    assert all(str(monde.perso) not in a.split(" ")[0].split(",") for a in stores)
    # Deuxième passage : rien à faire
    s.commandes.clear()
    assert script.main(["--utilisateur", str(monde.uid), "--appliquer"], fabrique=s.fabrique) == 0
    assert [c for c, _ in s.commandes if c in ("UID STORE", "CREATE")] == []


@pytest.mark.parametrize("libelles, drapeaux_, raison", [
    ([INBOX, "\\Important"], [], "marqué important"),
    ([INBOX], ["\\Flagged"], "étoilé"),
    ([INBOX, "Perso/Famille"], [], "libellé personnel « Perso/Famille »"),
])
def test_etoile_important_ou_perso_libelle_ajoute_mais_garde(monde, libelles, drapeaux_, raison):
    s = monde.serveur
    m = next(x for x in s.dossiers[RECEPTION] if x["uid"] == monde.refus)
    m["libelles"], m["drapeaux"] = list(libelles), set(drapeaux_)
    plan = L.planifier(monde.uid, fabrique=s.fabrique)
    assert next(x for x in plan["mails"] if x["uid"] == monde.refus)["garde"] == raison
    L.appliquer(monde.uid, plan, fabrique=s.fabrique)
    assert libelles_de(s, monde.refus) == [*libelles, REFUS]          # toujours dans la boîte de réception


def test_etoile_entre_le_plan_et_l_ecriture_reste_dans_la_boite(monde):
    s = monde.serveur
    plan = L.planifier(monde.uid, fabrique=s.fabrique)
    next(x for x in s.dossiers[RECEPTION] if x["uid"] == monde.refus)["drapeaux"].add("\\Flagged")
    r = L.appliquer(monde.uid, plan, fabrique=s.fabrique)
    assert INBOX in libelles_de(s, monde.refus) and REFUS in libelles_de(s, monde.refus)
    assert r["archives"] == 0


def _mid(serveur, uid):
    from email import message_from_bytes
    m = next(x for x in serveur.dossiers[RECEPTION] if x["uid"] == uid)
    return message_from_bytes(m["octets"])["Message-ID"]


def test_seen_change_par_le_serveur_remis_et_tout_s_arrete(monde):
    s = monde.serveur
    s.marque_lu_au_store = True
    avant = drapeaux(s)
    with pytest.raises(ErreurImap, match="Drapeau « lu » changé"):
        L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    assert drapeaux(s) == avant
    with SessionLocal() as db:
        assert db.query(LibelleGmail).filter_by(etat="range", archive=True).count() == 0


def test_garde_refuse_tout_autre_libelle_avant_le_serveur(monde):
    s = monde.serveur
    for nom in ("\\Trash", "\\Seen", "Perso", "\\Starred", "Chasseurs/X"):
        with Ecriture({"identifiant": MOI, "mot_de_passe": f"mdp-de-{MOI}"}, s.fabrique) as e:
            with pytest.raises(CommandeInterdite):
                e.modifier_libelles(RECEPTION, "7", {monde.refus: {"ajouter": [nom]}})
            with pytest.raises(CommandeInterdite):
                e.creer_libelles([nom])
    assert ecritures(s) == []


def test_uidvalidity_changee_rien_n_est_fait(monde):
    s = monde.serveur
    plan = L.planifier(monde.uid, fabrique=s.fabrique)
    s.uidvalidity = 8
    with pytest.raises(ErreurImap, match="UIDVALIDITY"):
        L.appliquer(monde.uid, plan, fabrique=s.fabrique)
    assert libelles_de(s, monde.refus) == [INBOX]


def test_introuvable_note_et_non_recherche_chaque_heure(monde, monkeypatch):
    s = monde.serveur
    s.dossiers[RECEPTION] = [m for m in s.dossiers[RECEPTION] if m["uid"] != monde.envoi]   # à la Corbeille
    monkeypatch.setenv("BOITE_LIBELLES_GMAIL", "true")
    r = L.ranger_au_fil_de_l_eau(monde.uid, fabrique=s.fabrique)
    assert r["ranges"] == 1
    s.commandes.clear()
    assert L.ranger_au_fil_de_l_eau(monde.uid, fabrique=s.fabrique)["ranges"] == 0
    assert s.commandes == []                                         # rien de nouveau : aucune connexion


# ─── Relevé horaire ───────────────────────────────────────────────────────────
def test_releve_horaire_coupe_par_defaut_puis_range_les_nouveaux(boite, monkeypatch):  # noqa: F811
    uid, s, _ = boite
    monkeypatch.delenv("BOITE_LIBELLES_GMAIL", raising=False)
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"])
    u = s.ajouter(mail("rh@gamma.fr", "Re", "nous ne donnerons pas suite", repond_a=ids["stage"]), libelles=[INBOX])
    r = relever_et_appliquer(uid, fabrique=s.fabrique, journal=lambda m: None)
    assert r["rangement"] is None and libelles_de(s, u) == [INBOX]
    monkeypatch.setenv("BOITE_LIBELLES_GMAIL", "true")
    u2 = s.ajouter(mail("rh@gamma.fr", "Re 2", "nous ne donnerons pas suite", repond_a=ids["stage"]), libelles=[INBOX])
    r = relever_et_appliquer(uid, fabrique=s.fabrique, journal=lambda m: None)
    assert r["rangement"]["ranges"] == 2 and libelles_de(s, u) == libelles_de(s, u2) == [REFUS]


def test_releve_horaire_rangement_en_panne_jamais_bloquant(boite, monkeypatch):  # noqa: F811
    uid, s, _ = boite
    monkeypatch.setenv("BOITE_LIBELLES_GMAIL", "true")
    eid, ids = entreprise(uid, "Gamma", ["rh@gamma.fr"])
    s.ajouter(mail("rh@gamma.fr", "Re", "nous ne donnerons pas suite", repond_a=ids["stage"]), libelles=[INBOX])
    s.marque_lu_au_store = True
    r = relever_et_appliquer(uid, fabrique=s.fabrique, journal=lambda m: None)
    assert r["bilan"]["reponses"] == 1 and any("Rangement Gmail non fait" in a for a in r["alertes"])


# ─── Annulation ───────────────────────────────────────────────────────────────
def test_annulation_retire_les_libelles_et_remet_seulement_les_archives(monde, capsys):
    from scripts import annuler_libelles_gmail as script
    s = monde.serveur
    avant = drapeaux(s)
    L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    s.commandes.clear()
    assert script.main(["--utilisateur", str(monde.uid)], fabrique=s.fabrique) == 0
    assert "2 mail(s) : 2 perdront leur libellé Chasseur, 1 reviendront" in capsys.readouterr().out
    assert ecritures(s) == []
    assert script.main(["--utilisateur", str(monde.uid), "--appliquer"], fabrique=s.fabrique) == 0
    assert libelles_de(s, monde.refus) == [INBOX]
    assert libelles_de(s, monde.envoi) == ["\\Sent"]                 # jamais mis dans la boîte de réception
    assert libelles_de(s, monde.perso) == [INBOX] and drapeaux(s) == avant
    assert not any(c in ("EXPUNGE", "UID MOVE", "DELETE") for c, _ in s.commandes)
    with SessionLocal() as db:
        assert db.query(LibelleGmail).count() == 0


# ─── Catégories ───────────────────────────────────────────────────────────────
def _r(**k):
    base = {"type": "humaine", "etat": "traitee", "mode": "stage", "categorie": "", "statut_apres": "", "actions": []}
    return SimpleNamespace(**{**base, **k})


@pytest.mark.parametrize("r, attendu", [
    (_r(type="bounce"), L.BOUNCE), (_r(etat="a_trier"), L.A_TRIER), (_r(mode=""), L.A_TRIER),
    (_r(categorie="positive"), L.POSITIF), (_r(statut_apres="entretien"), L.POSITIF), (_r(categorie="refus"), L.REFUS),
    (_r(categorie="demande_infos"), L.A_REPONDRE), (_r(categorie="redirection"), L.ACTION),
    (_r(categorie="autre", actions=[{"type": "lien", "valeur": "x", "faite": False}]), L.ACTION),
    (_r(type="automatique"), L.AUTOMATIQUE),
    (_r(type="automatique", actions=[{"type": "adresse", "valeur": "x", "faite": False}]), L.ACTION),
    (_r(type="automatique", actions=[{"type": "adresse", "valeur": "x", "faite": True}]), L.AUTOMATIQUE),
    (_r(categorie="demande_infos", etat="repondue"), L.REPONDUE), (_r(categorie="positive", etat="repondue"), L.POSITIF),
    (_r(categorie="refus", etat="repondue"), L.REFUS), (_r(statut_apres="entretien", etat="repondue"), L.POSITIF),
    (_r(categorie="positive", etat="repondue", actions=[{"type": "lien", "valeur": "x", "faite": False}]), L.POSITIF),
    (_r(categorie="redirection", etat="repondue"), L.REPONDUE),
    (_r(categorie="autre", etat="repondue", actions=[{"type": "lien", "valeur": "x", "faite": False}]), L.ACTION),
    (_r(categorie="autre"), L.AUTRE), (_r(categorie=""), L.AUTRE),
    (_r(categorie="autre", etat="a_trier"), L.A_TRIER), (_r(categorie="positive", mode=""), L.A_TRIER),
])
def test_categorie_de_chaque_reponse(r, attendu):
    assert L.categorie_reponse(r) == attendu


def test_libelle_et_utf7():
    assert L.libelle("alternance", L.A_REPONDRE) == "Chasseur/Alternance/À répondre"
    assert L.libelle("", L.A_TRIER) == "Chasseur/À trier"
    assert utf7_imap("Chasseur/Stage/À répondre") == "Chasseur/Stage/&AMA- r&AOk-pondre"
    for t in ("Chasseur/Job/Envoyés", "A&B", "Action à faire"):
        assert depuis_utf7_imap(utf7_imap(t)) == t


def test_a_trier_reserve_aux_decisions_a_prendre():
    """« À trier » : seulement mode inconnu ou catégorie incertaine (état a_trier)."""
    for r in (_r(categorie="autre"), _r(categorie="demande_infos", etat="repondue"), _r(type="automatique")):
        assert L.categorie_reponse(r) != L.A_TRIER


def test_repondue_et_autre_libelles():
    assert L.libelle("stage", L.REPONDUE) == "Chasseur/Stage/Répondue"
    assert L.libelle("job", L.AUTRE) == "Chasseur/Job/Autre"


def test_ordre_d251():
    """Bounce, À trier, Positif, Refus, Répondue, Action à faire, À répondre, Automatique, Autre."""
    ordre = [(_r(type="bounce", etat="a_trier", categorie="positive"), L.BOUNCE),
             (_r(etat="a_trier", categorie="positive"), L.A_TRIER),
             (_r(categorie="positive", etat="repondue"), L.POSITIF),
             (_r(categorie="refus", etat="repondue"), L.REFUS),
             (_r(categorie="redirection", etat="repondue"), L.REPONDUE),
             (_r(categorie="demande_infos", actions=[{"type": "lien", "valeur": "x", "faite": False}]), L.ACTION),
             (_r(categorie="demande_infos"), L.A_REPONDRE),
             (_r(type="automatique"), L.AUTOMATIQUE), (_r(categorie="autre"), L.AUTRE)]
    for r, attendu in ordre:
        assert L.categorie_reponse(r) == attendu


# ─── D280 : « À faire » en boîte de réception, archivage de Kenza ──────────────
def _ouvrir_action(uid):
    from boite import a_faire
    with SessionLocal() as db:
        r = db.query(ReponseMail).one()
        r.actions = [a_faire.nouvelle("repondre", "", r.message_id, r.recu_le)]
        db.commit()


def _action(uid):
    from boite import a_faire
    with SessionLocal() as db:
        return a_faire.action(db.query(ReponseMail).one())


def test_a_faire_reste_en_reception_puis_archive_par_kenza_ferme(monde):
    s = monde.serveur
    _ouvrir_action(monde.uid)
    L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    assert libelles_de(s, monde.refus) == [INBOX, A_FAIRE]            # reste dans la boîte de réception
    with SessionLocal() as db:
        ligne = db.query(LibelleGmail).filter_by(message_id=_mid(s, monde.refus)).one()
        assert (ligne.etat, ligne.archive) == ("a_faire", False)
    assert _action(monde.uid)["fil"]                                  # conversation notée
    m = next(x for x in s.dossiers[RECEPTION] if x["uid"] == monde.refus)
    m["libelles"].remove(INBOX)                                       # Kenza l'archive dans Gmail
    r = L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique, seulement_a_faire=True), fabrique=s.fabrique)
    assert r["fermees"] == 1 and _action(monde.uid)["fermee_par"] == "archive"
    assert libelles_de(s, monde.refus) == [REFUS]                     # « À faire » remplacé par le mode


def test_archivage_par_l_application_jamais_un_geste_de_kenza(monde):
    """Mail sorti par l'application avant D280 : jamais remis tout seul ni fermé ;
    au passage, remis s'il est choisi, et son archivage suivant est celui de Kenza."""
    s = monde.serveur
    L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    assert libelles_de(s, monde.refus) == [REFUS]                     # archivé par l'application
    _ouvrir_action(monde.uid)
    plan = L.planifier(monde.uid, fabrique=s.fabrique)
    assert next(m for m in plan["mails"] if m["uid"] == monde.refus)["a_choisir"]
    r = L.appliquer(monde.uid, plan, fabrique=s.fabrique)
    assert r["fermees"] == 0 and _action(monde.uid)["etat"] == "ouverte"
    assert INBOX not in libelles_de(s, monde.refus)                   # jamais remis tout seul
    with SessionLocal() as db:
        rid = db.query(ReponseMail.id).scalar()
    plan = L.planifier(monde.uid, fabrique=s.fabrique, passage=True, revenir={rid})
    assert L.appliquer(monde.uid, plan, fabrique=s.fabrique)["fermees"] == 0
    assert sorted(libelles_de(s, monde.refus)) == sorted([INBOX, A_FAIRE])
    with SessionLocal() as db:
        assert db.query(LibelleGmail).filter_by(message_id=_mid(s, monde.refus)).one().archive is False
    m = next(x for x in s.dossiers[RECEPTION] if x["uid"] == monde.refus)
    m["libelles"].remove(INBOX)                                       # maintenant, c'est Kenza
    assert L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)["fermees"] == 1


def test_passage_sans_le_choisir_action_sans_objet_reste_dehors(monde):
    s = monde.serveur
    L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    _ouvrir_action(monde.uid)
    plan = L.planifier(monde.uid, fabrique=s.fabrique, passage=True, revenir=set())
    assert L.appliquer(monde.uid, plan, fabrique=s.fabrique)["fermees"] == 1
    assert _action(monde.uid)["fermee_par"] == "sans_objet" and libelles_de(s, monde.refus) == [REFUS]


def test_archive_sans_le_libelle_a_faire_ne_ferme_rien(monde):
    """D280 : un archivage ne ferme une action que si l'application avait posé et noté « À faire »."""
    s = monde.serveur
    _ouvrir_action(monde.uid)
    m = next(x for x in s.dossiers[RECEPTION] if x["uid"] == monde.refus)
    m["libelles"] = []                                                # archivé avant tout rangement
    r = L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    assert r["fermees"] == 0 and _action(monde.uid)["etat"] == "ouverte"
    assert libelles_de(s, monde.refus) == [A_FAIRE]                  # « À faire », laissé hors de la boîte


@pytest.mark.parametrize("archive", [False, True])
def test_retirer_a_faire_dans_gmail_ferme_l_action_le_mail_reste_ou_il_est(monde, archive):
    """Règle D280 : une action ouverte se ferme toujours depuis Gmail, aussi en retirant « À faire »."""
    from boite import a_faire
    s = monde.serveur
    _ouvrir_action(monde.uid)
    L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    m = next(x for x in s.dossiers[RECEPTION] if x["uid"] == monde.refus)
    m["libelles"] = [] if archive else [INBOX]                       # geste de Kenza dans Gmail
    r = L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    a = _action(monde.uid)
    assert r["fermees"] == 1 and (a["etat"], a["fermee_par"]) == ("fermee", a_faire.PAR_LIBELLE)
    assert libelles_de(s, monde.refus) == ([REFUS] if archive else [INBOX, REFUS])   # jamais déplacé


def test_hors_de_la_boite_jamais_vu_dedans_se_ferme_en_retirant_le_libelle(monde):
    """« À faire » hors de la boîte de réception (archivé avant le relevé) : l'archiver ne peut rien
    dire, retirer le libellé si."""
    s = monde.serveur
    _ouvrir_action(monde.uid)
    m = next(x for x in s.dossiers[RECEPTION] if x["uid"] == monde.refus)
    m["libelles"] = []
    L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    assert libelles_de(s, monde.refus) == [A_FAIRE] and _action(monde.uid)["etat"] == "ouverte"
    m["libelles"] = []
    r = L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    assert r["fermees"] == 1 and libelles_de(s, monde.refus) == [REFUS]


def test_retrait_par_l_application_ne_compte_jamais(monde):
    """Action fermée dans l'application : l'application retire « À faire » ; ce n'est pas un geste de
    Kenza, rien n'est fermé une deuxième fois. Coupé avant d'écrire puis repris : pareil."""
    from boite import a_faire
    s = monde.serveur
    _ouvrir_action(monde.uid)
    L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    boite_db.fermer_action(monde.uid, _reponse_id(), a_faire.PAR_REPONSE, maintenant_utc())
    s.couper_au_store, s.coupe_apres_ecriture = 1, True      # écrit, réponse perdue
    with pytest.raises(L.Coupure):
        L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    r = L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    assert r["fermees"] == 0 and _action(monde.uid)["fermee_par"] == a_faire.PAR_REPONSE
    _d_accord(monde)


def _action_de(s, uid):
    from boite import a_faire
    with SessionLocal() as db:
        return a_faire.action(db.query(ReponseMail).filter_by(message_id=_mid(s, uid)).one())


def _reponse_id():
    with SessionLocal() as db:
        return db.query(ReponseMail).one().id


def _d_accord(monde):
    """La base et Gmail disent la même chose, mail par mail : libellé noté = libellé Chasseur porté ;
    « archivé par nous » = hors de la boîte de réception ; « À faire » vu dedans = dedans."""
    s = monde.serveur
    with SessionLocal() as db:
        lignes = {x.message_id: x for x in db.query(LibelleGmail).filter_by(user_id=monde.uid)}
    for m in s.dossiers[RECEPTION]:
        mid = _mid(s, m["uid"])
        if mid not in lignes:
            continue
        x, libs = lignes[mid], libelles_de(s, m["uid"])
        assert [y for y in libs if y.startswith("Chasseur")] == [x.libelle], (mid, libs, x.libelle)
        if x.archive:
            assert INBOX not in libs, mid
        if x.etat == "a_faire":
            assert INBOX in libs, mid
        assert x.etat != L.EN_ECRITURE, mid


@pytest.mark.parametrize("apres_ecriture", [False, True])
@pytest.mark.parametrize("au_store", [1, 2, 3])
def test_coupure_en_plein_rangement_puis_reprise_sans_risque(monde, au_store, apres_ecriture):
    """Coupure à chaque étape d'écriture, STORE fait ou non : jamais de désaccord après la reprise,
    le geste de Kenza fermé une fois, le compte de ce qui était fait avant la coupure."""
    from boite import a_faire
    s = monde.serveur
    _ouvrir_action(monde.uid)
    u2 = s.ajouter(mail("RH <rh@gamma.fr>", "Re: candidature", "nous ne donnerons pas suite",
                        repond_a=monde.ids["stage"]), libelles=[INBOX])
    boite_db.appliquer(monde.uid, faire(monde.uid, s)["decisions"])
    L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    # Kenza archive l'« À faire » ; le deuxième refus sera sorti par l'application, l'envoi rangé
    m = next(x for x in s.dossiers[RECEPTION] if x["uid"] == monde.refus)
    m["libelles"] = [utf7_imap(A_FAIRE)]
    for x in s.dossiers[RECEPTION]:
        if x["uid"] == u2:
            x["libelles"] = [INBOX]
    with SessionLocal() as db:
        db.query(LibelleGmail).filter_by(message_id=_mid(s, u2)).delete()
        db.commit()
    s.couper_au_store, s.coupe_apres_ecriture = au_store, apres_ecriture
    try:
        L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
        coupe = None
    except L.Coupure as e:
        coupe = e.sortie
    assert coupe is not None and coupe["ranges"] == 0          # un seul lot : rien de confirmé avant
    assert _action_de(s, monde.refus)["fermee_par"] == a_faire.PAR_ARCHIVE   # geste de Kenza, fermé avant d'écrire
    plan = L.planifier(monde.uid, fabrique=s.fabrique)
    r = L.appliquer(monde.uid, plan, fabrique=s.fabrique)
    assert r["fermees"] == 0
    _d_accord(monde)
    # Une troisième passe ne change plus rien
    r = L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    assert r["ranges"] == 0
    _d_accord(monde)
    assert INBOX not in libelles_de(s, u2)
    with SessionLocal() as db:
        assert db.query(LibelleGmail).filter_by(message_id=_mid(s, u2)).one().archive


def test_mail_rattache_par_le_domaine_seul_jamais_archive(monde):
    """Règle D280 : ni fil, ni adresse écrite : libellé possible, jamais sorti de la boîte de réception."""
    s = monde.serveur
    u = s.ajouter(mail("Paul <paul@gamma.fr>", "Votre candidature de stage", "nous ne donnerons pas suite"), libelles=[INBOX])
    boite_db.appliquer(monde.uid, faire(monde.uid, s)["decisions"])
    plan = L.planifier(monde.uid, fabrique=s.fabrique)
    p = next(x for x in plan["mails"] if x["uid"] == u)
    assert p["garde"] == L.DOMAINE_SEUL and not p["archive"]
    L.appliquer(monde.uid, plan, fabrique=s.fabrique)
    assert libelles_de(s, u) == [INBOX, REFUS]
    assert INBOX not in libelles_de(s, monde.refus)               # le refus de l'adresse écrite, lui, sort


def test_mail_du_domaine_dans_la_conversation_d_un_envoi_peut_sortir(monde):
    s = monde.serveur
    u = s.ajouter(mail("Paul <paul@gamma.fr>", "Votre candidature de stage", "nous ne donnerons pas suite"), libelles=[INBOX])
    for x in s.dossiers[RECEPTION]:
        if x["uid"] in (u, monde.envoi):
            x["fil"] = 4242
    boite_db.appliquer(monde.uid, faire(monde.uid, s)["decisions"])
    L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    assert libelles_de(s, u) == [REFUS]


def test_libelle_accentue_cherche_en_utf8(monde):
    """Gmail ne trouve rien pour « Chasseur/À faire » écrit en UTF-7 : recherche en UTF-8 littéral."""
    from boite.imap import Lecture, chaine
    s = monde.serveur
    _ouvrir_action(monde.uid)
    L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    with Lecture({"identifiant": s.identifiant, "mot_de_passe": s.mot_de_passe, "imap_hote": "x"}, s.fabrique,
                 libelles=True) as lec:
        lec.examiner(RECEPTION)
        assert lec.chercher("X-GM-LABELS", chaine(utf7_imap(A_FAIRE))) == []
        assert lec.chercher_libelle(A_FAIRE) == [monde.refus]
        assert lec.chercher_libelle(REFUS) == [monde.envoi]


def test_a_faire_jamais_vu_en_reception_reste_ouverte(monde):
    s = monde.serveur
    m = next(x for x in s.dossiers[RECEPTION] if x["uid"] == monde.refus)
    m["libelles"].remove(INBOX)                                       # filtre de Kenza : jamais en réception
    _ouvrir_action(monde.uid)
    for _ in range(2):
        r = L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
        assert r["fermees"] == 0
    assert libelles_de(s, monde.refus) == [A_FAIRE] and _action(monde.uid)["etat"] == "ouverte"


def test_action_fermee_passe_au_libelle_du_mode_et_sort(monde):
    s = monde.serveur
    _ouvrir_action(monde.uid)
    L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    from boite import a_faire
    from database.dates import maintenant_utc
    with SessionLocal() as db:
        rid = db.query(ReponseMail.id).scalar()
    boite_db.fermer_action(monde.uid, rid, a_faire.PAR_REPONSE, maintenant_utc())
    r = L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    assert r["archives"] == 1 and libelles_de(s, monde.refus) == [REFUS]


def test_anciens_libelles_de_categorie_et_doubles_retires(monde):
    s = monde.serveur
    m = next(x for x in s.dossiers[RECEPTION] if x["uid"] == monde.refus)
    m["libelles"] += [utf7_imap(x) for x in ("Chasseur/Stage/Refus", "Chasseur/Stage/Action à faire",
                                             "Chasseur/À rattacher")]
    L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    assert sorted(libelles_de(s, monde.refus)) == sorted(["Chasseur/À rattacher", REFUS])



def test_passage_lecture_seule_puis_appliquer(monde, capsys):
    """scripts/passer_libelles.py : liste et volumes sans rien changer ; --appliquer
    retire l'ancien libellé d'un mail non rattaché de la même conversation, sans
    le déplacer ; un mail personnel hors des conversations suivies reste intact."""
    from scripts import passer_libelles as script
    s = monde.serveur
    ancien = utf7_imap("Chasseur/Stage/Refus")
    for uid in (monde.refus, monde.perso):
        next(x for x in s.dossiers[RECEPTION] if x["uid"] == uid)["libelles"].append(ancien)
    candidature = s.ajouter(envoye("<vieille@gmail.com>"), libelles=["\\Sent", ancien])   # d'avant le Message-ID noté
    fil_refus = 1000 + monde.refus
    next(x for x in s.dossiers[RECEPTION] if x["uid"] == candidature)["fil"] = fil_refus
    next(x for x in s.dossiers[RECEPTION] if x["uid"] == monde.refus)["fil"] = fil_refus
    s.libelles_crees.append(ancien)
    assert script.main(["--utilisateur", str(monde.uid)], fabrique=s.fabrique) == 0
    out = capsys.readouterr().out
    assert "Chasseur/Stage/Refus → Chasseur/Stage : 2" in out and "dont 1 non rattaché(s)" in out
    assert "hors d'une conversation suivie : laissé intact 1" in out
    assert "Lecture seule" in out and "ne donnerons" not in out and "Samedi" not in out
    assert ecritures(s) == []
    assert script.main(["--utilisateur", str(monde.uid), "--appliquer"], fabrique=s.fabrique) == 0
    assert libelles_de(s, monde.refus) == [REFUS]
    assert libelles_de(s, candidature) == ["\\Sent", REFUS]               # même conversation : jamais déplacé
    assert libelles_de(s, monde.perso) == [INBOX, "Chasseur/Stage/Refus"]   # hors conversation : intact
    assert not any(c in ("EXPUNGE", "UID MOVE", "DELETE", "UID COPY") for c, _ in s.commandes)


def test_raisons_de_fermeture_communes():
    from boite import a_faire
    assert (L.PAR_ARCHIVE, L.PAR_SANS_OBJET, L.PAR_LIBELLE) == (a_faire.PAR_ARCHIVE, a_faire.PAR_SANS_OBJET,
                                                               a_faire.PAR_LIBELLE)


def test_passage_coupe_dit_ce_qui_est_fait_et_reprend(monde, capsys):
    """--appliquer coupé (ConnectionResetError pendant SEARCH, ou en pleine écriture) : il dit combien de
    mails étaient traités, et la même commande relancée finit le travail, base et Gmail d'accord."""
    from scripts import passer_libelles as script
    s = monde.serveur
    vrai = s.fabrique

    def coupe_au_search(*a):
        conn = vrai(*a)
        conn.uid = lambda *x: (_ for _ in ()).throw(ConnectionResetError()) if x[0] == "SEARCH" else type(
            conn).uid(conn, *x)
        return conn
    assert script.main(["--utilisateur", str(monde.uid), "--appliquer"], fabrique=coupe_au_search) == 1
    err = capsys.readouterr().err
    assert "connexion coupée pendant SEARCH" in err and "rien n'a été écrit" in err
    assert ecritures(s) == []
    s.couper_au_store = 2
    assert script.main(["--utilisateur", str(monde.uid), "--appliquer"], fabrique=s.fabrique) == 1
    err = capsys.readouterr().err
    assert "Avant la coupure : 0 mail(s) traité(s)" in err and "revenu(s) dedans" in err
    assert script.main(["--utilisateur", str(monde.uid), "--appliquer"], fabrique=s.fabrique) == 0
    out = capsys.readouterr().out
    assert "revenu(s) dedans" in out
    _d_accord(monde)
    assert libelles_de(s, monde.refus) == [REFUS]


def test_adresse_notee_contactee_compte_comme_adresse_ecrite(monde):
    """Une adresse notée contactée (donnée par un mail, écrite à la main) est un lien fort : le mail peut sortir."""
    from database.dedup_db import ajouter_emails_contactes
    s = monde.serveur
    ajouter_emails_contactes(monde.uid, "stage", ["paul@gamma.fr"])
    u = s.ajouter(mail("Paul <paul@gamma.fr>", "Votre candidature de stage", "nous ne donnerons pas suite"),
                  libelles=[INBOX])
    boite_db.appliquer(monde.uid, faire(monde.uid, s)["decisions"])
    L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    assert libelles_de(s, u) == [REFUS]


def test_bounce_lien_fort_par_l_adresse_visee():
    from types import SimpleNamespace as N
    assert L.lien_fort(N(envoi_id=None, type="bounce", adresse="RH@gamma.fr", expediteur="mailer-daemon@x.com"),
                       {"rh@gamma.fr"})
    assert not L.lien_fort(N(envoi_id=None, type="humaine", adresse="", expediteur="paul@gamma.fr"), {"rh@gamma.fr"})
    assert L.lien_fort(N(envoi_id=3, type="humaine", adresse="", expediteur="paul@gamma.fr"), set())


def test_annuler_apres_j_ai_postule_remet_le_mail_ou_il_etait(monde):
    """D288 : « J'ai postulé » range le mail (libellé du mode, hors de la boîte
    de réception) ; « Annuler » le remet exactement où il était : boîte de
    réception et « À faire ». La demande s'efface une fois faite."""
    from boite import a_faire
    s = monde.serveur
    with SessionLocal() as db:
        r = db.query(ReponseMail).one()
        r.actions = [a_faire.nouvelle("postuler", "https://jobs.gamma.fr", r.message_id, r.recu_le)]
        db.commit()
        rid = r.id

    def ranger():
        return L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique, seulement_a_faire=True),
                           fabrique=s.fabrique)
    ranger()
    assert libelles_de(s, monde.refus) == [INBOX, A_FAIRE]            # avant le clic
    assert boite_db.postule(monde.uid, rid, maintenant_utc())
    ranger()
    assert libelles_de(s, monde.refus) == [REFUS]                     # rangé sous le mode, sorti de la boîte
    assert boite_db.annuler_postule(monde.uid, rid)
    assert _action(monde.uid)["etat"] == "ouverte" and _action(monde.uid)[a_faire.REMETTRE]
    r = ranger()
    assert r["remis"] == 1 and sorted(libelles_de(s, monde.refus)) == sorted([INBOX, A_FAIRE])
    assert a_faire.REMETTRE not in _action(monde.uid)                 # fait : demande effacée
    assert ranger()["ranges"] == 0                                    # rien de plus au relevé suivant
    assert sorted(libelles_de(s, monde.refus)) == sorted([INBOX, A_FAIRE])
    # Archivé ensuite par la personne : c'est son geste, l'action se ferme comme avant
    m = next(x for x in s.dossiers[RECEPTION] if x["uid"] == monde.refus)
    m["libelles"].remove(INBOX)
    assert ranger()["fermees"] == 1 and _action(monde.uid)["fermee_par"] == "archive"


def test_annuler_avant_tout_rangement_rien_ne_bouge(monde):
    from boite import a_faire
    s = monde.serveur
    with SessionLocal() as db:
        r = db.query(ReponseMail).one()
        r.actions = [a_faire.nouvelle("postuler", "https://jobs.gamma.fr", r.message_id, r.recu_le)]
        db.commit()
        rid = r.id
    L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique), fabrique=s.fabrique)
    assert boite_db.postule(monde.uid, rid, maintenant_utc()) and boite_db.annuler_postule(monde.uid, rid)
    L.appliquer(monde.uid, L.planifier(monde.uid, fabrique=s.fabrique, seulement_a_faire=True), fabrique=s.fabrique)
    assert libelles_de(s, monde.refus) == [INBOX, A_FAIRE] and _action(monde.uid)["etat"] == "ouverte"
