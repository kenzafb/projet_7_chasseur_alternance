"""
spontanees/recuperation.py
===============================
Étape « Récupérer » des candidatures spontanées : entreprises à fort
potentiel de La Bonne Alternance (export complet, D163), puis entreprises
de l'API Sirene de l'INSEE (3.11), sans priorité de l'une sur l'autre
(décision D44).

Sirene (SPEC_SOURCES section 4, phase 5d) :
  - codes NAF du profil (shared.naf) : secteurs cœurs des domaines, toutes
    les tailles choisies ; secteurs choisis directement pour un profil
    indifférent ou un domaine sans correspondance ; secteurs transverses
    pour les unités légales de 250 salariés et plus seulement (tranche, ou
    catégorie ETI ou GE) ;
  - tailles du profil converties en tranches INSEE de l'unité légale, avec
    l'option « effectifs inconnus » (unités sans tranche, requête à part) ; « sans
    salarié » (NN, unités non employeuses) seulement si elle est cochée ;
    rien de coché : toutes les tailles sauf elle (D55) ;
  - départements du profil (rien de coché : toute l'Île-de-France) ;
  - « tous les secteurs » (case du profil, phase 6b) : toutes les
    activités sauf les exclusions, mêmes tailles que les cœurs, après les
    autres groupes ;
  - la limite se remplit dans l'ordre du plan : cœurs, secteurs choisis,
    transverses seulement pour compléter, puis tous les secteurs ;
    répartition dans les logs ;
  - établissements actifs situés dans les départements choisis, sièges ou
    non (D159), une seule entrée par entreprise (SIREN) avec l'adresse de
    l'établissement francilien (le siège s'il en est un) ; NAF, taille et
    catégorie juridique de l'unité légale ; nomenclature NAF de
    shared.config.nomenclature_naf ;
  - pagination par curseur, sans plafond de résultats ;
  - une entreprise déjà en base (même SIRET, LBA comprise) n'est pas
    dupliquée : Sirene ajoute seulement sa source.

Ce qui dépend du comportement de l'API est lu dans
spontanees/parametres_sirene.py (vérifié par scripts/verifier_sirene.py).
"""

import os
import re
import time

import requests

from database.entreprises_db import ajouter_entreprises, completer_codes_naf, noter_source
from shared import geo
from shared.config import DEPTS_IDF
from shared.criteres import normaliser_recherche
from shared.domaines import domaines_du_profil
from shared.modes import MODE_DEFAUT, get_mode
from shared.naf import (avertissement_sirene, coeurs_non_choisis, deux_codes, divisions_grands_domaines,
                        exclus_job, exclusions, secteurs_sirene)
from shared.tailles import TRANCHES_ZERO as _TRANCHES_ZERO
from shared.tailles import sans_salarie_unite_legale
from shared.tailles import (TAILLES_250_PLUS, TRANCHES_PAR_TAILLE, taille_depuis_tranche, tailles_effectives,
                            tranches_insee)
from spontanees import parametres_sirene as P
from spontanees.noms_entreprise import depuis_sirene
from shared.journal import journaliser

# Catégorie d'entreprise de chaque taille de 250 salariés et plus
CATEGORIES_PAR_TAILLE = {"250_4999": "ETI", "5000_plus": "GE"}

TRANCHES_EFFECTIF = {
    "NN": "0", "00": "0", "01": "1-2", "02": "3-5", "03": "6-9",
    "11": "10-19", "12": "20-49", "21": "50-99", "22": "100-199",
    "31": "200-249", "32": "250-499", "41": "500-999", "42": "1000-1999",
    "51": "2000-4999", "52": "5000-9999", "53": "10000+",
}



# Tranches d'unités sans salarié (D259) : non employeuse (NN), 0 salarié au
# 31 décembre (00) ; affichées « 0 » (shared/tailles.py)
TRANCHES_ZERO = _TRANCHES_ZERO


def reglages_sirene(mode) -> dict:
    """Réglages Sirene propres au mode (shared/modes.py, clé « sirene »)."""
    return dict(get_mode(mode).get("sirene") or {}) if mode else {}


def ecartee(infos: dict, reglages: dict) -> str:
    """Raison d'écarter un établissement reçu de Sirene (D259), "" sinon :
    contrôle à la réception, en plus des clauses de la requête."""
    cj = infos.get("categorie_juridique") or ""
    if any(cj.startswith(c) for c in reglages.get("categories_juridiques_exclues") or ()):
        return f"catégorie juridique {cj}"
    # Tranche de l'unité légale seulement, jamais celle de l'établissement (D276)
    if reglages.get("sans_salarie_exclu") and sans_salarie_unite_legale(infos):
        return "sans salarié"
    if reglages.get("naf_job") and ((infos.get("naf_rev2") or "") in exclus_job("NAFRev2")
                                    or (infos.get("naf_2025") or "") in exclus_job("NAF2025")):
        return f"code NAF exclu du job ({infos.get('naf_rev2') or infos.get('naf_2025')})"
    return ""


class PlanSirene(list):
    """Liste de (groupe, requête), dans l'ordre. paliers : rang de chaque
    requête ; repartir (D259) : dans un palier, chaque requête a une part
    égale de ce qui reste de la limite, puis le reste va à qui en a encore."""
    def __init__(self, recherches=(), paliers=None, repartir=False):
        super().__init__(recherches)
        self.paliers = list(paliers) if paliers is not None else [0] * len(self)
        self.repartir = repartir


