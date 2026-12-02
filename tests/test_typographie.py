"""Typographie française des textes produits (D222) : insécables, guillemets,
apostrophes, espaces ; adresses, liens, codes et balises intacts."""

import pytest

from shared.typographie import APOSTROPHE as A, NBSP as N, typographier

CAS = [
    # Ponctuation haute : espace ordinaire, absente ou fine remplacée par une insécable
    ("Objet : Candidature", f"Objet{N}: Candidature"),
    ("Bonjour Madame: voici!", f"Bonjour Madame{N}: voici{N}!"),
    ("Vraiment ?! Oui ; non", f"Vraiment{N}?! Oui{N}; non"),
    ("Pourquoi ?", f"Pourquoi{N}?"),
    ("Fin de ligne :\nsuite", f"Fin de ligne{N}:\nsuite"),
    ("Le 25 juin 2027 ?", f"Le 25 juin 2027{N}?"),
    # Guillemets
    ('Il a dit "bonjour" puis "merci".', f"Il a dit «{N}bonjour{N}» puis «{N}merci{N}»."),
    ("«salut»  et « bonjour »", f"«{N}salut{N}» et «{N}bonjour{N}»"),
    ('Un seul " guillemet', 'Un seul " guillemet'),
    # Apostrophe
    ("L'entreprise d'Ada aujourd'hui", f"L{A}entreprise d{A}Ada aujourd{A}hui"),
    # Espaces répétées, retours à la ligne et retrait gardés
    ("Deux  espaces   ici", "Deux espaces ici"),
    ("Ligne 1\n\n  Ligne 2  ", "Ligne 1\n\n  Ligne 2"),
]


@pytest.mark.parametrize("texte, attendu", CAS)
def test_regles(texte, attendu):
    assert typographier(texte) == attendu


@pytest.mark.parametrize("texte", [
    "Écris à prenom.nom@exemple.fr ou à j'ai@x.fr",
    "Voir https://exemple.fr/a?b=c&d=e:f et www.site.fr/x;y",
    "mailto:ada@x.fr",
    "Code `a:b` et `x ? y`",
    "Balise {portfolio} et {contact_entreprise}",
    "Rendez-vous à 14:30, ratio 3:2",
    "C++, C#, Node.js",
])
def test_passages_proteges(texte):
    resultat = typographier(texte)
    for morceau in ("prenom.nom@exemple.fr", "j'ai@x.fr", "https://exemple.fr/a?b=c&d=e:f", "www.site.fr/x;y",
                    "mailto:ada@x.fr", "`a:b`", "`x ? y`", "{portfolio}", "{contact_entreprise}", "14:30", "3:2",
                    "C++", "C#", "Node.js"):
        if morceau in texte:
            assert morceau in resultat, morceau


def test_ponctuation_apres_un_lien_corrigee_lien_intact():
    assert typographier("Mon site : https://ada.fr/p!") == f"Mon site{N}: https://ada.fr/p{N}!"
    assert typographier("(voir www.ada.fr).") == "(voir www.ada.fr)."


@pytest.mark.parametrize("texte, _", CAS)
def test_deux_fois_sans_effet(texte, _):
    une = typographier(texte)
    assert typographier(une) == une


def test_vide_ou_none():
    assert typographier("") == "" and typographier(None) is None


# ─── Dans l'application ───────────────────────────────────────────────────────
def test_lettre_assemblee_et_destinataire():
    from lettres.redaction import assembler_lettre, contact_entreprise
    profil = {"prenom": "Ada", "nom": "L", "email": "ada@x.fr", "portfolio": "https://ada.fr",
              "lettre_type": "{contact_entreprise}\nObjet : {poste}\n\n{paragraphe}\n\nPortfolio : {portfolio}"}
    offre = {"titre": "Stage", "entreprise": "Inconnue", "lieu": "Paris"}
    lettre = assembler_lettre(offre, profil, "Votre projet m'attire.")
    assert lettre.startswith(contact_entreprise(offre)) and contact_entreprise(offre).startswith(f"À l{A}attention")
    assert f"Objet{N}: Stage" in lettre and f"m{A}attire" in lettre and lettre.endswith(f"Portfolio{N}: https://ada.fr")


def test_email_objet_et_corps():
    from spontanees.envoi import objet_et_corps
    profil = {"prenom": "Ada", "nom": "L", "email": "ada@x.fr", "email_objet": "Candidature : {prenom}",
              "email_type": 'Bonjour,\nJe m\'appelle {prenom} : écrivez à ada@x.fr ou voyez "https://ada.fr".'}
    objet, corps = objet_et_corps(profil, "job")
    assert objet == f"Candidature{N}: Ada"
    assert corps == f"Bonjour,\nJe m{A}appelle Ada{N}: écrivez à ada@x.fr ou voyez «{N}https://ada.fr{N}»."


def test_sujet_du_mail_garde_l_insecable_sans_retour_a_la_ligne():
    from shared.smtp import _une_ligne
    assert _une_ligne(f"Objet\r\nBcc{N}: x@y.fr z") == f"Objet Bcc{N}: x@y.fr z"
