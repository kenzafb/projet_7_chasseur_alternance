"""
shared/tld.py
=============
Extensions de domaine réelles (D254) : liste de l'IANA figée dans le dépôt
(shared/referentiels/tlds_iana.txt, https://data.iana.org/TLD/tlds-alpha-by-domain.txt),
jamais d'appel réseau. Pour la mettre à jour : retélécharger ce fichier.

À l'extraction d'une adresse dans du texte, l'extension se colle parfois au
mot suivant (« rh@acme.frNous », « positions@akur8.com.The team ») :
couper_extension() la coupe quand une extension plus courte et valide la
précède, et rend "" si l'adresse n'a pas d'extension réelle (refusée).
"""

import re
from functools import lru_cache
from pathlib import Path

FICHIER = Path(__file__).parent / "referentiels" / "tlds_iana.txt"


@lru_cache(maxsize=1)
def tlds() -> frozenset[str]:
    lignes = FICHIER.read_text(encoding="ascii").splitlines()
    return frozenset(x.strip().lower() for x in lignes if x.strip() and not x.startswith("#"))


def tld_reel(domaine: str) -> bool:
    """L'extension (dernier label) du domaine est-elle un TLD de l'IANA ?"""
    domaine = (domaine or "").strip().strip(".").lower()
    return "." in domaine and domaine.rsplit(".", 1)[-1] in tlds()


def couper_extension(adresse: str) -> str:
    """Adresse brute, casse d'origine (« rh@acme.frNous ») → adresse en
    minuscules avec une extension réelle, ou "" si impossible :
      1. extension réelle : gardée ;
      2. le label d'avant est une extension réelle (« akur8.com.The ») : le
         dernier label, collé à un mot suivant, est retiré ;
      3. l'extension commence par une extension réelle suivie d'une
         majuscule (« acme.frNous ») : coupée avant la majuscule ;
      4. sinon : refusée (« akur8.the », « front.since »)."""
    if "@" not in (adresse or ""):
        return ""
    local, domaine = adresse.strip().rsplit("@", 1)
    labels = domaine.strip(".").split(".")
    if len(labels) < 2:
        return ""
    dernier = labels[-1]
    if dernier.lower() in tlds():
        return f"{local}@{'.'.join(labels)}".lower()
    if len(labels) >= 3 and labels[-2].lower() in tlds():
        return f"{local}@{'.'.join(labels[:-1])}".lower()
    for m in re.finditer(r"(?<=[a-z0-9])(?=[A-Z])", dernier):
        if dernier[:m.start()].lower() in tlds():
            return f"{local}@{'.'.join([*labels[:-1], dernier[:m.start()]])}".lower()
    return ""
