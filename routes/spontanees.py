"""
routes/spontanees.py
====================
Candidatures spontanées : statistiques, étapes du pipeline (récupérer,
scraper, valider, envoyer) dans des threads, arrêt, validation manuelle des
emails, « J'ai postulé » sur La Bonne Alternance (D130).
"""

import threading

from fastapi import Body, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from auth.securite import utilisateur_requis
from database.entreprises_db import calculer_stats
from database.models import User
from database.profil_db import (lire_profil)
from offres.la_bonne_alternance import ignoree_pour_profil as lba_ignoree_pour_profil
from routes import commun
from routes.commun import limite_appliquee, mode_requis, routeur_prive
from shared import config
from shared.erreurs import ErreurUtilisateur
from shared.ia import en_fond
from shared.modes import get_mode
from shared.pipelines import SPONTANEES

router = routeur_prive()


class Fetch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_entreprises: int | None = None

class Scraper(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_scrapees: int | None = None

class Revalider(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_revalidations: int | None = None

class ValiderEmails(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int

class ValiderAdresse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int
    adresse: str = Field(min_length=3, max_length=255)

class Envoyer(BaseModel):
    limite: int | None = None
    test: bool = False
    # Sélection cochée dans « Prêtes » (D266) : seules ces entreprises, à
    # l'adresse montrée ; None : les prochaines, dans l'ordre (comme avant)
    ids: list[int] | None = Field(None, max_length=500)


class LancerRecherche(BaseModel):
    model_config = ConfigDict(extra="forbid")
    modes: list[str] = Field(min_length=1, max_length=3)
    cible: int = Field(30, ge=1, le=100)


# ─── Spontanées — Stats ───────────────────────────────────────────────────────

@router.post("/api/spontanees/postule_lba")
def api_spontanees_postule_lba(body: dict = Body(...), user: User = Depends(utilisateur_requis),
                               mode: str = Depends(mode_requis)):
    """« J'ai postulé » après une candidature sur La Bonne Alternance (D130) :
    l'entreprise passe « Envoyée » à la date donnée (jour de Paris,
    aujourd'hui par défaut, jamais dans le futur) et entre dans le suivi."""
    from datetime import datetime, time
    from database.dates import fuseau_affichage, maintenant_affichage
    from database.entreprises_db import marquer_postule_lba
    from shared.stage import lire_date
    jour = lire_date(str(body.get("date") or ""), "Date de candidature") or maintenant_affichage().date()
    if jour > maintenant_affichage().date():
        raise ErreurUtilisateur("La date de candidature ne peut pas être dans le futur.")
    try:
        ident = int(body.get("id"))
    except (TypeError, ValueError):
        raise ErreurUtilisateur("Entreprise introuvable.") from None
    instant = datetime.combine(jour, time(12), tzinfo=fuseau_affichage())
    if not marquer_postule_lba(user.id, ident, instant, mode=mode):
        return JSONResponse({"erreur": "Entreprise introuvable, déjà envoyée ou sans candidature La Bonne Alternance."},
                            status_code=404)
    return {"ok": True, "date": jour.isoformat()}


@router.post("/api/spontanees/postule")
def api_spontanees_postule(body: dict = Body(...), user: User = Depends(utilisateur_requis),
                           mode: str = Depends(mode_requis)):
    """« J'ai postulé » sur une entreprise, hors de l'application (D269) :
    elle passe « Envoyée » à la date donnée (jour de Paris, aujourd'hui par
    défaut, jamais dans le futur), avec le lien facultatif du site, et entre
    dans le suivi. Aucun mail, aucune relance par mail."""
    from datetime import datetime, time
    from database.dates import fuseau_affichage, maintenant_affichage
    from database.externes_db import marquer_postule
    from shared.liens import lien_http
    from shared.stage import lire_date
    jour = lire_date(str(body.get("date") or ""), "Date de candidature") or maintenant_affichage().date()
    if jour > maintenant_affichage().date():
        raise ErreurUtilisateur("La date de candidature ne peut pas être dans le futur.")
    lien = str(body.get("lien") or "").strip()[:2000]
    if lien and not lien_http(lien):
        raise ErreurUtilisateur("Le lien doit commencer par http:// ou https://.")
    try:
        ident = int(body.get("id"))
    except (TypeError, ValueError):
        raise ErreurUtilisateur("Entreprise introuvable.") from None
    instant = datetime.combine(jour, time(12), tzinfo=fuseau_affichage())
    if not marquer_postule(user.id, ident, instant, lien, mode=mode):
        return JSONResponse({"erreur": "Entreprise introuvable dans ce mode, ou candidature déjà envoyée."},
                            status_code=404)
    return {"ok": True, "date": jour.isoformat()}


@router.get("/api/spontanees/non_contactees")
def api_spontanees_non_contactees(user: User = Depends(utilisateur_requis), mode: str = Depends(mode_requis)):
    """Entreprises du mode pas encore contactées, pour « J'ai postulé
    ailleurs » dans Candidatures (D286) : [{id, nom, ville}], par nom."""
    from database.connexion import SessionLocal
    from database.models import Entreprise, EntrepriseMode
    with SessionLocal() as db:
        lignes = (db.query(Entreprise.id, Entreprise.nom_commercial, Entreprise.extra, Entreprise.ville)
                    .join(EntrepriseMode, EntrepriseMode.entreprise_id == Entreprise.id)
                    .filter(EntrepriseMode.user_id == user.id, EntrepriseMode.mode == mode,
                            EntrepriseMode.mail_envoye.is_(False)).all())
    out = [{"id": i, "nom": (n or (x or {}).get("nom") or "?").strip()[:80], "ville": v or ""} for i, n, x, v in lignes]
    return {"entreprises": sorted(out, key=lambda e: e["nom"].lower())}


def _adresses_invalides(stats: dict, user_id: int, mode: str):
    """Adresse retenue invalidée par un bounce définitif (D229) : l'interface
    montre l'adresse réellement visée (le secours) et sa raison, comme
    l'envoi ; les entreprises revenues « adresse invalide » et prêtes à
    renvoyer au secours sont listées à part (a_renvoyer)."""
    from spontanees.envoi import visees_apres_invalides
    visees = visees_apres_invalides(user_id, mode)
    for e in stats.get("prochaines") or []:
        v = visees.get(e["id"])
        if not v:
            continue
        d = e.setdefault("destinataire", {})
        d.update(adresse=v["adresse"], raison=v["raison"], invalides=v["invalides"],
                 raisons_invalides=v["raisons_invalides"],
                 toutes_invalides=not v["adresse"],
                 secours=[a for a in d.get("secours") or [] if a not in v["invalides"] and a != v["adresse"]])
        e["email"] = v["adresse"]
    stats["a_renvoyer"] = [v for v in visees.values() if v["envoyee"]]


@router.get("/api/spontanees/stats")
def api_spontanees_stats(request: Request, user: User = Depends(utilisateur_requis),
                         mode: str = Depends(mode_requis)):
    # Lecture des stats depuis la base
    stats = calculer_stats(user.id, mode)
    # Maximums utiles des lancements (le serveur les applique aussi)
    from database.entreprises_db import compter_a_scraper
    from spontanees.envoi import pretes
    stats["a_scraper"] = compter_a_scraper(user.id, mode)
    # « Prêtes » (D266) : toutes celles que l'envoi viserait, dans son ordre, à cocher
    stats["pretes"] = pretes(user.id, mode)
    stats["a_envoyer"] = len(stats["pretes"])
    _adresses_invalides(stats, user.id, mode)
    from database.entreprises_db import compter_a_valider
    stats["a_valider"] = compter_a_valider(user.id, mode)
    # Ce que « Récupérer » ne cherchera pas, dit avant tout lancement
    from shared.naf import sirene_pour_profil
    stats["avertissement_recuperer"] = sirene_pour_profil(lire_profil(user.id, mode=mode))["avertissement"]
    # On ajoute l'état du pipeline de l'utilisateur, géré en mémoire
    etat = commun.pipelines.etat(SPONTANEES, user.id)
    stats.update({cle: etat[cle] for cle in ("en_cours", "etape", "message", "pourcentage", "mode_test", "mode")})
    return stats

@router.post("/api/spontanees/stop")
def api_spontanees_stop(user: User = Depends(utilisateur_requis)):
    """Arrête le pipeline spontané de l'utilisateur connecté, et lui seul."""
    en_cours = commun.pipelines.demander_arret(user.id)
    if en_cours:
        commun.pipelines.log(user.id, "⏹️  Arrêt demandé par l'utilisateur")
    return {"ok": True, "en_cours": en_cours}


def _lancer_spontanees(user_id: int, etape: str, message: str, debut_log: str,
                       travail, fin_message: str, fin_log: str, nom_erreur: str, **etat):
    """Lance une étape du pipeline spontané dans un thread, pour cet utilisateur.
    travail(stop_event, log_fn, on_progress) fait le vrai travail.
    Retourne une réponse 400 si un pipeline spontané de l'utilisateur tourne déjà."""
    if not commun.pipelines.demarrer(SPONTANEES, user_id, etape=etape, message=message, **etat):
        en_cours = commun.pipelines.etat(SPONTANEES, user_id)
        if not en_cours["en_cours"]:
            return JSONResponse({"erreur": "Campagne automatique en cours : réessaie quand elle aura fini cette étape."},
                                status_code=400)
        en_cours = en_cours.get("mode")
        return JSONResponse({"erreur": f"Pipeline déjà en cours (mode {en_cours})"}, status_code=400)
    arret = commun.pipelines.evenement_arret(user_id)

    def log(msg):
        commun.pipelines.log(user_id, msg)

    def on_progress(pct, message=None):
        champs = {"pourcentage": pct}
        if message:
            champs["message"] = message
        commun.pipelines.maj(SPONTANEES, user_id, **champs)

    def lancer():
        log(debut_log)
        try:
            travail(arret, log, on_progress)
            if arret.is_set():
                commun.pipelines.maj(SPONTANEES, user_id, message="Arrêté — données sauvegardées")
            else:
                commun.pipelines.maj(SPONTANEES, user_id, message=fin_message)
                log(fin_log)
        except Exception as e:
            commun.pipelines.maj(SPONTANEES, user_id, message=f"Erreur {nom_erreur} : {e}")
            log(f"❌ Erreur {nom_erreur} : {e}")
        finally:
            commun.pipelines.terminer(SPONTANEES, user_id, etape=None)

    threading.Thread(target=en_fond(lancer), daemon=True).start()   # attend l'IA comme un fond (D277)
    return {"status": "démarré"}


def _aveclimite_appliquee(reponse, **limite):
    """Ajoute la limite effective à la réponse d'un lancement réussi."""
    if isinstance(reponse, dict):
        reponse.update(limite)
    return reponse

@router.post("/api/spontanees/fetch")
def api_spontanees_fetch(request: Request, body: Fetch | None = None,
                         user: User = Depends(utilisateur_requis), mode: str = Depends(mode_requis)):
    user_id = user.id
    maximum, note = limite_appliquee("entreprises", body.max_entreprises if body else None, user_id=user.id, mode=mode)
    # Même profil que fetch_entreprises (celui du mode) : LBA si le mode l'utilise, et Sirene
    from shared.naf import sirene_pour_profil
    profil = lire_profil(user_id, mode=mode)
    sirene = sirene_pour_profil(profil)
    avec_lba = "lba" in get_mode(mode)["sources"]
    if sirene["rien_a_chercher"] and not avec_lba:
        # Sirene seule source du mode (job, stage) : rien ne serait cherché
        raise ErreurUtilisateur(sirene["avertissement"])
    avertissement = " ".join(filter(None, [lba_ignoree_pour_profil(profil) if avec_lba else "",
                                           sirene["avertissement"]]))

    def travail(arret, log, on_progress):
        from spontanees.recuperation import main as fetch_main
        fetch_main(stop_event=arret, on_progress=on_progress, user_id=user_id,
                   max_entreprises=maximum, log_fn=log, mode=mode)

    return _aveclimite_appliquee(_lancer_spontanees(
        user_id, "fetch", "Récupération des entreprises en Île-de-France...",
        f"▶ Fetch entreprises démarré (au plus {maximum} nouvelles entreprises){note}", travail,
        "Fetch terminé !", "✅ Fetch terminé", "fetch", mode=mode), max_entreprises=maximum,
        **({"avertissement": avertissement} if avertissement else {}))

@router.post("/api/spontanees/scraper")
def api_spontanees_scraper(request: Request, body: Scraper | None = None,
                           user: User = Depends(utilisateur_requis), mode: str = Depends(mode_requis)):
    user_id = user.id
    from database.entreprises_db import compter_a_scraper
    disponibles = compter_a_scraper(user_id, mode)
    if not disponibles:
        raise ErreurUtilisateur("Aucune entreprise dont chercher les emails : lance d'abord « Trouver des entreprises ».")
    maximum, note = limite_appliquee("scrapees", body.max_scrapees if body else None, disponibles, user_id=user.id, mode=mode)

    def travail(arret, log, on_progress):
        from spontanees.recherche_emails import main as scraper_main
        scraper_main(stop_event=arret, log_fn=log, user_id=user_id, on_progress=on_progress,
                     max_scrapees=maximum, mode=mode)

    return _aveclimite_appliquee(_lancer_spontanees(
        user_id, "scraper", "Scraping des emails...",
        f"▶ Scraper emails démarré (au plus {maximum} entreprises){note}", travail,
        "Scraping terminé !", "✅ Scraping terminé", "scraper", mode=mode), max_scrapees=maximum)

# ─── « Lancer une recherche » : la campagne, depuis l'interface (D266) ───────
def _resultat(bilan: dict) -> list[str]:
    """Une ligne par mode : ce que la recherche a donné."""
    lignes = []
    for mode, b in (bilan or {}).items():
        texte = (f"{mode} : {b.get('examinees', 0)} entreprises examinées, {b.get('emails_trouves', 0)} emails trouvés, "
                 f"{b.get('pretes', 0)} prêtes")
        if "envoyes" in b:
            texte += f", {b['envoyes']} envoyés"
        if precision := b.get("erreur") or b.get("raison"):
            texte += f" ({precision})"
        lignes.append(texte)
    return lignes


@router.get("/api/spontanees/campagne")
def api_spontanees_campagne(user: User = Depends(utilisateur_requis)):
    """État de la recherche lancée ici (avancement) et dernière recherche de
    l'utilisateur : date, état, résultat par mode (D266)."""
    from database.campagnes_db import derniere
    from spontanees import campagne_interface
    d = derniere(user.id)
    return {**campagne_interface.etat(user.id),
            "derniere": None if d is None else {"debut": d["debut"], "fin": d["fin"], "etat": d["etat"],
                                                "resultat": _resultat(d["bilan"])}}


@router.post("/api/spontanees/campagne/lancer")
def api_spontanees_campagne_lancer(body: LancerRecherche, user: User = Depends(utilisateur_requis)):
    """Recherche des modes choisis jusqu'à la cible, en arrière-plan ; rien n'est envoyé."""
    from spontanees import campagne_interface
    return {"status": "démarré", **campagne_interface.lancer(user.id, body.modes, body.cible)}


@router.post("/api/spontanees/campagne/arreter")
def api_spontanees_campagne_arreter(user: User = Depends(utilisateur_requis)):
    from spontanees import campagne_interface
    return {"ok": True, "en_cours": campagne_interface.arreter(user.id)}


# ─── Emails non validés par l'IA : jamais envoyés tels quels (D15) ────────────
@router.get("/api/spontanees/a_valider")
def api_spontanees_a_valider(request: Request, user: User = Depends(utilisateur_requis),
                             mode: str = Depends(mode_requis)):
    from database.entreprises_db import lire_a_valider
    return lire_a_valider(user.id, mode)

@router.post("/api/spontanees/valider")
def api_spontanees_valider(body: ValiderEmails, user: User = Depends(utilisateur_requis)):
    """Validation manuelle des emails d'une entreprise, une à la fois."""
    from database.entreprises_db import valider_emails
    if not valider_emails(user.id, body.id):
        return JSONResponse({"erreur": "Entreprise introuvable ou sans email à valider"}, status_code=404)
    return {"ok": True}

@router.post("/api/spontanees/valider_adresse")
def api_spontanees_valider_adresse(body: ValiderAdresse, user: User = Depends(utilisateur_requis)):
    """Validation manuelle d'une adresse, douteuse, écartée par l'IA ou rejetée."""
    from database.entreprises_db import valider_adresse
    if not valider_adresse(user.id, body.id, body.adresse):
        return JSONResponse({"erreur": "Adresse introuvable ou déjà validée"}, status_code=404)
    return {"ok": True}

@router.post("/api/spontanees/rejeter_adresse")
def api_spontanees_rejeter_adresse(body: ValiderAdresse, user: User = Depends(utilisateur_requis)):
    """Rejet manuel d'une adresse, douteuse ou écartée par l'IA (D216)."""
    from database.entreprises_db import rejeter_adresse
    if not rejeter_adresse(user.id, body.id, body.adresse):
        return JSONResponse({"erreur": "Adresse introuvable ou déjà traitée"}, status_code=404)
    return {"ok": True}

class ChoisirDestinataire(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int
    adresse: str = Field(default="", max_length=255)


@router.post("/api/spontanees/destinataire")
def api_spontanees_destinataire(body: ChoisirDestinataire, user: User = Depends(utilisateur_requis)):
    """Destinataire choisi à la main parmi les adresses validées (D228) ;
    adresse vide : retour au choix automatique."""
    from database.entreprises_db import choisir_destinataire
    if not choisir_destinataire(user.id, body.id, body.adresse):
        return JSONResponse({"erreur": "Entreprise introuvable ou adresse non validée"}, status_code=404)
    return {"ok": True}

@router.post("/api/spontanees/revalider")
def api_spontanees_revalider(request: Request, body: Revalider | None = None,
                             user: User = Depends(utilisateur_requis), mode: str = Depends(mode_requis)):
    """Relance la validation par l'IA des entreprises du mode aux emails non validés."""
    user_id = user.id
    if not config.analyse_ia_active():
        raise ErreurUtilisateur("Validation par l'IA indisponible : l'IA est désactivée (ANALYSE_IA=false). "
                                "Valide les emails à la main.")
    from database.entreprises_db import compter_a_valider
    disponibles = compter_a_valider(user_id, mode)
    if not disponibles:
        raise ErreurUtilisateur("Aucun email en attente de validation.")
    maximum, note = limite_appliquee("revalidations", body.max_revalidations if body else None, disponibles, user_id=user.id, mode=mode)

    def travail(arret, log, on_progress):
        from spontanees.recherche_emails import revalider
        revalider(user_id, stop_event=arret, log_fn=log, on_progress=on_progress, max_n=maximum, mode=mode)

    return _aveclimite_appliquee(_lancer_spontanees(
        user_id, "revalider", "Validation IA des emails...",
        f"▶ Validation IA démarrée (au plus {maximum} entreprises){note}", travail,
        "Validation terminée !", "✅ Validation terminée", "validation", mode=mode),
        max_revalidations=maximum)

@router.post("/api/spontanees/envoyer")
def api_spontanees_envoyer(body: Envoyer, request: Request, user: User = Depends(utilisateur_requis),
                           mode: str = Depends(mode_requis)):
    user_id = user.id
    # Plafond de sécurité par lancement (réputation du compte d'envoi)
    # Refus clair AVANT tout lancement : pas de clé (503), pas de compte ou
    # compte jamais vérifié (400), plafond du jour déjà atteint (400), rien à envoyer (400)
    # (balise inconnue, ou vide dans le profil : dates du stage... : 400 aussi)
    from spontanees.envoi import compter_a_envoyer, pretes, verifier_avant_envoi
    compte = verifier_avant_envoi(user_id, mode)
    autorises = None
    if body.ids is not None:
        # Sélection (D266) : l'adresse montrée dans « Prêtes », celle que l'envoi viserait ; rien d'autre ne part
        choisies = set(body.ids)
        autorises = {e["id"]: e["adresses"] for e in pretes(user_id, mode) if e["id"] in choisies}
        if not autorises:
            raise ErreurUtilisateur("Rien à envoyer : aucune entreprise cochée n'est encore prête dans ce mode.")
        disponibles = len(autorises)
    else:
        disponibles = compter_a_envoyer(user_id, mode)
    if not disponibles:
        raise ErreurUtilisateur("Rien à envoyer : aucune entreprise avec un email non contacté dans ce mode.")
    limite, note = limite_appliquee("mails", disponibles if autorises else body.limite, disponibles,
                                    user_id=user.id, mode=mode)
    # Mode test : option du compte d'envoi, ou demandé pour ce lancement
    test = bool(body.test or compte["mode_test"])
    if test:
        message = f"🧪 MODE TEST : envoi vers {compte['adresse']} (limite : {limite})..."
        debut = f"▶ Envoi démarré, limite {limite}{note}. 🧪 MODE TEST : tout part vers {compte['adresse']}"
    else:
        message = f"Envoi en cours (limite : {limite})..."
        debut = f"▶ Envoi démarré, limite {limite}{note}"

    def travail(arret, log, on_progress):
        from spontanees.envoi import main as env_main
        env_main(limite=limite, test=test, stop_event=arret, log_fn=log,
                 user_id=user_id, on_progress=on_progress, mode=mode, autorises=autorises)

    reponse = _lancer_spontanees(user_id, "envoyer", message, debut, travail,
                                 "Envoi de test terminé !" if test else "Envoi terminé !",
                                 "✅ Envoi terminé", "envoi", mode_test=test, mode=mode)
    return _aveclimite_appliquee(reponse, limite=limite, mode_test=test,
                                 **({"selection": len(autorises)} if autorises else {}))
