"""
Refonte du suivi des candidatures (D282) : dernière lecture de la boîte,
une seule règle de relance, routes retirées, page en trois onglets.
"""

from datetime import datetime, timezone

import pytest

from boite import derniere_lecture
from boite.imap import ErreurImap
from tests.test_boite import boite  # noqa: F401


# ─── Dernière lecture de la boîte ─────────────────────────────────────────────
def test_lecture_notee_reussie_puis_echouee():
    assert derniere_lecture.lire(5) == {"lue_le": "", "essai_le": "", "erreur": ""}
    t1 = datetime(2026, 12, 19, 13, 15, tzinfo=timezone.utc)
    derniere_lecture.noter(5, t1)
    assert derniere_lecture.lire(5) == {"lue_le": t1.isoformat(), "essai_le": t1.isoformat(), "erreur": ""}
    t2 = datetime(2026, 12, 19, 13, 30, tzinfo=timezone.utc)
    derniere_lecture.noter(5, t2, "Boîte imap.gmail.com\n injoignable")
    lu = derniere_lecture.lire(5)
    assert (lu["lue_le"], lu["essai_le"], lu["erreur"]) == (t1.isoformat(), t2.isoformat(),
                                                           "Boîte imap.gmail.com injoignable")
    assert derniere_lecture.lire(6)["lue_le"] == ""          # un fichier par compte


def test_fichier_abime_ne_bloque_rien():
    chemin = derniere_lecture._chemin(7)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text("{pas du json", encoding="utf-8")
    assert derniere_lecture.lire(7)["lue_le"] == ""


@pytest.mark.parametrize("echec", [False, True])
def test_releve_complet_note_sa_fin(monkeypatch, echec):
    """Planificateur (scripts/boite.py) comme bouton : relever_et_appliquer note la fin."""
    from boite import lancement

    def faux(user_id, **_k):
        if echec:
            raise ErreurImap("Boîte injoignable")
        return {"decisions": []}
    monkeypatch.setattr(lancement, "_relever_et_appliquer", faux)
    if echec:
        with pytest.raises(ErreurImap):
            lancement.relever_et_appliquer(8)
    else:
        lancement.relever_et_appliquer(8)
    lu = derniere_lecture.lire(8)
    assert lu["essai_le"] and (lu["erreur"] == "Boîte injoignable") is echec and bool(lu["lue_le"]) is not echec


def test_etat_de_la_boite_dit_la_derniere_lecture(utilisateur):
    client, uid = utilisateur("a@test.fr", prenom="Ada")
    assert client.get("/api/boite/etat").json()["lecture"]["lue_le"] == ""
    derniere_lecture.noter(uid, datetime(2026, 12, 19, 13, 15, tzinfo=timezone.utc))
    assert client.get("/api/boite/etat").json()["lecture"]["lue_le"].startswith("2026-12-19T13:15")
    autre, _ = utilisateur("b@test.fr", prenom="Bob")
    assert autre.get("/api/boite/etat").json()["lecture"]["lue_le"] == ""      # chacun la sienne


# ─── Page en trois onglets (D282) ────────────────────────────────────────────
from pathlib import Path  # noqa: E402

RACINE = Path(__file__).resolve().parent.parent
PAGE = (RACINE / "templates" / "partials" / "candidatures.html").read_text(encoding="utf-8")
JS = {n: (RACINE / "static" / "js" / f"{n}.js").read_text(encoding="utf-8")
      for n in ("candidatures", "a_faire", "suivi_reponses", "api", "app", "parametres")}


def test_trois_onglets_et_textes():
    assert '<h2 class="visuellement-cache">À faire</h2>' in PAGE      # titre pour les lecteurs d'écran seulement
    for texte in ('data-suivi-onglet="a_faire"', ">Spontanées<", ">Sur offre<", "À faire · ",
                  "La liste se vide toute seule quand c'est fait dans Gmail. Pour postuler sur un site : « J'ai postulé ».",
                  "Rien à faire pour l'instant.", "Filtrer, exporter, statistiques", 'data-export="csv"'):
        assert texte in PAGE, texte
    assert ">Offres<" not in PAGE                                    # déjà pris par la barre du bas
    c = JS["candidatures"]
    assert '"À toi de jouer"' in c and '"Terminées"' in c and "PAR_PAGE = 20" in c and "Afficher la suite" in c
    assert "entreprise${n > 1 ? \"s\" : \"\"} contactée" in c and "Plus de détails" in c
    assert "Pour un entretien ou une réponse reçus par téléphone." in c
    assert 'nombreAFaire() ? "a_faire" : "spontanee"' in c           # À faire d'abord s'il reste des actions
    assert "history.pushState" in c and "_scroll" in c               # retour : même onglet, même position


def test_retires_de_la_page():
    tout = PAGE + "".join(JS.values())
    for retire in ("data-a-traiter", "data-action-rep", "relanceEnvoyer", "relanceBrouillon", "relanceIgnorer",
                   "reponseAction", "J'ai un entretien", "J'ai eu la réponse", "Envoyer la relance",
                   "data-externes-depuis\"", "7 jours"):
        assert retire not in tout, retire
    assert "data-externes-depuis" not in PAGE and "data-externes-depuis" in JS["parametres"]   # dans Paramètres
    params = (RACINE / "templates" / "partials" / "parametres.html").read_text(encoding="utf-8")
    assert "data-externes-depuis" in params and "Accusés reçus depuis le" in params


