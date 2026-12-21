"""
shared/validation_emails.py
===========================
Validation des emails trouvés par le scraper (phase 7) : d'abord des
règles sans IA, l'IA seulement pour les cas douteux.

Règles dans shared/referentiels/validation_emails.txt, fichier de données
à compléter sans toucher au code (préfixes de contact, préfixes écartés,
messageries grand public), en plus de la liste d'exclusion de D47
(shared/referentiels/emails_exclus.txt) :
  - écartée d'office : adresse exclue (factice, technique), mal formée
    (« contact@acme.fr.nous » : extension inconnue), préfixe écarté (dpo@,
    presse@...), site non vérifié (spontanees/site_officiel.py : SIREN ou
    nom sur le site, D160), ou autre domaine que celui du site vérifié
    (D162) ;
  - validée d'office : même domaine que le site vérifié, préfixe de
    contact ou de recrutement (contact@, rh@, recrutement@...) ;
  - douteuse : même domaine que le site vérifié mais adresse nominative ou
    inhabituelle, ou messagerie grand public (gmail.com...) trouvée sur le
    site vérifié. L'IA (modèle d'extraction) tranche en un appel par
    entreprise, à partir du texte qui entoure chaque adresse sur la page, et
    désigne le meilleur contact (énumérations construites à partir des
    adresses trouvées, revérifiées en Python) ; sans IA, l'adresse reste
    « non validée » : jamais envoyée automatiquement (D15), à valider à la
    main ou à repasser à l'IA plus tard.

Une entreprise garde dans emails_trouves ses adresses validées et ses
adresses douteuses ; emails_douteux liste ces dernières (avec le texte qui
les entoure, contextes_emails, pour une validation ultérieure sans relire
le site). Seules les validées partent. Entreprise d'avant la phase 7
(emails_non_valides sans emails_douteux) : toutes ses adresses sont douteuses.
"""

import re
from functools import lru_cache
from pathlib import Path

from shared.adresses_fictives import CERTAINE, fictive
from shared.emails_exclus import email_exclu
from shared.liens import est_preproduction

FICHIER = Path(__file__).resolve().parent / "referentiels" / "validation_emails.txt"

VALIDE, ECARTE, DOUTEUX = "valide", "ecarte", "douteux"
SECTIONS = ("prefixes_contact", "prefixes_ecartes", "mots_ecartes", "fournisseurs_generiques", "hebergeurs",
            "extensions", "destinataire_recrutement", "destinataire_generique", "pays_etrangers",
            "extensions_etrangeres", "lieux", "mots_techniques")
# Comment une adresse a été validée (extra.validation_emails), affiché dans l'interface
REGLE, IA, MANUELLE = "regle", "ia", "manuelle"
# Adresse qui a reçu une réponse humaine (boîte, D232) : validée, préférée par le choix du destinataire
CONFIRMEE = "confirmee"
# Adresse de recrutement donnée par l'entreprise dans une réponse (D236) : validée, visée en premier
DONNEE = "donnee"
RAYON_CONTEXTE = 200   # caractères gardés de part et d'autre de l'adresse


@lru_cache(maxsize=1)
def regles() -> dict[str, frozenset]:
    """{section: valeurs} du fichier de règles."""
    valeurs = {s: set() for s in SECTIONS}
    section = None
    for ligne in FICHIER.read_text(encoding="utf-8").splitlines():
        ligne = ligne.split("#", 1)[0].strip().lower()
        if not ligne:
            continue
        if ligne.startswith("[") and ligne.endswith("]"):
            section = ligne[1:-1]
            if section not in valeurs:
                raise ValueError(f"{FICHIER.name} : section inconnue [{section}]")
            continue
        if section is None:
            raise ValueError(f"{FICHIER.name} : valeur hors section : {ligne}")
        valeurs[section].add(ligne)
    return {s: frozenset(v) for s, v in valeurs.items()}


def _a_le_prefixe(local: str, prefixes) -> bool:
    """local vaut un préfixe, ou commence par un préfixe suivi de . - _ ou d'un chiffre."""
    return any(local == p or (local.startswith(p) and (local[len(p)] in ".-_" or local[len(p)].isdigit()))
               for p in prefixes)


