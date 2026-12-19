"""Envoi programmé (D274) : réglages par mode, calendrier, recherche de la
nuit, liste à valider ou envoi automatique, mails étalés sur la plage,
coupures, fin de plage, notifications ; routes et accueil."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from shared import programmation as P
from shared.erreurs import ErreurUtilisateur
from tests.test_boite import boite  # noqa: F401  (fixture)

PARIS = ZoneInfo("Europe/Paris")
VENDREDI = date(2026, 12, 18)


def a(heure: str, jour: date = VENDREDI) -> datetime:
    h, m = map(int, heure.split(":"))
    return datetime(jour.year, jour.month, jour.day, h, m, tzinfo=PARIS)


# ─── Réglages ─────────────────────────────────────────────────────────────────
def test_reglages_par_defaut_et_bornes(monkeypatch):
    assert P.normaliser({}) == {"actif": False, "objectif": 30, "debut": "08:00", "fin": "20:00",
                                "jours": [0, 1, 2, 3, 4], "prevenir": True, "seuil_offres": 9}
    r = P.normaliser({"objectif": 500, "debut": "21:00", "fin": "20:00", "jours": [6, 1, 9, 1], "seuil_offres": 7})
    assert r["objectif"] == P.config.PLAFOND_ENVOIS_JOUR and (r["debut"], r["fin"]) == ("08:00", "20:00")
    assert r["jours"] == [1, 6] and r["seuil_offres"] == 9
    for mauvais, message in (({"debut": "19:30", "fin": "20:00"}, "une heure"), ({"jours": []}, "au moins un jour"),
                             ({"seuil_offres": 7}, "très bonnes"), ({"objectif": "beaucoup"}, "nombre")):
        with pytest.raises(ErreurUtilisateur, match=message):
            P.normaliser(mauvais, strict=True)


def test_calendrier():
    r = P.normaliser({"actif": True})
    assert P.plage(r, VENDREDI) == (a("08:00"), a("20:00"))
    jeudi = a("15:00", date(2026, 12, 17))
    assert P.prochaine_recherche(r, jeudi) == a("00:00")
    assert P.nuit_en_lettres(a("00:00"), jeudi) == "cette nuit à minuit"
    lundi = P.prochaine_recherche(r, a("15:00"))
    assert lundi == a("00:00", date(2026, 12, 21))
    assert P.nuit_en_lettres(lundi, a("15:00")) == "dans la nuit de dimanche à lundi"
    assert P.prochaine_recherche(P.normaliser({"jours": []}), a("15:00")) is None


# ─── Monde simulé ─────────────────────────────────────────────────────────────
class Monde:
    """Entreprises prêtes (en mémoire), envois et notifications notés."""

    def __init__(self, monkeypatch, uid, n=3, mode="stage"):
        self.uid, self.mode = uid, mode
        self.pretes = {mode: [{"id": i, "adresses": [f"rh{i}@ent{i}.fr"]} for i in range(1, n + 1)]}
        self.envois, self.notifs, self.en_ligne, self.erreur, self.occupe = [], [], True, None, False
        self.essai, self.titres = False, []
        monkeypatch.setattr(P, "pretes", lambda uid, mode, maximum=None: self.pretes.get(mode, [])[:maximum])
        self.prog = P.Programmation(envoyer=self.envoyer, en_ligne=lambda: self.en_ligne,
                                    notifier=self.noter,
                                    alea=lambda x, y: (x + y) / 2, journal=lambda _t: None,
                                    essai=lambda uid: self.essai)

    def noter(self, uid, n):
        self.notifs.append((n.type, n.texte, n.url))
        self.titres.append(n.titre)

    def envoyer(self, uid, mode, autorises, log):
        if self.erreur:
            raise self.erreur
        (eid,) = autorises
        self.envois.append((self.quand, eid, autorises[eid]))
        self.pretes[mode] = [x for x in self.pretes[mode] if x["id"] != eid]
        return {"envoyes": 1, "echecs": 0, "arret": None}

    def regler(self, **r):
        P.enregistrer(self.uid, self.mode, {"actif": True, **r})

    def minutes(self, de: str, a_: str, jour=VENDREDI, occupes=frozenset()):
        """Un tour par minute, de `de` à `a_` compris."""
        t, fin = a(de, jour), a(a_, jour)
        while t <= fin:
            self.quand = t
            self.prog.avancer(t, occupes)
            t += timedelta(minutes=1)

    def journee(self, jour=VENDREDI):
        return P.journee(self.uid, self.mode, jour)


@pytest.fixture
def monde(utilisateur, monkeypatch):
    _, uid = utilisateur("a@test.fr")
    return Monde(monkeypatch, uid)


# ─── Recherche de la nuit ─────────────────────────────────────────────────────
def test_fin_de_recherche_7h_au_plus_tard(monde):
    """D277 : juste avant la plage, et 7:00 au plus tard ; la liste est proposée en l'état."""
    jour = date(2026, 12, 18)
    assert P.fin_recherche({"debut": "08:00", "fin": "20:00"}, jour) == a("07:00", jour)
    assert P.fin_recherche({"debut": "06:30", "fin": "20:00"}, jour) == a("06:28", jour)
    monde.regler(objectif=12, debut="06:30")
    (rech,) = monde.prog.recherches_dues(a("00:00"))
    assert rech.fin == a("06:28")



def test_recherche_due_a_minuit_un_jour_d_envoi(monde):
    monde.regler(objectif=12)
    P.enregistrer(monde.uid, "job", {"actif": True, "objectif": 5, "debut": "09:00", "fin": "18:00"})
    assert monde.prog.recherches_dues(a("23:59", date(2026, 12, 17))) == []
    (rech,) = monde.prog.recherches_dues(a("00:00"))
    nuit = rech
    # stage commence à 8:00, job à 9:00 : la recherche s'arrête à 7:00 au plus tard (D277)
    assert rech.user_id == monde.uid and rech.cibles == [("stage", 12), ("job", 5)] and rech.fin == a("07:00")
    assert monde.prog.recherches_dues(a("07:00")) == []
    assert monde.prog.recherches_dues(a("00:00", date(2026, 12, 19))) == []      # samedi : pas un jour d'envoi
    monde.prog.ouvrir_recherche(nuit, a("00:00"))
    assert monde.prog.recherches_dues(a("00:05")) == []                          # une seule par nuit
    assert monde.journee().etat == "recherche"


