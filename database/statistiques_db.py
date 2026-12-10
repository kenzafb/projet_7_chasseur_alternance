"""
database/statistiques_db.py
===========================
Statistiques des candidatures spontanées par mode et au total (D239), sur
une période (jours en heure d'affichage, bornes comprises ; sans borne :
tout l'historique).

  - scrapées : entreprises du mode dont le site a été examiné (traite),
    sélectionnées dans la période ;
  - avec email : entreprises du mode sélectionnées dans la période qui ont
    au moins une adresse ;
  - contactées : candidatures envoyées dans la période (archive et
    historique compris) ;
  - bounces, réponses automatiques, réponses humaines, redirections,
    refus : entreprises contactées dans la période qui en ont reçu (une
    entreprise compte une fois par mode) ;
  - entretiens : entreprises contactées dans la période au statut
    entretien ou acceptee, ou qui ont envoyé une réponse positive ;
  - taux de réponse : réponses humaines ÷ (contactées − bounces).

Le total additionne les modes (une entreprise contactée dans deux modes y
compte deux fois : deux candidatures).
"""

from datetime import date

from database.connexion import SessionLocal
from database.dates import depuis_base, fuseau_affichage
from database.models import Entreprise, EntrepriseMode, ReponseMail
from shared.modes import MODES

CLES = ("scrapees", "avec_email", "contactees", "bounces", "automatiques", "humaines", "redirections", "refus",
        "entretiens")
LIBELLES = {"scrapees": "entreprises scrapées", "avec_email": "avec email", "contactees": "contactées",
            "bounces": "bounces", "automatiques": "réponses automatiques", "humaines": "réponses humaines",
            "redirections": "redirections", "refus": "refus", "entretiens": "entretiens"}


def _jour(instant) -> date | None:
    dt = depuis_base(instant)
    return dt.astimezone(fuseau_affichage()).date() if dt else None


def _dans(jour: date | None, debut: date | None, fin: date | None) -> bool:
    if jour is None:
        return debut is None and fin is None
    return (debut is None or jour >= debut) and (fin is None or jour <= fin)


def taux(s: dict) -> float | None:
    base = s["contactees"] - s["bounces"]
    return round(100 * s["humaines"] / base, 1) if base > 0 else None


def statistiques(user_id: int, debut: date | None = None, fin: date | None = None) -> dict:
    """{"periode": {"debut", "fin"}, "modes": {mode: {...}}, "total": {...}}."""
    db = SessionLocal()
    try:
        par_mode = {m: dict.fromkeys(CLES, 0) for m in MODES}
        contactees = {}       # (entreprise_id, mode) contactée dans la période
        jours = []
        lignes = (db.query(EntrepriseMode, Entreprise.traite, Entreprise.emails_trouves)
                    .join(Entreprise, Entreprise.id == EntrepriseMode.entreprise_id)
                    .filter(EntrepriseMode.user_id == user_id))
        for m, traite, emails in lignes:
            if m.mode not in par_mode:
                continue
            s = par_mode[m.mode]
            selection = _jour(m.selectionnee_le)
            if _dans(selection, debut, fin):
                s["scrapees"] += bool(traite)
                s["avec_email"] += bool(emails)
                if selection:
                    jours.append(selection)
            if m.mail_envoye:
                envoi = _jour(m.mail_envoye_le)
                if _dans(envoi, debut, fin):
                    s["contactees"] += 1
                    contactees[(m.entreprise_id, m.mode)] = m.statut_suivi or "envoye"
                    if envoi:
                        jours.append(envoi)
        vues = {k: set() for k in ("bounces", "automatiques", "humaines", "redirections", "refus", "entretiens")}
        reponses = db.query(ReponseMail.entreprise_id, ReponseMail.mode, ReponseMail.type, ReponseMail.categorie) \
                     .filter(ReponseMail.user_id == user_id, ReponseMail.entreprise_id.isnot(None))
        for eid, mode, type_, categorie in reponses:
            cle = (eid, mode)
            if cle not in contactees:
                continue
            if type_ == "bounce":
                vues["bounces"].add(cle)
            elif type_ == "automatique" or categorie == "accuse":   # accusé de réception (D270) : pas une réponse
                vues["automatiques"].add(cle)
            elif type_ == "humaine":
                vues["humaines"].add(cle)
                if categorie == "redirection":
                    vues["redirections"].add(cle)
                elif categorie == "refus":
                    vues["refus"].add(cle)
                elif categorie == "positive":
                    vues["entretiens"].add(cle)
        vues["entretiens"] |= {c for c, st in contactees.items() if st in ("entretien", "acceptee")}
        for k, ens in vues.items():
            for _, mode in ens:
                par_mode[mode][k] += 1
        total = {k: sum(s[k] for s in par_mode.values()) for k in CLES}
        for s in [*par_mode.values(), total]:
            s["taux_reponse"] = taux(s)
        periode = {"debut": (debut or (min(jours) if jours else None)), "fin": (fin or (max(jours) if jours else None))}
        return {"periode": {k: v.isoformat() if v else "" for k, v in periode.items()},
                "modes": par_mode, "total": total}
    finally:
        db.close()


def _ligne(nom: str, s: dict) -> str:
    t = s["taux_reponse"]
    return (f"{nom} : {s['scrapees']} scrapées, {s['avec_email']} avec email, {s['contactees']} contactées, "
            f"{s['bounces']} bounces, {s['automatiques']} réponses auto, {s['humaines']} humaines "
            f"({s['redirections']} redirections, {s['refus']} refus), {s['entretiens']} entretiens, "
            f"taux de réponse {'—' if t is None else str(t).replace('.', ',') + ' %'}")


def texte(stats: dict, modes=None) -> str:
    """Bloc du bilan de fin de campagne (journal) : la période, une ligne par mode actif, le total."""
    p = stats["periode"]
    def jj(x):
        return f"{x[8:10]}/{x[5:7]}/{x[:4]}" if x else "?"
    lignes = [f"📊 Statistiques du {jj(p['debut'])} au {jj(p['fin'])}"]
    for mode, s in stats["modes"].items():
        if (modes is None or mode in modes) and any(s[k] for k in CLES):
            lignes.append(_ligne(mode, s))
    lignes.append(_ligne("Total", stats["total"]))
    return "\n".join(lignes)