def test_csp_ni_style_ni_gestionnaire_en_ligne():
    import re
    tout = PAGE + "".join(JS[n] for n in ("candidatures", "a_faire", "suivi_reponses"))
    assert not re.search(r"\sstyle=", tout) and not re.search(r"\son[a-z]+=", tout)
    assert "https://" not in PAGE                                    # aucune ressource externe


def test_lien_du_mail_traite_comme_non_fiable():
    a = JS["a_faire"]
    assert "^https:\\/\\/" in a and 'u.protocol !== "https:"' in a and "u.username || u.password" in a
    assert 'rel="noopener noreferrer nofollow"' in a and 'referrerpolicy="no-referrer"' in a
    assert "lienHttps(a.valeur)" in a and "site.domaine" in a and ">Gmail<" in a
    # D287 : sur iPhone un seul « Ouvrir Gmail » (l'appli sur sa boîte) et « Voir » dans la liste ;
    # sur ordinateur le lien direct vers la conversation
    assert "Ouvrir dans Gmail" in a and "Appli Gmail" not in a and ">Ouvrir Gmail</a>" in a
    assert 'data-ouvrir="action:${esc(a.id)}">Voir<' in a


def test_texte_des_mails_echappe():
    """Chaque valeur venue d'un mail passe par esc() avant d'entrer dans le HTML
    (les lignes qui n'écrivent pas de HTML : recherche, textContent, messages)."""
    import re
    hors_html = ("sansAccents(", "textContent", "message(`", "phrase =", "ecrire: `", "postuler: site ?", "const sous =")  # phrase, sous : esc() à l'usage
    for nom in ("candidatures", "a_faire", "suivi_reponses"):
        for ligne in JS[nom].splitlines():
            if any(h in ligne for h in hors_html):
                continue
            for champ in ("justification", "objet", "entreprise", "valeur", "expediteur", "erreur", "adresse"):
                for m in re.finditer(r"\$\{([^{}]*\.%s\b[^{}]*)\}" % champ, ligne):
                    assert "esc(" in m.group(1), (nom, ligne.strip())


def test_dates_lisibles():
    api = JS["api"]
    assert "export function dateLisible" in api and '"aujourd\'hui"' in api and '"hier"' in api
    assert "${d.getHours()} h" in api


# ─── Retouches après les captures (D282) ─────────────────────────────────────
def test_actions_avec_leur_raison_sans_appel_a_l_ia(boite):
    """Répondre et Vérifier : la catégorie et la raison du tri, déjà en base, partent avec l'action."""
    from boite import a_faire
    from database.connexion import SessionLocal
    from database.models import ReponseMail
    from tests.test_boite import IL_Y_A_2J, entreprise
    uid, serveur, _ = boite
    eid, _ = entreprise(uid, "Delta", ["jobs@delta.fr"])
    with SessionLocal() as db:
        for mid, cat, etat, raison, typ in (("<a@x.fr>", "positive", "traitee", "", "repondre"),
                                            ("<b@x.fr>", "autre", "a_trier", "plusieurs candidatures possibles", "verifier")):
            db.add(ReponseMail(user_id=uid, message_id=mid, entreprise_id=eid, mode="stage", recu_le=IL_Y_A_2J,
                               type="humaine", categorie=cat, etat=etat, raison_a_trier=raison, justification="Venez jeudi.",
                               notifiee_le=IL_Y_A_2J, actions=[a_faire.nouvelle(typ, "", mid, IL_Y_A_2J)]))
        db.commit()
    serveur.client.mode = "stage"
    actions = {a["type"]: a for a in serveur.client.get("/api/actions").json()["actions"]}
    assert (actions["repondre"]["categorie"], actions["repondre"]["raison"]) == ("positive", "")
    assert actions["verifier"]["raison"] == "plusieurs candidatures possibles"


def test_retouches_de_l_interface():
    a, c, r = JS["a_faire"], JS["candidatures"], JS["suivi_reponses"]
    assert 'positive: "Entretien proposé"' in a and "export function debut(" in a       # raison, sinon début coupé
    assert "parPriorite" in a and "estEntretien(y) - estEntretien(x)" in a              # entretien d'abord, puis récentes
    assert "L'action se ferme avec ce bouton, ou toute seule quand leur accusé de réception arrive." in c
    assert "Archive le mail" not in c and "archive le mail" not in PAGE                 # D287
    assert "function oublierSiCachee()" in c and "oublierSiCachee();" in c              # ordinateur : détail vidé
    assert '"Suite attendue"' in c                                                       # plus de « Réponse reçue » en attente
    assert "Boîte injoignable ${esc(aQuelleHeure(l.essai_le))}" in r and "suivi-boite__echec" in r
    css = (RACINE / "static" / "css" / "pages.css").read_text(encoding="utf-8")
    assert ".suivi-plus > summary::after" in css and ".suivi-detail__plus > summary::after" in css
    assert "max-width: 520px" in css and "max-width: 760px" in css


def test_chevron_sur_chaque_ligne_au_telephone():
    """D288 : sur téléphone, chaque ligne des trois onglets montre qu'elle
    s'ouvre (chevron sans cadre, à part des boutons Site et Voir), muet pour
    les lecteurs d'écran ; rien sur ordinateur."""
    css = (RACINE / "static" / "css" / "pages.css").read_text(encoding="utf-8")
    bloc = css[css.index("@media (max-width: 900px) {\n  .suivi__liste"):]
    bloc = bloc[:bloc.index("\n}\n")]
    assert '.suivi-ligne::after { content: "›"; content: "›" / "";' in bloc
    assert css.count(".suivi-ligne::after") == 1