# ─── Liste à valider (défaut) ─────────────────────────────────────────────────
def test_liste_prete_rappel_validation_puis_envoi_etale(monde):
    monde.regler()
    monde.prog.ouvrir_recherche(P.Recherche(monde.uid, [("stage", 30)], a("07:58")), a("00:00"))
    monde.minutes("00:00", "00:02", occupes=frozenset({monde.uid}))
    assert monde.journee().etat == "recherche"                    # recherche en cours : rien
    monde.prog.apres_recherche(monde.uid, a("05:10"))
    assert monde.journee().etat == "prete"
    assert monde.notifs == []                                     # heures calmes : rien avant 7 h (D278)
    assert monde.prog.lignes_du_matin(monde.uid, a("07:00")) == [
        ("liste_prete", "Stage : 3 entreprises à valider avant 20:00.", "/stage#spontanees")]
    assert monde.prog.lignes_du_matin(monde.uid, a("07:01")) == []                 # une fois
    monde.minutes("05:10", "14:05")
    assert monde.envois == []                                     # rien ne part sans validation
    assert [n[0] for n in monde.notifs] == ["rappel"]
    assert monde.notifs[0][1] == "La liste de stage attend ta validation (envoi jusqu'à 20:00)."
    monde.prog.valider(monde.uid, "stage", a("14:06"), ids=[1, 3])
    assert monde.journee().etat == "validee" and [x["id"] for x in monde.journee().liste] == [1, 3]
    monde.minutes("14:06", "20:30")
    quand = [q for q, _, _ in monde.envois]
    assert [e for _, e, _ in monde.envois] == [1, 3] and all(a("14:06") <= q < a("20:00") for q in quand)
    assert quand[1] - quand[0] > timedelta(hours=2)               # étalés, pas d'un coup
    j = monde.journee()
    assert j.etat == "terminee" and j.envoyes == 2
    assert monde.notifs[-1] == ("envoi_termine", "Stage : 2 sur 2.", "/stage#spontanees")


def test_pas_validee_a_temps_rien_ne_part(monde):
    monde.regler()
    monde.minutes("07:59", "20:01")
    assert monde.envois == [] and monde.journee().etat == "expiree"
    assert len(monde.pretes["stage"]) == 3                        # toujours prêtes pour le prochain jour
    with pytest.raises(ErreurUtilisateur, match="Aucune liste"):
        monde.prog.valider(monde.uid, "stage", a("20:05"))


# ─── Envoi sans validation ────────────────────────────────────────────────────
def test_sans_validation_l_envoi_demarre_au_debut_de_la_plage(monde):
    monde.regler(prevenir=False, objectif=2, debut="09:00", fin="12:00")
    monde.prog.ouvrir_recherche(P.Recherche(monde.uid, [("stage", 2)], a("08:58")), a("00:00"))
    monde.prog.apres_recherche(monde.uid, a("06:00"))
    assert monde.notifs == []                                     # pas de liste à valider
    monde.minutes("06:00", "13:00")
    quand = [q for q, _, _ in monde.envois]
    assert len(quand) == 2 and a("09:00") <= quand[0] < a("10:00") and quand[1] < a("12:00")
    assert [n[0] for n in monde.notifs] == ["envoi_termine"]
    assert monde.notifs[0][1] == "Stage : 2 sur 2."


def test_planificateur_arrete_la_nuit_ce_qui_est_pret_part(monde):
    monde.regler(prevenir=False)
    monde.minutes("10:00", "20:00")                               # pas de recherche cette nuit
    assert len(monde.envois) == 3 and monde.journee().etat == "terminee"


def test_hors_plage_et_hors_jours_jamais(monde):
    monde.regler(prevenir=False, jours=[0])                       # lundi seulement
    monde.minutes("00:00", "23:59")
    assert monde.envois == [] and monde.journee() is None


def test_connexion_coupee_puis_revenue_reste_pret_le_lendemain(monde):
    monde.regler(prevenir=False, debut="08:00", fin="10:00")
    monde.en_ligne = False
    monde.minutes("08:00", "09:30")
    assert monde.envois == []
    monde.en_ligne = True
    monde.minutes("09:31", "10:01")
    assert 1 <= len(monde.envois) <= 3 and all(q < a("10:00") for q, _, _ in monde.envois)


def test_compte_d_envoi_a_verifier_arrete_la_journee(monde):
    monde.regler(prevenir=False)
    monde.erreur = ErreurUtilisateur("Aucun compte d'envoi configuré.")
    monde.minutes("08:00", "09:00")                               # premier mail prévu à 8:36
    j = monde.journee()
    assert j.etat == "terminee" and "compte d'envoi" in j.note
    assert monde.notifs == [("envoi_termine", "Stage : vérifie ton compte d'envoi dans Paramètres.",
                             "/stage#parametres")]
    assert monde.titres == ["Envoi programmé arrêté"]


def test_serveur_injoignable_nouvel_essai_dans_30_minutes(monde):
    from spontanees.envoi import EnvoiInterrompu
    monde.regler(prevenir=False)
    monde.erreur = EnvoiInterrompu("serveur injoignable")
    monde.minutes("08:00", "08:40")                               # essai à 8:36, refusé
    j = monde.journee()
    assert j.etat == "validee" and j.faits == [] and j.prochain_le == a("09:06")
    monde.erreur = None
    monde.minutes("08:41", "20:00")
    assert len(monde.envois) == 3