def _mots(local: str) -> list[str]:
    return [m for m in re.split(r"[._+\-\d]+", local) if m]


def contient_mot(local: str, mots, debut: int = 5, partout: int | None = None) -> bool:
    """local contient un des mots : mot entier, partie entière sans
    séparateurs, début de celle-ci (mot d'au moins `debut` lettres), ou
    n'importe où dedans (au moins `partout` lettres)."""
    colle = re.sub(r"[._+\-\d]+", "", local)
    return (any(m in mots for m in _mots(local)) or colle in mots
            or any(len(m) >= debut and colle.startswith(m) for m in mots)
            or (partout is not None and any(len(m) >= partout and m in colle for m in mots)))


def mot_ecarte(email: str) -> bool:
    """Partie avant @ qui contient un mot de [mots_ecartes] (D227, D228) : mot
    entier, partie entière sans séparateurs, début de celle-ci (5 lettres et
    plus) ou n'importe où (6 lettres et plus : « equipecommunication »)."""
    local = (email or "").strip().lower().rpartition("@")[0]
    return contient_mot(local, regles()["mots_ecartes"], debut=5, partout=6)


RAISON_NOMINATIVE = "adresse de forme prénom.nom : à valider à la main"
# Adresses d'exemple (D291, shared/adresses_fictives.py)
RAISON_FICTIVE = "adresse d'exemple (john.doe, votre.nom...)"
RAISON_FICTIVE_DOUTE = "ressemble à une adresse d'exemple : à valider à la main"

# Même nom que le site vérifié, autre extension (D276 : advens.com et
# jobs@advens.fr) : l'adresse a été lue sur le site vérifié ; gardée si son
# domaine reçoit du courrier (contrôle DNS de D252), avec les règles du site
# pour une extension de EXTENSIONS_MEME_NOM, à valider sinon (wifirst.es)
RAISON_MEME_NOM = "même nom que le site vérifié, autre extension"
EXTENSIONS_MEME_NOM = frozenset({"fr", "com", "eu"})
_SECONDS_NIVEAUX = frozenset({"com", "co", "org", "net", "gouv", "asso"})


def nom_principal(domaine: str) -> str:
    """Nom du domaine sans extension, sous-domaine ni tiret :
    « serige.setec.fr » -> « setec », « banque-chabrieres.fr » ->
    « banquechabrieres », « acme.co.uk » -> « acme »."""
    parties = domaine_parent_complet(domaine).split(".")
    return parties[0].replace("-", "") if len(parties) >= 2 else ""


def domaine_parent_complet(domaine: str) -> str:
    """Comme domaine_parent, avec les extensions à deux niveaux (acme.co.uk)."""
    parties = sans_port(domaine).strip(".").removeprefix("www.").split(".")
    if len(parties) >= 3 and len(parties[-1]) == 2 and parties[-2] in _SECONDS_NIVEAUX:
        return ".".join(parties[-3:])
    return ".".join(parties[-2:])


def meme_nom(domaine: str, domaine_site: str) -> bool:
    """Même nom principal (3 caractères au moins), extensions différentes."""
    a, b = nom_principal(domaine), nom_principal(domaine_site)
    return len(a) >= 3 and a == b and domaine_parent_complet(domaine) != domaine_parent_complet(domaine_site)


def _dns(adresse: str) -> str:
    from shared import verif_mx
    return verif_mx.verifier_adresse(adresse)["etat"]


