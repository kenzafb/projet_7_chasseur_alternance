"""scripts/nettoyer_boite_alternance.py (D233) avec le faux serveur IMAP."""
import importlib.util
import mailbox
import stat
from datetime import datetime, timezone
from email import message_from_bytes
from pathlib import Path

import pytest

from boite.imap import CommandeInterdite, Ecriture, ErreurImap, Lecture
from database.connexion import SessionLocal, engine
from database.models import Entreprise, EntrepriseMode, Envoi, ReponseMail
from tests.faux_imap import CORBEILLE, RECEPTION, FauxServeurImap

_spec = importlib.util.spec_from_file_location(
    "nettoyer_boite_alternance", Path(__file__).resolve().parent.parent / "scripts" / "nettoyer_boite_alternance.py")
N = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(N)

MOI = "moi@gmail.com"
COMPTE = {"preset": "gmail", "identifiant": MOI, "mot_de_passe": "mdp", "adresse": MOI}


def _mail(mid, de, a, quand, objet="Candidature", corps="Bonjour"):
    return (f"Message-ID: {mid}\r\nFrom: {de}\r\nTo: {a}\r\nDate: {quand}\r\nSubject: {objet}\r\n"
            f"Content-Type: text/plain; charset=utf-8\r\n\r\n{corps}\r\nFrom the start\r\n").encode()


def _d(texte):
    return datetime.strptime(texte, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)


def _rfc(texte):
    return _d(texte).strftime("%a, %d %b %Y %H:%M:%S +0000")


@pytest.fixture
def archive(utilisateur):
    """Base : une entreprise envoyée en alternance (archive), ses envois et
    réponses ; une entreprise de stage. Boîte : les mêmes mails, plus des cas
    à exclure et un mail sans rapport."""
    _, uid = utilisateur("a@test.fr")
    with SessionLocal() as db:
        acme = Entreprise(user_id=uid, nom_commercial="ACME", siren="111111111")
        stage = Entreprise(user_id=uid, nom_commercial="STAGE SA", siren="222222222")
        db.add_all([acme, stage])
        db.flush()
        db.add(EntrepriseMode(entreprise_id=acme.id, user_id=uid, mode="alternance", mail_envoye=True, historique=True))
        db.add(EntrepriseMode(entreprise_id=stage.id, user_id=uid, mode="stage", mail_envoye=True))
        envois = [("<e1@x>", "rh@acme.fr", "2026-06-01 08:00"), ("<e2@x>", "rh@acme.fr", "2026-06-02 08:00"),
                  ("<e3@x>", "rh@acme.fr", "2026-06-03 08:00"), ("<e4@x>", "rh@acme.fr", "2026-06-04 08:00"),
                  ("<e5@x>", "rh@acme.fr", "2026-06-05 08:00"), ("<e6@x>", "rh@acme.fr", "2026-06-06 08:00"),
                  ("<archive-sent-9@chasseur>", "rh@acme.fr", "2026-06-07 08:00")]
        for mid, a, le in envois:
            db.add(Envoi(user_id=uid, entreprise_id=acme.id, mode="alternance", message_id=mid, destinataires=[a],
                         envoye_le=_d(le), origine="archive"))
        db.add(Envoi(user_id=uid, entreprise_id=stage.id, mode="stage", message_id="<s1@x>",
                     destinataires=["rh@stage.fr"], envoye_le=_d("2026-11-26 08:00")))
        reponses = [("<r1@x>", "rh@acme.fr", "2026-06-10 08:00", "humaine"),
                    ("<r2@x>", "mailer-daemon@googlemail.com", "2026-06-01 08:01", "bounce"),
                    ("<r3@x>", "rh@acme.fr", "2026-06-02 08:05", "automatique"),
                    ("<r4@x>", "rh@acme.fr", "2026-11-25 09:00", "humaine"),    # après le 24/11
                    ("<r5@x>", "rh@acme.fr", "2026-06-11 08:00", "humaine")]  # la boîte dit autre@acme.fr
        for mid, exp, le, type_ in reponses:
            db.add(ReponseMail(user_id=uid, message_id=mid, entreprise_id=acme.id, mode="alternance", recu_le=_d(le),
                               expediteur=exp, type=type_, etat="archive"))
        db.commit()
    s = FauxServeurImap(MOI, "mdp")
    ajout = lambda mid, de, a, le, **k: s.ajouter(_mail(mid, de, a, _rfc(le)), RECEPTION, **k)   # noqa: E731
    u = {
        "e1": ajout("<e1@x>", MOI, "rh@acme.fr", "2026-06-01 08:00", drapeaux={"\\Seen"}, libelles=["\\Sent"]),
        "e2": ajout("<e2@x>", MOI, "rh@acme.fr", "2026-06-02 08:00", drapeaux={"\\Seen", "\\Flagged"}),
        "e3": ajout("<e3@x>", MOI, "rh@acme.fr", "2026-06-03 08:00", libelles=["\\Sent", "\\Important"]),
        "e4": ajout("<e4@x>", MOI, "rh@acme.fr", "2026-06-04 08:00", libelles=["\\Sent", "Candidatures"]),
        "e5a": ajout("<e5@x>", MOI, "rh@acme.fr", "2026-06-05 08:00"),
        "e5b": ajout("<e5@x>", MOI, "rh@acme.fr", "2026-06-05 08:00"),
        "e6": ajout("<e6@x>", MOI, "autre@acme.fr", "2026-06-06 08:00"),        # destinataires différents
        "r1": ajout("<r1@x>", "rh@acme.fr", MOI, "2026-06-10 08:00", libelles=["\\Inbox"]),
        "r2": ajout("<r2@x>", "mailer-daemon@googlemail.com", MOI, "2026-06-01 08:01"),
        "r3": ajout("<r3@x>", "rh@acme.fr", MOI, "2026-06-02 08:05", drapeaux={"\\Seen"}),
        "r4": ajout("<r4@x>", "rh@acme.fr", MOI, "2026-11-25 09:00"),
        "r5": ajout("<r5@x>", "autre@acme.fr", MOI, "2026-06-11 08:00"),
        "s1": ajout("<s1@x>", MOI, "rh@stage.fr", "2026-11-26 08:00"),
        "perso": ajout("<perso@x>", "ami@gmail.com", MOI, "2026-06-15 08:00"),
    }
    return uid, s, u


