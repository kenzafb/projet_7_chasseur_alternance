"""D276 : scraper plus rapide et moins de faux négatifs.

- plafond de temps par entreprise : 90 s, une entreprise coupée n'est pas un
  échec, elle repasse une seule fois en fin de recherche avec 180 s ;
- unités sans salarié (tranche NN ou 00 de l'unité légale, jamais celle de
  l'établissement) retirées en stage et en job ; effectif inconnu gardé ;
- adresse au même nom que le site vérifié, autre extension : gardée si son
  domaine reçoit du courrier (DNS) ;
- port dans l'adresse du site ignoré ;
- extraction : encodage en tête, extension collée en minuscules, ROT13 ;
- domaine au nom suivi d'un suffixe (stimesas.com), adresse Sirene exigée.
"""

import pytest

import spontanees.recherche_emails as se
import spontanees.site_officiel as S
from database.entreprises_db import (a_scraper, ajouter_entreprises, compter_a_scraper, lire_entreprises,
                                     sauvegarder_enrichissement)
from shared import verif_mx
from shared.tailles import sans_salarie_unite_legale
from shared.validation_emails import (DOUTEUX, ECARTE, RAISON_MEME_NOM, RAISON_NOMINATIVE, REGLE, VALIDE, classer,
                                      meme_nom, site_verifie, trier)
from spontanees import lecture_site as L
from spontanees import recuperation as R
from tests.test_campagne import monde  # noqa: F401


def _dns(etat):
    return lambda adresse: etat


# ─── Port dans l'adresse du site ──────────────────────────────────────────────
def test_domaine_sans_port():
    assert L.domaine("https://www.suravenir.fr:443/contact") == "suravenir.fr"
    assert L.domaine("http://acme.fr:8080") == "acme.fr"
    assert se.extraire_domaine("https://www.suravenir.fr:443") == "suravenir.fr"
    assert site_verifie({"site_verifie": {"domaine": "suravenir.fr:443"}}) == "suravenir.fr"


def test_site_enregistre_avec_son_port_garde_ses_adresses():
    """Avant D276 : contact@suravenir.fr écartée comme « autre domaine que le site vérifié »."""
    assert classer("contact@suravenir.fr", "suravenir.fr:443", True)[0] == VALIDE


# ─── Même nom, autre extension ────────────────────────────────────────────────
def test_meme_nom():
    assert meme_nom("advens.fr", "advens.com")
    assert meme_nom("setec.com", "serige.setec.fr")                 # sous-domaine du site
    assert meme_nom("banquechabrieres.com", "banque-chabrieres.fr")  # tiret
    assert meme_nom("acme.co.uk", "acme.fr")
    assert not meme_nom("advens.com", "www.advens.com")              # même domaine : pas ce cas
    assert not meme_nom("lonestone.io", "arpege.fr")
    assert not meme_nom("ab.fr", "ab.com")                           # nom trop court


def test_meme_nom_classe_a_trancher_par_le_dns():
    assert classer("jobs@advens.fr", "advens.com", True) == (DOUTEUX, RAISON_MEME_NOM)
    assert classer("contact@lonestone.io", "arpege.fr", True)[0] == ECARTE      # agence web : toujours écartée


def test_meme_nom_valide_par_le_dns_et_les_regles_du_site():
    t = trier(["jobs@advens.fr"], "advens.com", "ADVENS", ia=False, verifie=True, dns=_dns(verif_mx.VALIDE))
    assert t["valides"] == ["jobs@advens.fr"] and t["provenance"]["jobs@advens.fr"] == REGLE


def test_meme_nom_domaine_sans_courrier_ecarte():
    t = trier(["jobs@advens.fr"], "advens.com", "ADVENS", ia=False, verifie=True, dns=_dns(verif_mx.INVALIDE))
    assert t["valides"] == [] and t["ecartes"][0][0] == "jobs@advens.fr" and "DNS" in t["ecartes"][0][1]


def test_meme_nom_dns_muet_reste_a_valider():
    t = trier(["jobs@advens.fr"], "advens.com", "ADVENS", ia=False, verifie=True, dns=_dns(verif_mx.INCONNU))
    assert t["valides"] == [] and t["douteux"] == ["jobs@advens.fr"]