def trancher_meme_nom(email: str, domaine_site: str, dns=None) -> tuple[str, str]:
    """(décision, raison) d'une adresse au même nom que le site vérifié :
    écartée si son domaine ne reçoit pas de courrier, à valider si le DNS
    ne répond pas ou si l'extension est étrangère, sinon les règles du
    domaine du site (contact : validée ; nominative : à valider)."""
    from shared import verif_mx
    etat = (dns or _dns)(email)
    if etat == verif_mx.INVALIDE:
        return ECARTE, f"{RAISON_MEME_NOM}, domaine qui ne reçoit pas de courrier (DNS)"
    if etat != verif_mx.VALIDE:
        return DOUTEUX, f"{RAISON_MEME_NOM}, DNS sans réponse"
    local, _, domaine = email.rpartition("@")
    if domaine.rsplit(".", 1)[-1] not in EXTENSIONS_MEME_NOM:
        return DOUTEUX, f"{RAISON_MEME_NOM} (extension étrangère)"
    decision, raison = classer(f"{local}@{domaine_parent_complet(domaine_site)}", domaine_site, True)
    return decision, (f"{RAISON_MEME_NOM}, {raison}" if decision != DOUTEUX or raison != RAISON_NOMINATIVE
                      else RAISON_NOMINATIVE)


def nominative(email: str) -> bool:
    """Forme prénom.nom (D227) : deux ou trois mots de lettres séparés par
    . - ou _ (« samuel.radat », « jean-marc.dupont », « s.radat »), aucun
    n'étant un préfixe de contact ou de recrutement (« rh.paris » non)."""
    local = (email or "").strip().lower().rpartition("@")[0]
    if not re.fullmatch(r"[a-z]+(?:[._-][a-z]+){1,2}", local):
        return False
    mots = _mots(local)
    return len(mots[-1]) >= 2 and not any(m in regles()["prefixes_contact"] for m in mots)


def sans_port(domaine: str) -> str:
    """« suravenir.fr:443 » -> « suravenir.fr » (domaine enregistré avec son
    port avant D276)."""
    return re.sub(r":\d*$", "", (domaine or "").strip().lower())


def domaine_parent(domaine: str) -> str:
    """« www.acme.fr », « rh.acme.fr » -> « acme.fr » (deux derniers niveaux)."""
    parties = sans_port(domaine).strip(".").removeprefix("www.").split(".")
    return ".".join(parties[-2:]) if len(parties) >= 2 else ".".join(parties)


def _dans(domaine: str, domaines) -> bool:
    """domaine est l'un de `domaines` ou l'un de leurs sous-domaines."""
    parties = (domaine or "").lower().strip(".").split(".")
    return any(".".join(parties[i:]) in domaines for i in range(len(parties) - 1))


def generique(domaine: str) -> bool:
    """Fournisseur grand public (gmail.com, orange.fr, wix.com...)."""
    return _dans(domaine, regles()["fournisseurs_generiques"])


_LOCAL = re.compile(r"^[a-z0-9](?:[a-z0-9._%+'-]*[a-z0-9_])?$")
_ETIQUETTE = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")


def mal_formee(email: str) -> bool:
    """Adresse impossible : partie locale ou domaine mal écrits, extension
    ni à deux lettres (pays) ni dans la section [extensions]
    (« info@companyfrance.fr.nous », texte collé à l'adresse, D162)."""
    local, _, domaine = (email or "").strip().lower().rpartition("@")
    etiquettes = domaine.split(".")
    if not _LOCAL.match(local) or ".." in local or len(etiquettes) < 2:
        return True
    if not all(_ETIQUETTE.match(e) for e in etiquettes):
        return True
    extension = etiquettes[-1]
    return not (extension.isalpha() and (len(extension) == 2 or extension in regles()["extensions"]))


def site_fiable(domaine_site: str | None, nom: str) -> bool:
    """Ancienne règle (avant D160) : le domaine du site correspond-il au nom
    de l'entreprise ? Gardée pour comparer dans scripts/banc_ia ; la
    validation se fonde maintenant sur le site vérifié."""
    if not domaine_site:
        return False
    domaine = domaine_site.lower().removeprefix("www.")
    if _dans(domaine, regles()["hebergeurs"]) or generique(domaine):
        return False
    from spontanees.recherche_emails import analyser_nom, domaine_correspond, est_annuaire
    return not est_annuaire(domaine) and domaine_correspond(domaine, analyser_nom(nom or ""))[0]


