"""D265 : campagne robuste. Une entreprise en erreur n'arrête plus la
recherche ; l'envoi réessaie après une coupure SMTP passagère ; rappels de
la liste à valider ; garde-fou du minuteur ; prochaine campagne connue
pendant qu'elle tourne."""

import smtplib
import subprocess
from datetime import datetime, timedelta

import pytest

import spontanees.envoi as envoi
import spontanees.recherche_emails as se
from database.entreprises_db import (a_scraper, ajouter_entreprises, compter_a_scraper, lire_entreprises,
                                     sauvegarder_enrichissement)
from shared import config, extinction, garde_minuteur, smtp
from spontanees import campagne as C
from spontanees import lecture_site
from tests.conftest import _FausseConnexion, compte_verifie
from tests.test_campagne import PARIS, FausseHorloge, entreprises, lancer, monde, une_fois  # noqa: F401

MODE = "stage"


# ─── 1. Une entreprise en erreur n'arrête pas la recherche ───────────────────
@pytest.fixture
def uid(utilisateur):
    return utilisateur("a@test.fr", prenom="Alice")[1]


def _identifier(e, sites, recherche=None, log=None, **_):
    from spontanees.site_officiel import Verification
    url = f"https://{e['nom_commercial'].lower()}.fr"
    v = Verification(url=url, source="recherche", verifie=True, preuve="siren", detail="SIREN")
    return v, [v.resume()]


def _scraper(en_erreur):
    def faux(v, nom, dirigeant=None, **_):
        if nom in en_erreur:
            lecture_site._derniere["url"] = f"{v.url}/espagne"
            raise ValueError("invalid literal for int() with base 10: '8203Espagne'")
        return {"emails": [f"rh@{nom.lower()}.fr"], "telephones": [], "url_finale": v.url}
    return faux


def _jour(monkeypatch, jour: str):
    """Le jour de la campagne (date de l'erreur, reprise un autre jour)."""
    import database.dates as dates
    instant = datetime.fromisoformat(f"{jour}T03:00:00").replace(tzinfo=PARIS)
    monkeypatch.setattr(dates, "maintenant_affichage", lambda: instant)


def _par_nom(user_id):
    return {e["nom_commercial"]: e for e in lire_entreprises(user_id)}


def test_erreur_sur_une_entreprise_les_autres_continuent(uid, monkeypatch):
    ajouter_entreprises(uid, [{"siret": f"S{n}", "nom": n, "nom_commercial": n} for n in ("A", "B", "C")])
    monkeypatch.setattr(se, "identifier", _identifier)
    monkeypatch.setattr(se, "scraper_et_extraire", _scraper({"B"}))
    _jour(monkeypatch, "2026-12-10")
    logs = []
    se.main(uid, log_fn=logs.append)

    e = _par_nom(uid)
    assert e["A"]["emails_trouves"] == ["rh@a.fr"] and e["C"]["emails_trouves"] == ["rh@c.fr"]
    b = e["B"]
    assert not b["traite"] and b["emails_trouves"] == []
    assert b["site_web"] == "https://b.fr"                  # ce qui était trouvé avant l'erreur est gardé
    erreur = b["erreur_recherche"]
    assert erreur["nombre"] == 1 and erreur["type"] == "ValueError" and erreur["jour"] == "2026-12-10"
    assert erreur["page"] == "https://b.fr/espagne" and "8203Espagne" in erreur["message"]
    journal = "\n".join(logs)
    assert "Erreur sur B (ValueError" in journal and "Dernière page demandée : https://b.fr/espagne" in journal
    assert "Traceback" in journal and "reprise une fois au prochain lancement" in journal
    assert "Scraping terminé" in journal
    # Pas reprise le même jour : ni par la file, ni dans le compte de la campagne
    assert not a_scraper(b) and compter_a_scraper(uid) == 0