def test_plafond_du_jour(monde):
    monde.regler(prevenir=False)
    monde.envoyer = lambda *a_: {"envoyes": 0, "echecs": 0, "arret": "plafond"}
    monde.prog.envoyer = monde.envoyer
    monde.minutes("08:00", "09:00")
    assert monde.journee().etat == "terminee" and "plafond" in monde.journee().note


def test_interface_occupee_minute_suivante(monde):
    from shared.pipelines import SPONTANEES
    from shared.verrous import Verrou, nom_pipeline
    monde.regler(prevenir=False)
    verrou = Verrou(nom_pipeline(SPONTANEES, monde.uid))
    assert verrou.prendre()
    try:
        monde.minutes("08:00", "09:00")
        assert monde.envois == []
    finally:
        verrou.liberer()
    monde.minutes("09:01", "20:00")
    assert len(monde.envois) == 3


def test_desactiver_arrete_l_envoi_du_jour(monde):
    monde.regler(prevenir=False)
    monde.minutes("08:00", "08:01")
    P.enregistrer(monde.uid, "stage", {"actif": False})
    monde.minutes("08:02", "20:00")
    assert len(monde.envois) <= 1


# ─── Interface ────────────────────────────────────────────────────────────────
def test_routes_reglages_validation_annulation(utilisateur, monkeypatch):
    client, uid = utilisateur("a@test.fr")
    m = Monde(monkeypatch, uid)
    r = client.get("/api/programmation?mode=stage").json()
    assert r["reglages"]["actif"] is False and r["texte"] == "Envoi programmé désactivé."
    r = client.post("/api/programmation?mode=stage", json={"actif": True, "objectif": 2}).json()
    assert r["reglages"]["objectif"] == 2 and r["texte"].startswith("Prochaine recherche : ")
    assert r["texte"].endswith("3 mails prêts.")
    assert client.post("/api/programmation?mode=stage", json={"debut": "20:00"}).status_code == 400
    assert client.post("/api/programmation?mode=stage", json={"inconnu": 1}).status_code == 422
    assert client.post("/api/programmation/valider?mode=stage", json={}).status_code == 400   # rien à valider
    maintenant = P.maintenant()
    monkeypatch.setattr(P, "maintenant", lambda: maintenant.replace(hour=10, minute=0))
    P.enregistrer(uid, "stage", {"jours": list(range(7))})
    j = P.ouvrir(uid, "stage", maintenant.date(), "recherche")
    m.prog._preparer(j, P.lire(uid, "stage"), maintenant.replace(hour=5))
    r = client.get("/api/programmation?mode=stage").json()
    assert r["a_valider"] and r["texte"] == "2 mails prêts, à valider avant 20:00."
    r = client.post("/api/programmation/valider?mode=stage", json={"ids": [2]}).json()
    assert r["en_cours"] and r["total"] == 1 and r["etat_envoi"] == "validee_en_attente"
    assert r["texte"].startswith("1 mail validé. Premier envoi à partir de 10 h, dernier vers 20 h.")
    r = client.post("/api/programmation/annuler?mode=stage").json()
    assert r["etat"] == "annulee"
    autre, _ = utilisateur("b@test.fr")
    assert autre.get("/api/programmation?mode=stage").json()["reglages"]["actif"] is False   # chacun ses réglages


def test_accueil_une_ligne_par_mode_actif(utilisateur, monkeypatch):
    client, uid = utilisateur("a@test.fr")
    Monde(monkeypatch, uid)
    assert client.get("/api/accueil?mode=job").json()["programmation"] == []
    P.enregistrer(uid, "stage", {"actif": True})
    P.enregistrer(uid, "job", {"actif": True})
    lignes = client.get("/api/accueil?mode=job").json()["programmation"]
    assert [l["mode"] for l in lignes] == ["job", "stage"]
    assert lignes[1]["texte"].startswith("Prochaine recherche : ") and lignes[1]["texte"].endswith("3 mails prêts.")


def test_pages_avec_les_blocs(utilisateur):
    client, _ = utilisateur("a@test.fr")
    html = client.get("/stage").text
    for marque in ("data-prog-reglages", "data-prog-jour", "data-accueil-prog", 'data-prog="prevenir"'):
        assert marque in html, marque


# ─── Campagne de la nuit : objectif par mode, préparation seule ───────────────
def test_options_de_la_campagne_de_nuit(utilisateur):
    import argparse

    from scripts import campagne as script
    _, uid = utilisateur("a@test.fr")
    args = argparse.Namespace(utilisateur=uid, modes="stage,job", cible=30, cibles="stage=12,job=4",
                              fin_recherche="07:58", preparation=True)
    c = script.preparer(args)
    assert c.reglages.validation == "interface" and c.reglages.heure_fin_recherche == "07:58"
    assert c.reglages.cible_de("stage") == 12 and c.reglages.cible_de("job") == 4
    for mauvais in ("alternance=3", "stage=0", "stage"):
        with pytest.raises(ErreurUtilisateur, match="--cibles"):
            script.preparer(argparse.Namespace(**{**vars(args), "cibles": mauvais}))


# ─── Notifications tirées de la base ──────────────────────────────────────────
def _reponse(uid, recu_le, **k):
    from database.connexion import SessionLocal
    from database.models import ReponseMail
    with SessionLocal() as db:
        db.add(ReponseMail(user_id=uid, message_id=f"<{recu_le.timestamp()}{k}@x>", mode="stage", recu_le=recu_le,
                           **{"type": "humaine", "categorie": "positive", **k}))
        db.commit()