def _base_chemin():
    return Path(engine.url.database)


def _liste(uid, s, tmp_path):
    return N.executer_liste(_base_chemin(), uid, COMPTE, tmp_path / "liste.txt", s.fabrique)


def test_liste_en_lecture_seule(archive, tmp_path):
    uid, s, u = archive
    r = _liste(uid, s, tmp_path)
    sel = r["selection"]
    assert sorted(x["uid"] for x in sel["selection"]) == sorted([u["e1"], u["r1"], u["r2"], u["r3"]])
    assert r["nombres"]["par_categorie"] == {"envoi": 1, "humaine": 1, "automatique": 1, "bounce": 1}
    raisons = {e["message_id"]: e["raison"] for e in sel["exclus"]}
    assert raisons == {
        "<e2@x>": "étoilé", "<e3@x>": "marqué important", "<e4@x>": "libellé personnel « Candidatures »",
        "<e5@x>": "2 mails avec ce Message-ID", "<e6@x>": "données en base différentes (destinataires)",
        "<archive-sent-9@chasseur>": "sans vrai Message-ID (retrouvé par son seul numéro)",
        "<r4@x>": "daté après le 24/11", "<r5@x>": "données en base différentes (expéditeur)"}
    # lecture seule : aucune écriture, aucun corps lu, ni stage ni mail perso regardés
    assert set(s.noms()) <= {"CAPABILITY", "LOGIN", "LIST", "EXAMINE", "UID SEARCH", "UID FETCH", "LOGOUT"}
    assert not s.lus
    assert ("[Gmail]/Tous les messages", u["perso"]) not in s.entetes_lus
    assert ("[Gmail]/Tous les messages", u["s1"]) not in s.entetes_lus
    assert r["seen_changes"] == 0 and s.drapeaux(u["r1"]) == set()
    texte = (tmp_path / "liste.txt").read_text()
    assert stat.S_IMODE((tmp_path / "liste.txt").stat().st_mode) == 0o600
    assert "2026-06-01 10:00 | envoyé | rh@acme.fr | Candidature | envoi | ACME" in texte
    assert "étoilé |" in texte and "Bonjour" not in texte
    assert r["empreinte"] == sel["empreinte"]


def test_appliquer_refuse_une_selection_differente(archive, tmp_path):
    uid, s, u = archive
    r = N.executer_appliquer(_base_chemin(), uid, COMPTE, "0000000000000000", tmp_path, s.fabrique)
    assert "a changé" in r["refus"]
    assert not list(tmp_path.glob("*.mbox")) and not s.dossiers[CORBEILLE]
    assert not {"SELECT", "UID MOVE", "UID STORE"} & set(s.noms())


