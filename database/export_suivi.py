"""
database/export_suivi.py
========================
Export du suivi des candidatures et des réponses (D253), en CSV ou XLSX,
pour un mode ou tous : une ligne par candidature (offre postulée ou
candidature spontanée envoyée), lue par database.suivi_db comme le tableau.

Colonnes : mode, type, entreprise, poste, adresse visée, date d'envoi,
statut, dernière réponse (date) et sa catégorie, action à faire, relance.
Jamais le texte d'un mail ni un brouillon.

CSV : UTF-8 avec BOM, séparateur « ; » (Excel et LibreOffice en français).
Une cellule qui commence par = + - @ (ou tabulation, retour) est précédée
d'une apostrophe : jamais lue comme une formule (injection CSV).
XLSX : écrit sans bibliothèque (Office Open XML minimal, chaînes en ligne :
jamais de formule), ligne d'en-tête en gras et figée, filtre automatique.
"""

import csv
import io
import zipfile
from datetime import datetime
from xml.sax.saxutils import escape

from database.connexion import SessionLocal
from database.dates import depuis_base, fuseau_affichage
from database.suivi_db import OFFRE, lire_suivi

COLONNES = ("Mode", "Type", "Entreprise", "Poste", "Adresse visée", "Date d'envoi", "Statut", "Dernière réponse",
            "Catégorie de la réponse", "Action à faire", "Relance")
LARGEURS = (11, 11, 30, 30, 32, 13, 16, 17, 26, 50, 24)
STATUTS = {"envoye": "Envoyée", "a_relancer": "À relancer", "relancee": "Relancée", "a_repondre": "À répondre",
           "entretien": "Entretien", "reponse": "Réponse, en attente de la suite", "acceptee": "Acceptée",
           "refus": "Refusée", "bounce": "Adresse invalide"}
TYPES = {"offre": "Offre", "spontanee": "Entreprise"}
MODES = ("alternance", "stage", "job")


def _local(instant, format_="%Y-%m-%d %H:%M") -> str:
    return depuis_base(instant).astimezone(fuseau_affichage()).strftime(format_) if instant else ""


def _reponses_et_relances(user_id: int, modes) -> tuple[dict, dict]:
    """{(entreprise_id, mode): [réponses, les plus récentes d'abord]}, {(entreprise_id, mode): relance}."""
    from database.models import Relance, ReponseMail
    db = SessionLocal()
    try:
        reponses = {}
        for r in (db.query(ReponseMail).filter(ReponseMail.user_id == user_id, ReponseMail.mode.in_(modes),
                                               ReponseMail.entreprise_id.isnot(None))
                    .order_by(ReponseMail.recu_le.desc())):
            db.expunge(r)
            reponses.setdefault((r.entreprise_id, r.mode), []).append(r)
        relances = {}
        for x in db.query(Relance).filter(Relance.user_id == user_id, Relance.mode.in_(modes)):
            db.expunge(x)
            relances[(x.entreprise_id, x.mode)] = x
        return reponses, relances
    finally:
        db.close()


def _categorie(r) -> str:
    from boite.mail import LIBELLES_RAISON
    from boite.notifications import categorie_et_actions
    if r.type == "bounce":
        return "bounce : " + LIBELLES_RAISON.get(r.raison_bounce, r.raison_bounce or "raison inconnue")
    categorie = categorie_et_actions(r)[0]
    return categorie + (" (déjà répondu)" if r.etat == "repondue" else "")


def _actions(reponses, relance, statut) -> str:
    """Actions à faire : celles des réponses qui demandent quelque chose de
    moi (comme le message Telegram, D242), puis la relance."""
    from boite.notifications import categorie_et_actions, demande_action
    quoi = []
    for r in reponses:
        if demande_action(r):
            quoi += [x for x in categorie_et_actions(r)[1] if x not in quoi]
    if relance is not None and relance.etat == "proposee":
        quoi.append("relance proposée, à valider dans Candidatures (« À traiter »)")
    elif statut == "a_relancer" and relance is None:
        quoi.append("à relancer")
    return " ; ".join(quoi)


def _relance(relance) -> str:
    if relance is None:
        return ""
    if relance.etat == "envoyee":
        return f"envoyée le {_local(relance.envoyee_le, '%Y-%m-%d')}"
    return {"proposee": f"proposée le {_local(relance.propose_le, '%Y-%m-%d')}", "ignoree": "écartée"}.get(
        relance.etat, relance.etat)


