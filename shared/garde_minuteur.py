"""
shared/garde_minuteur.py
========================
Garde-fou du minuteur de la campagne (D265), appelé à chaque relevé de la
boîte (scripts/boite.py, chasseur-boite.timer) : en semaine, de 8 h à 18 h,
vérifie que chasseur-campagne.timer est actif et activé au démarrage, et
qu'aucune campagne ne tourne depuis plus de CAMPAGNE_BLOQUEE_H heures (le
minuteur ne relance pas une campagne qui tourne encore : la nuit suivante
serait perdue). Un problème : un message Telegram, une fois par jour au
plus (fichier dans config.CAMPAGNE_DIR). Lecture seule : rien n'est réglé.
"""

from datetime import datetime

from database.dates import maintenant_affichage
from shared import config, extinction

HEURES = (8, 18)              # relevés de 8 h à 18 h compris
CAMPAGNE_BLOQUEE_H = 20
FICHIER = "alerte_minuteur.txt"   # jour du dernier message


def problemes(etat: dict, maintenant: datetime) -> list[str]:
    """Ce qui empêchera la prochaine campagne de partir ; [] si rien."""
    if not etat["lu"]:
        return []        # systemctl muet : rien d'affirmé
    out = []
    if not etat["actif"]:
        out.append(f"{extinction.MINUTEUR} est inactif : aucune campagne ne partira")
    if not etat["au_demarrage"]:
        out.append(f"{extinction.MINUTEUR} n'est pas activé au démarrage : arrêté au prochain redémarrage du PC")
    if (depuis := etat["campagne_depuis"]) is not None:
        heures = (maintenant - depuis).total_seconds() / 3600
        if heures >= CAMPAGNE_BLOQUEE_H:
            out.append(f"une campagne tourne depuis le {depuis:%d/%m à %H:%M} ({heures:.0f} h) : tant qu'elle tourne, "
                       "le minuteur n'en lance pas d'autre")
    return out


def verifier(telegram=None, maintenant: datetime | None = None, journal=print) -> list[str]:
    """Contrôle du relevé : problèmes trouvés (journalisés à chaque fois),
    message Telegram une fois par jour. Hors des jours et heures : rien."""
    maintenant = maintenant or maintenant_affichage()
    if maintenant.weekday() >= 5 or not HEURES[0] <= maintenant.hour <= HEURES[1]:
        return []
    trouves = problemes(extinction.etat_minuteur(), maintenant)
    if not trouves:
        return []
    for p in trouves:
        journal(f"⚠️  Minuteur de campagne : {p}.")
    jour = maintenant.date().isoformat()
    fichier = config.CAMPAGNE_DIR / FICHIER
    try:
        deja = fichier.read_text(encoding="utf-8").strip() == jour
    except OSError:
        deja = False
    if deja or telegram is None:
        return trouves
    texte = ("⚠️ Minuteur de campagne :\n" + "\n".join(f"- {p}." for p in trouves)
             + f"\n\nÀ vérifier : systemctl --user status {extinction.MINUTEUR} {extinction.SERVICE}\n"
               "Ce message ne revient pas avant demain.")
    try:
        telegram.envoyer(texte)
    except Exception as e:    # Telegram injoignable : nouvel essai au relevé suivant
        journal(f"⚠️  Message du minuteur non envoyé ({type(e).__name__}) : nouvel essai au prochain relevé.")
        return trouves
    try:
        config.CAMPAGNE_DIR.mkdir(parents=True, exist_ok=True)
        fichier.write_text(jour, encoding="utf-8")
    except OSError as e:
        journal(f"⚠️  Jour du message du minuteur non gardé ({type(e).__name__}).")
    return trouves