def _cle() -> str:
    return os.getenv("INSEE_API_KEY", "")


# ─── Requêtes ─────────────────────────────────────────────────────────────────
def _ou(variable: str, valeurs) -> str:
    valeurs = list(valeurs)
    return f"{variable}:{valeurs[0]}" if len(valeurs) == 1 else f"{variable}:({' OR '.join(valeurs)})"


def _paquets(valeurs: list, taille: int | None) -> list[list]:
    taille = taille or len(valeurs) or 1
    return [valeurs[i:i + taille] for i in range(0, len(valeurs), taille)]


def filtre_tailles(tailles) -> str:
    """Clause de taille des secteurs cœurs : tranches des tailles cochées,
    ou toutes sauf « sans salarié » (NN) si rien n'est coché (D55)."""
    return _ou(P.VARIABLE_TRANCHE, tranches_insee(tailles))


def filtre_inconnus(tailles, inconnue: bool) -> str | None:
    """Clause des unités sans tranche (effectif inconnu), cherchées par une
    requête à part si l'option est cochée (ou si rien n'est coché). Jamais
    dans un OU avec les tranches : en Lucene, « (tranche:(11 OR 12) OR
    -tranche:*) » exclut toute unité qui a une tranche, et la requête ne
    rendait plus rien (essai réel de la phase 6a : 0 cœur)."""
    return P.ABSENTS_PAR if (inconnue or not tailles) and P.ABSENTS_PAR else None


def filtre_grandes(tailles) -> str | None:
    """Clause des secteurs transverses : 250 salariés et plus (tranche) ou
    catégorie ETI ou GE, restreint aux tailles choisies ; None si le profil
    n'en choisit aucune de 250 salariés et plus."""
    grandes = [t for t in TAILLES_250_PLUS if not tailles or t in tailles]
    if not grandes:
        return None
    return (f"({_ou(P.VARIABLE_TRANCHE, tranches_insee(grandes))} OR "
            f"{_ou(P.VARIABLE_CATEGORIE, [CATEGORIES_PAR_TAILLE[t] for t in grandes])})")


def construire_query(codes, departements, variable_naf: str, filtre: str | None = None,
                     exclus=()) -> str:
    """Requête d'un paquet de codes NAF ; codes None : toutes les activités
    (« tous les secteurs »), sauf exclus, exclusion en ET (jamais dans un OU)."""
    activite = _ou(variable_naf, codes) if codes is not None else (
        f"-{_ou(variable_naf, sorted(exclus))}" if exclus else None)
    clauses = [P.FILTRE_ETABLISSEMENT, "etatAdministratifUniteLegale:A", activite,
               _ou(P.VARIABLE_CODE_POSTAL, [f"{d}*" for d in departements])]
    return " AND ".join([c for c in clauses if c] + ([filtre] if filtre else []))