def test_meme_nom_extension_etrangere_a_valider():
    t = trier(["contact@wifirst.es"], "wifirst.com", "WIFIRST", ia=False, verifie=True, dns=_dns(verif_mx.VALIDE))
    assert t["valides"] == [] and t["douteux"] == ["contact@wifirst.es"]


def test_meme_nom_nominative_a_valider_a_la_main():
    t = trier(["julien.martin@jcdecaux.com"], "jcdecaux.fr", "JCDECAUX", ia=False, verifie=True,
              dns=_dns(verif_mx.VALIDE))
    assert t["douteux"] == ["julien.martin@jcdecaux.com"]
    assert classer("julien.martin@jcdecaux.fr", "jcdecaux.fr", True)[1] == RAISON_NOMINATIVE


def test_meme_nom_prefixe_ecarte_reste_ecarte():
    t = trier(["dpo@intm.fr"], "intm.com", "INTM", ia=False, verifie=True, dns=_dns(verif_mx.VALIDE))
    assert t["valides"] == [] and t["douteux"] == []


def test_meme_nom_sans_site_verifie_ecarte():
    assert classer("jobs@advens.fr", "advens.com", False)[0] == ECARTE


# ─── Extraction ───────────────────────────────────────────────────────────────
def test_mailto_encode_en_tete():
    html = '<a href="mailto:%20supportpro@lydia-app.com">écrire</a>'
    assert se.extraire_emails_html(html, "lydia-app.com") == ["supportpro@lydia-app.com"]


def test_extension_collee_en_minuscules_coupee_sur_le_domaine_du_site():
    assert se.extraire_emails_html("<p>contact@equasens.comt</p>", "equasens.com") == ["contact@equasens.com"]
    assert se.extraire_emails_html("<p>wmaster@itlink.frhost</p>", "www.itlink.fr") == ["wmaster@itlink.fr"]


def test_extension_collee_hors_du_domaine_du_site_refusee():
    assert se.extraire_emails_html("<p>contact@autre.comt</p>", "equasens.com") == []
    assert se.extraire_emails_html("<p>contact@equasens.comt</p>") == []        # sans site : rien deviné


def test_rot13_sur_le_domaine_du_site():
    html = "<span>erpehgrzrag@trfgsbez.pbz</span>"
    assert se.extraire_emails_html(html, "gestform.com") == ["recrutement@gestform.com"]
    assert se.extraire_emails_html(html, "autre.fr") == []


# ─── Domaine au nom suivi d'un suffixe (D173) ─────────────────────────────────
def test_domaine_au_nom_avec_suffixe():
    assert S.domaine_au_nom("https://stimesas.com", {"nom": "STIME"})
    assert S.domaine_au_nom("https://delsa-group.com", {"nom": "DELSA"})
    assert S.domaine_au_nom("https://akema-it.com", {"nom": "AKEMA TECHNOLOGIES"})
    assert not S.domaine_au_nom("https://hyperparis.fr", {"nom": "HYPER U"})       # « paris » : pas un suffixe
    assert not S.domaine_au_nom("https://stimeco.com", {"nom": "STIME"})
    assert not S.domaine_au_nom("https://olympic.fermat.edu.vn", {"nom": "FERMAT"})


def test_suffixe_sans_adresse_sirene_ne_suffit_pas(monkeypatch):
    v = S.Verification(url="https://stimesas.com", source="recherche")
    monkeypatch.setattr(S, "adresse_sur_le_site", lambda *a: None)
    assert S.preuve_domaine_adresse(v, {"nom": "STIME"}, {}, {}, None) is None
    monkeypatch.setattr(S, "adresse_sur_le_site", lambda *a: "code postal 75008 dans l'accueil")
    assert "code postal 75008" in S.preuve_domaine_adresse(v, {"nom": "STIME"}, {}, {}, None)


# ─── Unités sans salarié ──────────────────────────────────────────────────────
def test_sans_salarie_sur_la_tranche_de_l_unite_legale():
    assert sans_salarie_unite_legale({"tranche_ul": "00", "taille": "0"})
    assert sans_salarie_unite_legale({"tranche_ul": "NN", "taille": "0"})
    assert not sans_salarie_unite_legale({"tranche_ul": "11", "taille": "10-19"})
    # Effectif de l'unité légale inconnu : jamais un 0, même si l'établissement en a un
    assert not sans_salarie_unite_legale({"tranche_ul": "", "taille": "0"})
    assert not sans_salarie_unite_legale({"taille": ""})
    # Enregistrée avant D276 : la taille affichée vient de l'unité légale
    assert sans_salarie_unite_legale({"taille": "0"})