def test_reprise_une_fois_un_autre_jour_puis_plus_jamais(uid, monkeypatch):
    ajouter_entreprises(uid, [{"siret": "S1", "nom": "B", "nom_commercial": "B"}])
    monkeypatch.setattr(se, "identifier", _identifier)
    monkeypatch.setattr(se, "scraper_et_extraire", _scraper({"B"}))
    _jour(monkeypatch, "2026-12-10")
    se.main(uid, log_fn=lambda m: None)
    _jour(monkeypatch, "2026-12-11")
    assert compter_a_scraper(uid) == 1                      # un autre jour : reprise
    logs = []
    se.main(uid, log_fn=logs.append)
    assert _par_nom(uid)["B"]["erreur_recherche"]["nombre"] == 2
    assert any("ne sera plus reprise" in m for m in logs)
    _jour(monkeypatch, "2026-12-14")
    assert compter_a_scraper(uid) == 0 and not a_scraper(_par_nom(uid)["B"])
    logs = []
    se.main(uid, log_fn=logs.append)
    assert any("Tout traité" in m for m in logs)


def test_reprise_reussie_efface_l_erreur(uid, monkeypatch):
    ajouter_entreprises(uid, [{"siret": "S1", "nom": "B", "nom_commercial": "B"}])
    monkeypatch.setattr(se, "identifier", _identifier)
    monkeypatch.setattr(se, "scraper_et_extraire", _scraper({"B"}))
    _jour(monkeypatch, "2026-12-10")
    se.main(uid, log_fn=lambda m: None)
    _jour(monkeypatch, "2026-12-11")
    monkeypatch.setattr(se, "scraper_et_extraire", _scraper(set()))
    se.main(uid, log_fn=lambda m: None)
    b = _par_nom(uid)["B"]
    assert b["traite"] and b["emails_trouves"] == ["rh@b.fr"] and b["erreur_recherche"] is None


def test_erreur_hors_d_une_entreprise_garde_les_precedentes(uid, monkeypatch):
    """Le 10 décembre, contact@insertionservice.fr était perdu : l'erreur
    suivante remontait avant la sauvegarde."""
    ajouter_entreprises(uid, [{"siret": f"S{n}", "nom": n, "nom_commercial": n} for n in ("A", "B")])
    monkeypatch.setattr(se, "identifier", _identifier)
    monkeypatch.setattr(se, "scraper_et_extraire", _scraper(set()))
    appels = []

    def progression(pct, texte):
        appels.append(texte)
        if len(appels) == 2:
            raise RuntimeError("panne hors d'une entreprise")
    with pytest.raises(RuntimeError):
        se.main(uid, log_fn=lambda m: None, on_progress=progression)
    assert _par_nom(uid)["A"]["emails_trouves"] == ["rh@a.fr"]


# ─── 2. Envoi : nouvel essai après une coupure SMTP, jamais de doublon ───────
@pytest.fixture
def envoyeur(utilisateur, smtp_simule, monkeypatch):
    _, user_id = utilisateur("e@test.fr", prenom="Eve")
    compte_verifie(smtp_simule, user_id, "eve@gmail.com")
    ajouter_entreprises(user_id, [{"siret": f"S{i}", "nom": f"Ent {i}"} for i in range(3)])
    liste = lire_entreprises(user_id)
    for i, e in enumerate(liste):
        e["emails_trouves"] = [f"rh{i}@ent{i}.fr"]
    sauvegarder_enrichissement(user_id, liste)
    monkeypatch.setattr(envoi, "PAUSE_ENTRE_MAILS", (0, 0))
    return user_id, smtp_simule


def _connexion_coupee(monkeypatch, combien: int):
    """Les `combien` prochaines connexions au serveur SMTP sont réinitialisées."""
    reste = [combien]
    connect = _FausseConnexion.connect

    def coupee(self, hote, port):
        if reste[0] > 0:
            reste[0] -= 1
            raise ConnectionResetError(104, "Connection reset by peer")
        return connect(self, hote, port)
    monkeypatch.setattr(_FausseConnexion, "connect", coupee)


def test_erreur_passagere_reconnue():
    with pytest.raises(smtp.ErreurSmtp) as e:
        raise smtp.ErreurSmtp(smtp.SERVEUR, "x", passagere=True, etape="connexion")
    assert e.value.passagere and e.value.etape == "connexion"


