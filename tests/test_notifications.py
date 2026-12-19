"""Notifications push (automatisation) : chiffrement RFC 8291, jeton VAPID
RFC 8292, adresses permises, abonnements par appareil, essai, types coupés,
application installable (manifeste, service worker)."""

import json
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from database.connexion import SessionLocal
from database.models import AbonnementPush
from shared import notifications, push

APPLE = "https://web.push.apple.com/QGuQyavXutnMH-1abc"


# ─── Chiffrement et VAPID ─────────────────────────────────────────────────────
def test_chiffrement_identique_a_l_exemple_de_la_rfc_8291():
    as_privee = ec.derive_private_key(int.from_bytes(push.deb64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"),
                                      ec.SECP256R1())
    corps = push.chiffrer(b"When I grow up, I want to be a watermelon",
                          "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
                          "BTBZMqHH6r4Tts7J_aSIgg", cle_ephemere=as_privee, sel=push.deb64("DGv6ra1nlYgDCS1FRnbzlw"))
    assert push.b64(corps) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK"
        "6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def test_jeton_vapid_signe_et_borne():
    privee, publique = push.generer_cles()
    cle = push.CleVapid(privee, publique, "mailto:admin@exemple.fr")
    jeton = cle.jeton(APPLE, maintenant=1_000_000)
    entete, corps, signature = jeton.split(".")
    assert json.loads(push.deb64(entete)) == {"typ": "JWT", "alg": "ES256"}
    assert json.loads(push.deb64(corps)) == {"aud": "https://web.push.apple.com", "exp": 1_000_000 + 12 * 3600,
                                            "sub": "mailto:admin@exemple.fr"}
    brute = push.deb64(signature)
    publique_cle = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.deb64(publique))
    publique_cle.verify(encode_dss_signature(int.from_bytes(brute[:32], "big"), int.from_bytes(brute[32:], "big")),
                        f"{entete}.{corps}".encode(), ec.ECDSA(hashes.SHA256()))


def test_cles_de_l_environnement(monkeypatch):
    with pytest.raises(push.PushIndisponible, match="manquent"):
        push.cle_vapid()
    privee, publique = push.generer_cles()
    monkeypatch.setenv("VAPID_CLE_PRIVEE", privee)
    monkeypatch.setenv("VAPID_CLE_PUBLIQUE", publique)
    with pytest.raises(push.PushIndisponible, match="mailto"):
        push.cle_vapid()
    monkeypatch.setenv("APP_URL", "https://portable.tailnet.ts.net")
    assert push.cle_vapid().sujet == "https://portable.tailnet.ts.net"
    monkeypatch.setenv("VAPID_CLE_PUBLIQUE", push.generer_cles()[1])
    with pytest.raises(push.PushIndisponible, match="ne correspond pas"):
        push.cle_vapid()


@pytest.mark.parametrize("adresse, permise", [
    (APPLE, True), ("https://api.push.apple.com/x", True), ("https://fcm.googleapis.com/fcm/send/x", True),
    ("https://updates.push.services.mozilla.com/wpush/v2/x", True),
    ("http://web.push.apple.com/x", False), ("https://web.push.apple.com:8443/x", False),
    ("https://127.0.0.1/x", False), ("https://push.apple.com.exemple.fr/x", False), ("https://ollama:11434/", False),
])
def test_seuls_les_services_de_push_connus(adresse, permise):
    assert push.adresse_permise(adresse) is permise


def _abonnement_ua():
    ua = ec.generate_private_key(ec.SECP256R1())
    return ua, {"endpoint": APPLE, "p256dh": push.b64(push._publique_brute(ua)), "auth": push.b64(b"0123456789abcdef")}


