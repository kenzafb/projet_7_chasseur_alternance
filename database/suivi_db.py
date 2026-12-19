"""
database/suivi_db.py
====================
Tableau de suivi unique des candidatures d'un utilisateur dans un mode
(D107) : les offres où la personne a postulé (candidatures, statut de
suivi) et les candidatures spontanées envoyées (entreprises_modes,
statut_suivi). Une seule notion de candidature : chaque ligne est lue dans
sa table d'origine, rien n'est recopié ; un changement de statut est écrit
là où la candidature vit.

Statuts de suivi communs : envoye (offre postulée ou mail envoyé),
a_relancer, relancee, entretien, reponse, acceptee, refus, et bounce
(adresse invalide, spontanées seulement). Les candidatures faites ailleurs
(D269 : accusé confirmé, « J'ai postulé » sur une entreprise) sont des
lignes d'entreprise, avec leur poste et leur plateforme. « À relancer » est
aussi calculé, avec une seule règle, celle de l'envoi programmé (D238,
D282, D283) : selon le cas de sa réponse (boite/regle_relance.py), avec
la date prévue (« relance ») et le cas qui range la ligne (refus, « pas de
stage » : terminées). Une offre n'est jamais relancée par l'application :
« À relancer » et « Relancée » ne s'affichent pas pour elle (lue
« envoye », la valeur en base est gardée, D283).
"""

from database.candidatures_db import lire_candidature, lire_candidatures, modifier_candidature
from database.entreprises_db import NOTE_LBA, lire_entreprises_envoyees, modifier_statut_suivi
from database.externes_db import NOTE_SITE, NOTES_HORS_APPLICATION
from shared.liens import lien_http

# relancee et acceptee : étapes du tableau en colonnes de la refonte (D146)
# a_repondre : la réponse demande quelque chose (informations, autre contact), posé par la boîte (D229)
STATUTS_SUIVI = ("envoye", "a_relancer", "relancee", "a_repondre", "entretien", "reponse", "acceptee", "refus", "bounce")
STATUTS_OFFRE = ("envoye", "a_relancer", "relancee", "entretien", "reponse", "acceptee", "refus")   # pas de bounce sans mail
OFFRE, SPONTANEE = "offre", "spontanee"


def _offres(user_id: int, mode: str) -> list[dict]:
    lignes = []
    for o in lire_candidatures(user_id, mode=mode):
        if o.get("statut") not in STATUTS_OFFRE:
            continue
        statut = "envoye" if o["statut"] in ("a_relancer", "relancee") else o["statut"]   # D283 : affichage seul
        date = o.get("date_candidature") or ""
        lignes.append({"type": OFFRE, "id": o["id"], "entreprise": o.get("entreprise") or "",
                       "poste": o.get("titre") or "", "date": date, "statut": statut,
                       "lien": o.get("lien_candidature") or o.get("lien") or "",
                       "contact": o.get("email_candidature") or "",
                       "lettre": bool(o.get("lettre"))})
    return lignes


def _spontanees(user_id: int, mode: str) -> list[dict]:
    lignes = []
    for e in lire_entreprises_envoyees(user_id, mode):   # « à relancer » déjà calculé
        site = e.get("site_web") or e.get("url_scrapee") or ""
        if e.get("mail_note") == NOTE_LBA and e.get("lba"):
            # Candidature déposée sur La Bonne Alternance (D130) : lien vers sa page
            lignes.append({"type": SPONTANEE, "id": str(e["_id"]),
                           "entreprise": e.get("nom_montre") or e.get("nom_commercial") or e.get("nom") or "",
                           "ancien_nom": e.get("ancien_nom") or "",   # D285
                           "poste": "Candidature spontanée", "date": (e.get("mail_envoye_le") or "").split(" ")[0],
                           "statut": e.get("statut_suivi") or "envoye", "lien": e["lba"]["url"],
                           "contact": "La Bonne Alternance", "historique": False,
                           "contacts_autres_modes": e.get("contacts_autres_modes") or []})
            continue
        if e.get("mail_note") in NOTES_HORS_APPLICATION:
            # Faite ailleurs (D269) : plateforme, site de l'entreprise ou à la main
            lignes.append({"type": SPONTANEE, "id": str(e["_id"]),
                           "entreprise": e.get("nom_montre") or e.get("nom_commercial") or e.get("nom") or "",
                           "ancien_nom": e.get("ancien_nom") or "",   # D285
                           "poste": e.get("poste") or ("Candidature sur le site" if e["mail_note"] == NOTE_SITE
                                                       else "Candidature externe"),
                           "date": (e.get("mail_envoye_le") or "").split(" ")[0],
                           "statut": e.get("statut_suivi") or "envoye",
                           "lien": lien_http(e.get("lien_candidature") or "")
                                   or lien_http(site if not site or "://" in site else "https://" + site),
                           "contact": e.get("plateforme") or e["mail_note"], "historique": False,
                           "externe": True, "contacts_autres_modes": e.get("contacts_autres_modes") or []})
            continue
        lignes.append({"type": SPONTANEE, "id": str(e["_id"]),
                       "entreprise": e.get("nom_montre") or e.get("nom_commercial") or e.get("nom") or "",
                       "ancien_nom": e.get("ancien_nom") or "",   # D285
                       "poste": "Candidature spontanée", "date": (e.get("mail_envoye_le") or "").split(" ")[0],
                       "statut": e.get("statut_suivi") or "envoye",
                       "lien": lien_http(site if not site or "://" in site else "https://" + site),
                       "contact": ", ".join(e.get("mail_destinataires") or e.get("emails_trouves") or []),
                       "historique": bool(e.get("historique")),
                       "relance": {k: (e.get("relance") or {}).get(k, "") for k in ("cas", "prevue_le", "relance")},
                       "contacts_autres_modes": e.get("contacts_autres_modes") or []})
    return lignes


def lire_suivi(user_id: int, mode: str) -> list[dict]:
    """Toutes les candidatures du mode, les plus récentes d'abord (sans date à la fin)."""
    lignes = _offres(user_id, mode) + _spontanees(user_id, mode)
    lignes.sort(key=lambda l: (bool(l["date"]), l["date"]), reverse=True)
    return lignes


def modifier_statut(user_id: int, mode: str, type_: str, ident: str, statut: str) -> bool:
    """Change le statut de suivi d'une candidature dans sa table d'origine.
    False si la candidature n'est pas à l'utilisateur dans ce mode, ou si le
    statut ne vaut pas pour ce type."""
    if type_ == OFFRE:
        offre = lire_candidature(user_id, ident, mode=mode)
        if statut not in STATUTS_OFFRE or not offre or offre.get("statut") not in STATUTS_OFFRE:
            return False
        return modifier_candidature(user_id, ident, {"statut": statut}, mode=mode)
    if type_ == SPONTANEE and statut in STATUTS_SUIVI and str(ident).isdigit():
        return modifier_statut_suivi(user_id, int(ident), statut, mode)
    return False

