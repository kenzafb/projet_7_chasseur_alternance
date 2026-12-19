"""
shared/adresses_fictives.py
===========================
Adresses d'exemple (D291) : « johnedoe@gmail.com », lue sur un site, est
partie avec une vraie candidature. Écartées même sur le domaine du site
vérifié, quelle que soit leur provenance (sauf validation à la main) :

  - CERTAINE (écartée) : John Doe et ses variantes (johndoe, john.doe,
    johnedoe, jdoe, jane.doe), Jean Dupont (jean, jeanne ou marie avec
    dupont ou dupond), une partie locale faite seulement de mots de
    gabarit (votre.nom, nom.prenom, p.nom, prenom, firstname.lastname,
    your.email...), exemple, example, test, user, xxx ; un domaine
    d'exemple (example.*, exemple.*, domaine.*, votre-societe.*, extension
    .test, .example, .invalid, .localhost) ;
  - DOUTE (à valider à la main) : un mot d'exemple au milieu d'une adresse
    (« rh.test@ », « contact.exemple@ », « doe@ »), un domaine « test.* »
    autre que test.fr et test.com.

Jamais sur un nom de famille seul : « dupont@acme.fr », « claire.dupont@ »
ou « contact@test-entreprise.fr » ne sont pas des adresses d'exemple.
"""

import re

CERTAINE, DOUTE = "certaine", "doute"

# Parties locales entières (mots recollés, chiffres de fin retirés)
_LOCALES_CERTAINES = re.compile(
    r"((john|jhon|jon|johne)e?(doe|dow)|jane(doe|dow)|jdoe|(jean|jeanne|marie)(dupont|dupond)|"
    r"exemple|example|test|tests|user|username|utilisateur|x{2,}|foo|foobar|toto|"
    r"votremail|votreemail|votreadresse|youremail|yourmail|monemail|monadresse|adressemail|"
    r"votrenom|votreprenom|monnom|monprenom|yourname|yourfirstname|myname)")
# Mots de gabarit : une partie locale faite seulement de ces mots en est une
_MOTS_GABARIT = {"prenom", "nom", "name", "firstname", "lastname", "surname", "first", "last", "votre", "your",
                 "mon", "my", "p", "n", "f", "l", "email", "mail", "adresse"}
_NOMS_SEULS = {"prenom", "nom", "name", "firstname", "lastname", "surname"}
_POSSESSIFS = {"votre", "your", "mon", "my"}
# Mots d'exemple dans une adresse plus longue : doute
_MOTS_DOUTE = {"test", "tests", "testing", "exemple", "example", "demo", "sample", "dummy", "fake", "bidon",
               "toto", "doe", "foo", "xxx"}
# Domaines d'exemple : deuxième niveau (tirets retirés), toute extension
_DOMAINES_CERTAINS = {"example", "exemple", "domain", "domaine", "mondomaine", "votredomaine", "yourdomain",
                      "mydomain", "monsite", "votresite", "nomdedomaine", "monentreprise", "votreentreprise",
                      "masociete", "votresociete", "yourcompany", "votreecole"}
_EXTENSIONS_RESERVEES = {"test", "example", "invalid", "localhost", "local"}


def _mots(local: str) -> list[str]:
    local = local.split("+", 1)[0]
    return [re.sub(r"\d+$", "", m) for m in re.split(r"[._\-]+", local) if re.sub(r"\d+$", "", m)]


def _gabarit(mots: list[str]) -> bool:
    """Seulement des mots de gabarit, dont au moins un vrai mot (« p.nom »
    oui ; des initiales « f.l » ou « mail » seul, non)."""
    if len(mots) == 1:
        return mots[0] in _NOMS_SEULS
    return all(m in _MOTS_GABARIT for m in mots) and any(m in _NOMS_SEULS or m in _POSSESSIFS for m in mots)


def fictive(adresse: str) -> str:
    """CERTAINE, DOUTE ou "" pour une adresse."""
    adresse = (adresse or "").strip().lower()
    local, _, domaine = adresse.rpartition("@")
    if not local or not domaine:
        return ""
    parties = domaine.strip(".").split(".")
    if parties[-1] in _EXTENSIONS_RESERVEES:
        return CERTAINE
    niveau2 = parties[-2].replace("-", "") if len(parties) >= 2 else ""
    if niveau2 in _DOMAINES_CERTAINS or any(p in ("example", "exemple") for p in parties[:-1]):
        return CERTAINE
    mots = _mots(local)
    if not mots:
        return ""
    if _LOCALES_CERTAINES.fullmatch("".join(mots)) or _gabarit(mots):
        return CERTAINE
    if niveau2 == "test" or any(m in _MOTS_DOUTE for m in mots):
        return DOUTE
    return ""