def test_envoi_entetes_et_codes():
    privee, publique = push.generer_cles()
    cle = push.CleVapid(privee, publique, "mailto:a@b.fr")
    _, abonnement = _abonnement_ua()
    vus = []

    def poster(url, data, headers, timeout):
        vus.append((url, headers))
        return SimpleNamespace(status_code=201, text="")
    r = push.envoyer(abonnement, {"titre": "Chasseur"}, cle, poster=poster)
    assert r.ok and not r.expire
    url, entetes = vus[0]
    assert url == APPLE and entetes["Content-Encoding"] == "aes128gcm" and entetes["TTL"] == str(push.TTL_S)
    assert entetes["Authorization"].startswith("vapid t=") and entetes["Authorization"].endswith(f", k={publique}")
    assert push.envoyer(abonnement, {}, cle, poster=lambda *a, **k: SimpleNamespace(status_code=410, text="")).expire
    assert push.envoyer(abonnement, {}, cle, poster=lambda *a, **k: SimpleNamespace(status_code=404, text="")).expire

    def panne(*a, **k):
        raise ConnectionError
    r = push.envoyer(abonnement, {}, cle, poster=panne)
    assert r.code == 0 and not r.expire
    assert push.envoyer({**abonnement, "endpoint": "https://10.0.0.1/x"}, {}, cle, poster=poster).expire


# ─── API ──────────────────────────────────────────────────────────────────────
@pytest.fixture
def cles(monkeypatch):
    privee, publique = push.generer_cles()
    monkeypatch.setenv("VAPID_CLE_PRIVEE", privee)
    monkeypatch.setenv("VAPID_CLE_PUBLIQUE", publique)
    monkeypatch.setenv("APP_URL", "https://portable.tailnet.ts.net")
    return publique


@pytest.fixture
def service(monkeypatch):
    """Faux service de push : codes rendus dans l'ordre, envois notés."""
    etat = SimpleNamespace(codes=[], envois=[])

    def poster(url, data, headers, timeout):
        etat.envois.append(url)
        return SimpleNamespace(status_code=etat.codes.pop(0) if etat.codes else 201, text="")
    monkeypatch.setattr(notifications, "CANAUX", [notifications.CanalPush(poster)])
    return etat


def _abonner(client, endpoint=APPLE, agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) Safari/604.1"):
    _, a = _abonnement_ua()
    return client.post("/api/notifications/abonnement", headers={"User-Agent": agent},
                       json={"endpoint": endpoint, "keys": {"p256dh": a["p256dh"], "auth": a["auth"]},
                             "installee": True})


def test_sans_cles_paramètres_le_dit(utilisateur):
    client, _ = utilisateur("a@test.fr")
    r = client.get("/api/notifications").json()
    assert r["cle_publique"] is None and "VAPID" in r["indisponible"]
    assert client.post("/api/notifications/essai").status_code == 400


def test_abonnement_par_appareil_puis_essai(utilisateur, cles, service):
    client, user_id = utilisateur("a@test.fr")
    assert client.get("/api/notifications").json()["cle_publique"] == cles
    r = _abonner(client)
    assert r.status_code == 200 and r.json()["appareil"] == "iPhone, Safari (application installée)"
    assert _abonner(client, endpoint=APPLE + "-ipad", agent="Mozilla/5.0 (Macintosh) Chrome/131 Safari/537").json()[
        "appareil"] == "Mac, Chrome (application installée)"
    assert len(client.get("/api/notifications").json()["appareils"]) == 2
    r = client.post("/api/notifications/essai").json()
    assert r == {"envoyees": 2, "echecs": [], "retires": 0} and service.envois == [APPLE, APPLE + "-ipad"]
    appareils = client.get("/api/notifications").json()["appareils"]
    assert all(a["utilise_le"] and a["dernier_code"] == 201 for a in appareils)


def test_abonnement_expire_supprime(utilisateur, cles, service):
    client, _ = utilisateur("a@test.fr")
    _abonner(client)
    service.codes = [410]
    assert client.post("/api/notifications/essai").json() == {"envoyees": 0, "echecs": [], "retires": 1}
    assert client.get("/api/notifications").json()["appareils"] == []


def test_abonnement_refuse(utilisateur, cles):
    client, _ = utilisateur("a@test.fr")
    assert _abonner(client, endpoint="https://127.0.0.1:9/x").status_code == 400
    r = client.post("/api/notifications/abonnement", json={"endpoint": APPLE, "keys": {"p256dh": "abc", "auth": "x"}})
    assert r.status_code == 400 and "illisibles" in r.json()["erreur"]