def plan_sirene(profil: dict, log=journaliser, mode=None) -> PlanSirene:
    """(groupe, requête) à faire pour un profil : groupes « cœurs »,
    « secteurs », « transverses », « tous secteurs ». Vide si rien n'est à
    chercher (raison écrite dans les logs). mode : réglages Sirene du mode
    (job, D259)."""
    rech = normaliser_recherche((profil or {}).get("recherche") or {})
    domaines, secteurs = domaines_du_profil(profil or {}), rech.get("secteurs") or []
    tous = bool(rech.get("tous_secteurs"))
    rs = reglages_sirene(mode)
    job = bool(rs.get("naf_job"))
    if avertissement := avertissement_sirene(domaines, secteurs, tous):
        if not (job and divisions_grands_domaines(domaines)):
            log(f"ℹ️  {avertissement}")
    codes = secteurs_sirene(domaines, secteurs, job=job)
    variable = P.VARIABLE_NAF.get(codes["nomenclature"])
    if not variable:
        log(f"⚠️  Sirene : variable du code {codes['nomenclature']} inconnue (scripts/verifier_sirene.py), "
            "recherche en NAF rév. 2")
        codes = secteurs_sirene(domaines, secteurs, "NAFRev2", job=job)
        variable = P.VARIABLE_NAF["NAFRev2"]
    # Tailles des candidatures spontanées, distinctes de celles des offres (D63)
    tailles = rech.get("tailles_spontanees") or []
    inconnue = rech.get("taille_inconnue_spontanees", True)
    departements = rech.get("departements") or sorted(DEPTS_IDF)
    # Ordre du plan = ordre de remplissage de la limite : cœurs d'abord,
    # secteurs choisis, transverses seulement pour compléter
    inconnus = filtre_inconnus(tailles, inconnue)
    tranches = tranches_insee(tailles)
    if rs.get("sans_salarie_exclu"):
        tranches = [t for t in tranches if t not in TRANCHES_ZERO]
    # Job (D259) : 10 à 249 salariés d'abord (palier 0), les autres tailles ensuite
    d_abord = [t for c in rs.get("tailles_d_abord") or () for t in TRANCHES_PAR_TAILLE[c] if t in tranches]
    paliers_tailles = ([(0, d_abord)] + ([(1, [t for t in tranches if t not in d_abord])]
                                         if len(d_abord) < len(tranches) else [])) if d_abord else [(0, tranches)]
    apres = 1 if d_abord else 0
    groupes = []                       # (nom, codes, filtre, palier)
    for nom in ("cœurs", "secteurs"):
        liste = codes["coeurs" if nom == "cœurs" else "secteurs"]
        groupes += [(nom, liste, _ou(P.VARIABLE_TRANCHE, t), p) for p, t in paliers_tailles if t]
        if inconnus:
            groupes.append((nom, liste, inconnus, apres))
    if codes["transverses"] and rech.get("inclure_transverses") is False:
        log("ℹ️  Sirene : grandes entreprises hors de tes secteurs (service interne) non cherchées, "
            "option du profil")
    elif codes["transverses"]:
        grandes = filtre_grandes(tailles)
        if grandes:
            groupes.append(("transverses", codes["transverses"], grandes, apres))
        else:
            log("ℹ️  Sirene : secteurs transverses non cherchés (aucune taille de 250 salariés et plus choisie)")
    # Job (D259) : une requête par département, syndicats de copropriété exclus
    par_requete = 1 if rs.get("par_departement") else P.DEPARTEMENTS_PAR_REQUETE
    cj = rs.get("categories_juridiques_exclues") or []
    sans_cj = f"-{_ou(P.VARIABLE_CATEGORIE_JURIDIQUE, [f'{c}*' for c in cj])}" if cj else None

    def avec(filtre):
        return " AND ".join(f for f in (filtre, sans_cj) if f) or None

    recherches = [(p, nom, construire_query(paquet, depts, variable, avec(filtre)))
                  for nom, liste, filtre, p in groupes if liste
                  for paquet in _paquets(liste, P.NAF_PAR_REQUETE)
                  for depts in _paquets(departements, par_requete)]
    if tous:
        # Toutes les activités sauf les exclusions, mêmes tailles que les cœurs
        exclus = exclusions(codes["nomenclature"]) | (exclus_job(codes["nomenclature"]) if job else set())
        recherches += [(apres + 1 if d_abord else 0, "tous secteurs",
                        construire_query(None, depts, variable, avec(filtre), exclus))
                       for filtre in ([_ou(P.VARIABLE_TRANCHE, tranches)] if tranches else [])
                       + ([inconnus] if inconnus else [])
                       for depts in _paquets(departements, par_requete)]
    recherches.sort(key=lambda r: r[0])          # stable : ordre gardé dans un palier
    plan = PlanSirene([(nom, q) for _, nom, q in recherches], [p for p, _, _ in recherches],
                      repartir=bool(rs.get("par_departement")))
    log(f"  Sirene ({codes['nomenclature']}, variable {variable}) : "
        f"{len(codes['coeurs'])} codes cœurs, {len(codes['secteurs'])} codes de secteurs choisis, "
        f"{len(codes['transverses'])} codes transverses{', tous les secteurs' if tous else ''} ; "
        f"départements {', '.join(departements)} ; "
        f"tailles {', '.join(tailles) or 'toutes sauf sans salarié'}{' et inconnues' if tailles and inconnue else ''} ; "
        + (f"job : sans salarié et catégories juridiques {', '.join(f'{c}…' for c in cj)} exclus, "
           f"{len(divisions_grands_domaines(domaines))} divisions des grands domaines, "
           f"10 à 249 salariés d'abord, une part par département ; " if job else "")
        + f"{len(plan)} recherches")
    return plan


# ─── Pagination ───────────────────────────────────────────────────────────────
class ErreurSirene(Exception):
    def __init__(self, message, statut=None):
        super().__init__(message)
        self.statut = statut


def _essayer_repli(collecte, q: str, entreprises: dict, plafond, log) -> int:
    """Recherche de repli après un total nul (D116) : nouvelles entreprises,
    0 si elle échoue (le résultat nul de départ est gardé, sans erreur)."""
    try:
        return collecte.recuperer(q, entreprises, plafond)
    except ErreurSirene as e:
        collecte.annonce = 0
        log(f"  Sirene : repli refusé ({e}), résultat nul gardé")
        return 0


def variable_naf_de(q: str) -> str | None:
    """Variable du code NAF employée dans une requête (None : aucune)."""
    variables = list(P.VARIABLE_NAF.values()) + list(P.VARIABLE_NAF_REPLI.values())
    return next((v for v in variables if v and f"{v}:" in q), None)


def avec_repli(q: str) -> tuple[str, str] | None:
    """(requête, variable) de repli pour une requête dont la variable NAF a
    été refusée (D113), None s'il n'y en a pas."""
    for nomenclature, variable in P.VARIABLE_NAF.items():
        repli = P.VARIABLE_NAF_REPLI.get(nomenclature)
        if variable and repli and repli != variable and f"{variable}:" in q:
            return q.replace(f"{variable}:", f"{repli}:"), repli
    return None