def test_nouvelles_actions_une_notification_avec_type_et_entreprises(utilisateur):
    """D280 : après chaque relevé, une seule notification s'il y a de nouvelles
    actions, avec leur type et l'entreprise ; jamais deux fois la même."""
    from shared import evenements
    _, uid = utilisateur("a@test.fr")
    t = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    vues = []
    _reponse(uid, t - timedelta(days=5), expediteur="vieux@x.fr")             # ancienne : jamais
    _reponse(uid, t - timedelta(minutes=30), expediteur="rh@delta.fr")
    _reponse(uid, t - timedelta(minutes=20), expediteur="rh@gamma.fr", categorie="demande_infos")
    _reponse(uid, t - timedelta(minutes=15), expediteur="rh@refus.fr", categorie="refus")   # sans action
    _reponse(uid, t - timedelta(minutes=10), type="bounce", categorie="")
    assert evenements.actions(uid, t, notifier=lambda u, n: vues.append(n)) == 2
    assert vues[0].titre == "2 actions à faire" and vues[0].url == "/stage#a-faire"
    assert vues[0].texte == "Répondre : rh@delta.fr, rh@gamma.fr."
    assert evenements.actions(uid, t + timedelta(minutes=1), notifier=lambda u, n: vues.append(n)) == 0
    _reponse(uid, t + timedelta(minutes=5), expediteur="rh@beta.fr")
    assert evenements.actions(uid, t + timedelta(minutes=16), notifier=lambda u, n: vues.append(n)) == 1
    assert vues[-1].titre == "1 action à faire" and "beta" in vues[-1].texte and "delta" not in vues[-1].texte


def test_rappel_des_actions_ouvertes(utilisateur):
    from shared import evenements
    _, uid = utilisateur("a@test.fr")
    vues = []
    assert evenements.rappel(uid, notifier=lambda u, n: vues.append(n)) == 0 and vues == []
    t = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    for i in range(6):
        _reponse(uid, t - timedelta(minutes=i), expediteur=f"rh@e{i}.fr")
    assert evenements.rappel(uid, notifier=lambda u, n: vues.append(n)) == 6
    assert vues[0].titre == "Encore 6 actions à faire" and vues[0].texte.endswith("et 2 autre(s).")


def test_rappel_a_18_h_une_fois_par_jour_jamais_aux_heures_calmes():
    from shared import planificateur
    rappels = []
    p = planificateur.Planificateur(demarrer=lambda *a, **k: None, comptes=lambda: [1, 2], base_prete=lambda: True,
                                    journal=lambda m: None, horloge=lambda: None, attendre=lambda s: False,
                                    programmation=None, evenements=lambda u, j: None, matin=lambda *a: None,
                                    rappel=rappels.append)
    for heure in ("17:59", "18:00", "18:01", "21:30"):
        p._rappel_du_soir(a(heure))
    assert rappels == [1, 2]
    p._rappel_du_soir(a("18:00", date(2026, 12, 19)))
    assert rappels == [1, 2, 1, 2]
    rappels.clear()
    p.rappel_fait = None
    p._rappel_du_soir(a("23:00"))
    assert rappels == []                                                        # heures calmes : rien


def test_offres_au_dessus_du_seuil_du_mode(utilisateur):
    from database.connexion import SessionLocal
    from database.models import Candidature
    from shared import evenements
    _, uid = utilisateur("a@test.fr")
    t = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    P.enregistrer(uid, "job", {"seuil_offres": 5})
    with SessionLocal() as db:
        for i, (mode, score, quand) in enumerate([("stage", 9, t), ("stage", 5, t), ("job", 5, t), ("job", 9, t),
                                                  ("job", 3, t), ("stage", 9, t - timedelta(days=5))]):
            db.add(Candidature(user_id=uid, mode=mode, ref_offre=f"r{i}", titre="Développeur chez Secret",
                               score=score, date_trouvee=quand))
        db.commit()
    vues = []
    assert evenements.offres(uid, t, notifier=lambda u, n: vues.append(n)) == {"stage": 1, "job": 2}
    textes = sorted(n.texte for n in vues)
    assert textes == ["1 nouvelle offre très bonne en stage.", "2 nouvelles offres bonnes en job."]
    assert all("Secret" not in n.texte for n in vues)
    assert evenements.offres(uid, t, notifier=lambda u, n: vues.append(n)) == {}   # jamais deux fois


# ─── Rythme commun aux modes, reprise sans rafale (D278) ──────────────────────
def test_ecart_commun():
    fin = a("20:00")
    assert P.ecart_commun([(24, fin)], a("08:00")) == timedelta(minutes=30)
    assert P.ecart_commun([(12, fin), (12, fin)], a("08:00")) == timedelta(minutes=30)   # cadences additionnées
    assert P.ecart_commun([(500, fin)], a("19:00")) == P.ECART_MIN
    assert P.ecart_commun([], a("08:00")) == P.ECART_MIN