def classer(email: str, domaine_site: str | None, verifie: bool = False) -> tuple[str, str]:
    """(VALIDE, ECARTE ou DOUTEUX ; raison lisible) d'après les règles seules.
    verifie : domaine_site est le site vérifié de l'entreprise
    (spontanees/site_officiel.py) ; sans site vérifié, rien n'est gardé."""
    email = (email or "").strip().lower()
    local, _, domaine = email.rpartition("@")
    r = regles()
    if not local or not domaine or email_exclu(email):
        return ECARTE, "liste d'exclusion"
    if (sorte := fictive(email)) == CERTAINE:       # même sur le domaine du site (D291)
        return ECARTE, RAISON_FICTIVE
    if mal_formee(email):
        return ECARTE, "adresse mal formée"
    if est_preproduction(domaine):
        return ECARTE, "domaine de préproduction ou de test"
    if _a_le_prefixe(local, r["prefixes_ecartes"]) or mot_ecarte(email):
        return ECARTE, "adresse qui ne sert pas à candidater"
    if not domaine_site or not verifie:
        return ECARTE, "site de l'entreprise non vérifié"
    if sorte:
        return DOUTEUX, RAISON_FICTIVE_DOUTE
    if generique(domaine):
        return DOUTEUX, "messagerie grand public trouvée sur le site vérifié"
    if not meme_domaine(domaine, domaine_site):
        if meme_nom(domaine, domaine_site):
            return DOUTEUX, RAISON_MEME_NOM      # tranchée par le DNS dans trier() (D276)
        return ECARTE, "autre domaine que le site vérifié"
    if _a_le_prefixe(local, r["prefixes_contact"]):
        return VALIDE, "domaine du site vérifié, adresse de contact"
    if nominative(email):
        return DOUTEUX, RAISON_NOMINATIVE
    return DOUTEUX, "domaine du site vérifié, adresse nominative ou inhabituelle"


# ─── Domaine du site (D290) ───────────────────────────────────────────────────
# L'IA ne juge que les adresses du domaine même du site vérifié : un webmail
# ou une adresse d'un autre domaine (lue sur une page que l'entreprise ne
# maîtrise pas toujours, ou dictée à l'IA par cette page) reste à valider à
# la main. Le même nom sous une autre extension (D276) est tranché en Python.
def meme_domaine(domaine: str, domaine_site: str | None) -> bool:
    """domaine est celui du site vérifié ou l'un de ses sous-domaines (acme.fr,
    rh.acme.fr ; acme.co.uk compté sur trois niveaux) ; jamais un webmail."""
    if not domaine_site or not domaine or generique(domaine):
        return False
    return domaine_parent_complet(domaine) == domaine_parent_complet(domaine_site)


def du_site(adresse: str, domaine_site: str | None) -> bool:
    """Adresse du domaine du site vérifié, ou du même nom sous une autre
    extension (D276). Un webmail n'en est jamais."""
    domaine = (adresse or "").strip().lower().rpartition("@")[2]
    if meme_domaine(domaine, domaine_site):
        return True
    return bool(domaine_site) and not generique(domaine) and meme_nom(domaine, domaine_site)


RAISON_WEBMAIL_AVANT_ENVOI = "messagerie grand public"
RAISON_HORS_DOMAINE_AVANT_ENVOI = "hors du domaine du site vérifié"
RAISON_FICTIVE_AVANT_ENVOI = "adresse d'exemple"
RAISON_FICTIVE_DOUTE_AVANT_ENVOI = "ressemble à une adresse d'exemple"