def test_coupure_smtp_puis_le_meme_mail(envoyeur, monkeypatch):
    user_id, serveur = envoyeur
    _connexion_coupee(monkeypatch, 2)
    essais = []
    r = envoi.main(user_id, log_fn=lambda m: None, reprise=lambda err, n: essais.append((n, err.etape)) or True)
    assert r["envoyes"] == 3 and r["echecs"] == 0
    assert essais == [(1, "connexion"), (2, "connexion")]
    assert sorted(m[2][0] for m in serveur.messages) == ["rh0@ent0.fr", "rh1@ent1.fr", "rh2@ent2.fr"]


def test_sans_nouvel_essai_le_reste_reste_pret(envoyeur, monkeypatch):
    user_id, serveur = envoyeur
    _connexion_coupee(monkeypatch, 1)
    with pytest.raises(envoi.EnvoiInterrompu):
        envoi.main(user_id, log_fn=lambda m: None, reprise=lambda err, n: False)
    assert serveur.messages == [] and len(envoi.pretes(user_id, "alternance")) == 3
    envoi.main(user_id, log_fn=lambda m: None, reprise=lambda err, n: True)
    adresses = [m[2][0] for m in serveur.messages]
    assert sorted(adresses) == ["rh0@ent0.fr", "rh1@ent1.fr", "rh2@ent2.fr"]    # chacune une fois


def test_coupure_pendant_la_remise_jamais_renvoye(envoyeur, monkeypatch):
    user_id, serveur = envoyeur
    envoi_vrai, coupe = _FausseConnexion.send_message, [1]

    def remise(self, message, from_addr, to_addrs):
        if coupe[0]:
            coupe[0] -= 1
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
        return envoi_vrai(self, message, from_addr, to_addrs)
    monkeypatch.setattr(_FausseConnexion, "send_message", remise)
    logs = []
    r = envoi.main(user_id, log_fn=logs.append, reprise=lambda err, n: pytest.fail("pas de nouvel essai"))
    assert r["envoyes"] == 2 and r["incertains"] == 1
    incertaine = next(e for e in lire_entreprises(user_id) if e["mail_note"] == envoi.NOTE_INCERTAIN)
    assert incertaine["mail_envoye"] and incertaine["mail_destinataires"]
    assert any("le mail a pu partir" in m for m in logs)
    assert envoi.pretes(user_id, "alternance") == []
    serveur.messages.clear()
    envoi.main(user_id, log_fn=lambda m: None)
    assert serveur.messages == []                            # jamais renvoyé


def test_campagne_reessaie_avec_un_delai_croissant(monde, monkeypatch):
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    _connexion_coupee(monkeypatch, 3)
    lancer(monde, une_fois("Envoyer"))
    assert len(monde.smtp.messages) == 3
    assert monde.telegram.a_dit("🔁 stage : envoi en pause") and monde.telegram.a_dit("✅ stage : 3 emails envoyés")
    pauses = [t for t in monde.telegram.messages if t.startswith("🔁")]
    assert len(pauses) == 1 and "(essai 2)" in pauses[0]     # un message Telegram, les suivants au journal


def test_campagne_arret_a_l_heure_limite_les_mails_restent_prets(monde, monkeypatch):
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    _connexion_coupee(monkeypatch, 10_000)
    lancer(monde, une_fois("Envoyer"), heure_limite="11:00")
    assert monde.smtp.messages == []
    assert monde.telegram.a_dit("restent prêts pour la campagne suivante")
    assert monde.campagne.horloge.maintenant() < datetime(2026, 11, 26, 11, 30, tzinfo=PARIS)
    assert len(envoi.pretes(monde.uid, MODE)) == 3


def test_delais_de_reprise_croissants_jusqu_a_l_heure_limite():
    import types
    horloge = FausseHorloge(heure=14)
    faux_reseau = types.SimpleNamespace(perdu_depuis=None, secondes_coupees=0, attendre=lambda ou: True,
                                        en_ligne=lambda: True)
    c = C.Campagne(1, [MODE], C.Reglages().verifier(), None, horloge, reseau=faux_reseau)
    c.limite = horloge.t.replace(hour=16)
    reprise = c._reprise_smtp(MODE, dans_fil=True)
    err = smtp.ErreurSmtp(smtp.SERVEUR, "coupé.", passagere=True, etape="connexion")
    attentes, essai = [], 0
    while True:
        essai += 1
        avant = horloge.t
        if not reprise(err, essai):
            break
        attentes.append(int((horloge.t - avant).total_seconds()))
    assert attentes == [60, 120, 240, 480, 900, 900, 900, 900, 900, 900]   # 14:00 → 15:52, la suivante passerait 16:00
    assert horloge.t < c.limite


