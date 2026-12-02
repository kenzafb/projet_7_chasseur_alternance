"""boite/tri.phrase_presente : comparaison tolérante (D229, suite)."""
from boite.tri import phrase_presente, plus_longue_suite

MAIL = ("Bonjour,\n\nNous vous remercions pour l’intérêt porté à notre société.\nMalheureusement, nous ne "
        "disposons pas de poste correspondant à votre profil pour le moment.\n\nCordialement,\nL&#39;équipe RH")


def test_exacte():
    assert phrase_presente("Malheureusement, nous ne disposons pas de poste", MAIL)


def test_retours_a_la_ligne_apostrophes_accents_casse():
    assert phrase_presente("NOUS VOUS REMERCIONS POUR L'INTERET PORTE A NOTRE SOCIETE. Malheureusement", MAIL)


def test_entites_html_et_guillemets():
    assert phrase_presente("« L'équipe RH »", MAIL)
    assert phrase_presente("l’equipe rh", "Cordialement, L&rsquo;&eacute;quipe RH")


def test_quatre_vingts_pour_cent_des_mots_a_la_suite():
    # 10 mots, 8 à la suite dans le mail : accepté
    assert phrase_presente("nous ne disposons pas de poste correspondant à votre CV hélas", MAIL)
    # 10 mots, 7 à la suite seulement : refusé
    assert not phrase_presente("nous ne disposons pas de poste correspondant pour votre CV hélas", MAIL)


def test_mots_epars_refuses():
    assert not phrase_presente("nous proposons un entretien pour votre profil la semaine prochaine", MAIL)


def test_phrase_trop_courte_ou_vide():
    assert not phrase_presente("Bonjour", MAIL)
    assert not phrase_presente("", MAIL)


def test_plus_longue_suite():
    assert plus_longue_suite(["a", "b", "c"], ["x", "a", "b", "y", "a", "b", "c"]) == 3
    assert plus_longue_suite(["a", "c"], ["a", "b", "c"]) == 1