def refus_avant_envoi(adresse: str, entreprise: dict) -> str | None:
    """Dernier contrôle juste avant un envoi (D290) : raison du refus, ou
    None si l'adresse peut partir. Part sans condition une adresse validée à
    la main ; sinon, seulement une adresse du domaine du site vérifié, une
    adresse du même nom sous une autre extension validée par la règle de
    D276, ou une adresse fournie par La Bonne Alternance. Un webmail ou une
    adresse d'un autre domaine validés par l'IA, confirmés, donnés dans une
    réponse ou d'avant la phase 7 ne partent pas. Sans site vérifié (avant
    D160), aucun domaine à comparer : seul le webmail est refusé. Une
    adresse d'exemple (D291, shared/adresses_fictives.py) ne part jamais sans
    validation à la main, ni dans le doute.
    entreprise : format de lire_entreprises (validation_emails, emails_lba,
    site_verifie)."""
    adresse = (adresse or "").strip().lower()
    provenance = {a.lower(): v for a, v in (entreprise.get("validation_emails") or {}).items()}.get(adresse)
    if provenance == MANUELLE:
        return None
    sorte = fictive(adresse)
    if sorte == CERTAINE:           # adresse d'exemple, quelle que soit sa provenance (D291)
        return f"{adresse} : {RAISON_FICTIVE_AVANT_ENVOI}, non validée à la main"
    site = site_verifie(entreprise)
    domaine = adresse.rpartition("@")[2]
    if provenance != IA and adresse in {a.lower() for a in entreprise.get("emails_lba") or []}:
        return None
    if generique(domaine):
        return f"{adresse} : {RAISON_WEBMAIL_AVANT_ENVOI}, non validée à la main"
    if sorte:                       # ressemble à une adresse d'exemple : à valider à la main (D291)
        return f"{adresse} : {RAISON_FICTIVE_DOUTE_AVANT_ENVOI}, non validée à la main"
    if meme_domaine(domaine, site):
        return None
    if not site:            # aucun domaine à comparer (entreprise d'avant D160) : seul le webmail est refusé
        return None
    if meme_nom(domaine, site) and provenance == REGLE:
        return None
    return f"{adresse} : {RAISON_HORS_DOMAINE_AVANT_ENVOI}, non validée à la main"


def contexte(email: str, texte: str, rayon: int = RAYON_CONTEXTE) -> str:
    """Texte de la page autour de la première occurrence de l'adresse (vide si absente)."""
    if not texte or not email:
        return ""
    m = re.search(re.escape(email), texte, flags=re.IGNORECASE)
    if not m:
        return ""
    extrait = texte[max(0, m.start() - rayon):m.end() + rayon]
    return " ".join(extrait.split())


def messages_avis(nom: str, domaine_site: str | None, douteuses: list[str], trouvees: list[str],
                  extraits: dict) -> list[dict]:
    """Prompt court pour le modèle d'extraction (un petit modèle) : toutes les
    adresses douteuses d'une entreprise, avec le texte qui les entoure."""
    lignes = "\n".join(f"- {a} : « {extraits.get(a) or 'texte autour non disponible'} »" for a in douteuses)
    prompt = (
        "Des adresses email ont été trouvées sur le site d'une entreprise. Lesquelles peut-on utiliser pour "
        "lui envoyer une candidature spontanée ?\n\n"
        f"Entreprise : {nom or 'inconnue'}\n"
        f"Site de l'entreprise : {domaine_site or 'inconnu'}\n"
        f"Toutes les adresses trouvées : {', '.join(trouvees)}\n\n"
        f"Adresses à juger, avec le texte qui les entoure sur la page :\n{lignes}\n\n"
        "valides : les adresses à juger qui appartiennent à cette entreprise (ou à son groupe) et "
        "permettent de la joindre (contact, accueil, recrutement, dirigeant ou responsable). Laisse de côté "
        "celles d'un autre organisme (agence web, hébergeur, annuaire, client, partenaire, fournisseur), "
        "les adresses techniques ou d'exemple, et celles qui laissent un doute.\n"
        "meilleur_contact : parmi toutes les adresses trouvées, la meilleure pour candidater, ou null.\n\n"
        'Réponds uniquement avec cet objet JSON : {"valides": [<adresses>], "meilleur_contact": <adresse ou null>}'
    )
    return [{"role": "system", "content": "Tu vérifies des adresses email. Tu réponds uniquement par un objet "
                                          "JSON valide, sans texte autour."},
            {"role": "user", "content": prompt}]