class Collecte:
    def __init__(self, cle: str, log=journaliser, sirens_connus=frozenset(), reglages=None):
        self.cle, self.log = cle, log
        self.reglages = reglages or {}       # réglages Sirene du mode (D259)
        self.ecartees = 0                    # reçues mais écartées (copropriété, administration, sans salarié)
        self.requetes = 0
        self.erreurs = 0
        self.sirens_connus = sirens_connus   # entreprises déjà en base (D59)
        self.sirens_vus = set()
        self.annonce = None                  # total annoncé par la dernière requête
        self.siret_par_siren = {}            # une entrée par entreprise dans ce lancement (D159)
        self.fermes = 0                      # établissements fermés aujourd'hui, actifs autrefois
        self.autres_etablissements = 0       # entreprises déjà reçues par un autre établissement

    def _page(self, q: str, curseur: str) -> dict | None:
        """Corps d'une page, None si aucun résultat (404)."""
        for essai in (1, 2):
            if self.requetes:
                time.sleep(P.PAUSE_S)
            self.requetes += 1
            try:
                r = requests.get(P.URL_RECHERCHE, params={"q": q, "nombre": P.PAR_PAGE, "curseur": curseur},
                                 headers={P.ENTETE_CLE: self.cle, "Accept": "application/json"}, timeout=30)
            except requests.RequestException as e:
                raise ErreurSirene(f"Sirene injoignable ({type(e).__name__})") from None
            if r.status_code == 429 and essai == 1:
                time.sleep(P.ATTENTE_429_S)
                continue
            break
        if r.status_code == 404:
            return None
        if r.status_code in (401, 403):
            raise ErreurSirene(f"clé refusée ({r.status_code}), vérifier INSEE_API_KEY dans .env")
        if r.status_code != 200:
            raise ErreurSirene(f"Sirene {r.status_code} : {r.text[:200]}", r.status_code)
        try:
            return r.json()
        except ValueError:
            raise ErreurSirene("réponse illisible") from None

    def recuperer(self, q: str, entreprises: dict, plafond=None) -> int:
        """Toutes les pages d'une requête (curseur) ; nouvelles entreprises
        ajoutées à entreprises (SIRET -> infos). Les SIRET déjà en base sont
        notés vus par Sirene (D44), de même qu'un SIREN déjà en base (D59).
        Retourne le nombre de nouvelles."""
        curseur, nouvelles = "*", 0
        self.annonce = 0
        while True:
            corps = self._page(q, curseur)
            if corps is None:
                return nouvelles
            if curseur == "*":
                self.annonce = (corps.get("header") or {}).get("total")
            for etab in corps.get("etablissements") or []:
                if plafond is not None and len(entreprises) >= plafond:
                    return nouvelles
                infos = extraire_infos(etab)
                siret, siren = infos["siret"], infos["siren"]
                if self.reglages and ecartee(infos, self.reglages):
                    self.ecartees += 1
                elif infos["etat_etablissement"] not in ("A", None):
                    self.fermes += 1                        # trouvé par periode(), fermé aujourd'hui
                elif siret and (entreprises.get(siret) or {}).get("_deja_en_base"):
                    entreprises[siret]["_vue_par_sirene"] = True
                    entreprises[siret]["_naf"] = {k: infos[k] for k in ("naf_rev2", "naf_2025")}
                elif siren and siren in self.sirens_connus:
                    self.sirens_vus.add(siren)              # autre établissement déjà en base (D59)
                elif siren and siren in self.siret_par_siren:
                    # Même entreprise par un autre établissement francilien :
                    # une seule entrée, celle du siège s'il est en IDF (D159)
                    self.autres_etablissements += 1
                    ancien = self.siret_par_siren[siren]
                    if infos["siege"] and not entreprises[ancien].get("siege") and siret not in entreprises:
                        del entreprises[ancien]
                        entreprises[siret] = infos
                        self.siret_par_siren[siren] = siret
                elif siret and siret not in entreprises:
                    entreprises[siret] = infos
                    if siren:
                        self.siret_par_siren[siren] = siret
                    nouvelles += 1
            suivant = (corps.get("header") or {}).get("curseurSuivant")
            if not suivant or suivant == curseur or (plafond is not None and len(entreprises) >= plafond):
                return nouvelles
            curseur = suivant


# ─── Extraction des infos depuis un établissement Sirene ─────────────────────