def test_meme_appareil_autre_compte_et_isolement(utilisateur, cles, service):
    a, _ = utilisateur("a@test.fr")
    b, b_id = utilisateur("b@test.fr")
    id_a = _abonner(a).json()["id"]
    assert b.post(f"/api/notifications/appareils/{id_a}/retirer").status_code == 400   # pas le sien
    _abonner(b)                                     # même navigateur, autre compte : passe à b
    db = SessionLocal()
    try:
        assert [(x.user_id, x.endpoint) for x in db.query(AbonnementPush).all()] == [(b_id, APPLE)]
    finally:
        db.close()
    assert a.get("/api/notifications").json()["appareils"] == []
    assert b.post(f"/api/notifications/appareils/{id_a}/retirer").json() == {"ok": True}


def test_types_coupes_sauf_l_essai(utilisateur, cles, service):
    client, user_id = utilisateur("a@test.fr")
    _abonner(client)
    assert client.post("/api/notifications/types", json={"actifs": {"liste_prete": False}}).json() == {
        "coupes": ["liste_prete"]}
    assert client.post("/api/notifications/types", json={"actifs": {"inconnu": True}}).status_code == 400
    types = {t["cle"]: t["actif"] for t in client.get("/api/notifications").json()["types"]}
    assert types["liste_prete"] is False and types["envoi_termine"] is True
    coupee = notifications.notifier(user_id, notifications.Notification("liste_prete", "Chasseur", "12 prêtes"))
    assert coupee.envoyees == 0 and service.envois == []
    assert notifications.notifier(user_id, notifications.Notification("envoi_termine", "Chasseur", "x")).envoyees == 1
    assert client.post("/api/notifications/essai").json()["envoyees"] == 1


def test_notification_sans_cles_ne_leve_pas_hors_essai(utilisateur):
    _, user_id = utilisateur("a@test.fr")
    bilan = notifications.notifier(user_id, notifications.Notification("envoi_termine", "Chasseur", "x"))
    assert bilan.envoyees == 0


# ─── Application installable ──────────────────────────────────────────────────
def test_manifeste_et_service_worker_publics(client):
    sw = client.get("/sw.js")
    assert sw.status_code == 200 and sw.headers["content-type"].startswith("text/javascript")
    assert sw.headers["cache-control"] == "no-cache" and "content-security-policy" in sw.headers
    assert 'addEventListener("push"' in sw.text and 'addEventListener("fetch"' not in sw.text   # aucun cache
    m = client.get("/manifest.webmanifest")
    assert m.status_code == 200 and m.headers["content-type"].startswith("application/manifest+json")
    manifeste = m.json()
    assert manifeste["display"] == "standalone" and manifeste["start_url"] == "/"
    for icone in manifeste["icons"]:
        assert client.get(icone["src"]).status_code == 200


def test_pages_liees_au_manifeste_et_a_l_icone_apple(client, utilisateur):
    connecte, _ = utilisateur("a@test.fr")
    for page in (client.get("/login"), connecte.get("/alternance")):
        assert '<link rel="manifest" href="/manifest.webmanifest">' in page.text
        assert 'rel="apple-touch-icon"' in page.text and 'apple-mobile-web-app-capable' in page.text
    assert "data-notifs-activer" in connecte.get("/alternance").text


def test_compte_ordinaire_sans_nom_de_variable(utilisateur, monkeypatch):
    """D286 : l'administratrice (premier compte) voit la cause technique ; un
    compte ordinaire voit ce qui ne marche pas et quoi faire."""
    admin, _ = utilisateur("a@test.fr")
    ordinaire, _ = utilisateur("b@test.fr")
    assert "VAPID" in admin.get("/api/notifications").json()["indisponible"]
    texte = ordinaire.get("/api/notifications").json()["indisponible"]
    assert "VAPID" not in texte and ".env" not in texte and "scripts/" not in texte and "administratrice" in texte
    erreur = ordinaire.post("/api/notifications/essai").json()["erreur"]
    assert "VAPID" not in erreur and "administratrice" in erreur
    monkeypatch.delenv("CLE_CHIFFREMENT", raising=False)
    assert "CLE_CHIFFREMENT" in admin.get("/api/compte_envoi").json()["raison"]
    raison = ordinaire.get("/api/compte_envoi").json()["raison"]
    assert "CLE_" not in raison and "pas encore réglé" in raison and "administratrice" in raison