def test_appliquer_sauvegarde_puis_corbeille(archive, tmp_path):
    uid, s, u = archive
    empreinte = _liste(uid, s, tmp_path)["empreinte"]
    avant_autres = {m["uid"]: set(m["drapeaux"]) for m in s.dossiers[RECEPTION]}
    r = N.executer_appliquer(_base_chemin(), uid, COMPTE, empreinte, tmp_path / "sauvegardes", s.fabrique)
    assert r["ok"] and r["deplaces"] == 4 and r["en_corbeille"] == 4 and r["restes"] == 0
    assert r["seen_changes"] == 0 and r["autres_disparus"] == 0
    # sauvegarde : 4 mails, relisibles, droits 600
    (mbox,) = (tmp_path / "sauvegardes").glob("boite_alternance_*.mbox")
    assert stat.S_IMODE(mbox.stat().st_mode) == 0o600
    relus = {m["Message-ID"] for m in mailbox.mbox(mbox)}
    assert relus == {"<e1@x>", "<r1@x>", "<r2@x>", "<r3@x>"}
    # octets exacts : chaque mail relu a le SHA-256 de l'original du serveur
    import hashlib
    import json
    manifeste = json.loads(mbox.with_suffix(".manifeste.json").read_text())
    originaux = {str(message_from_bytes(m["octets"])["Message-ID"]): m["octets"] for m in s.dossiers[CORBEILLE]}
    assert [m["sha256"] for m in manifeste] == N.empreintes_mboxrd(mbox)
    assert {m["message_id"]: m["sha256"] for m in manifeste} == \
        {k: hashlib.sha256(v).hexdigest() for k, v in originaux.items()}
    # corbeille : exactement eux ; les autres mails sont intacts, drapeaux compris
    assert s.message_ids(CORBEILLE) == relus
    restants = {m["uid"]: m["drapeaux"] for m in s.dossiers[RECEPTION]}
    assert set(restants) == set(avant_autres) - {u["e1"], u["r1"], u["r2"], u["r3"]}
    assert all(restants[x] == avant_autres[x] for x in restants)
    # jamais d'effacement définitif
    assert not {"EXPUNGE", "CLOSE", "UID STORE", "STORE", "UID COPY"} & set(s.noms())
    assert "UID MOVE" in s.noms() and r["commandes"].count("MOVE") == 1


def test_dernier_controle_ecarte_un_mail_etoile_entre_temps(archive):
    uid, s, u = archive
    with Lecture(COMPTE, s.fabrique, libelles=True) as lecture:
        lecture.examiner(RECEPTION)
        validite = lecture.uidvalidity
    next(m for m in s.dossiers[RECEPTION] if m["uid"] == u["r1"])["drapeaux"].add("\\Flagged")
    with Ecriture(COMPTE, s.fabrique) as e:
        r = e.deplacer_vers_corbeille(RECEPTION, [u["e1"], u["r1"]], validite, controle=N.raison_libelles)
    assert r["deplaces"] == [u["e1"]] and r["ecartes"] == {u["r1"]: "étoilé"}
    assert s.message_ids(CORBEILLE) == {"<e1@x>"}


def test_refus_sans_move_ou_si_la_numerotation_a_change(archive):
    uid, s, u = archive
    s.avec_move = False
    with Ecriture(COMPTE, s.fabrique) as e, pytest.raises(CommandeInterdite):
        e.deplacer_vers_corbeille(RECEPTION, [u["e1"]], "7")
    s.avec_move, s.uidvalidity = True, 8
    with Ecriture(COMPTE, s.fabrique) as e, pytest.raises(ErreurImap, match="UIDVALIDITY"):
        e.deplacer_vers_corbeille(RECEPTION, [u["e1"]], "7")
    assert not s.dossiers[CORBEILLE] and "UID MOVE" not in s.noms() and "CLOSE" not in s.noms()


def test_libelles_jamais_lus_par_la_lecture_ordinaire(archive):
    uid, s, u = archive
    with Lecture(COMPTE, s.fabrique) as lecture:
        lecture.examiner(RECEPTION)
        with pytest.raises(CommandeInterdite):
            lecture.drapeaux_et_libelles([u["e1"]])
        with pytest.raises(CommandeInterdite):
            lecture._fetch([u["e1"]], "(UID X-GM-LABELS)")


def test_raison_libelles():
    assert N.raison_libelles({"drapeaux": {"\\Seen"}, "libelles": ["\\Inbox", "\\Sent"]}) is None
    assert N.raison_libelles({"drapeaux": set(), "libelles": ["\\Starred"]}) == "étoilé"
    assert N.raison_libelles({"drapeaux": set(), "libelles": ["Travail/Stage"]}) == "libellé personnel « Travail/Stage »"