def extraire_infos(etab):
    ul      = etab.get("uniteLegale") or {}
    adresse = etab.get("adresseEtablissement") or {}

    # Période courante = première période avec dateFin == null
    periodes = etab.get("periodesEtablissement") or {}
    periode  = next((p for p in periodes if p.get("dateFin") is None), periodes[0] if periodes else {})

    # Nom
    nom = (ul.get("denominationUniteLegale") or  "").strip()

    # Nom commercial : enseigne ou dénomination usuelle de l'établissement
    nom_commercial = (
        periode.get("enseigne1Etablissement")
        or periode.get("denominationUsuelleEtablissement")
        or None
    )

    # Adresse
    num         = adresse.get("numeroVoieEtablissement") or ""
    type_voie   = adresse.get("typeVoieEtablissement") or ""
    libelle_voie = adresse.get("libelleVoieEtablissement") or ""
    adresse_str = " ".join(filter(None, [num, type_voie, libelle_voie])).strip()

    code_postal = adresse.get("codePostalEtablissement", "") or ""
    ville       = adresse.get("libelleCommuneEtablissement", "") or ""
    departement = code_postal[:2] if len(code_postal) >= 2 else ""

    # Taille
    code_effectif = (
        ul.get("trancheEffectifsUniteLegale")
        or etab.get("trancheEffectifsEtablissement")
        or ""
    )
    taille = TRANCHES_EFFECTIF.get(code_effectif, code_effectif)
    # Tranche de l'unité légale seule (D276) : le filtre « sans salarié » ne
    # juge que sur elle ; "" si l'unité n'en a pas (effectif inconnu)
    tranche_ul = str(ul.get("trancheEffectifsUniteLegale") or "")

    # État de la période courante : « periode(etat:A) » trouve aussi un
    # établissement fermé aujourd'hui, actif autrefois (D159)
    etat = periode.get("etatAdministratifEtablissement") if periode else None

    # NAF de la période courante, et les deux nomenclatures (D112) : le code
    # de la période est en NAF rév. 2 jusqu'à la bascule, en NAF 2025 après
    # (nomenclatureActivitePrincipaleEtablissement) ; deux_codes les classe.
    code_naf = periode.get("activitePrincipaleEtablissement", "") or ""
    naf = deux_codes(code_naf, etab.get("activitePrincipaleNAF25Etablissement"),
                     ul.get("activitePrincipaleUniteLegale"), ul.get("activitePrincipaleNAF25UniteLegale"))

    # Identifiants
    siret = etab.get("siret", "")
    siren = ul.get("siren") or (siret[:9] if siret else "")

    return {
        "nom":            nom,
        "nom_commercial": nom_commercial,
        "siret":          siret,
        "siren":          siren,
        "code_naf":       code_naf,
        "naf_rev2":       naf["naf_rev2"],
        "naf_2025":       naf["naf_2025"],
        "adresse":        adresse_str,
        "ville":          ville,
        "code_postal":    code_postal,
        "departement":    departement,
        # Lieu pour la distance (D220) : centre de la commune de l'établissement
        "code_commune":   str(adresse.get("codeCommuneEtablissement") or ""),
        "geo":            geo.lieu_entreprise(adresse.get("codeCommuneEtablissement"), code_postal, departement),
        "site_web":       None,
        "taille":         taille,
        "tranche_ul":     tranche_ul,
        "categorie":      ul.get("categorieEntreprise", ""),
        "categorie_juridique": str(ul.get(P.VARIABLE_CATEGORIE_JURIDIQUE) or ""),
        # Sigle, dénominations usuelles, enseignes : noms à chercher pour le site (D167)
        "autres_noms":    depuis_sirene(ul, periode),
        "siege":          etab.get("etablissementSiege") is True,
        "etat_etablissement": etat,
        "ca":             None,   # Non disponible dans l'API Sirene
        "dirigeant":      "",     # Non disponible dans l'API Sirene
        "traite":         False,
        "emails_trouves": [],
    }


def est_administration(entreprise: dict) -> bool:
    """Personne morale de droit public (catégorie juridique 7xxx), comptée
    sans être exclue (D159)."""
    return str(entreprise.get("categorie_juridique") or "").startswith(P.PREFIXE_ADMINISTRATION)


# ─── Main ─────────────────────────────────────────────────────────────────────

def noter_anciens_noms(entreprises: dict, cle: str, pause_s: float = None) -> int:
    """Nouvelles entreprises dont le nom d'établissement diffère de la raison
    sociale : leurs anciennes raisons sociales Sirene (D285), une requête
    chacune. Sans réponse, rien n'est noté (le nom reste celui d'établissement)."""
    from spontanees.noms_entreprise import a_verifier, anciens_noms_sirene
    pause_s = P.PAUSE_UNE_A_UNE_S if pause_s is None else pause_s
    n = 0
    for e in entreprises.values():
        if e.get("_deja_en_base") or "anciens_noms" in e or not a_verifier({"nom_commercial": e.get("nom_commercial"),
                                                                            "extra": {"nom": e.get("nom")}}):
            continue
        if n:
            time.sleep(pause_s)
        n += 1
        anciens = anciens_noms_sirene(e.get("siren") or "", cle)
        if anciens is not None:
            e["anciens_noms"] = anciens
    return n


def enregistrer(user_id, entreprises: dict, sirens_vus=(), mode=MODE_DEFAUT) -> int:
    """Nouvelles entreprises du mode en base (une entreprise déjà connue
    dans un autre mode y est sélectionnée, sans doublon), et source
    « sirene » notée sur les entreprises du mode déjà connues (LBA) que
    Sirene a retrouvées, par SIRET ou par SIREN."""
    noter_source(user_id, [s for s, e in entreprises.items() if e.get("_vue_par_sirene")], "sirene",
                 sirens=sirens_vus)
    completer_codes_naf(user_id, {s: e["_naf"] for s, e in entreprises.items() if e.get("_naf")})
    return ajouter_entreprises(user_id, [e for e in entreprises.values() if not e.get("_deja_en_base")], mode)


def entreprises_lba(user_id, profil, max_entreprises=None, stop_event=None, log_fn=journaliser,
                    mode=MODE_DEFAUT) -> int:
    """Entreprises à fort potentiel de La Bonne Alternance, tirées de l'export
    complet rafraîchi chaque semaine (D163, offres/export_lba.py) et non plus
    de la recherche par cercles, plafonnée à 150 par cercle. Retourne le
    nombre de nouvelles entreprises ajoutées (au plus max_entreprises)."""
    from offres import export_lba
    from database.entreprises_db import ajouter_entreprises_lba
    log_fn("🔍 La Bonne Alternance : entreprises à fort potentiel d'embauche d'alternants (export complet, "
           f"rafraîchi au plus une fois tous les {export_lba.FRAICHEUR_JOURS} jours)")
    debut = time.monotonic()
    liste = export_lba.entreprises_pour_profil(profil, log_fn)
    if liste is None:
        log_fn("ℹ️  Entreprises à fort potentiel de LBA indisponibles pour ce lancement")
        return 0

    def jusqu_a_l_arret(entreprises):
        for e in entreprises:
            if stop_event and stop_event.is_set():
                log_fn("  ⏹️  LBA : arrêt demandé")
                return
            yield e
    b = ajouter_entreprises_lba(user_id, jusqu_a_l_arret(liste), maximum=max_entreprises, mode=mode)
    duree = time.monotonic() - debut
    log_fn(f"⏱️  La Bonne Alternance terminée en {int(duree) // 60} min {int(duree) % 60:02d} s")
    if not (b["ajoutees"] or b["deja_connues"] or b["non_ajoutees"]):
        log_fn("ℹ️  Aucune entreprise à fort potentiel trouvée sur LBA pour ce profil")
        return 0
    log_fn(f"🏢 LBA : {b['ajoutees']} nouvelles entreprises à fort potentiel"
           + (f" (dont {b['avec_email']} avec un email fourni par LBA)" if b["avec_email"] else "")
           + (f", {b['deja_connues']} déjà connues" if b["deja_connues"] else "")
           + (f" dont {b['deux_sources']} trouvées aussi par Sirene" if b["deux_sources"] else "")
           + (f", {b['non_ajoutees']} laissées pour le prochain lancement (limite)" if b["non_ajoutees"] else ""))
    return b["ajoutees"]


