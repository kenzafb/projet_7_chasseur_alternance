"""
auth/routes.py
=============
Routes d'authentification : affichage des pages + traitement des formulaires.
  GET  /login     → page de connexion
  POST /login     → vérifie, ouvre la session, redirige vers l'accueil
  POST /logout    → ferme la session (POST seulement, D134)
  GET  /register  → avertissement (chiffrement, mot de passe d'application),
                    puis ?etape=formulaire : page d'inscription
  POST /register  → crée le compte + son profil vide, connecte, redirige
  GET/POST /mot-de-passe-temporaire → changement obligatoire du mot de passe
                    temporaire donné par l'administratrice (D123)
  GET  /mot-de-passe-oublie → contacter l'administratrice (version locale)

Inscription sur invitation (securite) : un code à usage unique, créé par
l'administratrice dans Paramètres (auth/invitations.py). CODE_INVITATION ne
sert plus que pour le premier compte d'une base vide. La case « j'ai lu
l'avertissement » est exigée par le serveur, pas seulement par la page.
"""

from fastapi import APIRouter, Request, Form
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from auth import invitations
from shared.config import COOKIE_SECURE, TEMPLATES_DIR
from database.connexion import SessionLocal
from database.models import User, Profil
from auth.securite import (APPAREIL_JOURS, COOKIE_APPAREIL, ESSAIS_MAX_COMPTE, appareil_connu, cle_compte,
                           jeton_appareil)
from auth.securite import (attente_connexion, authentifier, effacer_echecs, hacher_mot_de_passe,
                           LONGUEUR_MIN_MOT_DE_PASSE, noter_echec, ouvrir_session, utilisateur_courant,
                           verifier_nouveau_mot_de_passe)
from shared.statique import url_statique

router = APIRouter()
templates = Jinja2Templates(directory=TEMPLATES_DIR)
# Feuille de style des pages de connexion, versionnée par son contenu (D150)
templates.env.globals.update(statique=url_statique)


# ─── Connexion ────────────────────────────────────────────────────────────────
SESSION_EXPIREE = ("Session expirée : ta dernière action n'a pas été enregistrée. "
                   "Reconnecte-toi, puis refais-la.")


@router.get("/login")
def page_login(request: Request):
    # ?expiree=1 : l'interface a reçu un 401 pendant une action (D280, static/js/api.js)
    info = SESSION_EXPIREE if request.query_params.get("expiree") == "1" else None
    return templates.TemplateResponse(request, "login.html", {"erreur": None, "info": info})