def test_meme_date_accepte_l_heure_de_l_expediteur_relue_comme_utc():
    from datetime import timedelta
    pacifique = timezone(timedelta(hours=-8))
    entete = datetime(2026, 6, 1, 7, 0, tzinfo=pacifique)                         # 15:00 UTC
    assert N.meme_date(entete, datetime(2026, 6, 1, 15, 0, tzinfo=timezone.utc))   # bien converti
    assert N.meme_date(entete, datetime(2026, 6, 1, 7, 0, tzinfo=timezone.utc))    # heure locale gardée (D229)
    assert not N.meme_date(entete, datetime(2026, 6, 1, 11, 0, tzinfo=timezone.utc))
    assert not N.meme_date(None, datetime(2026, 6, 1, 7, 0, tzinfo=timezone.utc))



def test_remise_en_l_etat_du_vu_sans_close(archive):
    uid, s, u = archive
    with Ecriture(COMPTE, s.fabrique) as e:
        e.restaurer_vu(RECEPTION, a_retirer=[u["e1"]], a_remettre=[])
    assert "CLOSE" not in s.noms() and "\\Seen" not in s.drapeaux(u["e1"])


# ─── Sauvegarde aux octets exacts (mboxrd, SHA-256) ───────────────────────────
PIEGES = [
    b"From: a@b.fr\r\nX-MS-Has-Attach:\r\nMessage-ID: <p1@x>\r\nContent-Type: multipart/mixed; boundary=Z\r\n\r\n"
    b"--Z\r\nContent-Type: text/plain\r\n\r\nFrom here\r\n>From there\r\n>>From far\r\n\r\n\r\n--Z--\r\n",
    b"From: a@b.fr\r\nMessage-ID: <p2@x>\r\n\r\nsans fin de ligne",
    b"From: a@b.fr\nMessage-ID: <p3@x>\n\nfins LF seules\nFrom the start\n",
    b"From: a@b.fr\r\nMessage-ID: <p4@x>\r\n\r\nm\xc3\xa9lange\r\nLF seul\nCR seul\r fin\r\n\n",
]


def test_mboxrd_garde_les_octets_exacts(tmp_path):
    import hashlib
    chemin = tmp_path / "s.mbox"
    with open(chemin, "wb") as f:
        for o in PIEGES:
            N.ecrire_mboxrd(f, o)
    assert N.empreintes_mboxrd(chemin) == [hashlib.sha256(o).hexdigest() for o in PIEGES]
    manifeste = [{"message_id": f"<p{i}@x>", "sha256": hashlib.sha256(o).hexdigest()} for i, o in enumerate(PIEGES, 1)]
    N.verifier_sauvegarde(chemin, manifeste, {m["message_id"] for m in manifeste})   # lisible par mailbox aussi


def test_un_vrai_ecart_bloque_tout(tmp_path):
    import hashlib
    chemin = tmp_path / "s.mbox"
    with open(chemin, "wb") as f:
        for o in PIEGES:
            N.ecrire_mboxrd(f, o)
    manifeste = [{"message_id": f"<p{i}@x>", "sha256": hashlib.sha256(o).hexdigest()} for i, o in enumerate(PIEGES, 1)]
    ids = {m["message_id"] for m in manifeste}
    contenu = chemin.read_bytes()
    for altere in (contenu.replace(b"fins LF seules", b"fins LF seulEs"),      # un octet
                   contenu.replace(b"X-MS-Has-Attach:\r\n", b"X-MS-Has-Attach: \r\n"),   # réécriture d'un en-tête
                   contenu.replace(b"\r\nLF seul", b"\nLF seul"),            # une fin de ligne
                   contenu[:-1]):                                           # fichier tronqué
        chemin.write_bytes(altere)
        with pytest.raises(N.SauvegardeInvalide):
            N.verifier_sauvegarde(chemin, manifeste, ids)
    chemin.write_bytes(contenu)
    with pytest.raises(N.SauvegardeInvalide):   # un mail de la sélection manque
        N.verifier_sauvegarde(chemin, manifeste, ids | {"<absent@x>"})


def test_appliquer_ne_deplace_rien_si_la_sauvegarde_differe(archive, tmp_path, monkeypatch):
    uid, s, u = archive
    empreinte = _liste(uid, s, tmp_path)["empreinte"]
    ecrire = N.ecrire_mboxrd
    monkeypatch.setattr(N, "ecrire_mboxrd", lambda f, o: ecrire(f, o.replace(b"Bonjour", b"Bonsoir")))
    with pytest.raises(N.SauvegardeInvalide, match="SHA-256"):
        N.executer_appliquer(_base_chemin(), uid, COMPTE, empreinte, tmp_path / "sauvegardes", s.fabrique)
    assert not s.dossiers[CORBEILLE] and not {"SELECT", "UID MOVE", "UID STORE"} & set(s.noms())