def _zone(q: str) -> str:
    """Clause de département d'une requête (« codePostalEtablissement:75* »)."""
    m = re.search(rf"{P.VARIABLE_CODE_POSTAL}:(\([^)]*\)|\S+)", q)
    return m.group(1) if m else ""


def _etapes(plan: PlanSirene):
    """(groupe, requête, part) dans l'ordre. Sans répartition : chaque
    requête une fois, part None. Avec (D259), pour chaque palier, département
    par département : ses requêtes partagent une part (clé, départements
    restants du palier, celui-ci compris), puis toutes sans part, pour
    compléter avec ce que les autres n'ont pas pris."""
    if not getattr(plan, "repartir", False):
        yield from ((g, q, None) for g, q in plan)
        return
    paliers = getattr(plan, "paliers", [0] * len(plan))
    for p in sorted(set(paliers)):
        par_zone: dict[str, list] = {}
        for (g, q), x in zip(plan, paliers, strict=True):
            if x == p:
                par_zone.setdefault(_zone(q), []).append((g, q))
        for k, (zone, requetes) in enumerate(par_zone.items()):
            yield from ((g, q, ((p, zone), len(par_zone) - k)) for g, q in requetes)
        if len(par_zone) > 1:
            yield from ((g, q, None) for requetes in par_zone.values() for g, q in requetes)


class _PassesLBB:
    """Passes de La Bonne Boîte d'un lancement (D264), chacune une fois, dans
    l'ordre voulu : d_abord (tailles « d'abord » du mode), grandes (250 et
    plus), reste (autres tailles du profil, effectif inconnu si accepté).
    Pages lues une seule fois ; après une erreur, plus aucune passe."""
    def __init__(self, appel, gardes, collecte_sirene):
        self.appel, self.gardes, self.collecte_sirene = appel, gardes, collecte_sirene
        self.faites, self.ajoutees, self.hs = set(), 0, False

    def passe(self, cle) -> bool:
        """Lance la passe si elle n'a pas eu lieu ; True si la limite est atteinte."""
        if self.plein():
            return True
        if cle not in self.faites and not self.hs and self.gardes.get(cle):
            self.faites.add(cle)
            self.hs, n = self.appel(*self.gardes[cle])
            self.ajoutees += n
            ent = self.appel.entreprises
            self.collecte_sirene.sirens_connus = self.collecte_sirene.sirens_connus | {
                e.get("siren") for e in ent.values() if e.get("_sources") and e.get("siren")}
        return self.plein()

    def plein(self) -> bool:
        return self.appel.plafond is not None and len(self.appel.entreprises) >= self.appel.plafond


def _passes_lbb(user_id, profil, mode, cle, sirens, entreprises, plafond, stop_event, _log, collecte):
    """None si La Bonne Boîte ne sert pas dans ce mode ou sans identifiants."""
    from shared.modes import get_mode
    if not get_mode(mode).get("la_bonne_boite"):
        return None
    if not (os.getenv("FT_CLIENT_ID") and os.getenv("FT_CLIENT_SECRET")):
        _log("ℹ️  La Bonne Boîte non interrogée : FT_CLIENT_ID ou FT_CLIENT_SECRET absent du .env")
        return None
    from spontanees import la_bonne_boite
    rech = normaliser_recherche((profil or {}).get("recherche") or {})
    domaines = domaines_du_profil(profil or {})
    hors = coeurs_non_choisis(domaines)

    def ecarter_lbb(infos):
        naf = {infos.get("naf_rev2") or "", infos.get("naf_2025") or ""}
        return "domaine non choisi (D227)" if naf & hors else ""

    # Tailles du profil, comme Sirene ; effectif inconnu seulement si accepté
    tailles = rech.get("tailles_spontanees") or []
    permises = set(tailles_effectives(tailles))
    inconnue = bool(filtre_inconnus(tailles, rech.get("taille_inconnue_spontanees", True)))
    d_abord = {c for c in reglages_sirene(mode).get("tailles_d_abord") or () if c in permises}
    grandes = {c for c in TAILLES_250_PLUS if c in permises} - d_abord

    def taille(e):
        return taille_depuis_tranche(e.get("taille") or None)

    gardes = {
        "d_abord": ("La Bonne Boîte, 10 à 249 salariés", lambda e: taille(e) in d_abord) if d_abord else None,
        "grandes": ("La Bonne Boîte, 250 salariés et plus", lambda e: taille(e) in grandes) if grandes else None,
        "reste": ("La Bonne Boîte, autres tailles", lambda e: (
            taille(e) in permises - d_abord - grandes if taille(e) else inconnue)),
    }
    if not d_abord:                    # mode sans tailles « d'abord » : une seule passe, avant Sirene
        gardes = {"d_abord": ("La Bonne Boîte", lambda e: taille(e) in permises if taille(e) else inconnue)}
    lectures = la_bonne_boite.Lectures()
    collecte_lbb = Collecte(cle, _log, sirens, reglages_sirene(mode))
    departements = rech.get("departements") or sorted(DEPTS_IDF)

    def appel(nom, garder):
        try:
            return False, la_bonne_boite.collecter(domaines, departements, collecte_lbb, entreprises, plafond,
                                                   stop_event, _log, ecarter_lbb, garder, nom, lectures)
        except (la_bonne_boite.ErreurLBB, ErreurSirene) as e:
            _log(f"  ⚠️  La Bonne Boîte non utilisée ce lancement ({nom}) : {e} ; Sirene prend la suite")
            return True, 0
    appel.entreprises, appel.plafond = entreprises, plafond
    return _PassesLBB(appel, gardes, collecte)