# ─── 3. Rappels de la liste à valider ────────────────────────────────────────
def _rappels(t):
    return [(texte, quand) for texte, _, quand in t.envois if texte.startswith("⏰ Rappel")]


def test_rappels_a_12h_et_15h_sans_reponse(monde):
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    lancer(monde)
    rappels = _rappels(monde.telegram)
    assert [q.strftime("%H:%M") for _, q in rappels] == ["12:00", "15:00"]
    assert all("3 emails prêts attendent ta réponse, avant 16:00" in t for t, _ in rappels)
    assert len(monde.telegram.boutons["Envoyer"]) == 3       # la liste et ses deux rappels
    assert monde.smtp.messages == []
    # Sans réponse à 16:00 : boutons retirés de la liste et des rappels
    ids = [i for i, t in enumerate(monde.telegram.messages, 1) if t.startswith(("📬", "⏰"))]
    assert len(ids) == 3 and set(ids) <= set(monde.telegram.retires)


def test_envoyer_depuis_le_rappel(monde):
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    lancer(monde, une_fois("Envoyer", rang=1))
    assert len(monde.smtp.messages) == 3
    assert len(_rappels(monde.telegram)) == 1                # plus de rappel une fois envoyé


def test_liste_proposee_apres_12h_un_seul_rappel(monde):
    monde.horloge.t = monde.horloge.t.replace(hour=12, minute=30)
    ajouter_entreprises(monde.uid, entreprises(3), MODE)
    lancer(monde)
    assert [q.strftime("%H:%M") for _, q in _rappels(monde.telegram)] == ["15:00"]


# ─── 4. Garde-fou du minuteur ────────────────────────────────────────────────
JEUDI_10H = datetime(2026, 12, 10, 10, 2, tzinfo=PARIS)
SAIN = {"lu": True, "actif": True, "au_demarrage": True, "campagne_depuis": None}


class TelegramNote:
    def __init__(self):
        self.messages = []

    def envoyer(self, texte, boutons=None, silencieux=False):
        self.messages.append(texte)
        return len(self.messages)


@pytest.mark.parametrize("etat, attendu", [
    (SAIN, []),
    ({**SAIN, "actif": False}, ["inactif"]),
    ({**SAIN, "au_demarrage": False}, ["pas activé au démarrage"]),
    ({**SAIN, "campagne_depuis": JEUDI_10H - timedelta(hours=33)}, ["tourne depuis le 09/12 à 01:02 (33 h)"]),
    ({**SAIN, "campagne_depuis": JEUDI_10H - timedelta(hours=9)}, []),
    ({**SAIN, "lu": False, "actif": False}, [])])
def test_problemes_du_minuteur(etat, attendu):
    trouves = garde_minuteur.problemes(etat, JEUDI_10H)
    assert len(trouves) == len(attendu) and all(a in t for a, t in zip(attendu, trouves))


def test_message_une_fois_par_jour(monkeypatch):
    monkeypatch.setattr(extinction, "etat_minuteur", lambda: {**SAIN, "actif": False})
    tg = TelegramNote()
    journal = []
    assert garde_minuteur.verifier(tg, JEUDI_10H, journal.append)
    garde_minuteur.verifier(tg, JEUDI_10H + timedelta(hours=1), journal.append)
    assert len(tg.messages) == 1 and "inactif" in tg.messages[0]
    assert len(journal) == 2                                 # journalisé à chaque relevé
    garde_minuteur.verifier(tg, JEUDI_10H + timedelta(days=1), journal.append)
    assert len(tg.messages) == 2                             # le lendemain : de nouveau
    assert (config.CAMPAGNE_DIR / garde_minuteur.FICHIER).read_text() == "2026-12-11"


