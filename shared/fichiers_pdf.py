"""
shared/fichiers_pdf.py
======================
Contenu réel d'un PDF téléversé (securite, AUDIT S3) : l'extension .pdf ne
suffit plus. Trois contrôles, du moins cher au plus sûr :

1. le fichier commence par « %PDF- » (rien devant : ni autre format, ni
   octets ajoutés, même si les lecteurs en tolèrent) ;
2. la marque de fin « %%EOF » dans les 2048 derniers octets ;
3. pdfinfo (poppler-utils, dans l'image et requis pour l'import de CV)
   doit pouvoir lire le document : un fichier quelconque déguisé, abîmé
   ou protégé par un mot de passe est refusé. Sans pdfinfo, 1 et 2 seuls.
"""

import shutil
import subprocess

DELAI_PDFINFO_S = 15
MESSAGE = "Ce fichier n'est pas un PDF lisible : exporte-le de nouveau en PDF."


def erreur_pdf(contenu: bytes) -> str | None:
    """Message d'erreur, ou None si le contenu est un vrai PDF."""
    if not contenu.startswith(b"%PDF-") or b"%%EOF" not in contenu[-2048:]:
        return MESSAGE
    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo is None:
        return None
    try:
        r = subprocess.run([pdfinfo, "-"], input=contenu, capture_output=True, timeout=DELAI_PDFINFO_S)
    except subprocess.TimeoutExpired:
        return MESSAGE
    return None if r.returncode == 0 else MESSAGE