def main(user_id, stop_event=None, on_progress=None, max_entreprises=None, log_fn=None, mode=MODE_DEFAUT):
    """Sélectionne dans le mode au plus max_entreprises NOUVELLES entreprises
    (None : toutes), de La Bonne Alternance (modes qui l'utilisent) et de
    Sirene, sans priorité de l'une sur l'autre (D44) : LBA a droit à la
    moitié de la limite, Sirene au reste (plus ce que LBA n'a pas utilisé).
    Une entreprise déjà connue dans un autre mode compte comme nouvelle
    pour ce mode ; ses données déjà scrapées sont reprises."""
    _log = log_fn if log_fn is not None else journaliser
    from database.profil_db import lire_profil
    from shared.modes import get_mode
    profil = lire_profil(user_id, mode=mode)

    ajoutees_lba = 0
    if "lba" in get_mode(mode)["sources"]:
        part_lba = None if max_entreprises is None else (max_entreprises + 1) // 2
        ajoutees_lba = entreprises_lba(user_id, profil, part_lba, stop_event, _log, mode)
    if max_entreprises is not None:
        max_entreprises -= ajoutees_lba
        if max_entreprises <= 0:
            _log("⏹️  Limite de nouvelles entreprises atteinte : Sirene non interrogé.")
            return
    if stop_event and stop_event.is_set():
        return

    cle = _cle()
    if not cle:
        _log("❌  INSEE_API_KEY manquante dans le .env : Sirene non interrogé.")
        return
    plan = plan_sirene(profil, _log, mode)
    if not plan:
        _log("ℹ️  Sirene : rien à chercher pour ce profil.")
        return

    # SIRET déjà dans le mode (Sirene ou LBA) : pas de doublon, seulement la source
    # notée ; une entreprise connue dans un autre mode sera sélectionnée dans celui-ci
    from database.entreprises_db import lire_entreprises
    existantes = lire_entreprises(user_id, mode)
    entreprises = {(e.get("_extra") or {}).get("siret"): {"_deja_en_base": True}
                   for e in existantes if (e.get("_extra") or {}).get("siret")}
    sirens = frozenset(e.get("siren") or ((e.get("_extra") or {}).get("siret") or "")[:9] for e in existantes) - {""}
    au_depart = len(entreprises)
    plafond = au_depart + max_entreprises if max_entreprises else None
    collecte, debut = Collecte(cle, _log, sirens, reglages_sirene(mode)), time.monotonic()
    # La Bonne Boîte avant Sirene (job, D262), par tailles (D264) : 10 à 249
    # salariés avant Sirene, 250 et plus entre les deux paliers de Sirene, le
    # reste à la fin ; même relecture Sirene, mêmes filtres
    lbb = _passes_lbb(user_id, profil, mode, cle, sirens, entreprises, plafond, stop_event, _log, collecte)
    if lbb and lbb.passe("d_abord"):
        enregistrer(user_id, entreprises, (), mode)
        _log(f"⏹️  Limite de {max_entreprises} nouvelles entreprises atteinte par La Bonne Boîte "
             f"({lbb.ajoutees} enregistrées) : Sirene non interrogé.")
        return
    # Tous les groupes du plan, dans l'ordre, même ceux qui ne donnent rien
    par_groupe = dict.fromkeys((g for g, _ in plan), 0)
    repli, variables = None, set()     # variable NAF de repli (D113), variables employées
    naf_remplie = False                # la variable NAF 2025 a déjà donné des résultats (D116)
    _log(f"🔍 Sirene : {len(plan)} recherches, cœurs d'abord, transverses pour compléter"
         + (", tous les secteurs en dernier" if "tous secteurs" in par_groupe else ""))
    etapes = list(_etapes(plan))
    palier_de = dict(zip((q for _, q in plan), getattr(plan, "paliers", [0] * len(plan)), strict=True))
    part_de, limite_part = None, plafond
    for i, (groupe, q, parts) in enumerate(etapes, 1):
        if stop_event and stop_event.is_set():
            _log("⏹️  Arrêt demandé : entreprises déjà reçues enregistrées")
            break
        if lbb and palier_de.get(q, 0) > 0:
            lbb.passe("grandes")           # La Bonne Boîte, 250 salariés et plus (D264)
        if plafond is not None and len(entreprises) >= plafond:
            _log(f"⏹️  Limite de {max_entreprises} nouvelles entreprises atteinte.")
            break
        if repli:
            q = (avec_repli(q) or (q,))[0]
        # Part égale de ce qui reste pour chaque département du palier (D259),
        # fixée à sa première requête et partagée par les suivantes
        if parts and plafond is not None and parts[0] != part_de:
            part_de, limite_part = parts[0], min(plafond, len(entreprises) + -(-(plafond - len(entreprises)) // parts[1]))
        limite = limite_part if parts and plafond is not None else plafond
        try:
            try:
                n = collecte.recuperer(q, entreprises, limite)
            except ErreurSirene as e:
                # Variable NAF refusée (400) : même recherche avec la variable
                # de repli, gardée pour les suivantes (D113)
                if e.statut != 400 or repli or not (alternative := avec_repli(q)):
                    raise
                _log(f"  ⚠️  Sirene refuse {variable_naf_de(q)} ({e}) : nouvel essai avec "
                     f"{alternative[1]} et les mêmes codes")
                q = alternative[0]
                n = collecte.recuperer(q, entreprises, limite)     # refusée aussi : recherche abandonnée
                repli = alternative[1]
                _log(f"  Sirene : variable {repli} acceptée, employée pour les recherches suivantes")
            # Variable acceptée mais aucun résultat au total : peut-être vide
            # après la bascule ; même recherche avec la variable de repli,
            # sauf si elle a déjà donné des résultats dans ce lancement (D116)
            if not repli and not collecte.annonce and not naf_remplie and (alternative := avec_repli(q)):
                origine = variable_naf_de(q)
                n_repli = _essayer_repli(collecte, alternative[0], entreprises, limite, _log)
                if collecte.annonce:
                    _log(f"  ⚠️  Sirene : variable NAF25 vide, repli utilisé : 0 établissement avec {origine}, "
                         f"{collecte.annonce} avec {alternative[1]} et les mêmes codes ; "
                         f"{alternative[1]} employée pour les recherches suivantes")
                    q, repli, n = alternative[0], alternative[1], n_repli
                else:
                    _log(f"  Sirene : 0 établissement avec {origine} ni avec {alternative[1]} (repli essayé)")
            elif not repli and collecte.annonce and avec_repli(q):
                naf_remplie = True
            variables.add(variable_naf_de(q))
            par_groupe[groupe] += n
            inconnus = " (effectif inconnu)" if P.ABSENTS_PAR and P.ABSENTS_PAR in q else ""
            _log(f"  Sirene, {groupe}{inconnus} : {collecte.annonce or 0} établissements annoncés, {n} nouvelles")
        except ErreurSirene as e:
            collecte.erreurs += 1
            _log(f"  ⚠️  Sirene, recherche abandonnée ({groupe}) : {e}")
            if "clé refusée" in str(e):
                break
        if on_progress:
            on_progress(round(i / len(etapes) * 100), f"{i}/{len(etapes)} recherches · {len(entreprises) - au_depart} nouvelles")

    if lbb and not (stop_event and stop_event.is_set()):
        lbb.passe("grandes")
        lbb.passe("reste")
    if not (stop_event and stop_event.is_set()):
        noter_anciens_noms(entreprises, cle)          # D285 : ancien nom d'un SIREN
    nb_ajoutees = enregistrer(user_id, entreprises, collecte.sirens_vus, mode) - (lbb.ajoutees if lbb else 0)
    deja = sum(1 for e in entreprises.values() if e.get("_vue_par_sirene")) + len(collecte.sirens_vus)
    duree = time.monotonic() - debut
    nouvelles = [e for e in entreprises.values() if not e.get("_deja_en_base")]
    publiques = sum(1 for e in nouvelles if est_administration(e))
    hors_siege = sum(1 for e in nouvelles if not e.get("siege"))
    _log(f"🏢 Sirene : {nb_ajoutees} nouvelles entreprises ("
         + ", ".join(f"{n} {g}" for g, n in par_groupe.items()) + ")"
         + (f", dont {hors_siege} par un établissement d'IDF qui n'est pas le siège" if hors_siege else "")
         + (f", dont {publiques} administrations publiques (catégorie juridique 7…)" if publiques else "")
         + (f" ; {collecte.autres_etablissements} autres établissements des mêmes entreprises ignorés"
            if collecte.autres_etablissements else "")
         + (f" ; {collecte.fermes} établissements fermés écartés" if collecte.fermes else "")
         + (f" ; {collecte.ecartees} écartés à la réception (syndicat de copropriété, administration publique, "
            "sans salarié)"
            if collecte.ecartees else "")
         + (f", {deja} déjà en base retrouvées" if deja else "")
         + f" ; {collecte.requetes} requêtes en {int(duree) // 60} min {int(duree) % 60:02d} s"
         + (f", {collecte.erreurs} en erreur" if collecte.erreurs else "")
         + (f" ; variable NAF : {', '.join(sorted(v for v in variables if v))}" if variables - {None} else ""))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--user", type=int, required=True,
                        help="ID de l'utilisateur pour lequel récupérer les entreprises")
    parser.add_argument("--mode", default=MODE_DEFAUT, help="mode où sélectionner les entreprises")
    args = parser.parse_args()
    main(user_id=args.user, mode=args.mode)