def avis_ia(nom: str, domaine_site: str | None, douteuses: list[str], trouvees: list[str],
            extraits: dict | None = None, modele=None, essais: int = 2) -> tuple[list[str], str | None]:
    """Avis du modèle d'extraction sur les adresses douteuses d'une entreprise,
    en un appel : (douteuses retenues, meilleur contact parmi les adresses
    trouvées ou None). Énumérations imposées par le schéma, revérifiées en
    Python. Les erreurs de l'IA remontent (ErreurIABloquante,
    ErreurIAPassagere) : les adresses restent alors douteuses."""
    from shared.ia import appeler_structure
    from shared.schemas_ia import modele_avis_emails
    trouvees = list(dict.fromkeys([*trouvees, *douteuses]))
    avis = appeler_structure(messages_avis(nom, domaine_site, douteuses, trouvees, extraits or {}),
                             modele_avis_emails(douteuses, trouvees), usage="extraction", modele=modele,
                             essais=essais, temperature=0.1)
    # Jamais une adresse hors du domaine du site, même si elle a été soumise (D290)
    valides = [a for a in dict.fromkeys(avis.valides)
               if a in douteuses and meme_domaine(a.rpartition("@")[2], domaine_site) and not fictive(a)]
    meilleur = avis.meilleur_contact if avis.meilleur_contact in trouvees and not fictive(avis.meilleur_contact) \
        else None
    return valides, meilleur


def titre_seul(site: dict | None) -> bool:
    """Site (extra.site_verifie) vérifié par son titre seul (ni numéro, ni
    adresse Sirene, ni Wikidata), quelle que soit l'extension : souvent un
    homonyme ou une maison mère (magicdream.fr, konicaminolta.eu). Ses adresses
    restent à valider à la main, ni les règles ni l'IA n'en décident (D216)."""
    site = site or {}
    return bool(site.get("verifie", True)) and site.get("preuve") == "nom_titre"


def trier(emails, domaine_site: str | None, nom: str = "", texte: str = "", ia: bool = True,
          contextes: dict | None = None, log=None, deja_valides=(), verifie: bool = False,
          a_la_main: bool = False, dns=None) -> dict:
    """Trie des adresses : règles, puis un appel à l'IA (ia=True) pour toutes
    les douteuses de l'entreprise.
    texte : texte des pages lues (pour l'extrait autour de chaque adresse) ;
    contextes : extraits déjà connus {adresse: texte} (validation ultérieure) ;
    deja_valides : adresses déjà validées, proposées comme meilleur contact.
    Retourne {"valides", "provenance" {adresse validée: REGLE ou IA},
    "douteux", "ecartes" [(adresse, raison)], "ecartes_ia" (adresses que
    l'IA n'a pas retenues), "contextes" (des douteuses restantes),
    "meilleur_contact", "ia_bloquee" ou "erreur_ia" (message) si l'IA a
    échoué : les douteuses le restent. verifie : domaine_site est le site
    vérifié de l'entreprise (D160) ; sinon toutes les adresses sont écartées.
    a_la_main : le site ne prouve pas assez (titre_seul), aucune
    adresse n'est validée et l'IA n'est pas appelée. dns(adresse) -> état
    de shared.verif_mx (remplaçable dans les tests) : adresses au même nom
    que le site, autre extension (D276)."""
    from shared.ia import ErreurIABloquante, ErreurIAPassagere
    contextes = dict(contextes or {})
    resultat = {"valides": [], "provenance": {}, "douteux": [], "ecartes": [], "ecartes_ia": [],
                "contextes": {}, "meilleur_contact": None}
    raisons = {}
    for email in dict.fromkeys(e.strip().lower() for e in emails or [] if e and e.strip()):
        decision, raison = classer(email, domaine_site, verifie)
        if raison == RAISON_MEME_NOM:
            decision, raison = trancher_meme_nom(email, domaine_site, dns)
        if decision == ECARTE:
            resultat["ecartes"].append((email, raison))
        elif decision == VALIDE and not a_la_main:
            resultat["valides"].append(email)
            resultat["provenance"][email] = REGLE
        else:
            raisons[email] = raison
            resultat["contextes"][email] = contextes.get(email) or contexte(email, texte)
    # Nominatives : jamais jugées par l'IA, qui en gardait une et l'écartait
    # ailleurs (alain.broustail@talan.com, D227) ; webmail et autre domaine
    # non plus (D290) : à valider à la main
    douteuses = [a for a in raisons if raisons[a] not in (RAISON_NOMINATIVE, RAISON_FICTIVE_DOUTE)
                 and meme_domaine(a.rpartition("@")[2], domaine_site)]
    nominatives = [a for a in raisons if a not in douteuses]
    if ia and douteuses and not a_la_main:
        try:
            retenues, meilleur = avis_ia(nom, domaine_site, douteuses, [*deja_valides, *resultat["valides"]],
                                         resultat["contextes"])
        except ErreurIABloquante as e:
            resultat["ia_bloquee"] = str(e)
        except ErreurIAPassagere as e:
            resultat["erreur_ia"] = str(e)
        else:
            for email in douteuses:
                if email in retenues:
                    resultat["valides"].append(email)
                    resultat["provenance"][email] = IA
                    if log:
                        log(f"    IA : {email} validée ({raisons[email]})")
                else:
                    resultat["ecartes"].append((email, f"écartée par l'IA ({raisons[email]})"))
                    resultat["ecartes_ia"].append(email)
            douteuses = []
            if meilleur in [*deja_valides, *resultat["valides"]]:
                resultat["meilleur_contact"] = meilleur
    resultat["douteux"] = douteuses + nominatives
    douteuses = resultat["douteux"]
    resultat["contextes"] = {a: resultat["contextes"][a] for a in douteuses}
    return resultat