def _etab(tranche_ul=None, tranche_etab=None):
    ul = {"siren": "123456789", "denominationUniteLegale": "ACME"}
    if tranche_ul is not None:
        ul["trancheEffectifsUniteLegale"] = tranche_ul
    etab = {"siret": "12345678900011", "uniteLegale": ul, "adresseEtablissement": {"codePostalEtablissement": "75001"},
            "periodesEtablissement": [{"dateFin": None, "etatAdministratifEtablissement": "A"}]}
    if tranche_etab is not None:
        etab["trancheEffectifsEtablissement"] = tranche_etab
    return etab


def test_reception_sirene_juge_l_unite_legale():
    stage = R.reglages_sirene("stage")
    assert stage.get("sans_salarie_exclu") and R.reglages_sirene("job").get("sans_salarie_exclu")
    assert R.ecartee(R.extraire_infos(_etab("00")), stage) == "sans salarié"
    assert R.ecartee(R.extraire_infos(_etab("NN")), stage) == "sans salarié"
    assert R.ecartee(R.extraire_infos(_etab("11", "00")), stage) == ""       # établissement à 0 : gardé
    infos = R.extraire_infos(_etab(None, "00"))                               # unité légale sans tranche
    assert infos["tranche_ul"] == "" and R.ecartee(infos, stage) == ""


def test_requete_sirene_stage_sans_tranches_zero(monkeypatch):
    """Le profil range 00 dans « moins de 10 » (D55) : sans taille cochée, la
    requête du stage la demandait ; plus depuis D276 (ni NN, ni 00)."""
    monkeypatch.setenv("NOMENCLATURE_NAF", "NAFRev2")
    profil = {"recherche": {"domaines": ["M18"], "tailles_spontanees": [], "taille_inconnue_spontanees": True}}
    for mode, sans_zero in (("stage", True), ("job", True), ("alternance", False)):
        requetes = [q for _, q in R.plan_sirene(profil, lambda t: None, mode=mode)]
        import re
        tranches = {t.strip() for q in requetes for groupe in re.findall(r"trancheEffectifsUniteLegale:\(([^)]*)\)", q)
                    for t in groupe.split("OR")}
        assert tranches and ("00" not in tranches and "NN" not in tranches) is sans_zero, (mode, tranches)
        assert any("-trancheEffectifsUniteLegale:*" in q for q in requetes), mode   # inconnus gardés


@pytest.fixture
def uid(utilisateur):
    return utilisateur("a@test.fr", prenom="Alice")[1]


def _ajouter(uid, mode, **par_nom):
    ajouter_entreprises(uid, [{"siret": f"S{n}", "siren": f"10000000{i}", "nom": n, "nom_commercial": n, **v}
                              for i, (n, v) in enumerate(par_nom.items())], mode)


def test_file_sans_les_unites_sans_salarie_en_stage_et_job(uid):
    for mode in ("stage", "job", "alternance"):
        _ajouter(uid, mode, Zero={"taille": "0", "tranche_ul": "00"}, Dix={"taille": "10-19", "tranche_ul": "11"},
                 Inconnue={"taille": "0", "tranche_ul": ""}, Ancienne={"taille": "0"})
    for mode in ("stage", "job"):
        restantes = {e["nom"] for e in lire_entreprises(uid, mode) if a_scraper(e, mode=mode)}
        assert restantes == {"Dix", "Inconnue"} and compter_a_scraper(uid, mode) == 2
    assert compter_a_scraper(uid, "alternance") == 4