def test_journee_du_18_decembre_rejouee(monde):
    """Stage validé à 2 h 51, job à 15 h 39 ; coupures pendant l'envoi à 10 h 46 et 13 h 03
    (le mail a pu partir), plus de connexion de 13 h 04 à 15 h 00 ; PC en veille de 16 h 02
    à 20 h 24. Jamais deux mails à moins de ECART_MIN, aucun renvoi, pas de rafale."""
    monde.pretes = {m: [{"id": (100 if m == "job" else 0) + i, "adresses": [f"rh{i}@{m}{i}.fr"]} for i in range(1, 31)]
                    for m in ("stage", "job")}
    for mode in ("stage", "job"):
        P.enregistrer(monde.uid, mode, {"actif": True})
    monde.prog.ouvrir_recherche(P.Recherche(monde.uid, [("stage", 30), ("job", 30)], a("07:00")), a("00:00"))
    monde.prog.apres_recherche(monde.uid, a("02:50"))
    monde.prog.valider(monde.uid, "stage", a("02:51"))
    coupures = [a("10:40"), a("12:45")]           # le premier mail après chacune : coupé pendant l'envoi
    incertains = []
    vrai = monde.envoyer

    def envoyer(uid, mode, autorises, log):
        if coupures and monde.quand >= coupures[0]:   # coupure pendant l'étape « envoi » : incertain
            coupures.pop(0)
            (eid,) = autorises
            incertains.append(eid)
            monde.pretes[mode] = [x for x in monde.pretes[mode] if x["id"] != eid]
            return {"envoyes": 0, "echecs": 0, "incertains": 1, "arret": None}
        return vrai(uid, mode, autorises, log)
    monde.prog.envoyer = envoyer
    monde.minutes("02:52", "13:03")
    monde.en_ligne = False
    monde.minutes("13:04", "15:00")
    monde.en_ligne = True
    monde.minutes("15:01", "15:38")
    monde.prog.valider(monde.uid, "job", a("15:39"))
    monde.minutes("15:39", "16:02")
    monde.minutes("20:24", "20:30")                 # réveil après la veille

    quand = [q for q, _, _ in monde.envois]
    ids = [e for _, e, _ in monde.envois]
    assert len(ids) == len(set(ids)) and not set(ids) & set(incertains)          # aucun renvoi
    assert all(b - a_ >= P.ECART_MIN for a_, b in zip(quand, quand[1:], strict=False))         # 4 s le 18/12
    assert not [q for q in quand if a("13:04") <= q <= a("15:00")]
    apres = [q for q in quand if q > a("15:00")]
    assert apres[0] == a("15:01")                                                # reprise tout de suite
    assert apres[1] - apres[0] >= timedelta(minutes=10)                          # puis le rythme, pas de rafale
    job = [q for q, e, _ in monde.envois if e > 100]
    stage_apres = [q for q, e, _ in monde.envois if e < 100 and q > a("15:39")]
    assert job and stage_apres and min(job) > a("15:39")                         # les deux modes alternent
    assert not [q for q in quand if q >= a("16:03")]
    for mode in ("stage", "job"):
        assert P.journee(monde.uid, mode, VENDREDI).etat == "terminee"
    j = P.journee(monde.uid, "stage", VENDREDI)
    assert {x["issue"] for x in j.liste if x.get("issue")} == {"envoye", "incertain"} and len(incertains) == 2
    # Une seule notification de fin pour les deux modes, au réveil (20:24, pas une heure calme)
    fins = [(t, n) for t, n in zip(monde.titres, monde.notifs, strict=True) if n[0] == "envoi_termine"]
    s = P.journee(monde.uid, "stage", VENDREDI)
    jb = P.journee(monde.uid, "job", VENDREDI)
    texte = (f"Stage : {P._comptes(s)['envoyes']} sur 30. Job : {P._comptes(jb)['envoyes']} sur 30. "
             "Le reste partira lundi.")
    assert fins == [("Envoi du jour terminé", ("envoi_termine", texte, "/stage#spontanees"))]


# ─── Mails validés gardés, validation d'essai, contrôle avant l'envoi (D278) ──
LUNDI = date(2026, 12, 21)


def _nuit(monde, jour, objectif=30):
    monde.prog.ouvrir_recherche(P.Recherche(monde.uid, [("stage", objectif)], a("07:00", jour)), a("00:00", jour))
    monde.prog.apres_recherche(monde.uid, a("02:00", jour))


def test_valides_non_partis_en_tete_du_jour_suivant_sans_validation(monde):
    monde.pretes = {"stage": [{"id": i, "adresses": [f"rh{i}@e{i}.fr"]} for i in range(1, 7)]}
    monde.regler(objectif=4, debut="08:00", fin="09:00")
    _nuit(monde, VENDREDI)
    monde.prog.valider(monde.uid, "stage", a("02:05"))                # 1 à 4 validées
    monde.minutes("08:00", "08:20")
    partis = [e for _, e, _ in monde.envois]
    assert 1 <= len(partis) < 4
    monde.en_ligne = False                                                      # coupure jusqu'à la fin
    monde.minutes("08:21", "09:01")
    monde.en_ligne = True
    reste = [i for i in (1, 2, 3, 4) if i not in {e for _, e, _ in monde.envois}]
    assert reste and monde.journee().etat == "terminee"
    monde.notifs.clear()
    _nuit(monde, LUNDI)
    j = monde.journee(LUNDI)
    assert j.etat == "validee" and [x["id"] for x in j.liste] == reste            # en tête, sans validation
    assert monde.prog.a_valider(j, P.lire(monde.uid, "stage"))                   # seules les nouvelles attendent
    assert monde.notifs == []                                                    # heures calmes
    (ligne,) = monde.prog.lignes_du_matin(monde.uid, a("07:00", LUNDI))
    assert ligne[1] == f"Stage : {6 - 4} entreprises à valider avant 9:00."
    monde.minutes("08:00", "08:05", jour=LUNDI)
    assert monde.envois[-1][1] == reste[0]                                       # le premier parti lundi
    monde.prog.valider(monde.uid, "stage", a("08:06", LUNDI))
    j = monde.journee(LUNDI)
    assert [x["id"] for x in j.liste][:len(reste)] == reste and len(j.liste) == 4


def test_validation_d_essai_jamais_pour_un_envoi_reel(monde):
    monde.essai = True
    monde.regler()
    _nuit(monde, VENDREDI)
    monde.prog.valider(monde.uid, "stage", a("02:05"))
    assert all(x["essai"] for x in monde.journee().liste)
    monde.essai = False                                                         # passé en réel avant 8 h
    monde.minutes("08:00", "10:00")
    assert monde.envois == [] and monde.journee().etat == "prete"
    assert monde.notifs[-1][0] == "revalider"
    monde.prog.valider(monde.uid, "stage", a("10:01"))
    assert not any(x.get("essai") for x in monde.journee().restants)
    monde.minutes("10:01", "20:00")
    assert len(monde.envois) == 3


def test_validation_d_essai_pas_reportee_sur_un_jour_reel(monde):
    monde.essai = True
    monde.regler(objectif=3, debut="08:00", fin="09:00")
    _nuit(monde, VENDREDI)
    monde.prog.valider(monde.uid, "stage", a("02:05"))
    monde.en_ligne = False
    monde.minutes("08:00", "09:01")
    monde.en_ligne = True
    assert monde.journee().etat == "terminee" and monde.journee().restants
    monde.essai = False
    _nuit(monde, LUNDI)
    assert monde.journee(LUNDI).etat == "prete"                                 # tout est à valider


