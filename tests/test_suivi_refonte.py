"""
Refonte du suivi des candidatures (D282) : dernière lecture de la boîte,
une seule règle de relance, routes retirées, page en trois onglets.
"""

from datetime import datetime, timezone

import pytest

from boite import derniere_lecture
from boite.imap import ErreurImap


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