# ─── Plafond de temps ─────────────────────────────────────────────────────────
class Horloge:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_identifier_s_arrete_au_plafond(monkeypatch):
    h = Horloge()
    vus = []

    def verifier(url, entreprise, source, lecteur_cls=None):
        vus.append(url)
        h.t += 50                              # chaque site essayé prend 50 s
        return S.Verification(url=url, source=source, detail="ni SIREN ni nom")

    monkeypatch.setattr(S, "verifier", verifier)
    monkeypatch.setattr(S, "domaines_devines", lambda e: [])
    monkeypatch.setattr("spontanees.wikidata.sites_wikidata", lambda e: [])
    recherche = lambda e: iter(["https://a.fr", "https://b.fr", "https://c.fr", "https://d.fr"])  # noqa: E731
    with pytest.raises(S.TempsDepasse) as exc:
        S.identifier({"nom": "ACME"}, {}, recherche, echeance=h.t + 90, horloge=h, sites_export={})
    assert vus == ["https://a.fr", "https://b.fr"] and len(exc.value.essais) == 2


@pytest.fixture
def lent(monkeypatch, uid):
    """Scraper dont chaque site essayé prend 60 s ; site vérifié pour les
    entreprises de etat.trouvees, au premier site essayé."""
    import types
    etat = types.SimpleNamespace(trouvees=set(), h=Horloge())
    monkeypatch.setattr(se, "horloge", etat.h)
    monkeypatch.setattr(se, "sites_des_offres", lambda uid: {})
    monkeypatch.setattr("spontanees.wikidata.precharger", lambda sirens: 0)
    monkeypatch.setattr(se, "completer_noms", lambda e: None)

    def identifier(e, sites, recherche=None, echeance=None, horloge=None, **_):
        essais = []
        for i in range(5):
            S.controler_temps(echeance, essais, horloge)
            etat.h.t += 60
            essais.append({"domaine": f"site{i}.fr"})
            if e["nom"] in etat.trouvees:
                v = S.Verification(url=f"https://{e['nom'].lower()}.fr", source="recherche", verifie=True,
                                   preuve="siren", detail="SIREN")
                return v, essais
        return None, essais

    monkeypatch.setattr(se, "identifier", identifier)
    monkeypatch.setattr(se, "scraper_et_extraire", lambda v, nom, **_: {
        "emails": [f"contact@{nom.lower()}.fr"], "douteux": [], "url_finale": v.url})
    _ajouter(uid, "stage", Lente={"taille": "10-19", "tranche_ul": "11"})
    return etat


def _une(uid):
    return lire_entreprises(uid, "stage")[0]


def test_coupee_au_premier_passage_pas_un_echec(uid, lent):
    logs = []
    se.main(uid, log_fn=logs.append, mode="stage")
    e = _une(uid)
    assert e["coupee"]["nombre"] == 1 and e["coupee"]["plafond_s"] == 90 and e["traite"] is False
    assert e["site_verifie"] is None and any("Coupée après 90 s" in x for x in logs)
    assert not a_scraper(e, mode="stage") and a_scraper(e, mode="stage", reprise=True)
    assert compter_a_scraper(uid, "stage") == 0 and compter_a_scraper(uid, "stage", reprise=True) == 1
    se.main(uid, log_fn=logs.append, mode="stage")                    # pas reprise au premier passage
    assert _une(uid)["coupee"]["nombre"] == 1


def test_reprise_a_180_s_puis_echec(uid, lent):
    se.main(uid, log_fn=lambda t: None, mode="stage")
    se.main(uid, log_fn=lambda t: None, mode="stage", reprise=True)
    e = _une(uid)
    assert e["coupee"]["nombre"] == 2 and e["coupee"]["plafond_s"] == 180 and e["coupee"]["essais"] == 3
    assert e["traite"] is True and e["site_verifie"]["verifie"] is False and e["site_verifie"]["temps_depasse"]
    assert compter_a_scraper(uid, "stage", reprise=True) == 0


def test_reprise_reussie(uid, lent):
    se.main(uid, log_fn=lambda t: None, mode="stage")
    lent.trouvees.add("Lente")
    se.main(uid, log_fn=lambda t: None, mode="stage", reprise=True)
    e = _une(uid)
    assert e["traite"] is True and e["emails_trouves"] == ["contact@lente.fr"]


def test_site_trouve_avant_le_plafond(uid, lent):
    lent.trouvees.add("Lente")
    se.main(uid, log_fn=lambda t: None, mode="stage")
    assert _une(uid)["emails_trouves"] == ["contact@lente.fr"] and _une(uid)["coupee"] is None