def test_controle_juste_avant_l_envoi(monde):
    monde.regler(prevenir=False)
    _nuit(monde, VENDREDI)
    monde.minutes("08:00", "08:00")
    monde.pretes["stage"] = [x for x in monde.pretes["stage"] if x["id"] != 1]            # contactée entre-temps
    monde.pretes["stage"][0] = {**monde.pretes["stage"][0], "adresses": ["autre@ent2.fr"]}   # adresse changée
    monde.minutes("08:01", "20:00")
    assert [e for _, e, _ in monde.envois] == [3]
    issues = {x["id"]: (x.get("issue"), x.get("raison")) for x in monde.journee().liste}
    assert issues[1] == ("ecarte", "déjà contactée entre-temps")
    assert issues[2] == ("ecarte", "adresse qui n'est plus valable")



# ─── Heures calmes (D278) ─────────────────────────────────────────────────────
def test_heures_calmes():
    assert P.calme(a("22:00")) and P.calme(a("03:00")) and P.calme(a("06:59"))
    assert not P.calme(a("07:00")) and not P.calme(a("21:59"))
    assert P.calme(a("23:30", date(2026, 12, 19)))                             # samedi aussi


def test_notification_regroupee_du_matin(utilisateur, monkeypatch):
    from shared import evenements
    _, uid = utilisateur("a@test.fr")
    envoyees = []
    monkeypatch.setattr(evenements, "actions", lambda u, q, notifier: notifier(u, P_notif("reponse_action",
                        "2 réponses demandent une action.", "/stage#candidatures")))
    monkeypatch.setattr(evenements, "offres", lambda u, q, notifier: 0)
    n = evenements.matin(uid, a("07:00"), [("liste_prete", "Stage : 30 entreprises à valider avant 20:00.",
                                            "/stage#spontanees")], notifier=lambda u, x: envoyees.append(x))
    (x,) = envoyees
    assert n == 2 and x.titre == "Pendant la nuit" and x.url == "/stage#spontanees"
    assert x.texte == "Stage : 30 entreprises à valider avant 20:00. 2 réponses demandent une action."
    from database.connexion import SessionLocal
    from database.models import User
    with SessionLocal() as db:
        db.get(User, uid).notifications_coupees = ["reponse_action"]
        db.commit()
    envoyees.clear()
    evenements.matin(uid, a("07:00"), [], notifier=lambda u, x: envoyees.append(x))
    assert envoyees == []                                                       # type coupé : rien


def P_notif(type_, texte, url):
    from shared.notifications import Notification
    return Notification(type_, "Chasseur", texte, url)



# ─── Écran d'envoi : cinq états (D278) ────────────────────────────────────────
def _ecran(monde, quand, jour=VENDREDI):
    j = P.journee(monde.uid, "stage", jour)
    return P.texte_envoi(j, P.lire(monde.uid, "stage"), quand, monde.essai)


def test_ecran_cinq_etats(monde):
    monde.pretes = {"stage": [{"id": i, "adresses": [f"rh{i}@e{i}.fr"]} for i in range(1, 31)]}
    monde.regler()
    _nuit(monde, VENDREDI)
    monde.prog.valider(monde.uid, "stage", a("02:51"))
    # Le défaut du 18/12 à 2 h 51 : « envoi en cours 0/30 jusqu'à 20 h »
    assert _ecran(monde, a("02:51")) == ("30 mails validés. Premier envoi à partir de 8 h, dernier vers 20 h.",
                                         "validee_en_attente")
    monde.minutes("08:00", "08:00")
    j = monde.journee()
    assert _ecran(monde, a("08:00")) == (f"30 mails validés. Premier envoi vers {P.heure_parlee(j.prochain_le)}, "
                                         "dernier vers 20 h.", "validee_en_attente")
    monde.minutes("08:01", "13:00")
    j = monde.journee()
    n = len(monde.envois)
    assert _ecran(monde, a("13:00")) == (f"{n} mails envoyés sur 30. Prochain vers {P.heure_parlee(j.prochain_le)}.",
                                         "en_cours")
    monde.en_ligne = False
    monde.minutes("13:01", "14:00")
    assert _ecran(monde, a("14:00")) == (f"Envoi en pause : pas de connexion. Il reprendra tout seul. "
                                         f"{n} mails envoyés sur 30.", "en_pause")
    monde.minutes("14:01", "20:00")
    texte, etat = _ecran(monde, a("20:00"))
    assert etat == "plage_finie" and texte == f"{n} mails envoyés sur 30. Les {30 - n} autres partiront lundi à partir de 8 h."
    _nuit(monde, LUNDI)                                                           # ce que l'écran annonçait
    assert len(monde.journee(LUNDI).restants) == 30 - n and monde.journee(LUNDI).etat == "validee"


def test_ecran_termine_et_mode_essai(monde, monkeypatch):
    monde.regler(prevenir=False)
    _nuit(monde, VENDREDI)
    monde.minutes("08:00", "20:01")
    assert _ecran(monde, a("20:01")) == ("3 mails envoyés.", "termine")
    monkeypatch.setattr(P, "_mode_essai", lambda uid: True)
    r = P.resume(monde.uid, "stage", a("20:01"))
    assert r["texte"] == "Mode essai : les mails partent vers ton adresse. 3 mails envoyés." and r["mode_essai"]


def test_ecran_reste_valide_en_essai_annonce_a_revalider(monde):
    monde.essai = True
    monde.regler()
    _nuit(monde, VENDREDI)
    monde.prog.valider(monde.uid, "stage", a("02:51"))
    monde.en_ligne = False
    monde.minutes("08:00", "20:00")
    monde.essai = False
    assert _ecran(monde, a("20:00"))[0] == ("0 mail envoyé sur 3. 3 mails validés en mode essai : à valider de "
                                            "nouveau pour l'envoi réel.")


def test_interface_montre_les_cinq_etats():
    from shared import config
    js = (config.STATIC_DIR / "js" / "spontanees.js").read_text(encoding="utf-8")
    assert "Boolean(d.etat_envoi)" in js and "jourCourant?.mode_essai" in js