def lignes(user_id: int, modes) -> list[list[str]]:
    """Lignes de l'export (sans l'en-tête), mode par mode, les plus récentes d'abord."""
    modes = [m for m in MODES if m in modes]
    reponses, relances = _reponses_et_relances(user_id, modes)
    out = []
    for mode in modes:
        for c in lire_suivi(user_id, mode):
            cle = (int(c["id"]), mode) if c["type"] != OFFRE and str(c["id"]).isdigit() else None
            les_reponses = reponses.get(cle, []) if cle else []
            relance = relances.get(cle) if cle else None
            derniere = les_reponses[0] if les_reponses else None
            statut = STATUTS.get(c["statut"], c["statut"])
            if c["type"] == OFFRE and c["statut"] == "envoye":
                statut = "Postulée"
            out.append([mode, TYPES.get(c["type"], c["type"]), c["entreprise"], c["poste"], c["contact"], c["date"],
                        statut, _local(derniere.recu_le) if derniere else "",
                        _categorie(derniere) if derniere else "", _actions(les_reponses, relance, c["statut"]),
                        _relance(relance)])
    return out


# ─── CSV ──────────────────────────────────────────────────────────────────────
def _sans_formule(valeur: str) -> str:
    valeur = str(valeur or "")
    return "'" + valeur if valeur[:1] in ("=", "+", "-", "@", "\t", "\r") else valeur


def en_csv(lignes_: list[list[str]]) -> bytes:
    tampon = io.StringIO()
    ecrivain = csv.writer(tampon, delimiter=";", lineterminator="\r\n")
    ecrivain.writerow(COLONNES)
    for ligne in lignes_:
        ecrivain.writerow([_sans_formule(v) for v in ligne])
    return ("﻿" + tampon.getvalue()).encode("utf-8")


# ─── XLSX ─────────────────────────────────────────────────────────────────────
def _colonne(i: int) -> str:
    nom = ""
    i += 1
    while i:
        i, reste = divmod(i - 1, 26)
        nom = chr(65 + reste) + nom
    return nom


def _texte_xml(valeur) -> str:
    """Texte sûr pour XML 1.0 : caractères de contrôle interdits retirés."""
    texte = "".join(c for c in str(valeur or "") if c in "\t\n\r" or ord(c) >= 0x20)
    return escape(texte)


def _cellule(ref: str, valeur, style: int = 0) -> str:
    s = f' s="{style}"' if style else ""
    return f'<c r="{ref}" t="inlineStr"{s}><is><t xml:space="preserve">{_texte_xml(valeur)}</t></is></c>'


def en_xlsx(lignes_: list[list[str]], titre: str = "Suivi") -> bytes:
    toutes = [list(COLONNES), *lignes_]
    fin = f"{_colonne(len(COLONNES) - 1)}{len(toutes)}"
    rangs = []
    for n, ligne in enumerate(toutes, 1):
        cellules = "".join(_cellule(f"{_colonne(i)}{n}", v, 1 if n == 1 else 0) for i, v in enumerate(ligne))
        rangs.append(f'<row r="{n}">{cellules}</row>')
    largeurs = "".join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i, w in enumerate(LARGEURS, 1))
    feuille = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
               '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
               '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
               'state="frozen"/></sheetView></sheetViews>'
               f'<cols>{largeurs}</cols><sheetData>{"".join(rangs)}</sheetData>'
               f'<autoFilter ref="A1:{fin}"/></worksheet>')
    fichiers = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '</Types>'),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/></Relationships>'),
        "xl/workbook.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<sheets><sheet name="{_texte_xml(titre[:31])}" sheetId="1" r:id="rId1"/></sheets>'
            f'<definedNames><definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">'
            f"'{_texte_xml(titre[:31])}'!$A$1:${_colonne(len(COLONNES) - 1)}${len(toutes)}</definedName></definedNames>"
            '</workbook>'),
        "xl/_rels/workbook.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            'Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/></Relationships>'),
        "xl/styles.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
            '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="2"><fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
            '</styleSheet>'),
        "xl/worksheets/sheet1.xml": feuille,
    }
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        for nom, contenu in fichiers.items():
            info = zipfile.ZipInfo(nom, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, contenu.encode("utf-8"))
    return tampon.getvalue()


def nom_de_fichier(portee: str, format_: str, maintenant: datetime | None = None) -> str:
    quand = (maintenant or datetime.now()).strftime("%Y-%m-%d")
    return f"chasseur_suivi_{portee}_{quand}.{format_}"