# ─── Reprise en fin de recherche (campagne) ───────────────────────────────────
def test_campagne_reprend_les_coupees_en_fin_de_recherche(monde, monkeypatch):
    from tests.test_campagne import lancer
    _ajouter(monde.uid, "stage", Neuve={"taille": "10-19", "tranche_ul": "11"},
             Coupee={"taille": "10-19", "tranche_ul": "11"})
    e = next(x for x in lire_entreprises(monde.uid, "stage") if x["nom"] == "Coupee")
    e["coupee"] = {"nombre": 1}
    sauvegarder_enrichissement(monde.uid, [e])
    reprises = []

    def scraper(user_id, stop_event=None, log_fn=None, max_scrapees=None, mode="stage", reprise=False, **_):
        """Comme le vrai : la file du premier passage sans les coupées, la reprise avec elles seules."""
        if reprise:
            reprises.append(True)
        for x in [x for x in lire_entreprises(user_id, mode) if a_scraper(x, mode=mode, reprise=reprise)]:
            monde.scrapees.append(x["nom"])
            monde.horloge.dormir(60)
            x["traite"], x["emails_trouves"], x["emails_douteux"] = True, [f"rh@{x['nom'].lower()}.fr"], []
            sauvegarder_enrichissement(user_id, [x])

    monkeypatch.setattr("spontanees.campagne.recherche_emails.main", scraper)
    b = lancer(monde, cible=5)
    assert monde.scrapees == ["Neuve", "Coupee"] and reprises == [True]
    assert b["stage"]["examinees"] == 2 and b["stage"]["raison"] == "plus d'entreprise à trouver"


def test_nuit_reprise_des_coupees_dans_le_temps_qui_reste(monde, monkeypatch):
    """D277 : objectif atteint à 1 h 05, les coupées repassent dans le temps qui reste de la nuit."""
    from tests.test_campagne import FausseHorloge, lancer
    monde.horloge = FausseHorloge(heure=1)
    _ajouter(monde.uid, "stage", A={"taille": "10-19", "tranche_ul": "11"}, B={"taille": "10-19", "tranche_ul": "11"},
             Coupee={"taille": "10-19", "tranche_ul": "11"})
    e = next(x for x in lire_entreprises(monde.uid, "stage") if x["nom"] == "Coupee")
    e["coupee"] = {"nombre": 1}
    sauvegarder_enrichissement(monde.uid, [e])
    reprises = []

    def scraper(user_id, stop_event=None, log_fn=None, max_scrapees=None, mode="stage", reprise=False, **_):
        if reprise:
            reprises.append(monde.horloge.maintenant())
        for x in [x for x in lire_entreprises(user_id, mode) if a_scraper(x, mode=mode, reprise=reprise)][:max_scrapees]:
            monde.scrapees.append(x["nom"])
            monde.horloge.dormir(60)
            x["traite"], x["emails_trouves"], x["emails_douteux"], x["coupee"] = True, [f"rh@{x['nom'].lower()}.fr"], [], None
            sauvegarder_enrichissement(user_id, [x])

    monkeypatch.setattr("spontanees.campagne.recherche_emails.main", scraper)
    b = lancer(monde, cible=2, duree_offres_min=0)
    assert b["stage"]["raison"] == "cible atteinte" and len(reprises) == 1
    assert monde.scrapees == ["A", "B", "Coupee"] and b["stage"]["reprises"] == 1 and b["stage"]["pretes"] == 3
    assert monde.a_dit("stage : reprise des entreprises coupées jusqu'à 07:30")


def test_jour_pas_de_reprise_de_fin_de_nuit(monde, monkeypatch):
    from tests.test_campagne import FausseHorloge, lancer
    monde.horloge = FausseHorloge(heure=9)
    _ajouter(monde.uid, "stage", A={"taille": "10-19", "tranche_ul": "11"}, B={"taille": "10-19", "tranche_ul": "11"},
             Coupee={"taille": "10-19", "tranche_ul": "11"})
    e = next(x for x in lire_entreprises(monde.uid, "stage") if x["nom"] == "Coupee")
    e["coupee"] = {"nombre": 1}
    sauvegarder_enrichissement(monde.uid, [e])
    b = lancer(monde, cible=2, duree_offres_min=0)
    assert b["stage"]["raison"] == "cible atteinte" and "reprises" not in b["stage"]
