"""
scripts/banc_ia/mesurer_anti_invention.py
=========================================
Mesure du contrôle anti-invention du paragraphe de lettre (D221), sur les
offres du jeu de référence. Rien n'est écrit en base.

1. Rédaction (IA) : pour chaque offre, premier paragraphe brut (sans
   contrôle), termes relevés par shared/anti_invention.py ; s'il en relève,
   second essai avec la consigne de l'application, et ce qu'il relève
   encore (paragraphe refusé dans l'application).

    venv/bin/python scripts/banc_ia/mesurer_anti_invention.py rediger audit_exports/banc_reference.json --par-mode 15
    venv/bin/python scripts/banc_ia/mesurer_anti_invention.py rediger ref.json --sans-env   # réglages IA par défaut, .env non lu

2. Annotation humaine : dans la sortie, pour chaque paragraphe, mettre
   "invention_reelle" à true ou false, et "termes_inventes" (liste).

3. Bilan : relevés à tort (aucune invention réelle), inventions attrapées,
   manquées, paragraphes refusés à tort après le second essai.

    venv/bin/python scripts/banc_ia/mesurer_anti_invention.py bilan audit_exports/anti_invention_<date>.json
    ... bilan <fichier> --reference audit_exports/banc_reference.json   # relevés recalculés (contrôle réglé depuis)
"""

import argparse
import os
import sys
import time
from pathlib import Path

# --sans-env : aucun .env lu (shared/config.py le charge à l'import), réglages IA par défaut
if "--sans-env" in sys.argv:
    os.environ["CHASSEUR_ENV_FILE"] = os.devnull

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from commun import activer_ia, charger_reference, lire_json, profil_de  # noqa: E402

from audit_commun import ecrire_json, maintenant  # noqa: E402


def rediger(args) -> int:
    if args.sans_env:
        os.environ["ANALYSE_IA"] = "true"      # réglages IA par défaut de shared/config.py
    else:
        activer_ia()
    from lettres.redaction import (consigne_sans_invention, construire_messages_paragraphe, lettre_par_defaut,
                                   nettoyer_paragraphe)
    from shared.anti_invention import inventions, termes_cites
    from shared.config import modele_ia
    from shared.ia import ErreurIAPassagere, appeler_structure, verifier_demarrage
    from shared.schemas_ia import ParagrapheIA

    modele = args.modele or modele_ia("lettre")
    ref = charger_reference(args.reference)
    offres, par_mode = [], {}
    for o in ref["offres"]:
        if par_mode.get(o["mode"], 0) < args.par_mode:
            par_mode[o["mode"]] = par_mode.get(o["mode"], 0) + 1
            offres.append(o)
    print(f"Modèle {modele}, {len(offres)} offres {par_mode} ; démarrage {verifier_demarrage(modele, 'lettre'):.1f} s")
    lignes = []
    for i, o in enumerate(offres, 1):
        profil = profil_de(ref, o)
        lettre_type = profil.get("lettre_type") or lettre_par_defaut(o["mode"])
        messages = construire_messages_paragraphe(o, profil, o["mode"], lettre_type)
        ligne = {"ref": o["ref"], "mode": o["mode"], "titre": o["titre"], "entreprise": o.get("entreprise")}
        try:
            debut = time.monotonic()
            r = appeler_structure(messages, ParagrapheIA, usage="lettre", modele=modele, essais=1, temperature=0.6)
            texte = nettoyer_paragraphe(r.paragraphe) or r.paragraphe
            trouvees = inventions(texte, profil, o, lettre_type)
            ligne.update({"paragraphe": texte, "termes_cites": termes_cites(texte), "releves": trouvees,
                          "secondes": round(time.monotonic() - debut, 1)})
            if trouvees:
                m2 = messages[:-1] + [{**messages[-1], "content": messages[-1]["content"]
                                       + consigne_sans_invention(trouvees)}]
                r2 = appeler_structure(m2, ParagrapheIA, usage="lettre", modele=modele, essais=1, temperature=0.6)
                texte2 = nettoyer_paragraphe(r2.paragraphe) or r2.paragraphe
                ligne.update({"second_essai": texte2, "releves_second_essai": inventions(texte2, profil, o, lettre_type)})
        except ErreurIAPassagere as e:
            ligne["erreur"] = str(e)
        ligne.update({"invention_reelle": None, "termes_inventes": None,
                      "invention_reelle_second_essai": None})
        lignes.append(ligne)
        print(f"  {i}/{len(offres)} [{o['mode']}] {o['titre'][:45]} : relevés {[t['terme'] for t in ligne.get('releves', [])]}"
              + (f", second essai {[t['terme'] for t in ligne.get('releves_second_essai', [])]}"
                 if "second_essai" in ligne else ""))
    sortie = {"le": maintenant(), "modele": modele, "consigne": "annoter invention_reelle (et "
              "invention_reelle_second_essai s'il y a un second essai), puis : mesurer_anti_invention.py bilan <fichier>",
              "lignes": lignes}
    print("->", ecrire_json(f"anti_invention_{modele.replace(':', '_')}_{time.strftime('%Y%m%d_%H%M%S')}", sortie))
    return 0


