"""
boite/sauvegarde.py
===================
Relecture des sauvegardes .mbox du nettoyage (D234, format mboxrd aux
octets exacts) sans tout charger : chaque mail est rendu tel qu'il était
sur le serveur (échappement « >From » annulé, séparateur retiré). Sert à
reprendre les réponses de l'archive (D235, D236, D237) sans relire la
boîte.
"""

from pathlib import Path


def _desechapper(ligne: bytes) -> bytes:
    return ligne[1:] if ligne.startswith(b">") and ligne.lstrip(b">").startswith(b"From ") else ligne


def messages(chemin: Path):
    """Octets exacts de chaque mail du fichier, dans l'ordre."""
    morceaux, precedente, ouvert = [], None, False
    with open(chemin, "rb") as f:
        for ligne in f:
            if ligne.startswith(b"From "):
                if ouvert:
                    if precedente is not None:
                        morceaux.append(_desechapper(precedente)[:-1])
                    yield b"".join(morceaux)
                morceaux, precedente, ouvert = [], None, True
                continue
            if precedente is not None:
                morceaux.append(_desechapper(precedente))
            precedente = ligne
    if ouvert:
        if precedente is not None:
            morceaux.append(_desechapper(precedente)[:-1])
        yield b"".join(morceaux)


def par_message_id(chemins, voulus: set[str]) -> dict[str, bytes]:
    """{Message-ID: octets} des seuls mails voulus, lus dans les fichiers."""
    from email import message_from_bytes
    from email.policy import compat32

    from boite import mail
    trouves = {}
    for chemin in chemins:
        for octets in messages(Path(chemin)):
            fin = octets.find(b"\r\n\r\n")
            fin = fin if fin >= 0 else octets.find(b"\n\n")
            entete = message_from_bytes(octets[:fin if fin >= 0 else len(octets)], policy=compat32)
            mid = mail.message_id(entete)
            if mid in voulus and mid not in trouves:
                trouves[mid] = octets
    return trouves