def test_fin_de_journee_essai_et_jours_differents(monde):
    """Titre « (essai) » ; deux modes aux jours d'envoi différents : une phrase chacun."""
    monde.essai = True
    monde.pretes = {m: [{"id": (100 if m == "job" else 0) + i, "adresses": [f"rh{i}@{m}.fr"]} for i in range(1, 4)]
                    for m in ("stage", "job")}
    P.enregistrer(monde.uid, "stage", {"actif": True})
    P.enregistrer(monde.uid, "job", {"actif": True, "jours": [1, 4]})            # mardi et vendredi
    monde.prog.ouvrir_recherche(P.Recherche(monde.uid, [("stage", 30), ("job", 30)], a("07:00")), a("00:00"))
    monde.prog.apres_recherche(monde.uid, a("02:50"))
    monde.prog.valider(monde.uid, "stage", a("02:51"))
    monde.prog.valider(monde.uid, "job", a("02:52"))
    monde.en_ligne = False
    monde.minutes("08:00", "20:01")
    (i,) = [k for k, n in enumerate(monde.notifs) if n[0] == "envoi_termine"]
    assert monde.titres[i] == "Envoi du jour terminé (essai)"
    assert monde.notifs[i][1] == ("Stage : 0 sur 3. Job : 0 sur 3. Le reste du stage partira lundi. "
                                  "Le reste du job partira mardi.")


def test_fin_de_journee_aux_heures_calmes_dans_la_notification_du_matin(monde):
    monde.regler(prevenir=False, debut="21:00", fin="23:00")
    _nuit(monde, VENDREDI)
    monde.minutes("21:00", "23:01")
    assert not [n for n in monde.notifs if n[0] == "envoi_termine"]               # 23:00 : heures calmes
    lignes = monde.prog.lignes_du_matin(monde.uid, a("07:00", date(2026, 12, 19)))
    assert lignes == [("envoi_termine", "Hier : Stage : 3 sur 3.", "/stage#spontanees")]


# ─── Relances dans la liste du jour (D280) ────────────────────────────────────
class MondeRelances(Monde):
    def __init__(self, monkeypatch, uid, n=2, relances=2):
        super().__init__(monkeypatch, uid, n=n)
        self.relances = [{"id": f"r{k}", "relance": k, "entreprise_id": 100 + k, "nom": f"Rel{k}",
                          "adresses": [f"rh@rel{k}.fr"]} for k in range(1, relances + 1)]
        self.relancees, self.issue_relance = [], "envoye"
        self.prog.relances = lambda uid, mode: list(self.relances)
        self.prog.relancer = self.relancer
        monkeypatch.setattr(P, "relances_pretes", lambda uid, mode: list(self.relances))   # resume()

    def prete(self, **reglages):
        """Réglages, recherche de la nuit finie : la liste du jour attend la validation."""
        self.regler(**reglages)
        self.prog.ouvrir_recherche(P.Recherche(self.uid, [("stage", 30)], a("07:58")), a("00:00"))
        self.prog.apres_recherche(self.uid, a("05:10"))

    def relancer(self, uid, rel_id):
        if isinstance(self.issue_relance, Exception):
            raise self.issue_relance
        self.relancees.append((self.quand, rel_id))
        self.relances = [x for x in self.relances if x["relance"] != rel_id]
        return self.issue_relance


@pytest.fixture
def monde_rel(utilisateur, monkeypatch):
    _, uid = utilisateur("a@test.fr")
    return MondeRelances(monkeypatch, uid)


def test_relances_cochees_seulement_validees_avec_la_liste(monde_rel):
    m = monde_rel
    m.prete()
    assert m.journee().etat == "prete"
    assert m.prog.lignes_du_matin(m.uid, a("07:00")) == [
        ("liste_prete", "Stage : 2 entreprises et 2 relances à valider avant 20:00.", "/stage#spontanees")]
    d = P.resume(m.uid, "stage", a("08:30"))
    assert d["relances_max"] == 10 and "2 relances à cocher" in d["texte"]
    m.prog.valider(m.uid, "stage", a("09:00"), ids=[2], relances=[2])     # seulement la relance cochée
    assert [x["id"] for x in m.journee().liste] == ["r2", 2]
    m.minutes("09:00", "20:30")
    assert [r for _, r in m.relancees] == [2] and [e for _, e, _ in m.envois] == [2]
    j = m.journee()
    assert j.etat == "terminee" and j.envoyes == 2


def test_relances_jamais_d_office(monde_rel):
    """Sans case cochée, ni à la validation, ni en envoi sans validation."""
    m = monde_rel
    m.prete()
    m.prog.valider(m.uid, "stage", a("09:00"))
    assert all(not x.get("relance") for x in m.journee().liste)
    m.regler(prevenir=False)
    m.minutes("09:00", "20:30", jour=date(2026, 12, 21))
    assert m.relancees == []


def test_dix_relances_par_jour_au_plus(monde_rel):
    m = monde_rel
    m.relances = [{"id": f"r{k}", "relance": k, "entreprise_id": 100 + k, "nom": f"Rel{k}",
                   "adresses": [f"rh@rel{k}.fr"]} for k in range(1, 13)]
    m.prete()
    with pytest.raises(ErreurUtilisateur, match="10 relances par jour au plus"):
        m.prog.valider(m.uid, "stage", a("09:00"), relances=list(range(1, 12)))
    m.prog.valider(m.uid, "stage", a("09:00"), relances=list(range(1, 11)))
    assert sum(1 for x in m.journee().liste if x.get("relance")) == 10
    with pytest.raises(ErreurUtilisateur, match="il en reste 0|Aucune liste du jour"):
        m.prog.valider(m.uid, "stage", a("09:05"), relances=[11])