def emails_douteux(entreprise: dict) -> list[str]:
    """Adresses d'une entreprise (format de lire_entreprises) pas encore
    validées. Entreprise d'avant la phase 7 marquée non validée : toutes."""
    trouves = entreprise.get("emails_trouves") or []
    if entreprise.get("emails_douteux") is not None:
        douteux = set(entreprise["emails_douteux"])
    else:
        douteux = set(trouves) if entreprise.get("emails_non_valides") else set()
    # Adresses d'avant D216, validées par les règles ou l'IA : à valider aussi
    provenance = entreprise.get("validation_emails") or {}
    if titre_seul(entreprise.get("site_verifie")):
        douteux |= {a for a in trouves if provenance.get(a) in (REGLE, IA)}
    # Nominatives validées par l'IA avant D227 : à valider aussi, sans migration
    douteux |= {a for a in trouves if provenance.get(a) == IA and nominative(a)}
    # Régionale, étrangère ou technique (D292) : à valider si l'entreprise n'a aucune autre adresse à viser
    from shared.destinataire import permises_de, reservee
    choisie = ((entreprise.get("_extra") or entreprise).get("destinataire_choisi") or "").lower()
    permises = permises_de(entreprise) | {choisie}
    restent = [a for a in trouves if a not in douteux and not mot_ecarte(a)]
    if restent and all(reservee(a) and a.lower() not in permises for a in restent):
        douteux |= set(restent)
    return [e for e in trouves if e in douteux]


def emails_valides(entreprise: dict) -> list[str]:
    """Adresses validées (par les règles, l'IA ou à la main) : les seules
    envoyées. Une adresse à mot écarté (D227) ne part jamais, même validée
    avant la règle et encore en base."""
    douteux = set(emails_douteux(entreprise))
    return [e for e in entreprise.get("emails_trouves") or [] if e not in douteux and not mot_ecarte(e)]


def site_verifie(entreprise: dict) -> str | None:
    """Domaine du site vérifié d'une entreprise (format de lire_entreprises),
    None sinon (D160) ; un site vérifié en préproduction compte sur son
    domaine principal (D165)."""
    from shared.liens import sans_preproduction
    v = (entreprise.get("_extra") or {}).get("site_verifie") or entreprise.get("site_verifie") or {}
    d = v.get("domaine") or None
    return sans_port(sans_preproduction(d).split("://", 1)[-1]) if d else None