def recalculer(d: dict, reference: str | None) -> None:
    """Termes relevés recalculés avec le contrôle actuel (après un réglage de
    shared/anti_invention.py), d'après les paragraphes gardés."""
    from lettres.redaction import lettre_par_defaut
    from shared.anti_invention import inventions, termes_cites
    ref = charger_reference(reference)
    offres = {o["ref"]: o for o in ref["offres"]}
    for x in d["lignes"]:
        o = offres.get(x["ref"])
        if not o or "paragraphe" not in x:
            continue
        profil = profil_de(ref, o)
        lettre_type = profil.get("lettre_type") or lettre_par_defaut(o["mode"])
        x["termes_cites"] = termes_cites(x["paragraphe"])
        x["releves"] = inventions(x["paragraphe"], profil, o, lettre_type)
        if "second_essai" in x:
            x["releves_second_essai"] = inventions(x["second_essai"], profil, o, lettre_type)


def bilan(args) -> int:
    d = lire_json(args.fichier)
    if args.reference:
        recalculer(d, args.reference)
    lignes = [x for x in d["lignes"] if "paragraphe" in x]
    annotees = [x for x in lignes if x.get("invention_reelle") is not None]
    if not annotees:
        print("Aucun paragraphe annoté (invention_reelle à true ou false).")
        return 1
    releve = lambda x: bool(x.get("releves"))                       # noqa: E731
    b = {"paragraphes": len(lignes), "annotes": len(annotees),
         "avec_invention_reelle": sum(1 for x in annotees if x["invention_reelle"]),
         "attrapees": sum(1 for x in annotees if x["invention_reelle"] and releve(x)),
         "manquees": sum(1 for x in annotees if x["invention_reelle"] and not releve(x)),
         "releves_a_tort": sum(1 for x in annotees if not x["invention_reelle"] and releve(x)),
         "propres_non_releves": sum(1 for x in annotees if not x["invention_reelle"] and not releve(x))}
    seconds = [x for x in annotees if "second_essai" in x]
    b["seconds_essais"] = len(seconds)
    b["refuses_apres_second_essai"] = sum(1 for x in seconds if x.get("releves_second_essai"))
    b["refuses_a_tort"] = sum(1 for x in seconds if x.get("releves_second_essai")
                              and x.get("invention_reelle_second_essai") is False)
    b["inventions_passees_au_second_essai"] = sum(1 for x in seconds if not x.get("releves_second_essai")
                                                  and x.get("invention_reelle_second_essai") is True)
    for k, v in b.items():
        print(f"  {k} : {v}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sous = ap.add_subparsers(dest="commande", required=True)
    r = sous.add_parser("rediger")
    r.add_argument("reference")
    r.add_argument("--modele")
    r.add_argument("--par-mode", type=int, default=10, help="offres au plus par mode (défaut 10)")
    r.add_argument("--sans-env", action="store_true", help="réglages IA par défaut, sans lire le .env")
    b = sous.add_parser("bilan")
    b.add_argument("fichier")
    b.add_argument("--reference", help="jeu de référence : termes relevés recalculés avec le contrôle actuel")
    args = ap.parse_args(argv)
    return rediger(args) if args.commande == "rediger" else bilan(args)


if __name__ == "__main__":
    raise SystemExit(main())