def test_relances_comptees_dans_le_plafond(monde_rel, monkeypatch):
    from shared import config
    monkeypatch.setattr(config, "PLAFOND_ENVOIS_JOUR", 3)
    m = monde_rel
    m.pretes["stage"] = [{"id": i, "adresses": [f"rh{i}@e.fr"]} for i in range(1, 6)]
    m.prete()
    m.prog.valider(m.uid, "stage", a("08:00"), relances=[1, 2])
    assert [x["id"] for x in m.journee().liste] == ["r1", "r2", 1]


def _une_relance_validee(m):
    m.relances = m.relances[:1]
    m.pretes["stage"] = []
    m.prete()
    m.prog.valider(m.uid, "stage", a("08:00"), relances=[1])


def test_relance_plafond_atteint_fin_de_journee(monde_rel):
    from boite.relances import PlafondAtteint
    m = monde_rel
    _une_relance_validee(m)
    m.issue_relance = PlafondAtteint("Plafond de mails du jour atteint : relance à envoyer demain.")
    m.minutes("08:00", "20:30")
    j = m.journee()
    assert j.etat == "terminee" and "plafond" in j.note and m.envois == []


def test_relance_incertaine_jamais_renvoyee_et_dite(monde_rel):
    m = monde_rel
    _une_relance_validee(m)
    m.issue_relance = "incertain"
    m.minutes("08:00", "20:30")
    j = m.journee()
    assert j.liste[0]["issue"] == "incertaine" and len(m.relancees) == 1
    texte, _ = P.texte_envoi(j, P.lire(m.uid, "stage"), a("20:30"), False)
    assert "relance a pu partir" in texte and "ne sera pas renvoyée" in texte


def test_relance_erreur_passagere_reprise_definitive_echec(monde_rel):
    from shared import smtp
    m = monde_rel
    _une_relance_validee(m)
    m.issue_relance = smtp.ErreurSmtp("connexion", "Serveur injoignable", passagere=True, etape="connexion")
    m.minutes("08:00", "09:00")
    assert m.journee().restants and m.journee().faits == []
    m.issue_relance = smtp.ErreurSmtp("refus", "Adresse refusée", passagere=False, etape="envoi")
    m.minutes("09:01", "20:30")
    j = m.journee()
    assert j.liste[0]["issue"] == "echec" and j.echecs == 1


def test_a_programmer_une_par_entreprise_jamais_apres_une_reponse(utilisateur):
    from boite import relances
    from database.connexion import SessionLocal
    from database.models import Relance, ReponseMail
    from tests.test_boite import entreprise
    _, uid = utilisateur("a@test.fr")
    from tests.test_boite_suivi import IL_Y_A_20J                    # D283 : délai de relance passé
    eid, _ = entreprise(uid, "Delta", ["rh@delta.fr"], quand=IL_Y_A_20J)
    autre, _ = entreprise(uid, "Gamma", ["rh@gamma.fr"], quand=IL_Y_A_20J)
    with SessionLocal() as db:
        for e, dest in ((eid, "rh@delta.fr"), (autre, "rh@gamma.fr")):
            db.add(Relance(user_id=uid, entreprise_id=e, mode="stage", destinataire=dest, objet="Relance",
                           brouillon="Bonjour, je me permets de revenir vers vous.", etat="proposee"))
        db.add(ReponseMail(user_id=uid, message_id="<r@gamma.fr>", entreprise_id=autre, mode="stage",
                           type="humaine", categorie="refus", recu_le=datetime(2026, 12, 17, tzinfo=UTC)))
        db.commit()
    (x,) = relances.a_programmer(uid, "stage")
    assert (x["nom"], x["adresses"]) == ("Delta", ["rh@delta.fr"]) and x["id"] == f"r{x['relance']}"
    assert relances.a_programmer(uid, "job") == []


def _relance_en_base(uid):
    from database.connexion import SessionLocal
    from database.models import Relance
    from tests.test_boite import entreprise
    from tests.test_boite_suivi import IL_Y_A_20J                    # D283 : délai de relance passé
    eid, _ = entreprise(uid, "Delta", ["rh@delta.fr"], quand=IL_Y_A_20J)
    with SessionLocal() as db:
        rel = Relance(user_id=uid, entreprise_id=eid, mode="stage", destinataire="rh@delta.fr", objet="Relance",
                      brouillon="Bonjour, je me permets de revenir vers vous.", etat="proposee")
        db.add(rel)
        db.commit()
        return rel.id


@pytest.mark.parametrize("coupure", [False, True])
def test_relance_en_mode_essai_jamais_notee_faite(boite, monkeypatch, coupure):  # noqa: F811
    from boite import relances
    from database.compte_envoi_db import definir_mode_test
    from database.connexion import SessionLocal
    from database.models import Relance
    from shared import smtp
    uid, _, _ = boite
    definir_mode_test(uid, True)
    rid = _relance_en_base(uid)
    from tests.test_boite_suivi import _cv
    _cv(uid)                                   # le texte annonce le CV (D288) : sans lui, rien ne part
    if coupure:
        def coupe(*_a, **_k):
            raise smtp.ErreurSmtp("connexion", "Connexion coupée", passagere=True, etape="envoi")
        monkeypatch.setattr(smtp, "envoyer_message", coupe)
    issue = relances.envoyer_programmee(uid, rid)
    assert issue == ("incertain" if coupure else "envoye")
    with SessionLocal() as db:
        rel = db.get(Relance, rid)
        assert (rel.etat, rel.envoyee_le, rel.message_id or "") == ("proposee", None, "")   # toujours à faire
    assert [x["relance"] for x in relances.a_programmer(uid, "stage")] == [rid]



def test_route_valider_accepte_les_relances_cochees(utilisateur):
    client, uid = utilisateur("a@test.fr")
    client.mode = "stage"
    P.enregistrer(uid, "stage", {"actif": True})
    r = client.post("/api/programmation/valider", json={"relances": [1, 2]})
    assert r.status_code != 422 and "Aucune liste" in r.text          # le corps est accepté, pas de liste du jour
    assert client.post("/api/programmation/valider", json={"relances": list(range(60))}).status_code == 422