@pytest.mark.parametrize("quand", [JEUDI_10H.replace(hour=7, minute=59), JEUDI_10H.replace(hour=19),
                                   datetime(2026, 12, 12, 10, 0, tzinfo=PARIS)])
def test_hors_des_heures_et_le_week_end_rien(monkeypatch, quand):
    monkeypatch.setattr(extinction, "etat_minuteur", lambda: pytest.fail("pas regardé"))
    assert garde_minuteur.verifier(TelegramNote(), quand) == []


def test_telegram_injoignable_nouvel_essai_au_releve_suivant(monkeypatch):
    monkeypatch.setattr(extinction, "etat_minuteur", lambda: {**SAIN, "actif": False})

    class EnPanne:
        def envoyer(self, *a, **k):
            raise RuntimeError("injoignable")
    garde_minuteur.verifier(EnPanne(), JEUDI_10H, lambda m: None)
    tg = TelegramNote()
    garde_minuteur.verifier(tg, JEUDI_10H + timedelta(hours=1), lambda m: None)
    assert len(tg.messages) == 1


# ─── 5. Prochaine campagne connue pendant qu'elle tourne ─────────────────────
def _systeme(sorties: dict):
    def faux(args):
        cle = next((k for k in sorties if k in " ".join(args)), None)
        return subprocess.CompletedProcess(args, 0, sorties.get(cle, ""), "")
    return faux


CALENDRIER = "Normalized form: Mon..Fri *-*-* 01:00:00\n    Next elapse: Fri 2026-12-11 01:00:00 CET\n" \
             "       (in UTC): Fri 2026-12-11 00:00:00 UTC\n       From now: 10h left"


def test_prochaine_campagne_pendant_la_campagne(monkeypatch):
    """Le 8 décembre : « chasseur-campagne.timer inactif » alors qu'il était
    actif ; systemd ne donne pas d'heure tant que la campagne tourne."""
    monkeypatch.setattr(extinction, "_executer", _systeme({
        "NextElapseUSecRealtime": "",
        "chasseur-campagne.timer --property=ActiveState": "ActiveState=active\nUnitFileState=enabled",
        "chasseur-campagne.service": "ActiveState=activating\nExecMainStartTimestamp=@1796860807",
        "TimersCalendar": "TimersCalendar={ OnCalendar=Mon..Fri *-*-* 01:00:00 ; next_elapse=@1796860800 }",
        "systemd-analyze": CALENDRIER}))
    quand = extinction.prochain_lancement()
    assert quand == datetime(2026, 12, 11, 1, 0, tzinfo=PARIS)
    etat = extinction.etat_minuteur()
    assert etat["actif"] and etat["au_demarrage"] and etat["campagne_depuis"].timestamp() == 1796860807


def test_minuteur_vraiment_inactif(monkeypatch):
    monkeypatch.setattr(extinction, "_executer", _systeme({
        "NextElapseUSecRealtime": "",
        "chasseur-campagne.timer --property=ActiveState": "ActiveState=inactive\nUnitFileState=disabled",
        "chasseur-campagne.service": "ActiveState=inactive\nExecMainStartTimestamp=",
        "systemd-analyze": CALENDRIER}))
    assert extinction.prochain_lancement() is None
    assert garde_minuteur.problemes(extinction.etat_minuteur(), JEUDI_10H)[0].endswith("aucune campagne ne partira")


def test_erreur_pendant_une_coupure_pas_notee(uid, monkeypatch):
    """Connexion coupée : l'entreprise est remise en l'état, pas marquée en erreur."""
    import types
    ajouter_entreprises(uid, [{"siret": "S1", "nom": "B", "nom_commercial": "B"}])
    monkeypatch.setattr(se, "identifier", _identifier)
    monkeypatch.setattr(se, "scraper_et_extraire", _scraper({"B"}))
    faux_reseau = types.SimpleNamespace(en_ligne=lambda: False, attendre=lambda ou: False)
    se.main(uid, log_fn=lambda m: None, reseau=faux_reseau)
    b = _par_nom(uid)["B"]
    assert b["erreur_recherche"] is None and b["site_web"] == "" and a_scraper(b)