def _minutes(secondes: int) -> int:
    return max(1, -(-secondes // 60))


@router.post("/login")
def traiter_login(request: Request, email: str = Form(...), mot_de_passe: str = Form(...)):
    # Échecs comptés par email et adresse IP (D134), et par compte toutes adresses
    # confondues (D291), sauf depuis un appareil déjà connecté à ce compte
    cle = f"{email.lower().strip()}|{request.client.host if request.client else ''}"
    connu = appareil_connu(request.cookies.get(COOKIE_APPAREIL, ""), email)
    if attente := attente_connexion(cle):
        return templates.TemplateResponse(
            request, "login.html", {"erreur": f"Trop d'essais : réessaie dans {_minutes(attente)} min."},
            status_code=429)
    if not connu and (attente := attente_connexion(cle_compte(email), essais_max=ESSAIS_MAX_COMPTE)):
        return templates.TemplateResponse(
            request, "login.html",
            {"erreur": f"Trop d'essais sur ce compte : réessaie dans {_minutes(attente)} min, ou depuis un "
                       "appareil déjà utilisé pour te connecter."}, status_code=429)
    user = authentifier(email, mot_de_passe)
    if not user:
        noter_echec(cle)
        if not connu:
            noter_echec(cle_compte(email))
        return templates.TemplateResponse(
            request, "login.html",
            {"erreur": "Email ou mot de passe incorrect."},
        )
    effacer_echecs(cle)
    # Ouvre la session : l'id et l'empreinte du mot de passe, jamais le mot de passe
    request.session.clear()
    ouvrir_session(request, user)
    if user.mot_de_passe_temporaire:          # D123 : à changer avant tout le reste
        reponse = RedirectResponse(url="/mot-de-passe-temporaire", status_code=303)
    else:
        reponse = RedirectResponse(url="/", status_code=303)
    # Appareil reconnu aux prochaines connexions, même si le compte est visé ailleurs (D291)
    reponse.set_cookie(COOKIE_APPAREIL, jeton_appareil(user.email), max_age=APPAREIL_JOURS * 86400,
                       httponly=True, samesite="lax", secure=COOKIE_SECURE, path="/login")
    return reponse


# ─── Mot de passe temporaire (D123) ───────────────────────────────────────────
def _page_temporaire(request, erreur=None, status_code=200):
    return templates.TemplateResponse(
        request, "mot_de_passe_temporaire.html",
        {"erreur": erreur, "longueur_min": LONGUEUR_MIN_MOT_DE_PASSE}, status_code=status_code)


@router.get("/mot-de-passe-temporaire")
def page_mot_de_passe_temporaire(request: Request):
    user = utilisateur_courant(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    if not user.mot_de_passe_temporaire:
        return RedirectResponse(url="/", status_code=303)
    return _page_temporaire(request)


@router.post("/mot-de-passe-temporaire")
def traiter_mot_de_passe_temporaire(request: Request, ancien: str = Form(""), nouveau: str = Form(""),
                                    confirmation: str = Form("")):
    from auth.compte import changer_mot_de_passe
    from shared.erreurs import ErreurUtilisateur
    user = utilisateur_courant(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    if not user.mot_de_passe_temporaire:
        return RedirectResponse(url="/", status_code=303)
    try:
        a_jour = changer_mot_de_passe(user.id, ancien, nouveau, confirmation)
    except ErreurUtilisateur as e:
        return _page_temporaire(request, str(e).replace("Mot de passe actuel", "Mot de passe temporaire"),
                                status_code=400)
    ouvrir_session(request, a_jour)
    return RedirectResponse(url="/", status_code=303)


# ─── Mot de passe oublié (version locale, D123) ───────────────────────────────
@router.get("/mot-de-passe-oublie")
def page_mot_de_passe_oublie(request: Request):
    return templates.TemplateResponse(request, "mot_de_passe_oublie.html", {})


# ─── Déconnexion ───────────────────────────────────────────────────────────────
@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)


# ─── Inscription ───────────────────────────────────────────────────────────────
def _ouvertes() -> bool:
    db = SessionLocal()
    try:
        return invitations.inscriptions_ouvertes(db)
    finally:
        db.close()


def _page_register(request, erreur=None, status_code=200, ouverte=None):
    return templates.TemplateResponse(
        request, "register.html",
        {"erreur": erreur, "ouverte": _ouvertes() if ouverte is None else ouverte,
         "longueur_min": LONGUEUR_MIN_MOT_DE_PASSE},
        status_code=status_code,
    )


def _page_avertissement(request, erreur=None, status_code=200):
    return templates.TemplateResponse(
        request, "register_avertissement.html",
        {"erreur": erreur, "longueur_min": LONGUEUR_MIN_MOT_DE_PASSE}, status_code=status_code)


@router.get("/register")
def page_register(request: Request, etape: str = ""):
    if etape != "formulaire" and _ouvertes():
        return _page_avertissement(request)
    return _page_register(request)


MESSAGE_CODE = "Code d'invitation invalide, déjà utilisé ou expiré."


@router.post("/register")
def traiter_register(request: Request,
                     email: str = Form(...),
                     mot_de_passe: str = Form(...),
                     code_invitation_saisi: str = Form("", alias="code_invitation"),
                     prenom: str = Form(""),
                     nom: str = Form(""),
                     compris: str = Form("")):
    if not _ouvertes():
        return _page_register(request, status_code=403, ouverte=False)
    if compris != "oui":
        return _page_avertissement(request, "Lis cet avertissement, puis coche la case du formulaire.",
                                   status_code=400)
    if erreur := verifier_nouveau_mot_de_passe(mot_de_passe):
        return _page_register(request, erreur, status_code=400)
    email = email.lower().strip()
    db = SessionLocal()
    try:
        if db.query(User).filter_by(email=email).first():
            return _page_register(request, "Un compte existe déjà avec cet email.", status_code=400)
        premier = invitations.code_premier_compte(db, code_invitation_saisi)
        # Crée l'utilisateur et consomme le code dans la même transaction :
        # code refusé, rien n'est créé
        user = User(email=email, mot_de_passe_hash=hacher_mot_de_passe(mot_de_passe))
        db.add(user)
        db.flush()
        if not premier and not invitations.consommer(db, code_invitation_saisi, user.id):
            db.rollback()
            return _page_register(request, MESSAGE_CODE, status_code=403)
        # Premier compte, ou aucune administratrice : celui-ci le devient
        if not db.query(User.id).filter(User.administrateur.is_(True)).first():
            user.administrateur = True
        db.commit()
        db.refresh(user)
        # Crée un profil vide rattaché (il sera rempli via l'onboarding plus tard)
        db.add(Profil(user_id=user.id, prenom=prenom, nom=nom, email_contact=email))
        db.commit()
        # Connecte directement
        request.session.clear()
        ouvrir_session(request, user)
        return RedirectResponse(url="/alternance?bienvenue=1", status_code=303)
    finally:
        db.close()
