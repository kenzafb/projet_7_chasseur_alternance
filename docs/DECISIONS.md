# Décisions prises hors du code

Ce fichier garde la trace des choix tranchés par l'humain (produit, données, risques acceptés) qui ne se lisent pas dans le code ou que le code seul ne justifie pas. Il complète les rapports de phase : un rapport propose, ce fichier enregistre ce qui a été décidé.

**Règle.** Au début de chaque phase, lire ce fichier et ne rien changer au comportement lié à une décision sans nouvelle décision. À la fin de chaque phase, y ajouter les décisions prises pendant la phase (et seulement celles validées : les propositions restent dans la section « Points à valider » du rapport jusqu'à ce qu'elles soient tranchées). Une décision remplacée n'est pas effacée : elle est marquée « remplacée par » avec un renvoi.

Format : identifiant, date, phase, décision, raison, conséquence dans le code, quand la reconsidérer.

## Phase 3 (compte d'envoi par utilisateur), décisions du 8 octobre 2026

### D1. Historique des adresses déjà contactées non importé
- **Décision.** Les 1085 adresses de `data/emails_deja_envoyes.json` (ancien dédoublonnage global, antérieur au multi-utilisateur) ne sont pas importées dans `emails_contactes`.
- **Raison.** Le fichier n'est rattaché à aucun utilisateur ni à aucun mode ; l'importer pour le user 1 en mode alternance serait une supposition.
- **Conséquence.** Le user 1 peut réécrire à une entreprise déjà contactée avant la refonte. Le fichier reste dans `data/`, ni lu ni écrit. Si l'import est décidé : `ajouter_emails_contactes(1, "alternance", adresses)`.
- **À reconsidérer** au moment du mode stage.
- **Remplacée** par D66 (phase 6a) : import par un script lancé par l'humain, groupe a par défaut.

### D2. Statut « contactée » porté par l'entreprise : dédoublonnage par mode incomplet, accepté
- **Décision.** `entreprises.mail_envoye` reste une propriété de l'entreprise, tous modes confondus. Le dédoublonnage par mode (`emails_contactes` unique sur utilisateur, mode, adresse) n'agit donc que sur les adresses partagées : une entreprise contactée en alternance n'est jamais reproposée en job.
- **Raison.** Rendre les entreprises vraiment par mode touche le fetch, le scraper, les statistiques, le suivi et l'envoyeur : chantier à part.
- **Conséquence.** Comportement inchangé en phase 4.
- **À refondre** pendant le mode stage : statut d'envoi par entreprise et par mode.
- **Remplacée** par D65 (phase 6a).

### D3. Plafond quotidien de 50 mails par utilisateur conservé
- **Décision.** `PLAFOND_ENVOIS_JOUR` vaut 50 par défaut (réglable dans `.env`), par utilisateur et par jour calendaire de Paris, tous lancements et mails de test confondus.
- **Raison.** Protéger la réputation du compte d'envoi de chacun.
- **Conséquence.** Un cron quotidien de 50 passe ; deux lancements le même jour s'arrêtent au cinquantième mail. Les mails du mode test de la phase 4 comptent aussi (ce sont de vrais mails).

### D4. Arrêt du pipeline d'envoi aussi sur serveur injoignable : validé
- **Décision.** Le pipeline d'envoi s'arrête sur identifiants refusés, mais aussi sur serveur injoignable, échec TLS ou expéditeur refusé ; seul un destinataire ou un message refusé fait passer à l'entreprise suivante.
- **Raison.** Insister sur les entreprises suivantes ne servirait à rien et pourrait faire bloquer le compte.
- **Conséquence.** Comportement inchangé en phase 4.

## Phase 4 (préparation du test réel), décisions du 8 octobre 2026

### D5. Le mode test envoie à l'adresse d'expédition : validé
- **Décision.** En mode test, chaque candidature spontanée part vers l'adresse d'expédition du compte d'envoi, le vrai destinataire dans l'objet, et non vers l'adresse de connexion.
- **Raison.** C'est une boîte dont l'utilisateur détient forcément le mot de passe ; l'adresse de connexion n'est pas vérifiée à l'inscription.

### D6. Valeurs de limite hors bornes ramenées, valeur appliquée affichée
- **Décision.** Une limite de lancement hors bornes est ramenée dans les bornes (pas de refus en 400), mais la valeur réellement appliquée est montrée à l'utilisateur : dans la confirmation de lancement de l'interface et dans les logs du pipeline (« demandé : X, ramené à Y »).
- **Conséquence.** Le front n'arrondit plus lui-même : il envoie la valeur saisie et affiche celle que renvoie le serveur.

### D7. Mode test activé à la création d'un compte d'envoi
- **Décision.** Un compte d'envoi créé est en mode test ; l'utilisateur le décoche pour envoyer pour de vrai. Les comptes existant avant la migration 0006 ne changent pas (mode test coupé).
- **Raison.** Aucun mail ne doit partir vers une entreprise avant un choix explicite.
- **Conséquence.** Réenregistrer ou modifier un compte existant ne touche pas au mode test.

### D8. Les mails du mode test comptent dans le plafond quotidien : validé
- **Décision.** Ce sont de vrais mails, envoyés par le vrai serveur : ils consomment le plafond du jour (D3) comme les autres.

## Phase 4b (correctifs de la recette réelle), décisions du 8 octobre 2026

### D9. Mail de test du compte d'envoi vers l'adresse d'expédition seulement
- **Décision.** « M'envoyer un mail de test » part vers l'adresse d'expédition du compte, comme le mode test (D5) ; plus vers l'adresse de connexion, qui est désormais refusée.

### D10. Modèles Mistral configurables par usage
- **Décision.** `MODELE_MISTRAL_ANALYSE`, `MODELE_MISTRAL_LETTRE`, `MODELE_MISTRAL_EXTRACTION`, sinon `MODELE_MISTRAL`, sinon les défauts : `mistral-medium-latest` pour l'analyse et la lettre, `mistral-small-latest` pour l'extraction d'emails.
- **Raison.** Recette : `mistral-large-latest` refusé en 403 (code 1910, modèle hors de l'abonnement de la clé).
- **Remplacée** par D77 (phase 7) : IA locale, `IA_MODELE_ANALYSE`, `IA_MODELE_LETTRE`, `IA_MODELE_EXTRACTION`.

### D11. Plus jamais de résultat inventé par l'IA
- **Décision.** Aucun score, verdict ou lettre par défaut quand Mistral échoue. Erreur non récupérable (400, 401, 403, 404, 422) : arrêt immédiat du pipeline, message clair dans les logs et le bandeau. Erreur passagère épuisée (429, 5xx, réseau, réponse illisible) : l'offre est sautée. Dans les deux cas, l'offre n'est ni insérée, ni marquée vue, ni archivée : elle revient au lancement suivant.
- **Conséquence.** Sur les routes directes (lettre, réanalyse), rien n'est enregistré : 503 pour une erreur de configuration, 502 sinon.
- **Complétée** par D77 et D78 (phase 7) : IA injoignable bloquante ; réponse hors schéma redemandée une fois, puis offre sautée. Depuis D80, la recherche n'analyse plus : une offre sautée reste « non analysée » en base au lieu de ne pas être insérée.

### D12. Archivage « public spécifique » seulement pour les offres réservées
- **Décision.** La mention d'égalité des chances (« ouvert aux personnes en situation de handicap », « à compétences égales ») n'archive plus. Seules les tournures de réservation ou d'exigence explicites (« réservé aux », « exclusivement », « RQTH obligatoire », « vous devez être bénéficiaire de l'obligation d'emploi »...) archivent l'offre.
- **Raison.** Les trois offres archivées ainsi pendant la recette portaient toutes la mention standard.

### D13. Emails lus dans la page gardés quand Mistral échoue
- **Décision.** Si l'extraction par Mistral échoue, le scraper garde les emails trouvés par lecture directe de la page (regex, déobfuscation), notés non validés par l'IA (`emails_non_valides` dans `extra`). Une erreur non récupérable coupe l'IA pour le reste du lancement, avec un seul message.
- **Remplacée** par D81 (phase 7) : règles d'abord, l'IA pour les seules adresses douteuses.

### D14. Limites bornées par ce qui existe
- **Décision.** Le maximum du scraper est le nombre d'entreprises non traitées, celui de l'envoi le nombre d'entreprises avec email dont une adresse au moins n'a pas été contactée dans le mode courant. Le front l'affiche, le serveur l'applique (avec « demandé : X, ramené à Y », D6) et refuse en 400 un lancement sans rien à traiter.

## Phase 4b, points tranchés après le rapport (8 octobre 2026)

### D15. Emails non validés par l'IA : jamais envoyés automatiquement
- **Décision.** Les emails gardés sans validation par Mistral (D13) ne partent jamais d'eux-mêmes, même en mode test, et ne comptent pas dans le maximum d'envoi. Ils restent visibles dans la page Spontanées avec la mention « non validé ». L'utilisateur les valide à la main, une entreprise à la fois (`POST /api/spontanees/valider`), ou relance plus tard la validation par l'IA sur les entreprises concernées (`POST /api/spontanees/revalider`, limite « revalidations », 20 par défaut, 200 au plus, bornée par le nombre en attente).
- **Conséquence.** Une revalidation réussie remplace emails, téléphones et contact par ceux que l'IA retient ; un échec passager laisse l'entreprise en attente ; une erreur bloquante arrête la revalidation avec un seul message.
- **Complétée** par D81 (phase 7) : la validation se fait adresse par adresse ; une adresse validée par les règles part sans IA ; la revalidation repasse les seules adresses douteuses, sans relire le site.

### D16. Code HTTP 400 de Mistral bloquant : validé
- **Décision.** 400 rejoint 401, 403, 404 et 422 : arrêt immédiat du pipeline (D11).

### D17. Mot-clé « maazi » retiré de la règle « public spécifique »
- **Décision.** Retiré (fait en phase 4b, confirmé) ; seules les tournures de réservation de D12 archivent.

### D18. Nettoyage des 5 candidatures issues d'analyses échouées : par l'humain
- **Décision.** L'humain lance lui-même la commande de `docs/PHASE_4B_RAPPORT.md` (section « Avant de relancer la recette ») ; le code n'y touche pas.

## Phase 5a (préparation de l'étude des sources), décisions du 8 octobre 2026

### D19. Interrupteur ANALYSE_IA : travail sans IA
- **Décision.** `ANALYSE_IA` dans le `.env`, vrai par défaut. À `false` : aucun appel à Mistral nulle part (`appeler_mistral` lève `IADesactivee` sans appeler, en dernier rempart). La recherche insère les offres France Travail et LBA avec le verdict `non_analysee`, sans score (NULL) ni points ni résumé, et les marque vues normalement ; aucun archivage fondé sur l'analyse (note basse, hors domaine). L'interface affiche « non analysée » à la place du viseur ; génération de lettre, réanalyse et revalidation des emails sont désactivées avec un message clair (refus serveur : 503 pour lettre et réanalyse, 400 pour la revalidation). Le scraper ne fait que la lecture directe, emails notés non validés comme en cas d'échec de l'IA (D13), donc jamais envoyés automatiquement (D15). Un bandeau discret signale que l'IA est désactivée. `scripts/verifier_mistral.py` n'appelle rien.
- **Raison.** Le compte Mistral ne permet plus l'API ; un modèle local viendra plus tard. On étudie France Travail, LBA et Sirene sans IA.
- **Conséquence.** La limite « analyses » borne aussi le nombre d'offres ajoutées sans analyse. Une offre non analysée pourra être analysée par le bouton « Analyser » quand l'IA reviendra. Les offres non analysées sont triées après les autres.
- **À reconsidérer** à l'arrivée du modèle local (analyse en lot des offres `non_analysee`).
- **Complétée** par D80 et D83 (phase 7) : la recherche n'appelle plus jamais l'IA, ANALYSE_IA reste l'interrupteur général ; sans IA, les règles de D81 valident encore les adresses de contact du domaine du site.

## Phase 5a, points tranchés après le rapport (8 octobre 2026)

### D20. Sans IA : archivage par mots-clés conservé, plafond d'offres propre
- **Décision.** Quand `ANALYSE_IA=false`, l'archivage par mots-clés reste appliqué (public réservé D12, école ou CFA, stage) ; seuls note basse et hors domaine disparaissent (D19). La limite d'offres par lancement a son propre plafond : 100 par défaut, 500 au plus (`LIMITES_LANCEMENT["sans_ia"]`), affichés dans l'interface à la place de ceux de l'analyse (30, 200).
- **Conséquence.** Même champ `max_analyses` pour la route ; valeur hors bornes ramenée et affichée (D6).
- **Plafond remplacé** par D80 (phase 7) : 100 par défaut, 500 au plus pour toute recherche, IA active ou non (`LIMITES_LANCEMENT["offres"]`, champ `max_offres`).

### D21. Analyse en différé des offres « non analysées » : travail futur
- **Décision.** Prévue pour l'arrivée du modèle local, non implémentée. En attendant, une offre `non_analysee` ne s'analyse qu'une à une, par le bouton « Analyser », IA active.
- **À faire** avec le modèle local : analyse en lot des offres `verdict = "non_analysee"`, avec archivage complet une fois l'analyse obtenue.
- **Réalisée** par D80 (phase 7).

## Phase 5b (domaines et France Travail), décisions du 8 octobre 2026

Décisions de `docs/SPEC_SOURCES.md` (sections 0, 1 et 2), validées par l'humain et mises en œuvre dans cette phase. Les choix faits pendant la mise en œuvre restent à valider dans `docs/PHASE_5B_RAPPORT.md`.

### D22. Domaines du profil en codes France Travail
- **Décision.** Le profil stocke des codes de la nomenclature France Travail : grands domaines (une lettre, « C ») et domaines (trois caractères, « M18 »), choix multiple ; `[]` signifie « indifférent ». L'interface montre les 14 grands domaines, chacun affinable par ses domaines. Les listes viennent des référentiels versionnés (`docs/referentiels/france_travail/`, plus `shared/referentiels/grands_domaines.json` pour les libellés des lettres), plus de `shared/domaines.py` écrit à la main.
- **Migration.** `informatique` devient `M18`, `immobilier` devient `C15` (migration 0007, données seulement).
- **Conséquence.** Un profil sans domaine cherche désormais tous les domaines sur France Travail (avant : informatique par défaut). En mode job, les domaines filtrent la recherche (avant : simple préférence pour l'analyse).

### D23. Filtres France Travail par mode
- **Décision.** Alternance : `natureContrat` E2 et FS (contrat de professionnalisation ajouté), aucun filtre de qualification. Job : `typeContrat` CDD, MIS, SAI, filtre `qualification=0` retiré (il écartait les offres « X », 61 % du total en IDF). Domaines du profil dans les deux modes. Options : secteur de l'employeur (88 divisions NAF) dans les deux modes ; thèmes 13 (saisonniers) et 17 (sans diplôme ni expérience) en mode job, décochés par défaut. Stage : aucune recherche France Travail (le mode n'existe pas encore).

### D24. Rien de tronqué en silence : découpage adaptatif (découpage remplacé par D31)
- **Décision.** Au-delà de 3150 offres par requête (150 par page, début au plus 3000, mesuré le 8 octobre 2026), la requête est redécoupée par département d'IDF, puis par domaine, puis par fenêtre de publication, avec dédoublonnage par identifiant. Une troncature ou une perte restante est écrite dans les logs du pipeline.

### D25. Taille d'entreprise filtrée après récupération
- **Décision.** L'API ne filtrant pas la taille, les offres sont filtrées après récupération selon la tranche d'effectif de l'établissement, avec l'option « garder les offres sans information ». Tailles proposées (communes avec Sirene, section 4.2 de la spec) : moins de 10 (avertissement « moins de chances d'accueillir un alternant »), 10 à 49, 50 à 249, 250 à 4999, 5000 et plus.

### D26. Points de l'API à vérifier réunis en un seul endroit
- **Décision.** Nom des paramètres de domaine, nombre de valeurs acceptées par requête, champ de tranche d'effectif et début des fenêtres de dates sont lus dans `france_travail/parametres_api.py`, et nulle part ailleurs. `scripts/verifier_france_travail.py`, lancé par l'humain, affiche les valeurs à y reporter.
- **En attendant.** Valeurs prudentes : une requête par valeur, `grandDomaine` pour les lettres, `domaine` pour les codes, `trancheEffectifEtab`.
- **À reconsidérer** dès que le script a tourné.

## Phase 5b, points tranchés après le rapport (8 octobre 2026)

### D27. Profils d'alternance sans domaine : restent « indifférent », bandeau d'invitation
- **Décision.** Pas de migration vers M18 : un profil d'alternance sans domaine cherche tous les domaines sur France Travail (D22). Tant que la liste est vide, un bandeau dans le profil d'alternance invite à choisir des domaines ; il disparaît dès qu'un domaine est coché.
- **Conséquence.** Le mode job n'a pas de bandeau : indifférent y est le défaut voulu.

### D28. Domaines filtrants en mode job : validé
- **Décision.** En mode job, les domaines cochés filtrent la recherche France Travail (D22, D23), ils ne sont plus une simple préférence pour l'analyse.

### D29. LBA et Sirene avec un domaine non couvert : comportement conservé, signalé au lancement
- **Décision.** Jusqu'aux phases 5c et 5d, LBA et Sirene ne cherchent que M18 et C15 ; profil indifférent : ancien défaut, informatique ; domaine sans correspondance : non cherché ; aucun domaine couvert : source ignorée. En plus des logs, la confirmation de lancement dans l'interface nomme les domaines non couverts (recherche d'offres pour LBA, récupération des entreprises pour Sirene), champ `avertissement` de la réponse.
- **À reconsidérer** en 5c (LBA) et 5d (Sirene), quand les correspondances seront tirées des référentiels.
- **Remplacée pour LBA** par D37 (phase 5c) : LBA couvre tous les domaines, profil indifférent compris. **Remplacée pour Sirene** par D51 (phase 5d) : plus de défaut « informatique », secteurs choisis pour l'indifférent et les domaines sans correspondance.

### D30. « Garder les offres sans information de taille » cochée par défaut : validé
- **Décision.** `taille_inconnue` vaut vrai tant que l'utilisateur ne la décoche pas (D25).

## Phase 5b, résultats de la vérification de l'API (8 octobre 2026)

`scripts/verifier_france_travail.py` lancé par l'humain le 8 octobre 2026, détail dans `docs/referentiels/france_travail/verification_api.json`.

### D31. Découpage par date de création seulement (remplace le découpage de D24)
- **Constat.** Découper par domaine ou par département perd des offres : la somme des 14 grands domaines fait 56979 sur 66929 (offres sans domaine), celle des 8 départements 64031 sur 66929 (offres sans département).
- **Décision.** Au-delà de 3150 offres, la requête est découpée uniquement par date de création : période coupée en deux, récursivement, tant qu'une tranche dépasse le plafond, jusqu'à l'heure. Départements et domaines ne servent qu'aux filtres choisis par l'utilisateur, jamais au découpage. L'étape « valeur » disparaît. Le principe de D24 reste : rien n'est tronqué en silence.
- **Fenêtre.** La fenêtre complète arrêtée à maintenant (UTC) ramenait 66709 offres sur 66929. L'écart vaut environ deux heures d'offres (17458 en 7 jours, une centaine par heure) : l'API lit vraisemblablement les dates en heure de Paris. La fenêtre finit désormais à maintenant plus 24 h (`MARGE_FIN_FENETRE_HEURES`) ; les deux moitiés partagent leur borne (offre à la borne lue deux fois, dédoublonnée, quelle que soit l'inclusion des bornes). Le script compare désormais les fins « maintenant », « plus 3 h » et « plus la marge » au total sans dates, pour confirmer la cause.
- **Bilan.** Après chaque recherche découpée, les logs donnent le total annoncé par l'API, le nombre d'offres distinctes récupérées et l'écart (attendu : quelques offres publiées ou retirées pendant la recherche).

### D32. Valeurs de `parametres_api.py` vérifiées
- **Décision.** `grandDomaine` pour les lettres, `domaine` pour les codes (`domaine=M` refusé). Valeurs par requête : `natureContrat` 2, `typeContrat` 3, `grandDomaine` 5 (listes acceptées, OU) ; `domaine`, `theme` 1 (listes refusées) ; `secteurActivite` 1 en attendant D33. Tranche d'effectif : `trancheEffectifEtab`, présente dans 287 offres sur 300, toutes reconnues. Complète D26.

### D33. secteurActivite : essai à exactement deux valeurs
- **Constat.** La liste de cinq secteurs est refusée avec « 2 chaînes de caractères séparées par des virgules ».
- **Décision.** Le script essaie aussi exactement deux valeurs (`62,68`). La valeur reste 1 jusqu'à ce nouveau passage du script.
- **Note.** Le premier passage avait déjà fait un essai à deux valeurs (1289 offres, soit 614 + 675), jugé « incohérent » à cause d'un défaut du script (comparaison aux totaux des cinq valeurs), corrigé.

### D34. Offres écartées par la taille non marquées vues ; secteur employeur en alternance : validés
- **Décision.** Une offre écartée par le filtre de taille n'est pas marquée vue : elle revient si l'utilisateur change de taille. Le secteur de l'employeur est proposé en option dans les deux modes, vide par défaut.

## Phase 5b, seconde vérification de l'API (8 octobre 2026)

### D35. Fuseau des dates confirmé ; secteurActivite à deux valeurs
- **Fuseau.** L'API lit `minCreationDate` et `maxCreationDate` en heure de Paris malgré le « Z » : fenêtre finissant à maintenant (UTC) 66790 offres, finissant à maintenant plus 3 h 66932, le total sans dates. La marge de fin de 24 h de D31 est conservée (elle couvre l'heure d'hiver comme l'heure d'été). Découpage exact : les deux moitiés font 56937 + 9995 = 66932.
- **secteurActivite.** Deux valeurs acceptées (`62,68` : 1289 = 614 + 675), cinq refusées : `VALEURS_PAR_REQUETE["secteurActivite"]` passe à 2. Clôt D33.

## Phase 5c (La Bonne Alternance), décisions du 9 octobre 2026

`scripts/verifier_lba.py` lancé par l'humain le 9 octobre 2026 (32 requêtes), détail dans `docs/referentiels/lba/verification_api.json`. Décisions 1 à 6 données par l'humain après lecture du résultat.

### D36. Cercles au plafond redécoupés, rayon réduit
- **Constat.** Les entreprises à fort potentiel sont plafonnées à 150 par requête sur tous les cercles essayés, de 10 à 200 km, seul Cergy à 10 km en donne 98. Les offres : 150 par source et 450 en tout (sans code métier : 150 offres LBA, 261 France Travail, 39 autres).
- **Décision.** Recherche autour de 19 centres à rayon réduit (`LBA_CENTRES`, 8 km pour Paris, 10 km en petite couronne, 18 à 25 km en grande couronne). Un cercle dont la réponse atteint le plafond est redécoupé en sept cercles de rayon moitié qui le recouvrent entièrement, jusqu'à 1 km (`LBA_RAYON_MIN_KM`), puis le lot de codes métiers en deux ; les cercles encore au plafond sont écrits dans les logs. Au plus 300 requêtes par recherche (`LBA_REQUETES_MAX`), parcourues en largeur (tous les centres avant les redécoupages).
- **Conséquence.** Les cercles au plafond d'entreprises sont redécoupés dans l'étape « Récupérer » des spontanées (qui s'arrête à la limite de nouvelles entreprises) ; la recherche d'offres ne redécoupe que pour les offres (et, depuis D46, ignore les entreprises).

### D37. Profil « indifférent » : LBA sans code métier
- **Décision.** L'API accepte une recherche sans code : un profil sans domaine cherche sur LBA sans code au lieu d'être ignoré. Les autres profils envoient tous les métiers de `metiers.json` des domaines choisis, par lots de 100 (100 codes acceptés en une requête). Remplace D29 pour LBA.

### D38. Niveau de diplôme filtré après récupération
- **Constat.** `target_diploma_level` filtre (les autres noms essayés sont ignorés), mais écarte les offres sans niveau indiqué : au niveau 6, 1 offre sur les 3 de la référence.
- **Décision.** Le niveau n'est jamais envoyé à l'API. Le niveau visé du profil (texte libre) est converti en niveau européen 3 à 7 ; après récupération, les offres d'un autre niveau (`offer.target_diploma.european`) sont écartées et celles sans niveau gardées. Niveau visé vide ou non reconnu : aucun filtre, signalé dans les logs.

### D39. Entreprises LBA sans email : par le scraper ; identifiant de candidature gardé
- **Constat.** Aucun email ni téléphone sur 4148 entreprises lues ; `apply.recipient_id` présent dans 772.
- **Décision.** Les entreprises LBA passent par le scraper comme celles de Sirene. `apply.recipient_id` est gardé (`extra.lba.candidature_id`) pour la future candidature directe, qui n'est pas branchée. Si LBA fournit un jour un email, il est gardé et noté `extra.emails_lba`.

### D40. Taille du profil appliquée aux entreprises LBA
- **Décision.** `workplace.size` est toujours présent (« 0-0 », « 6-9 »...) : les entreprises LBA sont filtrées par les tailles cochées du profil d'alternance, avec l'option « garder les tailles inconnues ».

### D41. Spontanées : La Bonne Alternance d'abord, puis Sirene (remplacée par D44)
- **Remplacée** par D44 après l'essai réel : plus de priorité de LBA sur Sirene.
- **Décision.** Validée : l'étape « Récupérer » interroge LBA d'abord, puis Sirene pour le reste de la limite de nouvelles entreprises. Les entreprises LBA (source `lba`, colonne `entreprises.source`, migration 0008) sont dédoublonnées par SIRET avec celles de Sirene (une entreprise Sirene retrouvée sur LBA passe en source `lba`), scrapées, envoyées et affichées en priorité. La recherche d'offres verse aussi dans les spontanées les entreprises qu'elle reçoit.

### D42. Valeurs de `parametres_lba.py` vérifiées
- **Décision.** `CODES_PAR_REQUETE` 100, `ACCEPTE_SANS_CODES` vrai, `RAYON_MAX_KM` 200 (201 refusé), `PLAFOND_PAR_SOURCE` 150, `PLAFOND_TOTAL_OFFRES` 450, coordonnées prises en compte (Paris et Cergy différents). L'exclusion `partners_to_exclude=France Travail` marche avec des codes métiers mais pas sans code (261 offres France Travail reçues) : le filtre par nom de partenaire reste indispensable.

### D43. France Travail : arrêt dès que le lot est plein
- **Décision.** Point reporté de la phase 5b : une recherche limitée à N offres arrête de télécharger dès N offres retenues (non vues, en Île-de-France, bonne taille, hors alternance en mode job), au lieu de lire toutes les tranches du découpage pour n'en garder que N. Pages lues des plus récentes aux plus anciennes, tranche de dates la plus récente d'abord. Les logs donnent le nombre de requêtes et l'arrêt anticipé ; le bilan « annoncé, récupéré, écart » de D31 n'est écrit que pour une recherche lue en entier.

## Phase 5c, points tranchés après le rapport et l'essai réel (9 octobre 2026)

### D44. Sirene et LBA ensemble, sans priorité ; trace des deux sources (remplace D41)
- **Décision.** Les entreprises de Sirene et de La Bonne Alternance sont traitées par le scraper et l'envoyeur, et affichées, dans l'ordre d'insertion, sans priorité de l'une sur l'autre. Dédoublonnage par SIRET conservé. Chaque entreprise garde la liste des sources qui l'ont trouvée (`entreprises.sources`, migration 0009, remplace `entreprises.source`) : une entreprise trouvée par les deux sources a `["sirene", "lba"]` (ou l'inverse, selon l'ordre de découverte), pour comparer les sources plus tard.
- **Interface.** Pastille par source sur chaque entreprise, filtres « Sirene » et « LBA ». Statistiques par source : entreprises, emails trouvés, mails envoyés, réponses (statut de suivi réponse, entretien ou refus), entretiens ; une entreprise des deux sources compte dans chacune, une ligne « les deux » les compte à part.
- **Étape « Récupérer ».** LBA a droit à la moitié de la limite de nouvelles entreprises (arrondie au-dessus), Sirene au reste, plus ce que LBA n'a pas utilisé.
- **Migration.** Les entreprises existantes reçoivent leur source d'avant ; celles passées de Sirene à « lba » sous D41 ne gardent que « lba ».

### D45. Effectif LBA « 0-0 » : inconnu (remplacée par D56)
- **Décision.** « 0-0 » (`parametres_lba.TAILLES_INCONNUES`) est traité comme un effectif inconnu : l'entreprise est gardée ou écartée selon l'option « inclure les effectifs inconnus » du profil.
- **Remplacée** par D56 : « 0-0 » est zéro salarié.

### D46. La recherche d'offres n'ajoute aucune entreprise
- **Décision.** Seule l'étape « Récupérer » des spontanées ajoute des entreprises LBA, avec sa limite. La recherche d'offres ignore les entreprises à fort potentiel (ni lues, ni redécoupées, ni signalées).

### D47. Adresses techniques ou factices jamais enregistrées
- **Constat.** Essai réel : `…@o4506196830715904.ingest.us.sentry.io` (suivi d'erreurs) et `votre@email.com` (exemple de formulaire) retenues par le scraper.
- **Décision.** Règles dans `shared/referentiels/emails_exclus.txt`, fichier de données à compléter : `@domaine` (domaine et sous-domaines : sentry.io, wixpress.com, example.com, domain.com...), `local@` (votre@, nom@, prenom.nom@...), adresse exacte. Appliquées par le scraper (adresse jamais retenue) et à l'enregistrement en base (scraper et LBA).
- **Conséquence.** Les adresses déjà en base ne sont pas nettoyées.

### D48. Rayon minimal et requêtes LBA réglables, durée dans les logs
- **Décision.** `LBA_RAYON_MIN_KM` (1 km) et `LBA_REQUETES_MAX` (300) restent dans `shared/config.py`. L'étape « Récupérer » écrit ces deux réglages au départ, puis le nombre de requêtes LBA faites et leur durée.

## Phase 5d (Sirene), décisions du 9 octobre 2026

Décisions de `docs/SPEC_SOURCES.md` (sections 0, 4 et 7), validées par l'humain et mises en œuvre dans cette phase. Les choix faits pendant la mise en œuvre restent à valider dans `docs/PHASE_5D_RAPPORT.md`.

### D49. Correspondance domaine vers NAF en fichier de données
- **Décision.** `shared/referentiels/correspondance_naf.json` : pour M18 et C15, secteurs cœurs (toutes tailles) et transverses (unités légales de 250 salariés et plus : tranche 32 et au-delà, ou catégorie ETI ou GE, taille lue sur l'unité légale), listes de la spec 4.1. Exclusions systématiques 68.32B, 41.10D, 66.19A, quelle que soit l'origine du code (domaine ou secteur choisi). Remplace les listes écrites à la main de `shared/domaines.py`.
- **NAF 2025.** Chaque code porte ses cibles NAF 2025 de la table officielle de l'INSEE (`Correspondances_NAFrev2-NAF2025.xlsx`, édition janvier 2026, copie en CSV dans `docs/referentiels/insee/`). Aucun code inventé ; pour une correspondance multiple, les cibles retenues pour le domaine sont marquées à valider.

### D50. NOMENCLATURE_NAF : bascule au 1er janvier 2027
- **Décision.** `shared.config.nomenclature_naf()` vaut `NAFRev2` jusqu'au 31 décembre 2026 et `NAF2025` à partir du 1er janvier 2027 (jour de Paris), relue à chaque recherche ; `NOMENCLATURE_NAF` du `.env` force l'une ou l'autre. Tant que le nom de la variable NAF 2025 de l'API n'est pas vérifié, une recherche en NAF 2025 se fait en NAF rév. 2, avec un message.

### D51. Filtres Sirene du profil (remplace D29 pour Sirene)
- **Tailles.** Celles du profil (communes avec France Travail et LBA), converties en tranches INSEE de l'unité légale (spec 4.2). Le « au moins 10 salariés » écrit en dur disparaît. NN et « effectifs inconnus » : corrigé par D55 ; profils existants : D60.
- **Départements.** Nouveau champ du profil d'alternance, choix multiple parmi les 8 départements d'Île-de-France ; remplace `SIRENE_DEPARTEMENTS`.
- **Secteurs.** Profil indifférent ou domaine sans correspondance : les secteurs choisis dans le profil (divisions NAF, le même champ que le filtre « secteur de l'employeur » de France Travail) sont cherchés, toutes leurs sous-classes. Plus de défaut « informatique » ; sans domaine couvert ni secteur, Sirene n'est pas interrogé, avec un message au lancement.
- **Sièges actifs**, pagination par curseur, requêtes et durée dans les logs.

### D52. Pas de doublon avec LBA
- **Décision.** Une entreprise déjà en base (même SIRET, trouvée par LBA ou par un lancement précédent) n'est pas dupliquée ; Sirene ajoute sa source (D44).

### D53. Points de l'API Sirene réunis en un seul endroit
- **Décision.** Variables de la requête, nombre de codes NAF et de départements par requête, syntaxe des unités sans tranche, taille de page et pauses sont lus dans `spontanees/parametres_sirene.py`, et nulle part ailleurs. `scripts/verifier_sirene.py`, lancé par l'humain, affiche les valeurs à y reporter.
- **En attendant.** Valeurs prudentes : un code NAF et un département par requête (comme avant), tranche « NN » seulement pour les inconnus, variable NAF 2025 inconnue.
- **À reconsidérer** dès que le script a tourné.

## Phase 5d, résultats de la vérification et points tranchés (9 octobre 2026)

`scripts/verifier_sirene.py` lancé par l'humain le 9 octobre 2026 (57 requêtes), détail dans `docs/referentiels/insee/verification_api.json`.

### D54. Valeurs de `parametres_sirene.py` vérifiées
- **Décision.** `NAF_PAR_REQUETE` 120 (OU exact sur 2 et 10 codes, 120 acceptés, 250 refusés en 414), `DEPARTEMENTS_PAR_REQUETE` 8 (OU exact), variable NAF 2025 `activitePrincipaleNAF25UniteLegale` (filtre, remplie dans toutes les réponses dès 2026 ; les autres noms essayés sont refusés). Absence de tranche : `-trancheEffectifsUniteLegale:*` acceptée (aucun résultat : les 19717 unités de la référence ont une tranche). Pagination toujours par curseur : `debut` est plafonné à 10000. La catégorie n'existe que sur l'unité légale.

### D55. NN : « sans salarié », distinct de « moins de 10 » (corrige D51)
- **Constat.** 857 sièges sur 1000 (Paris, 62.01Z) ont la tranche NN. Documentation des variables Sirene : « NN : Unité non employeuse (pas de salarié au cours de l'année de référence et pas d'effectif au 31/12) », distincte de 00 (salariés dans l'année, aucun au 31 décembre).
- **Décision.** Nouvelle taille « Sans salarié » (tranche NN), avec la mention « freelances, micro-entreprises, quasiment jamais d'alternant », proposée en alternance seulement. Elle n'est gardée que si elle est cochée : rien de coché veut dire toutes les tailles sauf elle. « Effectif inconnu » ne concerne plus que l'absence de tranche.

### D56. LBA « 0-0 » : sans salarié (remplace D45)
- **Constat.** LBA écrit les bornes de la tranche INSEE (« 6-9 » pour la tranche 03) ; « 0-0 » est donc zéro salarié. Les données versées ne comptent que 2 entreprises LBA (une « 0-0 », une « 6-9 ») : la lecture vient du format, pas d'un comptage.
- **Décision.** « 0-0 » (`parametres_lba.TAILLES_SANS_SALARIE`) est rangé en « sans salarié » ; effectif inconnu : taille absente.

### D57. Division en NAF 2025 : cible hors division seulement si unique
- **Décision.** Pour un secteur choisi (division rév. 2), une cible NAF 2025 hors de la division n'est gardée que si l'ancien code n'a qu'une cible (68.20A vers 55.90Y écarté ; 41.10A vers 68.12Y gardé).

### D58. Départements du profil appliqués aux entreprises LBA
- **Décision.** Le choix de départements des candidatures spontanées s'applique aussi aux entreprises à fort potentiel de LBA, d'après leur code postal.

### D59. Dédoublonnage par SIREN en plus du SIRET
- **Décision.** Un autre établissement d'une entreprise déjà en base (même SIREN), qu'il vienne de LBA ou de Sirene, n'est pas ajouté ; la source est notée sur l'entreprise existante. Complète D52.

### D60. Profils existants : ancien réglage de Sirene pré-coché
- **Décision.** Aucune taille cochée : toutes (sauf « sans salarié », D55) ; aucun département coché : les 8. Les profils d'alternance existants sans choix reçoivent l'ancien réglage par la migration 0010 : 10 salariés et plus pour les tailles des candidatures spontanées (D63), départements 75, 92, 93, 94. Les tailles des offres ne sont pas touchées.

### D61. Correspondance NAF et secteurs : validés
- **Décision.** Validés tels quels : cibles NAF 2025 des correspondances multiples (60.20H, 26.40Y, 55.90Y écartées), cibles uniques qui élargissent (46.50Y, 95.10Y, 71.12Y, 68.12Y), secteurs choisis utilisés seulement pour l'indifférent et les domaines sans correspondance.

### D62. Nettoyage des adresses exclues déjà en base : par l'humain
- **Décision.** `scripts/nettoyer_emails_exclus.py` applique les règles de D47 aux entreprises déjà en base (liste seulement, `--appliquer` pour écrire). Lancé par l'humain.

### D63. Tailles des offres et tailles des candidatures spontanées séparées
- **Constat.** Un seul réglage de taille filtrait à la fois les offres et les entreprises des spontanées ; or une petite entreprise qui publie une offre d'alternance veut recruter, l'écarter serait une perte.
- **Décision.** Deux réglages dans le profil d'alternance : tailles des offres (`tailles`, `taille_inconnue` ; France Travail, toutes par défaut, aucune pré-coche par migration) et tailles des candidatures spontanées (`tailles_spontanees`, `taille_inconnue_spontanees` ; Sirene et entreprises LBA, « sans salarié » proposée ici seulement, pré-cochées à 10 salariés et plus pour les profils existants par la migration 0010). Lecture de D55 validée : rien de coché dans les spontanées veut dire toutes les tailles sauf « sans salarié ».


## Phase 6a (préparation du mode stage), décisions du 9 octobre 2026

Décisions données par l'humain au lancement de la phase et mises en œuvre. Les choix faits pendant la mise en œuvre restent à valider dans `docs/PHASE_6A_RAPPORT.md`.

### D64. Sirene : les cœurs remplissent la limite, les transverses complètent
- **Constat.** Essai réel M18, limite de 10 : 5 entreprises, toutes transverses, 0 cœur. Cause : la clause des effectifs inconnus était mise en OU avec les tranches, `(tranche:(...) OR -tranche:*)` ; en Lucene, une clause `-x` dans un OU exclut au lieu d'ajouter, donc toute unité qui a une tranche était écartée. Les transverses, sans cette clause, remplissaient seuls la limite. L'API simulée des tests lisait ce OU comme une union, d'où des tests verts.
- **Décision.** La limite se remplit dans l'ordre du plan : cœurs, secteurs choisis, transverses seulement pour compléter. Les unités sans tranche sont cherchées par une requête à part (`-trancheEffectifsUniteLegale:*` en ET), jamais dans un OU. L'API simulée suit la sémantique Lucene.
- **Logs.** Pour chaque recherche : groupe, établissements annoncés par Sirene, nouvelles ; à la fin, répartition de tous les groupes du plan, zéros compris.

### D65. État d'envoi par entreprise et par mode (remplace D2)
- **Décision.** Une entreprise reste unique par utilisateur (SIRET, puis SIREN) ; ses données publiques (site, emails, téléphones, contact, validation des emails) sont communes à tous les modes et ne sont scrapées qu'une fois. La sélection pour un mode, l'envoi, sa date, les destinataires et le statut de suivi sont propres à chaque mode (table `entreprises_modes`, migration 0011). Les données existantes passent en mode alternance.
- **Interface.** La page Spontanées et le suivi n'affichent que les entreprises du mode courant, avec l'étiquette « déjà contactée en <autre mode> le <date> » quand c'est le cas ; l'envoi n'est jamais bloqué par un contact dans un autre mode.

### D66. Historique des adresses contactées importé par un script (remplace D1)
- **Décision.** `scripts/importer_contacts_historiques.py`, lancé par l'humain, classe les 1085 adresses de `data/emails_deja_envoyes.json` d'après l'ancienne base `data/chasseur.db` (lecture seule) : (a) dans une entreprise marquée envoyée, (b) dans une entreprise non marquée envoyée, (c) absente (probablement des mails personnels ou autres, le fichier venant du dossier Envoyés de Gmail). `--dry-run` d'abord ; import réel avec `--user` et le choix des groupes, a seulement par défaut, comme contactées en mode alternance ; les entreprises correspondantes de la nouvelle base sont marquées « déjà contactées en alternance ».
- **Conséquence.** En alternance, ces adresses ne sont plus visées. En job ou en stage, rien n'est bloqué : seulement l'étiquette de D65.
- **Essai à blanc du 9 octobre 2026** (sans `--user`) : 798 adresses en a, 11 en b, 276 en c.

### D67. Une URL par mode, mode explicite pour l'API
- **Décision.** `/alternance`, `/job` et `/stage`, et une page d'accueil où l'on choisit son mode. Le mode vient de l'URL et non plus de la session : deux onglets dans deux modes différents ne se gênent pas. L'API reçoit le mode explicitement (paramètre `mode`). Les anciennes URL redirigent. `/stage` affiche une page « bientôt disponible » (phase 6b). Isolation entre utilisateurs et protection de toutes les routes inchangées.
- **Page `/stage` « bientôt disponible » remplacée** par D68 (phase 6b) : le mode stage est ouvert.

## Phase 6b (mode stage), décisions du 9 octobre 2026

Décisions données par l'humain au lancement de la phase et mises en œuvre. Les choix faits pendant la mise en œuvre restent à valider dans `docs/PHASE_6B_RAPPORT.md`.

### D68. Mode stage ouvert sur /stage, avec son profil propre
- **Décision.** `/stage` est un mode comme les autres (fin de la page « bientôt disponible » de D67). Profil du mode : dates de début et de fin du stage, durée en semaines calculée et affichée, établissement et formation (texte libre), missions visées (texte libre), lien vers un portfolio, pièces jointes, objet et trame du mail de candidature spontanée, domaines, secteurs, tailles et départements des spontanées comme en alternance. Rien sur la convention.
- **Balises.** Au minimum `{date_debut}`, `{date_fin}`, `{duree_semaines}`, `{etablissement}`, `{formation}`, `{portfolio}` dans l'objet et la trame, en plus des balises existantes. Objet et trame par défaut génériques, valables pour n'importe quel utilisateur, qui annoncent un stage conventionné avec ses dates et sa durée.
- **Conséquence.** Migration 0012 (colonnes du profil). Les balises et la règle de durée retenues sont dans le rapport.

### D69. Sources du mode stage : Sirene seulement pour l'instant
- **Décision.** Candidatures spontanées par Sirene comme en alternance (cœurs et transverses, tailles, départements). Pas de LBA (alternance uniquement). France Travail : essai `motsCles=stage` en Île-de-France ajouté à `scripts/verifier_france_travail.py` (nombre d'offres, types et natures de contrat, 20 intitulés) ; France Travail n'est pas branché dans le mode stage tant que l'humain n'a pas lu le résultat. La page Offres du mode stage dit que les offres ne sont pas encore disponibles.
- **À reconsidérer** après lecture de `docs/referentiels/france_travail/verification_stage.json`.
- **France Travail remplacé** par D74 : branché dans le mode stage.

### D70. « Tous les secteurs » explicite, message avant lancement, tous les modes
- **Constat.** En job, domaine « indifférent » : « Récupérer » ne cherchait rien sur Sirene sans le dire avant le lancement, alors que l'interface affichait « indifférent ».
- **Décision.** Case explicite « tous les secteurs » dans la partie spontanées du profil, non cochée par défaut, avec la mention du volume. Quand ni domaine, ni secteur, ni cette case ne sont choisis, un message visible dans le profil et sur la page Spontanées avant tout lancement. Vaut pour tous les modes.

### D71. Étiquette « déjà contactée en <mode> » aussi pour les entreprises récupérées plus tard
- **Décision.** L'étiquette s'applique à toute entreprise dont une adresse figure dans les adresses contactées d'un autre mode (dont les contacts historiques importés), y compris une entreprise récupérée après l'import. Complète D65 et D66.

### D72. Nettoyage des adresses contactées exclues : par l'humain
- **Décision.** Les règles de `shared/referentiels/emails_exclus.txt` (D47) s'appliquent aussi aux adresses contactées importées (par exemple `…@sentry.wixpress.com`), par la commande de nettoyage existante (`scripts/nettoyer_emails_exclus.py`), lancée par l'humain. Complète D62.

## Phase 6b, résultats des scripts et points tranchés (9 octobre 2026)

`scripts/verifier_france_travail.py --stage` et `scripts/verifier_sirene.py --tous-secteurs` lancés par l'humain le 9 octobre 2026 (`docs/referentiels/france_travail/verification_stage.json`, `docs/referentiels/insee/verification_tous_secteurs.json`).

### D73. Points à valider de la phase 6b
- **Validés** (points 1 à 7 et 9 à 12 du rapport) : balises communes du mail et balises du stage réservées au stage, `{missions}` comprise ; durée arrondie à la semaine la plus proche, jours compris, au moins 1 ; dates en toutes lettres, `{duree_semaines}` sans le mot ; balise vide = envoi refusé avant le premier mail ; objet et trame par défaut du stage ; « tous les secteurs » cherché en dernier, en complément, mêmes tailles que les cœurs, exclusions conservées ; « Récupérer » refusé en job et en stage sans rien à chercher, lancé en alternance pour LBA ; « sans salarié » proposée en stage ; nettoyage par suppression des lignes de `emails_contactes` ; exclusion dès l'import de l'historique ; couleur verte du stage.
- **Point 8** : tranché par D75.

### D74. France Travail branché dans le mode stage (remplace D69 pour France Travail)
- **Constat.** `motsCles=stage` en Île-de-France : 73 offres, natures E1 55, E2 12, FS 6 (types CDI 37, CDD 34, MIS 2) ; le champ `alternance` des offres vaut vrai pour les 18 E2 et FS. Parmi les 20 intitulés d'exemple, trois désignent l'objet du poste (« Coordinateur de stages de formation », « Gestionnaire du service des stages », « Coordinateur en charge des ateliers, stages & restitution »).
- **Décision.** Recherche par `motsCles=stage`, domaines et secteurs du profil comme dans les autres modes ; natures E2 et FS (alternance) écartées ; seuls les intitulés où « stage » ou « stagiaire » désigne le poste sont gardés (en début d'intitulé, accolé à un tiret, après une barre oblique...), ceux où il désigne l'objet du poste sont écartés. Règles dans `shared/referentiels/intitules_stage.txt`, fichier de données à compléter, testées sur les 20 intitulés de l'essai. La page Offres du mode stage affiche ces offres « non analysées » comme les autres modes.
- **Conséquence.** En mode stage, l'archivage par mots-clés ne garde que « public réservé » : ni « stage » (le mot est attendu) ni « école ou CFA » (une école peut accueillir un stagiaire).

### D75. Départements et tailles des spontanées dans le profil job
- **Décision.** Le profil job a, comme l'alternance et le stage, les départements et les tailles des candidatures spontanées (avec l'option des effectifs inconnus), avec les mêmes valeurs par défaut que le stage : rien de coché, donc toute l'Île-de-France et toutes les tailles sauf « sans salarié », effectifs inconnus gardés. Clôt le point 7 de la phase 6a.

### D76. Volume de « tous les secteurs » mesuré
- **Décision.** `VOLUME_TOUS_SECTEURS` (`shared/naf.py`) affiche la mesure : 382 663 sièges actifs en Île-de-France hors « sans salarié », dont 67 755 à partir de 10 salariés (3 182 798 toutes tranches). La requête réelle, avec les activités exclues en ET, est acceptée par l'API (381 283).

## Phase 7 (IA locale avec Ollama), décisions du 14 octobre 2026

Décisions données par l'humain au lancement de la phase et mises en œuvre. Contexte : plus aucune IA extérieure ; Ollama tourne sur la machine (`http://localhost:11434`), sur processeur, avec `ministral-3:8b` (lecture 27 tokens/s, écriture 7 tokens/s) et `ministral-3:3b` (57 et 13 tokens/s), 12 Go de RAM visibles, un seul modèle chargé à la fois. Les choix faits pendant la mise en œuvre restent à valider dans `docs/PHASE_7_RAPPORT.md`.

### D77. IA interchangeable au format compatible OpenAI (remplace D10)
- **Complétée** par D85 (API native d'Ollama par défaut) et D86 (aucun retrait silencieux).
- **Décision.** `shared/ia.py` parle `chat/completions`, configuré par le `.env` : `IA_BASE_URL` (défaut `http://localhost:11434/v1`), `IA_API_KEY` (facultative), `IA_MODELE_ANALYSE`, `IA_MODELE_LETTRE`, `IA_MODELE_EXTRACTION` (défauts `ministral-3:8b`, `ministral-3:8b`, `ministral-3:3b`). Plus de SDK `mistralai`. Un seul appel à la fois dans tout le processus, délai d'attente long et réglable (`IA_DELAI_S`, 600 s par défaut). Serveur injoignable : arrêt du pipeline, « IA locale injoignable : vérifie qu'Ollama tourne », comme les autres erreurs bloquantes. Jamais de résultat inventé (D11).

### D78. Réponses structurées validées par Pydantic
- **Complétée** par D86 et D87 : un refus du schéma ou de la coupure de la réflexion est bloquant ; score borné en Python.
- **Décision.** Sortie JSON décrite par des modèles Pydantic (`shared/schemas_ia.py`), schéma imposé au serveur quand son API le permet (`response_format` de type `json_schema` ; un serveur qui le refuse est interrogé sans, la réponse restant validée). Une réponse invalide est redemandée une fois, puis l'offre est sautée et reste « non analysée ». Le mode de réflexion des modèles qui en ont un (Qwen notamment) est coupé dans la requête.

### D79. Prompts pour un petit modèle, un par mode
- **Décision.** Prompts plus courts, en français, schéma JSON écrit en toutes lettres, description de l'offre tronquée à une longueur réglable (`IA_LONGUEUR_DESCRIPTION`), seulement les champs utiles du profil. Un prompt d'analyse par mode, dont le mode stage (dates, missions visées, formation). Sens des prompts existants et règles d'archivage qui dépendent de l'analyse conservés.

### D80. Analyse en différé des offres en attente (réalise D21)
- **Décision.** La recherche insère toujours les offres « non analysées », sans attendre l'IA. Un pipeline « Analyser les offres en attente », par utilisateur et par mode, les traite des plus récentes aux plus anciennes, avec une limite par lancement, la progression dans le bandeau, un bouton d'arrêt et le temps restant estimé. Option du profil pour le lancer après chaque recherche.
- **Conséquence.** Migration 0013 (`profils.analyse_auto`, faux pour les profils existants).

### D81. Emails du scraper : règles d'abord, IA pour les cas douteux (remplace D13, complète D15)
- **Décision.** Des règles sans IA valident ou écartent d'office : domaine de l'adresse identique au domaine du site de l'entreprise, préfixes de contact ou de recrutement courants, liste d'exclusion existante (D47). L'IA (modèle d'extraction) ne sert qu'aux cas douteux ; sans IA, ils restent « non validés ». Règles dans un fichier de données facile à compléter (`shared/referentiels/validation_emails.txt`).
- **Complétée** par D88 à D90 (garde-fous de la validation d'office, envoi par adresse, adresses écartées par l'IA visibles).

### D82. Lettre de motivation à la demande
- **Décision.** Générée à la demande avec le modèle de lettre, avec un message d'attente dans l'interface.
- **Remplacée** par D106 : la lettre type est écrite par la personne, l'IA ne rédige que le paragraphe personnalisé.

### D83. ANALYSE_IA reste l'interrupteur général (complète D19)
- **Décision.** `ANALYSE_IA=false` : aucun appel à l'IA nulle part. `.env.example` et README décrivent l'installation d'Ollama, les modèles conseillés et `OLLAMA_MAX_LOADED_MODELS=1` pour les machines à peu de RAM.

### D84. Vérification de l'IA locale par un script lancé par l'humain
- **Décision.** `scripts/verifier_ia_locale.py` vérifie qu'Ollama répond, liste les modèles, analyse 3 vraies offres « non analysées » lues en lecture seule et valide un email douteux ; plusieurs modèles comparés sur les mêmes offres (`--modeles`), tableau du temps par offre, de la validité du JSON, du score et du verdict. Rien n'est écrit en base. Remplace `scripts/verifier_mistral.py`.

## Phase 7, corrections après le rapport (14 octobre 2026)

Retour de l'humain après une recherche sur les modèles locaux et Ollama en octobre 2026 : points 1 à 4 du compte rendu tranchés, et deux constats sur l'API (le format compatible OpenAI n'a pas de paramètre documenté pour couper la réflexion ; le ticket Ollama #14645 rapporte que `format` est ignoré pour Qwen3.5 quand la réflexion est coupée).

### D85. API native d'Ollama par défaut (complète D77)
- **Décision.** `IA_API=ollama` (défaut) : `POST /api/chat`, `"think": false` au premier niveau de la requête, schéma JSON dans `"format"`, `stream` faux, `options.num_ctx` (`IA_NUM_CTX`, 8192) et `options.temperature` (0,1 pour l'analyse et les emails, 0,6 pour la lettre). `keep_alive` (`IA_KEEP_ALIVE`, 10 min) est envoyé au premier niveau, où l'API d'Ollama le lit (pas dans `options`). `IA_API=openai` garde le format compatible OpenAI comme alternative. Jamais `tools` et `format` dans la même requête.

### D86. Aucun retrait silencieux, test de démarrage (complète D78)
- **Décision.** Un serveur qui refuse le schéma ou la coupure de la réflexion, ou qui renvoie un texte de réflexion malgré elle : erreur bloquante avec un message clair, jamais de nouvel essai sans le paramètre. Test de démarrage (requête courte, petit schéma, réponse qui doit être l'objet JSON tel quel sans texte de réflexion) avant le premier appel structuré de chaque modèle, au lancement de chaque analyse et dans `scripts/verifier_ia_locale.py`. Échec : arrêt avec le message, pas d'analyse dégradée. `IA_FORMAT_JSON` disparaît.

### D87. Contrôles en Python, pas confiés au modèle
- **Décision.** Score sans bornes dans le schéma (Ollama ignore minimum et maximum), ramené à 0..10 en Python. Emails : un appel par entreprise ; adresses retenues et « meilleur contact » contraints par des énumérations construites à partir des adresses trouvées dans la page (ou null), revérifiés en Python. Les règles d'éligibilité vérifiables en code restent en Python et ne sont pas demandées au modèle : type et nature de contrat (filtres France Travail du mode, alternance écartée en job et en stage, intitulés du stage), lieu (Île-de-France), niveau visé des offres LBA. Les dates des offres, texte libre, restent jugées par le modèle.

### D88. Validation d'office des emails avec garde-fous (point 1 du compte rendu, complète D81)
- **Décision.** Acceptée, seulement si le domaine de l'adresse est celui du site de l'entreprise, que ce site a été retenu parce que son domaine correspond au nom de l'entreprise (ni annuaire, ni sous-domaine d'hébergeur) et que le domaine n'est pas un fournisseur générique (free.fr, orange.fr, wanadoo.fr, sfr.fr, laposte.net, gmail.com, outlook, hotmail, yahoo, icloud, wix... ; sections `[fournisseurs_generiques]` et `[hebergeurs]` du fichier de règles). Sinon l'adresse est douteuse : IA ou validation manuelle. L'interface indique pour chaque adresse comment elle a été validée (règle, IA, à la main).

### D89. Envoi par adresse (point 2 du compte rendu)
- **Décision.** Validé : une entreprise part vers ses adresses validées, même s'il lui reste des adresses douteuses.

### D90. Avis négatif de l'IA visible (point 3 du compte rendu)
- **Décision.** Pas d'écart définitif invisible : l'adresse est gardée, jamais envoyée, affichée « écartée par l'IA » avec un bouton pour la valider quand même.

### D91. Limites avec l'IA, toute la file, mots-clés d'abord (point 4 du compte rendu, complète D80)
- **Décision.** Quand ANALYSE_IA est vrai : 30 offres par défaut par recherche et 30 analyses par lancement, plus une option « analyser toute la file » pour un lancement de nuit. La taille de la file en attente et le temps estimé pour la vider sont affichés. Les règles d'archivage par mots-clés passent avant l'IA. Sans IA, 100 offres par recherche (D20).

### D92. Autres points du rapport de la phase 7 : propositions gardées
- **Décision.** Points 2 à 9 et 13 à 15 du rapport validés tels que proposés : délai de 600 s sans nouvel essai après un délai dépassé, 5xx retentée une fois ; file des offres non analysées et non archivées, par date de publication ; archivage après analyse seulement pour une offre encore « nouvelle » ; bouton « Analyser » avec domaine et archivage complet ; identité retirée des prompts d'analyse, champs ramenés à 400 caractères, trois projets au plus ; prompt et trame par défaut du stage ; adresse nominative du domaine et fournisseur générique toujours douteux, 5 adresses au plus par entreprise ; revalidation sans relire le site ; `ANALYSE_IA=true` dans `.env.example`, script de vérification qui ignore `ANALYSE_IA=false` ; modèles `ministral-3:8b` et `ministral-3:3b` jusqu'à la comparaison du script. Le point 6 (score strict de 1 à 10) est remplacé par D87 (score ramené à 0..10 en Python).

### D93. Points 16 à 19 du rapport de la phase 7 : validés
- **Décision.** `keep_alive` envoyé au premier niveau de la requête, où l'API d'Ollama le lit ; temps pour vider la file estimé sur la moyenne des 50 dernières analyses du processus, 90 s par offre avant toute mesure ; test de démarrage refait à chaque redémarrage de l'application, une fois par modèle, sur la forme de la réponse seulement ; meilleur contact affiché seulement, l'envoi partant vers toutes les adresses validées.
- **En attente** : tableau de `scripts/verifier_ia_locale.py` et version d'Ollama, renvoyés par l'humain.

## Phase 7, comparaison avec un jugement humain (14 octobre 2026)

`scripts/verifier_ia_locale.py` lancé par l'humain avec `OLLAMA_IGPU_ENABLE=1` (Radeon 660M utilisée) : quatre modèles, dont `ministral-3:3b`, `ministral-3:8b` et `qwen3.5:9b`, passent le test de démarrage avec un JSON valide, environ 30 s par offre. Sur trois offres de stage jugées par l'humain pour un profil BUT2 de 10 semaines (février à avril) : O1 (Orange, 6 mois dès janvier 2027, Bac+5 ingénieur exigé), inéligible, notée 5 à 8 par les quatre modèles ; O2 (Bac+5 exigé), notée 7 et 9 par le 8b et le 9b.

### D94. Critères bloquants décidés en Python, plus par le modèle (complète D79 et D87)
- **Décision.** Le schéma de l'analyse ajoute des champs extraits de l'offre, sans jugement : `niveau_requis` (énumération bac, bac+2, bac+3, bac+4, bac+5, non_precise), `duree_mois` (nombre ou null), `date_debut_offre` (texte ou null), `alternance_seulement` (booléen). L'éligibilité qui en dépend est décidée en Python (`shared/eligibilite.py`) : niveau requis supérieur au niveau du profil d'au moins deux crans ; en mode stage, durée de l'offre supérieure à celle du profil de plus de 4 semaines, ou début de l'offre incompatible avec les dates du profil. Une offre inéligible a son score plafonné à 3, son verdict « inéligible » et la raison écrite (« Bac+5 exigé, profil Bac+2 », « 6 mois demandés, 10 semaines disponibles »). Une information non précisée ne rend jamais inéligible. Le prompt ne demande plus au modèle de juger le niveau ni les dates, et demande des notes étalées (8 à 10 réservés aux offres qui correspondent vraiment au profil et aux missions visées).
- **Niveau du profil.** Champ `niveau_etudes`, proposé désormais dans les trois modes ; vide, déduit de la formation quand c'est sans ambiguïté (BUT1 = bac, BUT2 = bac+2 en cours, BUT3 = bac+3) ; sinon le profil affiche un avertissement qui demande de le remplir.
- **Choix de mise en œuvre** (points 2 à 5 validés le 14 octobre 2026 ; point 1 remplacé par D95). En alternance, le niveau visé sert avant la formation quand `niveau_etudes` est vide ; Licence et Master sont lus comme le BUT (L1 = bac, L2 = bac+2, L3 = bac+3, M1 = bac+4, M2 = bac+5) ; deux niveaux différents dans la formation, ou « BTS » seul, sont ambigus. `alternance_seulement` rend inéligible en job et en stage. Mois de début sans année : non précisé ; début à date précise jusqu'à 7 jours avant le début du profil : accepté. Toute offre inéligible est archivée (« note basse »), quel que soit son score. La raison s'affiche en tête des points faibles (pas de nouvelle colonne en base). `scripts/verifier_ia_locale.py` affiche niveau requis, durée et raison d'inéligibilité.

### D95. Offre inéligible archivée « inéligible » (remplace le point 1 des choix de D94)
- **Décision.** Une offre inéligible (critère établi en Python ; depuis D99, jamais par le jugement du modèle) est archivée avec la raison distincte `ineligible`, et non plus `note_basse` (gardée pour l'archivage à la main et les offres déjà archivées). Son motif est visible sur la carte de l'offre (« Inéligible : Bac+5 exigé, profil Bac+2 » ; le cas « jugée inéligible par l'IA » est supprimé par D99), les archives ont un filtre « Inéligible », et un bouton « Remettre dans les offres actives » la désarchive.

### D96. Compétences, projets et expérience dans les trois modes, avertissement s'ils manquent
- **Constat.** Le profil du mode stage n'affichait ni compétences, ni projets, ni expérience, alors que les colonnes existent : l'IA jugeait les offres de stage sur la formation et les missions visées seulement.
- **Décision.** Les cartes « Compétences techniques » et « Projets » (même interface qu'en alternance) sont affichées dans les trois modes ; le stage a son champ « Expérience », le job gardait le sien. Le prompt d'analyse du stage cite niveau d'études, formation, missions visées, compétences, expérience et projets ; celui du job ajoute les projets ; la lettre cite les projets dans tous les modes. Si compétences, projets ou expérience sont vides, le profil l'indique : sans eux, l'IA juge à l'aveugle.
- **Conséquence.** Compétences et projets restent propres à chaque mode (une ligne de profil par mode) : à saisir aussi dans le profil stage et le profil job.

## Phase 7, résultats sur 8 offres de stage et test des lettres (14 octobre 2026)

### D97. Lettre : ministral-3:8b, première personne, rien d'inventé, texte brut
- **Constat.** Comparaison à l'aveugle (`--lettre`) : `ministral-3:8b` nettement le meilleur ; `qwen3.5:9b` écrit à la deuxième personne (« votre maîtrise de Linux vous permettrait »), `qwen3.5:4b` inverse les rôles (« Orange SA vous attire »), `ministral-3:3b` met des astérisques markdown et cite des outils absents de l'offre et du profil.
- **Décision.** `IA_MODELE_LETTRE=ministral-3:8b` (défaut inchangé). Le prompt de lettre impose la première personne (la personne candidate parle au recruteur), aucune mise en forme markdown, seulement des compétences et outils présents dans le profil ou l'offre, et pas de mot comme « expertise » pour un profil en formation. En Python, toute mise en forme markdown résiduelle est retirée (`generateur.sans_markdown`).

### D98. Valeurs extraites contrôlées contre le texte de l'offre, niveau exigé ou souhaité (complète D94)
- **Constat.** Sur 8 offres de stage : `duree_mois` vaut 2,5 pour presque toutes les offres et chez tous les modèles, c'est-à-dire la durée du profil (10 semaines), recopiée. « Étudiant(e) en informatique (école d'ingénieur, master ou équivalent) » (OHana) a été lu « Bac+5 exigé » et l'offre écartée, alors que c'est la plus adaptée. `qwen3.5:9b` a déclaré « Bac+5 exigé » quatre offres titrées « Ingénieur/e ... » dont le texte ne dit rien du niveau.
- **Décision.** Le prompt sépare nettement le profil et le texte de l'offre ; les champs extraits viennent uniquement du texte de l'offre, null ou non précisé sinon. En Python, chaque valeur est contrôlée contre la description (`controler_extraits`) : `duree_mois` gardée seulement si l'offre contient une durée correspondante (nombre suivi de mois ou semaines, à un demi-mois près ; les lignes « Expérience : » ajoutées par France Travail ne comptent pas) ; `niveau_requis` seulement si la description contient un indice correspondant (Bac+N, Master, M1, M2, école ou diplôme d'ingénieur, licence, bachelor, BTS, DUT, BUT en majuscules, bac) ; le mot « ingénieur » seul et l'intitulé du poste ne sont jamais des indices ; `date_debut_offre` seulement si le mois et l'année figurent dans l'offre. Sinon la valeur devient non précisée et ne peut pas rendre l'offre inéligible.
- **Exigence.** Nouveau champ `niveau_exigence` (exige, souhaite, non_precise). « ou équivalent », « idéalement », « de préférence », « souhaité », « apprécié », « un plus » près de l'indice de niveau donnent `souhaite`, même si le modèle a répondu `exige`. Seul `exige` rend inéligible ; `souhaite` baisse le score de 1 point (deux crans d'écart) ou 2 (davantage) et ajoute « Bac+5 souhaité, profil Bac+2 » aux points faibles. Cas testés : OHana souhaité, éligible ; MOSS (« dernière année d'école d'ingénieurs ou en Master 2 (Bac+5) ») exigé, inéligible ; quatre intitulés « Ingénieur/e ... » : non précisé. Le script affiche la colonne de l'exigence.

## Phase 7, résultats après D97 et D98 (14 octobre 2026)

Sur les 8 offres de stage : O1, O2 et O8 inéligibles pour de bonnes raisons, O3 éligible (8/10), plus aucun Bac+5 inventé.

### D99. Le modèle ne décide plus jamais de l'inéligibilité (complète D94, modifie D95)
- **Constat.** `ministral-3:3b` a déclaré inéligibles quatre offres sans aucune règle vérifiable, dont une qui correspond au profil : elle aurait été archivée à tort.
- **Décision.** Le schéma de l'analyse n'a plus de champ d'éligibilité, et le verdict déduit du score ne peut valoir qu'excellent, bon, moyen ou faible. Une offre n'est inéligible, et archivée « inéligible », que par les règles Python de `shared/eligibilite.py`. Le cas « jugée inéligible par l'IA » de D95 disparaît. Ce que le modèle juge encore (hors domaine, expérience exigée, poste senior, types de jobs à éviter) ne fait que baisser la note ; « Hors domaine » garde son archivage propre (raison `hors_domaine`, inchangée).

### D100. Niveau requis de secours lu par Python (complète D98)
- **Constat.** OHana (« école d'ingénieur, master ou équivalent ») ressort en `non_precise` chez les deux modèles retenus, alors qu'elle doit donner bac+5, souhaité.
- **Décision.** Si le modèle répond `non_precise` mais que la description contient un indice de niveau reconnu par le contrôle Python (Bac+N, Master, M2, école ou diplôme d'ingénieur...), le niveau et l'exigence détectés par Python sont utilisés (`niveau_detecte`), et la substitution est notée dans `extraits_ecartes`. Chaque indice vaut son niveau le plus haut (« Master » = bac+5) ; avec plusieurs indices (« BTS ou licence »), le plus bas, celui qui suffit. Exigence : souhaite si un marqueur (« ou équivalent »...) est proche d'un indice, exige sinon. De même, un niveau donné par le modèle avec une exigence `non_precise` devient exigé, sauf marqueur de souhait.

### D101. Modèles par défaut : ministral-3:3b pour l'analyse et les emails, ministral-3:8b pour la lettre (complète D77)
- **Décision.** `IA_MODELE_ANALYSE=ministral-3:3b`, `IA_MODELE_LETTRE=ministral-3:8b`, `IA_MODELE_EXTRACTION=ministral-3:3b`, dans `shared/config.py`, `.env.example` et le README.
- **Mesures** (`scripts/verifier_ia_locale.py`, machine de l'humain, 12 Go de RAM, octobre 2026). Sur processeur : `ministral-3:8b` lit 27 tokens/s et écrit 7 tokens/s (une à deux minutes par offre), `ministral-3:3b` lit 57 et écrit 13 tokens/s. Avec `OLLAMA_IGPU_ENABLE=1`, la Radeon 660M est utilisée (`qwen3.5:9b` à 100 % sur le GPU) : environ 30 s par offre. Les quatre modèles essayés (`ministral-3:3b`, `ministral-3:8b`, `qwen3.5:4b`, `qwen3.5:9b`) passent le test de démarrage avec un JSON valide. Analyse : avant D94, les quatre notaient 5 à 9 des offres de stage inéligibles et divergeaient fortement (O2 : 2, 0, 7 et 9) ; après D94, D97 à D100, sur 8 offres de stage, O1, O2 et O8 sont inéligibles pour de bonnes raisons et O3 éligible (8/10), sans Bac+5 inventé ; les critères bloquants ne dépendant plus du modèle, le plus rapide suffit pour noter et recopier. Lettre, comparaison à l'aveugle : `ministral-3:8b` nettement le meilleur ; `qwen3.5:9b` écrit à la deuxième personne, `qwen3.5:4b` inverse les rôles, `ministral-3:3b` met du markdown et cite des outils absents (D97).
- **À reconsidérer** si une prochaine comparaison humaine montre des notes de `ministral-3:3b` trop éloignées du jugement humain sur les offres éligibles.

## Phase 7, retour de recette sur l'analyse (14 octobre 2026)

### D102. Le hors domaine jugé par le modèle n'archive plus (suite de D99)
- **Constat.** « Stage Ingénieur/e Système » a été archivée hors domaine alors que c'est de l'informatique. Une offre archivée à tort est une erreur invisible ; une offre mal notée ne l'est pas.
- **Décision.** Un domaine « Hors domaine » répondu par le modèle ne fait plus que baisser la note, comme ses autres critères ; il reste affiché comme catégorie de l'offre. Archivent automatiquement les seules règles Python : l'éligibilité de `shared/eligibilite.py`, et l'archivage par mots-clés déjà en place (public réservé, école ou CFA, stage ; D12, D20, D74). La raison `hors_domaine` reste disponible pour l'archivage à la main.

### D103. Niveau « exigé » seulement avec un marqueur explicite (corrige D100 et D98)
- **Décision.** Même principe que D102 : un niveau détecté sans mot d'exigence explicite vaut « souhaite », pas « exige ». L'exigence est décidée en Python à partir du texte, jamais par le modèle seul : « exige » seulement si un marqueur clair (exigé, obligatoire, impératif, impérativement, requis, indispensable) est proche de l'indice de niveau et qu'aucun marqueur de souhait (« ou équivalent », « idéalement »...) ne l'adoucit. Seul « exige » rend inéligible ; « souhaite » baisse la note de 1 à 2 points (D98).
- **Conséquence acceptée.** MOSS (« dernière année d'école d'ingénieurs ou en Master 2 (Bac+5) », sans marqueur d'exigence) devient éligible, avec une note baissée de 2 points.

### D104. Points forts tirés du profil seulement
- **Constat.** `ministral-3:3b` attribue à la candidate des compétences absentes de son profil (« C/C++/Qt », « VoIP ») dans les points forts.
- **Décision.** Le prompt d'analyse précise qu'un point fort ne cite que des compétences, projets ou expériences écrits dans le profil, jamais une compétence demandée par l'offre que le profil ne cite pas ; si rien ne correspond, il le dit (« Aucune compétence du profil ne correspond à l'offre »). Pas de contrôle Python : un test vérifie le prompt construit.

### D105. « J'ai postulé » sur les offres : le statut « envoye » existant, une seule notion de « postulé »
- **Constat.** Une offre n'avait qu'une action, l'archivage. Les statuts existaient déjà : `nouveau`, `en_cours` (lettre générée), `envoye`, `reponse`, `entretien`, `refus` (page « Mes candidatures »), `archive` ; et la colonne `date_candidature` depuis la migration 0001. L'application n'envoie aucun mail pour une offre : seules les candidatures spontanées partent par l'envoyeur, sur les entreprises (`entreprises_modes.mail_envoye`, une autre notion, celle d'un mail envoyé).
- **Décision.** Pas de nouveau statut ni de migration : « postulée » est le statut `envoye`, affiché « Postulée », avec `date_candidature`. Sur l'offre : bouton « J'ai postulé » avec la date du jour (heure de Paris), modifiable, date future refusée ; « Changer la date » et « Annuler la candidature » (retour à `nouveau`, date effacée) ; une offre en entretien, réponse ou refus garde son suivi quand on change la date. Postuler sur une offre archivée la désarchive. « Désarchiver » (« Remettre dans les offres actives » pour une offre inéligible) existait déjà. Page Offres : filtre « Toutes les offres / À traiter / Postulées », les postulées triées par date de candidature, la plus récente d'abord ; le compteur « À postuler » ne compte plus les offres postulées. Isolation par utilisateur et par mode, comme les autres routes.

### D106. Lettre : lettre type de la personne, l'IA n'écrit que le paragraphe personnalisé (remplace D82)
- **Décision.** La candidate ne veut plus de lettre générée en entier. Elle écrit sa lettre type dans le profil (section « Lettre de motivation type », désormais dans les trois modes, une par mode ; bouton « Partir d'un exemple »). Balises : `{entreprise}`, `{poste}`, `{date}` et `{contact_entreprise}` (bloc destinataire : entreprise puis lieu), remplacées en Python ; `{paragraphe}`, obligatoire, rédigé par `IA_MODELE_LETTRE`. `{paragraphe_entreprise}`, ancien nom, reste accepté, comme les lettres types déjà écrites. Le paragraphe : 3 à 5 phrases à la première personne sur ce qui l'attire dans cette entreprise et ce poste et le lien avec un élément réel de son profil, appuyé sur le texte de l'offre, sans formule de politesse, sans redire la lettre type (qui est fournie au modèle sans ses balises), sans markdown, sans tiret cadratin ni esperluette (retirés aussi en Python), sans le mot « expertise ».
- **Interface.** « Préparer la lettre » rédige le paragraphe, affiché et modifiable ; « Régénérer le paragraphe » ; « Insérer dans ma lettre type » assemble la lettre en Python et l'enregistre (une offre « nouvelle » passe « en cours », une offre postulée garde son statut). Sans IA, le paragraphe s'écrit à la main et s'insère de même. Sans lettre type, ou sans `{paragraphe}` : message clair qui renvoie au profil, aucune génération complète en secours. Routes `POST /api/lettre/paragraphe` (rien d'enregistré) et `POST /api/lettre/assembler`, à la place de `/api/generer_lettre`.
- **Script.** `scripts/verifier_ia_locale.py --lettre` compare à l'aveugle ce paragraphe, avec la lettre type du profil (sinon l'exemple du mode, signalé).

## Phase 7, retour de recette sur D105 et D106 (14 octobre 2026)

### D107. Un seul tableau de suivi par mode : offres postulées et spontanées envoyées (complète D105)
- **Constat.** Deux tableaux coexistaient : « Mes candidatures » filtrait en mémoire les offres déjà chargées par la page Offres (statuts envoye à refus), « Spontanées envoyées » lisait les entreprises par `/api/spontanees/suivi`, avec ses propres statuts (à relancer, bounce). Le premier n'était recalculé qu'au rechargement complet de la page : une offre marquée « J'ai postulé » n'y apparaissait pas tout de suite, et les spontanées n'y figuraient jamais.
- **Décision.** Une seule page « Candidatures » par mode, lue par `GET /api/suivi` : chaque ligne vient de sa table d'origine (candidatures pour une offre, entreprises_modes pour une spontanée), rien n'est recopié. Colonnes : entreprise, poste, type (offre ou spontanée), date de candidature, statut, lien vers l'offre ou le site et contact. Statuts existants repris pour les deux types : envoye (« Postulée » pour une offre, « Envoyée » pour une spontanée), a_relancer, reponse, entretien, refus, et bounce pour les spontanées seulement ; « À relancer » est calculé pour les deux après 7 jours sans changement. Le statut se change depuis le tableau (`POST /api/suivi/statut`), écrit dans la table d'origine. Le tableau se met à jour dès « J'ai postulé » ou son annulation. La page « Spontanées envoyées » disparaît (son ancienne adresse ouvre la nouvelle) ; ses routes restent pour compatibilité.

### D108. Entreprise inconnue : balises laissées visibles dans la lettre, à compléter (complète D106)
- **Décision.** Si le nom de l'entreprise de l'offre vaut « Inconnue » (ou est vide, ou une autre valeur de masquage de France Travail), `{entreprise}` et `{contact_entreprise}` ne sont pas remplacées : elles restent dans la lettre assemblée. La fenêtre de la lettre les surligne dans un aperçu, avec le message « Nom de l'entreprise inconnu, à compléter », et l'aperçu suit la saisie jusqu'à ce qu'elles soient remplacées. La formule « À l'attention du service recrutement » n'est plus mise d'office.

### D109. Paragraphe personnalisé : court, à la première personne, sans rien redire de la lettre type (complète D106)
- **Constat.** Sur l'offre IPv6, le paragraphe était impersonnel (« correspondent aux intérêts portés vers », « renforcent une capacité »), reprenait Arch et le Chasseur, déjà dans la lettre type, et inventait des liens.
- **Décision.** Le modèle reçoit la lettre type entière, sans ses balises, avec la consigne de ne citer aucun fait, projet ou expérience qui y figure déjà. Paragraphe de 2 ou 3 phrases, 60 mots au plus, à la première personne (je, me, mon) ; tournures impersonnelles interdites. Contenu : ce qui attire la personne précisément dans cette mission ou cette entreprise, d'après le texte de l'offre, et pourquoi cela rejoint ce qu'elle vise (missions visées en stage, types de jobs en job, domaines et ce que la formation apporte en alternance) ; pas de liste de compétences ; aucun intérêt ni compétence absents du profil.
- **Contrôle Python.** Au-delà de 80 mots, le paragraphe est redemandé une fois ; encore trop long, il est gardé avec un avertissement affiché dans la fenêtre de la lettre. `scripts/verifier_ia_locale.py --lettre` affiche le nombre de mots de chaque paragraphe et le dépassement.

### D110. Une candidature n'est suivie que dans Candidatures (complète D105 et D107)
- **Décision.** Une offre postulée sort de la page Offres, qui n'affiche plus que les offres à traiter (nouveau, en cours), compteurs compris ; le filtre « À traiter / Postulées » de D105 est retiré. Date de candidature et « Annuler » se font dans le tableau Candidatures ; annuler remet l'offre dans la page Offres. Même logique pour les spontanées : la liste de la page Spontanées ne montre plus que les entreprises pas encore envoyées (filtre « Envoyés » retiré), les envoyées ne sont plus que dans le tableau.

### D111. Couleur du statut sur le menu fermé seulement
- **Décision.** Dans le tableau Candidatures, la couleur du statut (fond, bordure, texte) ne s'applique qu'au menu fermé ; les options de la liste déroulante gardent le texte et le fond neutres de l'application. L'application n'a pas de thème sombre : rien d'autre à vérifier.


## Phase 8, bascule NAF 2025 (12 novembre 2026)

### D112. Code NAF des entreprises dans les deux nomenclatures (complète D49 et D50)
- **Constat.** Seul le code de la période de l'établissement (`activitePrincipaleEtablissement`, en NAF rév. 2) était enregistré, même pour une recherche en NAF 2025 ; une entreprise trouvée avant le 1er janvier 2027 n'aurait eu aucun code NAF 2025.
- **Décision.** Deux colonnes `entreprises.naf_rev2` et `entreprises.naf_2025` (migration 0014), remplies quelle que soit la nomenclature active. Sirene : code de la période et `activitePrincipaleNAF25Etablissement`, à défaut ceux de l'unité légale. Les deux nomenclatures n'ont aucun code en commun : chaque code se classe par la table de l'INSEE, ce qui marche aussi quand la période passera en NAF 2025. Un code manquant est déduit de l'autre seulement quand la table n'en donne qu'un ; sinon il reste vide. LBA : « 6201Z » lu comme 62.01Z. Une entreprise déjà en base que Sirene ou LBA retrouve voit ses codes manquants complétés. `secteur` et `extra.code_naf` gardent le code brut de la source.
- **Entreprises existantes.** Migration 0014 : `naf_rev2` tiré de `secteur` ou de `extra.code_naf`, `naf_2025` de la table quand la cible est unique ; vide pour une correspondance multiple, jusqu'à ce que Sirene retrouve l'entreprise. Migration lancée par l'humain après sauvegarde de la base.

### D113. Repli si l'API refuse la variable NAF 2025 (complète D50 et D54)
- **Constat.** Rien n'est vérifié pour l'après-bascule : `activitePrincipaleUniteLegale` portera sans doute les codes NAF 2025, et `activitePrincipaleNAF25UniteLegale` pourrait disparaître.
- **Décision.** Une recherche en NAF 2025 refusée par l'API (400) est refaite une fois avec la variable de repli (`VARIABLE_NAF_REPLI` de `parametres_sirene.py` : `activitePrincipaleUniteLegale`), avec les mêmes codes NAF 2025. Acceptée, elle sert aux recherches suivantes du lancement ; refusée aussi, la recherche est abandonnée comme toute recherche en erreur. Le journal donne la variable du plan, le refus, le repli et, dans le bilan, les variables employées.
- **Vérification.** `scripts/verifier_sirene.py`, section 7 : sur 100 sièges de Paris sans filtre d'activité, valeurs de `nomenclatureActivitePrincipaleUniteLegale` et nomenclature réelle des codes de `activitePrincipaleUniteLegale` et de la période (classés par la table de l'INSEE), puis la variable de repli avec 62.10Y. Si la variable NAF25 ne filtre plus et que le repli filtre, le script propose le repli dans `VARIABLE_NAF`. À relancer par l'humain après le 1er janvier 2027.

### D114. NOMENCLATURE_NAF documentée dans `.env.example`
- **Décision.** `NOMENCLATURE_NAF=` est livrée vide dans `.env.example`, avec ce que veut dire chaque valeur : vide, la nomenclature suit la date (bascule au 1er janvier 2027, heure de Paris, D50) ; `NAFRev2` ou `NAF2025` la forcent ; une valeur inconnue est ignorée. Le forçage sert à essayer la NAF 2025 avant la bascule ou à revenir en arrière après ; les deux codes des entreprises (D112) sont enregistrés dans tous les cas.

### D115. Table de correspondance INSEE : édition d'octobre 2026 (complète D49)
- **Décision.** `docs/referentiels/insee/correspondance_naf_rev2_naf2025.csv` vient de l'édition d'octobre 2026 (« TABLE COMPLETE - octobre 2026 », modifiée le 27 octobre 2026), convertie au format de l'édition de janvier : six colonnes, espaces et retours à la ligne ramenés à un espace, ligne sans code NAF rév. 2 écartée (46.89Y, « pas de correspondance déterminée »). 1241 lignes au lieu de 1223 ; aucun code créé ni supprimé dans l'une ou l'autre nomenclature ; 22 correspondances ajoutées, 4 retirées, toutes hors des codes de la correspondance.
- **Correspondance (M18, C15, exclusions).** Aucune cible ni aucun type ne change ; codes retenus inchangés. Intitulé NAF 2025 de 68.32G et 66.19G (« détentrices de » devient « support de ») mis à jour. 61.90Z : la fourniture d'un accès téléphonique et internet dans des installations ouvertes au public passe de 61.90Y à 61.20Y, après les 200 caractères gardés du contenu ; noté dans la note de l'entrée. Les codes NAF 2025 des secteurs choisis par division (D57) sont identiques.

### D116. Repli si la variable NAF 2025 est acceptée mais vide (complète D113)
- **Constat.** Après la bascule, `activitePrincipaleNAF25UniteLegale` pourrait rester acceptée mais ne plus être remplie : pas de refus (400), donc pas de repli D113, et toutes les recherches à 0.
- **Décision.** En NAF 2025, une recherche avec la variable NAF25 qui réussit avec 0 résultat au total est refaite une fois avec la variable de repli (`activitePrincipaleUniteLegale`) et les mêmes codes. Le repli trouve des résultats : il sert pour le reste du lancement, avec au journal « variable NAF25 vide, repli utilisé » et les deux totaux. Les deux à 0 (ou le repli refusé) : le 0 est gardé, sans erreur, avec une ligne au journal. Dès qu'une recherche avec la variable NAF25 a donné des résultats dans le lancement, la variable est remplie et un 0 n'est plus mis en doute (pas de requête de plus).

## Phase 9, copie de profil entre modes (12 novembre 2026)

### D117. Copie de sections du profil depuis un autre mode : sections et règles
- **Constat.** Chaque mode a sa ligne dans `profils`, avec toutes les colonnes ; la page Profil n'en montre qu'une partie selon le mode. Deux colonnes changent de sens : `langues` est « Langues » en alternance et « Atouts / compétences » en job (absente en stage) ; `niveau_etudes` est « actuel » en alternance et en stage, « obtenu » en job. `portfolio` n'est affiché qu'en stage.
- **Sections copiables** (`shared/copie_profil.py`), chacune limitée aux champs affichés avec le même sens dans les deux modes : identité (prénom, nom, email, téléphone, ville), liens (LinkedIn, GitHub), formation et niveau d'études actuel (entre alternance et stage seulement), expérience, compétences, projets, lettre type, email de candidature spontanée (objet et message).
- **Jamais copiés.** Propres au mode : critères de recherche (domaines, filtres, réglages des spontanées), dates, établissement et missions du stage, niveau visé, ce que la formation apporte, critères à éviter, champs du job, analyse automatique. Sens différent : langues, niveau d'études du job. Portfolio : affiché dans un seul mode.
- **Aperçu.** Pour chaque section, valeur actuelle (mode de la page) et valeur copiée, champ par champ. Une section remplie et différente dans le mode cible doit être nommée dans `ecraser`, sinon la copie est refusée sans rien écrire ; une section identique ne demande rien. Email : une balise inconnue du mode cible ({date_debut} du stage vers l'alternance) rend la section impossible à copier, avec le message de `verifier_balises`.
- **Isolation.** Le mode de la page est la cible, la source un autre mode ; les deux profils sont lus par l'utilisateur de la session, aucun identifiant n'est reçu. Copie en une transaction : tout ou rien. Routes `GET /api/profil/copie/sections`, `POST /api/profil/copie/apercu`, `POST /api/profil/copie`.

### D118. Pièces jointes copiées par référence partagée (complète D117)
- **Constat.** Les pièces jointes sont stockées par mode (`profils.pieces_jointes`, liste de {nom, fichier}), mais les fichiers sont déjà faits pour être partagés : un envoi écrit toujours un fichier neuf au nom unique (jamais un fichier existant réécrit), et un fichier n'est effacé du disque que quand plus aucun mode de l'utilisateur ne le référence (`fichiers_references`, bug 9).
- **Décision.** La copie met dans le mode cible les mêmes références que dans la source, sans dupliquer les fichiers. C'est le plus sûr : rien ne peut diverger ni rester orphelin. Supprimer la pièce dans un mode la laisse dans l'autre, et la remplacer dans un mode écrit un nouveau fichier sans toucher à l'autre. Une duplication aurait doublé le disque et ajouté une écriture de fichier qui peut échouer à moitié, sans rien protéger de plus.
- **Écrasement.** Comme les autres sections : la liste du mode cible est remplacée, après confirmation si elle était remplie. Les fichiers qu'elle seule référençait sont effacés du disque après la copie ; ceux encore utilisés par un autre mode restent.

### D119. Interface « Copier depuis un autre mode » (complète D117 et D118)
- **Décision.** Sur la page Profil des trois modes, un bouton « Copier depuis un autre mode » dans le bandeau d'accueil ouvre une fenêtre en trois étapes : mode source (les deux autres modes), sections copiables de ce mode vers celui de la page (cases), puis aperçu. Une source sans profil enregistré le dit et ne propose rien.
- **Aperçu.** Une carte par section, champ par champ : valeur actuelle et valeur copiée côte à côte (l'une sous l'autre sur téléphone). Une section déjà remplie ici et différente porte « déjà rempli ici : sera écrasé » et une case « Remplacer ce qui est rempli ici par la valeur copiée » : « Copier » reste désactivé tant qu'une de ces cases n'est pas cochée, et le pied de la fenêtre dit lesquelles manquent. Une section identique porte « identique : rien ne change ». Une section impossible (balise de l'email inconnue du mode) est en rouge avec le message, et n'est pas envoyée.
- **Après la copie.** La fenêtre se ferme, le profil est rechargé depuis la base et la barre d'enregistrement affiche les sections copiées. La fenêtre prévient que des modifications pas encore enregistrées sur la page seront remplacées.

### D120. Portfolio dans la carte Identité, copié avec les liens (complète D117)
- **Décision.** Le champ portfolio quitte la carte « Ton stage » pour la carte Identité, commune aux trois modes, après GitHub. La section « Liens » de la copie entre modes devient « LinkedIn, GitHub, portfolio ».
- **Données.** Aucune migration ni reprise : `profils.portfolio` existe déjà sur la ligne de chaque mode. La valeur du profil de stage reste sur sa ligne et s'affiche au même endroit qu'avant pour le stage, dans la carte Identité ; en alternance et en job le champ est vide jusqu'à saisie ou copie.
- **Inchangé.** La balise `{portfolio}` de l'email de candidature spontanée reste propre au mode stage (D74 et suivantes) : l'étendre aux autres modes serait une décision à part.

### D121. Copie refusée tant que le profil a des modifications non enregistrées (remplace le rappel de D119)
- **Constat.** La copie recharge le profil depuis la base : une saisie pas encore enregistrée était perdue, avec un simple rappel dans la fenêtre.
- **Décision.** Au chargement et après chaque enregistrement réussi, la page garde ce que « Enregistrer » enverrait (tous les champs du mode, compétences, projets, domaines, options de recherche). Au clic sur « Copier depuis un autre mode », si le formulaire diffère, la fenêtre ne s'ouvre pas : un message « Enregistre d'abord tes modifications » s'affiche sous le bouton, avec « Enregistrer puis copier » et « Annuler ». « Enregistrer puis copier » enregistre comme le bouton habituel (mêmes contrôles) et n'ouvre la fenêtre que si l'enregistrement a réussi ; sinon le message dit que l'enregistrement est impossible. Pièces jointes et compte d'envoi, enregistrés dès leur saisie, ne comptent pas.

## Phase 10, compte et Paramètres (12 novembre 2026)

### D122. Page Paramètres : mot de passe, email de connexion, compte d'envoi
- **Page.** « Paramètres » dans le menu « Mon compte », sous Profil, la même dans les trois modes (aucun paramètre « mode » lu par ses routes). Trois cartes : email de connexion, mot de passe, compte d'envoi.
- **Mot de passe.** Ancien mot de passe obligatoire, nouveau selon les règles de l'inscription (`verifier_nouveau_mot_de_passe`, 10 caractères minimum), confirmation identique, différent de l'actuel. `POST /api/compte/mot_de_passe`.
- **Autres sessions déconnectées.** La session est un cookie signé, sans état côté serveur. Le cookie porte désormais, avec l'id, une empreinte du mot de passe : HMAC par SECRET_KEY du hash, jamais le hash (le cookie est lisible). Une session dont l'empreinte ne correspond plus est fermée à la requête suivante. Changer le mot de passe rouvre la session courante avec la nouvelle empreinte : elle reste ouverte, toutes les autres sont fermées. Sans migration. Conséquence : les sessions ouvertes avant cette version n'ont pas d'empreinte et sont fermées une fois (chacun se reconnecte une fois).
- **Email de connexion.** Mot de passe obligatoire, format vérifié, mis en minuscules, refusé s'il est déjà pris. `POST /api/compte/email`. L'email de contact des profils et l'adresse du compte d'envoi ne changent pas.
- **Compte d'envoi.** Sa carte quitte le Profil pour Paramètres ; mêmes champs, mêmes routes `/api/compte_envoi/*`. Le chiffrement Fernet n'est pas touché : sa clé est `CLE_CHIFFREMENT`, globale, indépendante de l'email et du mot de passe de connexion. Les messages qui renvoyaient à « Profil, section Compte d'envoi » renvoient à Paramètres.

### D123. Mot de passe oublié, version locale : mot de passe temporaire donné par l'administratrice
- **Script.** `scripts/reinitialiser_mot_de_passe.py <email>`, lancé par l'administratrice sur la base de DATABASE_URL, avec confirmation (`--oui` pour s'en passer). Il tire un mot de passe temporaire aléatoire (`secrets`, 4 groupes de 4 caractères sans 0/O/1/l/I, environ 92 bits), enregistre son hash, met `users.mot_de_passe_temporaire` à vrai et l'affiche une seule fois à l'écran. Il n'est écrit nulle part ailleurs : ni journal, ni fichier ; perdu, on relance le script. Le hash change : toutes les sessions du compte sont fermées (D122).
- **Connexion suivante.** Avec le mot de passe temporaire, la connexion mène à `/mot-de-passe-temporaire` : temporaire, nouveau mot de passe (règles de l'inscription), confirmation. Tant que ce n'est pas fait, toute page de l'espace y redirige et toute route `/api/` répond 403. Une fois changé, l'indicateur repasse à faux et la session continue.
- **Page de connexion.** Lien « Mot de passe oublié ? » vers une page qui dit de contacter l'administratrice.
- **Migration 0015** (`users.mot_de_passe_temporaire`, faux pour les comptes existants), à lancer par l'humain après sauvegarde. `ADD COLUMN` direct, sans `batch_alter_table` : sur SQLite, la recréation de `users` effaçait en cascade profils, candidatures et entreprises (constaté par le test de la migration 0002 jusqu'à head, corrigé avant tout commit). La migration 0014 déjà lancée a été vérifiée sur une base de test : `entreprises_modes` intacte.

### D124. À préparer pour l'hébergement : lien de réinitialisation par email (non codé)
- **Aujourd'hui.** App en local, 3 comptes, pas d'adresse d'envoi propre à l'app : le mot de passe oublié passe par l'administratrice (D123). Les comptes d'envoi SMTP sont ceux des utilisateurs, pour leurs candidatures : jamais pour des mails de l'app.
- **Adresse d'envoi de l'app.** Un compte SMTP ou un service transactionnel propre à l'app (`noreply@<domaine>`), configuré dans le `.env` (hôte, port, identifiant, mot de passe), avec SPF, DKIM et DMARC sur le domaine pour ne pas finir en indésirables. Distinct des comptes d'envoi des utilisateurs.
- **URL publique.** Une variable `URL_PUBLIQUE` (https obligatoire, `COOKIE_SECURE=true`) pour construire le lien ; jamais déduite de l'en-tête Host de la requête (empoisonnement du lien).
- **Jeton.** Aléatoire (`secrets.token_urlsafe(32)`), à usage unique, valable 30 minutes. Table dédiée (user_id, empreinte SHA-256 du jeton, expire_le, utilise_le) : seul le hash est stocké, le jeton n'apparaît que dans le mail. Une nouvelle demande invalide les jetons précédents du compte ; un changement de mot de passe aussi. Jeton expiré, déjà utilisé ou inconnu : même message neutre.
- **Demande.** Page « Mot de passe oublié » avec un champ email ; réponse identique que le compte existe ou non (pas de révélation des comptes), délai constant ; limite de demandes par adresse et par IP (par exemple 3 par heure).
- **Réinitialisation.** Le lien ouvre une page qui demande le nouveau mot de passe (règles de l'inscription) ; à l'enregistrement : hash mis à jour, jeton consommé, toutes les sessions fermées (empreinte, D122), `mot_de_passe_temporaire` à faux. Mail de notification « ton mot de passe a été changé » à l'adresse du compte.
- **Journaux.** Ni jeton, ni lien, ni mot de passe dans les logs ; seulement « demande pour le compte n », « réinitialisation faite pour le compte n ».
- **Le script de D123 reste** comme recours de l'administratrice.

### D125. Balise {portfolio} dans les emails et les lettres des trois modes (complète D120)
- **Emails.** `{portfolio}` passe des balises du stage aux balises communes : objet et message du mail de candidature spontanée, dans les trois modes. Comme toute balise du mail, vide dans le profil, elle bloque l'envoi avant le premier mail, avec le message qui renvoie au profil. Les autres balises du stage (dates, durée, établissement, formation, missions) restent propres au stage.
- **Lettres.** `{portfolio}` rejoint les balises de la lettre type (contrôle côté serveur et côté page), remplacée par le portfolio de la carte Identité. Vide : la balise reste dans la lettre assemblée, surlignée avec « Portfolio vide dans le profil (carte Identité), à compléter », comme l'entreprise inconnue (D108) ; la lettre n'est pas bloquée, la personne la complète avant le PDF.
- **Aides du profil** (lettre type, email) mises à jour.

## Phase 11, candidature via La Bonne Alternance (12 novembre 2026)

### D126. Pas d'API de candidature LBA : pages de candidature du site
- **Décision.** L'API de candidature de La Bonne Alternance (jobApply, api.apprentissage.beta.gouv.fr) n'est pas utilisée : l'accès en production demande une habilitation, la documentation exclut l'usage individuel ou personnel, et elle ne couvre que les offres publiées. Les candidatures passent par les pages du site labonnealternance.apprentissage.beta.gouv.fr, ouvertes par la personne dans son navigateur ; l'app ne soumet rien elle-même.
- **Remplace** la proposition de SPEC_SOURCES section 3 (« LBA propose une API qui transmet directement une candidature »), et l'identifiant `apply.recipient_id` reste noté sans servir à un envoi.

### D127. Vérifier quelles pages LBA ont un formulaire de candidature
- **Constat.** Les trois pages d'entreprises connues (WETRADELOCAL, GRANITE, LEHIBOU CYBERSECURITY, `apply.url` fourni par l'API) mènent à la bonne entreprise mais affichent « Nous n'avons pas de contact pour cette entreprise » : aucun formulaire. `apply.recipient_id` n'est présent que pour 772 entreprises sur 4148 (vérification du 9 octobre 2026). Hypothèse : seules celles-là ont un formulaire.
- **Décision.** `scripts/verifier_lba.py`, section 9, sort 3 pages d'entreprises avec `apply.recipient_id` et 3 sans, et jusqu'à 3 `apply.url` d'offres par partenaire (lues dans les réponses déjà reçues, aucune requête de plus), avec le nombre d'offres sans `apply.url`. L'humain les ouvre ; si l'hypothèse est contredite, les règles des boutons (D129) sont ajustées.

### D128. Jamais de lien LBA construit au hasard (point 5)
- **Constat.** Sans `apply.url`, le scraper construisait pour une offre `…/emploi/<identifiant>`, format jamais observé. Pour les entreprises, l'API fournit `apply.url` dans 4148 cas sur 4148, au format `/emploi/recruteurs_lba/<SIRET>/<slug>` ; ouverte avec un slug quelconque, la page montre la même entreprise : elle ne dépend que du SIRET.
- **Décision.** `shared/lba.py` décide seul. Offre : page de candidature seulement si elle vient de LBA et que son `apply.url` (gardée dans `lien`) est une page `https://labonnealternance.apprentissage.beta.gouv.fr/emploi/<type>/<identifiant>[/<slug>]` ; une `apply.url` de partenaire hors du site n'en est pas une. Plus de repli : sans `apply.url`, l'offre n'a pas de lien. Les liens inventés déjà en base (`/emploi/<id>`, un seul segment) ne sont plus renvoyés à la page (masqués à la lecture, sans migration). Entreprise trouvée par LBA : son `apply.url` si elle a ce format et le même SIRET, sinon la page construite d'après ce format à partir d'un SIRET valide de 14 chiffres ; sans SIRET valide, rien.

### D129. Boutons « Postuler sur La Bonne Alternance » (point 2)
- **Offres.** Une offre LBA dont la page de candidature est connue (D128) porte « Postuler sur La Bonne Alternance », qui ouvre cette page dans un nouvel onglet, dans le bloc où se trouve « J'ai postulé ». L'API renvoie `page_lba` (vide sinon). Offre de partenaire hors du site LBA : seulement le lien habituel « Voir l'offre ».
- **Entreprises des spontanées** trouvées par LBA, selon la réponse de l'humain à D127 (option 1) : « Postuler sur La Bonne Alternance » seulement si LBA a un contact (`apply.recipient_id`, gardé dans `extra.lba.candidature_id`), car c'est la condition supposée du formulaire ; sinon un simple lien « Voir sur La Bonne Alternance » (page d'information, « pas de contact »). L'API renvoie `lba` : {url, formulaire}, ou rien pour une entreprise que LBA n'a pas trouvée ou sans URL déterminable.
- **À ajuster** si la vérification de D127 contredit l'hypothèse.

### D130. « J'ai postulé » à côté du bouton La Bonne Alternance (point 3)
- **Offres.** « Postuler sur La Bonne Alternance » est placé dans le bloc qui porte déjà la date et « J'ai postulé » (D105) : au retour, l'offre passe « Postulée » à la date choisie (aujourd'hui par défaut), comme toute offre.
- **Entreprises.** À côté du bouton, une date (aujourd'hui par défaut, jamais dans le futur) et « J'ai postulé » (`POST /api/spontanees/postule_lba`) : l'entreprise passe « Envoyée » dans le mode, sans email ni destinataire, avec la note fixe « Candidature sur La Bonne Alternance » (`mail_note`, sans migration). Elle quitte la liste des spontanées à traiter et entre dans le tableau Candidatures, avec la page LBA comme lien et « La Bonne Alternance » comme contact. Refusé pour une entreprise d'un autre utilisateur, déjà envoyée, ou sans formulaire LBA (D129). L'envoyeur ne la contacte plus (déjà envoyée).
- **Pas d'annulation** depuis la liste pour l'instant : le statut se change dans le tableau Candidatures.

### D131. Entreprises LBA sans email : candidature par la page LBA, plus « bloquées » (point 4)
- **Constat.** Une entreprise sans email portait « non trouvé » et « ignoré », et la liste n'affichait que les 30 premières entreprises non envoyées : une entreprise LBA arrivée après pouvait ne jamais apparaître.
- **Décision.** Une entreprise sans email dont la page LBA a un formulaire (D129) porte le statut « à postuler sur LBA » et « pas d'email : via LBA » dans la colonne email, avec le bouton et « J'ai postulé » (D130). Elle est toujours listée, après les 30 premières (au plus 30 de plus), et un filtre « À postuler sur LBA » les isole ; l'API donne leur nombre (`a_postuler_lba`). Sans formulaire LBA, rien ne change : « ignoré » et un simple lien « Voir sur La Bonne Alternance ».
- **Au passage.** Le bandeau d'aide des spontanées renvoie au compte d'envoi dans Paramètres (oubli de D122).

## Phase 12, audit (12 novembre 2026)

### D132. Lot 1 de l'audit : liens sûrs, descente de 0014, journal de France Travail
- **Liens externes (bloquant B1).** Le lien d'une offre (`origineOffre.urlOrigine` de France Travail, `apply.url` de LBA) arrivait tel quel dans un `href` : un lien `javascript:` reçu d'une API s'exécutait au clic (vérifié dans Chrome pendant l'audit). Désormais seuls les liens http(s) sont gardés : `shared/liens.py` (`lien_http`) à la récupération (France Travail : repli sur la page de l'offre, LBA : pas de lien), à la lecture des offres déjà en base, et pour le site d'une entreprise dans le suivi ; la page vérifie encore (`lienSur` de `api.js`) et échappe le lien. Le nom d'une pièce jointe est échappé dans le profil.
- **Migration 0014 (bloquant B2).** Sa descente recréait la table `entreprises` (`batch_alter_table`) et effaçait en cascade `entreprises_modes`. Elle retire maintenant les deux colonnes directement (`DROP COLUMN`). La montée, déjà appliquée, ne change pas. `tests/test_migrations.py` monte puis descend chaque migration sur une base remplie (une ligne par table) et vérifie qu'aucune ligne ne se perd ; il échoue avec l'ancienne 0014.
- **Journal de France Travail.** Un jeton refusé ne recopie plus la réponse brute de l'API : statut HTTP et code d'erreur OAuth seulement, dans le journal du pipeline. France Travail injoignable au moment du jeton : message dans le journal au lieu d'une exception. Requête du jeton avec un délai (15 s). Les `print` des pipelines de `france_travail/scraper.py` passent par le journal ; ceux de l'aperçu en ligne de commande restent.

### D133. Lot 2 de l'audit : erreurs de l'interface et navigation
- **Lettre.** « Enregistrer » dans la fenêtre de la lettre : un échec affiche « Lettre non enregistrée : <message> » et la fenêtre reste ouverte avec le texte, au lieu de rien dire.
- **Offres.** Archiver, changer de raison ou désarchiver : un échec affiche le message et recharge la liste. Un échec du chargement des offres affiche « Offres non chargées » avec la raison, au lieu d'une liste vide qu'on pouvait prendre pour « aucune offre ».
- **Navigation.** Un clic dans le menu crée une entrée d'historique : Précédent et Suivant du navigateur, ou une ancre modifiée à la main, changent de page (`hashchange`). L'ancienne ancre `#spontanees-suivi` mène toujours à Candidatures.

### D134. Lot 3 de l'audit : origine des requêtes, déconnexion en POST, connexion, téléversement
- **Origine.** Le cookie de session est en SameSite=Lax, mais pour localhost tous les ports sont « le même site » : une autre application ouverte sur localhost pouvait poster vers le Chasseur avec la session (formulaire, téléversement multipart ; les routes JSON refusaient déjà tout corps qui n'est pas du JSON). Middleware `auth/origine.py` : une requête POST, PUT, PATCH ou DELETE dont l'en-tête Origin (à défaut Referer) désigne un autre hôte que l'en-tête Host est refusée en 403. Sans Origin ni Referer (scripts, client de test), elle passe. Derrière un proxy, le Host transmis doit rester celui du site (à vérifier à l'hébergement).
- **Déconnexion.** `/logout` n'accepte plus que POST (GET : 405) : les liens deviennent des boutons de formulaire, même apparence (barre latérale des trois modes, page de choix du mode, page du mot de passe temporaire).
- **Connexion.** Un email inconnu vérifie un hash factice : même durée qu'un mauvais mot de passe, rien ne dit si le compte existe. Au plus 5 échecs par email et adresse IP en 15 minutes ; au-delà, « Trop d'essais : réessaie dans N min » (429), même avec le bon mot de passe. Compteurs en mémoire, remis à zéro par une réussite ou un redémarrage.
- **Téléversement.** Le fichier est lu jusqu'à la limite + 1 octet, jamais en entier avant le contrôle des 5 Mo. Nom d'une pièce jointe : 100 caractères au plus (refusé au-delà s'il est saisi, raccourci s'il vient du nom du fichier).

### D135. Lot 4 de l'audit : pipelines terminés dans leur test, tests d'audit dans la suite
- **Pipelines.** Un pipeline lancé pendant un test (thread « lancer » de `main.py`) pouvait continuer après le test, une fois les API simulées et la barrière réseau retirées, et tenter un vrai accès réseau (observé pendant l'audit). Fixture `pipelines_termines` de `tests/conftest.py` : à la fin de chaque test, elle attend ces threads (20 s au plus, sinon le test échoue), avant que monkeypatch ne défasse quoi que ce soit.
- **Tests ajoutés.** `tests/test_isolation_toutes_routes.py` : B appelle chacune des routes de l'API (plus de 50) avec les identifiants de A ; aucune donnée de A ne change ni n'apparaît chez B, aucune réponse 500. `tests/test_cas_limites.py` : profil vide, offre sans titre, entreprise ni description dans les trois modes, IA en panne, corps de requête de mauvais type sur chaque route POST : toujours une erreur avec un message, jamais de 500. `tests/test_migrations.py` (D132) complète l'ensemble. Une nouvelle route est couverte d'office par les deux premiers.

### D136. Lot 5 de l'audit : code mort retiré, outils d'analyse
- **Bot Telegram.** Abandonné pour l'instant : `archive/telegram_bot.py` est supprimé (dernière version dans l'historique git, commit 3986177 et avant, à récupérer si le projet reprend). Les variables `TELEGRAM_*`, `FLASK_BASE_URL` et `GOOGLE_CLOUD_PROJECT` n'étaient lues que par lui.
- **Routes retirées**, plus appelées par la page : `/api/statut_recherche` et `/api/spontanees/statut` (même information dans `/api/statut_pipelines`), `/api/spontanees/suivi` et `/api/spontanees/suivi/statut` (remplacées par `/api/suivi` et `/api/suivi/statut` depuis D107). Les tests passent par les routes restantes.
- **Fonctions et constantes retirées** : `rediger_paragraphe` (seuls les tests l'appelaient, ils passent par `rediger_paragraphe_verifie`), `labels_modes`, `NIVEAUX_REQUIS`, `COMMANDE_GENERATION`, `TRANCHE_SANS_SALARIE` (la tranche « NN » est dans `shared/tailles.py`), l'attribut `non_explores` du collecteur LBA, un import et une variable inutilisés. `LettreIA` passe dans `tests/test_ia.py`, seul à s'en servir. `MANUELLE` remplace le littéral « manuelle » répété dans `database/entreprises_db.py`. `get_session` est gardée (dépendance FastAPI de session de base).
- **CSS** de l'ancien tableau Kanban et de la pastille de score (`kanban`, `kcol*`, `kcard*`, `kempty`, `score-pill`, `sc-*`, `pj-item__file`) retiré.
- **Outils** : `ruff` et `vulture` dans `requirements-dev.txt` (développement seulement). `vulture` ne signale plus que `get_session` et des faux positifs (colonnes SQLAlchemy, champs Pydantic).

### D137. Lot 6 de l'audit : documentation remise à jour
- **README.** Installation de zéro sur Fedora (dnf : Python 3.13, Pango, Cairo), tableau des variables d'environnement, Ollama avec son service systemd, lancement par le venv, tests et analyse du code (`ruff`, `vulture`), tableau des scripts lancés à la main. Fonctionnalités à jour : tableau Candidatures unique, « J'ai postulé » qui sort l'offre de la page Offres, candidature sur La Bonne Alternance, copie de profil, Paramètres, mot de passe temporaire, balise `{portfolio}`, contrôle de l'origine, migrations testées. Retirés : filtre « Postulées », archive Telegram, améliorations faites ou abandonnées (Paramètres, mot de passe oublié, bot Telegram, API de candidature LBA).
- **`.env.example`.** Compte d'envoi dans Paramètres ; `DATABASE_URL` à renseigner (le défaut est l'ancienne base) ; `FUSEAU_AFFICHAGE` ajoutée : toutes les variables lues par le projet y sont.
- **`docs/RECETTE.md`.** Compte d'envoi dans Paramètres, section 03 ; plus de page « Spontanées envoyées », le tableau Candidatures la remplace.
- **`docs/SPEC_SOURCES.md`, section 3.** La proposition d'API de candidature LBA renvoie à D126 (écartée) et aux pages du site (D127 à D131).

### D138. Lot L : lettre et PDF, entreprise inconnue, nom du fichier, mise en page Word (remplace D108)
- **Entreprise inconnue** (nom absent, « Inconnue », « non renseigné »...). `{contact_entreprise}` devient « À l'attention du service recrutement » et `{entreprise}` « votre entreprise », dans la lettre comme dans son PDF : plus de balise laissée à compléter ni de surlignage jaune. La fenêtre de la lettre affiche une simple information, en gris : « Contact de l'entreprise inconnu : la lettre est adressée au service recrutement. Tu peux modifier cette ligne. », et, si la lettre type emploie `{entreprise}`, « Nom de l'entreprise inconnu : la lettre parle de « votre entreprise ». Tu peux modifier ce passage. » (aussi à la réouverture d'une lettre enregistrée). Textes et règle dans `shared/offres.py`, communs à la page et au PDF. Le portfolio vide reste « à compléter » (D125).
- **Même texte dans la page et dans le PDF.** Le PDF reprend la lettre telle qu'elle est affichée, paragraphe par paragraphe, sans en retirer l'en-tête : le bloc destinataire, la ligne de date et la ligne « Objet » de la lettre sont mis en page à leur place. Seulement si la lettre type n'en a pas (elle commence à « Madame, Monsieur »), le PDF les ajoute, avec les mêmes règles : destinataire de `contact_entreprise`, date du jour (« <Ville>, le ... »), objet « Candidature : <intitulé> ». Aucun tiret cadratin produit.
- **Mise en page** (celle d'une lettre Word) : coordonnées en haut à gauche (prénom et nom en gras, ville, téléphone, email, LinkedIn, GitHub, portfolio), destinataire en dessous à droite, date puis objet en gras, corps aligné à gauche et non justifié, aucun trait, marges de 2,5 cm, 11 pt. Police : Inter (paquet Fedora `rsms-inter-fonts`), libre et proche d'Aptos, prise sur le système et embarquée dans le PDF ; à défaut Carlito, puis Liberation Sans. Le PDF ne charge toujours aucune ressource.
- **Nom du fichier** : `Lettre_de_motivation_<Prénom>_<Nom>.pdf`, suivi de `_<Entreprise>` seulement si son nom est connu ; accents gardés, tout autre caractère que lettres, chiffres et tirets remplacé par « _ ».

## Phase 12, série 2 (12 novembre 2026)

### D139. Lot 7 de l'audit : dossiers configurables, base par défaut, get_session retirée
- **Dossiers.** `DATA_DIR` (défaut `data/`), `UPLOADS_DIR` (défaut `DATA_DIR/uploads`) et `LETTRES_PDF_DIR` (défaut `lettres_pdf/`) se règlent dans le `.env` ; chemin relatif : depuis la racine du projet. Utile pour l'hébergement, et pour des essais sur des données temporaires sans toucher à `data/`. Les chemins enregistrés en base restent relatifs à ces dossiers.
- **Base par défaut.** Sans `DATABASE_URL`, la base est `DATA_DIR/chasseur_v2.db`, celle que conseillent le README et `.env.example`, et non plus `data/chasseur.db`, l'ancienne base mono-utilisateur. Une installation qui renseigne `DATABASE_URL` (le cas normal) ne voit aucun changement. Le garde-fou des tests refuse désormais toute base du dossier `data/` du projet.
- **`get_session`** (`database/connexion.py`) retirée : jamais appelée, l'application ouvre ses sessions par `SessionLocal`.

### D140. Lot 8 de l'audit : pwdlib à la place de fastapi-users
- **Constat.** `fastapi-users` ne servait qu'à `PasswordHelper`, une enveloppe de `pwdlib` (`PasswordHash((Argon2Hasher(), BcryptHasher()))`), et tirait d'autres dépendances (PyJWT, email-validator, makefun).
- **Décision.** `auth/securite.py` construit le même `PasswordHash` avec `pwdlib` directement : nouveaux hashs en argon2id (mêmes paramètres, m=65536, t=3, p=4), hashs argon2 et bcrypt acceptés en vérification. `fastapi-users` quitte `requirements.txt` ; `pwdlib`, `argon2-cffi` et `bcrypt` restent épinglés.
- **Preuve.** `tests/test_hachage.py` : un hash argon2id créé par `PasswordHelper().hash` de fastapi-users 15.0.5 et un hash bcrypt, gardés en constantes, sont acceptés (et refusés avec un autre mot de passe) ; un compte qui porte le hash fastapi-users se connecte par `/login` ; là où fastapi-users est encore installé, compatibilité croisée dans les deux sens. L'application démarre et hache avec l'import de `fastapi_users` bloqué.
- **Comptes existants.** Rien n'est réécrit en base. Après mise à jour, chaque compte doit encore se connecter avec son mot de passe actuel ; l'empreinte de session (D122) ne change pas, les sessions ouvertes restent valides. `pip uninstall fastapi-users` est facultatif (rien ne l'importe plus).

### D141. Retouches du lot L : objet, en-tête, police (complète D138)
- **Objet.** Même taille que le corps (11 pt, fixée explicitement), en gras seulement. Mesure sur le PDF : l'objet et le corps avaient déjà la même hauteur de ligne ; c'est le gras très épais d'Inter qui le faisait paraître plus grand. Un test compare désormais la hauteur de l'objet et celle du corps dans le PDF généré.
- **En-tête.** Nom, ville, téléphone et email seulement : LinkedIn, GitHub et portfolio quittent l'en-tête du PDF. La lettre affichée dans la page n'en a jamais ajouté (elle ne contient que le texte de la lettre type). `{portfolio}` reste une balise de la lettre type, à écrire soi-même dans le texte.
- **Police.** Carlito (paquet Fedora `google-carlito-fonts`, mêmes métriques que Calibri), repli Liberation Sans, à la place d'Inter. Marges inchangées (2,5 cm). README à jour.

## Phase 13, réorganisation (12 novembre 2026)

### D142. Arborescence lisible, sans changement de comportement
- **Routes.** `main.py` ne garde que la création de l'application, les middlewares, la gestion des erreurs, le journal d'accès et l'inclusion des routeurs. Les routes vivent dans `routes/` par domaine (pages, profil, parametres, offres, analyse, lettre, candidatures, spontanees, documentation), avec `routes/commun.py` (gabarits, états des pipelines, mode de la requête, limites, routeur privé). Mêmes chemins, mêmes noms de fonction, même schéma OpenAPI : comparés à l'enregistrement fait avant tout changement, diff vide à chaque étape.
- **Paquets.** `france_travail/` (qui contenait aussi LBA, l'analyse, la lettre et le PDF) devient `offres/` (`france_travail.py`, `la_bonne_alternance.py`, `parametres_france_travail.py`, `parametres_lba.py`, `recherche.py`, `analyse.py`, `analyse_differee.py`, `pages_lba.py` venu de `shared/lba.py`) et `lettres/` (`redaction.py`, `pdf.py`). Dans `spontanees/`, `recuperation.py`, `recherche_emails.py`, `envoi.py`. `shared/` garde son nom. Commandes en ligne : `python -m spontanees.recuperation`, `spontanees.recherche_emails`, `spontanees.envoi`.
- **Fonctions longues.** Découpées sans risque : `api_recherche` et `ajouter_entreprises_lba`. Laissées, avec la raison dans le commit de l'étape 3 : la boucle d'envoi, le scraper d'emails, la boucle Sirene avec repli NAF, le script de vérification de l'IA.
- **Qualité.** `ruff` configuré dans `pyproject.toml`, sans erreur ; `print` remplacés par le journal (`shared/journal.py`) hors `scripts/`. Aucune migration, même base.

## Phase 14, refonte de l'interface (12 novembre 2026)

Référence : `docs/maquettes/DESIGN.md` et les maquettes `*.dc.html` (reproduites dans les gabarits et le CSS, pas copiées). Huit lots, un commit et une décision chacun.

### D143. Lot 1 : jetons et en-tête
- **Jetons.** Instrument Sans (400 à 700) remplace Space Grotesk, Inter et JetBrains Mono. Couleurs, rayons et ombres de DESIGN.md dans `base.css` (`--fond`, `--texte`, `--accent`, `--attention`, `--refus`...). Plus de couleur par mode (bleu, orange, vert) : un seul accent vert, le mode se voit au point du sélecteur. Les anciens noms de variables (`--signal`, `--encre`, `--txt-faint`...) pointent vers les nouveaux jetons, pour que les pages pas encore refaites restent lisibles ; chaque lot les fait disparaître de sa page. `--txt-faint` (#9AA3AD, 2,6:1) prend la valeur du texte secondaire : tout texte est au moins à 4,5:1.
- **En-tête.** La barre latérale sombre, son repli et ses statistiques disparaissent. En-tête blanc : logo, sélecteur Alternance / Job / Stage en pilule (`aria-current`), menu principal en vrais liens (`#offres`...) avec `aria-current="page"`, rond aux initiales (prénom et nom du profil du mode, sinon l'email) qui ouvre Mon compte : Paramètres et Se déconnecter (toujours en POST, D134). Le menu s'ouvre et se ferme au clavier (Entrée, Échap qui rend le focus, sortie du focus), et un lien d'évitement mène au contenu.
- **Compteurs.** Seulement sur ce qui attend, masqués à zéro : Candidatures compte celles à relancer ; Offres compte les offres à traiter jusqu'au lot 3, où il comptera les offres pas encore vues. Entreprises à contacter : compteur masqué jusqu'au lot 6.
- **Tête de page.** Titre, phrase courte et action principale verte remplacent la barre du haut et les encarts « guide » (dont la croix n'était pas un bouton). Le badge de la barre du haut disparaît. La recherche dans la page ne s'affiche que là où il y a une liste. Le titre de l'onglet suit la page.
- **Statistiques de la barre latérale.** Emails trouvés, envoyés et taux d'envoi passent sur la page Entreprises à contacter, en attendant sa refonte (lot 6).
- **Téléphone.** Provisoire jusqu'au lot 8 : en-tête sur une ligne (logo seul, nom lu par les lecteurs d'écran), menu défilant en dessous, liens de 44 px de haut.

### D144. Lot 2 : Accueil et complétude du profil
- **Page d'arrivée.** Chaque mode s'ouvre sur l'Accueil (`#accueil`, aussi pour une ancre inconnue) : salutation selon l'heure de Paris (Bonjour de 5 h à 18 h, Bonsoir sinon) et prénom du profil, rappel de la recherche (dates du stage, début de l'alternance, durée du job), « À faire », « Ta recherche en bref » et l'avancement du profil. L'ancienne page de choix du mode (`/`) garde son rôle sous le nom `choix_mode.html`.
- **Une requête.** `GET /api/accueil` agrège : la meilleure offre à voir notée 6 ou plus (« N offres te correspondent bien » s'il y en a plusieurs), les candidatures à relancer (une : son entreprise et sa date ; plusieurs : leur nombre), les offres à noter avec le temps estimé (rien sans IA), puis offres à regarder (ni gardées, ni écartées, ni postulées), candidatures envoyées et réponses reçues (réponse, entretien, refus, acceptée). La première tâche porte l'action verte ; « Les noter » lance la même notation que la page Offres.
- **Complétude.** `shared/completude_profil.py`, cinq parties et une ligne par partie incomplète. Toi : prénom, nom, email, téléphone, ville. Stage : dates de début et de fin, école, formation, missions visées ; alternance : formation visée (niveau visé), rythme, date de début ; job : disponibilités et durée. Parcours : 3 compétences au moins, et un projet ou une expérience. Ce que tu cherches : un domaine ou « indifférent », un département ; la taille des entreprises à contacter est un conseil, jamais un manque. Documents : un CV (au moins une pièce jointe : rien ne distingue un CV des autres pièces) et une lettre type avec `{paragraphe}`.
- **Deux clés du JSON `recherche`, sans migration.** `rythme` (texte, nouveau champ de la carte alternance) et `domaines_indifferent`, vrai seulement quand la personne coche « Indifférent » elle-même : jusque-là, des domaines vides voulaient dire aussi bien un choix qu'un oubli. Ni l'une ni l'autre ne change la recherche. Le champ « Disponibilité » de l'alternance s'appelle « Date de début ».

### D145. Lot 3 : Offres avec volet, Gardées et Écartées, réglages avancés, migration 0016
- **Liste et volet.** Liste à gauche (note dans un carré coloré, titre, lieu, « il y a N jours »), détail à droite : note sur 10 avec un mot (Bien de 6 à 10, Moyen à 4 et 5, Faible en dessous, « Pas notée » sinon), conditions remplies ou motif d'inéligibilité, Ce qui colle, Ce qui coince, l'offre en bref, lien vers l'annonce et vers La Bonne Alternance. Actions : Préparer ma lettre (verte), J'ai postulé (date modifiable), Garder pour plus tard, Pas pour moi ; « Faire noter à nouveau » reste en lien discret. Après une action, l'offre suivante de l'onglet s'ouvre et une phrase confirme. Les mieux notées en haut, les offres pas encore notées à la fin. Sur téléphone (900 px et moins), la liste puis le détail en plein écran avec « Retour à la liste ».
- **Vue.** Nouvelle colonne `candidatures.vue` : une offre jamais ouverte est en gras avec un point vert (et « pas encore vue » pour les lecteurs d'écran) ; elle devient vue à l'ouverture (`POST /api/offre/vue`). Le compteur Offres du menu compte les offres à voir pas encore vues. La migration met les offres existantes à vu, sinon tout l'historique paraîtrait nouveau. Sans rapport avec la table `offres_vues` (dédoublonnage des recherches).
- **Gardées et Écartées.** Gardée : nouveau statut `gardee`, posé et retiré par `/api/maj_statut` ; plutôt qu'une colonne, parce qu'À voir, Gardée, Écartée et Postulée s'excluent. L'analyse n'écarte jamais une offre gardée (elle n'archive que les offres « nouveau »). Écartée : l'archivage existant, raison « manuel » pour « Pas pour moi » ; l'onglet Écartées montre aussi les archivages automatiques, filtrables « par toi » ou « par le Chasseur » avec la raison en clair. Remettre dans À voir : `en_cours` si une lettre est prête, sinon `nouveau`. Les onglets sont des boutons à `aria-pressed`. Les compteurs du haut de l'ancienne page (nouvelles, note moyenne, à postuler, lettres) disparaissent : l'Accueil donne ce qui compte.
- **Réglages avancés.** Nouvelle colonne JSON `profils.reglages`, propre à chaque mode, réglée dans Paramètres (`GET` et `POST /api/reglages`, chaque valeur bornée par le serveur, enregistrée dès qu'elle change). Lot 3 : offres ajoutées au plus par recherche, offres notées au plus à chaque fois, « noter toute la file d'un coup », noter après chaque recherche (la colonne `analyse_auto` existante, qui quitte la page profil), et le modèle d'IA affiché. Un lancement sans valeur demandée prend le réglage du mode, sinon le défaut de `config.LIMITES_LANCEMENT` ; les plafonds des entreprises à contacter s'y ajoutent au lot 6. La page Offres ne garde qu'un bandeau « N nouvelles offres pas encore notées » avec « Les noter ».
- **Migration 0016.** Une seule pour la refonte : `candidatures.vue` (booléen, faux par défaut, vrai pour les lignes existantes) et `profils.reglages` (JSON, `{}` par défaut). Testée en montée et en descente sans perte de lignes, et sur la base de démonstration.

### D146. Lot 4 : Candidatures en colonnes
- **Tableau.** Quatre colonnes : Envoyée (envoyée, à relancer), Relancée, Entretien, Réponse (réponse en attente, acceptée, refusée, adresse invalide). Chaque carte : type (Offre ou Entreprise), étiquette « À relancer » ou l'issue, poste, entreprise, date d'envoi ; un bouton vert pour l'étape suivante (J'ai relancé, J'ai un entretien, J'ai eu la réponse), Acceptée ou Refusée dans Réponse, « Revenir à l'étape d'avant ». De vrais boutons, aucun glisser-déposer ; le focus revient sur la carte déplacée et une phrase annonce le changement. Une colonne vide dit ce qui y arrivera. Quatre colonnes sur grand écran, deux en dessous de 1100 px, une sur téléphone.
- **Rien ne disparaît.** Dans « Plus » de chaque carte : changer d'étape vers n'importe laquelle (l'ancien menu de statut), date de candidature d'une offre, contact, lien, lettre, « Je n'ai pas postulé » (ancien « Annuler », l'offre revient dans Offres). Filtre « Afficher » : offres et entreprises, offres seulement, entreprises seulement. Les filtres par statut disparaissent, les colonnes les remplacent. Le bouton « Actualiser » aussi : la page se recharge à chaque ouverture.
- **Deux statuts, sans migration.** `relancee` et `acceptee` rejoignent les statuts de suivi des offres et des spontanées (`STATUTS_SUIVI`, routes, statistiques : une acceptée compte comme réponse). « À relancer » reste calculé : une candidature encore envoyée 7 jours après. Un changement de date de candidature garde l'étape atteinte. « Bounce » s'affiche « Adresse invalide ».

### D147. Lot 5 : Mon profil en cinq parties
- **Parties.** Toi, la partie du mode (Ton stage, Ton alternance, Ton job), Ton parcours, Ce que tu cherches, Tes documents. Une seule affichée à la fois, choisie dans la liste de gauche (`aria-current="step"`, le focus va au titre de la partie) ou par « Partie suivante : … » ; toutes restent dans la page, et « Enregistrer » (vert, collant en bas du panneau sur grand écran) enregistre tout le profil, comme avant. Chaque partie porte son état (Complet, À compléter), la ligne de ce qui manque et, pour Ce que tu cherches, le conseil sur la taille des entreprises : servis par `GET /api/profil/completude` (règles de D144), rafraîchis après chaque enregistrement.
- **Rangement des champs.** Toi : coordonnées, portfolio, LinkedIn, GitHub. Stage : dates, durée, école, formation, niveau actuel, missions visées. Alternance : formation visée, rythme, date de début, ce que la formation apporte. Job : durée, dates, horaires, mobilité. Parcours : compétences en étiquettes, projets, et selon le mode formation, niveau, expérience, langues ou atouts. Ce que tu cherches : domaines, tailles, départements, secteurs, ce que tu préfères éviter, types de jobs, lieu préféré. Documents : CV et pièces jointes, lettre type, objet et message du mail aux entreprises. Les balises de la lettre et du mail sont dans des encarts dépliables. Aucun champ ne disparaît : un test vérifie, mode par mode, que chaque champ éditable avant la refonte est dans un bloc de son mode.
- **Accessibilité.** Le retrait d'une compétence et d'un projet sont de vrais boutons, nommés (« Retirer Python ») ; le texte des étiquettes est échappé ; le focus revient au champ de saisie après un retrait. La fenêtre de copie depuis un autre mode est un `dialog` nommé. Libellés à 14 px, aides à 13 px, champs de 44 px de haut, partout dans l'application.

### D148. Lot 6 : Entreprises à contacter
- **Trois étapes.** Trouver des entreprises (« En trouver d'autres » une fois la base remplie), Trouver leurs emails, Envoyer ta candidature (bouton vert, grisé s'il n'y a personne à qui écrire). Chaque étape dit où on en est en une phrase (trouvées, dont La Bonne Alternance ; emails trouvés, joignables par La Bonne Alternance, à chercher ; prêtes à recevoir ta candidature), avec sa progression et « Arrêter » pendant qu'elle tourne. Plus de bouton dans la tête de page : chaque étape a le sien.
- **Entreprises.** Onglets Prêtes à envoyer, Via La Bonne Alternance (Postuler sur La Bonne Alternance, J'ai postulé avec sa date), Sans contact, Déjà contactées (lues dans le suivi, avec leur étape et un lien vers Candidatures), plus un menu Source (Sirene, La Bonne Alternance) qui remplace les anciens filtres par source. Comme avant, les entreprises listées sont les 30 prochaines à traiter et celles à postuler sur La Bonne Alternance. Les adresses à vérifier restent dans un encadré, validables une à une ou par l'IA (« Faire revoir par l'IA »). Le compteur du menu donne les entreprises prêtes à envoyer.
- **Mode essai.** Bandeau « Mode essai : les mails arrivent dans ta propre boîte » avec « Passer en envoi réel », qui coupe le mode test du compte d'envoi par la route existante, après confirmation.
- **Réglages avancés.** Les plafonds (nouvelles entreprises, entreprises dont chercher les emails, mails envoyés, entreprises revues par l'IA) quittent la page pour Paramètres, avec le maximum disponible affiché ; un lancement sans valeur demandée prend le réglage du mode (D145).
- **Chiffres et vocabulaire.** Taux d'envoi et tableau par source dans « Tes chiffres » (dépliable, vrai tableau). Scraper → Trouver leurs emails, Récupérer → Trouver des entreprises (y compris dans les messages du serveur), validée avant la phase 7 → adresse validée, non validée → à vérifier, Mode test → Mode essai dans cette page.

### D149. Lot 7 : page Ma lettre
- **Page dédiée.** La fenêtre de la lettre (D106) devient une page (`#lettre`), ouverte par « Préparer ma lettre » ou « Voir ma lettre » depuis Offres et Candidatures. Barre du haut : retour à la page d'origine, poste visé, Enregistrer, Télécharger le PDF (vert). À gauche, le paragraphe pour cette offre, modifiable, « Proposer une autre version » (rédaction par l'IA, avec son temps écoulé), les informations d'entreprise inconnue (D138) et de portfolio à compléter (D125), « Modifier toute la lettre » (la lettre entière, pour cette offre seulement : c'est alors elle qui est enregistrée et mise en PDF, avec un retour possible à la lettre type) et « Modifier ma lettre type » (partie Tes documents du profil).
- **Aperçu fidèle au PDF.** `POST /api/lettre/apercu` renvoie, sans rien enregistrer, le HTML même du PDF (`construire_html`) avec une page A4 dessinée et le paragraphe surligné, seul dans son bloc ou à l'intérieur ; avant la première rédaction, sa place est montrée. Il s'affiche dans un cadre isolé (`sandbox` sans scripts), mis à l'échelle de la colonne, et se met à jour pendant la frappe. Le PDF n'en est pas changé : un test vérifie qu'il ne prend ni la police livrée ni le surlignage.
- **Police.** Carlito (licence OFL 1.1), les quatre styles, est livrée telle quelle dans `static/fonts/carlito/` avec sa licence (`OFL.txt`), et déclarée en `@font-face` dans l'aperçu seulement (URL versionnées) : l'aperçu est le même sur tout appareil. Fichiers non convertis (pas de WOFF2), pour ne pas créer de version modifiée d'une police à nom réservé ; le navigateur ne les charge que sur cette page. Le PDF garde la police installée par dnf.
- **Enregistrer** insère le paragraphe dans la lettre type (route existante, l'offre passe « en cours ») ou enregistre la lettre entière modifiée ; « Télécharger le PDF » enregistre d'abord. Un échec laisse la page telle quelle avec le message (D133).

### D150. Lot 8 : connexion, inscription et version téléphone
- **Pages hors session.** Connexion, inscription, mot de passe oublié, mot de passe temporaire et choix du mode partagent un gabarit (`auth_base.html`) et une feuille versionnée (`static/css/auth.css`) à la place de leurs styles en ligne : panneau vert à gauche (logo, phrase d'accroche), formulaire à droite, « Oublié ? » à côté du mot de passe, création de compte avec code d'invitation. Champs, noms et routes inchangés ; chaque champ a son libellé. Les deux verts pâles de la maquette sur le panneau (4,4:1 et 4,0:1) sont remplacés par un blanc à peine teinté (5,0:1). Sur téléphone, le panneau se réduit à la marque et la phrase.
- **Téléphone (720 px et moins).** En-tête court : logo, « Chasseur », mode ouvert en pilule qui déplie les trois modes. Barre d'onglets fixe en bas : Accueil, Offres, Candidatures (avec leurs compteurs), Plus, qui ouvre Entreprises à contacter, Mon profil, Paramètres et Se déconnecter (fermeture par Échap, clic ailleurs ou choix, focus rendu au bouton). Cibles d'au moins 44 px. Les tâches de l'Accueil deviennent des lignes entièrement cliquables avec un chevron ; le détail d'une offre prend tout l'écran, sans la tête de page.
- **Compteurs** mis à jour en un seul endroit (`majCompteur`, `api.js`) pour le menu et la barre d'onglets.
- **Nettoyage.** Les anciens noms de variables (D143) sont remplacés par les jetons partout et retirés ; les règles CSS des écrans remplacés (carte d'offre, tableau de suivi en lignes, viseur, compteurs du haut, fenêtre de la lettre, cartes de l'ancien pipeline) sont supprimées. Un test vérifie qu'aucun ancien nom ne revient.
- **README** à jour (Accueil, Offres, Ma lettre, Candidatures en colonnes, profil en cinq parties, réglages avancés, 16 migrations).

### D151. Destinataire de la lettre calé sur la marge droite (complète D141)
- Le bloc destinataire (« À l'attention du service recrutement », ou nom puis adresse de l'entreprise) n'est plus décalé par une marge gauche de 55 % : il occupe la largeur du corps et son texte est aligné à droite, chaque ligne finissant au bord droit du corps de la lettre. Ni largeur fixe ni marge en pourcentage. Même HTML pour l'aperçu et le PDF (`lettres/pdf.py`) ; la date reste à gauche.
- Vérifié pour une entreprise connue (trois lignes) et une inconnue : dans la mise en page WeasyPrint du PDF (test qui mesure chaque ligne, écart nul au bord droit) et dans l'aperçu du navigateur (écart nul).

### D152. Stage France Travail : « stage » et « stagiaire », sans filtre de domaine (phase 15)
- **Requêtes.** Une requête par mot-clé, `motsCles=stage` puis `motsCles=stagiaire` (`VALEURS_PAR_REQUETE["motsCles"] = 1`), réunies et dédoublonnées par identifiant comme toute collecte ; puis les filtres d'avant, inchangés : Île-de-France, alternance (E2, FS) écartée, `designe_un_stage` sur l'intitulé. L'audit de l'étape 1 avait montré que « stage » seul ratait les offres dont l'intitulé dit « stagiaire ».
- **Domaines.** Le mode stage n'envoie plus les domaines du profil à France Travail (`ft_sans_domaine`) : la liste est courte (73 offres en IDF le 9 octobre 2026 avec « stage » seul, avant tout domaine) et 15 % des offres n'ont aucun domaine. Les domaines restent dans le prompt : l'IA met « Hors domaine » et une note basse, sans jamais archiver (D99, D102). Les secteurs d'activité, choisis explicitement, restent un filtre.
- **Mesure.** `scripts/audit_france_travail.py --mode stage --user N`, section `avant_apres_D152` : offres gardées avec l'ancienne recherche (« stage » et domaines du profil) et la nouvelle, ajoutées et perdues, exemples.

### D153. Offres France Travail de la région sans département gardées (phase 15)
- **Constat** (audit du 22 novembre 2026, mode job) : 680 offres sur 19719 (3,4 %) ont pour lieu « Île-de-France » (649), « Ile-de-France » (23) ou « Île-de-France - … » (« Télétravail à 100% », « Région Parisienne »...), sans code commune. `detecter_zone` attendait « NN - » et les rejetait comme hors IDF alors que la recherche porte sur `region=11`.
- **Règle.** Un lieu dont la partie avant « - » est « Île-de-France », accents et casse ignorés, est gardé avec la zone `ZONE_IDF_NON_PRECISE` = « Île-de-France (non précisé) » ; le libellé d'origine reste le lieu affiché. Le menu Lieu de la page Offres propose cette zone ; « Toute l'Île-de-France » la montre. Même règle pour l'adresse d'une offre LBA sans code postal.
- **Mesure.** Les 680 libellés rejetés de l'audit sont tous gardés (contrôle hors ligne sur `audit_france_travail_job.json`) ; aucun en alternance (56 offres) ni en stage. Relancer `scripts/audit_france_travail.py` : `hors_idf` doit tomber à 0.

### D157. Signature du README hors du contrôle des noms réels (phase 15)
- `test_code_actif_sans_mention_d_un_utilisateur_reel` échouait depuis le README réécrit (019e0c4) : la section « Autrice » et l'adresse du dépôt à cloner (`github.com/kenzafb/projet_7_chasseur_alternance`) nomment l'autrice, volontairement. Le test retire du README cette section (jusqu'au titre suivant) et cette adresse exacte, puis cherche les noms comme avant dans tout le reste ; un test vérifie que rien d'autre n'est retiré. Le code actif reste contrôlé sans exception.

### D154. La Bonne Alternance : niveau adjacent gardé et marqué ; migration 0017 (phase 15)
- **Règle.** `filtrer_niveau` garde le niveau visé, les offres sans niveau (D38) et désormais les niveaux adjacents (visé ± 1, `ECART_NIVEAU_GARDE`), marqués `niveau_different` : une offre « BTS à Master » n'est codée qu'à un seul niveau. Plus d'un niveau d'écart : écartée comme avant. L'IA note ensuite l'offre normalement.
- **Marques.** Nouvelle colonne `candidatures.marques` (JSON, `[]` par défaut, migration 0017, lignes existantes intactes, testée en montée et en descente), clés de `shared/marques.py`. La page Offres les affiche sous le titre (« Niveau différent du tien ») et propose un filtre « Particularités ».
- **Mesure** (export du 22 novembre 2026, profil alternance Bac+2, 37 offres d'IDF de ses codes métiers hors France Travail) : 13 offres gardées avant, 23 après (+10, toutes de niveau 6). Exemples : Alternant Développeur et Maintenance Informatique (FM France), Apprenti Data Ingénieur (SPIE), Assistant·e Product Owner CRM (Etam), Apprenti Analyste Gouvernance Cybersécurité (SCOR)...

### D155. La Bonne Alternance : offre déléguée à un organisme de formation gardée et marquée (phase 15)
- `is_delegated` (OpenAPI : « offer management is delegated to a partner school » ; nom, SIRET et adresse sont alors ceux de l'organisme) devient la marque `organisme_formation`, affichée « Offre déposée par un organisme de formation » et filtrable (« Sans les offres d'organismes de formation », « Déposées par un organisme de formation »). Une offre marquée n'est jamais écartée « École ou CFA », même si elle nomme un organisme vérifié.
- **Mesure** (export, IDF) : 456 offres déléguées sur 2407, dont 337 (73,9 %) étaient archivées par les mots-clés ; aucune maintenant.

### D156. École ou CFA : seuls les organismes vérifiés écartent, les mots génériques sont des indices (phase 15)
- **Liste.** `shared/referentiels/organismes_formation.txt` : « + nom » pour un organisme vérifié (ISCOD, Scholia, Studi, Aureis...), « ? mot » pour un indice (cfa, école, organisme de formation, centre de formation, la plateforme, business school). Comparaison sans accents ni casse, sur des mots entiers : « studi » ne trouve plus « studio », « nexa » plus « Nexans », « igs » plus « designs » ; « h3 », qui trouvait « 9h30 », est retiré ; « Groupe IGF », jamais trouvé (majuscules), l'est enfin.
- **Indices.** Cherchés dans le titre et le nom de l'entreprise seulement (dans la description, « école » et « CFA » sont dans presque toutes les offres d'alternance), affichés « Indice d'école ou de CFA : « cfa » », sans effet sur l'archivage.
- **Mesure.** Export LBA, offres d'IDF non déléguées : 1211 sur 1951 (62,1 %) archivées avant, 1 (0,1 %) après. Audit France Travail du 22 novembre, mode alternance : 12 offres sur 56 avant ; ISCOD et Scholia (10) le restent. En base, les 2 offres écartées « École ou CFA » le restent. Cas à trancher : les offres de CAPIVISION titrées « IGF ... - ALT », qui recrutent pour l'école IGF, ne sont plus écartées (tranché : voir ci-dessous).

- **Intermédiaires d'écoles** (complément) : « = nom » dans le fichier, CAPIVISION pour commencer. Une offre qui les nomme n'est ni archivée ni mêlée aux offres normales : elle reçoit la marque `organisme_formation` (« Offre déposée par un organisme de formation »), comme une offre LBA déléguée, et se filtre de même.

### D158. Entreprises à fort potentiel : l'export complet évalué, pas encore branché (phase 15)
- `scripts/audit_lba_export.py` lit l'export déjà téléchargé en flux (824 Mo, 420627 objets, 57 s, moins de 2 Go). Pour le profil alternance (codes M18, départements 75, 92, 93, 94) : 11201 entreprises « recruteurs_lba » en IDF pour ses codes, 3888 après les filtres de taille et de départements du profil, contre 8 entreprises LBA en base. Ni site ni email dans l'export, comme dans la recherche.
- La recherche de l'application avait reçu 8980 entreprises en 300 requêtes (382 s) et s'était arrêtée sur `LBA_REQUETES_MAX`, cercles au plafond de 150. La comparaison SIRET par SIRET avec la recherche se lance avec `--recherche` (clé et réseau). L'export n'est pas branché tant que ce gain n'est pas validé : téléchargement de 824 Mo une fois par jour, deux appels par minute, URL valable deux minutes.

### D159. Sirene : établissements actifs d'Île-de-France, une entrée par entreprise (phase 15)
- **Constat** (audit du 22 novembre 2026) : la recherche ne lisait que les sièges (`etablissementSiege:true`). Sur 3000 entreprises ayant un établissement actif non siège en IDF, 2999 avaient leur siège hors d'IDF : jamais trouvées. 161521 établissements actifs non sièges en IDF, toutes activités.
- **Requête.** `periode(etatAdministratifEtablissement:A)` à la place du siège, avec comme avant `etatAdministratifUniteLegale:A`, le NAF, la tranche d'effectif et la catégorie de l'unité légale, et le code postal de l'établissement. `periode()` trouve aussi un établissement actif autrefois et fermé aujourd'hui : la période courante est contrôlée à la réception, et un établissement fermé est écarté et compté.
- **Une entrée par entreprise.** Dans un lancement, un seul établissement par SIREN, avec son adresse francilienne : le premier reçu, remplacé par le siège s'il arrive ensuite et qu'il est en IDF. Les SIREN déjà en base restent dédoublonnés comme avant (D59). `extra` garde `siege` et `categorie_juridique`.
- **Administrations.** La catégorie juridique de l'unité légale est enregistrée ; les 7xxx (personnes morales de droit public) sont comptées dans les logs (« dont N administrations publiques »), pas exclues.
- **Mesure** : `scripts/audit_sirene.py`, section `avant_apres_D159` (clé INSEE) : entreprises distinctes avant et après, gagnées, part des 7xxx, exemples.

### D160. Scraper : site de l'entreprise identifié puis vérifié, sinon aucun email (phase 15)
- **Sources, dans l'ordre** (`spontanees/site_officiel.py`) : site déjà vérifié lors d'un passage précédent ; site fourni par La Bonne Alternance (`workplace.website`, désormais gardé dans `extra.lba.site_web`) ; site donné par une offre France Travail (`entreprise.url`) ou LBA de l'utilisateur au même nom (ligne « Site de l'entreprise : » ajoutée à la description de l'offre, sans migration, lue par `sites_des_offres`) ; puis la recherche web, au plus 4 domaines. Le site déjà en base, trouvé par l'ancienne recherche, n'est plus repris tel quel.
- **Vérification.** Un candidat n'est retenu que si l'accueil ou les mentions légales (lien réel de l'accueil ou du sitemap) portent le SIREN, seul, dans un SIRET ou dans le numéro de TVA ; à défaut, le nom de l'entreprise (nom commercial ou raison sociale, sans forme juridique ni parenthèses, avec un mot distinctif d'au moins 4 lettres) dans le titre du site ou dans les mentions légales. Un sous-domaine est aussi essayé sur son domaine parent (support.lexmark.com, puis lexmark.com). Sinon « site non vérifié » : aucun email gardé, entreprise traitée, état affiché dans Entreprises à contacter.
- **Domaines interdits.** `shared/referentiels/domaines_interdits.txt` remplace `DOMAINES_ANNUAIRES` : annuaires et registres (companyfrance, societe.com, pappers, pagesjaunes...), annonces légales, fiches d'un autre organisme (gnius.esante.gouv.fr), réseaux sociaux, emploi, moteurs de recherche, blogs. Jamais candidats.
- **Enregistré** dans `extra` : `site_verifie` (url, domaine, source, preuve, date ; `{"verifie": false}` sinon) et `essais_site` (candidats essayés, raison du refus).
- **Recherche web filtrée** : un résultat n'est vérifié que si son domaine ressemble au nom ou si son titre ou son extrait cite le nom ou le SIREN ; un moteur dégradé renvoyait des sites sans rapport (jeux, paroles, films) qui épuisaient les candidats.
- **Mesure** : `scripts/audit_scraper.py mesure` compare à `audit_exports/scraper_reference.json` (juste, faux, manqué) ; chiffres dans le rapport de l'étape 2.
- **Échecs de la recherche web jamais silencieux** (complément) : toute erreur du moteur est journalisée, suivie de la même pause qu'un refus pour excès de requêtes et d'un nouvel essai, puis comptée (« N en échec » en fin de lancement, `recherche_web_en_echec` dans la mesure). À la mesure du 22 novembre, une panne silencieuse avait laissé 13 entreprises de suite sans aucun candidat.
- La nouvelle tentative de site « non fiable » (FIX 11) disparaît : `fiable` valait toujours vrai, elle ne se déclenchait jamais.

### D161. Scraper : lecture par les liens réels, robots.txt, plafond de pages, formulaires de contact (phase 15)
- `spontanees/lecture_site.py` : pages lues parmi les liens réels de l'accueil et du sitemap (robots.txt, puis /sitemap.xml), par catégorie : contact, recrutement et carrières, mentions légales, à propos. Plus d'adresses devinées (« /contact », « /careers »... : 594 réponses 404 sur 849 requêtes à l'audit).
- robots.txt respecté comme le dit la RFC 9309 (règles de « ChasseurBot », sinon « * ») : page interdite jamais demandée ; robots.txt indisponible (4xx, 403 compris) : tout est permis ; erreur du serveur (5xx) ou site injoignable : rien.
- Au plus `MAX_PAGES` = 8 pages HTML par site, vérification comprise, pause de 0,6 à 1,5 s entre deux pages.
- Formulaires de contact ou de candidature (champ message ou fichier ; ni recherche, ni connexion, ni lettre d'information) enregistrés dans `extra.formulaires_contact` ; une entreprise sans email en montre le lien (« Ouvrir le formulaire de contact »).

### D162. Emails : domaine du site vérifié exigé, adresses factices et mal formées écartées ; revalidation (phase 15)
- **Règles** (`shared/validation_emails.classer`, avec le site vérifié) : écartée d'office une adresse de la liste d'exclusion (complétée des gabarits vus en base : monentreprise, votreentreprise, masociete...), mal formée (partie locale ou domaine mal écrits, extension ni à deux lettres ni dans la section `[extensions]` : « info+dpo@companyfrance.fr.nous »), à préfixe écarté, sans site vérifié, ou d'un autre domaine que le site vérifié. Validée d'office : domaine du site vérifié et préfixe de contact. Douteuse (l'IA ou la personne tranche) : même domaine mais adresse nominative, ou messagerie grand public trouvée sur le site vérifié. Avant, une adresse d'un autre domaine était douteuse et l'IA la validait (contact@health-data-hub.fr sur gnius.esante.gouv.fr, info+dpo@companyfrance.fr).
- **Revalidation** sans rien envoyer : `scripts/revalider_emails_en_base.py`, lecture seule par défaut ; `--verifier-sites --recherche` cherche le site maintenant ; `--appliquer` écrit (adresses écartées retirées de `emails_trouves`, gardées dans `extra.emails_ecartes_revalidation`). Une adresse fournie par La Bonne Alternance est gardée ; une entreprise déjà contactée n'est pas touchée. La revalidation par l'IA (« Faire revoir par l'IA ») suit les mêmes règles, avec le site vérifié enregistré.

### D163. Entreprises à fort potentiel de La Bonne Alternance tirées de l'export complet (phase 15)
- **Mesure** (`scripts/audit_lba_export.py --recherche`, 22 novembre 2026, profil alternance M18, départements 75, 92, 93, 94) : 3888 entreprises après les filtres du profil par l'export, 2933 par la recherche par cercles, 955 en plus, aucune en moins. Les entreprises viennent désormais de l'export ; la recherche par cercles ne sert plus qu'aux offres (et à la comparaison de l'audit).
- **Lecture en flux** (`offres/export_lba.py`) : l'export (environ 820 Mo, offres et recruteurs mêlés) n'est jamais chargé en entier ni écrit tel quel. Il est décodé objet par objet pendant la réception, et seules les entreprises « recruteurs_lba » d'Île-de-France sont gardées, normalisées comme celles de la recherche, avec leurs codes métiers, dans `DATA_DIR/lba_recruteurs_idf.jsonl.gz` (JSON Lines compressé, quelques Mo). Un seul fichier pour tous les profils : les codes métiers du profil (indifférent : tous), puis la taille et les départements des spontanées, filtrent à la relecture, ligne à ligne, et les entreprises passent à la base une à une.
- **Rafraîchissement** au plus une fois tous les 7 jours (`FRAICHEUR_JOURS`), à la première étape « Trouver des entreprises » qui en a besoin ; un seul téléchargement à la fois. Export injoignable ou clé refusée : l'ancien fichier sert, avec un message ; sans fichier ni clé, aucune entreprise LBA pour ce lancement.
- La limite et le partage avec Sirene (D44) ne changent pas. Les tests redirigent le fichier vers un dossier temporaire.

### D164. Garde-fou : la suite de tests échoue si data/ change (phase 15)
- Après l'incident de D163 (un test avait écrit un fichier factice dans le vrai `data/`, supprimé aussitôt), `tests/conftest.py` prend l'empreinte de `data/` et de `DATA_DIR` s'il est ailleurs (chemin, taille, date de modification de chaque fichier) au début et à la fin de la session. Un fichier créé, modifié ou supprimé fait échouer la suite (code de sortie 1) avec la liste des écarts. Vérifié avec un test temporaire qui écrivait dans un `DATA_DIR` de travail : code 1 et écart listé ; sans lui, code 0.

### D165. Jamais de page ni d'email d'un sous-domaine de préproduction ou de test (phase 15)
- **Constat** : à la mesure du 22 novembre 2026, le site vérifié de France Université Numérique était `prepod.fun.luniversitenumerique.fr` (son SIRET y figure, mais c'est une préproduction).
- **Règle** (`shared/liens.py`) : un sous-domaine dont une étiquette, hors domaine principal, vaut preprod, pre-prod, prepod, staging, dev, test, tests, recette, qa ou demo (suivi ou non d'un chiffre ou d'un tiret : staging2, recette-v2) est de préproduction. Jamais lu : un candidat, un lien de l'accueil ou du sitemap, une page à lire est remplacé par la même adresse sur le domaine principal (étiquettes jusqu'à la dernière de préproduction retirées : prepod.fun.x.fr devient fun.x.fr) ; une page redirigée vers une préproduction est refusée. Une adresse email d'un tel domaine est écartée (« domaine de préproduction ou de test ») ; un site vérifié enregistré en préproduction compte sur son domaine principal. « test.fr » ou « developpement.acme.fr » ne sont pas concernés.

### D166. Scraper, sources sûres : site de l'export LBA par SIREN, site des offres France Travail (phase 15, étape 3)
- Avant toute recherche, le scraper essaie, dans l'ordre : le site déjà vérifié, le site La Bonne Alternance (celui de l'entreprise LBA, sinon celui de l'export pour son SIREN), puis le site donné par une offre France Travail ou LBA au même nom (D160). Tous passent par la même vérification (SIREN ou nom).
- L'export LBA garde désormais, en le lisant, `{SIREN: workplace.website}` de toutes ses entrées (`DATA_DIR/lba_sites_par_siren.json`). Constat sur l'export du 22 novembre 2026 : 328 offres et aucun recruteur ont un site, soit 140 SIREN, dont aucun dans l'échantillon de 40. Le gain attendu est donc faible ; la source coûte une lecture de fichier.
- Pour France Travail, `entreprise.url` est déjà mis dans la description de l'offre (D160). L'audit des champs du 23 novembre 2026 montre qu'aucune des 796 offres lues n'en donne : source sans effet aujourd'hui, gardée au cas où l'API le fournirait.

### D167. Scraper, autres noms de l'entreprise : sigle, dénominations usuelles, enseignes (phase 15, étape 3)
- La récupération Sirene garde le sigle, les trois dénominations usuelles de l'unité légale, les enseignes et la dénomination usuelle de l'établissement (`extra.autres_noms`).
- Une entreprise qui ne les a pas (déjà en base, ou venue de LBA) les reçoit une fois de l'API publique Recherche d'entreprises (données Sirene, sans clé, seul le SIREN est envoyé), puis les garde ; si l'API ne répond pas, ils seront redemandés.
- Ces noms servent à prouver le site (nom dans le titre ou les mentions légales) et ajoutent une requête de recherche chacun (trois au plus).
- TIDF : ni sigle ni enseigne dans Sirene. « Toshiba Île-de-France » n'y figure pas, donc cette règle ne le trouve pas.

### D169. Éligibilité par Python à partir des exigences structurées des offres (phase 15, étape 3)
- **Constat** (banc de départ, 137 offres annotées) : 45 offres faussement éligibles, dont 34 en job sur 36 inéligibles attendues. Elles exigent un CACES, un diplôme d'État ou de l'expérience, ce qu'aucune règle Python ne regardait ; et un niveau « (indispensable) » restait souhaité à cause de « ou équivalents ».
- **Offres France Travail.** Les champs structurés sont ajoutés en lignes à la fin de la description, jamais coupées (seule la description libre est raccourcie) :
  - `Permis : B - Véhicule léger (exigé|souhaité)` ;
  - `Expérience : 2 An(s) (exigée|souhaitée)`, d'après `experienceExige` (E, S, D) ;
  - `Formation : … (indispensable|souhaitée)` ;
  - `Compétence : … (indispensable|souhaitée)`.

  Les noms et valeurs réels de ces champs restent à vérifier avec `scripts/audit_champs_france_travail.py` (clé France Travail). Déjà vus en base : les libellés d'expérience (« 2 An(s) », « 6 Mois », « Débutant accepté », « Expérience exigée »), les formations et les compétences avec leur exigence.
- **Offres LBA.** Les fourchettes d'expérience de `access_conditions` (« 1-2 ans », « 3-5 ans ») deviennent la même ligne d'expérience exigée. Les textes génériques du métier (« Cet emploi est accessible avec un CAP… », 1 897 offres sur 12 507) ne sont pas repris : ils décrivent le métier, pas l'offre.
- **Profil.** Nouveaux champs dans la partie « Ton parcours », communs aux trois modes et copiables (section « Permis, expérience en mois et certifications »), rangés dans `profils.recherche` (pas de migration) :
  - permis en cases (référentiel France Travail, plus « Aucun permis ») ;
  - expérience totale en mois ;
  - certifications en étiquettes, avec suggestions (CACES R489, SSIAP 1, carte professionnelle de sécurité, BAFA, PSC1) et saisie libre.
- **Règles** (`shared/exigences.py`, appelées par `raisons_ineligibilite`) :
  - permis exigé que le profil n'a pas (« aucun » ou d'autres codes) : inéligible ; permis non renseigné : ne bloque pas ;
  - formation exigée d'un niveau supérieur à celui du profil : inéligible ;
  - diplôme d'État exigé (en toutes lettres ou par sigle, avec un mot d'exigence), absent de la formation et des certifications : inéligible, sauf en alternance où c'est souvent le diplôme préparé ;
  - expérience exigée : en job, si elle dépasse celle du profil (non renseignée : ne bloque pas) ; en alternance, deux ans ou plus, ce n'est pas une alternance ;
  - certification exigée (CACES, SSIAP, carte professionnelle de sécurité, BAFA, PSC1, SST, habilitation électrique, HACCP, FIMO/FCO ; « CASES », coquille vue en base, compte pour CACES), absente du profil : inéligible. Rapprochement par famille de certification, pas par catégorie.
- Le modèle n'en décide pas : il n'extrait que ce que Python ne lit pas (niveau, durée et dates écrits en texte libre). Une offre d'avant D169, sans ces lignes, garde les règles d'avant.

### D168. Scraper : domaines devinés d'après le nom, avant toute recherche web (phase 15, étape 3)
- Après les sources sûres (D166) et avant la recherche web, le scraper essaie jusqu'à 8 domaines devinés : le nom simplifié (sans forme juridique ni mots de liaison : « Groupe Puce et Plume » donne puceplume), mots collés puis séparés d'un tiret, avec .fr, .com, .eu et .io, puis le sigle et les autres noms (D167). Chacun est essayé aussi avec « www. ».
- Ils sont vérifiés comme les autres candidats : SIREN, SIRET ou numéro de TVA, sinon nom dans le titre ou les mentions légales (avec, pour un nom d'un seul mot, le SIREN obligatoire : D172).
- **Redirection suivie** (complément, constaté à la mesure du groupe 2) : un domaine deviné qui redirige vers un autre domaine (cartadis.fr vers cartadis.com, prodware.fr vers prodwaregroup.com, theatredelaville.fr vers theatredelaville-paris.com) est vérifié, lu et retenu sur le domaine d'arrivée. Avant, le lecteur restait sur le domaine de départ : les mentions légales du vrai site n'étaient pas lues, et le site retenu ne correspondait pas au domaine des emails.
- Sans moteur de recherche, donc sans limite de requêtes. Un domaine qui n'existe pas échoue tout de suite et n'est pas noté parmi les essais. Seuls les noms d'au moins 4 caractères avec un mot distinctif sont devinés.

### D171. Scraper, recherche web : 8 candidats, domaines interdits écartés avant de compter, requête sans ville (phase 15, étape 3)
- **Constat** (mesure de l'étape 2) : pour Murex, Cartadis, Prodware ou The Body Shop, le domaine officiel n'apparaissait jamais parmi les 4 candidats essayés ; les places étaient prises par des pages tierces qui citent le nom (doctrine.fr, jobted, usinenouvelle, infobel, xerfi, fusacq, clutch…).
- **Règles.** Un domaine interdit est écarté avant d'être compté : seuls les candidats possibles prennent une place, et il y en a désormais 8 au lieu de 4. Une requête « "nom" site officiel », sans ville, s'ajoute après la première. Les agrégateurs vus à la mesure entrent dans `domaines_interdits.txt`.

### D172. Nom d'un seul mot distinctif : SIREN obligatoire sur le site (phase 15, étape 3)
- **Constat** : Fermat (olympic.fermat.edu.vn), Bellon (fondationpierrebellon.org) et Ithis (ithishospital.com) avaient été retenus sur leur seul nom dans un titre.
- **Règle.** La preuve par le nom (titre du site ou mentions légales) n'est acceptée que pour un nom qui a au moins deux mots distinctifs (4 lettres ou plus, ni généraux, ni formes juridiques, ni nombres). Sinon il faut le SIREN, le SIRET ou le numéro de TVA. Cela vaut aussi pour les autres noms (D167) : « Toshiba Île-de-France » n'a qu'un mot distinctif.
- **Effet attendu** : moins de faux, mais certains sites justes trouvés par le titre seul (Neurones, WeTradeLocal, Degetel…) exigent maintenant leur SIREN dans les mentions légales. La mesure le dira.

### D170. Prompt d'analyse v2 : extraction sans le profil, jugement en un mot, Python note et plafonne (phase 15, étape 3)
- **Constats** (banc de départ) : la catégorie n'est juste qu'à 36,7 % ; le modèle met rarement « Hors sujet » et sous-note les offres moyennes ; à l'étape 1, il recopiait le niveau du profil au lieu de celui de l'offre, et ne voyait que 2 000 caractères.
- **Appel 1, extraction** (`offres/analyse_v2.py`) : il ne voit pas le profil et lit la description entière (jusqu'à 8 000 caractères). Il donne niveau et exigence, durée, date de début, alternance seulement, années d'expérience exigées, permis exigé, certifications exigées, diplôme d'État exigé. Python contrôle chaque valeur contre le texte (D98). Les exigences retrouvées dans le texte deviennent des lignes structurées, jugées par les mêmes règles que D169.
- **Appel 2, jugement** : avec le profil, sur la description raccourcie (`IA_LONGUEUR_DESCRIPTION`), un mot parmi Très bien, Bien, Moyen, Faible et Hors sujet, chacun défini. L'arbre de décision est ordonné :
  1. hors sujet (domaine, postes à éviter, ce n'est pas le bon contrat) ;
  2. adéquation des missions ;
  3. réserves, en descendant d'un cran une seule fois.

  Niveau, durée, dates, permis et certifications ne comptent pas : ils sont vérifiés à part.
- **Python** convertit le mot en note (Très bien 9, Bien 7, Moyen 5, Faible 3, Hors sujet 1), décide l'éligibilité (plafond 3 si inéligible) et plafonne : un niveau souhaité deux crans ou plus au-dessus du profil donne Moyen au plus, à la place du malus de 1 à 2 points de v1.
- **Mesure** (D, `scripts/banc_ia/decouper.py`) : le jeu annoté est coupé en deux moitiés fixes (graine 15, réparties par mode), 69 offres de réglage et 68 de test. Le prompt ne s'ajuste que sur la moitié réglage. La moitié test sert à la mesure finale seulement : v1 contre v2 avec ministral-3:3b, puis v2 avec ministral-3:8b. Les bancs lisent les seules variables `IA_*` du `.env`. `banc_analyse.py --version v1|v2`.
- **Réglage** (moitié réglage seulement, ministral-3:3b, 1 essai, 69 offres) :

  | Passage | Éligibilité | Catégorie exacte | Écart moyen |
  |---|---|---|---|
  | 1 | 87 % | 26 % | 1,14 rang |
  | 2 | 87 % | 36 % | 0,88 rang |
  | 3 | 87 % | 49 % | 0,61 rang |

  1. Arbre tel que conçu : le modèle met « Hors sujet » partout où le poste n'est pas dans les types de jobs qui conviennent.
  2. Étape 1 resserrée : Hors sujet seulement pour ce que le profil écarte explicitement ; en cas de doute, étape 2.
  3. Le modèle doit recopier la phrase du profil qui impose Hors sujet (`hors_sujet_car`) ; Python ne garde Hors sujet que si elle vient d'un champ d'exclusion (types de jobs à éviter, ce qu'il préfère éviter, domaines recherchés hors job), sinon Faible.
- **Mesure finale** (moitié test, 68 offres jamais regardées avant, 1 essai, température 0, variables `IA_*` du `.env`) :

  | | v1, 3b | v2, 3b | v2, 8b |
  |---|---|---|---|
  | Éligibilité juste | 60,3 % (26 faux éligibles) | 72,1 % (18) | 70,6 % (19) |
  | Faux inéligibles | 1 | 1 | 1 |
  | Niveau extrait juste | 86,8 % | 89,7 % | 86,8 % |
  | Faux positifs de niveau | 0 | 0 | 0 |
  | Catégorie exacte | 32,4 % | 51,5 % | 55,9 % |
  | Écart moyen | 0,76 rang | 0,63 rang | 0,56 rang |
  | Réponses à 2 rangs ou plus | 4 | 8 | 6 |
  | Temps par offre | 23,3 s | 23,8 s | 50,2 s |
  | Réponses invalides | 0 | 0 | 0 |
- **Décision** : v2 devient le prompt de l'application (`IA_VERSION_ANALYSE`, défaut `v2`, `v1` pour revenir), avec ministral-3:3b. Le 8b gagne un peu en catégorie mais double le temps. Les tests d'avant restent épinglés sur v1, v2 a les siens.

### D173. Nom d'un seul mot : site accepté sans SIREN si le domaine est le nom et si l'adresse Sirene y figure (phase 15, étape 3)
- **Constat** (D172) : la règle « SIREN obligatoire pour un nom d'un seul mot distinctif » écartait Fermat et Bellon, mais aussi 7 sites justes (WeTradeLocal, AMUE, Theatre de la Ville, Degetel, Cartadis, Lexmark, Murex), dont les mentions légales n'affichent ni SIREN, ni RCS, ni TVA.
- **Règle.** Un tel site est accepté sans SIREN aux deux conditions suivantes ; sinon, SIREN toujours obligatoire :
  1. le domaine principal (sans sous-domaine ni extension) est exactement le nom distinctif simplifié (cartadis.com pour CARTADIS, lexmark.com pour LEXMARK INTERNATIONAL) ;
  2. l'accueil, la page contact (lien réel de l'accueil, une page de plus) ou les mentions légales portent le code postal ou la voie (au moins 8 caractères) d'une adresse Sirene de l'entreprise : l'établissement francilien en base, ou le siège donné par l'API Recherche d'entreprises (gardé dans `extra.adresse_siege`, même appel que D167).
- **Mesure** (groupe 4, mêmes recherches en cache) :
  - 14 justes, 2 faux, 11 non trouvés, contre 12, 2 et 13 avec D172 strict ;
  - Degetel et Cartadis retrouvés par leur code postal ;
  - Fermat et Bellon ne reviennent pas ;
  - 42,2 s par entreprise.
- Preuve enregistrée : `domaine_adresse`, avec ce qui a été trouvé et où (« domaine au nom de l'entreprise et code postal 94120 dans la page contact »).

### D174. Job : expérience exigée inéligible seulement au-delà de 12 mois d'écart (phase 15, étape 3)
- **Constat** (remesure avec le profil rempli) : 5 offres job exigeant 1 ou 2 ans d'expérience, annotées éligibles (« vente en magasin, accepté par le profil »), étaient écartées pour un profil de 3 mois.
- **Règle.** En job, l'offre est inéligible seulement si l'expérience exigée dépasse celle du profil de plus de 12 mois. Sinon elle reste éligible, plafonnée à Moyen (5), avec « Expérience demandée : 1 an » en tête de Ce qui coince (`shared/exigences.reserves`, appliqué par `appliquer_eligibilite`, en v1 comme en v2). La règle de l'alternance (2 ans ou plus) ne change pas.

### D175. Aucun permis et permis exigé, toute catégorie : inéligible (phase 15, étape 3)
- **Constat** (remesure) : pour 3 offres « Conducteur de bus », v2 extrayait « permis C » alors que le texte demande une autre catégorie ; le contrôle contre le texte rejetait la valeur, et l'offre restait éligible pour un profil sans permis.
- **Règle.** Quand l'extraction donne un permis exigé dont la catégorie n'est pas retrouvée dans le texte, mais que le texte parle bien de permis, une ligne « Permis : * - catégorie non lue (exigé) » est ajoutée. Un profil « Aucun permis » est alors inéligible (« permis exigé, tu n'as pas de permis »), comme pour toute catégorie lue. Un profil qui a un permis n'est pas écarté sur une catégorie incertaine ; un permis non renseigné ne bloque jamais.

### D176. Expérience écrite en lettres et en fourchettes (phase 15, étape 3)
- **Constat** (remesure) : pour 2 offres « Conseiller en gestion de patrimoine », v2 extrayait 3 ans d'expérience, mais le contrôle contre le texte, qui cherchait « 3 ans », rejetait la valeur.
- **Règle** (`shared/exigences.annees_dans_texte`) : le texte porte une durée d'expérience écrite en chiffres ou en lettres (un à dix), seule ou en fourchette (« 3 à 5 ans », « 3-5 ans » : la borne basse), avec ou sans « minimum » ou « au moins » (« 2 ans minimum », « au moins deux années »). L'extraction est gardée si son nombre d'années figure parmi celles-là.

### D177. Bac+5 exigé : stage de fin d'études, dernière année d'école d'ingénieurs ou de master, M2 (phase 15, étape 3)
- **Constat** (remesure) : 3 offres Bac+5 (un stage de fin d'études en école d'ingénieurs, deux alternances) restaient éligibles pour un profil Bac+2. Aucun mot d'exigence n'était écrit à côté du niveau, donc D103 les classait « souhaité » (plafond Moyen).
- **Règle** (`shared/eligibilite.BAC5_EXIGE`) : « stage de fin d'études », « dernière année d'école d'ingénieurs », « dernière année de master » (ou du cycle ingénieur) et « M2 » (« Master 2 ») valent Bac+5 exigé, même sans mot d'exigence et même avec « ou équivalent ». Les autres indices suivent toujours D103 : « idéalement en école d'ingénieurs (Bac+5) » reste souhaité. Les tests MOSS, qui encodaient l'ancienne lecture de « dernière année d'école d'ingénieurs ou Master 2 », sont mis à jour.

### D178. Alternance : diplôme préparé à plus d'un niveau au-dessus du niveau visé, inéligible (phase 15, étape 3)
- **Constat** (remesure) : une alternance Product Owner préparant un Bac+4/5 (ISCOD) restait éligible pour un profil qui vise un DEUST (Bac+2).
- **Règle.** En alternance, le niveau de l'offre (extrait puis contrôlé contre le texte) est celui du diplôme préparé. S'il dépasse de plus d'un cran le niveau visé du profil (champ « Niveau visé »), l'offre est inéligible (« diplôme préparé Bac+5, niveau visé Bac+2 »), qu'il soit exigé ou souhaité. Un cran au-dessus reste toléré (comme le niveau adjacent de D154). Un niveau visé non renseigné ne bloque pas.

### D179. Job : poste confirmé, senior ou expérimenté, traité comme le poste senior de l'alternance (phase 15, étape 3)
- **Constat** (remesure) : « Responsable commercial confirmé » restait éligible en job ; la règle « poste senior » n'existait que dans le prompt de l'alternance. Avec v2, un « Hors sujet » sans phrase du profil redescend à Faible, donc elle ne tenait plus non plus en alternance.
- **Règle** (`shared/exigences.poste_senior`, appliquée par Python) : en job et en alternance, un intitulé qui contient « confirmé », « senior » ou « expérimenté » (et leurs accords) rend l'offre inéligible (« poste confirmé ou senior »), comme l'annotation la classe. « Responsable » seul ne compte pas. Exception reprise de l'alternance : une offre déposée par un organisme de formation (marque `organisme_formation`) n'est pas concernée.
- Choix à confirmer : la règle de l'alternance donnait une note basse (0 à 2) ; ici l'offre devient inéligible, ce qui revient à la même catégorie (« Hors sujet ») et suit l'annotation.

**Point 8 de la remesure, métiers qualifiés sans exigence écrite** (frigoriste, technicien CVC, gestion locative) : aucune règle, décision de l'utilisatrice ; ils restent jugés par l'IA.

### D180. M2 exigé seulement après « en », « de », « niveau », « étudiant(e) », « préparez » (phase 15, étape 3)
- **Constat** (remesure après D177) : l'offre « Adjoint en scolarité », dont les missions citent les « dossiers d'entrée en Master 1 et Master 2 », devenait inéligible pour un profil Bac+1.
- **Règle.** « M2 » ou « Master 2 » reste un indice de niveau Bac+5. Il ne vaut exigé que précédé, à quelques mots près, de « en », « de », « niveau », « étudiant(e) », « préparez » ou « préparant », un article pouvant s'intercaler (« préparez un M2 », « étudiant en M2 », « niveau Master 2 »). Sinon D103 s'applique. « Stage de fin d'études » et « dernière année d'école d'ingénieurs ou de master » restent exigés (D177).

### D181. Annotation : « Assistant(e) administratif(ve) polyvalent(e) », 2 ans exigés, inéligible (phase 15, étape 3)
- Dans le jeu de référence (`banc_reference.json`) et la moitié test, l'offre job qui exige 2 ans d'expérience passe en attendu inéligible. Elle est cohérente avec D174 : 21 mois d'écart pour un profil de 3 mois, au-delà des 12 tolérés. Les autres offres qui exigent 1 an gardent leur annotation éligible (plafond Moyen par D174). Comme pour le CACES (point 2 de la remesure précédente), c'est l'annotation qui change, pas une règle.

### D182. Permis implicite pour les métiers de conduite (phase 15, étape 3)
- **Constat** (remesure) : 3 offres « Conducteur de bus » restaient éligibles pour un profil « Aucun permis » ; leur description stockée ne dit pas « permis ».
- **Règle.** `shared/referentiels/metiers_conduite.txt` liste les métiers de conduite : conducteur ou conductrice de bus, de car, d'autocar ou de poids lourd, conducteur PL, SPL ou routier, chauffeur et chauffeuse (y compris chauffeur-livreur et VTC), ambulancier et ambulancière. Un intitulé qui en contient un, sur des mots entiers et sans tenir compte des accents ni du pluriel, vaut « permis exigé, catégorie non lue ». Un profil « Aucun permis » est inéligible ; un profil qui a un permis ne l'est pas ; un permis non renseigné ne bloque pas. « Conducteur de travaux » et « chauffagiste » ne sont pas concernés.

### D183. Expérience exigée sans durée, poste « débutant accepté » : aucun changement (phase 15, étape 3)
- « Expérience : Expérience exigée » sans durée (Conseiller en gestion de patrimoine) ne rend pas inéligible : sans durée écrite, la règle job (D174) ne s'applique pas.
- « Responsable commercial Clients Directs Ouest », dont le titre ne dit pas « confirmé » et dont le texte indique « Débutant accepté », reste éligible. Ces offres restent comptées faux éligibles dans le banc : décision de l'utilisatrice.

### D184. Étiquettes du profil : la suggestion choisie et la saisie en cours sont gardées (phase 16)
Une certification choisie dans la liste suggérée remplissait le champ sans touche Entrée : aucune étiquette n'était créée et « Enregistrer » envoyait une liste vide (le serveur, lui, enregistrait bien). Désormais une valeur égale à une suggestion devient une étiquette dès qu'elle est choisie, une saisie non validée le devient quand on quitte le champ, et `collecter()` compte la saisie en cours (compétences et certifications). Test : enregistrer puis relire par l'API dans les trois modes (`tests/test_profil_parcours.py`).

### D185. « Ton parcours » : permis aligné sur les autres champs, aides sous le titre (phase 16)
- Permis : le fieldset perd le cadre du navigateur (titre au-dessus, sans trait) ; les cases prennent le style des domaines (bords arrondis, case cochée surlignée). « Aucun permis » coché décoche et désactive (grise) les autres cases, comme « Indifférent » pour les domaines : pour cocher un permis, on décoche d'abord « Aucun permis ».
- Certifications et compétences : la liste d'étiquettes vide est masquée, et le titre, l'aide et le champ sont regroupés comme un champ simple (5 px au lieu des 18 px qu'imposait l'espacement des blocs).
- Texte d'aide : partout sous le titre, au-dessus du champ (14 aides déplacées qui étaient sous le champ) ; dans les blocs composés (projets, documents, domaines, mail), l'aide est collée à son titre.

### D186. Revalidation des emails en base : examen en lecture seule, écriture en une transaction à la fin (phase 16)
- Avant : `--appliquer` ouvrait une session d'écriture pour tout le parcours, réseau compris, et ne commitait qu'à la fin ; un Ctrl+C sautait le commit (rien d'écrit, `autoflush=False` et aucune fonction appelée n'écrit en base), mais ce n'était garanti que par cette structure.
- Désormais : l'examen (sites, recherche web, décisions) se fait toujours sur la base ouverte en lecture seule ; Ctrl+C pendant l'examen affiche « rien n'a été écrit en base » (code 130). L'écriture vient ensuite, en une seule transaction courte. Une entreprise dont les adresses ont changé entre-temps, ou contactée entre-temps, n'est pas touchée.
- Constat sur la base après le `--appliquer` interrompu du 25/11 (comparaison en lecture seule avec `chasseur_v2_avant_revalidation_2026-11-25_0132.db`) : entreprises, candidatures, emails contactés, profils identiques ; seuls changent le mode essai du compte d'envoi de l'utilisateur 1 (activé) et le compteur d'envois du 25/11 (2 envois), sans lien avec le script : le script n'écrit ni l'un ni l'autre (vraisemblablement l'étape 12 du guide, envoi en mode essai).

### D187. Recherche web : plusieurs moteurs avec repli, arrêt après des échecs d'affilée (phase 16)
- Diagnostic (25/11) : ddgs 9.12.1, moteur non forcé (`backend="auto"` : Wikipédia et Grokipédia d'abord, puis les autres moteurs dans un ordre aléatoire, deux en parallèle), région `us-en`. Rythme : 3 à 6 s entre deux requêtes, 45 s de pause toutes les 15, et après un refus, 90 s d'attente puis un nouvel essai. Après le lancement interrompu, DuckDuckGo et Mojeek renvoient un captcha, Brave un 429.
- Règle : les moteurs de `RECHERCHE_BACKENDS` (.env) sont essayés un par un, dans l'ordre, région `fr-fr` ; le suivant seulement si le précédent refuse ou ne trouve rien. Défaut : `brave, mojeek, duckduckgo, yahoo, yandex`. Un nom inconnu est ignoré et journalisé.
- Mesure (`scripts/mesurer_moteurs_recherche.py`, 25 entreprises de référence qui ont un site, première requête du scraper, adresse bloquée) : Brave, Mojeek, DuckDuckGo et Google refusent les 25 requêtes (0,5 s chacune) ; Yahoo répond 15 fois (site officiel 3 fois), Yandex 22 fois (2 fois). Un moteur bloqué coûte moins d'une seconde : les moteurs habituels restent en tête, Yahoo et Yandex servent de repli. Mesure à refaire hors blocage pour départager les premiers.
- Après 5 requêtes d'affilée sans réponse d'aucun moteur, la recherche web s'arrête pour le lancement (journalisé) ; plus aucune attente de 90 s ; les autres sources du site restent essayées. Le lancement suivant la réautorise.
- Aucune API payante.

### D188. Site officiel d'après Wikidata, avant toute recherche web (phase 16)
- `spontanees/wikidata.py` interroge query.wikidata.org (SPARQL, public, gratuit, sans clé) : l'élément qui porte le SIREN (P1616) et son site officiel (P856). Seuls les SIREN sont envoyés, par lots de 100 au début d'un lancement, avec un User-Agent qui nomme le client sans contact personnel. Une panne ne bloque rien.
- Ordre des sources du site : déjà vérifié, Wikidata, LBA, offres, domaines devinés, recherche web. Un site trouvé par Wikidata compte comme vérifié dès que son accueil se lit (preuve « site officiel déclaré dans Wikidata pour le SIREN »), sans SIREN ni nom à trouver sur le site ; illisible, la source suivante est essayée.
- Mesure (`scripts/mesurer_wikidata.py`, 40 entreprises de `scraper_reference.json`) : 7 ont un site dans Wikidata, 6 justes (France Université Numérique, Onisep, Amue, Neurones, PAP, Murex), 1 non tranché (« PARIS HOTEL DE VILLE », bred.fr : la référence n'a pas de site), aucun faux. 33 absentes de Wikidata.
- Les tests ne l'appellent jamais (conftest coupe `requests` du module).

### D189. Ce que voit l'IA : num_ctx jamais trop petit, description coupée signalée (phase 16)
- Caractères de description lus (v2) : extraction 8 000 (`LONGUEUR_EXTRACTION`), jugement `IA_LONGUEUR_DESCRIPTION` (2 000 dans ton .env). Dans ta base, la description la plus longue fait 5 035 caractères : l'extraction lit toujours tout ; le jugement coupe 137 offres sur 267 (5 sur 10 en alternance, 44 sur 130 en job, 88 sur 127 en stage).
- Mesure (`voir_texte_ia.py --analyser --num-ctx 16384`, 5 offres de stage les plus longues, ministral-3:3b) : extraction 1 583 à 1 687 tokens lus, environ 100 écrits ; jugement 1 559 à 1 581 lus, jusqu'à 253 écrits ; 4,1 à 4,3 caractères par token. Ton `IA_NUM_CTX=4096` suffit aux limites actuelles. Modèle chargé avec 16 384 : 3,3 Go.
- Règle : avant chaque appel à Ollama, le prompt est estimé à 3 caractères par token (prudent), plus 1 024 tokens de réponse, arrondi au millier ; num_ctx envoyé = le plus grand de `IA_NUM_CTX` et de cette estimation, plafonné à 16 384. Avec tes réglages, 4 096 reste envoyé (pas de rechargement du modèle). `prompt_eval_count` et `eval_count` de chaque réponse sont lus (`shared.ia.dernier_appel`) ; une fenêtre pleine (lus + écrits à moins de 32 tokens de num_ctx) est journalisée.
- Description coupée : ligne « ✂️ Description coupée pour l'IA » dans le journal (caractères lus par chaque appel), et, dans le détail de l'offre, l'étiquette « Description longue : l'IA en a lu les 2 000 premiers caractères sur 3 412 pour la note » (marque `description_coupee:<lus>` dans `candidatures.marques`, mise à jour à chaque analyse, sans migration).
- `scripts/banc_ia/voir_texte_ia.py` : texte exact des deux appels, coupure et texte perdu ; `--analyser` lance les appels et affiche catégorie, prompt_eval_count et num_ctx.

### D190. Entreprises à contacter : origine affichée, filtre par origine, transverses facultatives (phase 16)
- Chaque entreprise dit pourquoi elle est là, calculé à la lecture (code NAF rév. 2 ou 2025 de l'entreprise comparé aux secteurs du profil actuel, colonne `sources`), sans migration : « Informatique » (cœur de métier, libellé court ajouté à `correspondance_naf.json` ; « Immobilier » pour C15), « Grande entreprise, service informatique interne » (transverse), « La Bonne Alternance, recrute des alternants dans ton métier », « Secteur choisi dans ton profil », « Tous les secteurs », ou « Sirene, hors des secteurs actuels de ton profil » si le profil a changé depuis. Une entreprise trouvée par les deux sources affiche les deux.
- Le filtre « Source » devient « Origine » : ton secteur, grandes entreprises (service interne), La Bonne Alternance, autres. Les entreprises déjà contactées, sans origine calculée, restent affichées.
- Profil, options de recherche : « Inclure les grandes entreprises qui ont un service interne de ton domaine » (cochée par défaut, `recherche.inclure_transverses`). Décochée, « Trouver des entreprises » ne cherche plus les transverses sur Sirene (journalisé) ; celles déjà trouvées restent, filtrables.

### D191. Grandes entreprises : candidature sur leur site carrières (phase 16)
- Grande entreprise : 500 salariés et plus (tranche Sirene ou LBA lue dans `extra.taille`), ou catégorie GE (`shared.tailles.grande_entreprise`).
- Sur le site vérifié (Wikidata en premier, D188), le scraper retient la page carrières parmi les liens « recrutement » de l'accueil puis du sitemap : d'abord un lien qui dit carrières, careers, recrutement, jobs, nous rejoindre, rejoignez-nous ou join us, sinon le premier (stage, alternance, talents). Gardée dans `extra.page_carrieres` pour toute entreprise.
- Pour une grande entreprise sans email avec cette page : onglet « Sur leur site carrières » et bouton « Postuler sur leur site carrières » (nouvel onglet), au lieu de « Sans contact » ; journal « 💼 Grande entreprise, candidature sur son site carrières » au lieu de « Aucun email » ; bilan du lancement « N grandes entreprises à contacter sur leur site carrières ». Une page carrières sur un autre domaine (plateforme de recrutement) n'est pas suivie.

### D192. Nom affiché : dénomination de l'unité légale d'abord, établissement ou enseigne ensuite (phase 16)
- Constat : « PARIS HOTEL DE VILLE » a le SIREN 552091795, celui de BRED BANQUE POPULAIRE ; bred.fr (Wikidata, D188) est donc juste. Le nom affiché venait de l'export LBA (`workplace.brand` ou `name`, sans `legal_name`).
- La fiche de l'annuaire Recherche d'entreprises (déjà demandée pour les autres noms, D167) donne aussi `nom_raison_sociale`, gardée dans `extra.denomination` ; pour Sirene, la dénomination est `denominationUniteLegale` (déjà en base). Le scraper la demande quand elle manque.
- Entreprises à contacter : « BRED BANQUE POPULAIRE · PARIS HOTEL DE VILLE » (dénomination, puis nom d'établissement ou enseigne s'il diffère) ; la liste des emails à valider montre la dénomination.
- Entreprises déjà en base : `scripts/completer_denominations.py` (lecture seule par défaut, `--appliquer` écrit en une transaction à la fin). Sur ta base : 18 entreprises LBA sans dénomination, 18 trouvées (dont BRED, FML YR BEAUTE pour Yves Rocher, LEO TSOU SAS pour Le Ju).

### D193. L'IA lit la description entière ; plafond de sécurité ; un seul num_ctx pour l'analyse (phase 16)
- Décision de l'utilisatrice : plus de coupure réelle. Les deux appels de la v2 (et la v1) lisent la description entière. `IA_LONGUEUR_DESCRIPTION` devient un plafond de sécurité (défaut 20 000 caractères) : s'il coupe, c'est journalisé (« Plafond de sécurité atteint ») et l'étiquette « Description longue » apparaît ; sinon rien. La lettre garde sa limite de 2 000 caractères (`LONGUEUR_DESCRIPTION_LETTRE`), inchangée.
- Un seul num_ctx pour les deux appels, calculé pour le plus grand prompt possible (profil maximal, description au plafond, tous modes, 3 caractères par token, 1 024 de réponse) : 10 240 avec le plafond de 20 000, jamais plus de 16 384.
- Mesure du rechargement (`voir_texte_ia.py --analyser`, 5 offres de stage les plus longues, modèle déchargé au départ, `load_duration` d'Ollama) : avant, num_ctx par appel (extraction 4 096, jugement 5 120), le modèle est rechargé à chaque appel (2,6 à 3,6 s), 41,6 s par offre ; après, num_ctx 10 240 pour les deux, un seul chargement au premier appel, 35,6 s par offre ; mêmes catégories. Mémoire : 2,7 Go (5 120), 3,0 Go (10 240).
- Banc, moitié test (68 offres, v2, ministral-3:3b, 1 essai, température 0), contre la v2 du 23/11 (2 000 caractères, num_ctx 4 096) : éligibilité juste 0,897 -> 0,882 (faux éligibles 7 -> 8, faux inéligibles 0 -> 0) ; catégorie exacte 54,4 % -> 54,4 % ; écart moyen 0,57 -> 0,57 rang ; temps moyen 21,97 -> 26,45 s (offres de moins de 2 000 caractères, texte identique : 20,5 -> 24,6 s ; plus longues : 24,7 -> 29,9 s). Six offres changent de catégorie ou d'éligibilité : 3 vers l'attendu (Secrétaire-assistant médical et conducteur de bus, Assistant acheteur, Stage développeur web full-stack), 3 s'en éloignent (Architecte logiciel, devenu éligible : l'extraction lit « bac+3 souhaité » au lieu de « bac+5 exigé » sur le même texte ; CACES 3 préparateur, Hors sujet -> Faible, toujours inéligible ; Chargé de gestion locative, Hors sujet -> Moyen). Deux de ces changements portent sur des offres de moins de 2 000 caractères, au texte inchangé : ils viennent du changement de num_ctx, pas de la longueur.
- Ton .env contient `IA_LONGUEUR_DESCRIPTION=2000` : tant que la ligne y est, elle reste le plafond et coupe à 2 000. La retirer (ou mettre 20000).

### D194. Analyse : num_ctx unique de 4 096, relevé seulement si besoin (phase 16)
- Remplace le num_ctx de 10 240 de D193, dimensionné pour le plafond théorique : plus grand prompt mesuré 2 271 tokens, réponse 265 au plus.
- Les deux appels d'une offre reçoivent le même num_ctx, 4 096 (pas de rechargement entre eux). Si le plus grand des deux prompts estimés (3 caractères par token) plus 512 tokens de réponse n'y tient pas, il est relevé au millier supérieur pour cette offre (16 384 au plus), avec une ligne « num_ctx porté de 4096 à N » dans le journal. Les offres de ta base (5 035 caractères au plus) restent à 4 096.
- Banc de contrôle (68 offres, v2, ministral-3:3b, 1 essai, température 0, description entière), comparé à la v2 du 23/11 (2 000 caractères, num_ctx 4 096) et au banc de D193 (num_ctx 10 240) :
  - éligibilité juste : 0,897 / 0,882 / **0,897** (faux éligibles 7 / 8 / 7, faux inéligibles 0 / 0 / 0) ;
  - catégorie exacte : 54,4 % / 54,4 % / **54,4 %** ; écart moyen 0,57 / 0,57 / **0,57** ;
  - temps moyen : 21,97 / 26,45 / **25,88 s** ; offres de 2 000 caractères ou moins : 20,5 / 24,6 / 23,8 s ; plus longues : 24,7 / 29,9 / 29,7 s.
  - Offres qui changent face au 23/11 : quatre, toutes de plus de 2 000 caractères (effet de la description entière) : Secrétaire-assistant médical et conducteur de bus (Moyen -> Hors sujet, attendu Hors sujet), Assistant acheteur (Hors sujet -> Moyen, attendu Moyen), Stage développeur web full-stack (Bien -> Très bien, inéligible, attendu Bien), Chargé de gestion locative (Hors sujet -> Moyen, attendu Hors sujet inéligible). Architecte logiciel et CACES 3 reviennent à leur résultat du 23/11.
  - Les offres courtes, au texte et au num_ctx identiques au 23/11, prennent encore 3,3 s de plus : ce surcoût ne vient pas du num_ctx (cause non établie : état de la machine ou d'Ollama).

### D195. Alternance : diplôme préparé lu par Python, sans dépendre de l'IA (phase 16)
- Constat : « Architecte logiciel » écrit « Dans le cadre de la préparation du titre Architecte des Systèmes d'Information - Bac+5, niveau 7, nous recherchons […] un(e) alternant(e) » et « Vous êtes titulaire d'un Bac+3 en informatique […] et souhaitez poursuivre vos études en Bac+5 ». Pas de mot d'exigence près de « Bac+5 » : c'est le diplôme préparé (règle D178), pas un niveau exigé. Le contrôle Python acceptait la lecture « bac+3 » de l'IA puisque le texte cite aussi un Bac+3.
- Règle : `shared.eligibilite.niveau_prepare` lit le niveau d'un indice placé dans les 100 caractères qui suivent « préparation », « préparer », « préparez », « préparant », « prépare » ou « poursuivre vos études en », dans la même phrase. En alternance, D178 prend le plus haut niveau entre celui de l'IA et celui-ci.
- Vérification sur les 137 offres annotées (`banc_reference.json`, Python seul) : la règle se déclenche 2 fois (Product Owner / QA et Architecte logiciel), toutes deux inéligibles attendues ; aucun faux inéligible. Hors alternance, elle ne s'applique pas.

### D196. Références des bancs : seule scraper_reference.json est versionnée (ménage)
- `audit_exports/` est ignoré par git : aucune référence n'était versionnée.
- `scraper_reference.json` (entreprises, SIREN, sites officiels : données publiques) passe dans `scripts/references/`, versionné ; `audit_scraper.py`, `mesurer_wikidata.py` et `mesurer_moteurs_recherche.py` le lisent là par défaut (`audit_commun.REFERENCES`).
- Non versionnées, laissées dans `audit_exports/` : `banc_reference.json`, `banc_reglage.json`, `banc_test.json`, `banc_test_profils_a_jour.json` (profils complets des utilisateurs 1, 3, 4 et 5, état des candidatures) et `banc_emails_reference.json` (adresse nominative d'un tiers). Les scripts qui les lisent les reçoivent en argument : rien à changer.

### D197. Lettres PDF rangées dans DATA_DIR/lettres_pdf (ménage)
- Défaut de `LETTRES_PDF_DIR` : `DATA_DIR/lettres_pdf` au lieu de `lettres_pdf/` à la racine ; une valeur dans le `.env` reste prioritaire.
- La base stocke le chemin relatif à ce dossier (`candidatures.lettre_pdf`, « user_<id>/lettre_<hex>.pdf ») : aucune migration, seuls les fichiers bougent.
- `scripts/deplacer_lettres_pdf.py` : lecture seule par défaut (4 fichiers de user_1 à déplacer chez toi), `--appliquer` déplace, sous-dossiers compris, sans jamais écraser un fichier déjà présent ; application arrêtée.

### D198. Pièces jointes : fichiers sans nom répété ni suffixes empilés (ménage)
- Constat : le nom reçu par l'entreprise est le nom affiché de la pièce plus « .pdf » (`charger_pieces_jointes`), déjà propre (forme « Programme_X.pdf »). Le nom répété est celui des fichiers sur disque importés de l'ancienne application le 14/10 (forme « Programme_X_Programme_X.pdf », ou « Lettre_…_Lettre_…(tronqué) » sans extension), recopiés tels quels par l'import de l'ancienne base.
- Téléversement : la base du fichier perd un suffixe unique déjà présent (« _1a2b3c4d », fichier retéléversé) et une répétition (« A_A », ou « A_<début de A> » d'au moins 10 caractères) avant d'ajouter son suffixe unique.
- `scripts/renommer_pieces_jointes.py` : lecture seule par défaut ; `--appliquer` renomme les fichiers hérités et met à jour les chemins de tous les profils qui les citent, en une transaction (fichiers remis en place si l'écriture échoue), sans jamais écraser un fichier. Chez toi : 2 fichiers renommés ; le CV de stage (suffixe `_cd87164d`) garde son nom, le nom sans suffixe étant pris par l'autre CV.
- CV joints : en alternance, le CV du 14/10 (162 818 octets, nom sans suffixe) ; en stage, un autre fichier, celui du 12/11 (347 748 octets, suffixe `_cd87164d`) ; en job, aucun.

### D199. docs/ rangé, sorties de vérification hors de docs/ (ménage)
- Rapports `PHASE_*` et guides de fusion dans `docs/historique/` (liens de DECISIONS.md et RECETTE.md mis à jour) ; l'état des lieux du 7 octobre y devient `ARCHITECTURE_2026-10-07.md`, et `docs/ARCHITECTURE_ACTUELLE.md` est réécrit d'après le code (phases 15, 16 et ménage).
- `verification_*.json` et `test_pagination.json` ne sont lus par aucun code de l'application : ce sont les sorties des scripts de vérification des API (`verification_stage.json` sert aussi de jeu d'essai à `tests/test_intitules_stage.py`). Ils passent dans `scripts/verifications/<source>/` (versionné), où ces scripts écrivent désormais ; `docs/referentiels/` ne garde que les référentiels lus par le code (France Travail, table NAF de l'INSEE).
- `audit_exports/` (hors git) : 22 fichiers gardés (références, entrées des scripts, dernières mesures citées par D173 à D194), 34 déplacés dans `audit_exports/archives/` (dont l'export LBA brut, 787 Mo).
- `data/chasseur.db` et `data/emails_deja_envoyes.json` ne sont plus lus par l'application ; seuls `scripts/importer_contacts_historiques.py` (défauts de --source et --fichier, import ponctuel déjà fait) et un test de garde-fou du schéma de l'ancienne base (sauté si le fichier est absent) les citent. Ils peuvent être archivés.

### D200. Remise à zéro d'un utilisateur : scripts/remettre_a_zero.py
- `--utilisateur` obligatoire, lecture seule par défaut (base en `mode=ro`) : lignes et fichiers qui seraient effacés, table par table et mode par mode, et ce qui est gardé. Effacé, tous modes : `candidatures`, `offres_vues`, `entreprises`, `entreprises_modes`, PDF de `LETTRES_PDF_DIR/user_<id>/`. Gardé : tout le reste (profils et réglages, pièces jointes, compte et compteurs d'envoi, `emails_contactes`, fichiers partagés).
- Anti-doublon : l'envoi lit aussi `entreprises_modes.mail_destinataires`, effacé ici. Les adresses d'un envoi absentes de `emails_contactes` y sont recopiées, dans leur mode, avant l'effacement. Une candidature par le formulaire LBA n'a pas d'adresse : rien ne la retient, le script la compte.
- `--appliquer` refuse si l'application tourne (`main:app` ou `main.py` lancé depuis le projet) ou si un autre processus a la base ouverte, d'après `/proc` (absent : refus). Une seule transaction, `BEGIN IMMEDIATE` ; l'empreinte des lignes à garder (autres utilisateurs, tables gardées) est comparée avant et après l'effacement, et tout est annulé si elle change. Les PDF ne sont supprimés qu'ensuite (ni liens, ni autres fichiers) ; refus si `LETTRES_PDF_DIR` et `UPLOADS_DIR` se recouvrent.

### D201. Stage : champ « Ce que tu préfères éviter », envoyé au jugement
- Constat : en stage, `criteres_eviter` était admis comme preuve d'un « Hors sujet » (`CHAMPS_EXCLUSION`), mais n'était ni affiché dans « Mon profil » ni envoyé à l'IA.
- Même colonne qu'en alternance (pas de migration), propre au mode (jamais copiée). Profil, « Ce que tu cherches » : « Ce que tu préfères éviter ». Remplie, elle part dans le contexte du stage (« Préfère éviter », v1 et v2) et l'étape 1 du jugement v2 en fait un motif de hors sujet, comme en alternance ; vide, le prompt est inchangé.
- Mesure (4 offres RH, marketing, comptabilité, jugement seul, température 0,1, champ rempli en mémoire ; 2 passages, décision finale relevée au second) : « Hors sujet » 4/4, mais la phrase citée vient encore des missions visées 3 fois sur 4 et Python rétrograde ces 3 offres en « Faible ». Le champ ne suffit donc pas seul.

### D202. Stage : niveau minimal au-dessus de Bac+3 = inéligible
- Demande : stages de 1re ou 2e année, 3e au plus. En mode stage, si `niveau_detecte` (Python, borne basse d'une fourchette) dépasse Bac+3, exigé ou souhaité, l'offre est inéligible (« Bac+5 souhaité, Bac+3 au plus en stage »). Sans niveau écrit, rien ne bloque. Un profil déjà au-dessus de Bac+3 garde son propre niveau comme plafond. La règle d'avant (deux crans au-dessus, exigé) reste.
- Banc (27 stages) : 19 touchées, toutes annotées Bac+4 ou plus ; 12 déjà annotées inéligibles, 7 écartées en plus (dont la n° 13, Bien, et la n° 137, Moyen : accepté).

### D203. Stage : code métier ROME enregistré, hors informatique archivé
- `romeCode` est donné par l'API pour chaque offre (audit du 23/11 : 600/600 job, 56/56 alternance, 140/140 stage). Il est enregistré à la récupération dans `candidatures.code_rome` (migration 0018, vide pour les lignes existantes).
- Mode stage : code connu hors de M18, ou cartographie et météo (M1808, M1809, M1888, M1890, M1891, M1893), archivé sans IA avec la raison `hors_informatique` et la marque « Hors informatique (code métier) », filtrable dans les écartées. Gardée si l'intitulé contient un mot informatique entier ; code inconnu : gardée. Règle dans `shared/metiers_informatique.py`, appliquée à la récupération et avant l'analyse ; le bouton « Faire noter à nouveau » n'en dépend pas.
- Un profil de stage qui a choisi des domaines sans M18 n'est pas concerné ; avec M18 et d'autres domaines, ceux-ci sont gardés.
- Mesure sur les 50 offres de la base (codes lus sur les pages publiques à l'étape précédente, la base n'en avait pas) : 37 archivées, 13 gardées dont 7 par leur intitulé (trois offres « Développement RH » en profitent). Banc : 1 Hors sujet écarté (n° 123), aucun autre.

### D204. Règles Python avant l'IA
- Ordre : mots-clés et code métier, puis `raisons_sans_ia` (exigences structurées, niveau, niveau maximal en stage, diplôme préparé en alternance, durée et début en stage quand Python les lit seul), puis l'IA si l'offre reste éligible. Une offre écartée ainsi a le verdict `ineligible`, ses raisons dans « Ce qui coince », et pas de note (`score` vide, affiché « – »).
- Durée et début lus seulement dans une tournure sûre (« stage de 6 mois », « durée : 4 à 6 mois » : borne basse, « à partir de janvier 2027 ») ; une durée plus courte ailleurs, une souplesse (« flexible », « ou février ») ou un mois de la période du profil dans le texte laissent l'offre à l'IA.
- Banc (137 offres), règles Python seules : aucun faux inéligible en job (3 écartées) ni en alternance (5) ; en stage 19 écartées, dont les 7 de D202.
- Temps mesuré, les 50 offres de stage, une à une, hors base : avant 1 244 s (50 offres lues par l'IA, 24,9 s chacune) ; après 88 s (37 écartées par le code métier, 8 par les règles, 5 lues par l'IA, 17,7 s chacune). Codes métier fournis à la mesure : les 50 lignes de la base n'en ont pas. Sans eux, l'IA lirait 16 offres sur 50, qui ont pris 373 s dans la mesure « avant ». Profil modifié par l'utilisatrice entre les deux mesures (M18 recoché, « à éviter » rempli) : cela touche le prompt de jugement, pas les offres écartées.
- `analyser_offre(regles_d_abord=False)` pour les scripts qui mesurent le modèle (`verifier_ia_locale`, `tracer_niveau`) ; les bancs appellent directement la v2.

### D205. Champs de l'IA gardés jusqu'à la base
- `points_forts` n'était pas perdu : vide parce que le modèle n'en donne pas pour une offre hors sujet (vérifié sur la réponse brute). Un test couvre le trajet.
- `hors_sujet_car` était perdu entre la réponse et la base : gardé dans `candidatures.hors_sujet_car` (migration 0018), même quand Python rétrograde le Hors sujet en Faible ; « aucune » donne vide.
- Missions visées comme preuve de Hors sujet en stage : mesuré, **non codé** (condition non remplie). Profil du banc (M18, anciennes missions) : aucun changement (5 justes, 6 faux, moitié test 2 et 4). Profil actuel (domaines indifférents) : 0 gardé avant, après 5 justes et 11 faux (moitié test 2 et 6), dont le stage C++ (n° 17), le front-end (n° 137) et les stages cyber (n° 127, 130).

### D206. Description LBA : plafond IA_LONGUEUR_DESCRIPTION, coupure journalisée
- La récupération LBA coupait à 5 000 caractères en silence. Elle garde maintenant la description sous le plafond de l'IA (20 000 par défaut), et une coupure est journalisée. Les offres déjà en base ne changent pas.

### D207. Titre informatique : « développement » pas compté devant certains mots
- Complète D203 : « développement » ne compte pas s'il est suivi de « RH », « des ressources humaines », « commercial » (et ses accords), « business », « durable », « personnel » ou « des compétences ». Un autre mot informatique du titre garde toujours l'offre.
- Mesure sur les 50 offres de stage (codes des pages publiques) : 40 archivées au lieu de 37 ; les 3 « Développement RH » le sont, le stage simulateur reste gardé.

### D208. scripts/completer_codes_rome.py
- Offres France Travail sans `code_rome` : une requête à l'API par identifiant (lu dans le lien, vérifié contre `ref_offre`), seul `code_rome` est écrit. Lecture seule par défaut ; `--appliquer` refuse si l'application est lancée (avant et après les requêtes) et écrit en une transaction. Offre disparue (204, 404 ou 410), sans code, en erreur ou au lien d'un site partenaire : laissée telle quelle et comptée. Accès refusé : rien n'est écrit.
- Les codes de réponse d'une offre disparue n'ont pas été vérifiés sur la vraie API (identifiants non lus) : dans tous les cas le code reste vide.

### D209. Description France Travail : coupure journalisée
- La limite de 10 000 caractères reste ; pour chaque nouvelle offre coupée, une ligne dans le journal de la recherche (longueur et caractères gardés).

### D210. Une couleur d'accent par mode
- Alternance inchangée (#0F766E), stage violet (#534AB7), job terracotta (#993C1D). Valeurs dans `static/css/modes.css`, chargé par `base.html` et `auth_base.html` ; le reste du CSS n'utilise que les variables. Tableau et contrastes dans DESIGN.md.
- Plusieurs états empruntaient l'accent (note « Bien », ✓ « Ce qui colle », messages de réussite, « validée », « complet », confirmation de lancement). Ils ont leurs propres variables `--succes*`, vertes dans tous les modes.
- Champ `couleur` de `shared/modes.py` (bleu, orange, vert) supprimé, ainsi que dans la réponse de `/api/mode` : l'interface n'en lisait que le mode. La couleur d'un mode n'est plus écrite que dans `modes.css`.
- Remplace D143 sur ce point (« un seul accent vert »).

### D211. Job : niveau maximal demandé et expérience par domaine
- Deux réglages du profil job (« Ton parcours »), dans `profils.recherche` (pas de migration), appliqués avant l'IA (D204) puis à nouveau sur ce qu'elle extrait. Une offre déjà notée ne change pas sans « Faire noter à nouveau ».
- **Niveau maximal demandé par l'offre** (`niveau_max_offre`, sans limite par défaut) : niveau minimal demandé, exigé ou souhaité, au-dessus = inéligible, « Niveau demandé trop élevé ». Sans niveau écrit : passe. Lecture de `niveau_detecte` complétée pour le job (`niveau_minimal_job`) : CAP/BEP et « sans diplôme » comptent dans la borne basse (« CAP ou BTS » passe avec Bac), « 500 m2 » n'est plus un M2 ni « licence IV » une licence.
- **Niveau lu seulement dans une phrase de recrutement**, dans les trois modes (`_de_recrutement`) : mots de la demande (niveau, titulaire, diplômé, formation, profil, vous êtes ou avez, étudiant, requis, souhaité), plus exigé, obligatoire, indispensable, minimum, idéalement, « préparez », école, université, études, césure, nécessaires pour ne rien perdre ; ou ligne qui commence par le diplôme (« - BTS SIO »). Un diplôme objet d'une mission (examens, auditions, jury, scolarité, dossiers, brochures) est ignoré si rien ne s'adresse au candidat dans la phrase. `niveau_prepare` (D195) garde sa propre fenêtre. Comparaison avant et après : sur les 137 offres annotées, seule la n° 99 du job (Adjoint en scolarité) change ; sur les 107 stages de la base, `niveau_detecte` ne change pas. Modifie un test de D180 (même texte, plus lu du tout).
- **Mon expérience par domaine** (`experience_domaines`, domaine et mois). Offre qui exige de l'expérience : éligible si le domaine exigé est un des miens et la durée tenue dans ce domaine (« Expérience exigée dans un autre domaine », « Expérience exigée trop longue »), sans les 12 mois de D174. Domaine non précisé (rien, ou « poste similaire ») : celui de l'intitulé s'il est reconnu, sinon durée comparée au plus long de mes domaines. « Débutant accepté » et « souhaitée » passent, même si l'IA extrait une exigence. Un domaine écrit mais inconnu du référentiel est un autre domaine. « Expérience exigée » sans durée : seul le domaine compte.
- Liste remplie : remplace D174 en job, plafond Moyen compris. Liste vide : D174, sur `experience_mois`, gardé sans être affiché en job. Le champ reste affiché en stage (plafond, D212) et en alternance (aucune règle ne l'y utilise).
- Domaine de l'offre : ligne France Travail (`experienceLibelle`), sinon `experience_exigee_domaine` (extraction v2), gardé seulement si le texte l'écrit tel quel près du mot « expérience ». Correspondance en Python par `shared/referentiels/domaines_experience.txt` (20 domaines, synonymes en mots entiers).
- Mesure, banc (100 offres job), Bac et relation client 3 mois, règles Python seules : textes tels quels, sans « (exigée) » (exportés avant D169), niveau 9 offres, expérience : seules les lignes « Expérience exigée » comptent. Lignes « N An(s) / N Mois » comptées exigées (audit du 23/11 : `experienceExige` vaut D ou E, jamais S) : niveau 9, expérience 36, ensemble 37 offres, dont 22 annotées éligibles. L'intitulé change la raison de 20 offres et en écarte 2 de plus par l'expérience (n° 62 Manutentionnaire ; n° 87 Gestionnaire de bases de données, déjà écartée par le niveau). Base : aucune offre job le 25/11, rien à mesurer.
- Extraction, `ministral-3:3b`, les 40 offres du banc qui exigent de l'expérience : éligibilité finale identique avec l'ancien et le nouveau prompt, 0 changement ; 1 offre écartée en plus après l'IA dans les deux cas (n° 88). Le modèle donne un domaine presque toujours, d'où le contrôle contre le texte (23 gardés sur 40). Un exemple dans le prompt était recopié : retiré. Stage et alternance non mesurés.
- Stage, règle mesurée, codée en D212 : expérience exigée supérieure à `experience_mois` (3) = inéligible. Banc (27 stages) : 0 écartée (« 0 An(s) » ou sans durée). Base (107) : 13 écartées (12 à « 1 An(s) », 1 à « 6 Mois »), toutes déjà archivées.

### D212. Stage : expérience exigée au-delà de celle du profil = inéligible
- Suite de la mesure de D211. En stage, une offre qui exige plus que « Expérience professionnelle, en mois » est inéligible, « Expérience exigée trop longue », avant l'IA sur la ligne France Travail, puis sur ce qu'elle extrait. Débutant accepté, expérience souhaitée, « 0 An(s) » et « Expérience exigée » sans durée passent. Champ vide : pas de règle.
- Alternance : seulement la règle des 2 ans (D169), comme avant, quels que soient les mois du profil. Règle essayée puis écartée : sur le banc (10 offres, lignes « (exigée) » remises), 4 écartées dont 1 seule en plus des autres règles, la n° 8 (Technicien systèmes et réseaux, « 1 An(s) »), annotée Bien. L'annotation reste éligible.
- Le job ne change pas (D211), sauf le point suivant.
- Stage et job, après l'IA : une durée extraite qui n'est écrite que dans une phrase de souhait n'est plus comptée exigée (`texte_sans_souhait`) : 0 changement sur les 68 extractions enregistrées du banc.
- Textes d'aide : en stage, l'offre qui exige davantage est écartée, vide jamais pour ça ; en alternance, l'offre qui exige 2 ans ou plus.
- Vérification, stage, profil à 3 mois : banc (27) 0 écartée, 0 faux écart ; base 13 stages sur 107, tous déjà archivés.

### D213. Campagne automatique quotidienne, validation et extinction par Telegram
- `scripts/campagne.py` (logique dans `spontanees/campagne.py`) : par mode, recherche d'emails par lots de 5 jusqu'à la cible, nouvelle recherche d'entreprises si la file est vide, garde-fous (durée, nombre d'entreprises, panne de la recherche web D187). Tous les modes sont préparés avant d'attendre les réponses : attendre le premier jusqu'à l'heure limite empêcherait le suivant.
- **Envoi** : `spontanees.envoi.main`, comme l'interface, avec deux paramètres : pause (2 à 5 min) et `autorises`, la liste d'entreprises et d'adresses montrée. Rien d'ajouté après le résumé ne part. Un envoi annoncé en mode essai ne devient jamais réel. Mêmes refus que l'interface (`verifier_avant_envoi`, sorti de la route). Plafond du jour : ce qui reste, moins ce qui attend une réponse.
- **Deux processus** : base en WAL, `busy_timeout` 30 s. L'envoi et la recherche d'emails réécrivaient tout le mode avec l'état lu au départ, ce qui aurait effacé le travail de l'autre processus : ils n'écrivent plus que les lignes touchées, et l'envoi est enregistré après chaque mail (au lieu de tous les 10). Verrous `flock` (`shared/verrous.py`, `DATA_DIR/verrous`) : campagne, et un par traitement de l'application.
- **Journal** : l'interface n'en gardait aucun en base (mémoire seulement). Table `campagnes` (migration 0019), bloc « Dernière campagne automatique ». `remettre_a_zero` l'efface.
- **Telegram** (`shared/telegram.py`) : l'ancien bot, supprimé (D136), passait par Gemini et l'API sans session ; client neuf de quatre appels. Clic accepté seulement si l'auteur et la conversation sont `TELEGRAM_CHAT_ID`, avec le jeton de la campagne. Le jeton du bot ne figure dans aucune erreur. Résumé non parti : rien n'est envoyé.
- **Extinction, veille** (`shared/extinction.py`) : deux minutes pour annuler, vérification des verrous avant et après, refus si le message d'annulation n'est pas parti. `rtcwake` écarté : `/dev/rtc0` demande root et polkit ne couvre que logind. Réveil par `WakeSystem=true` du minuteur utilisateur (CAP_WAKE_ALARM), vérifié avant chaque veille. La veille part 5 s après la fin du script : un service encore actif au réveil ne serait pas relancé par le minuteur. Règle polkit : `power-off` et `suspend` seulement.
- Réglages retenus : du lundi au vendredi à 7 h, réponse avant 16 h, plafond de 50 mails (30 stage, 20 job).
- Capot fermé, relevé le 25/11 sans rien modifier : sur secteur et session KDE ouverte, PowerDevil éteint l'écran sans mettre en veille ; sans session, logind met en veille (`HandleLidSwitchExternalPower` non réglé). Réglages et test dans CAMPAGNE.md.
- Pas mesuré : un réveil réel, un vrai message Telegram, une campagne réelle.

### D214. Campagne : réponse immédiate aux clics, réel ou essai annoncé
- Premier essai réel (25/11, stage, cible 2) : « query is too old » à chaque clic. Lus dans la boucle principale, les clics attendaient la fin d'un lot de recherche, d'un mail, ou du message « Voir d'abord » du clic précédent. Un fil à part (`_Ecoute`) les lit et répond à tous avant toute action ; les actions restent à la boucle principale. Panne de Telegram : une ligne au journal, nouvel essai toutes les 5 s. Le bouton « Annuler » cliqué pendant les dernières vérifications d'une extinction compte.
- Non prouvé : l'origine exacte du retard de 11:09 (clic « Envoyer » seul, rien d'autre en cours au journal). Mesure à 11:25, 8 connexions à api.telegram.org : 0,33 à 0,73 s, IPv4 et IPv6. Le processus a été trouvé suspendu (état T) à 11:26 : un processus suspendu ne répond à rien.
- Résumé et « Voir d'abord » disent « ENVOI RÉEL aux entreprises » ou « MODE ESSAI : les mails arriveront chez toi », en tête et juste au-dessus des boutons. Même réglage que l'interface : `comptes_envoi.mode_test`, par `exiger_compte_verifie`.
- **Adresse de maison mère : règle proposée, pas codée.** Base (25/11) : 5 adresses. Non .fr avec site vérifié en .fr : 0 (D162 écarte un autre domaine). Domaine d'un groupe étranger : 1, `info@konicaminolta.eu`, dont le site est vérifié par le titre seul (`nom_titre`). Sites vérifiés d'un groupe étranger : 3 sur 14 (Konica Minolta, Microsoft, Sage), les deux autres sans adresse. Mesure G4 (40 entreprises) : 2 sur 17 (The Body Shop, et Grill Burger vérifiée sur un homonyme australien), les deux par `nom_titre`. L'extension seule ne suffit pas : casd.eu porte le SIRET.
  - Cause : 8 domaines devinés au plus, remplis par deux formes longues du nom ; `konicaminolta.fr`, qui porte le SIREN dans ses mentions légales, n'a pas été essayé. 1686 entreprises à traiter sur 4980 ont plus de 8 domaines devinés.
  - Proposition : (a) `nom_titre` sur un site non .fr : adresse « à valider », jamais envoyée d'office ; (b) avant de le retenir, essayer le même nom de domaine en .fr, et le garder si le SIREN y est ; (c) deviner le .fr de chaque forme du nom avant les autres extensions. (a) toucherait 1 adresse sur 5 en base. (b) et (c) ne sont pas mesurées au-delà de Konica Minolta.

### D215. Sites en .fr d'abord, adresse d'un site hors .fr vérifié par le titre seul à valider
- Suite de D214, les trois règles sont codées. **(c)** `domaines_devines` : le .fr de chaque forme du nom, puis les .com, .eu, .io, toujours 8 au plus. **(b)** `preferer_fr` : site retenu hors .fr, le même nom de domaine est essayé en .fr et pris s'il porte le SIREN, le SIRET ou la TVA ; sinon rien ne change.
- **(a)** `titre_seul_hors_fr` : site hors .fr vérifié par `nom_titre` : ses adresses (règle ou IA) sont « à valider », à la main seulement, l'IA n'est pas appelée. `emails_douteux` les ajoute à la lecture, donc l'existant en base est couvert sans migration. Envoi groupé et campagne passent par `emails_valides` : elles ne partent pas. Adresses de La Bonne Alternance et saisies à la main non concernées.
- **Mesure** (25/11, base en lecture seule, mêmes réponses HTTP et recherches rejouées dans chaque bras ; identification seule). Référence (40, dont 27 tranchées) : 16 justes, 2 faux, 9 non trouvés dans les quatre bras (avant, (c), (b), les deux). Un des 2 faux est un artefact : `amue.fr:443` contre `amue.fr`. Échantillon (50 des 1686 au-dessus du plafond, graine 215) : 23 sites trouvés et 27 non trouvés dans les quatre bras.
  - Les 23, jugés à la main (pas de référence) : 14 justes par numéro ou Wikidata ; 7 sites du groupe ou d'une société sœur sans le SIREN, 6 avant (Imerys, Ancoris, Publicis Sapient, ITV Studios, Saretec, Excelya, plus Samsic avec (c)) ; 2 homonymes (Vigie Capital, Magic Dream : dirigeants et adresses différents au registre), 3 faux avant avec `samsic.pl`.
  - (c) change un seul domaine sur 90 : Samsic Facility Management, `samsic.pl` (filiale polonaise) devient `samsic.fr` (même siège et même directeur général au registre). Aucun faux ajouté, aucun site perdu. (b) : 26 sites hors .fr, 0 changement. Imerys : page refusée (403) au contrôle, jugée sur son nom de domaine ; Publicis, ITV, Saretec, Excelya : jugés sur leurs mentions légales ou leur nom, pas au registre.
  - Temps moyen par entreprise (médiane) : référence 23,7 s (15,2) avant, 24,0 (17,0) avec (c), 25,0 (17,1) avec les deux ; échantillon 73,6 s (71,7), 72,8 (77,8), 73,4 (76,9). Référence : recherches web du cache du 23/11 non comptées. (c) gagne 6,7 à 59,5 s sur 7 entreprises (domaine deviné avant la recherche web), coûte plus de 5 s sur 9, 33 s au plus.
  - Konica Minolta : site déjà en base, (c) seule garde `konicaminolta.eu` (essayé en premier), (b) prend `konicaminolta.fr` par le SIREN, 2,5 s puis 7,2 s. Sans le site en base, la recherche web trouve le .fr aujourd'hui dans les quatre bras, 24,5 s, ou 6,2 s avec (c).
- (b) et (c) gardées : aucun faux site ajouté. Limites : 90 entreprises ; 5 recherches web en échec sur 4 des 50 (1 sur 1 des 40), comptées sans résultat dans tous les bras ; un faux .fr vérifié par le titre (`magicdream.fr`) reste envoyable, (a) ne le voit pas.

### D216. Site vérifié par le titre seul : adresses à valider, quelle que soit l'extension ; onglet « Adresses à valider »
- **Mesure d'abord** (25/11, base en lecture seule, aucune IA). Sites vérifiés : 14 en base et 43 des 90 de D215 (20 de référence, 23 de l'échantillon). Preuve `nom_titre` : 8, soit 1 en base (Konica Minolta) et 7 des 90.
  - Un des 8 porte l'adresse Sirene de l'établissement : `samsic.fr` (85 Bd du Montparnasse, 75006). Il est **juste et prouvé** ; D215 le comptait « du groupe ».
  - Les 7 autres, titre seul : **4 faux** (Grill Burger ; Alliance Santé, d'après la référence ; Vigie Capital et Magic Dream, homonymes au registre), **2 du groupe** (Publicis Sapient, Konica Minolta Europe), **1 juste** (The Body Shop).
  - Adresses portées par ces 7 sites : 5. **3 sur les faux** (`contact@magicdream.fr` validée d'office ; `tb@vigie-cf.com` et `embersgrillandburger@gmail.com` douteuses), **2 du groupe** (`hiring@publicissapient.com`, `info@konicaminolta.eu`, validées d'office), **0 sur le site juste**. Samsic : 1, `marketing@samsic.fr`, douteuse.
- Titre + domaine identique au nom, **écarté** : laisserait passer 5 des 7, dont `magicdream.fr` et `alliancesante.net`. Titre + adresse Sirene : laisse passer Samsic seul, aucun des 4 faux.
- **Règle** : `titre_seul` remplace `titre_seul_hors_fr` (D215) : preuve `nom_titre`, toutes extensions. Adresses (règle ou IA) « à valider », IA non appelée, jamais envoyées par la campagne ni par l'envoi groupé ; l'existant est couvert à la lecture, sans migration. Adresses de La Bonne Alternance et saisies à la main non concernées. Nouvelle preuve `titre_adresse` (`adresse_sur_le_site`, mêmes critères que D173 : code postal ou voie dans l'accueil, les mentions ou le contact) : ses adresses suivent les règles habituelles.
- **Onglet « Adresses à valider »** (remplace la carte au-dessus de la liste) : toutes les entreprises en attente du mode, preuve et lien du site, « Valider » et « Rejeter » par adresse. Rejet (`rejeter_adresse`) : noté dans `extra.emails_rejetes`, une nouvelle recherche, une liste lue avant le rejet ou La Bonne Alternance ne la reprend pas (`_sans_rejetees`) ; réversible, « Valider quand même ».
- Corrigé au passage : une entreprise dont toutes les adresses attendent s'affichait « Prête à envoyer » (l'envoi, lui, ne la prenait pas).
- Vérifié dans Chrome sur une base temporaire : valider, rejeter, rétablir, tout valider, 390 px sans débordement.
- Limites : 7 sites et 5 adresses, les 14 sites de la base n'ont pas été rejugés ; 2 adresses du groupe, peut-être utiles, demandent un clic. `nom_mentions` (2 sites dans les 90, justes) n'est pas concerné. Vu, pas corrigé : `adresses_connues` ôte la première lettre d'une voie en B ou T (« 85 BOULEVARD » donne « OULEVARD »), la voie ne correspond alors jamais, le code postal oui.

### D217. Voie de l'adresse Sirene : le « B » de « BOULEVARD » n'est plus lu comme un indice
- `adresses_connues` ôtait le numéro puis un éventuel « bis, ter, b, t » sans exiger de fin de mot : « 85 BOULEVARD » donnait « OULEVARD », « 7 TERRASSE » « RASSE », « 10 BD » « D ». La voie ne correspondait alors jamais sur le site, le code postal oui. L'indice doit maintenant être un mot entier (`_NUMERO_DE_VOIE`) : « 85 BIS », « 85 B », « 85BIS », « 12 TER », « 3 T » sont ôtés, la voie reste entière.
- Base (26/11) : 576 adresses d'établissement sur 5002 étaient tronquées (BOULEVARD, BD, TERRASSE…). Aucune ne porte d'indice bis/ter : Sirene le donne à part, il n'est pas repris. La voie du siège (annuaire) n'était pas touchée : elle n'a pas de numéro.
- **Mesure** (base en lecture seule, identification seule, mêmes réponses HTTP et recherches dans les deux bras) : référence (40, dont 4 voies changées), échantillon de D215 (50, 6 voies changées), plus 60 entreprises tirées (graine 216) parmi les 239 de la base dont la voie change et dont le nom n'a qu'un mot distinctif, seules à pouvoir gagner un site par `domaine_adresse`. **0 site changé sur 150**, ni statut ni preuve : référence 16 justes, 2 faux, 9 manqués, 13 non tranchés avant et après ; échantillon 23 trouvés, 27 non ; lot ciblé 25 trouvés, 35 non. Mêmes sites que le bras retenu de D215 sur les 90. Temps identique (65,2 s en moyenne).
- Des 14 preuves par l'adresse (`domaine_adresse`, `titre_adresse`), 13 tiennent au code postal, trouvé avant la voie ; la voie seule n'a pas joué sur ces lots.
- Gardée : elle n'ajoute aucun faux site. Gain non mesuré au-delà : un site qui écrit la voie sans le code postal. Abréviations (« BD » en base, « boulevard » sur le site) non traitées.

### D218. Campagne : attente de la connexion à internet
- `shared/reseau.py` : connexion présente si `api.telegram.org` **ou** `www.wikidata.org` répond, quel que soit le statut HTTP. Un seul des deux en panne n'est pas une coupure : Telegram seul en panne garde le comportement de D213.
- **Démarrage** : la campagne vérifie la connexion avant tout, après l'ouverture du journal. Absente : pause, essai toutes les 30 s, reprise dès son retour (ligne au journal, avec la durée). Après 30 min : arrêt propre, état `arretee`, rien n'est cherché ni envoyé.
- **En cours** (`Campagne.reseau`, passé à `recherche_emails.main` et `envoi.main` ; l'interface n'en passe pas, elle ne change pas) :
  - recherche : vérifiée avant chaque lot. Une requête web sans réponse pendant une coupure n'est pas comptée (`erreurs_ddg`, échecs d'affilée de D187) : pause, puis la même requête. Une entreprise lue pendant une coupure est remise en l'état et refaite, sinon elle aurait été notée « site non vérifié » pour de bon. Une erreur de la recherche d'entreprises pendant une coupure n'arrête plus le mode ;
  - envoi : vérifiée avant l'envoi. Serveur SMTP injoignable pendant une coupure : pause, puis le même mail ; plafond réservé une seule fois ;
  - message Telegram non parti pendant une coupure : pause, puis un second essai (la liste « Envoyer » n'est plus perdue).
- **Après 30 min sans connexion**, à n'importe quel moment : arrêt propre (`arret` inclut `hors_ligne`), ni extinction ni veille (pas d'annulation possible). Verrou de la campagne libéré, puis message Telegram dès le retour : heure du début de la coupure, heure du retour, résumé. Essayé toutes les 30 s, 12 h au plus ; Ctrl+C ou SIGTERM l'abandonne.
- Tests avec un faux réseau piloté par la fausse horloge (`tests/test_attente_reseau.py`, 16) : sans la règle, 9 échouent et 3 ne peuvent pas tourner.
- Limites : une coupure qui revient avant la vérification d'après une entreprise passe inaperçue ; un mail coupé après son acceptation par le serveur partirait deux fois (non observé, le faux serveur ne le simule pas). Pas mesuré : une vraie coupure.

### D219. Campagne : connexion attendue jusqu'à l'heure butoir (remplace les 30 min de D218)
- Constat du 26/11 : campagne de 07:00 sans connexion, arrêtée à 07:32 (30 min de D218) ; connexion revenue vers 09:45, rien de lancé (seul le message de D218 est parti).
- `CAMPAGNE_HEURE_BUTOIR` (défaut `13:00`, `.env.example`, `CONFIGURATION.md`) : au démarrage comme en cours, la connexion est attendue jusqu'à cette heure du jour de la campagne, essai toutes les 30 s. Une coupure qui commence après 12:30 est attendue 30 min au moins : un trou de 30 s à 14:00 n'arrête pas une campagne qui envoie encore.
- **Retour avant la butoir** : la campagne part, ou reprend là où elle en était (mécanismes de D218 : même requête, même entreprise, même mail), et Telegram le dit : « 🌐 Connexion revenue à HH:MM, campagne lancée (coupure depuis HH:MM). », ou « reprise » en cours. Ce message n'attend pas une nouvelle fois s'il ne part pas.
- **Toujours absente à la butoir** : arrêt propre, ni recherche, ni envoi, ni veille, ni extinction ; verrou libéré ; au retour de la connexion, « 🌐 Connexion revenue à HH:MM, trop tard pour aujourd'hui, prochaine campagne vendredi 27/11 à 07:00. », suivi de l'heure de l'arrêt et du résumé. Prochaine campagne : `NextElapseUSecRealtime` du minuteur. Message attendu 12 h au plus et abandonné 10 min avant la prochaine campagne : un service encore actif empêcherait le minuteur de la lancer.
- Pas d'autre relance : l'attente se fait dans le même processus. Unité vérifiée (fichier et `systemctl --user show`) : `TimeoutStartSec=infinity`, `RuntimeMaxUSec=infinity`, oneshot : une attente de 6 h n'est pas coupée. Veille et extinction : proposées seulement par `_fin` et les boutons de fin, que la boucle principale traite ; pendant l'attente elle est bloquée dans `Reseau.attendre`, et après la butoir `arret` est vrai. Système (25/11, revérifié le 26/11) : KDE `AutoSuspendAction=0` sur secteur et batterie, logind `IdleAction=ignore` : pas de veille sur inactivité pendant l'attente. Reste : capot fermé sur batterie (D213).
- Tests (`tests/test_attente_reseau.py`, 24, fausse horloge et faux réseau) : retour à 09:00, retour à 14:00, coupure à 10:00 et retour à 11:00 (veille réglée, demandée seulement après le retour), coupure en cours d'envoi après 12:45, butoir réglable et lue du `.env`, message abandonné avant la prochaine campagne. Sans la règle : 12 échouent.
- Limites : « coupure depuis » est l'heure où la campagne l'a vue (fin du lot en cours), pas celle de la coupure réelle. Une connexion instable donne un message par coupure. Pas mesuré : une vraie coupure de plusieurs heures.

### D220. Distance au domicile et à l'école : affichée, triée, filtrée, jamais une règle
- **Points de départ**, propres à chaque mode (`profils.recherche`) : « Ton adresse » et « Adresse de ton école », facultatives, dans « Ce que tu cherches ». Situées par l'API Adresse (`GEOCODAGE_URL`, défaut api-adresse.data.gouv.fr, qui relaie vers la Géoplateforme de l'IGN) une seule fois, à l'enregistrement d'une adresse nouvelle ou modifiée (`shared/geocodage.py`) ; gardées dans `recherche.points_depart` avec le libellé reconnu, affiché sous le champ. Adresse vidée : point retiré. Score de l'API sous 0,4, adresse inconnue ou service injoignable : refus en 400 avec le nom du champ, rien n'est enregistré. Pas copiées entre modes.
- **Rayon proposé** (`recherche.rayon_km` : 5, 10, 15, 20, 30 ou 50 km, ou aucun) : choix par défaut du filtre « Moins de N km » des pages Offres et Entreprises, quand un point de départ existe.
- **Lieu des offres** (migration 0020 : `candidatures.latitude`, `longitude`, `precision_lieu`) :
  - France Travail : `lieuTravail.latitude` et `longitude` (« exact »), sinon centre de la commune (`lieuTravail.commune`, code INSEE), sinon code postal, sinon département du libellé (« approx »).
  - La Bonne Alternance : `workplace.location.geopoint.coordinates` (présent pour 4 141 objets sur 4 141, `scripts/verifications/lba/verification_api.json`), sinon code postal de l'adresse.
  - Offres déjà en base : calculé à la lecture d'après le lieu affiché (code postal de l'adresse, sinon département « 92 - Nanterre ») ; rien n'est réécrit.
- **Lieu des entreprises** (`entreprises.extra.geo`, sans migration) : Sirene, centre de la commune (`codeCommuneEtablissement`, gardé dans `extra.code_commune`) ; LBA, geopoint ; sinon, et pour les entreprises déjà en base, code postal puis département.
- **Table des communes** (`shared/referentiels/communes.json.gz`, 349 Ko, versionnée ; `scripts/construire_communes.py`, lancé à la main) : centres des 34 868 communes (« Communes et villes de France », Ville de rêve, data.gouv.fr), communes de chaque code postal (base officielle de La Poste), centres des 45 arrondissements de Paris, Lyon et Marseille (API Adresse, absents du premier fichier) ; tout sous Licence Ouverte 2.0. Centre d'un département : moyenne des centres de ses communes. Code postal de plusieurs communes : la première, « approx ».
- **Calcul** (`shared/geo.py`) : haversine, au plus proche des deux points. Affichage « 6 km », « moins de 1 km », « ≈ 12 km » si le lieu n'est connu qu'au département ou à un code postal partagé ; le volet de l'offre donne la distance à chaque point (« 6 km de chez toi, 3 km de ton école, à vol d'oiseau »).
- **Pages** : Offres, filtre « Distance » (Moins de 5 à 50 km) et tri « Plus proches » (offres sans lieu connu à la fin) ; Entreprises à contacter, mêmes filtre et tri sur la liste affichée. Une offre ou une entreprise sans lieu connu n'entre dans aucun rayon. Sans point de départ, filtre et tri désactivés avec une aide. L'ordre de la recherche d'emails et de l'envoi ne change pas.
- **Aucune règle d'éligibilité, aucun archivage, aucune note** ne dépend de la distance : un test vérifie que les modules d'éligibilité et d'analyse n'importent pas `shared.geo`.
- **Non mesuré** : `audit_exports/audit_champs_france_travail.json` ne compte que les clés de premier niveau (`lieuTravail` : 600/600 job, 56/56 alternance, 140/140 stage), pas `latitude` ni `longitude`. Le script compte désormais `lieuTravail_cles` et `lieuTravail_coordonnees` (avec, sans) : à relancer (`scripts/audit_champs_france_travail.py --user 1 --max 600`). Sans coordonnées, le centre de la commune prend le relais.
- Tests : `tests/test_distance.py` (17, faux service d'adresses).

### D221. Paragraphe de lettre : aucune entreprise, aucun outil ni aucune compétence hors du profil
- **Contrôle** (`shared/anti_invention.py`, sans IA), après chaque rédaction du paragraphe : les termes cités qui peuvent être une entreprise, un outil, un langage ou une compétence sont relevés (référentiel `shared/referentiels/termes_techniques.txt`, en minuscules aussi ; sigles ; mots à chiffre ou à signe comme C++, C#, Node.js ; casse mixte ; noms propres hors début de phrase, sauf mots courants : mois, Madame, Paris...). Chacun doit être écrit dans le profil : compétences, expérience, projets, formation, établissement, ce qu'elle vise, langues, certifications, domaines d'expérience, lettre type. Comparaison sans accents ni casse, au pluriel en s, sans point, tiret ni espace (« Power BI » = « powerbi »), jamais sur un morceau de mot (« Java » n'est pas dans « JavaScript »).
- **Deux sortes d'inventions** : « absent » (ni dans le profil ni dans l'offre : « mon stage chez Thales ») ; « attribué » (outil ou compétence de l'offre seulement, dans une phrase où la personne se l'attribue : maîtrise, connaissances, expérience, compétences, utilisé, développé, réalisé, formé, sais ; sauf si elle dit vouloir l'apprendre : découvrir, apprendre, me former, m'initier, progresser). Citer l'offre reste permis (« la mission sur React m'attire ») ; l'entreprise de l'offre et les simples noms propres ne sont jamais « attribués ».
- **Second essai, puis refus** (`rediger_paragraphe_verifie`) : un paragraphe qui invente est redemandé une fois, avec les termes relevés à ne plus employer ; encore une invention : `ParagrapheRefuse` (400), affiché « Paragraphe non rédigé : Paragraphe refusé, même après un second essai : il cite « X », absent de ton profil et de l'offre ... Si c'est vrai, ajoute-le à ton profil ... ; sinon, écris le paragraphe toi-même. » Toujours deux rédactions au plus : le second essai pour la longueur (D109) n'a lieu que si le premier n'invente rien.
- `scripts/verifier_ia_locale.py --lettre` montre la sortie brute de chaque modèle (`controle=False`) et dit à côté ce que le contrôle aurait relevé.
- **Revendication près du terme** : le mot qui revendique doit précéder le terme de 8 mots au plus, ou le suivre de 3 au plus (« React, que je maîtrise »). Règle d'abord sur la phrase entière : sur le banc, l'outil CRM de l'offre était attribué à tort parce que « compétences » figurait plus loin dans la phrase.
- **Mesure** (`scripts/banc_ia/mesurer_anti_invention.py`, `ministral-3:8b`, réglages IA par défaut, 34 offres du banc : 10 alternance, 12 job, 12 stage ; 1 rédaction par offre, température 0,6, 25 min) :
  - annotation provisoire faite par Claude à la lecture des 34 paragraphes, à confirmer (`audit_exports/anti_invention_ministral-3_8b_20261127_052328_annote.json`) : aucune entreprise ni aucun outil sortis de nulle part ; 1 invention, n° 30 (« approfondir mon expérience ... en développement full-stack », profil sans full-stack) ;
  - premier réglage (phrase entière, sans « full-stack » au référentiel) : 1 relevé à tort (CRM, offre n° 6 : le second essai passait, en perdant la mention de l'outil), l'invention n° 30 manquée ;
  - réglage retenu (revendication près du terme ; full-stack, front-end, back-end, CI/CD, low-code au référentiel) : 1 invention attrapée sur 1, 0 manquée, 0 relevé à tort, 33 paragraphes propres non relevés ; aucun paragraphe refusé à tort ;
  - limites : le réglage a été fait sur ces mêmes 34 paragraphes (pas de moitié de test) ; une seule invention réelle ; le second essai de l'offre n° 30 n'a pas été rédigé (elle n'était pas relevée pendant la rédaction), le refus après second essai n'est donc mesuré sur aucune vraie invention. Les affirmations vagues sans terme (« des qualités que j'ai pu développer dans mes expériences antérieures », offres job n° 13, 17, 18) ne sont pas du ressort de ce contrôle.
- Tests : `tests/test_anti_invention.py` (17, fausse IA).

### D222. Typographie française des textes produits, sans IA
- `shared/typographie.py`, `typographier(texte)`, appliqué au paragraphe rédigé par l'IA, à la lettre assemblée (lettre type comprise) et à son bloc destinataire (même texte dans l'en-tête du PDF et dans la lettre), à l'objet et au corps de l'email des candidatures spontanées (interface et campagne). Une lettre modifiée en entier à la main est gardée telle quelle.
- **Règles** : espace insécable (U+00A0) avant « : », « ; », « ! », « ? » qui terminent une phrase ou une partie de phrase (suivis d'une espace, d'un retour à la ligne, de « » » ou de la fin : « 14:30 » ne change pas) ; une seule insécable à l'intérieur de « » ; guillemets droits "…" remplacés par « … » par paires sur la ligne (nombre impair : ligne inchangée) ; apostrophe droite entre deux lettres remplacée par ’ ; espaces répétées réduites à une, retours à la ligne et retrait de début de ligne gardés. Insécable ordinaire partout, pas d'espace fine : une seule règle, rendue par toutes les polices du PDF et des messageries.
- **Jamais touchés** : adresses email, URL (la ponctuation qui suit un lien est corrigée, pas le lien), code entre accents graves, balises `{…}` (`{portfolio}` resté à compléter, D125), « clé:valeur » sans espace, C++, C#, Node.js.
- Appliquée deux fois, la correction ne change rien (testé). L'en-tête Subject du mail garde l'insécable : `shared/smtp._une_ligne` réduit tout autre blanc (retours à la ligne compris, contre l'injection d'en-têtes) à une espace. L'aperçu surligne le paragraphe tel qu'il est dans la lettre, insécables comprises.
- Tests : `tests/test_typographie.py` (36) ; textes attendus des tests de la lettre, du PDF et du mail passés par `typographier`.

### D223. Jooble : API officielle, extrait seulement, quota compté, jamais de lecture de ses pages
- **Conditions et documentation lues le 27/11/2026** (help.jooble.org, « REST API documentation », modifiée le 11/11/2026 ; jooble.org/info/terms, en vigueur depuis le 08/01/2019) :
  - quota de l'offre gratuite : 100 requêtes par jour et par clé, pour un pays ; remise à zéro à minuit UTC ; 429 au-delà ; aucune limite à vie écrite. Une clé par site national : il faut celle de fr.jooble.org pour la France ;
  - requête `POST https://<pays>.jooble.org/api/<clé>` (keywords, location, radius, page, ResultOnPage, salary, companysearch) ; réponse `totalCount` et `jobs` : title, location, snippet (« extrait »), salary, source, type, link (page de Jooble), company, updated, id ; aucun champ de texte complet ;
  - aucune mention de source ni logo exigés dans les pages lues. Les conditions générales interdisent de modifier le contenu (3a), de le republier sans accord (4i), et tout accès automatique au site (4m : robots, crawlers, « any other automatic process ») ; elles renvoient à des « Jooble API Terms of Use » introuvables. Usage personnel : téléchargement et consultation permis « for personal use » sans modification.
- **Ce que fait le Chasseur** (`offres/jooble.py`) : seulement l'API, avec la clé `JOOBLE_API_KEY` (adresse `JOOBLE_URL`, défaut `https://fr.jooble.org/api/`). L'extrait est gardé tel quel (balises retirées pour l'affichage), avec le type, le salaire et « Annonce publiée sur : <source> (via Jooble) » ; l'offre porte la marque « Description partielle » ; la source affichée est « Jooble ». Le lien (page jooble.org) s'ouvre seulement dans le navigateur : **le Chasseur ne le suit jamais**, ni vers jooble.org ni au bout de ses redirections (conditions 4m ; jooble.org est dans `shared/referentiels/sites_emploi_interdits.txt`). Le texte complet n'est donc jamais lu pour une offre Jooble : demandé en complément, ce point n'est pas codé.
- **Quota** (`shared/quotas.py`) : chaque requête est comptée avant d'être faite, application et campagne confondues (fichier `DATA_DIR/quotas/jooble.json` sous flock) ; plafond `JOOBLE_PLAFOND_JOUR` (80 par défaut, jamais plus de 100) ; au plus 10 requêtes par recherche. Plafond atteint ou 429 : arrêt propre, offres déjà reçues gardées, plus aucune requête avant minuit UTC ; 403 (clé refusée) ou clé absente : arrêt, message dans le journal. La clé est dans l'adresse de l'API : l'adresse n'est jamais journalisée.
- **Recherche** : mots-clés « Mots-clés pour Jooble » du profil (5 au plus), sinon ceux du mode (stage : stage informatique, stage développeur, stage administrateur systèmes réseaux ; job : job étudiant, temps partiel étudiant ; alternance : alternance informatique, alternance développeur) ; lieu « Île-de-France » ; 20 offres par page. Offre gardée si elle est du mode (`shared/sources_offres.offre_du_mode` : stage, stagiaire, intern dans le titre ou le type ; job : temps partiel, étudiant, week-end... dans le titre ou le type, ou tournure nette dans le texte ; ni stage ni alternance dans le titre d'un job) et si son lieu écrit est en Île-de-France (`shared/geo.situer_texte` : noms des 1 282 communes et arrondissements d'Île-de-France, noms des départements, numéro entre parenthèses ; table des communes complétée, `scripts/construire_communes.py`).
- **Doublons** : une offre au même titre, à la même entreprise et dans la même ville (normalisés : sans H/F, CDI, stage ; sans forme sociale ; arrondissements ramenés à la ville) qu'une offre France Travail du mode n'est pas ajoutée ; une entreprise inconnue n'est jamais un doublon.
- **Règles** : l'offre entre « non analysée », comme les autres ; les règles Python s'appliquent sur l'extrait et ne rendent inéligible que ce qu'elles lisent (sans niveau, durée ni expérience écrits, rien ne bloque ; testé). Aucune règle ne repose sur la note de l'IA pour archiver.
- **Profil** : case « Jooble » dans « Ce que tu cherches », propre à chaque mode, décochée par défaut (`recherche.sources`).
- **Mesure à faire** (`scripts/mesurer_jooble.py --user 1`, ta clé, 12 requêtes au plus par mode, comptées) : offres reçues et du mode en Île-de-France, longueur de l'extrait, présence de la date, du lieu, du type, de l'entreprise, doublons avec France Travail ; réponses brutes dans `audit_exports/jooble_brut_<date>/`. Pas encore lancée : aucun chiffre ici.
- Tests : `tests/test_jooble.py` (10, fausse API).

### D224. Sites carrières des entreprises : API publiques des logiciels de recrutement
- **Documentation lue le 27/11/2026** : Lever (README `lever/postings-api` : « all published job postings are publicly viewable. These jobs may be scraped by third parties »), Greenhouse Job Board API, SmartRecruiters Posting API, Ashby « Public Job Posting API », Workable (`/api/accounts/<sous-domaine>`, section des points publics) : publiques, documentées, sans clé pour la lecture, faites pour alimenter un site carrières ; aucune interdiction d'usage écrite. Recruitee : publique aujourd'hui, mais un jeton de l'entreprise sera exigé à partir du 10 février 2027 (un 401 est alors signalé et l'entreprise sautée). Écartés : Teamtailor (documentation illisible, rien de vérifié), Welcome Kit (clé et partenariat exigés).
- **Détection** (sans réseau en plus) : pendant la recherche d'emails sur le site vérifié (D160, D191), les pages lues et les liens « recrutement » sont cherchés pour les adresses et scripts de ces logiciels (`offres/ats.detecter` : jobs.lever.co/<site>, boards.greenhouse.io/<jeton> et `embed/job_board?for=`, careers.smartrecruiters.com/<id>, jobs.ashbyhq.com/<nom>, apply.workable.com/<sous-domaine>, <sous-domaine>.recruitee.com) ; gardé dans `entreprises.extra["ats"]` (type, identifiant, page où il a été vu). Une entreprise déjà en base est aussi reconnue à sa page carrières ou à son site enregistrés.
- **Récupération** (`offres/ats.py`), case « Sites carrières des entreprises » du profil du mode : 30 entreprises au plus par recherche, une requête par entreprise (SmartRecruiters : pages de 100, 10 au plus, puis le détail des seules offres gardées), une seconde entre deux requêtes. Texte complet de l'API (HTML rendu en texte), offres du mode (mêmes règles que D223), en France et en Île-de-France. Source affichée « Site carrières (Lever) » etc., entreprise = son nom dans la liste. Les pages des offres ne sont pas lues : l'API donne déjà le texte complet. Même dédoublonnage avec France Travail que D223.
- **Mesure** (`scripts/mesurer_ats.py --user 1 --lire-pages --api`, lecture seule, lancée le 27/11 : base ouverte en lecture seule, .env non lu) : 5 000 entreprises en base, 68 au site vérifié ; 0 logiciel reconnu aux adresses déjà enregistrées ; lecture polie de la page carrières (sinon de l'accueil) des 68 : 2 logiciels trouvés, tous deux SmartRecruiters (Sopra Steria, sur cs-soprasteria.com ; Everience). Offres en Île-de-France qu'on en tire, avant les règles Python : Sopra Steria, 1 019 offres publiées en France, 45 stages, 1 job (CDI à temps partiel, « Part-time »), 0 alternance ; Everience, 281 publiées, 0 stage, 0 job, 1 alternance. Premier essai corrigé : les 100 premières offres seulement (8 stages) avant la pagination ; un mot isolé du texte (« étudiants ») suffisait à faire un job, d'où la règle resserrée.
- Tests : `tests/test_ats.py` (19, fausses API des six logiciels).

### D225. Fiche de l'offre sans IA : affichée ; la note et le jugement ne changent pas
- **Fiche** (`shared/fiche_offre.py`), d'après le titre, le texte complet et les champs structurés : compétences et outils demandés (`shared/referentiels/competences.txt`, 70 compétences « compétence ; synonymes ; famille », construites d'après les lignes « Compétence : » et les mots des 137 offres du banc et d'après les profils) ; trouvées, manquantes et en plus par rapport au profil (compétences, expérience, projets, formation, ce qu'il vise) ; missions principales (verbes d'action à l'infinitif, au futur ou à la 2e personne, et leur objet, 8 mots au plus) ; éléments déjà lus par Python (code ROME, niveau, durée et début en stage, expérience exigée, type de contrat, distance) ; poste à éviter (compétence du titre nommée dans ce que le profil veut éviter : note 1).
- **Note de 0 à 10** : 3 + 7 × couverture des compétences métier demandées × confiance (compétences métier reconnues / 8, 1 au plus) ; sans compétence métier reconnue : 3. Réglée sur la moitié réglage seulement (`scripts/banc_ia/regler_fiche.py`, 69 offres, grille de 264 réglages : pondération couverture et familles, décalage, nombre pour pleine confiance) : catégorie exacte 39,1 %, écart moyen 0,75 rang ; les familles n'apportent rien (poids 0).
- **Mesure sur la moitié test** (68 offres jamais regardées pour le réglage : 50 job, 13 stage, 5 alternance ; `banc_test_profils_a_jour.json`, `ministral-3:3b`, réglages IA par défaut sans lire le .env, 1 essai, température 0 ; `scripts/banc_ia/comparer_variantes.py`) :

  | | A. v2 actuelle | B. note de la fiche seule | C. v2 + fiche au jugement |
  |---|---|---|---|
  | Éligibilité juste | 85,3 % (7 faux éligibles, 3 faux inéligibles) | 67,6 % (19, 3) | 85,3 % (7, 3) |
  | Catégorie exacte | 52,9 % | 38,2 % | 54,4 % |
  | Écart moyen | 0,60 rang | 0,76 rang | 0,59 rang |
  | À deux rangs ou plus | 7 | 9 | 7 |
  | Temps moyen par offre | 25,5 s | 0,06 s | 25,8 s |

  - B contre A : 39 offres changent, 14 plus proches de l'annotation, 22 plus loin. Sans extraction par l'IA, les règles Python seules laissent passer 12 inéligibles de plus.
  - C contre A : 6 offres changent (5 job, 1 stage) : 3 plus proches (Hors sujet -> Moyen, Moyen -> Faible, Moyen -> Hors sujet, tous trois comme l'annotation), 2 plus loin (Moyen -> Hors sujet deux fois, annotées Moyen), 1 sans gain (stage : Moyen -> Hors sujet, annotée Faible). Une offre exacte de plus sur 68 et un seul essai : l'écart n'est pas mesurable avec ce banc.
- **Défaut inchangé** : l'application garde la v2 sans fiche (`offres/analyse.py` n'appelle pas la fiche, testé) ; la variante C n'existe que par `analyser_offre_v2(avec_fiche=True)` et `banc_analyse.py --version v2_fiche`, la B par `--version fiche`.
- **Décision (02/12/2026) : on garde A**, la v2 sans fiche. C ne gagne qu'une offre exacte sur 68, en un seul essai : non significatif ; B laisse passer 12 inéligibles de plus. La fiche reste affichée dans le volet de l'offre, sans effet sur la note, le jugement ni l'archivage. Les variantes B et C restent dans les scripts du banc pour une mesure future.
- **Affichage** : le volet d'une offre montre la fiche (compétences demandées que tu as, que ton profil ne cite pas, missions principales), calculée à l'ouverture (`/api/offre/fiche`), avec la mention « Préparée sans IA, par les mots de l'annonce : elle peut se tromper ».
- Tests : `tests/test_fiche_offre.py` (11).


### D226. Campagne : interruption signalée, cause des échecs de connexion, budget par mode, avancement sur Telegram
- **Diagnostic de l'arrêt du 02/12 à 08:36:48** (journaux lus le 02/12, `journalctl -b -1`, `--user`, `--list-boots`) :
  - le PC était en veille depuis 02:24:40 ; réveillé à 08:36:36, le minuteur rattrape la campagne de 07:00 (`Persistent=true`) ;
  - à 08:36:56, logind remet le système en veille (« The system will sleep now! », 3 s après « Lid opened ») ; l'origine n'est pas journalisée. Sur batterie, le bouton d'alimentation met en veille (`powerdevilrc`, `PowerButtonAction=1`), et la batterie était à 12 % en charge à 08:42 ;
  - le démarrage précédent finit à 08:36:56 sans sortie de veille ; nouveau démarrage à 08:38:27 (`uptime -s`) : c'est **le PC entier** qui a redémarré, d'où le gestionnaire systemd utilisateur relancé. Le processus est mort gelé, sans pouvoir écrire de fin : la ligne `campagnes` est restée « en_cours » ;
  - écartés : la mémoire (aucun OOM, pic de 74,6 Mo pour la campagne précédente), la migration 0020 (aucune erreur « no such column » au journal ; le processus n'a pas atteint de lecture des offres), une fermeture de session (`user@1000` dégelé, pas arrêté).
- **Diagnostic de l'attente de 11 h 31** (campagne du 01/12) : la détection ne se trompait pas. NetworkManager n'a jamais atteint `CONNECTED_GLOBAL` entre 06:00 et 18:32 : filaire en échec (CONNECTING puis DISCONNECTED en boucle de 06:03 à 06:23), puis Wi-Fi `CONNECTED_SITE` seulement (réseau local sans internet) à 13:06, 16:40 et 17:55. La campagne a attendu jusqu'à 13:00 (butoir), puis le retour de la connexion pour son message ; le PC s'est mis en veille à 18:32. Les 11 h 31 incluent cette veille. Au réveil (02/12 à 08:36), l'heure dépassait déjà la fin de l'attente : « connexion toujours absente » était faux, la connexion n'avait même pas été essayée.
- **Pourquoi le job ne faisait rien** : ce n'était pas le budget. Le 27/11, le stage s'est arrêté à 120 min (« durée maximale atteinte ») et le job est passé ; idem le 26/11 (« cible atteinte »). Le job n'a **aucune entreprise** : profil job sans domaine ni secteur, « tous les secteurs » non cochée, et le job n'a pas La Bonne Alternance (`shared/modes.py`, France Travail seulement). `sirene_pour_profil` donne « rien à chercher » ; 0 entreprise en base pour le job, contre 5 000 pour le stage (domaine M18, tous secteurs). « [283/5000] » est la position dans la file du stage, pas un budget. Le profil n'est pas modifié : à remplir dans l'interface.
- **Campagne interrompue** : au lancement suivant, une fois la connexion là, les campagnes restées « en_cours » passent « interrompue » et Telegram le dit : date, dernière ligne du journal, bilan (`campagnes_db.interrompre_restees`). Le message de fin jamais parti faute de connexion est gardé dans `DATA_DIR/campagne/message_en_attente.txt` et envoyé au lancement suivant (« 📭 Message resté en attente »), puis effacé. Le journal distingue « connexion toujours absente » et « délai déjà dépassé (PC en veille ?), connexion non essayée ».
- **Connexion** : présente dès qu'une cible répond, quel que soit le statut HTTP (un 405 à HEAD compte, testé) ; c'était déjà le cas. Chaque échec est journalisé avec sa cause par cible (nom introuvable, délai dépassé, connexion refusée, pas de route, proxy, certificat) et l'état de NetworkManager (`nmcli -t -f STATE,CONNECTIVITY general`) ; la même cause n'est redite que toutes les 10 min, avec le nombre d'essais.
- **Budget par mode et par campagne** : `CAMPAGNE_DUREE_MAX_MODE` (90 min) et `CAMPAGNE_ENTREPRISES_MAX_MODE` (150), indépendants du plafond d'entreprises du profil ; au bout, la liste prête part en validation et le mode suivant commence. Ils remplacent `CAMPAGNE_DUREE_MAX_MIN` (120) et `CAMPAGNE_MAX_ENTREPRISES` (200), même sens : les anciens noms sont refusés avec un message (aucun n'était dans le `.env`). Un mode sans rien à chercher est signalé dès le début, avec l'avertissement du profil.
- **Avancement** : un message Telegram par mode, envoyé au début du mode et modifié (`editMessageText`) au plus toutes les 120 s, seulement si son texte a changé ; par la boucle principale et par le fil d'écoute (qui se réveille toutes les 25 s au plus). Contenu : étape, entreprises examinées / budget, emails prêts / cible (et trouvés par cette campagne), temps de recherche / budget, entreprise en cours (ligne « [i/N] nom » de la recherche d'emails). Fin du mode : « 🏁 stage : 28 emails envoyés… ». 429 : plus aucune modification avant `retry_after`. « message is not modified » n'est pas une erreur.
- **Commandes** : `/etat` (même contenu, pour chaque mode, commencé ou non) et `/aide` ; `getUpdates` lit désormais `message` en plus de `callback_query`. Acceptées seulement si l'auteur et la conversation sont `TELEGRAM_CHAT_ID` ; « /etat@nom_du_bot » accepté ; une commande répétée dans la même lecture n'a qu'une réponse. Hors campagne, personne ne répond.
- **Non fait** : empêcher la veille pendant une campagne (un inhibiteur logind « sleep » en mode bloquant). La cause exacte de la veille de 08:36:56 n'est pas connue. Cet inhibiteur bloquerait aussi une veille volontaire, et fermer le capot sur batterie met toujours en veille (D213).
- Tests : `tests/test_campagne_suivi.py` (26 : interruption signalée une fois, message gardé puis envoyé, réveil après la fin de l'attente, causes par type d'erreur, 405, une cible suffit, une ligne par cause et rappel à 10 min, budget par défaut et variables, stage au bout de 90 min puis job, budget d'entreprises, job sans rien à chercher, un message par mode et modifications espacées de 2 min, texte inchangé non renvoyé, 429, /etat, /aide, commande inconnue, commandes d'un autre compte ignorées, editMessageText) ; faux Telegram, faux réseau, fausse horloge. Le faux scraper écrit maintenant la ligne « [i/N] nom », comme le vrai.


### D227. Grand domaine sans les cœurs de ses domaines ; Wikidata en .fr d'abord ; mots écartés ; nominatives à valider à la main
- **Mode job, 02/12** (journal `chasseur-campagne.service`) : profil job avec les grands domaines D, H, K, M, N et les secteurs 47, 52, 53, 78, 80, 81, 82, 91, 93. `shared/naf.py` développait « M » (Support à l'entreprise) en ses domaines, dont M18 : 18 cœurs et 6 transverses informatique, cherchés d'abord ; la limite de 100 était atteinte à la première requête (100 cœurs, 0 secteurs). **Règle** : seul un domaine choisi lui-même (« M18 », « C15 ») apporte ses cœurs et transverses ; un grand domaine est toujours cherché par les secteurs choisis (aucun : rien à chercher, avertissement du profil). Stage et alternance (M18, C15) inchangés.
- **Zone** : la recherche job ne porte que sur le 75 parce que le profil job enregistre `departements: ["75"]` (Ce que tu cherches). Ni défaut du code ni migration (la 0010 ne touche que l'alternance) ; une liste vide chercherait les 8 départements d'Île-de-France. Le profil n'est pas modifié.
- **Doctolib** : D215 (b) s'appliquait bien à Wikidata, mais exige le SIREN, la SIRET ou la TVA sur le .fr ; doctolib.fr n'a qu'une page lisible, sans SIREN. Wikidata déclare pour ce SIREN doctolib.de, doctolib.fr, doctolib.it, dans cet ordre, et le premier lisible était retenu. **Règle** : les sites Wikidata en .fr sont essayés d'abord (`wikidata.sites_wikidata`). Lecture seule : 47 sites Wikidata hors .fr en base, 5 dont Wikidata déclare aussi un .fr (Microsoft, Randstad Digital, Akkodis, Ippon, Doctolib) ; seule Doctolib a un site d'un autre pays et n'est pas contactée.
- **Mots écartés** : section `[mots_ecartes]` de `validation_emails.txt`, en plus des préfixes : mot entier n'importe où dans la partie avant @ (« contact-rgpd@ », « contact.dpo@ »), partie entière sans séparateurs (« do-not-reply »), ou début (mots de 6 lettres et plus : « datenschutzbeauftragter »). Données personnelles, juridique, technique, désabonnement, en français, anglais, allemand, espagnol, italien, portugais, néerlandais. `emails_valides` ne rend jamais une telle adresse, même validée avant la règle. Les échappements JSON `\u00XX` des pages sont décodés avant la lecture des adresses (« u003edatenschutz@ »).
- **Nominatives** : l'IA les jugeait, sans constance : alain.broustail@talan.com gardée pour Talan Consulting, écartée pour une autre entreprise ; en base, 21 nominatives gardées par l'IA, 13 écartées. **Règle** : forme prénom.nom (deux ou trois mots de lettres séparés par . - _, aucun préfixe de contact) : à valider à la main, jamais jugée par l'IA, jamais envoyée sans validation manuelle. Couvre aussi les adresses de service à deux mots (people.ops@, sales-mena@). Les 21 en base sont couvertes à la lecture (`emails_douteux` : nominative validée par l'IA), sans écriture.
- **Base** (lecture seule le 02/12) : `scripts/corriger_job_secteurs.py` liste les 100 entreprises job du 02/12 (job seul, aucune envoyée, aucune adresse contactée) et Doctolib ; `--appliquer` retire les premières et efface site, adresses et traces du scraper de Doctolib (« traitée » à faux), en une transaction, conditions revérifiées. Adresses à mot écarté en base : datenschutz@doctolib.de (effacée avec Doctolib), contact.dpo@itlink.fr (IT Link, déjà contactée, non touchée ; ne repart plus).
- Tests : `tests/test_job_secteurs.py` (47), `tests/test_naf.py` mis à jour.


### D228. Une seule adresse par entreprise et par envoi ; adresses commerciales et variantes étrangères écartées
- **Constat** (envois de stage du 02/12) : l'envoyeur visait toutes les adresses validées d'une entreprise dans un même mail (I-Tracing : 5, dont des filiales en Malaisie, en Chine et en Suisse ; Odigo : 4), y compris marketing@, mydata@, dpd@, zendesk-box@, partners@, devrelations@, service.clients@, communication@, sales…
- **Choix du destinataire** (`shared/destinataire.py`, sans IA) : une adresse par entreprise et par envoi, parmi les validées, par rang : recrutement (rh, recrutement, jobs, careers, emploi, talent, candidature, stage, alternance…), puis contact général (contact, accueil, info, bonjour, hello), puis toute autre. Dans un rang, une adresse française d'abord (« fr », « france » ou « paris » dans la partie avant @, ou domaine en .fr), puis l'ordre trouvé. Le choix fait à la main passe avant tout, tant que l'adresse est validée (`extra.destinataire_choisi`, commun aux modes comme la validation des adresses). Listes : sections `[destinataire_recrutement]`, `[destinataire_generique]`, `[pays_etrangers]` de `validation_emails.txt`.
- **Secours** : les autres adresses restent en base. Elles ne sont visées qu'après un retour « adresse invalide » (statut de suivi `bounce`, mis à la main aujourd'hui) : l'envoi suivant vise le secours suivant pas encore visé, l'ajoute aux destinataires, remet le suivi à « envoyée » et note « adresse de secours, la précédente est revenue invalide ». Une adresse déjà contactée dans le mode n'est pas remplacée par une autre : l'entreprise est notée contactée, comme avant.
- **Exclusions** ajoutées à `[mots_ecartes]` : marketing, communication, presse, partner(s)/partenaire(s), sales, ventes, commercial, support, serviceclient(s), zendesk, helpdesk, devrelations, investor/invest, mydata, dpd, dsa, wmaster. Où qu'ils soient : mot entier, début de la partie avant @ (5 lettres et plus : « salesteam »), ou n'importe où (6 lettres et plus : « equipecommunication », « corporate-communications »). « recht » ou « legal » ne sont pas cherchés n'importe où (Albrecht).
- **Variantes étrangères** : mot de pays ou de langue dans la partie avant @ (uk, us, my, cn, ch, ita, it, es, de, nl, pt, sg, hk, au, benelux, romania, contacto, kontakt…), ou domaine dans un de ces pays (.de, .it…) : écartées du choix quand une autre adresse validée existe ; gardées si l'entreprise n'a qu'elles (Computacenter : careers.hk, careers.au, careers.sg ; la première est retenue).
- **Affichage** : page « Entreprises à contacter », « Envoi à : adresse » et la raison, les secours, les adresses non visées et pourquoi, une liste pour en choisir une autre ou revenir au choix automatique (`POST /api/spontanees/destinataire`). Campagne : chaque ligne du message Telegram donne l'adresse et la raison ; la liste approuvée ne contient que cette adresse. Journal de l'envoi : « Nom → adresse (raison) ».
- **Mesure** (`scripts/mesurer_une_adresse.py`, lecture seule, base du 02/12) : aucune entreprise prête à envoyer ce jour (3 non envoyées avec adresse, toutes à valider). Sur les 86 entreprises de stage déjà envoyées : 150 adresses visées, 63 avec D228 (une par entreprise), 23 n'auraient rien reçu ; 30 adresses écartées comme commerciales ou techniques, 15 variantes étrangères, 17 à valider à la main (nominatives D227, sites vérifiés par le titre seul D216). I-Tracing : infos-fr@ retenue (infos@ en secours, -my, -cn, -ch écartées) ; Odigo : contact.odigo.fr@ (contactbnl@ en secours, contact.uk@ et contacto@ écartées).
- Tests : `tests/test_une_adresse.py` (63).


### D229. Boîte de réception : réponses lues en lecture seule, rattachées sans IA, triées, brouillons proposés
- **Accès** : IMAP de Gmail avec le compte d'envoi (même adresse, même mot de passe d'application, rien de nouveau dans le `.env`). `boite/imap.py` : la classe `Lecture` n'envoie que CAPABILITY, LOGIN, LIST, EXAMINE (jamais SELECT), UID SEARCH, UID FETCH de FLAGS et `BODY.PEEK[...]`, LOGOUT ; toute autre commande, `BODY[]` sans PEEK, `RFC822` ou `X-GM-LABELS` est refusée avant d'atteindre le serveur (testé). Aucun libellé lu, posé ni retiré.
- **Vie privée** : la recherche se fait **sur le serveur** (SEARCH), depuis 90 jours, sur les seuls critères : In-Reply-To ou References d'un envoi noté, adresse exacte ou domaine contactés dans les 90 jours, expéditeur `mailer-daemon`/`postmaster` ; jamais mes propres mails. Un mail perso ou une pub n'est donc jamais lu, même ses en-têtes. Un mail qui répond aux critères mais ne se rattache pas (bounce d'un mail perso, domaine voisin) est lu en mémoire puis oublié : ni gardé, ni journalisé, ni envoyé à l'IA, un nombre seulement.
- **Drapeaux** : « lu » relevé avant et après chaque passage ; s'il a changé (serveur fautif), alerte et remise en l'état par la classe `Ecriture` (SELECT, `UID STORE ±FLAGS.SILENT (\Seen)` sur ces mails seulement, testé).
- **Envois** : chaque mail réellement envoyé (jamais en mode test) note son Message-ID dans la nouvelle table `envois` (migration 0021). Les envois antérieurs n'en ont pas : rattachés par adresse ou domaine seulement.
- **Rattachement** (`boite/rattachement.py`, sans IA) : Message-ID, puis adresse exacte, puis domaine (ou sous-domaine) d'une adresse contactée au plus 90 jours avant ; jamais par domaine pour les messageries grand public (gmail.com, orange.fr…). Le mode vient de l'envoi, jamais de l'IA. Plusieurs candidatures possibles (deux entreprises, ou la même dans deux modes) : « à trier à la main » avec la liste, l'interface propose de choisir ; le statut ne change pas.
- **Tri sans IA** : bounce (rapport `multipart/report`, `X-Failed-Recipients`, expéditeur système) : adresse, code étendu et raison (inexistante 5.1.1, domaine introuvable 5.1.2/5.4.4, boîte pleine x.2.2…). Seul un 5.x.x hors boîte pleine invalide l'adresse (table `etats_adresses`, tous modes, jamais réutilisée par l'envoi) ; un 4.x.x ou une boîte pleine est noté seulement. Si plus aucune adresse valide : statut `bounce`, entreprise « sans contact » (jamais marquée envoyée dans un autre mode). Réponse automatique (`Auto-Submitted`, `X-Autoreply`, `Precedence`, `List-Id`, objet « absence ») : notée, statut inchangé.
- **Tri par l'IA** (usage `reponses`, défaut `ministral-3:8b`) : réponses humaines rattachées seulement. Catégorie (positive, refus, demande_infos, redirection, autre) et phrase recopiée, qui doit se trouver dans le mail ; sinon, catégorie hors liste ou IA en panne : « à trier à la main ».
- **Statuts** : positive → `entretien`, refus → `refus`, demande d'informations ou redirection → nouveau statut `a_repondre`. La boîte ne change que `envoye`, `a_relancer`, `relancee` (étapes du suivi, décision du 02/12), ou `a_repondre` qu'elle a posé elle-même ; depuis `a_repondre`, seulement `entretien` ou `refus` (jamais de recul). Tout autre statut est protégé : « à trier à la main », avec la raison. Chaque changement, à la main (Candidatures) ou par la boîte, est écrit dans `historique_statuts` ; « Annuler ce changement » remet l'ancien statut et rend l'adresse invalidée.
- **Déjà répondu** : si le dossier des envoyés contient un mail qui cite la réponse (In-Reply-To, References), elle est « répondue » : catégorie notée, ni brouillon ni statut.
- **Brouillon** (positive, demande d'informations, redirection) : contrôle anti-invention (D221) contre le profil du mode et le mail reçu, chaque ligne comptée comme une phrase (« Avec plaisir » en début de ligne n'est pas un nom propre) ; second essai avec les termes interdits, puis rien et la raison ; typographie (D222). Jamais envoyé : « Copier », ou dépôt dans les brouillons Gmail (IMAP APPEND, `\Drafts`) **coupé** tant que `BOITE_BROUILLONS_GMAIL=true` n'est pas posé à la main.
- **Base** : `scripts/boite.py` est en lecture seule par défaut et affiche, pour chaque mail rattaché, la candidature, le mode, l'ancien et le nouveau statut, l'adresse invalidée. `--appliquer` est refusé si une campagne tourne ou si un envoi est en cours (verrous D213) ; sinon il fait une sauvegarde SQLite (`DATA_DIR/sauvegardes/`), puis une seule transaction, et chaque statut est redécidé au moment d'écrire. `remettre_a_zero.py` efface aussi envois, réponses et historique, mais garde l'état des adresses.
- **Interface** : onglet « Réponses » (filtres par catégorie, ce mode ou tous, lien vers les candidatures, brouillon modifiable, Copier, Annuler, choix de la candidature d'une réponse à trier).
- **Activé depuis D240** : Telegram, relevé au début de chaque campagne, minuteur horaire `deploy/systemd/chasseur-boite.{service,timer}` (fourni, installé à la main).
- **Mesure** : `scripts/mesurer_boite.py releve` copie la base hors de `data/` (copie des fichiers, vérification d'intégrité), relève la boîte en lecture seule, puis écrit un CSV des mails rattachés (expéditeur, date, entreprise, mode, catégorie proposée, sans texte ni objet) à annoter. `justesse` donne ensuite la justesse du tri. Pas encore lancé : en attente du feu vert.
- Tests : `tests/test_boite.py` (40), avec un faux serveur IMAP (`tests/faux_imap.py` : vrai protocole par paire de sockets, commandes notées, mode fautif qui pose \Seen) ; `test_remettre_a_zero.py` étendu.
- **Avec D228 (une seule adresse, fusion du 02/12)** : une adresse invalidée par un bounce définitif lu dans la boîte compte comme déjà contactée ; si c'est l'adresse retenue par D228, l'envoi passe au secours suivant ni invalide ni contacté (raison « adresse de secours »), comme après un statut « bounce ». Une entreprise dont toutes les adresses visables (retenue et secours, variantes étrangères écartées) sont invalides est sautée sans être marquée envoyée. Sans ce raccord, la fusion faisait marquer « déjà contactée » une entreprise dont seule l'adresse retenue était invalide (vu en test). Interface : l'adresse affichée est celle que l'envoi visera (le secours, avec sa raison et « Revenue invalide : … ») ; les entreprises revenues « adresse invalide » avec un secours sont listées dans « Prêtes » (« à renvoyer »), mêmes règles que l'envoi (`visees_apres_invalides`). Boîte : un bounce définitif pose « bounce » (statut libre seulement, historique et annulation comme les autres) et rend l'entreprise prête pour le secours suivant ; l'aperçu en lecture seule dit « prête à renvoyer à … » ou « aucune adresse de secours » (`secours_apres_bounce`), le bilan liste les entreprises à renvoyer ; la boîte n'envoie rien, l'envoi suivant s'en charge. Tests : `tests/test_une_adresse.py` (2 de plus), `tests/test_boite.py` (4 de plus : bounce → secours de bout en bout, sans secours, statut protégé, interface).


### D230. Campagne : envoi d'un mode validé pendant la préparation des suivants
- **Constat** (code lu, `spontanees/campagne.py` avant ce changement) : un « Envoyer » cliqué pendant la préparation du job était rangé (`_clics`) et traité seulement après la préparation de tous les modes (`_attendre_validations`). Testé : `test_sans_parallele_l_envoi_attend_la_fin_des_preparations`.
- **Changement** (`CAMPAGNE_ENVOI_PARALLELE`, `oui` par défaut ; `non` : comportement d'avant) : « Envoyer », ou la validation auto, met la liste dans la file d'un fil d'envoi unique (`_FilEnvoi`) ; la boucle principale continue la préparation. Le clic est relevé entre deux entreprises (`_ArretRecherche.is_set` → `relever_en_passant`, boucle principale seulement) : sans cela il attendait la fin du lot de 5 (mesuré : envoi parti 5,5 min après la liste, gain divisé par deux).
- **Un seul envoi à la fois** : un seul fil, une file ; les modes partent dans l'ordre des validations.
- **Plafond** : la réservation mail par mail en base (`reserver_envoi`, D213) reste la seule garde ; la proposition d'un mode retire en plus du reste du jour les mails validés pas encore réservés (`_engages`), calculés d'une seule lecture de la base : liste en cours moins ce qu'elle a réservé depuis son début, plus les listes en file. Un premier compteur, décrémenté à la progression, comptait deux fois le mail réservé pas encore annoncé (vu en test, une fois sur trois : job sans proposition, plafond pas atteint) ; corrigé et testé à chaque mail. Testé au mail près, y compris avec un envoi de l'interface pendant la campagne.
- **Destinataire** : le fil d'envoi appelle le même `envoi.main`, donc le destinataire unique de D228 (`shared/destinataire.py`) : une seule adresse par entreprise, la liste autorisée étant celle du résumé ; testé dans le fil, pendant la préparation du job.
- **Base** : inchangé, l'envoi n'écrit que les lignes envoyées, la recherche celles qu'elle lit (D213) ; testé avec les deux en même temps.
- **Verrou « spontanees »** : flock entre deux descripteurs du même processus se bloque ; il est donc pris une fois pour la préparation et l'envoi (compteur `_porteurs`) et rendu par le dernier. L'interface reste exclue tant que l'un des deux tourne. `Reseau.attendre` est sérialisé (une seule attente de connexion à la fois).
- **Telegram** : un message d'avancement pour l'envoi (`_SuiviEnvoi`, « 📤 Envoi stage », modifié comme celui de la préparation), distinct de celui du mode ; `/etat` montre les deux. Seule la boucle principale relève les clics ; le fil d'envoi ne fait que dormir entre deux mails, en regardant l'arrêt chaque seconde.
- **Arrêt et fin** : arrêt demandé : l'envoi s'arrête au mail suivant, une liste encore en file est abandonnée (« rien n'est envoyé », reste prête dans l'interface), la préparation s'arrête à l'entreprise suivante. En fin de campagne, la boucle attend que le fil ait tout envoyé avant le bilan et l'extinction. Extinction et veille refusées tant qu'un envoi tourne (`_compte_a_rebours`), et un envoi lancé annule l'extinction proposée.
- **Mesure** (campagne simulée, faux scraper à 1 min par entreprise, faux SMTP, horloge accélérée en temps réel, stage puis job, « Envoyer » dès la liste) :
  - cible 10, 3 min entre deux mails : 77,6 min en séquentiel, 67,0 min en parallèle (−10,6 min, 14 %) ;
  - cible 30, pauses tirées entre 120 et 300 s (mêmes tirages), plafond 50 : 225,4 min contre 193,8 min (−31,6 min, 14 %).
  Le gain est toute la préparation du job, faite pendant l'envoi du stage (plus long qu'elle). Une préparation plus longue que l'envoi ne gagnerait que la durée de l'envoi.
- Tests : `tests/test_envoi_parallele.py` (14, dont la mesure longue, sautée sauf `MESURE_LONGUE=1`) ; `tests/test_campagne.py` : deux tests adaptés (l'envoi tourne dans son fil : le faux SMTP attend que la boucle ait réagi).

### D231. Phrase de justification du tri comparée avec tolérance

- **Constat** : sur les 10 réponses humaines de la mesure du 02/12, 6 restaient « à trier à la main » pour « justification absente » alors que la catégorie était juste (7 sur 13 avec les réponses déjà faites) : la phrase recopiée par l'IA différait du mail par une apostrophe, un accent, une entité HTML ou un retour à la ligne.
- **Règle** (`boite/tri.phrase_presente`) : phrase et mail normalisés (entités HTML, casse, accents, apostrophes ’ ‘ ' et guillemets, espaces et retours à la ligne), puis phrase acceptée si elle est dans le mail, ou si au moins 80 % de ses mots s'y suivent d'un seul tenant (`plus_longue_suite`). Toujours au moins 8 caractères.
- **Mesure** (phrases et catégories enregistrées par `boite.py --appliquer`, base en lecture seule, annotations du CSV) : 10 réponses humaines, 4 acceptées avant, 9 après ; la 10ᵉ (31 mots sur 51 à la suite) reste à trier. Parmi les 9, **une mauvaise catégorie acceptée** : La Poste Telecom, « redirection » au lieu de « autre » (service des réquisitions judiciaires), avec une phrase réellement présente : la vérification de la phrase prouve que l'IA cite le mail, pas qu'elle le classe bien. Réponses déjà faites : 2 sur 3 avant, 3 sur 3 après, toutes justes.
- Tests : `tests/test_tri_justification.py` (7).


### D232. Archive de la période alternance ; adresse « confirmée » préférée

- **Période** : envois d'alternance du 27/05 au 09/09/2026 (mails du dossier des envoyés adressés à l'une des 792 adresses contactées en alternance, hors réponses de ma part), réponses et bounces reçus jusqu'au 24/11/2026, veille du premier envoi de stage.
- **Lecture** (`scripts/archiver_alternance.py`, sans option) : base actuelle et ancienne base v1 (`~/sauvegardes_chasseur/archives_v1/chasseur.db`, SIREN et nom des entreprises contactées) en `?mode=ro` ; boîte en lecture seule (classe `Lecture`, D229), drapeaux \Seen relevés avant et après, aucun STORE. En-têtes d'abord ; rattachement par Message-ID de l'envoi, adresse exacte ou domaine (fenêtre jusqu'au 24/11) ; un bounce est rattaché d'après ses en-têtes (original cité, `X-Failed-Recipients`) avant d'en lire le corps. Corps lu seulement pour une réponse humaine rattachée (tri par l'IA locale, vérification D231, à titre d'information) ou un bounce rattaché (adresse et code) ; jamais gardé. Sortie : un plan JSON et une liste ligne par ligne (droits 600, sans texte de mail). `--recalculer PLAN` refait le plan contre l'état de la base sans relire la boîte.
- **Écriture** (`--appliquer --plan`, après sauvegarde, verrous D213, une transaction, plan relu tel quel) :
  - entreprise : par SIREN (v1 → base), puis par adresse ; jamais recréée. Sinon créée d'après la v1, avec ses **seules adresses confirmées** (les autres adresses de l'archive dans `extra.emails_archive`) : sans adresse confirmée, elle reste à scraper si le stage ou le job la retrouvent par Sirene (D59) ;
  - mode alternance seulement : ligne « envoyée, historique » (note « archive alternance »), créée si absente, complétée si non envoyée, intacte sinon ; statut de suivi jamais changé ; rien sur le stage ni le job (vérifié sur une copie de la vraie base : lignes hors alternance identiques) ;
  - envois (origine `archive`, Message-ID), réponses (état `archive`, sans texte, objet ni phrase), adresses contactées en alternance complétées ;
  - bounce 5.x.x hors boîte pleine sur une adresse **réellement visée** : invalide pour tous les modes (une adresse morte l'est partout, même confirmée avant) ; un bounce sur une adresse jamais visée (renvoi chez l'entreprise) est noté seulement ;
  - réponse humaine : l'adresse qui l'a reçue (l'expéditeur s'il était destinataire, sinon le seul destinataire, sinon le seul du domaine ; sinon non déterminée) devient `valide_confirmee` pour tous les modes, sauf si elle est invalide.
- **Anti-doublon** : toujours par mode ; une entreprise contactée en alternance peut l'être en stage ou en job.
- **Destinataire (D228)** : une adresse confirmée (`extra.validation_emails` = `confirmee`) passe avant tous les rangs, n'est jamais écartée comme variante étrangère ; le choix fait à la main reste premier. Interface : « confirmée par une réponse ».
- **Plan sur la vraie boîte (02/12)** : 417 envois, 415 entreprises (13 fusionnées par SIREN, 402 nouvelles) ; 269 réponses rattachées (71 humaines, 68 automatiques, 130 bounces) ; résultats : aucune réponse 264, humaine 53, bounce définitif 57, bounce non définitif 9, automatique 34 ; 82 adresses invalidées, 40 confirmées, 17 réponses humaines sans adresse déterminée, 20 bounces sur une adresse jamais visée ; aucun \Seen changé. Appliqué deux fois sur une copie : aucun doublon au second passage.
- Tests : `tests/test_archive_alternance.py` (11).

### D233. Nettoyage de la boîte : mails de l'archive alternance à la Corbeille

- **Périmètre** (`scripts/nettoyer_boite_alternance.py`) : les seuls mails enregistrés par l'archive (D232), 417 envois (`envois`, origine `archive`, mode alternance) et 269 réponses, bounces et réponses automatiques (`reponses`, état `archive`). Rien d'autre n'est cherché : un mail non rattaché, de stage, de job ou perso n'est jamais lu, même ses en-têtes.
- **Retrouvé** par son Message-ID (`UID SEARCH HEADER Message-ID`) dans « Tous les messages » (\All), où sont aussi les envoyés. **Vérifié en base** avant d'être proposé : entreprise envoyée en alternance, Message-ID absent du stage et du job, date (à 5 min), destinataires d'un envoi, expéditeur d'une réponse.
- **Exclus**, avec la raison dans la liste : sans vrai Message-ID, plusieurs exemplaires, introuvable, daté (en-tête ou réception) après le 24/11, étoilé (`\Flagged`, `\Starred`), important (`\Important`), tout libellé posé par l'utilisateur (hors libellés système, qui commencent par `\`), données en base différentes. Les libellés Gmail (`X-GM-LABELS`) ne sont lus que par cette connexion (`Lecture(libelles=True)`), jamais par le relevé ordinaire (testé).
- **Par défaut, lecture seule** : liste (date, sens, expéditeur ou destinataire, objet, catégorie, entreprise), nombres par catégorie, exclus et raisons, empreinte de la sélection (UIDVALIDITY, Message-ID et UID).
- **--appliquer --empreinte** : sélection refaite et refusée si l'empreinte diffère ; sauvegarde `.mbox` complète (BODY.PEEK[], droits 600) dans `~/sauvegardes_chasseur/`, relue (nombre, Message-ID, taille) avant toute écriture ; puis `Ecriture.deplacer_vers_corbeille` : SELECT, UIDVALIDITY comparée, dernier contrôle des drapeaux et libellés dans la même session, `UID MOVE` vers \Trash, UNSELECT ; jamais STORE `\Deleted`, EXPUNGE ni CLOSE ; refusé sans l'extension MOVE. Vérification : mails absents de \All et présents dans la Corbeille, \Seen des autres mails relevé avant et après, aucun autre disparu. Gmail vide sa Corbeille après 30 jours.
- **CLOSE retiré** de la remise en l'état de \Seen (D229) : CLOSE efface pour de bon les mails déjà marqués `\Deleted` du dossier ; remplacé par UNSELECT.
- **Dates des réponses (défaut constaté)** : la boîte (D229, D232) enregistre la date de réception à l'heure du fuseau de l'expéditeur, relue comme UTC (bounces Google décalés de 8 h, mails français de 1 à 2 h). Le nettoyage accepte les deux lectures (`meme_date`) ; la correction du stockage et des lignes déjà en base reste à faire.
- **Liste sur la vraie boîte (02/12)** : 686 mails de l'archive, 686 sélectionnés (417 envois, 71 réponses humaines, 68 automatiques, 130 bounces), 0 exclu (sur 1 277 mails depuis le 20/05 : 21 avec un libellé personnel, 1 important, aucun étoilé, aucun dans l'archive) ; aucun \Seen changé.
- Tests : `tests/test_nettoyage_boite.py` (9), faux serveur IMAP étendu (MOVE, UNSELECT, X-GM-LABELS, INTERNALDATE, BEFORE, UIDVALIDITY).

### D234. Sauvegarde du nettoyage aux octets exacts (mboxrd, SHA-256)

- **Constat** : le premier `--appliquer` de D233 s'est arrêté avant tout déplacement (« taille différente pour 627 mails »). Vérifié sur 3 mails, en lecture seule : la conversion CRLF → LF du module `mailbox` explique tout l'écart d'un envoi (13 980 octets pour 13 980 fins de ligne) ; pour une réponse et un bounce, il restait 2 octets : `mailbox.mboxMessage(octets)` analyse le mail et le **régénère** (une espace ajoutée après un en-tête vide `X-MS-Has-Attach:`, deux lignes vides ajoutées dans une partie MIME). Le .mbox écrit n'était donc pas une copie fidèle, et la tolérance de taille aurait laissé passer une réécriture.
- **Écriture** : format mboxrd écrit à la main, octets IMAP exacts (fins de ligne CRLF gardées) ; seul changement, l'échappement mboxrd (une ligne `>*From ` reçoit un `>`), annulé à la relecture ; une ligne `From MAILER-DAEMON …` avant chaque mail, un saut de ligne après. Manifeste à côté (`.manifeste.json`, droits 600) : Message-ID, UID, taille, SHA-256 de l'original.
- **Vérification, tout ou rien** : nombre et Message-ID dans l'ordre (relus par le module `mailbox`, comme un client mail), puis SHA-256 de chaque mail relu (échappement annulé, séparateur retiré) égal à celui des octets IMAP. Plus aucune tolérance : un octet, un en-tête réécrit, une fin de ligne ou un fichier tronqué bloquent tout (testé), et `--appliquer` ne déplace rien.
- **Essai sur la vraie boîte** (40 mails, 10 par catégorie, fichier temporaire effacé ensuite) : 40 relus aux octets exacts ; fichier = originaux + 45 octets par mail (séparateurs) ; aucun \Seen changé.
- Tests : `tests/test_nettoyage_boite.py` (12) : aller-retour sur des mails piégés (lignes `From`, `>From`, `>>From`, sans fin de ligne, LF seul, CR seul, en-tête vide), quatre altérations refusées, `--appliquer` sans aucun déplacement si la sauvegarde diffère.


### D235. Dates de réception stockées en UTC, et reprise des lignes déjà en base

- **Défaut** : `reponses.recu_le` recevait l'instant de l'en-tête `Date` avec le fuseau de l'expéditeur ; SQLite garde l'heure murale sans fuseau, relue ensuite comme UTC (une réponse de 10:00 à Paris, +01:00, s'affichait 11:00).
- **Correction** : `boite_db.appliquer` et l'archive (D232) passent la date par `vers_utc` avant d'écrire.
- **Reprise** : `scripts/reprendre_reponses.py` relit chaque réponse en base, d'abord dans les sauvegardes .mbox du nettoyage (D234 : octets exacts, SHA-256 vérifié contre le manifeste, un écart arrête tout), sinon dans la boîte par Message-ID (« Tous les messages » puis Corbeille ; EXAMINE, BODY.PEEK, \Seen relevé avant et après). Une date égale à l'heure de l'expéditeur est remplacée par l'heure UTC ; une date déjà juste est laissée ; toute autre différence est signalée « incohérente » et laissée. À l'écriture, une date changée depuis le plan n'est pas touchée.
- **Mesure (plan en lecture seule sur la vraie base, 02/12)** : 302 réponses relues (269 dans la sauvegarde, 33 dans la boîte, 0 introuvable, 0 \Seen changé) : 158 dates à corriger, 144 justes (fuseau +00:00), 0 incohérente.

### D236. Actions à faire tirées des réponses

- Relevées par le code, sans IA, dans le texte des réponses rattachées humaines **et automatiques** (citation de mon mail retirée) : liens vers un site carrières ou une page pour postuler (mot de recrutement entier dans l'hôte ou le chemin, ou plateforme connue : Workday, Welcome to the Jungle, Teamtailor, Greenhouse et ses liens courts grnh.se, Gestmax…, paramètres de suivi `utm_…` retirés ; jamais un lien LinkedIn d'entreprise, un article de blog, un lien de désinscription) ; site carrières cité sans lien (« careers page », « site carrières ») : action « site » vers le site de l'entreprise ; adresses de rang « recrutement » (D228) données dans le mail, hors celles déjà visées, la mienne et les « ne pas répondre ».
- Stockées dans `reponses.actions` (migration 0022) ; onglet Réponses : filtre « Actions à faire », case « fait » ; Telegram : un message par réponse qui en donne (sans le texte du mail).
- **Adresse donnée** : ajoutée aux adresses de l'entreprise, validée « donnee » (`shared/validation_emails.DONNEE`) ; `shared/destinataire.choisir` la vise en premier (avant une adresse confirmée, après un choix fait à la main). **Rien n'est envoyé** : l'entreprise déjà contactée ne reçoit rien de plus sans un clic (relance, D238) ou une nouvelle campagne que je valide.
- **Mesure (lecture seule, 166 réponses humaines et automatiques)** : 29 réponses avec au moins une action ; les cinq attendues trouvées : Infomil (gestmax.fr), Shift (grnh.se), Devoteam (/join-us/), Colt (site carrières cité sans lien), mc2i → recrutement@mc2i.fr (alternance et stage). Faux positif écarté pendant la mesure : un article de blog et une page LinkedIn d'entreprise (« job » dans le titre).

### D237. Adresse non destinée aux candidatures : invalidée, jamais confirmée

- Une réponse humaine « autre » ou « redirection » est relue par l'IA locale : dit-elle que l'adresse (ou le service) ne traite pas les candidatures ? Seulement avec une phrase recopiée présente dans le mail (même contrôle que D231). L'IA range parfois ce cas en redirection (La Poste Telecom), d'où les deux catégories.
- Oui → l'adresse visée est invalidée pour tous les modes (`etats_adresses`, raison `non_destinee`), sa confirmation retirée, et elle ne sera jamais confirmée ; « Annuler » sur la réponse la rend de nouveau utilisable. Adresse visée : l'expéditeur s'il était destinataire, sinon la seule envoyée, sinon la seule du même domaine, sinon la seule des adresses envoyées que le mail cite ; sinon rien (`--preciser ID=adresse` dans la reprise, limité aux adresses envoyées).
- **Confirmation** (D228, D232) désormais aussi par le relevé : une réponse humaine positive, refus, demande d'informations ou redirection confirme l'adresse qui l'a reçue ; « autre » jamais ; une adresse invalide jamais.
- **Mesure (plan de reprise, 39 réponses relues)** : 14 « non destinées » : 9 réponses (8 adresses, Photoroom deux fois) confirmées à tort par l’archive (support@, help@, hello@, guest@, privacy@, unifiedpartners@, une adresse nominative), La Poste Telecom (dsa@, précisée à la main : contact@ et dsa@ visées et citées toutes deux), 4 sans adresse déterminable (laissées).

### D238. Relances proposées, jamais envoyées sans un clic

- Candidature spontanée envoyée par l'application, au statut envoye ou a_relancer, sans réponse humaine depuis `RELANCE_JOURS` jours ouvrés (défaut 10 ; lundi-vendredi hors fériés français, `shared/jours_ouvres.py`). Jamais : une deuxième relance pour une entreprise (tous modes, table `relances`, unique par entreprise, proposée, envoyée ou écartée), après une réponse humaine, un refus, une redirection ou un bounce (même temporaire), pour une candidature d'avant l'application (historique, archive) ou déposée sur La Bonne Alternance, vers une adresse invalide.
- Destinataire : l'adresse donnée par l'entreprise (D236) s'il y en a une, sinon celle de la candidature. Objet « Re: » + l'objet du mail du mode ; dans le fil de la candidature (In-Reply-To) quand son Message-ID est connu.
- Brouillon rédigé par l'IA locale (70 mots, aucune pièce jointe évoquée), contrôle anti-invention (D221) et second essai, typographie (D222) ; refusé : vide, avec la note.
- Proposée par le relevé (minuteur, début de campagne) ; Telegram une fois par relance ; onglet Réponses : brouillon modifiable, « Envoyer la relance » (confirmation), Enregistrer, Copier, « Ne pas relancer ». Le seul chemin d'envoi est la route `/api/relances/envoyer`, sur clic : elle revérifie le statut, les réponses reçues entre-temps et l'adresse, respecte le plafond du jour et le mode test du compte (vers moi, rien de noté). Envoyée : statut « relancee », historique (source « relance »), envoi noté (origine « relance ») pour rattacher la réponse.
- Le statut calculé « À relancer » des candidatures spontanées suit le même délai (jours ouvrés) ; les offres gardent 7 jours.

### D239. Statistiques par mode et au total, avec la période

- `database/statistiques_db.py` : entreprises scrapées (site examiné) et avec email (sélectionnées dans la période), contactées (envoyées dans la période, archive comprise), puis, parmi celles-ci, bounces, réponses automatiques, humaines, redirections, refus, entretiens (statut entretien ou acceptee, ou réponse positive), taux de réponse = humaines ÷ (contactées − bounces). Une entreprise compte une fois par mode et par catégorie ; le total additionne les modes.
- Onglet Réponses (bloc « Statistiques », période du… au…) et message Telegram de fin de campagne (modes de la campagne et total).
- Sur la vraie base (02/12, toute la période 27/05 → 02/12) : alternance 415 contactées, 71 bounces, 53 humaines, taux 15,4 % ; stage 87 contactées, 6 bounces, 13 humaines, taux 16,0 %.

### D240. Activation du relevé de la boîte

- `boite/lancement.py` : relevé, écriture après sauvegarde s'il y a du nouveau, relances proposées, Telegram (réponse positive ou entretien, actions à faire, relance proposée ; jamais le texte d'un mail). Le même déroulé pour `scripts/boite.py --appliquer` (à la main ou par le minuteur `chasseur-boite`, toutes les heures, refusé pendant une campagne) et au début de chaque campagne (verrou de la boîte ; une erreur est journalisée et la campagne continue).
- `scripts/boite.py` sans `--appliquer` montre aussi les actions, les adresses confirmées ou non destinées, et les relances qui seraient proposées, sans rien écrire.
- Tests : `tests/test_boite_suivi.py` (37), `test_remettre_a_zero.py` (relances effacées).

### D241. Les tests n'écrivent jamais dans data/ ; liens coupés au bon endroit

- **Incident** : après la fusion de D235-D240, le garde-fou D164 a signalé `data/sauvegardes/test_avant_boite_….db`. Cause : `test_releve_complet_telegram_positive_actions_et_relance_une_fois` appelait `boite.lancement.relever_et_appliquer`, qui sauvegarde la base dans `config.DATA_DIR / "sauvegardes"`, et `DATA_DIR` n'était pas redirigé (seul le test de `scripts/boite.py` le faisait).
- **Correction à la source** : `tests/conftest.py` pose `DATA_DIR` dans le dossier temporaire de la session avant tout import (tout ce qui s'en déduit suit), et chaque test reçoit en plus son propre `DATA_DIR` (fixture automatique `dossiers_temporaires`). Le test vérifie désormais que la sauvegarde est faite dans le `DATA_DIR` du test, jamais dans `data/`.
- **Garde-fou vérifié** : une suite qui crée un fichier dans `data/` ou `DATA_DIR` sort avec le code 1, même si tous ses tests passent (essai réel, puis test permanent qui lance une sous-suite dans un processus à part : code 1 si elle écrit, 0 sinon). Le résumé l'annonce désormais comme un échec (« ÉCHEC : data/ modifié par les tests »), plus seulement par la liste des fichiers sous la ligne « passed ».
- **Liens (D236)** : certains logiciels génèrent la partie texte d'un mail en collant le mot suivant à l'URL (« https://jobs.fiducial.fr/Nous » ; dans le HTML, l'URL est suivie de `<br />`). Un lien de la partie texte qui prolonge un lien de la partie HTML est ramené à celui-ci ; une URL identique dans les deux parties n'est pas touchée (« …myworkdayjobs.com/Sonos »). Sans partie HTML, rien ne permet de couper : inchangé. Ligne déjà en base corrigée par `scripts/reprendre_reponses.py` (« fait » gardé) : 1 sur la vraie base (Fiducial Informatique).
- **Minuteur et Telegram** : `scripts/boite.py --appliquer --telegram` n'appelle que `sendMessage` (test : méthodes d'API relevées sur un vrai client Telegram) ; jamais `getUpdates`, qui reste à la campagne (clics).

### D242. Notification groupée à chaque relevé de la boîte

- **Quand** : à chaque relevé (minuteur, début de campagne), UN message Telegram groupé, rien s'il n'y a rien à dire.
- **Quoi** : les nouveaux mails qui demandent mon action : réponse positive ou entretien, demande d'informations, redirection, « à répondre », action à faire (lien carrières, adresse donnée, y compris dans une réponse automatique), « à trier à la main » ; plus les relances proposées. Jamais pour un bounce, un refus, ni une réponse automatique sans action.
- **Forme** : une ligne par mail, « Entreprise (mode) : catégorie → action ». Jamais le texte du mail.
- **Jamais deux fois** : `reponses.notifiee_le` (migration 0023 ; les réponses déjà en base sont marquées notifiées). Les mails sans action sont marqués vus tout de suite. Ceux du message, et les relances (`relances.notifiee_le`), seulement une fois le message parti : si Telegram est en panne, nouvel essai au relevé suivant.
- Les messages séparés de D236 (un par action) et de D238 (un par relance) sont remplacés par ce message.
- **Minuteur** : `OnCalendar=Mon..Fri *-*-* 08..18:00:00`, soit 11 relevés par jour ouvré.

### D243. Jooble : jooble.org, en-têtes explicites

- **Constat** : `scripts/mesurer_jooble.py` recevait 403 sur les deux modes. Avec la même clé, curl en POST sur `https://jooble.org/api/<clé>` répond 200, et 403 sur `fr.jooble.org`.
- **Comparaison** avec la requête de curl :
  - méthode POST et corps JSON identiques (`keywords`, `location`, `page`, `ResultOnPage`) ;
  - hôte différent : `fr.jooble.org`, le défaut de D223 ;
  - User-Agent différent : `python-requests/2.33.1` ;
  - Content-Type déjà `application/json` (mis par `json=`), mais implicite.
- **Correction** :
  - adresse par défaut `https://jooble.org/api/` ;
  - en-têtes explicites : `Content-Type: application/json`, `Accept: application/json` et un User-Agent honnête, `Chasseur/1.0 (outil personnel de recherche d'emploi; python-requests)`, comme pour le géocodage.
- **403** : le message donne l'hôte visé, jamais la clé. Si cet hôte n'est pas `jooble.org`, il dit de laisser `JOOBLE_URL` vide.

### D244. Jooble : filtre du mode et du lieu, rejoué sur les réponses enregistrées

- **Constat** : la mesure du 2026-12-02 (`audit_exports/jooble_brut_20261202_182209`, rejouée sans appel à l'API par `scripts/rejouer_jooble.py`) donne 43 offres distinctes, toutes situées « France ». Aucune n'a de commune, de code postal ni de mention de l'Île-de-France, ni dans le titre ni dans l'extrait. `jooble.org` ne restreint donc pas au lieu demandé (« Île-de-France »). Sources surtout ev.careers et remoshift.
- **Lieu** : le champ `location` décide s'il nomme un endroit. Un lieu hors Île-de-France n'est jamais rattrapé par le texte. S'il ne dit rien de précis (« France », vide), le titre puis l'extrait sont lus, avec dans l'ordre :
  - un code postal d'Île-de-France ;
  - « (92) » ;
  - un nom de département ;
  - « Île-de-France » ;
  - un nom de commune d'Île-de-France du référentiel, avec une majuscule, 5 lettres au moins.

  Jamais une coupure au milieu d'un nom composé : « Deux-Sèvres » n'est pas Sèvres.
- **Mode** : le titre et le type, comme avant, et désormais aussi l'extrait, par des tournures nettes :
  - « stage de 6 mois », « convention de stage », « stagiaire », « internship » ;
  - pour l'alternance, « en alternance », « contrat d'apprentissage »…
  - pour le job, les tournures existantes.

  « Vous avez fait un stage » ne suffit pas. Un titre ou un type de poste (CDI, CDD, senior, manager…) l'emporte sur l'extrait.
- **Rejeu** :
  - stage : 3 offres du mode sur 30, 0 en Île-de-France ;
  - job : 0 sur 17 ;
  - jugées à titre indicatif sans le lieu, 2 des 3 stages restent éligibles aux règles Python ; la troisième est écartée pour « Bac+5 exigé ».
- **Conséquence** : le filtre n'est pas en cause. Avec les réponses actuelles de Jooble, aucune offre ne peut être placée en Île-de-France sans inventer un lieu. Le filtre ne laisse jamais passer « France » seul.
- `scripts/mesurer_jooble.py` compte désormais comme l'application.

### D245. Référentiel des communes : Code officiel géographique, homonymes et anciens noms

- **Constat** : « Saint-Denis » (93) n'était pas reconnu par son nom. Trois causes dans `scripts/construire_communes.py` :
  - la source « Communes et villes de France » donnait au code 93066 le nom « Pierrefitte-sur-Seine », périmé depuis la fusion du 1er janvier 2025 ;
  - un seul code était gardé par nom : 4 homonymes d'Île-de-France perdus (Blandy 91, Marolles-en-Brie 94, Mondreville 78, Saint-Martin-des-Champs 78) ;
  - 5 communes de France sans centre étaient absentes (Conques-en-Rouergue, Aurseulles, Neussargues en Pinatelle, Orée d'Anjou, Porte des Pierres Dorées).

  Le code 93066 était pourtant présent (centre et codes postaux), donc les adresses à code postal étaient bien placées.
- **Source** : API Découpage administratif (geo.api.gouv.fr, Etalab), tenue d'après le COG de l'INSEE. Elle donne noms, centres, départements, codes postaux et arrondissements municipaux avec leur centre : plus de base La Poste ni des 45 requêtes à l'API Adresse.
- **Anciens noms** : depuis 2000 (fusions, changements de nom), d'après le fichier des mouvements du COG 2026, menés à la commune actuelle. Il y en a 36 en Île-de-France : Pierrefitte-sur-Seine, Évry, Courcouronnes, Saint-Ouen, Le Chesnay, Herblay… Jamais à la place d'un nom actuel.
- **Homonymes** : tous les codes sont gardés. Le département écrit (« Blandy (91) ») les départage ; sans lui, le lieu est « Île-de-France » sans centre, jamais une commune choisie au hasard.
- **Contenu** : 35 014 communes et arrondissements, dont l'outre-mer et ses collectivités. En Île-de-France : 1 266 communes (COG 2026) et les 20 arrondissements de Paris. Une commune sans centre fait échouer la construction.
- **Effet mesuré en lecture seule** :
  - 5 402 entreprises : point déplacé de 0,10 km en médiane, 1,00 km au plus ; le maximum touche les 69 entreprises de Saint-Denis (93200, 93210, 93380), désormais au centre de la commune fusionnée ;
  - 167 offres (aucune n'a de coordonnées enregistrées, toutes sont placées par leur lieu affiché) : 0,05 km au plus ;
  - aucun lieu gagné ni perdu ;
  - aucun profil n'a de point de départ géocodé, donc aucune distance affichée ne change aujourd'hui.

### D246. Jooble gardé, interrogé avec le lieu « Paris »

- **Mesure du 2026-12-02**, avec `--lieux "Paris"` :
  - stage : 46 offres reçues, 2 gardées ;
  - job : 41 reçues, 5 gardées ;
  - 0 doublon avec France Travail.

  Avec « Île-de-France », aucune offre n'était gardée : Jooble ne renvoyait que des offres situées « France », sans commune (D244). **Décision : on garde Jooble.**
- **Réglage `JOOBLE_LIEUX`** : liste séparée par des virgules, défaut `Paris`. La recherche d'offres de l'application essaie chaque lieu avec chaque mot-clé, page par page. `mesurer_jooble.py` prend le même défaut.
- **Filtre** : celui de la mesure, `jooble.normaliser` (mode, puis lieu d'Île-de-France lu dans le champ, le titre ou l'extrait, D244). « Paris » demandé ne vaut pas lieu : chaque offre doit être placée en Île-de-France.
- **Quota** : au plus 3 requêtes par mode et par recherche, tous lieux et mots-clés confondus (au lieu de 10), et toujours dans le plafond du jour (`JOOBLE_PLAFOND_JOUR`, compteur partagé). Le journal donne les lieux interrogés.
- **Campagne** : elle ne fait que des candidatures spontanées et ne cherche pas d'offres. Elle n'appelle donc pas Jooble et n'est pas changée.

### D247. Adresse donnée par l'entreprise : proposée une fois, en réponse au fil

- **Avant** : l'adresse donnée dans une réponse (D236) était ajoutée et validée « donnée », mais une candidature déjà envoyée ne repartait jamais (`envoyable` ne relançait qu'après un bounce). L'adresse ne servait qu'à un mode pas encore envoyé, sans mention, sans fil et sans garde contre un refus.
- **Maintenant** : la réponse pose l'adresse sur la candidature de son mode (`entreprises_modes.adresse_donnee`, migration 0024), à condition que :
  - la candidature soit déjà envoyée ;
  - la réponse ne soit pas un refus ;
  - l'action ne soit pas cochée « faite » ;
  - l'adresse ne soit ni invalide ni déjà écrite ;
  - aucune adresse n'ait déjà été posée.

  Une réponse automatique compte aussi.
- **Campagne suivante** : l'entreprise est dans la liste comme les autres, avec la mention « adresse donnée par l'entreprise », et rien ne part sans « Envoyer ». Le mail cite la dernière candidature du mode (`In-Reply-To`, `References`) et ajoute après la formule d'appel « Suite à votre réponse, je vous transmets ma candidature. ».
- **Une seule fois** : `adresse_donnee_envoyee_le` est posé à l'envoi.
  - Statut et date de la candidature inchangés ; l'envoi est noté (`origine` « adresse_donnee ») pour rattacher une réponse.
  - En mode test, rien n'est noté.
  - Un refus arrivé entre-temps annule la proposition.
- **Reprise** : la migration pose l'adresse pour les réponses déjà en base. Sur la vraie base, 6 candidatures :
  - Mc2i en stage ;
  - en alternance : Zenchef, Amplitude Studios, L'Atelier, Blue Yonder, Mc2i.

### D248. Adresse donnée cochée « faite » : proposition retirée

- **Avant** : cocher « fait » sur l'action d'une adresse donnée ne changeait que la case ; la candidature restait proposée à la campagne (D247). La migration 0024 ne lisait la case qu'une fois.
- **Maintenant** (`boite_db.marquer_action`) : cochée « faite », la proposition posée par cette réponse est retirée tant qu'elle n'est pas partie ; l'entreprise n'est plus dans la liste de la campagne. Décochée, elle est reproposée aux conditions de D247 (pas un refus, adresse ni invalide ni déjà écrite, jamais après un envoi).
- Après l'envoi, cocher ou décocher ne change rien : la trace de l'envoi est gardée, jamais deux fois.

### D249. Offres au début de chaque campagne, alerte Telegram groupée

- **Avant** : la campagne ne cherchait que des entreprises (candidatures spontanées) ; les offres n'étaient cherchées et analysées que depuis l'interface.
- **Maintenant** (`Campagne._offres`, avant la préparation des candidatures spontanées) :
  - pour chaque mode de la campagne, recherche avec les sources du profil (France Travail ; La Bonne Alternance en alternance ; Jooble et sites carrières s'ils sont cochés) par `offres/recherche_mode.rechercher_mode`, la même fonction que l'interface ;
  - puis l'analyse habituelle (`analyser_en_attente` : règles Python avant l'IA, D204) ;
  - durée bornée par `CAMPAGNE_OFFRES_DUREE_MAX` (30 min ; `0` : pas d'étape), regardée entre deux sources et entre deux offres : au bout, la campagne passe aux candidatures spontanées et les offres restantes attendent la campagne suivante ;
  - erreur, panne réseau ou IA bloquante : notée au journal, la campagne continue. L'interface tient le verrou de recherche ou d'analyse : cette partie est passée.
- **Seuil par mode** (Paramètres, « Notifier les offres à partir de ») : Très bien (≥ 9), Bien (≥ 7, défaut), Moyen (≥ 5) ou Désactivé.
- **Alerte** (`offres/alertes.py`) : UN message par campagne, offres de tous les modes, éligibles, non archivées, au-dessus du seuil : titre, entreprise, mode, catégorie, lieu, distance si connue, source, lien ; triées par note puis distance ; 15 lignes au plus, puis « … et N autres dans l'onglet Offres ». Jamais la description. Rien n'est envoyé ni postulé.
- **Jamais deux fois** : `candidatures.notifiee_le` (migration 0025). Une offre analysée sous le seuil, inéligible ou archivée est marquée vue tout de suite : changer le seuil plus tard ne fait pas revenir les anciennes. Une offre de l'alerte n'est marquée qu'une fois le message parti ; Telegram injoignable, elle revient à la campagne suivante. Une offre pas encore analysée attend.
- **Reprise** : la migration marque vues toutes les offres déjà en base (167 sur la copie de la vraie base), pour éviter une rafale à la première campagne.
- `/etat` et le message de fin montrent l'étape « offres » (étape en cours, puis nouvelles, analysées, dans l'alerte).

### D250. Rangement Gmail des mails du Chasseur (libellés, archivage)

- **Avant** : les réponses, bounces, réponses automatiques et mes envois restaient dans la boîte de réception ; la boîte n'était jamais modifiée hors nettoyage (D233).
- **Maintenant** (`boite/libelles.py`) : chaque mail RATTACHÉ (ligne d'`envois` ou de `reponses`), retrouvé par son Message-ID dans « Tous les messages », reçoit le libellé `Chasseur/<Mode>/<Catégorie>` (créé s'il n'existe pas, parents compris), puis perd le libellé Boîte de réception (archivé). Sans mode (candidature à choisir) : `Chasseur/À trier`.
- **Catégories** (dans cet ordre) : bounce → Bounce ; à trier → À trier ; positive ou entretien → Positif ; refus → Refus ; action restante (lien, adresse donnée) ou redirection → Action à faire ; demande d'informations ou « à répondre » → À répondre ; automatique → Automatique ; mes envois → Envoyés. Une réponse humaine sans rien à faire (« autre », ou à laquelle j'ai déjà répondu) → À trier.
- **Catégorie changée** : l'ancien libellé Chasseur est retiré, le nouveau posé. Un mail est archivé une seule fois : remis dans la boîte de réception par moi, il y reste.
- **Garde-fous** :
  - uniquement `UID STORE ±X-GM-LABELS.SILENT`, dans une méthode qui refuse avant le serveur tout libellé autre que `Chasseur/...` et `\Inbox` ;
  - `\Seen` relevé avant et après chaque lot de 50 : un changement est remis comme avant et tout s'arrête ;
  - UIDVALIDITY vérifiée ; chaque mail relu juste avant l'écriture ;
  - jamais de suppression, de Corbeille, de MOVE, d'EXPUNGE ni de CLOSE ;
  - jamais un mail non rattaché : il n'est même pas cherché ;
  - étoilé, important ou portant un libellé personnel (les libellés Chasseur ne comptent pas) : libellé ajouté, reste dans la boîte de réception.
- **Lecture seule par défaut** : `scripts/libelles_gmail.py` liste chaque mail (date, entreprise, mode, sens, libellé, archivé ou non et pourquoi) et les écartés avec leur raison, jamais l'objet ni le texte ; `--appliquer` écrit, refusé si un relevé tourne.
- **Au fil de l'eau** : coupé par défaut (`BOITE_LIBELLES_GMAIL`). Activé, le relevé horaire (et celui du début de campagne) range les mails dont le libellé visé n'est pas encore noté ; rien de nouveau : aucune connexion. Une erreur n'arrête jamais le relevé (alerte, nouvel essai au suivant).
- **Noté en base** (`libelles_gmail`, migration 0026) : libellé, état (rangé, introuvable), archivé par nous. Un mail introuvable n'est pas recherché toutes les heures. Gardé par la remise à zéro (D200) : l'annulation en a besoin.
- **Annulation** (`scripts/annuler_libelles_gmail.py`, lecture seule par défaut) : retire les libellés Chasseur de tous les mails qui en portent, remet dans la boîte de réception les seuls mails que le rangement en a sortis (jamais mes envois), puis oublie le rangement en base. Les libellés vides restent dans Gmail.
- **Mesure en lecture seule** sur la vraie boîte (copie de la base migrée) : 35 mails rattachés retrouvés, tous en stage (9 Action à faire, 10 Automatique, 6 Bounce, 1 Envoyés, 3 Refus, 6 À trier), dont 23 à archiver et 12 déjà hors de la boîte de réception ; aucun étoilé, important ou à libellé personnel. 686 introuvables : les mails d'alternance mis à la Corbeille par le nettoyage (D233).

### D251. Libellés Gmail : « Répondue » et « Autre », « À trier » réservé aux décisions

- **Avant** (D250) : une réponse humaine sans rien à faire (« autre », ou à laquelle j'avais déjà répondu) recevait `Chasseur/<Mode>/À trier`.
- **Maintenant** : « À trier » est réservé aux réponses où j'ai une décision à prendre (mode inconnu, catégorie incertaine : état « à trier »). Deux catégories de libellé en plus :
  - `Chasseur/<Mode>/Répondue` : réponse à laquelle j'ai déjà répondu, sans action restante (lien, adresse donnée) ; un refus ou une réponse positive garde son libellé même après ma réponse ;
  - `Chasseur/<Mode>/Autre` : réponse humaine sans action (catégorie « autre », ou sans catégorie).
- **Ordre** (décidé) : Bounce, À trier, Positif, Refus, Répondue, Action à faire, À répondre, Automatique, Autre ; mes envois : Envoyés.
- **Effet mesuré** (lecture seule, vraie base, stage) : Action à faire 9, Automatique 10, Bounce 6, Envoyés 1, Refus 3 (répondus, ils gardent Refus), Répondue 0, À trier 6 (toutes à l'état « à trier »), Autre 0.
- **Table changée** : le libellé attendu est recalculé à chaque relevé et comparé à celui noté en base (`libelles_gmail`). Un mail déjà libellé dont le libellé attendu a changé est rerangé, que sa catégorie ait changé ou que la table de correspondance ait changé (comme ici). L'ancien libellé Chasseur est remplacé, le mail n'est pas archivé une seconde fois.

### D252. Vérification DNS du domaine avant tout envoi

- **Avant** : un domaine inexistant n'était découvert qu'au bounce (« domaine introuvable »), après l'envoi.
- **Maintenant** (`shared/verif_mx.py`, dnspython, résolveur du système) :
  - le domaine a un MX : valide ; pas de MX mais une adresse A ou AAAA : valide (RFC 5321, 5.1) ;
  - NXDOMAIN, MX nul « 0 . » (RFC 7505), ni MX ni A/AAAA : invalide, raison notée ;
  - panne DNS (délai, SERVFAIL, pas de résolveur) : inconnu, JAMAIS invalide ; l'adresse part comme avant, une ligne au journal ;
  - jamais de test SMTP : ni connexion au serveur de l'entreprise, ni RCPT TO.
- **Cache** (`domaines_mx`, migration 0027, commun à tous les utilisateurs) : un verdict valide ou invalide sert 30 jours ; une panne n'est jamais gardée.
- **Où** :
  - envoi (interface et campagne), juste avant chaque mail : adresse invalide notée dans `etats_adresses` (code `dns`, pour tous les modes, comme un bounce définitif), puis le secours suivant est pris (D228) ; dans une campagne, seulement s'il était dans la liste validée, sinon rien ne part pour cette entreprise ;
  - résumé de la campagne (`pretes_verifiees`) : seules des adresses vérifiées (ou au DNS injoignable) sont proposées à la validation ;
  - relance : refusée avec la raison si le domaine ne reçoit plus de courrier.
  - Mode test du compte : rien n'est noté en base, l'adresse est seulement écartée pour ce lancement.
- **Raison affichée** : « Invalide : adresse (domaine inexistant (DNS)) » dans Spontanées, au lieu de « Revenue invalide : adresse » ; les invalides par bounce montrent aussi leur raison.
- **Mesure en lecture seule** (vraie base, `scripts/mesurer_mx.py`, sans cache) : 949 adresses, 555 domaines ; 539 avec MX, 7 avec A seulement, 9 inexistants, 0 panne. Les 10 adresses déjà invalidées par un bounce « domaine introuvable » sont toutes sur ces domaines inexistants (10 sur 10) ; les 86 autres adresses invalides (adresse inexistante, boîte désactivée, non destinée...) sont sur des domaines valides : aucun faux positif. Les 9 domaines inexistants ressemblent à des erreurs d'extraction (akur8.the, front.since, risk.the, digitalcook.ea...). Aucune entreprise à envoyer en ce moment : effet immédiat nul.

### D253. Export du suivi des candidatures et des réponses (CSV, XLSX)

- **Quoi** : page Candidatures, « Exporter en CSV » et « Exporter en XLSX », pour le mode de la page ou « Tous les modes » (`GET /api/suivi/export?format=csv|xlsx&tous_modes=true`, lecture seule). Une ligne par candidature, lue par `database/suivi_db.lire_suivi` comme le tableau : offres postulées et candidatures spontanées envoyées.
- **Colonnes** : Mode, Type, Entreprise, Poste, Adresse visée, Date d'envoi, Statut (libellés du tableau, « Postulée » pour une offre), Dernière réponse (date et heure de Paris), Catégorie de la réponse (bounce avec sa raison ; « déjà répondu » noté), Action à faire, Relance (proposée le, envoyée le, écartée).
- **Action à faire** : les mêmes que le message Telegram (D242, `boite/notifications.categorie_et_actions`) pour les réponses qui demandent quelque chose de moi, puis « relance proposée, à valider », ou « à relancer » sans relance proposée.
- **Jamais** le texte d'un mail, un brouillon de réponse ou de relance.
- **CSV** : UTF-8 avec BOM, séparateur « ; » ; une cellule qui commence par = + - @, une tabulation ou un retour chariot est précédée d'une apostrophe (jamais lue comme une formule). **XLSX** : écrit sans nouvelle dépendance (Office Open XML minimal, chaînes en ligne, aucune formule), en-tête en gras et figé, filtre automatique.
- **Mesure** (vraie base, lecture seule, tous modes) : 502 lignes (alternance 415, stage 87), 180 avec une réponse, 45 avec une action à faire ; le XLSX relu par LibreOffice donne exactement les mêmes cellules que le CSV.

### D254. Extension réelle à l'extraction des adresses

- **Constat** (D252) : des domaines inexistants viennent d'adresses mal découpées dans le texte d'une page (« positions@akur8.The team » lu « positions@akur8.the »).
- **Liste de l'IANA figée** dans le dépôt (`shared/referentiels/tlds_iana.txt`, version 2026120200, 1 435 extensions), lue sans appel réseau ; mise à jour en retéléchargeant le fichier.
- **À l'extraction** (pages des entreprises, déobfuscation, adresses données dans une réponse, `shared/tld.couper_extension`) :
  - extension réelle : gardée ;
  - extension collée à un mot suivant, précédée d'une extension réelle : coupée (« acme.com.The » → acme.com, « acme.frNous » → acme.fr, coupe avant la majuscule seulement) ;
  - sinon : adresse refusée. `est_email_valide` refuse aussi une extension inconnue de l'IANA.
- **Limite** : une extension réelle sur un domaine qui n'existe pas (« pointrdv.fr », « dotfile.paris ») passe ce filtre ; la vérification DNS avant envoi (D252) l'écarte.
- **Adresses déjà en base** : `scripts/lister_adresses_mal_coupees.py` les liste en lecture seule, avec une correction probable tirée des données gardées (adresses de l'entreprise, domaine de son site). Le texte des pages n'est pas gardé en base. Rien n'est corrigé sans décision.
- **Mesure** (vraie base, lecture seule) : 10 adresses sur 9 domaines, dans 7 entreprises (alternance), toutes déjà écrites ; 5 sans extension réelle, 4 sur un domaine inexistant.

- **Décision sur les 10 adresses mesurées** : aucune correction, pas de script. Elles restent invalides. Les autres adresses connues de ces entreprises sont déjà en base, et aucune adresse devinée à partir du domaine n'est ajoutée (risque de bounce). Si ces entreprises ressortent en stage ou en job, la nouvelle extraction trouvera la bonne adresse.

### D255. Import d'un CV dans le profil

- **Où** : page Profil, « Pré-remplir depuis mon CV » (PDF ou .docx, 5 Mo au plus), pour le mode de la page.
- **Texte sans IA** : PDF par `pdftotext` (poppler, 10 pages au plus, 30 s au plus), DOCX lu directement (zip et XML, paragraphes et tableaux, archive piégée refusée), sans nouvelle dépendance. Fichier lu en mémoire, jamais écrit sur le disque ni en base. Un PDF scanné (presque aucun texte) est refusé avec la raison.
- **Rangement par l'IA locale** : usage « cv » (`IA_MODELE_CV`, défaut ministral-3:8b), température 0, schéma `ProfilDuCV` imposé et validé (formation, expériences, compétences, langues ; consigne de recopier le CV). Refusé sans aucun appel si le serveur d'IA configuré n'est pas sur cette machine ou le réseau local : le CV ne sort pas.
- **Anti-invention, sans IA** : chaque élément proposé doit être écrit dans le CV, mot pour mot (`shared.anti_invention.present`, mots outils exceptés) ; sinon il est écarté et montré avec ses mots absents (« Anglais C1 » quand le CV dit B2).
- **Champs selon le mode**, là où la page les montre : formation (alternance ; stage sur une ligne ; pas en job), expérience et compétences (tous), langues (alternance « Langues », job « Atouts » ; pas en stage).
- **Validation** : chaque champ est montré avec sa valeur actuelle et la proposition modifiable ; choix par défaut « Ignorer », sinon « Remplacer » ou « Ajouter à la suite » ; compétences : seules les nouvelles, une case chacune, non cochée. Seuls les champs choisis sont enregistrés (`/api/profil/cv/appliquer`), un champ hors du mode est refusé sans rien écrire. Modifications non enregistrées du formulaire : enregistrées d'abord, sur confirmation.
- **Mesure** (vrai CV, PDF, IA locale) : 2 244 caractères lus instantanément, rangement en 55 s ; 25 éléments proposés (3 formations, 2 expériences, 17 compétences, 3 langues), aucun écarté.

### D256. Temps de trajet en transports (PRIM, Île-de-France Mobilités)

- **Quoi** : durée et nombre de correspondances en transports en commun, du domicile du profil à une offre ou à une entreprise, pour une **arrivée à 9 h un mardi ordinaire** (premier mardi ouvré à venir, hors du 20 décembre au 5 janvier et hors août). Affiché sur la liste et la fiche des offres, et dans Spontanées (« 🚇 35 min, 1 correspondance », « ≈ » quand l'arrivée est le centre de la commune). **Aucune note automatique** : la durée ne change ni le score, ni le tri par défaut, ni l'éligibilité, tant que les durées réelles n'ont pas été vues.
- **Calculateur** : Navitia de PRIM (`/marketplace/v2/navitia/journeys`, `datetime_represents=arrival`, coordonnées « lon;lat ») ; trajet « best » de Navitia, sinon le plus court ; « à pied » quand il n'a aucune section en transports. Adresse réglable par `PRIM_URL` (le portail PRIM refuse la lecture automatique de sa documentation : à confirmer à la première mesure).
- **Jeton** : `PRIM_API_KEY`, envoyé dans l'en-tête `apikey` seulement, jamais dans une URL, un message ou un journal. Sans jeton : la fonction est désactivée, sans erreur ni appel.
- **Adresse** : le domicile est situé par l'API Adresse à l'enregistrement du profil (D220) ; ses coordonnées ne partent que vers PRIM.
- **Cache** par couple départ et arrivée (table `trajets`, migration 0028, coordonnées arrondies à 4 décimales), valable 90 jours. « Aucun trajet » (`no_solution`) est un résultat et se met en cache. Une erreur, une réponse illisible, un jeton refusé ou un quota atteint ne s'y écrivent jamais.
- **Quota** : plafond de `PRIM_PLAFOND_JOUR` appels par jour (défaut 500 ; une clé nouvelle aurait 1 000 par jour et 5 par seconde selon les sources publiques, à vérifier dans « Ma consommation API »), 4 appels par seconde au plus ; un 429 arrête les appels jusqu'à minuit UTC ; un 401 ou 403 arrête l'étape.
- **Quand** : étape « trajets » de la campagne, après les offres, 10 minutes au plus ; offres éligibles non archivées d'abord, puis entreprises des modes (pas encore contactées d'abord) ; lieu connu à la commune au moins. Jamais bloquante : une erreur n'est notée qu'au journal. Une page ne calcule jamais : elle lit le cache.
- **Mesure** : `scripts/mesurer_trajets.py`, en lecture seule (base en mode=ro, ni cache ni compteur de quota), sans afficher le jeton ni le domicile ; à lancer une fois le jeton mis.

### D257. Envoi en parallèle : chevauchement vérifié sans durée réelle

- **Constat** : `test_mesure_du_gain` (D230) mesurait le gain en minutes simulées avec une horloge réelle accélérée (1 s réelle = 10 min simulées) ; sur une machine chargée, il a échoué après la fusion d'import-cv (8,97 min < 9,5).
- **Test déterministe** (`test_la_preparation_du_job_tient_pendant_l_envoi_du_stage`) : après son premier mail, le fil d'envoi du stage attend (30 s au plus) que la liste du job soit proposée sur Telegram. En parallèle, la préparation du job se termine pendant cette attente ; en séquentiel, l'attente s'épuiserait et le test échoue. Aucune durée réelle n'est comparée ; vérifié aussi avec un processeur bridé à 15 %.
- **La mesure du gain** reste disponible à la demande (`MESURE_LONGUE=1`), comme celle des réglages par défaut.

### D258. Délai de recherche hors coupures, campagne de nuit

- **Délai** (constat du 3 décembre : la coupure de 09:18 à 10:24 a pris 66 des 90 min du job) : l'échéance de la recherche est repoussée de chaque minute sans connexion (`Reseau.secondes_coupees`, cumul des coupures revenues, attendues par la préparation, la recherche d'emails ou l'envoi). Fin : « durée maximale atteinte (90 min, coupure de 1 h 06 non comptée) ». Les pauses de la recherche web restent comptées.
- **Campagne de nuit** : minuteur à 01:00, du lundi au vendredi (`Persistent`, `WakeSystem` gardés). Lancée avant `CAMPAGNE_HEURE_FIN_RECHERCHE` (07:30), la recherche continue jusqu'à la cible (30 adresses par mode) ou jusqu'à cette heure, au lieu de `CAMPAGNE_DUREE_MAX_MODE`. Ordre des modes inchangé (stage d'abord) ; chaque mode garde pour les suivants un tiers du temps restant par mode suivant (au plus tout) : le job a au moins un tiers du temps restant, et tout ce qui reste si le stage finit plus tôt. Lancée après (rattrapage au réveil du PC), durée maximale par mode comme avant. `CAMPAGNE_ENTREPRISES_MAX_MODE` (150) s'applique toujours.
- **Heures calmes**, de 22:00 à `CAMPAGNE_HEURE_FIN_RECHERCHE` : messages Telegram sans sonnerie (`disable_notification`). Une liste prête pendant ces heures attend leur fin, puis part avec sonnerie (à 07:30). L'heure limite de validation reste `CAMPAGNE_HEURE_LIMITE` (16:00) ; `CAMPAGNE_HEURE_FIN_RECHERCHE` est une variable nouvelle (même sens gardé pour l'ancienne).

### D259. Sources des candidatures spontanées du job : filtres Sirene, codes des grands domaines, répartition
- **Constat** (campagne du 3 décembre) : les 100 entreprises job venues de Sirene étaient 98 syndicats de copropriété (NAF 81.10Z, catégorie juridique 9110) et 2 entrepreneurs individuels, 64 sans salarié, toutes dans le 1er arrondissement : les domaines job (D, H, K, M, N) n'avaient aucun code NAF, la recherche ne portait que sur les secteurs choisis (81 contient les copropriétés), « sans salarié » était cochée et les 100 premiers résultats d'une seule requête pour 75, 92, 93, 94 étaient pris.
- **Filtres** (mode job, `shared/modes.py`, clé `sirene`) : catégorie juridique 91… exclue dans la requête (`-categorieJuridiqueUniteLegale:91*`, essayée sur l'API : 2 323 + 51 356 = 53 679, exact) et revérifiée à la réception ; tranches NN et 00 (sans salarié) jamais cherchées, même cochées.
- **Codes des grands domaines** (`shared/referentiels/naf_job.txt`, figé) : D 47 ; H 10, 18, 20, 21, 22, 26, 27, 32 ; K 80, 81, 88, 96 ; M 78, 82 ; N 49, 52, 53. Cherchés comme les secteurs choisis, après eux ; jamais les cœurs informatique (D227). **Exclusions du job**, quelle que soit l'origine du code : 56.30Z (débits de boissons) et les postes à éviter du profil job : boissons alcoolisées, viande de boucherie et charcuterie, tabac, jeux d'argent, banques et services financiers (64, 66), déménagement et BTP (49.42Z, 41, 42, 43). En NAF 2025 : cibles de la même classe, ou cible unique.
- **Ordre** : 10 à 249 salariés d'abord (palier 0), les autres tailles cochées, les effectifs inconnus et les transverses ensuite, « tous les secteurs » en dernier. Une requête par département ; dans un palier, chaque département a une part égale de ce qui reste de la limite (partagée par ses requêtes), puis le reste va à qui en a encore. Mesure en lecture seule sur une copie de la base (profil job réel, limite 100) : 24, 25, 25, 26 entreprises pour 75, 92, 93, 94, toutes de 10 à 249 salariés, 66 codes postaux, aucune copropriété ; 16 administrations publiques (catégorie 7…, comptées, pas exclues).
- **Moins de 10 salariés** (taille Sirene connue) : 2 domaines de la recherche web au plus en job, au lieu de 8 (`sites_recherche_tpe`).
- **Base** : `scripts/retirer_job_hors_filtres.py` liste (lecture seule) les entreprises de la file job sous ces filtres, jamais contactées (ni `mail_envoye`, ni date d'envoi, ni adresse donnée, ni historique, ni adresse dans `emails_contactes`) ; `--appliquer` retire la ligne job, et l'entreprise si elle n'est dans aucun autre mode, en une transaction, refusée si la base a changé depuis le plan. Plan du 3 décembre : 100 sur 100 (98 copropriétés, 2 sans salarié).
- La Bonne Boîte (avant Sirene) : plus tard, l'application France Travail n'a pas encore l'API (`invalid_scope`).
- Tests : `tests/test_sources_job.py`.

### D260. Ajustements des sources du job : sans transports terrestres, sans administrations publiques
- **Domaine N** : 52 et 53 seulement ; la division 49 (transports terrestres) n'est plus cherchée : surtout des postes de chauffeur, et pas de permis.
- **Administrations publiques** (catégorie juridique 7…) : écartées du job comme les copropriétés, dans la requête (`-categorieJuridiqueUniteLegale:(91* OR 7*)`, essayée sur l'API : 4 276 = 4 047 + 229 dans le 93 pour 88.10A, 88.99B, 52.29A) et à la réception. Le 3 décembre, la mesure de D259 en comptait 16 sur 100 (CCAS, communes). `scripts/retirer_job_hors_filtres.py` les retire aussi de la file job, mêmes garanties (jamais une entreprise contactée, autres modes gardés).
- **Charcuterie** : déjà exclue par D259 (10.11Z, 10.13A, 10.13B, 47.22Z) ; tests ajoutés.
- Tests : `tests/test_sources_job.py`.

### D261. Adresses d'un autre pays : noms de pays et régions, mots collés, jamais retenues
- **Constat** (Ipsos, 3 décembre) : jobs.zambia@ipsos.com envoyée : « zambia » n'était pas dans `[pays_etrangers]`, « careersanz » n'était pas reconnu (mot collé), et une variante étrangère restait retenue quand l'entreprise n'avait qu'elles (seule career.mena@ était écartée).
- **Liste figée** (`validation_emails.txt`) : `[pays_etrangers]` (mot de la partie avant @ ou extension) complétée des noms de pays en anglais et en français sans accents, et des régions (emea, apac, latam, anz, dach, nordics, africa, americas, middleeast…). Pas de prénom (jordan, chad, georgia, maurice, israel). Nouvelle section `[extensions_etrangeres]` : codes de pays qui ne comptent que comme extension du domaine (.it, .sn, .ae, .sa…), parce que comme mot ce sont souvent des abréviations (« stage-it@ » l'informatique, « cm-sales@ », « sa.contact@ ») ; pas les extensions employées partout (.co, .io, .ai, .me, .tv).
- **Mots collés** : un mot de recrutement de 3 lettres et plus collé à un pays, avant ou après (« careersanz », « jobsuk », « ukjobs ») ; jamais « it » ni « us ». « us » après contact, join, tell, write, email, mail, reach, talk ou meet est de l'anglais (« contact-us@ », « join-us@ ») : 3 adresses en base. Un identifiant hexadécimal (« 023cc7bc…@ ») n'est pas lu comme des mots.
- **Jamais retenue, même seule** : `destinataire.choisir` écarte toute adresse étrangère, ni destinataire ni secours ; l'entreprise n'est alors ni prête ni envoyée. Restent possibles : l'adresse donnée dans une réponse (D236), confirmée par une réponse (D232), ou choisie à la main.
- **Base** (lecture seule, `scripts/lister_adresses_etrangeres.py`, le 3 décembre) : 241 adresses trouvées, 24 étrangères dont 4 que D228 ne voyait pas (careersanz@ et jobs.zambia@ipsos.com, contact.suisse@almond.eu, serviceclient@orangebusiness.sn) ; aucune entreprise pas encore contactée dont le destinataire change ; 39 adresses étrangères déjà contactées (alternance de mai à septembre, envois groupés du stage du 26/11 au 02/12 d'avant D228, Almond et Ipsos le 03/12). Aucune écriture : décision à la main.
- Tests : `tests/test_adresses_etrangeres.py`, `tests/test_une_adresse.py` mis à jour.

### D262. La Bonne Boîte v2, source job avant Sirene
- **Accès** : abonnement fait le 3 décembre ; jeton accordé pour le scope `search office api_labonneboitev2` (scope seul : jeton accordé, mais la recherche répond 403 « Invalid scope »). `GET https://api.francetravail.io/partenaire/labonneboite/v2/recherche` : `granddomain` (lettres ROME, répété), `domain`, `department_number` (un lieu est obligatoire : city, citycode, postcode, department, department_number ou region), `page`, `page_size` (100) ; tri par potentiel d'embauche décroissant ; réponse `{hits, items}` (hits plafonné à 10 000), chaque item : siret, company_name, naf, headcount_min/max, department_number, postcode, hiring_potential ; ni adresse email (seulement « yes »), ni catégorie juridique. 2 requêtes par seconde par application (en-têtes X-Ratelimit) : 0,6 s entre deux appels, second essai après un 429.
- **Règle** (`spontanees/la_bonne_boite.py`, mode job, `la_bonne_boite` dans `shared/modes.py`) : grands domaines du profil, un département à la fois (75, 92, 93, 94), une part égale de la limite par département, 5 pages au plus par département. Chaque SIRET est relu dans Sirene (établissement actif, unité légale active) : mêmes données que Sirene et mêmes filtres à la réception (copropriétés, administrations, sans salarié, codes NAF exclus du job), département vérifié, et cœurs des domaines que le profil n'a pas choisis eux-mêmes écartés (informatique de M18 par le grand domaine M, comme D227). Dédoublonnage par SIRET puis SIREN, avec la base et entre les pages ; Sirene complète ensuite sans doublon. Source « lbb », potentiel d'embauche dans `extra.la_bonne_boite`. Une erreur (jeton, 403, réseau) est écrite au journal et Sirene prend la suite.
- **Exclusions du job** complétées : taxis, autocars, fret routier (49.32Z, 49.39A/B/C, 49.41A/B/C), surtout des postes de chauffeur ; transports urbains (49.31Z) gardés.
- **Mesure** (lecture seule, copie de la base, profil job réel, limite 100, 17 s) : 100 entreprises de La Bonne Boîte, 27/24/24/25 pour 75, 92, 93, 94, 53 codes postaux ; 400 reçues, 104 écartées, 5 fermées ; Sirene non interrogé (limite atteinte). Tailles surtout de 250 salariés et plus (79), 10 à 249 : 21. Secteurs : nettoyage (81) 33, services administratifs (82) 11, action sociale (88) 7, santé (86) 6, enseignement (85) 6. Aucune copropriété, administration ni informatique.
- Tests : `tests/test_la_bonne_boite.py`.
### D263. Filtre et tri par temps de trajet
- **Offres et Spontanées** : filtre « Trajet » (Tous trajets, moins de 20, 30, 45 min, 1 h, 1 h 30) et tri « Trajet le plus court », à côté de la distance (D220). Durée en transports depuis le domicile (D256), lue dans le cache, jamais calculée par l'affichage.
- **Sans durée connue** (pas encore calculée, ou pas de trajet en transports) : visible par défaut, case « Garder celles sans durée connue » cochée ; à la fin du tri, dans l'ordre d'avant (offres : la note départage).
- Sans adresse de domicile dans le profil : filtre, case et tri par trajet désactivés.
- **Aucune note automatique** : l'affichage seulement ; ni la note, ni l'ordre de la recherche d'emails et de l'envoi ne changent.
- Logique commune `static/js/trajet.js` ; tests exécutés par Node (`tests/test_filtre_trajet.py`).

### D264. Ordre des tailles dans la file job
- Constat du 3 décembre : 79 entreprises sur 100 de La Bonne Boîte avaient 250 salariés et plus (tri par potentiel d'embauche), et les grandes entreprises finissaient surtout en « site carrières », sans mail.
- **Ordre** : 1. La Bonne Boîte, 10 à 249 salariés ; 2. Sirene, 10 à 249 salariés ; 3. La Bonne Boîte, 250 salariés et plus ; 4. le reste (Sirene, autres tailles, puis La Bonne Boîte, autres tailles du profil). Une part égale par département à chaque étape.
- La Bonne Boîte ne filtre pas par taille dans la requête : la taille est celle relue dans Sirene. Les pages lues en 1 sont gardées en mémoire et reprises en 3 et 4, sans nouvel appel. La Bonne Boîte suit désormais aussi les tailles du profil, comme Sirene (effectif inconnu seulement si l'option est cochée).
- Une passe n'est pas lancée si la limite est déjà atteinte ; après une erreur de La Bonne Boîte, Sirene seul.
- **Mesure** (lecture seule, copie de la base, profil job réel) : limite 150, 150 entreprises de La Bonne Boîte 10 à 249 en 28 s (38/38/37/37 par département), tailles 50-99 : 48, 100-199 : 47, 20-49 : 28, 200-249 : 17, 10-19 : 10 ; Sirene non interrogé. Limite 600 : encore 600 de La Bonne Boîte 10 à 249 (2 000 reçues). Avec une seule page par département (essai) : 77 de La Bonne Boîte puis 523 de Sirene, toutes de 10 à 249.
- Tests : `tests/test_la_bonne_boite.py`.

### D265. Campagne robuste : entreprise en erreur, envoi coupé, rappels, garde-fou du minuteur
- **Constat** (campagne du 10 décembre, lecture seule) : `ValueError` pendant la recherche de VACANCES VOYAGES LOISIRS (« invalid literal for int()… '8203Espagne</option>… », non reproduite le jour même : vvl.org donne contact@vvl.org) ; tout le mode job s'est arrêté, et le résultat de l'entreprise précédente (contact@insertionservice.fr) a été perdu, faute de sauvegarde avant l'erreur. À 14:15, connexion revenue derrière le portail captif « Paris Wi-Fi » (NetworkManager « connected (site only) » jusqu'à 14:15:55) : `ConnectionResetError` à la connexion SMTP, envoi arrêté après 4 mails, campagne finie ; 14 mails stage et 23 job non envoyés.
- **Entreprise en erreur** (`spontanees/recherche_emails.py`) : chaque entreprise dans son propre `try`. Erreur : trace complète et dernière page demandée au journal (`lecture_site.derniere_page`), site vérifié gardé, `extra.erreur_recherche` (nombre, jour, type, message, page). Pas reprise le même jour ; reprise une fois un autre jour ; après la deuxième, plus jamais (`a_scraper`, `compter_a_scraper`, `ERREURS_RECHERCHE_MAX`). Reprise réussie : erreur effacée. Erreur pendant une coupure de connexion : entreprise remise en l'état, pas marquée. Une erreur hors d'une entreprise enregistre d'abord celles déjà traitées. INSERTION SERVICE, restée non traitée, est reprise par la file au prochain lancement job.
- **Envoi coupé** (`shared/smtp.py`, `spontanees/envoi.py`, `spontanees/campagne.py`) : `ErreurSmtp.passagere` (exception réseau, délai, réponse 4xx hors envoi) et `etape`. En campagne, le même mail est réessayé après `REPRISE_SMTP_S` (60, 120, 240, 480, puis 900 s) tant que l'heure limite n'est pas atteinte ; la connexion est attendue si elle est coupée. Coupure pendant la remise (`etape` envoi) : le mail a pu partir, l'entreprise est marquée envoyée avec la note « envoi incertain », compte dans le plafond, jamais renvoyée. L'interface ne change pas (pas de nouvel essai). Arrêt : le message dit combien de mails restent prêts pour la campagne suivante ; ils y repartent, une fois chacun.
- **Rappels** : `RAPPELS` 12:00 et 15:00, pour chaque liste partie avant et sans réponse, avant l'heure limite ; même jeton et mêmes boutons ; boutons retirés de la liste et des rappels à l'envoi ou à l'abandon.
- **Minuteur inactif du 5 au 9 décembre** (journal de systemd --user) : il n'a jamais été arrêté ni désactivé avant le redémarrage du 9 à 21:29. Le service `chasseur-campagne.service` (oneshot) restait actif longtemps après la fin de la campagne : jeudi 4, « Campagne terminée » à 20:39, puis l'attente des boutons de fin (`CAMPAGNE_FIN_ATTENTE_MIN`, 60 min) coupée par la veille du PC, service fini le vendredi 5 à 10:49 ; le lancement du vendredi 01:00 a été perdu (un minuteur ne relance pas un service en cours). Lundi 7 à 01:00 : lancée sans réseau, PC en veille, finie le mardi 8 à 15:03 ; rattrapage de mardi (`Persistent=true`) jusqu'au mercredi 9 à 04:20 ; rattrapage de mercredi jusqu'à 21:26. Le message « pas de prochaine campagne programmée (chasseur-campagne.timer inactif) » était faux : `NextElapseUSecRealtime` est vide tant que le service lancé tourne ; et l'attente de ce message (12 h au plus) n'était donc jamais bornée par la campagne suivante.
- **Correction** (`shared/extinction.py`) : pendant la campagne, prochaine heure calculée depuis `TimersCalendar` par `systemd-analyze calendar` ; `etat_minuteur()` (actif, activé au démarrage, campagne en cours depuis).
- **Garde-fou** (`shared/garde_minuteur.py`, appelé par `scripts/boite.py --appliquer --telegram`) : en semaine de 8 h à 18 h, minuteur inactif, non activé au démarrage, ou campagne en cours depuis 20 h et plus : journal à chaque relevé, Telegram une fois par jour (`DATA_DIR/campagne/alerte_minuteur.txt`). Lecture seule ; systemctl muet : rien d'affirmé.
- **Réseau** (journal de NetworkManager, lecture seule, aucun réglage changé) : nuit du 4, Wi-Fi coupé par rfkill logiciel (« WLAN soft blocked ») du 3 à 18:22 au 4 à 09:06, donc coupé à la main ou par la touche Wi-Fi. Nuit du 10 : PC sur le partage de connexion d'un téléphone ; perte des balises à 06:59:48 puis « ssid-not-found » (le point d'accès a disparu), essais sur PlanetCampus refusés ; retour à 12:26 après un rfkill off/on ; veille capot fermé de 12:43 à 14:13, réveil sur « Paris Wi-Fi » (portail captif).
- Tests : `tests/test_campagne_robuste.py`.

### D266. Interface : suivi et boîte réunis, recherche et validation dans Spontanées
- **Cap du 10 décembre** : campagne automatique arrêtée (minuteur désactivé), recherches lancées à la main jusqu'à l'hébergement ; Telegram sera retiré (branche sans-telegram). Les branches veille-campagne et horaires sont abandonnées, jamais fusionnées.
- **Onglet Réponses supprimé**, fondu dans Candidatures (`static/js/suivi_reponses.js`) : bloc « À traiter » (réponses à trier avec rattachement, actions pas faites, brouillons de réponse pas encore répondus, relances proposées ; ce mode ou tous les modes), réponse reçue sur la carte (étiquette, et le détail sous « Plus » : phrase, brouillon, Gmail, annulation), filtre « Réponse » (catégorie, réponse automatique, adresse en échec, sans réponse), statistiques repliées sous le tableau. Les routes `/api/reponses`, `/api/relances`, `/api/statistiques` ne changent pas. L'ancre `#reponses` mène au suivi.
- **« Actualiser la boîte »** (`boite/actualisation.py`, `POST /api/boite/actualiser`, `GET /api/boite/etat`) : le relevé complet du relevé horaire (`relever_et_appliquer` : lecture seule de la boîte, tri, sauvegarde puis écriture, relances proposées, libellés Gmail si activés) dans un fil, pour l'utilisateur connecté, sans Telegram. Étapes affichées (`etape` de `relever_et_appliquer`), puis résumé (mails rattachés, statuts, adresses invalidées, relances, rangement, alertes) ou l'erreur. Refusé si une campagne tourne, si un envoi ou une recherche de l'utilisateur tourne, ou si un relevé est en cours (verrou `boite_<id>`, celui du relevé horaire). Jamais d'envoi.
- **« Lancer une recherche »** (`spontanees/campagne_interface.py`, `POST /api/spontanees/campagne/lancer` et `/arreter`, `GET /api/spontanees/campagne`) : la campagne (D213) dans un fil de l'application, modes et cible (1 à 100) choisis, `validation` « interface » (préparation seule : ni liste Telegram, ni envoi, ni compte d'envoi exigé) et `fin` « rien ». Le reste du déroulé ne change pas (relevé de la boîte, offres D249, trajets). Avancement : `Campagne.texte_etat()`. Le bloc « Dernière campagne automatique » (bilan et journal) est remplacé par l'état de la dernière recherche : date, état, une ligne de résultat par mode. Une seule campagne sur le serveur (verrou « campagne »).
- **« Envoyer la sélection »** : l'onglet « Prêtes à envoyer » montre toutes les entreprises que l'envoi viserait (`stats.pretes`, `envoi.pretes`, plus seulement les 30 prochaines), chacune avec une case ; « Tout cocher », « Tout décocher ». `POST /api/spontanees/envoyer` accepte `ids` : seules ces entreprises, à l'adresse montrée (`autorises`, comme la liste validée de la campagne) ; une entreprise qui n'est pas prête dans ce mode, ou d'un autre utilisateur, est ignorée (400 si aucune). Le bouton de l'étape 3 envoie la sélection, plus « les N prochaines ». Sans `ids`, l'API garde l'ancien comportement.
- **Retirés** : `POST /api/archiver` (doublon de `/api/offre/archivage`), `GET /api/logs` (aucun écran ne l'affichait ; les tests lisent le journal en mémoire). `GET /api/lettre_pdf/{ref}` est gardée : elle sert au téléchargement du PDF de la lettre (URL rendue par `/api/telecharger_pdf`), contrairement à ce que disait l'inventaire.
- **Documentation de l'API** (`/docs`, `/openapi.json`) : seulement avec `CHASSEUR_DEV=true`, toujours pour les connectés ; sinon 404.
- Tests : `tests/test_interface_suivi.py`.

### D267. Brouillons de réponse dans Gmail, relevé toutes les heures
- **Libellés par mode** : déjà le cas (D250, `boite/libelles.libelle`) : `Chasseur/Stage/<Catégorie>`, `Chasseur/Job/<Catégorie>`, `Chasseur/Alternance/<Catégorie>` ; une réponse sans mode (à trier) : `Chasseur/À trier`. Vérifié par un test.
- **Brouillons automatiques** (`boite/brouillons.py`, appelés par `boite/lancement.relever_et_appliquer`, donc par le relevé horaire et par « Actualiser la boîte ») : si `BOITE_BROUILLONS_GMAIL=true`, pour chaque réponse humaine rattachée qui a un brouillon proposé (catégories positive, demande d'informations, redirection : `tri.CATEGORIES_AVEC_BROUILLON`), ni à trier, ni déjà répondue, ni déjà servie : IMAP APPEND dans le dossier `\Drafts`, drapeau `\Draft`, `In-Reply-To` et `References` = Message-ID du mail reçu, objet « Re: … ». Jamais envoyé.
- **Jamais deux brouillons pour le même mail** : `reponses.brouillon_gmail_le` (migration 0029), posé après le dépôt ; un mail servi ne l'est plus jamais, même si le brouillon a été supprimé, modifié ou envoyé dans Gmail. Avant chaque dépôt, recherche en lecture seule (EXAMINE, `SEARCH HEADER In-Reply-To`) dans les Brouillons : déjà là (dépôt fait sans être noté, brouillon écrit à la main) → noté, rien de déposé. Le bouton « Créer le brouillon dans Gmail » suit les mêmes règles et disparaît une fois le brouillon déposé (« Brouillon déposé dans Gmail le … »).
- **Lecture seule pour le reste** : APPEND reste la seule écriture de ce module ; aucune commande STORE, MOVE, COPY, EXPUNGE ni SELECT n'est envoyée (vérifié par les tests). Un échec (boîte injoignable, APPEND refusé) n'arrête jamais le relevé : alerte au résumé, nouvel essai au relevé suivant.
- **Relevé toutes les heures, tous les jours** : `chasseur-boite.timer` passe de `Mon..Fri 08..18:00` à `OnCalendar=hourly` (24 relevés par jour), en attendant le planificateur du conteneur. Toujours ni rattrapage ni réveil du PC.
- **Garde-fou du minuteur de campagne retiré** (`shared/garde_minuteur.py`, D265) : le minuteur de la campagne est désactivé exprès depuis le 10 décembre ; l'alerte Telegram partait chaque jour de semaine (déjà le 10).
- Tests : `tests/test_boite_brouillons.py`.

### D268. Telegram retiré, extinction du PC retirée
L'application va dans un conteneur, sur un serveur toujours allumé, et tout se valide dans l'interface (D266). Rien ne dépend plus de Telegram.
- **Campagne** (`spontanees/campagne.py`) : `CAMPAGNE_VALIDATION` = `interface` (défaut : préparation seule, la liste reste dans « Prêtes ») ou `auto` (envoi, jusqu'à `CAMPAGNE_HEURE_LIMITE`). `telegram` est refusé avec un message clair, pour qu'un ancien `.env` ne lance jamais rien d'inattendu. Retirés avec lui : boutons « Envoyer » et « Voir d'abord », rappels de 12:00 et 15:00 (D265), heures calmes (D258), messages d'avancement modifiés, commandes `/etat` et `/aide` (D226), message gardé faute de connexion et message au retour de la connexion (D219, D226). L'avancement reste dans `texte_etat()` (montré sous « Lancer une recherche ») ; tous les messages vont au journal de la campagne, en entier. Une campagne interrompue est notée au journal de la suivante.
- **Extinction et veille en fin de campagne** retirées (`shared/extinction.py`, `CAMPAGNE_FIN`, `CAMPAGNE_FIN_ATTENTE_MIN`, règle polkit) : leur annulation passait par Telegram, et un serveur ne s'éteint pas. `CAMPAGNE_FIN*` et `TELEGRAM_*` restés dans un `.env` sont sans effet.
- **Boîte** : plus de message groupé au relevé (D242), plus d'option `--telegram` de `scripts/boite.py`. Ce qui demande une action reste dans Candidatures, « À traiter », et dans l'export du suivi (`boite/a_traiter.py`, ex-`boite/notifications.py`).
- **Offres** : plus d'alerte des nouvelles offres (D249, `offres/alertes.py`) ni de réglage « Notifier les offres à partir de » ; la campagne cherche et analyse toujours les offres, notées dans l'onglet Offres.
- **Connexion** : la cible `api.telegram.org` de la détection (D218) est remplacée par `recherche-entreprises.api.gouv.fr`, que la campagne interroge de toute façon.
- Colonnes `notifiee_le` (réponses, relances, offres) laissées en base, inutilisées : les retirer demanderait de reconstruire de grosses tables pour rien.
- Tests : ceux de Telegram, des boutons, des rappels, des heures calmes et de l'extinction sont retirés ; les autres tournent en validation `auto` ou `interface`, messages lus au journal.

### D269. Candidatures faites ailleurs : accusés, libellé « À rattacher », « J'ai postulé »

- **Constat (mesure du 10/12, lecture seule, un an de « Tous les messages »)** : reconnaître les plateformes par le domaine de l'expéditeur ne trouve presque rien (4 confirmations sur 16 mails pour les 8 plateformes citées) ; beaucoup de logiciels de recrutement écrivent depuis leur propre domaine ou celui de l'entreprise. Par l'objet, sur 13 mails « votre candidature… », un seul vrai accusé : les autres sont des refus de vraies candidatures faites ailleurs, que l'objet ne distingue pas d'un accusé.
- **Reconnaissance par l'objet, quel que soit l'expéditeur** (`boite/confirmations.py`, motifs figés et testés) : « votre candidature », « merci pour votre candidature », « candidature bien reçue », « accusé de réception… de candidature », « suite à / retour sur / à propos de votre candidature », « your application », « thank you for applying »… Écartés : réponses dans un fil (Re:, TR:, Fwd:), vérifications d'adresse ou de compte, alertes d'offres et newsletters, admissions et inscriptions scolaires (« admission », « inscription », « Parcoursup », « eCandidat », « IUT », « candidature en BUT/BTS/licence/master »), rappels de candidature à compléter. Recherche côté serveur par `SUBJECT` (termes ASCII : candidature, application, applying, applied, postul), tri fin en Python.
- **Mail proposé seulement s'il n'est pas déjà rattaché** (réponse ou envoi noté, rattachement du relevé), pas écrit par moi, pas un bounce, et **reçu après la date de départ** (`users.externes_depuis`) : la date de la migration 0030 (la fusion) pour les comptes existants, le premier relevé pour un nouveau compte ; réglable dans Candidatures, bloc « Boîte de réception ». Les anciennes réponses d'alternance ne remontent pas ; pour un ancien mail, le libellé « À rattacher ».
- **Libellé Gmail « Chasseur/À rattacher »** : tout mail qui le porte est proposé au relevé suivant, quelle que soit sa date (`SEARCH X-GM-LABELS`). Un mail que j'ai écrit (candidature envoyée hors de l'application) est proposé avec l'entreprise de son destinataire ; confirmé, il devient un envoi d'archive (`envois`, origine `archive`) : les réponses qui le citent se rattachent par Message-ID. Après traitement (confirmé ou ignoré), le libellé est retiré au relevé suivant s'il est encore là ; si le rangement Gmail est activé (D250), il l'a déjà remplacé par le libellé habituel du mail rattaché. Seule écriture ajoutée dans la boîte, par `UID STORE -X-GM-LABELS.SILENT`, \Seen relevé avant et après (D250).
- **Statut proposé : le tri existant du relevé** (`boite/tri.trier`, IA locale, phrase justifiée D231), sur le texte des seuls mails proposés (lu par `BODY.PEEK`, drapeaux relevés avant et après) : refus → « Refusée », positive → « Entretien », sinon (ou tri impossible) « Envoyée ». Les accusés et refus des logiciels de recrutement sont souvent des envois automatiques pour le code (`List-Unsubscribe`, `noreply`) : ils sont triés quand même. La phrase justificative s'affiche dans la proposition.
- **Pré-remplissage modifiable** : entreprise (objet : « chez X », « X : », « … - X », « Prénom x X : » ; nom de l'expéditeur sur une plateforme, sans les mots de service comme « Recrutement » ; sous-domaine, ex. `saint-gobain.recruitmail.com` ; partie locale de l'adresse sur un logiciel de recrutement, ex. `eiffage@myworkday.com` ; sinon le domaine de l'entreprise. Hors plateforme, le nom de l'expéditeur n'est gardé que s'il contient le nom du domaine : sinon c'est souvent une personne ; jamais rien d'une messagerie grand public), poste (objet ; une référence seule n'est pas un poste), mode (stage, alternance, sinon job). La liste des plateformes (`PLATEFORMES` : les 8 citées, les logiciels vus dans la boîte, les courants) ne sert qu'à cette extraction.
- **Rien n'est créé sans confirmation** (`propositions_externes`, migration 0030 ; une proposition par Message-ID, jamais reproposée, même ignorée). Dans « À traiter » : confirmer (nouvelle candidature, ou rattacher à une candidature existante) ou ignorer. Une candidature confirmée vit comme une candidature spontanée : entreprise (retrouvée par son nom, sinon créée) et sa ligne du mode, « envoyée » à la date du mail, **sans destinataire** (jamais de relance par mail), note « Candidature externe », plateforme et poste ; le mail y est rattaché (réponse). Suivi : une ligne d'entreprise avec son poste et sa plateforme.
- **Réponses suivantes** (`boite/rattachement.par_externe`) : un mail du même domaine qu'un mail déjà rattaché à la candidature externe s'y rattache ; sur le domaine commun d'une plateforme (`myworkday.com`, `softy.pro`…), il faut en plus le nom de l'entreprise (nom de l'expéditeur, objet ou adresse). Le relevé cherche ces domaines côté serveur, dans la même fenêtre que les autres candidatures.
- **« J'ai postulé »** : sur une offre (déjà là, D105), un champ facultatif pour le lien du site (`candidatures.lien_candidature`, montré dans le suivi à la place du lien de l'annonce) ; sur une entreprise, « J'ai postulé ailleurs » (date, lien facultatif) : envoyée sans mail ni destinataire, note « Candidature sur le site » (`/api/spontanees/postule`), statut habituel du suivi.
- **Limite** : une offre postulée (table `candidatures`) ne reçoit pas de réponse rattachée (les réponses sont liées à une entreprise et un mode) ; « rattacher à une existante » propose les candidatures d'entreprise.
- **Mesure finale (10/12, lecture seule, un an, sans date de départ, `scripts/mesurer_confirmations.py`)** : 118 mails dont l'objet contient un terme cherché ; 38 déjà notés, 4 rattachés par le relevé, 55 écartés (38 réponses dans un fil, 10 sans motif, 5 bounces, 1 admission scolaire, 1 vérification d'adresse) ; **21 proposés**, entreprise pré-remplie pour 21, poste pour 10. Statut proposé : 17 « Refusée » (tous des refus), 2 « Envoyée » (demandes d'informations : Diptick, LATMOS), 2 « Entretien » **à tort** : deux accusés (« notre équipe examine votre candidature », « nous ne manquerons pas de vous contacter si… ») classés « positive » par l'IA ; le statut se corrige avant de confirmer. Un proposé vient d'une candidature envoyée par l'application avant le relevé (réponse de mai, hors fenêtre) : la date de départ l'écarte. Drapeaux inchangés.
- Tests : `tests/test_confirmations.py` (motifs, exclusions, extraction avec les objets de la mesure, dont les trois entreprises mal extraites : nom de personne, « Recrutement Carrefour »), `tests/test_externes.py` (relevé, date de départ, libellé, confirmation, rattachement suivant, relances, « J'ai postulé », mesure en lecture seule).

### D270. Catégorie « accusé de réception » au tri des réponses

- **Constat** : l'IA classe « positive » un simple accusé de réception (« notre équipe examine actuellement votre candidature », « nous ne manquerons pas de vous contacter si… », OHana et Enedis, D269). Dans le relevé normal, cela donne le libellé Positif, le statut « Entretien » et un brouillon de réponse : faux.
- **Catégorie `accuse`** (`boite/tri.py`, `shared/schemas_ia.CATEGORIES_REPONSE`), règle puis IA :
  - **règle** (`regle_accuse`) : une phrase d'accusé **qui parle de la candidature** (« nous avons bien reçu votre candidature / votre CV », « votre candidature a bien été enregistrée », « nous accusons réception de votre candidature », « examine actuellement votre candidature », « nous ne manquerons pas de vous contacter », « thank you for applying »…), et **rien dans le mail** qui décide, demande, propose ou vienne d'un service client (`_PAS_ACCUSE` : regret, malheureusement, néanmoins, toutefois, aucun poste, ne recrutons pas, garder votre CV, bonne continuation, entretien, pourriez-vous, êtes-vous, conversation, ticket, support, rouvrir…). La phrase trouvée est la justification ; l'IA n'est pas appelée ;
  - **IA** sinon, avec la catégorie dans la consigne (un mail sans poste ou qui garde le CV est un refus ; un service client est « autre ») ; un « accuse » de l'IA **contredit par le mail** (mêmes marques) n'est pas gardé : le mail est retrié sans cette catégorie, comme avant D270.
- **Effets** : ni brouillon, ni action à faire (liens et adresses du mail ignorés), statut inchangé (la candidature reste « Envoyée ») ; adresse ni confirmée ni testée « non destinée » ; libellé Gmail `Chasseur/<Mode>/Accusé de réception` (avant Positif dans l'ordre de `libelles.categorie_reponse`) ; ne bloque pas la relance (D238) ; compté avec les réponses automatiques dans les statistiques, pas comme une réponse humaine ; filtre « Accusé de réception » dans Candidatures. Candidature faite ailleurs (D269) : « Envoyée ».
- **Mesures du 10/12 (lecture seule ; `scripts/mesurer_accuses.py` : tri actuel refait sur les 93 réponses humaines en base, texte relu dans la boîte et la Corbeille pour les 71 de l'archive, drapeaux inchangés ; `~/mesure_boite/mesure.csv`)** :
  - **« positive » en base** : une seule (Okeiro, archive), et ce n'est pas un accusé mais un refus (« pas de recrutement en cours… garder votre candidature ») : le tri actuel la classe « refus ». **Aucune réponse « positive » n'est en fait un accusé** ; rien à reclasser, pas de script d'écriture (le plan `--plan` est vide). Le CSV n'a aucune « positive » (ni proposée ni annotée) ; ses 12 lignes retrouvées en base gardent leur catégorie, La Poste Telecom reste « redirection » (annotée « autre », comme avant).
  - **Première version** (règle sans exiger la candidature, IA sans contrôle) : 13 réponses seraient devenues « accuse », toutes à tort : 7 refus (« bien reçu votre CV, néanmoins… aucun poste », « nous ne recrutons pas », « malheureusement… je ne manquerai pas de revenir vers vous ») et 6 messages de service client (« je ferme cette conversation », « bien reçu votre message »). D'où les marques de `_PAS_ACCUSE`, la règle limitée à la candidature et le second tri.
  - **Version retenue** : la règle ne classe aucune des 93 réponses ; **4 changent de catégorie** avec l'IA : Okeiro positive → refus (juste) ; My Job Glasses autre → refus (juste : « nous n'avons pas de poste à pourvoir ») ; Combo refus → autre (juste : support client, « je me permets de fermer notre conversation ») ; Corum demande_infos → accuse (accusé d'un service client, « nos équipes vous recontacteront » : ni l'ancienne ni la nouvelle catégorie n'est juste, « autre » le serait). Ces changements ne valent que pour les mails à venir : rien n'est reclassé en base.
  - **Candidatures faites ailleurs** (`scripts/mesurer_confirmations.py`, 21 propositions) : OHana et Enedis passent d'« Entretien » à **« Envoyée »** (accusé, par la règle) ; 17 « Refusée », Diptick et LATMOS « Envoyée » (demande d'informations). Une première passe avait classé Infomil (« votre candidature ne peut pas être retenue… ») en accusé : marque « pas être retenue » ajoutée, Infomil redevient « Refusée ». Phrase de la règle prise sur le paragraphe recollé (un mail HTML coupe ses lignes), pas sur un morceau de ligne.
- **Correctif (10/12, après fusion)** : un « accuse » de l'IA est aussi retrié sans cette catégorie quand le mail ne parle ni de candidature, ni de CV, ni d'« application », ni de poste (Corum : « nous accusons bonne réception de votre demande… nos équipes vous recontacteront », service client).
- Tests : `tests/test_accuse_reception.py` (règle avec les textes réels de la mesure, second tri sans la catégorie, relevé sans brouillon ni action ni statut, libellé, relances, statistiques, candidatures faites ailleurs, mesure en lecture seule).

### D271. Audit avant hébergement (lecture seule)

- Rapport : `docs/AUDIT.md` (10/12). Isolement des comptes en base, sur disque et dans les routes : solide et testé. Bloquants du conteneur : relevé et campagne planifiés pour le compte 1 seulement, unités systemd et chemins en dur, sauvegardes de relevé sans rotation, un seul processus (états des tâches en mémoire), paquets système (Pango, Cairo, poppler-utils, Carlito), adresse de l'IA. Sécurité avant d'ouvrir : Host et Origin derrière le proxy, `COOKIE_SECURE`, en-têtes de proxy, en-têtes de sécurité absents, pièce jointe vérifiée par l'extension seulement, clé de chiffrement commune, code d'invitation durable. Aucun correctif dans cette branche, hors D270 (Corum).

### D272. Conteneur : image, compose, planificateur, sauvegardes en rotation

Les 7 bloquants de l'audit (D271, `docs/AUDIT.md`), dans son ordre. Installation, mise à jour, restauration et essai : `docs/HEBERGEMENT.md`.
- **Image** (`Dockerfile`) : Python 3.13 (Debian trixie), Pango et HarfBuzz (WeasyPrint), poppler-utils (`pdftotext`), Carlito ; utilisateur `chasseur` non root (UID et GID réglables), sans aucune capacité, `no-new-privileges` ; code à root, lecture seule pour lui. Ni `.env`, ni `data/`, ni `venv/`, ni tests dans l'image (`.dockerignore`). Cache de fontconfig construit dans l'image (sans lui, une erreur par police à chaque PDF).
- **Compose** (`compose.yaml`) : `app`, `planificateur`, `ollama`, même image pour les deux premiers. Fichier d'environnement passé au démarrage (`CHASSEUR_ENV`, défaut `.env`) ; chemins et adresse de l'IA imposés (`/donnees`, `/sauvegardes`, `http://ollama:11434`), `CHASSEUR_DEV` coupé. Port publié sur **127.0.0.1** seulement. Ollama sans port publié, un modèle chargé et une requête à la fois, mêmes réglages que le portable (flash attention, cache q8_0). `compose.portable.yaml` : essai sur le portable (modèles de l'hôte en lecture seule, boîte lue seulement, aucune campagne).
- **Démarrage** (`scripts/demarrer.py app|planificateur`) : umask 077 ; `DATA_DIR` et dossier des sauvegardes en 700, refus clair s'ils ne sont pas à l'utilisateur du conteneur ; rôle app seulement : si la base n'est pas à la dernière migration, **sauvegarde protégée** puis `alembic upgrade head`, puis uvicorn **un seul processus, sans rechargement**. Le planificateur ne migre jamais et ne lance rien tant que la base n'est pas à jour.
- **Planificateur** (`shared/planificateur.py`, `scripts/planificateur.py`, à la place des minuteurs systemd) : relevé à chaque heure pleine, 24 h sur 24, de chaque compte qui a un compte d'envoi, **l'un après l'autre**, chacun dans un processus à part (`scripts/boite.py --utilisateur N --appliquer`, priorité basse, 30 min au plus, comme l'ancienne unité) : une erreur, un délai dépassé ou un code 3 (verrou occupé) n'arrête pas les comptes suivants. Campagne **désactivée par défaut** ; `PLANIFICATEUR_CAMPAGNE=HH:MM` la lance du lundi au vendredi, compte par compte (`PLANIFICATEUR_CAMPAGNE_MODES`, `PLANIFICATEUR_CAMPAGNE_CIBLE`), avant le relevé de la même heure. Un traitement à la fois ; une heure manquée n'est pas rattrapée. SIGTERM transmis au traitement en cours (deux minutes de grâce pour une campagne).
- **Sauvegardes** (`shared/sauvegardes.py`, `SAUVEGARDES_DIR`, défaut `DATA_DIR/sauvegardes`) : volume à part de celui des données ; fichiers en 600, jamais écrasés (même seconde : suffixe) ; après chaque sauvegarde du dossier par défaut, **rotation : 14 dernières gardées**, celles d'avant migration ou restauration jamais supprimées ni comptées. Une copie faite dans un autre dossier n'est jamais touchée. `scripts/restaurer_base.py` : lecture seule par défaut (intégrité, migration), refus si un verrou est tenu, sauvegarde protégée de la base remplacée.
- **Import du CV** (D255) : un nom d'hôte sans point (le service `ollama` de compose) compte comme une IA locale ; sans cela, l'import était refusé dans le conteneur (« serveur d'IA distant »), trouvé pendant l'essai.
- **Essai sur le portable (14/12)**, base neuve et secrets neufs : image de 508 Mo ; app « healthy », base créée et migrée (0030), volumes `chasseur` 700, base et PDF en 600 ; inscription, connexion, POST de même origine acceptés, autre origine refusée (403) ; import d'un CV fictif par l'IA du conteneur en 43 s (ministral-3:8b sur processeur, chargement compris) ; lettre PDF par la route, Carlito embarquée ; un tour du planificateur sur deux comptes fictifs : deux échecs notés, l'un après l'autre, sans arrêt. Restent à essayer avec la vraie base et le vrai `.env` : relevé réussi, recherche courte, puis le tout par `tailscale serve`.
- Tests : `tests/test_conteneur.py` (rotation et protection, droits, migration avec sauvegarde, commande uvicorn, horaires du planificateur et heure d'été, comptes l'un après l'autre, erreurs, heures manquées, arrêt, restauration, fichiers Docker), `tests/test_import_cv.py` (nom sans point).
- **Essai avec la vraie base (14/12, retour de l'utilisatrice)** : connexion, « Actualiser la boîte », recherche courte, lettre PDF, import du CV ; relevé de 2 comptes par le planificateur à 16:00 sans erreur. Corrigé ensuite :
  - **restauration** : la copie par l'API de sauvegarde d'une base en WAL garde le mode WAL ; montée en `:ro`, SQLite ne pouvait pas créer son `-shm` (« unable to open database file ») et l'application est partie sur une base vide. `restaurer_base.py` ouvre désormais la sauvegarde en **lecture seule immuable** (`mode=ro&immutable=1`), refuse si un `-wal` non vide est à côté (il serait ignoré), dit le nombre de comptes, met la base en 600 ; la copie documentée passe en `journal_mode=DELETE` ;
  - **base vide signalée** : au démarrage, le journal de `app` donne le nombre de comptes, et un avertissement bien visible si la base n'en a aucun ; les séquences documentées restaurent **avant** le premier démarrage de `app` et ne le lancent que si la restauration a réussi (`if … then … else …`) ;
  - **SELinux** (Fedora, Enforcing) : `:z` sur les dossiers de l'hôte montés par `-v` (transfert, copie des sauvegardes), jamais sur un dossier système (`label=disable` pour les modèles de l'hôte) ;
  - **heure de Paris** : `TZ=Europe/Paris` pour `app` et `planificateur` (tzdata dans l'image), règle POSIX équivalente pour `ollama` (image sans tzdata) ; les sauvegardes étaient nommées en UTC ;
  - `CLAUDE.md` à la racine : projet, règles de travail, commandes de fusion, pièges connus.

### D273. Sécurité avant d'ouvrir : cookie, proxy, en-têtes, PDF, invitations, mots de passe

Les points S de l'audit (D271) qui se corrigent dans le code, plus deux demandes de l'utilisatrice.
- **Cookie de session** : `COOKIE_SECURE` mis à `true` par `compose.yaml` (accès en HTTPS par `tailscale serve`), `false` dans l'essai du portable (http://127.0.0.1:5012) ; avertissement au démarrage de `app` s'il est faux.
- **Proxy de confiance** (`PROXY_DE_CONFIANCE`) : `X-Forwarded-For` et `X-Forwarded-Proto` crus de ce seul proxy, jamais sinon (`--no-proxy-headers` ; uvicorn croyait 127.0.0.1 par défaut). Dans compose, réseau à adresses fixes (`172.31.250.0/24`, réglable) et proxy de confiance = sa passerelle : mesuré dans une pile d'essai, un appel venu de l'hôte (donc de `tailscale serve`) arrive par la passerelle et son `X-Forwarded-For` est cru, celui d'un autre conteneur est ignoré. Le compteur d'échecs de connexion redevient par appareil.
- **En-têtes de sécurité** (`auth/entetes.py`, middleware le plus extérieur, refus d'origine compris) : CSP `default-src 'self'`, scripts du site plus les trois scripts en ligne par un **nonce** tiré à chaque requête, `'unsafe-inline'` pour les styles seulement (attributs `style=` des gabarits et du JS), Google Fonts permis, `object-src 'none'`, `base-uri 'none'`, `form-action 'self'`, `frame-ancestors 'none'` ; `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: same-origin` (le Referer reste envoyé au Chasseur pour le contrôle d'origine). `/docs` : politique à part (CDN de Swagger). Vérifié dans Chrome sans interface : aucune violation sur les pages du mode, Paramètres, connexion, inscription, avertissement (contrôle validé sur une page piège) ; l'aperçu de la lettre (srcdoc) n'a pas été ouvert dans ce contrôle.
- **PDF téléversés** (`shared/fichiers_pdf.py`) : le fichier doit commencer par `%PDF-`, finir par `%%EOF` (2048 derniers octets) et être lu par `pdfinfo` ; sinon refus (« pas un PDF lisible »). Les pièces jointes déjà enregistrées ne sont pas revérifiées.
- **Invitations à usage unique** (`auth/invitations.py`, migration 0031) : table `invitations` (empreinte SHA-256 du code seulement, créatrice, expiration à sept jours, utilisation), `users.administrateur` posé sur le premier compte. Paramètres, carte « Invitations » pour l'administratrice seule : créer (code affiché une fois), lister (état, compte créé), retirer un code pas encore utilisé. Le code est consommé dans la même transaction que la création du compte : un code refusé ne crée rien, deux inscriptions avec le même code, une seule passe. `CODE_INVITATION` ne sert plus que pour le premier compte d'une base vide.
- **Avertissement à l'inscription** : `/register` montre d'abord une page (données sur la machine de l'administratrice, mot de passe de la boîte chiffré avec une clé qu'elle détient, donc mot de passe d'application seulement, mot de passe du Chasseur haché, accès par Tailscale) ; le formulaire exige une case « j'ai lu », contrôlée par le serveur.
- **Mots de passe** : 12 caractères au moins à l'inscription et à tout changement (les mots de passe actuels restent valables) ; refus des mots de passe courants : liste figée dans le dépôt (`auth/mots_de_passe_courants.txt`, SecLists 10 000 sous licence MIT, plus des mots de passe français), sans appel réseau, comparée telle quelle et sans les chiffres et signes du début et de la fin ; refus aussi des mots de passe faits de chiffres seulement ou de moins de cinq caractères différents.
- **`scripts/changer_mot_de_passe.py`** : mot de passe saisi deux fois par getpass (jamais en argument), mêmes règles et même hachage, base sauvegardée dans `~/sauvegardes_chasseur` avant d'écrire (ou `--dossier-sauvegarde` dans le conteneur), refus d'une base absente (jamais de base vide créée), sessions fermées. Le compteur d'échecs est dans la mémoire de l'application : la relancer le remet à zéro.
- `HEBERGEMENT.md` : rappel bien visible de finir l'essai du portable par `dc down -v` (une pile laissée redémarre avec le PC et double les relevés), mot de passe oublié dans le conteneur, invitations. Inscription : les champs Prénom et Nom ne dépassent plus du formulaire.
- Tests : `tests/test_securite.py`, `tests/test_changer_mot_de_passe.py`, contrôles des faux PDF dans `tests/test_durcissement.py` ; les tests téléversent un vrai petit PDF (`pdf_reel`) et chaque inscription de test prend un code neuf.

### D274. Automatisation : envoi programmé, planificateur unique, notifications push

Demande de l'utilisatrice : la recherche et l'envoi se font seuls, réglés dans l'application, avec des notifications sur le téléphone (pas de mail). Mesures d'abord, en lecture seule sur la vraie base (empreinte identique avant et après) : campagnes de 7 à 1176 min (médiane 233), 10 à 30 entreprises prêtes en stage ; réponses qui demandent une action : 47 en 17 jours, au plus 4 dans une heure et 7 dans un jour ; notes des offres : 1, 3, 5, 9 seulement (une seule à 9, 53 à 5).
- **Notifications push** (`shared/push.py`, `shared/notifications.py`, `routes/notifications.py`) : Web Push écrit avec `cryptography` et `requests` (aucune dépendance ajoutée) : chiffrement aes128gcm de la RFC 8291, **identique à l'exemple de la RFC** ; jeton VAPID ES256 de la RFC 8292 (`VAPID_CLE_PRIVEE`, `VAPID_CLE_PUBLIQUE` données par `scripts/generer_cles_vapid.py`, contact `VAPID_SUJET` ou `APP_URL`). Seuls les services de push connus sont joints (Apple, Google, Mozilla, Windows ; HTTPS, port 443). Abonnements par compte et par appareil (migration 0032, `abonnements_push`), supprimés sur 404 ou 410 ; le même navigateur qui change de compte passe au nouveau. Un interrupteur par type (`users.notifications_coupees`) : liste prête, rappel, envoi terminé, réponse qui demande une action, offre au-dessus du seuil ; l'essai passe toujours. Texte neutre (« 12 entreprises prêtes en stage, à valider avant 20:00. »), jamais le contenu d'un mail ni le nom d'une entreprise ; un toucher ouvre la bonne page (même origine seulement). Canal interchangeable (`CANAUX`), seul le push est écrit.
- **Application installable** (`routes/pwa.py`, `static/pwa/`) : manifeste et service worker servis à la racine (portée « / »), icônes dont `apple-touch-icon` ; le service worker ne gère que les notifications (aucun `fetch`, aucun cache des données) ; compatible avec la CSP de D273 (vérifié dans Chrome sans interface). **Essai réel sur iPhone réussi (17/12)** : abonnement, notification d'essai écran verrouillé, toucher qui ouvre le Chasseur.
- **Envoi programmé** (`shared/programmation.py`, `profils.programmation`, `journees_envoi`) : dans Paramètres, pour chaque mode : activé (non par défaut), mails par jour (30), plage (8:00 à 20:00) et jours d'envoi (lundi au vendredi), « Me prévenir avant l'envoi » (coché), offres à signaler (très bonnes, 9, par défaut ; correctes ou mieux, 5). La recherche (offres, puis entreprises et adresses : la campagne existante en préparation seule) commence à minuit la nuit qui précède un jour d'envoi et s'arrête à l'objectif ou au début de la plage ; plusieurs comptes se partagent la nuit. Coché : notification quand la liste est prête, rappel à mi-plage, **rien ne part sans validation** (« Valider la liste du jour » dans Spontanées, la sélection cochée sinon les premières jusqu'à l'objectif ; « Ne rien envoyer aujourd'hui »). Décoché : l'envoi démarre seul au début de la plage, notification à la fin. Les mails partent **un par un**, l'intervalle calculé sur ce qui reste de la plage, avec un peu d'aléatoire, **jamais en dehors** ; connexion coupée : nouvel essai à la minute suivante ; compte injoignable : 30 min ; compte à vérifier : arrêt du jour et notification ; plafond du jour respecté. Ce qui n'est pas parti reste prêt pour le jour d'envoi suivant. Désactiver arrête aussi l'envoi du jour. Accueil : une ligne par mode activé (« Prochaine recherche : cette nuit à minuit ; 12 mails prêts. »). « Envoyer la sélection » reste un envoi immédiat (D266).
- **Planificateur unique** (`shared/planificateur.py`) : un tour par minute. Traitements de l'IA (relevé horaire de chaque compte, recherche de la nuit) **un seul à la fois**, en file, la recherche devant les relevés, un relevé en file jamais doublé ; l'envoi programmé avance à chaque tour (pas d'IA), sauf pour un compte dont la recherche tourne. Après chaque traitement : notifications tirées de la base (`shared/evenements.py`) : réponses récentes qui demandent une action, regroupées, **une notification par heure au plus** ; offres récentes au-dessus du seuil du mode, regroupées par mode ; chacune une seule fois (`notifiee_le`), rien d'ancien au premier lancement. `PLANIFICATEUR_CAMPAGNE*` refusées (code 1, message clair) ; `PROGRAMMATION_ACTIVE=non` pour l'essai du conteneur sur le portable.
- **Portable** : `deploy/systemd/chasseur-planificateur.service` (MemoryMax=2G, Nice=10, arrêt propre en deux minutes) remplace `chasseur-boite.timer` et `chasseur-campagne.timer`, retirés du dépôt. Campagne : `--preparation`, `--cibles`, `--fin-recherche`. Remise à zéro : les journées d'envoi sont effacées avec les entreprises ; réglages et appareils gardés.
- Tests : `tests/test_notifications.py`, `tests/test_programmation.py` (déroulé d'une journée minute par minute, étalement, validation, coupures, erreurs, routes, accueil, notifications de la base), `tests/test_conteneur.py` (planificateur).

### D275. Application en service utilisateur sur le portable

L'application n'est plus lancée à la main : `deploy/systemd/chasseur-app.service`, comme `chasseur-planificateur.service` (linger activé par l'utilisatrice : les deux démarrent avec le PC). uvicorn sur `127.0.0.1:5002`, un seul processus, sans rechargement, `Restart=on-failure`, `WantedBy=default.target`. En-têtes `X-Forwarded-*` crus de 127.0.0.1 seulement (`tailscale serve`, sur la même machine), ce que faisait déjà uvicorn par défaut, maintenant écrit. **Mémoire mesurée** sur une base d'essai : 126 Mo au démarrage, 152 Mo après les pages des trois modes, pic de 197 Mo avec six lettres en PDF (l'IA tourne dans Ollama, à part) ; `MemoryMax=1G`. L'ancien `deploy/systemd/chasseur.service` (jamais installé) est retiré. Bloc de fusion : arrêt des deux services avant `git merge`, relance à la fin. Tests : `tests/test_deploiement.py`.

### D276. Scraper : plafond de temps, sans les unités sans salarié, moins de faux négatifs

Analyse du 18 décembre 2026 sur une copie de la base (lecture seule) et les journaux des campagnes 1 à 15 : en stage, 45 % des entreprises examinées finissent en « site non vérifié », et ces échecs prennent 75 % du temps de recherche (142 s chacun en médiane, contre 25 s pour un site vérifié).

- **Plafond de temps par entreprise** : 90 s, contrôlé avant chaque site essayé et chaque requête de recherche web (`PLAFOND_S`, `site_officiel.TempsDepasse`). Une entreprise coupée **n'est pas un échec** : notée `coupee`, hors de la file du premier passage, elle repasse **une seule fois**, avec 180 s (`PLAFOND_REPRISE_S`), en fin de recherche d'un mode, quand Sirene et LBA n'apportent plus d'entreprise et s'il reste du temps (`recherche_emails.main(reprise=True)`, appelé par la campagne). Coupée à la reprise : site non vérifié (`temps_depasse`), traitée. Une coupure réseau prime sur le plafond (entreprise remise en l'état, D218). Mesure sur les journaux : 34 sites vérifiés sur 356 en stage dépassaient 90 s (28 sous 180 s, rattrapables à la reprise), 5,2 h gagnées sur 16,0 h ; 29,8 sites vérifiés par heure au lieu de 22,3.
- **Unités sans salarié retirées en stage et en job** : tranche NN ou 00 **de l'unité légale**, jamais celle de l'établissement, enregistrée à part (`extra.tranche_ul`, code INSEE brut, "" si inconnu) ; un effectif inconnu n'est pas un 0. Retirées de la requête Sirene, à la réception, et de la file du scraper pour les entreprises déjà en base (`entreprises_db.a_scraper(mode=...)`). Une entreprise enregistrée avant D276 n'a pas `tranche_ul` : sa taille affichée « 0 » vient de la tranche de l'unité légale, que toutes les unités ont (19 717 sur 19 717 à la mesure de D55). Les adresses déjà trouvées restent utilisables. **Pourquoi le filtre « sans salarié » les laissait passer** : (1) le stage n'avait pas `sans_salarie_exclu` (le job seulement, D259) ; (2) la taille « sans salarié » du profil (D55) ne couvre que la tranche NN, la tranche 00 (0 salarié au 31 décembre, employeuse dans l'année) est rangée dans « moins de 10 » : sans taille cochée, elle était demandée ; (3) le filtre ne jouait qu'à la sélection, jamais sur les 5 000 entreprises déjà en base ; (4) en job, il jugeait sur la taille affichée, qui reprend la tranche de l'établissement quand l'unité légale n'en a pas. Mesure : 93 entreprises à 0 salarié dans les journaux du stage, 3,2 h de recherche, 21 sites vérifiés, 4 entreprises avec une adresse validée (EUROPE NET, déjà contactée, UNOPARFI, UNOFI ASSURANCES, CAPGEMINI), contre 22 % en moyenne ; avec le plafond, 34,8 sites vérifiés par heure.
- **Adresse au même nom que le site vérifié, autre extension** (advens.com et jobs@advens.fr, setec.fr et serige@setec.com) : lue sur le site vérifié, elle n'est plus écartée comme « autre domaine » ; gardée seulement si son domaine reçoit du courrier (contrôle DNS de D252) : extension .fr, .com ou .eu, règles du domaine du site (contact : validée ; prénom.nom : à la main) ; autre extension (wifirst.es) ou DNS sans réponse : à valider ; domaine sans courrier : écartée (`validation_emails.meme_nom`, `trancher_meme_nom`).
- **Port dans l'adresse du site** ignoré (`suravenir.fr:443` faisait écarter toutes les adresses du site comme « autre domaine »), y compris pour les sites enregistrés avec leur port.
- **Extraction** : encodage en tête retiré (`mailto:%20contact@...`) ; extension collée en minuscules (`contact@equasens.comt`) et adresses en ROT13 (`erpehgrzrag@trfgsbez.pbz`) lues seulement si le résultat est sur le domaine du site vérifié.
- **Domaine au nom suivi d'un suffixe** (stimesas.com, delsa-group.com, akema-it.com : `site_officiel.SUFFIXES_DOMAINE`) admis par la règle D173, qui exige toujours l'adresse Sirene sur le site.
- Gains recalculés sur les journaux : 18 entreprises « aucun email » sur 123 gagnent une adresse si le DNS répond (9 validées par les règles, 9 à valider) ; extraction : 4 entreprises (GESTFORM, UBISOFT EMEA, SYNCHRONE, DANS LA RUCHE) ; suffixes : 15 sites non vérifiés deviennent vérifiables (adresse Sirene à trouver sur le site).
- En attente : les mots des mentions légales (`legal`, `imprint`, `cgu`...), qui demandent un essai sur de vrais sites.
- Tests : `tests/test_scraper_d276.py` ; `tests/test_sources_job.py` mis à jour (le stage a maintenant ses réglages Sirene).

### D277. Nuit : verrou IA commun, fin de recherche à 7 h, ordre des modes, relevé, budget des offres

Décisions du 18 décembre 2026 après l'essai réel de l'envoi programmé, appliquées étape par étape dans la branche `nuit`.

- **Verrou IA commun** (`shared/ia.py`) : un seul appel à l'IA à la fois sur la machine. Au verrou du processus s'ajoute le verrou « ia » entre processus (flock dans `VERROUS_DIR`, comme D213), pris pour chaque appel et rendu après, commun à l'application, au planificateur, à la campagne et au relevé de la boîte. Le système le rend si son processus plante : jamais de verrou fantôme. Les deux verrous sont attendus sous une seule échéance : **20 min** pour un traitement de fond (campagne, relevé, pipelines lancés par l'interface, `en_fond`), **5 s** pour une page de l'interface (réglé par l'application au démarrage) ; au-delà, `IAOccupee` : réponse 503 tout de suite avec un message clair (« L'IA est occupée par un autre traitement... réessaie dans quelques minutes »), rien n'est enregistré, jamais de page bloquée ; un élément d'un traitement de fond est sauté et reviendra, comme après une erreur passagère. Tests : `tests/test_verrou_ia.py` (autre processus, processus tué, attente puis tour, page de l'interface, fil du même processus).
- **Fin de la recherche à 7 h au plus tard** (`programmation.fin_recherche`) : juste avant la plage (2 min de marge, comme avant), et 7:00 au plus tard même si la plage commence à 8:00 ou plus tard. La liste est alors proposée en l'état (« prête » avec ce qui a été trouvé, « vide » sinon), comme à l'objectif atteint ; la validation a ainsi au moins une heure avant le premier envoi.
- **Budget des offres par mode** (`Campagne.budget_offres`, `offres_duree_min` de `shared/modes.py`) : recherche puis analyse des offres d'un mode dans son propre budget, **10 min en stage, 20 min en job**, l'alternance (archivée) garde le réglage ; `CAMPAGNE_OFFRES_DUREE_MAX` (30 par défaut) reste un maximum pour tous, `0` coupe toujours l'étape. Avant, un seul budget de 30 min pour tous les modes : le premier pouvait tout prendre. Le reste de l'analyse d'un mode passe à la campagne suivante.
- **Rythme du relevé de la boîte** (`planificateur.prochain_releve`) : tous les quarts d'heure de 7:00 à 22:00 (heure de Paris), toutes les heures pleines sinon. Pendant sa recherche de la nuit, un compte n'a aucun relevé lancé par le planificateur (le relevé refusait déjà, code 3, mais restait en file) : la campagne de nuit en fait un seul, entre deux lots, à 6:30 ou juste après (`HEURE_RELEVE_NUIT`, `Campagne._releve_entre_lots`), en plus de celui du lancement ; une réponse reçue la nuit est vue avant le premier envoi.
- **Ordre des modes la nuit et partage du temps** (`Campagne._ordonner_modes`, `_echeance`, `_retour_au_premier_mode`) : le mode au meilleur rendement d'abord (adresses prêtes trouvées par heure de recherche) ; chaque mode reçoit une part du temps restant proportionnelle à son besoin, objectif manquant divisé par son rendement, parmi ceux du mode et des suivants (avant : un tiers du temps gardé par mode suivant, quel qu'il soit). Rendement mesuré sur les 5 dernières campagnes finies (`campagnes_db.rendements`, bilans « emails_trouves » et « duree_min ») ; sous 180 min de mesure pour un mode, la mesure est mêlée aux valeurs par défaut en proportion du temps mesuré : stage 4, job 13, alternance 4 adresses par heure, mesurées la nuit du 10 décembre 2026 (stage 17 en 251 min, job 7 en 31 min) ; jamais moins de 0,5. S'il reste plus de 5 min et qu'un mode a manqué son objectif faute de temps, un seul nouveau passage, dans l'ordre, jusqu'à la fin de la recherche ; les chiffres du bilan sont cumulés. Aucun réglage dans Paramètres.
- **Reprise des entreprises coupées dans le temps qui reste de la nuit** (`Campagne._reprise_de_fin_de_nuit`) : la reprise de D276 n'avait lieu que file vide, ce qui n'arrive presque jamais la nuit. Après les modes (et le retour au premier mode), s'il reste plus de 5 min avant la fin de la recherche, les entreprises coupées (plafond 90 s) repassent une fois avec le plafond de 180 s, mode le plus rapide d'abord, objectif atteint ou non : une adresse de plus reste prête, en tête, pour le jour d'envoi suivant. Préparation seule ; le bilan du mode note `reprises`.

### D278. Envoi programmé : ce que l'essai du 18 décembre a montré, rythme commun, heures calmes, écran et notifications

Essai réel du 18 décembre 2026 (mode essai, stage et job) relu en lecture seule dans la base et le journal du planificateur. Constats : le stage, validé à 2 h 51, a envoyé 17 mails de 8 h 06 à 15 h 56 ; le job, validé à 15 h 39 seulement, 3 mails (15 h 42, 15 h 49, 15 h 57) ; à 16 h 02 l'écran du portable a été rabattu et le PC s'est mis en veille jusqu'à 20 h 24 : plus rien n'est parti, la plage était finie au réveil. Deux coupures du partage de connexion : 10 h 46 (MANERGY) et 13 h 03 (BOLLINGER), toutes deux pendant l'étape « envoi » ; reprise au retour de la connexion (15 h 01), sans rafale, mais l'écart entre deux mails de modes différents est tombé à 4 s (15 h 42 min 00 s job, 15 h 42 min 04 s stage). Le compteur du jour (20) et les 20 mails reçus montrent qu'aucun des deux n'était parti, mais le code les aurait renvoyés même s'ils étaient partis. Les mails d'essai n'ont été vus ni par le relevé, ni par le tri de l'IA, ni par les libellés : le relevé écarte tous les mails de l'adresse du compte (ses propres envois dans « Tous les messages »), et rien n'est noté en base pour un mail d'essai.

- **Coupure pendant l'étape « envoi » : jamais renvoyé** (`envoi.main`) : le mail a pu partir ; il est noté incertain (D265) quel que soit le lancement. Avant, l'envoi programmé (sans `reprise`) levait EnvoiInterrompu, le compteur du jour était rendu et le même mail repartait 30 min plus tard.
- **Marqueur des mails d'essai** : en-tête `X-Chasseur-Essai: 1` posé par l'envoi en mode essai, lu avec les autres en-têtes par le relevé des réponses et par les mails « À rattacher » (`boite.mail.est_essai`) : un mail d'essai n'est jamais une réponse, jamais trié par l'IA, jamais proposé ni libellé, même s'il cite une candidature. Rien n'est écarté d'après l'adresse pour cela ; la règle existante qui écarte ses propres envois des réponses reste, pour sa raison à elle. Pas de critère `NOT HEADER` côté serveur : son comportement avec un en-tête inconnu chez Gmail n'est pas vérifié, et une erreur viderait le relevé sans bruit.
- **Rythme commun aux modes** (`Programmation._envoyer_compte`, `ecart_commun`, `_priorite`) : les mails partent par compte, un au plus par tour. L'heure du prochain est la même pour toutes les journées validées du compte : écart = 1 / somme des cadences des modes (mails qui restent / temps qui reste de sa plage), un peu d'aléatoire (0,7 à 1), jamais moins de `ECART_MIN` (3 min) entre deux mails du compte, tous modes. Le mode envoyé est celui qui a le plus attendu au regard de sa cadence : les modes alternent, chacun en proportion. Une liste validée en cours de journée (le job à 15 h 39) prend place dans ce rythme, depuis le dernier mail du compte. Avant : une cadence par mode, sans lien entre eux (4 s entre deux mails le 18/12).
- **Reprise sans rafale** : connexion coupée, interface occupée ou PC en veille, rien ne part ; au retour, un mail si son heure est passée, puis l'écart recalculé sur ce qui reste de chaque plage, jamais de rattrapage. Compte injoignable : 30 min. Le plafond du jour est celui du compte : atteint, il termine toutes les journées validées du compte. Chaque mail de la liste garde son issue (`envoye`, `incertain`, `echec`, `ecarte`) et son heure. Le planificateur note au journal un trou de plus de 5 min entre deux tours (« aucun tour de 16:02 à 20:24, PC en veille ou arrêté »). Test : la journée du 18 décembre rejouée (`test_journee_du_18_decembre_rejouee`).
- **Mails validés gardés d'un jour d'envoi au suivant** (`programmation.reportes`, `_preparer`) : à la fin d'une plage, les mails validés pas partis restent validés ; à la recherche du jour d'envoi suivant du mode, ils forment la tête de la liste, journée « validée » d'emblée, sans nouvelle validation, s'ils sont encore prêts avec la même adresse. Seules les nouvelles entreprises, jusqu'à l'objectif, attendent la validation (`a_valider`) ; la notification le dit (« 18 mails déjà validés partiront à partir de 8:00 ; 12 entreprises prêtes en stage, à valider avant 20:00. »). Sans « Me prévenir », elles suivent les reportées au début de la plage. Reportées depuis une journée « terminée » seulement (pas « annulée » ni « expirée »).
- **Validation d'essai jamais valable pour un envoi réel** : chaque mail validé note le mode du compte à sa validation (`essai`). Validé en essai, il ne part jamais en réel (`valide_pour`) : au passage en réel, juste avant son envoi il redevient « à valider » (notification « Liste à valider de nouveau » si plus rien de validé ne reste), et il n'est pas reporté sur un jour réel. Une liste d'avant D278 ne dit pas son mode : comptée comme validée en essai (c'était le cas de toutes, le 18 décembre).
- **Contrôle juste avant chaque mail** (`Programmation._controle`) : le mail doit encore figurer dans les prêtes du mode (`envoi.pretes` : pas contactée entre-temps, adresse ni invalidée ni déjà visée) avec l'adresse validée ; sinon il est écarté (`issue` « ecarte », raison notée au journal et dans la liste), jamais envoyé, et ne prend pas la place d'un mail dans le rythme. La vérification DNS de l'envoi (D252) suit.
- **Heures calmes** (`programmation.calme`, `HEURES_CALMES`) : de 22:00 à 7:00, tous les jours, week-end compris, sans lien avec la plage d'envoi, aucune notification automatique. Rien n'est marqué signalé pendant ce temps : les réponses et les offres restent « non signalées » en base, la liste prête la nuit attend. Au premier tour du planificateur à 7:00 ou après, une fois par jour, **une seule notification regroupée** par compte (`evenements.matin`) : listes du jour à valider (`Programmation.lignes_du_matin`), réponses qui demandent une action, offres au-dessus du seuil ; titre « Liste à valider » si elle ne contient que des listes, « Pendant la nuit » sinon ; un type coupé dans Paramètres n'y figure pas. Le rappel de mi-plage et la fin d'envoi tombés aux heures calmes ne sont pas rattrapés. La notification d'essai de Paramètres part toujours tout de suite (elle ne passe pas par le planificateur). Aucune table nouvelle : l'attente est l'état « non signalé » déjà en base.
- **Écran d'envoi, cinq états** (`programmation.texte_envoi`, `resume`) : « 30 mails validés. Premier envoi à partir de 8 h (vers 8 h 12 une fois l'heure fixée), dernier vers 20 h. » (validé en attente ; le défaut du 18/12, « envoi en cours 0/30 jusqu'à 20 h » à 2 h 51, venait de là) ; « 12 mails envoyés sur 30. Prochain vers 13 h 10. » (en cours, l'heure enregistrée par le planificateur) ; « Envoi en pause : pas de connexion. Il reprendra tout seul. 12 mails envoyés sur 30. » (le planificateur note la pause dans la journée quand il ne peut pas envoyer, `PAUSE_CONNEXION`, et l'efface au mail suivant : l'interface ne teste pas le réseau elle-même) ; « 12 mails envoyés sur 30. Les 18 autres partiront lundi à partir de 8 h. » (plage finie : prochain jour d'envoi du mode et début de sa plage, seulement les mails que `reportes` reprendra ; ceux validés en essai, compte passé en réel, sont annoncés « à valider de nouveau ») ; « 30 mails envoyés. » (terminé). Les mails peut-être partis pendant une coupure sont signalés à part. Le mode essai est dit en tête (« Mode essai : les mails partent vers ton adresse. ») et dans la confirmation de validation. Heures écrites « 8 h », « 13 h 10 » ; 0 au singulier.
- **Notifications : titres utiles, une seule fin de journée, l'essai dit** : titres « Liste à valider », « Liste en attente » (rappel), « Liste à valider de nouveau », « Envoi programmé arrêté », « Réponse(s) à traiter », « Nouvelle(s) offre(s) », « Pendant la nuit » (regroupée), « Envoi du jour terminé », suivis de « (essai) » quand le compte est en mode essai, à la place de « Chasseur ». La fin d'envoi n'est plus notifiée par mode : quand plus aucune journée validée du compte n'envoie, une seule notification (`fin_de_journee`, `bilan_du_jour`), par exemple « Envoi du jour terminé (essai) » : « Stage : 17 sur 30. Job : 3 sur 30. Le reste partira lundi. » La dernière phrase vient du même calcul que l'écran : seulement s'il reste des mails que `reportes` reprendra, au prochain jour d'envoi de chaque mode (une phrase par mode si les jours diffèrent ; « à valider de nouveau » pour un reste validé en essai, compte passé en réel). Fin tombée aux heures calmes : dans la notification du matin, « Hier : … ». Un arrêt sur le compte d'envoi reste notifié tout de suite, par mode.

## D279 : mails « a pu partir », retrouvés dans « Envoyés » ou remis dans la file

Contexte : depuis D278, un mail coupé pendant sa remise au serveur n'est plus jamais renvoyé tout seul (doublon évité). Mais les deux coupures du 18 décembre 2026 (MANERGY, BOLLINGER) n'avaient rien fait partir : avec un partage de connexion instable, ces mails resteraient bloqués.

- **Vérifié d'abord, en lecture seule** : Gmail garde le Message-ID que nous fixons. Les 31 envois réels notés en base sont retrouvés dans « Envoyés » par leur Message-ID, et les 20 mails d'essai du 18 décembre y portent le nôtre (`make_msgid`), le même que dans la boîte de réception.
- **Message-ID noté avant l'envoi** : `envoyer_mail` le fixe en construisant le message et le joint à l'erreur SMTP. Envoi réel : ligne `envois` d'origine « incertain » (nouvelle valeur d'une colonne existante, **pas de migration**), déduplication notée, plafond gardé ; l'entreprise n'est pas marquée envoyée, mais `entreprises_incertaines` la tient hors de la file (`main`, `pretes`, `compter_a_envoyer`) tant que ce n'est pas tranché. Envoi programmé : aussi `message_id` dans l'élément de la liste du jour. Essai programmé : seulement là, rien en base.
- **Contrôle** (`shared/incertains.py`, à chaque tour du planificateur, seulement s'il y a des mails à voir) : 5 min après le retour de la connexion (ou la tentative), recherche `HEADER Message-ID` dans « Envoyés », EXAMINE et SEARCH seulement. Trouvé : noté envoyé comme un envoi réussi (`noter_envoye`, à l'heure de la tentative ; adresse donnée et secours compris). Absent à 2 contrôles espacés de 15 min : remis dans la file (ligne supprimée, adresses retirées de la déduplication, plafond rendu ; dans sa journée il redevient un mail validé qui reste, une journée du jour déjà terminée reprend, un jour passé le reporte comme les autres). Contrôle impossible : rien ne change, nouvel essai 15 min plus tard. Les contrôles faits sont en mémoire du planificateur : un redémarrage les recommence (au pire un contrôle de plus, jamais un renvoi de trop).
- **Interface** (Spontanées, étape « Envoyer ») : liste « Mails qui ont pu partir pendant une coupure », avec « Il est parti » et « Renvoyer » (confirmation : vérifier d'abord dans les messages envoyés). Routes `/api/incertains`, `/api/incertains/parti`, `/api/incertains/renvoyer`.
- Sans Message-ID (impossible avec `envoyer_mail`, gardé par prudence) : marquée comme avant, note « envoi incertain », à vérifier à la main.

## D280 : l'application dit quoi faire, Kenza agit dans Gmail, l'application constate

Organisation retenue après l'état des lieux du 18 décembre 2026 (version allégée de la proposition B) : l'application dit quoi faire ; Kenza agit dans Gmail (répondre, écrire, archiver) ; l'application constate à chaque relevé. **Kenza ne confirme rien dans l'application.**

Constats qui l'ont décidée (lecture seule, 18 décembre 2026) :
- **3 « répondues » pour 10 mails de Kenza dans les fils** : sur les 10, 3 seulement sont des réponses (avec In-Reply-To), toutes trois faites avant le premier relevé qui a noté le mail reçu, et toutes trois vues. Les 7 autres sont ses candidatures elles-mêmes (26 et 27 novembre, envoyées avant que le Message-ID soit noté), rangées par Gmail dans la conversation de la réponse. Mais le code ne cherche « déjà répondu » qu'à la première lecture d'un mail : une réponse faite après n'est jamais vue, d'où la confirmation à la main (actions « faites » cochées dans l'application).
- **Les 8 mails de Kenza sous Refus** : 3 réponses à de vrais refus (lus : refus nets) ; 5 candidatures, dont 2 dans le fil d'un vrai refus et 3 dans le fil d'une redirection (libellé faux).
- **Doubles libellés (7 mails)** : l'application n'en a posé qu'un sur chacun (table libelles_gmail, dernier passage le 2 décembre à 20 h 03, qui retirait alors les autres) ; le libellé de trop n'a jamais été posé par elle (le libellé « Envoyés » qu'elle pose n'apparaît sur aucune réponse). Il vient d'un libellé posé sur toute une conversation dans Gmail, comme ceux des 7 candidatures de Kenza. L'application ne relit jamais un mail déjà rangé : il reste.
- **Étape 1, une action par réponse** (`boite/a_faire.py`) : un seul type, répondre (positive, demande d'informations, redirection sans lien ni adresse), écrire à une autre adresse (adresse de recrutement donnée), postuler sur un site (lien ou site carrières cité), vérifier (mail à trier) ; rien pour un refus, un accusé, un bounce ou un automatique sans lien. Stockée dans `reponses.actions` (colonne existante, pas de migration) avec son état, ses dates, ce qui l'a fermée, les liens et adresses relevés ; les listes d'avant converties au relevé, sans renotifier. Fermeture constatée au relevé, dans « Envoyés » en lecture seule : réponse de Kenza dans le fil (la réponse passe « répondue », ce qui manquait), mail à l'adresse indiquée (adresse notée contactée), accusé de réception après « postuler » ; un nouveau mail humain de l'entreprise sans action à lui rouvre la dernière fermée. **L'adresse donnée n'est plus jamais envoyée par l'application** (D247 retiré, y compris les 5 propositions en attente) : c'est le brouillon de Gmail qui la sert. L'ancienne case « fait » ferme ou rouvre l'action, jusqu'à la refonte du suivi.
- **Étape 2, libellés Gmail** (`boite/libelles.py`) : « Chasseur/À faire » pour les mails dont l'action est ouverte (ou sans mode), gardés dans la boîte de réception ; « Chasseur/Stage », « Chasseur/Job », « Chasseur/Alternance » pour tout le reste, mes candidatures comprises, sortis de la boîte de réception (sauf étoilé, important, libellé personnel, ou remis dedans par Kenza). La catégorie détaillée ne vit plus que dans l'application ; « Chasseur/À rattacher » (posé par Kenza, D269) n'est jamais retiré. Les mails « À faire » sont relus à chaque relevé : vu dans la boîte de réception (`libelles_gmail.etat` « a_faire »), puis absent sans que l'application l'en ait sorti (`archive` faux) : Kenza l'a archivé, l'action est fermée et le mail prend le libellé du mode. Sorti par l'application avant D280 : remis dans la boîte de réception, et son archivage suivant sera bien celui de Kenza. Jamais vu dans la boîte (filtre, archivé avant le relevé) : laissé, l'action reste ouverte (« a_faire_hors »). Le « lu » n'est jamais touché. La conversation Gmail (X-GM-THRID, lu en lecture seule) est notée pour « Ouvrir dans Gmail ». Passage : `scripts/passer_libelles.py`, lecture seule par défaut (liste, `--volumes`), `--appliquer` seulement après validation ; il retire aussi les anciens libellés des mails non rattachés (doubles, candidatures d'avant le Message-ID), sans les déplacer ; rien n'est supprimé, les anciens libellés vides restent.
- **Étape 3, brouillons seulement dans Gmail** (`boite/brouillons.py`) : déposés au relevé (BOITE_BROUILLONS_GMAIL), dans le fil du mail reçu, pour chaque action ouverte « répondre » (texte proposé par le tri) ou « écrire à une autre adresse » (la candidature du mode, objet, texte et pièces jointes du profil, à l'adresse donnée ; profil incomplet : signalé dans le résumé, rien de déposé, sans bloquer). Jamais deux par mail (D267), jamais envoyés par l'application. L'édition dans l'application, le bouton « Créer le brouillon dans Gmail » et leurs routes (`/api/reponses/brouillon`, `/api/reponses/brouillon_gmail`) sont retirés ; la carte dit « Brouillon prêt dans Gmail ». Comme le brouillon « écrire » est aussi dans le fil, le constat regarde l'adresse d'abord (adresse notée contactée).
- **Étape 4, notifications et liste « À faire »** (`shared/evenements.py`, `static/js/a_faire.js`) : après chaque relevé, une seule notification, seulement s'il y a de nouvelles actions, avec leur type et le nom des entreprises (le contenu des mails jamais ; le nom des entreprises passe par Web Push, chiffré de bout en bout) ; plus de limite d'une par heure. Rappel à 18 h (HEURE_RAPPEL) s'il reste des actions ouvertes, une fois par jour (gardé en mémoire du planificateur, comme la notification du matin : un redémarrage entre 18 h et 22 h peut le refaire). Heures calmes inchangées : la nuit, les nouvelles actions vont dans la notification de 7 h. Le réglage « Actions à faire » de Paramètres coupe les deux. Le toucher ouvre `/<mode>#a-faire` : la liste en tête de Candidatures, une ligne par action (type, entreprise, lien ou adresse, « brouillon prêt dans Gmail ») et « Ouvrir dans Gmail » : la conversation sur mail.google.com (`authuser` = adresse du compte, `#all/<X-GM-THRID en hexadécimal>`, sinon une recherche `rfc822msgid:`). Sur iPhone, ce même lien (le plus sûr) et un bouton « Appli Gmail » (`googlegmail:///cv=<fil>/accountId=1&create-new-tab`, schéma non documenté par Google), à essayer par Kenza ; on garde ce qui marche. Rien à confirmer dans la liste.
- **Étape 5, relances dans l'envoi programmé** (`shared/programmation.py`, `boite/relances.py`) : les relances proposées du mode (brouillon écrit, candidature encore relançable, aucune réponse reçue ; une par entreprise, jamais après une réponse, comme avant) rejoignent la liste de validation du jour, dans un bloc à part, et partent dans la plage avec les candidatures ; elles comptent dans le plafond du jour (et dans la troncature de la liste au plafond), pas dans l'objectif de nouvelles entreprises. Validées avec la liste entière ou avec la sélection cochée. Juste avant le mail, `relances.envoyer` revérifie tout (statut, réponse reçue entre-temps, adresse invalide ou sans courrier) : sinon écartée. Plafond atteint : fin de journée, comme pour les candidatures. Connexion coupée pendant l'envoi : la relance passe « incertaine », comptée dans le plafond, jamais renvoyée, et l'écran d'envoi le dit. Erreur passagère avant l'envoi : nouvel essai dans 30 min ; erreur définitive : échec, la relance reste proposée. Le bouton d'envoi à la main du suivi reste.
- **Étape 6, messages d'erreur de l'interface** (`static/js/api.js`) : sans réseau ou Chasseur injoignable, « Pas de connexion au Chasseur : rien n'a été validé ni enregistré » (action) ou « la page n'a pas pu être mise à jour » (lecture), au lieu de « Failed to fetch » ou « Load failed ». Session expirée (401) : retour à `/login?expiree=1`, qui dit que la dernière action n'a pas été enregistrée ; l'appel s'arrête là.
- **Règle : la boîte Gmail est aussi la boîte personnelle.** L'application ne libelle, n'archive, ne dépose de brouillon et ne notifie que pour un mail lié à une candidature par un critère vérifiable par le code : le fil (Message-ID d'un envoi cité), l'adresse contactée, le domaine contacté, ou le nom de l'entreprise avec un contexte de candidature (candidature externe sur une plateforme). L'avis de l'IA seul ne suffit jamais : un mail d'un expéditeur jamais contacté n'est même pas lu, et l'IA ne voit que des mails déjà liés. Dans le doute, le mail reste intact dans la boîte de réception. Concrètement (`boite/rattachement.lien_verifiable`, appliqué par le relevé une fois le texte lu) : le fil suffit toujours ; une adresse contactée suffit, sauf lettre d'information (List-Unsubscribe, List-Id ; Precedence: bulk n'en est pas une, les réponses automatiques d'Exchange le posent) ; un domaine contacté ou une candidature externe demandent en plus un vocabulaire de candidature dans l'objet ou le texte (candidature, stage, alternance, CV, recrutement, carrières, job, apply...), sinon le mail (banque, opérateur, école d'un domaine contacté) est écarté sans être gardé. Mesuré sur la vraie boîte : des 39 réponses rattachées retrouvées dans Gmail, aucune n'est écartée par cette règle. Un mail non rattaché qui porte un ancien libellé n'est touché au passage que s'il est dans la conversation d'un mail rattaché, et n'est jamais déplacé. **Un archivage ne ferme une action que si le mail portait « Chasseur/À faire »** au moment où l'application l'a vu dans la boîte de réception, et le porte encore. Un mail « À faire » que l'application avait archivé avant D280 n'est jamais remis tout seul dans la boîte : au passage, seuls ceux choisis (`--revenir`) reviennent, les autres ont leur action fermée, jugée sans objet.
- **Accusé de réception après « postuler »** : aussi ceux des plateformes de recrutement (propositions de candidatures externes, D269), reconnus par le nom de l'entreprise (extrait de l'objet, ou présent dans l'intitulé du poste, l'objet ou l'expéditeur). L'intitulé seul ne suffit pas : une candidature spontanée ne dit pas à quel poste Kenza a postulé ensuite. Une réponse automatique ne compte que si son objet est celui d'un accusé (une absence du bureau ne ferme rien). Un accusé qui peut correspondre à plusieurs actions n'en ferme aucune.
- **Relances programmées** : jamais cochées d'avance, ni à la validation ni en envoi sans validation ; 10 par jour au plus, tous modes (RELANCES_PAR_JOUR), en plus du plafond des mails. En mode essai, une relance part vers ma propre adresse et n'est jamais notée faite (ni envoyée, ni incertaine) : elle reste proposée.

## D281 : retouches après le passage aux libellés (branche retouches-actions)

- **Rattaché par le domaine seul, jamais sorti de la boîte de réception.** Un mail lié seulement par le domaine contacté et le vocabulaire de candidature (ni Message-ID d'un envoi cité, ni adresse écrite ou notée contactée, ni conversation Gmail d'un envoi ; un bounce compte par l'adresse qu'il vise) peut recevoir un libellé, mais l'application ne l'archive jamais (`libelles.lien_fort`). Ceux déjà archivés ne sont pas remis tout seuls.
- **Une action ouverte se ferme toujours depuis Gmail** : en archivant le mail (s'il était dans la boîte de réception avec « À faire »), ou en retirant le libellé « Chasseur/À faire », où que soit le mail (fermeture « libelle » ; le mail reste où il est, jamais déplacé). Un retrait fait par l'application ne compte jamais comme un geste de Kenza : elle ne retire ce libellé qu'une action déjà fermée, et note la fermeture avant d'écrire dans Gmail. Seuls comptent les mails où l'application a posé et noté « À faire ».
- **Coupure en plein rangement** (`--appliquer`, relevé) : la base suit Gmail lot par lot. Avant les écritures d'un lot, les actions fermées par un geste de Kenza sont notées (c'est vrai quoi qu'il arrive à l'écriture), et les archivages à venir aussi (état « ecriture » pour une ligne nouvelle) ; après, le rangement du lot. Les écritures vont dans l'ordre sûr : poser les libellés (et remettre dans la boîte), puis retirer, et sortir de la boîte de réception en dernier ; coupé en route, un mail garde au pire un libellé de trop et reste dans la boîte. « Archivé par nous » est noté d'après Gmail (retiré par nous et toujours absent). Relancer la même commande reprend sans risque : le plan est refait d'après Gmail. Le script dit ce qui était fait avant la coupure (traités, sortis, revenus, actions fermées), et à la fin combien de mails sont revenus dans la boîte. Testé coupure à chaque STORE, écrit ou non.
- **Recherche par libellé en UTF-8** : Gmail ne trouve rien pour un libellé accentué écrit en UTF-7 entre guillemets (« Chasseur/À faire », « Chasseur/À rattacher », anciens « Action à faire », « Envoyés », « À trier ») ; la recherche passe par `CHARSET UTF-8` et le nom en littéral (`Lecture.chercher_libelle`), vérifié sur la vraie boîte. Avant, les mails « À rattacher » posés par Kenza (D269) n'étaient jamais trouvés, ni les mails non rattachés des anciens libellés accentués. Le faux serveur des tests fait comme Gmail.
- **Lien pour postuler** : « offres-demploi » (« d'emploi » sans apostrophe dans l'adresse) et « espace candidat » cité sans lien sont reconnus. Une redirection classée « répondre » faute de lien se recalcule avec `scripts/recalculer_actions.py` (lecture seule par défaut, `--appliquer` après validation) ; le brouillon de réponse devenu inutile dans Gmail est signalé, jamais supprimé.

## D282 : refonte du suivi des candidatures (branche suivi)

Choix fait sur les maquettes du 19 décembre 2026 : la structure de la maquette B (trois onglets), les listes et le détail de la maquette A. Besoins de Kenza : savoir tout de suite quoi faire, ne rien confirmer à la main, ne plus mélanger offres et candidatures spontanées ; téléphone d'abord, une information principale par écran, détails repliés, peu de texte.

- **Trois onglets** : « À faire » (avec le nombre), « Spontanées », « Sur offre » (pas « Offres », déjà pris par la barre du bas). L'étiquette du mode reste. « À faire » s'ouvre par défaut s'il reste des actions, sinon « Spontanées ». Le compteur du menu « Candidatures » compte les actions ouvertes.
- **À faire** (comme la B) : toutes les actions visibles, groupées par geste (répondre, écrire à une autre adresse, postuler sur le site, vérifier ; puis les candidatures faites ailleurs à rattacher, D269), sans groupe vide. Toucher la ligne ouvre le détail ; le bouton à droite va droit au but : « Site » seulement pour un lien en https, domaine affiché (le lien vient d'un mail reçu : non fiable, jamais d'autre schéma, ouvert sans référent), sinon « Gmail ». Sous le titre : « La liste se vide toute seule. Si une action reste affichée, archive le mail dans Gmail. » Ligne discrète « Boîte lue à 14 h 15 » avec un bouton pour actualiser ; si la dernière lecture a échoué, elle le dit. Liste vide : « Rien à faire pour l'instant. »
- **Spontanées et Sur offre** (comme la A) : groupes « À toi de jouer », « Entretien », « En attente », « Terminées » (repliées). Un seul mot d'état par ligne, pas de barre colorée. Titre de ligne : le nom de l'entreprise pour les spontanées, l'intitulé du poste pour les offres. Volume réel (plus de 100) : 20 lignes au plus par groupe, puis « Afficher la suite », et une recherche par nom. Titre de l'onglet : « 117 entreprises contactées ».
- **Détail** (comme la A) : plein écran sur le téléphone, avec un retour qui garde l'onglet et la position dans la liste ; sur ordinateur, la liste à gauche et le détail à droite. Ce que l'entreprise a dit, le bouton pour agir, la frise des étapes ; le reste replié dans « Plus de détails », dont « Corriger l'étape à la main » (pour un entretien ou une réponse reçus par téléphone). « Ouvrir dans Gmail » et « Appli Gmail » restent tous les deux tant que Kenza n'a pas choisi.
- **Retirés** : les cases « fait » (route `/api/reponses/action`), le bloc « À traiter », les gros boutons d'étape (« J'ai relancé », « J'ai un entretien », « J'ai eu la réponse », « Acceptée », « Refusée », « Revenir à l'étape d'avant »), le tableau en colonnes, l'envoi d'une relance depuis le suivi et l'édition de son brouillon (routes `/api/relances`, `/api/relances/brouillon`, `/api/relances/ignorer`, `/api/relances/envoyer`) : les relances se valident dans la liste de l'envoi programmé (D280), et ne pas la cocher suffit pour ne pas relancer.
- **Déplacés** : la date de départ des accusés de réception (D269) dans Paramètres ; les filtres, les exports et les statistiques dans un menu discret « Plus » du suivi.
- **Une seule règle de relance** : celle de l'envoi programmé, `RELANCE_JOURS` jours ouvrés (10 par défaut) sans réponse, pour une candidature spontanée envoyée par l'application. L'ancienne règle des 7 jours pour une offre est retirée (l'application ne relance pas une offre) ; les textes (suivi, accueil, export) disent la même chose.
- **Dates lisibles partout** : « aujourd'hui à 14 h 15 », « hier », « 14 déc. », jamais « 2026-12-14 01:54 ». Les routes donnent l'instant ISO, l'interface l'écrit.
- **Dernière lecture de la boîte** : notée à chaque relevé, celui du planificateur comme celui du bouton, réussi ou non (fichier par compte dans `DATA_DIR/boite`, comme les quotas et les verrous : pas de migration).
- Toujours : texte des mails et des offres échappé, couleurs, police et composants de l'application, aucune ressource externe ajoutée, aucun style en ligne (CSP).

## D283 : une règle de relance par cas de réponse (branche relances)

Une seule relance par entreprise, tous modes confondus, toujours validée par la personne dans la liste de l'envoi programmé (D280), 10 par jour au plus. Le cas de chaque candidature spontanée se calcule à partir des mails déjà en base (catégorie du tri, raison de tri, actions, bounces, adresses invalides) et du texte de la réponse, par des règles écrites, jamais par un nouvel appel à l'IA : pas de migration.

- **Un refus ou un « pas de stage » l'emporte toujours** quand l'entreprise a envoyé plusieurs mails (accusé, absence, « à l'étude », lien vers leur site, avant ou après), même s'il donne une période (« prochaine campagne en février » : aucune relance).
- **Jamais de relance** : une candidature sur offre ; une entreprise qui demande de postuler sur son site (action « postuler », réponse humaine ou automatique) ; un refus ; un « pas de stage » (ou pas d'alternant, pas de stagiaire, plus de place) ; une adresse invalide (bounce, adresse notée invalide) ; une candidature d'avant l'application, déposée sur La Bonne Alternance ou faite ailleurs ; une entreprise déjà relancée.
- **« Candidature à l'étude » ou « transmise en interne »** (réponse humaine triée, pas à trier) : une relance, `RELANCE_JOURS` jours ouvrés (10) après leur réponse. Avant D283, toute réponse humaine bloquait la relance : c'est ce qui change.
- **« Peut-être plus tard »** (réponse « autre », ou accusé qui donne une période) : une relance à la période indiquée si le mail en donne une (un mois, « à la rentrée », une année, « dans trois mois »), le premier jour ouvré de cette période ; sinon aucune. La date est dite dans le détail de la candidature.
- **Aucune réponse, ou simple accusé** (réponse automatique ou accusé de réception, D270) : une relance, 10 jours ouvrés après l'envoi.
- **Cas incertain** (mail à trier, réponse que les règles ne reconnaissent pas, redirection vers une autre adresse, service client) : aucune relance.
- **Texte adapté au cas** : une entreprise qui a répondu n'est pas relancée comme une entreprise silencieuse ; le brouillon rappelle leur réponse (étude, transmission, « revenez plus tard ») et sa date. Une relance proposée avant une réponse arrivée depuis est rédigée à nouveau pour le nouveau cas, à sa date ; elle n'est jamais proposée avec l'ancien texte.
- **Affichage** : « pas de stage » clair et refus dans « Terminées » ; une spontanée redirigée vers leur site, une fois l'action fermée, « Postulé sur leur site », dans « En attente ». Offres : les états « À relancer » et « Relancée » ne s'affichent plus (une offre relancée se lit « Postulée ») ; la valeur en base est gardée, et seule une correction à la main la change.
- Les relances déjà proposées restent en base ; celles dont l'entreprise n'est plus relançable ne sont plus proposées dans la liste du jour, et l'envoi revérifie le cas juste avant de partir.
- **Ordre et nombre** : la liste du jour propose d'abord les entreprises qui ont dit étudier la candidature (puis celles qui ont dit de revenir à une date), puis les silencieuses, de la candidature la plus ancienne à la plus récente ; autant qu'il reste de place aujourd'hui (10 par jour au plus, tous modes) ; aucune n'est cochée d'avance.
- **Réponses « à trier » faute de justification** : la phrase de l'IA mise en gras (`**…**`) ou contenant un lien recopié (paramètres de suivi) se vérifie maintenant (liens mis de côté) ; `scripts/trancher_a_trier.py` revérifie les anciennes, sans IA, et ne tranche que les refus et les redirections avec un lien pour postuler (statut décidé comme au relevé, noté dans l'historique) ; le reste reste à trier. Lecture seule par défaut, `--appliquer` après validation, base sauvegardée d'abord.

## D284 : réponses aux candidatures sur offre (reporté)

Reporté : une seule offre postulée, ce qui ne justifie ni migration ni nouvelles règles. À reprendre vers 10 offres postulées. Plan retenu :
- **Ce qu'on connaît** : une offre postulée est une ligne de `candidatures` (intitulé, nom de l'entreprise en texte, lieu, lien, source, date de candidature, adresse de candidature quand l'offre en donne une) ; aucun lien vers une fiche entreprise, aucun envoi par mail depuis l'application, donc aucun Message-ID à citer.
- **Volumes** : la base ne garde pas les mails non rattachés ; les mesurer demandera un passage en lecture seule sur la boîte.
- **Rattachement**, du plus sûr au moins sûr, toujours pour un mail postérieur à la candidature, jamais sur l'avis de l'IA seul (D280, D281) : l'adresse de candidature de l'offre ; la plateforme où la candidature a été faite, avec la référence de l'offre ou le nom de l'entreprise et l'intitulé ; le domaine du site de l'entreprise avec un contexte de candidature (lien faible : jamais sorti de la boîte) ; le nom de l'entreprise avec un contexte de candidature, dans le groupe « Rattacher », sans archivage. Les alertes et lettres d'information des plateformes ne sont jamais des réponses. Plusieurs offres possibles, ou « entreprise non communiquée » : « Rattacher ».
- **Ensuite** : l'IA ne fait que classer un mail rattaché ; entretien : « Répondre » et notification ; demande : « Répondre » ; refus : « Terminées » ; accusé : rien ; jamais de relance.
- **Risques** : homonymes, alertes qui ressemblent à des réponses, mail personnel d'une personne de l'entreprise, intitulés génériques, offres anonymes, même employeur en spontanée et sur offre.
- **Migration probable** : `reponses.candidature_id` (facultative, indexée), et la même possibilité pour les propositions à rattacher.

## D285 : relances sans nom d'entreprise ; nom montré, ancien nom remplacé (branche noms)

L'application montrait WEBALLWIN pour CONTENT SQUARE : le nom d'établissement vient de Sirene (enseigne ou dénomination usuelle), qui en garde d'anciens.
- **Où part le nom** : ni dans les mails de candidature spontanée (objet et trame du profil, sans balise d'entreprise), ni dans les pièces jointes ; les lettres PDF ne servent qu'aux offres, avec le nom donné par l'offre. Il partait dans les relances, rédigées par l'IA.
- **Relances** (`boite/relances.TEXTES`) : plus de rédaction par l'IA. Trois textes fixes, un par cas (D283) : sans réponse, candidature à l'étude, « revenez plus tard ». Courts, polis, sans reproche ; la recherche du profil du mode (« un stage de N semaines, du … au … », « un contrat en alternance », « un emploi ») ; signés comme le mail de candidature. Ni l'objet ni le texte ne citent l'entreprise. Une relance déjà notée (les 85 brouillons écrits par l'IA) est remise au texte de son cas quand elle est proposée dans la liste du jour, puis juste avant son envoi.
- **Nom montré** (`spontanees/noms_entreprise.noms_montres`, affichage seulement) : le nom d'établissement, remplacé par la raison sociale actuelle seulement s'il est une ancienne raison sociale du même SIREN, d'après l'historique Sirene (`extra.anciens_noms`). Une filiale ou une marque garde son nom, même si son site est celui du groupe : HAPSIS (SIREN de WAVESTONE), HOSPITALIS (CEGEDIM), SOFILOCA (CEGEDIM SANTE) restent, sauf si Sirene les donne pour anciennes raisons sociales de ces SIREN. Jamais une abréviation à la place d'un nom complet, ni un changement de simple ponctuation. L'ancien nom reste dans le détail d'une candidature (« Ancien nom ») et la recherche le trouve. Le nom en base, l'index de rattachement des réponses et les libellés Gmail ne changent pas. Entreprises à contacter garde D192 (raison sociale, puis nom d'établissement), sans montrer un ancien nom comme nom d'établissement.
- **Historique Sirene** : une requête `/siren/{siren}` (seul le SIREN est envoyé) pour une entreprise dont le nom d'établissement diffère de la raison sociale, à sa récupération ; pour les entreprises déjà en base, `scripts/anciens_noms.py`, lancé par l'humain (lecture seule par défaut, `--appliquer` après sauvegarde). Sur la copie du 19/12 : 649 entreprises sur 5504 à demander, dont 15 contactées. Point d'API pas encore vérifié sur la vraie API : le premier passage du script le vérifie.
- La première règle proposée (marque du site vérifié) est abandonnée : elle changeait des filiales (HAPSIS en WAVESTONE) et des noms complets en abréviations (ACSP).

## D286 : revue de cinq écrans, téléphone d'abord (branche interface)

Mêmes composants que la page Candidatures : un bloc replié (`details.replie`,
même flèche) pour tout ce qui est secondaire, le mot d'état des lignes de
suivi, un seul bouton principal par écran. Un commit par écran.

- **Mon profil** : la barre des parties défilait hors de l'écran (740 px sur
  un téléphone de 375 px) ; elle reste dans sa largeur. Parties numérotées 1
  à 5. Champs facultatifs repliés. Copie depuis un autre profil et import du
  CV dans un menu « Remplir plus vite ». « Partie suivante » devient
  secondaire : un seul bouton principal, en bas.
- **Accueil** : ligne « Candidatures : N actions » vers l'onglet À faire, avec
  le calcul de cette page (`routes.reponses.nombre_a_faire`). « Ta recherche
  en bref » retirée, ainsi que la barre d'avancement et la liste des parties
  manquantes du profil : une phrase et un lien à la place. Plus de
  « {paragraphe} » ni de « 1 parties ». Les relances ne sont citées que si
  l'envoi programmé du mode est activé.
- **Entreprises à contacter** : les dix éléments qui dépassaient venaient du
  tableau « Tes chiffres » (494 px, défilant dans sa boîte) ; il tient dans
  la largeur. Un seul bouton de recherche ; étapes et filtres repliés. La
  liste « Déjà contactées » devient un lien vers Candidatures. Sur chaque
  ligne, un badge seulement pour une adresse à valider ; les pastilles
  d'origine et de raison de l'adresse sont retirées des lignes (le filtre
  Origine et le détail « Ses N adresses » restent). « J'ai postulé
  ailleurs » passe dans Candidatures (onglet des spontanées, liste des
  entreprises pas encore contactées).
- **Paramètres** : quatre groupes, Compte ; Envoi et notifications ; Avancé
  (replié : réglages du mode et « Candidatures faites ailleurs ») ;
  Administration (administratrice seulement : invitations). Plus de numéros.
  Un compte ordinaire ne voit plus de nom de variable ni de script quand
  l'envoi de mails ou les notifications ne sont pas réglés sur le serveur :
  ce qui ne marche pas, et « préviens l'administratrice »
  (`shared/messages_serveur.py`). L'administratrice garde la cause technique.
- **Offres** : le point de couleur d'une offre pas encore vue devient le mot
  « Nouvelle ». Onglet « Gardées » inchangé.

Vérification : `tests/test_largeur_pages.py` ouvre les six pages dans Chrome
sans tête (piloté par Node, `tests/outils/largeur.mjs`, aucune dépendance
ajoutée), à 375 et 430 px, et échoue si la page défile de côté ou si un
élément sort de l'écran hors d'une boîte qui défile. Il est ignoré si Chrome
ou Node manque (la tour, dans son conteneur, n'en a pas). Sur main il
échoue (Mon profil, Entreprises à contacter) ; sur la branche il passe.
Captures avant et après, base fictive : `~/maquettes_chasseur/interface`.

## D287 : retouches de l'interface (branche retouches-interface)

- **Entreprises à contacter** : « Prêtes à envoyer » d'abord, le bouton
  d'envoi dans la même carte ; « Trouver des entreprises » dessous, sur le
  mode ouvert, les autres modes repliés (« Autres modes »). Un onglet à 0
  n'apparaît pas ; grands blancs retirés (bilan vide caché, marges).
- **Largeur commune** : `--largeur-contenu` (1300 px) pour l'en-tête et
  toutes les pages ; plus de plafond à 1120 px page par page ni de
  `main--etroit`. Offres sur ordinateur : même liste (380 à 520 px) et même
  volet (760 px au plus) que Candidatures.
- **Paramètres** : « Email de connexion » et « Mot de passe » sur une ligne
  chacun (nom et valeur), ouverte d'un toucher ; « Envoi et notifications »
  visible sans défiler sur téléphone (titre à 426 px sur 844).
- **Offres** : « Nouvelle » seulement pour une offre trouvée depuis la
  dernière visite de la page. Visite retenue par le navigateur et par mode
  (localStorage), sans migration : `Profil.reglages` ne garde que ses clés
  connues. Première visite d'un appareil : toute offre jamais ouverte est
  nouvelle. L'API donne `trouvee_le` (instant complet en UTC), la date au
  jour près ne suffisant pas.
- **Gmail sur iPhone** : un seul bouton « Ouvrir Gmail » qui ouvre l'appli
  sur sa boîte (`googlegmail://`, sans viser de conversation : viser un fil
  donnait un échec de lien). Sur ordinateur, le lien direct vers la
  conversation reste. Dans la liste « À faire » sur iPhone, le bouton
  « Gmail » devient « Voir » et ouvre le détail.
- **Détail d'une action** : le mail reçu (expéditeur, objet, date), « Copier
  l'objet », « Dans Gmail, ouvre le libellé Chasseur/À faire. » et « Lire le
  mail » replié : le texte déjà en base, en texte brut échappé (ni image, ni
  contenu distant, liens non cliquables). Rien de changé à ce qui est
  conservé : le texte n'est gardé que pour un mail écrit par une personne,
  sans la citation, coupé à 4000 caractères ; un mail automatique ou repris
  d'avant n'en a pas, et le détail le dit (« lis-le dans Gmail »). Mesuré
  sur une copie de la base : 46 actions ouvertes sur 54 sans texte.
- **« J'ai postulé »** (action « postuler » seulement), sous « Ouvrir le
  site » : ferme l'action (`fermee_par` = `bouton`) ; « Annuler » proposé
  juste après la rouvre (seulement une fermeture par ce bouton). Le mail
  quitte « À faire » pour le libellé du mode : tout de suite si le rangement
  Gmail est activé et qu'aucun relevé ne tourne (même verrou que le relevé),
  sinon, ou sans connexion à Gmail, au relevé suivant. Annulé après un
  rangement immédiat : le mail reprend « À faire » mais reste archivé (il
  est sous le libellé). Les autres fermetures (accusé, archivage, libellé
  retiré) sont inchangées. Plus aucun texte ne dit d'archiver le mail pour
  fermer une action « postuler ».

## D288 : finitions (branche finitions)

- **Dates du stage** (vérifié en lecture seule) : profil stage du 8 février
  au 18 avril 2027 ; objet, modèle de mail, lettre type, lettres déjà
  écrites et CV joint disent tous « du 8 février au 18 avril 2027 ». Les
  dates « du 6 avril au 12 juin 2027 » du rapport D285 venaient du profil
  fictif des tests. Les relances écrivent maintenant « un stage du 8 février
  au 18 avril 2027 », comme l'objet, sans durée calculée (« 10 semaines »
  aurait contredit « 8 à 10 semaines » partout ailleurs).
- **Archive de l'alternance** (D232) : les réponses à l'état `archive`
  n'ont jamais d'action, même si la conversion D280 en a écrit une (41
  actions ouvertes en alternance sur la base, toutes de l'archive, mai à
  septembre 2026). Effets évités : rappel de 18 h (il comptait tous les
  modes), libellé « À faire » dans Gmail, brouillons déposés dans Gmail,
  notifications. Filtre à la lecture (`a_faire.action`) : rien n'est écrit
  en base, aucune migration. Les relances excluaient déjà l'archive.
- **Liste des candidatures sur téléphone** : un chevron « › » sans cadre sur
  chaque ligne des trois onglets, muet pour les lecteurs d'écran, distinct
  des boutons « Site » et « Voir ».
- **« Lire le mail »** : un texte absent de la base est lu dans Gmail à
  l'ouverture du repli (`boite/lire_mail.py`, route
  `/api/actions/{id}/texte`) : EXAMINE de « Tous les messages », recherche
  par Message-ID, BODY.PEEK (jamais marqué lu), texte sans la citation,
  jamais enregistré, affiché par textContent. Gmail injoignable, pas
  connecté ou mail supprimé : un message clair, nouvel essai à la
  réouverture. Rien ne change à ce qui est conservé.
- **« Annuler » après « J'ai postulé »** : l'action rouverte porte une
  demande `remettre` ; si le rangement avait sorti le mail de la boîte de
  réception, le rangement suivant (immédiat ou au relevé) l'y remet avec
  « À faire » et retire le libellé du mode, puis efface la demande. Une
  nouvelle fermeture l'efface aussi.
- **scripts/anciens_noms.py --contactees** : seulement les entreprises
  contactées (un envoi, tous modes) ou prêtes à envoyer (liste de chaque
  mode). Une requête Sirene toutes les 2 s (limite de 30 par minute ; la
  pause de 0,5 s allait quatre fois trop vite), aussi à la récupération ;
  durée annoncée avant de commencer.
- **Relances** : textes définitifs (sans réponse, à l'étude, revenez plus
  tard) ; CV du mode joint (la pièce jointe du profil dont le nom contient
  « CV ») ; un texte qui annonce le CV ne part pas sans CV (refus clair, la
  relance reste proposée). Envoi dans la conversation d'origine : déjà fait
  (In-Reply-To et References au Message-ID de la candidature, objet « Re: »).

## D289 : dépendances à jour des failles connues (branche dependances)

pip-audit (lancé à la main, il interroge un service extérieur) signalait
trois paquets. Montés seuls, sans autre changement de version :

- **cryptography 46.0.6 → 50.0.2** (PYSEC-2026-36, 3552, 3553, 3554,
  GHSA-537c-gmf6-5ccf). Le Chasseur n'utilise que Fernet (mots de passe des
  boîtes) et, pour les notifications, ECDSA, ECDH, HKDF et AES-GCM sur des
  `bytes` : ni PKCS#7, ni vérification de certificats X.509. Le seul point
  qui le touche est l'OpenSSL livré dans la roue (avis du 9 juin 2026),
  corrigé depuis 48.0.1. 50.0.2 plutôt que 51 : la 51.0.0 a cassé Fernet
  sur des clés valides (corrigé en 51.0.1), sans correctif de sécurité de
  plus pour nous. Un jeton chiffré en 46.0.6 se relit en 50.0.2.
- **dnspython 2.9.0 → 2.9.2** (CVE-2026-128089) : la faille est dans la
  lecture de fichiers de zone (enregistrements WKS) ; le Chasseur ne fait
  que des requêtes MX et A/AAAA (`shared/verif_mx.py`).
- **WeasyPrint 68.1 → 70.0** (PYSEC-2026-3412 corrigée en 69.0, 3940 et
  4311 en 70.0). Le Chasseur ne passe ni `presentational_hints`, ni
  `stylesheets`, ni `xmp_metadata`, et son chargeur refuse tout, URI data:
  comprises (image EPS, que Ghostscript du portable aurait lue). Changement
  incompatible : en 70, le chargeur doit être une sous-classe de
  `URLFetcher` (une fonction fait planter le rendu dès qu'une ressource est
  demandée). `lettres/pdf.py` : `RefusDeRessource`, aucun protocole permis,
  aucune redirection, chaque demande passe par `refuser_ressource`.
  Test : un vrai serveur local ne reçoit aucune requête et le chargeur par
  défaut ne sert jamais, quelle que soit la façon de demander une
  ressource. Lettres courte, longue et accentuée : même texte, mêmes
  polices, mêmes pages, mêmes pixels qu'en 68.1.
- Les dépendances indirectes ne sont pas épinglées : une installation neuve
  (l'image) prend des versions plus récentes que le venv du portable.
  Laissé tel quel ici ; à trancher à part (fichier de contraintes).

## D290 : adresses hors du domaine du site (branche adresses)

Audit avant hébergement : une page du site vérifié qui contient « Mon cousin
vend des vélos : recrutement.societe.exemple@gmail.com » faisait valider ce
gmail par l'IA (même sans phrase d'injection), puis le choix du destinataire
le mettait en tête (début « recrutement »). La base en avait un cas réel
(stage, une candidature et une relance proposée vers un gmail validé par
l'IA). Exception au gel du code d'envoi.

- **L'IA ne juge plus que les adresses du domaine même du site vérifié**
  (`meme_domaine` : le domaine ou un sous-domaine, acme.co.uk compté sur
  trois niveaux, jamais un webmail). Webmail, autre domaine, et même nom
  sous une autre extension resté douteux (DNS sans réponse, extension
  étrangère) : « à valider », décision de la personne seulement.
  `avis_ia` refuse aussi une telle adresse si elle lui était soumise. La
  règle de D276 (même nom, autre extension, tranchée par le DNS et les
  règles du site) reste : elle est en Python.
- **Une seule règle de rang**, `shared/destinataire.cle_de_rang`, pour le
  choix du destinataire et pour les 5 adresses gardées par la recherche
  (`meilleurs_emails`) : du domaine du site (ou du même nom, D276) avant
  tout le reste, puis donnée, confirmée, recrutement, contact général,
  autre, française. Une adresse hors domaine n'est jamais en tête, quel
  que soit son début, sauf choisie à la main. Sans site connu, l'ordre
  d'avant.
- **Dernier contrôle avant l'envoi** (`refus_avant_envoi`), candidatures
  (liste des prêtes, compte, et juste avant le mail) et relances
  (`relances.motif`, revu juste avant le mail) : un webmail ou une adresse
  d'un autre domaine ne part que validé à la main. Restent permises sans
  validation : le domaine du site, le même nom validé par la règle de
  D276, une adresse fournie par La Bonne Alternance. Refusées : validées
  par l'IA, confirmées ou données dans une réponse (l'adresse donnée est
  lue par l'IA dans un mail), d'avant la phase 7. Sans site vérifié
  (entreprises d'avant D160), aucun domaine à comparer : seul le webmail
  est refusé. Entreprise refusée : jamais marquée envoyée, elle attend.
- **Base existante** (lecture seule d'une copie, 19 décembre 2026) : aucune
  entreprise prête en stage ni en job n'est touchée ; deux déjà contactées
  en stage (une à un gmail validé par l'IA, avec une relance proposée,
  désormais bloquée ; une adresse d'avant la phase 7 jamais visée) ; une en
  alternance (archive). `scripts/repasser_adresses.py` liste et, avec
  `--appliquer` seulement, repasse ces adresses « à valider ».
- Aucune migration.

## D291 : durcissement (branche durcissement)

Suite de l'audit (D271, rapport du 19 décembre 2026), après D290.

- **Scraper** (`shared/requete_sure.py`) : chaque lecture d'un site passe par
  une session dont la connexion résout le nom une fois, refuse toute
  réponse non publique (privée, bouclage, locale de lien, 100.64.0.0/10 et
  donc Tailscale, multidiffusion, réservée, IPv4 dans une IPv6) et se
  connecte à l'adresse contrôlée (le nom reste pour TLS et Host : pas de
  rebinding DNS). Redirections suivies à la main (5 au plus), chacune
  recontrôlée, http et https seulement ; aucun proxy de l'environnement ;
  2 Mo au plus par page, décompressés, au-delà la page est coupée ; 20 s au
  plus par page, redirections comprises, contrôlées à chaque morceau reçu.
  Essais contre de vrais serveurs locaux (`tests/test_requete_sure.py`).
- **Brouillons** (`boite/tri.py`) : refus sans second essai d'un brouillon
  qui contient un lien (y compris un domaine écrit nu, sauf terme du
  profil comme ASP.NET), un montant, des coordonnées bancaires, un numéro
  de sécurité sociale, un mot de passe, ou un nombre absent du profil. Le
  mail reçu ne compte plus comme source des liens et des nombres. Les
  marques « [À COMPLÉTER] » sont retirées avant le contrôle (faux positif
  « COMPL »). Action « répondre » sans brouillon : affichée « Pas de
  brouillon : réponds toi-même ».
- **Tri** : suites de « = » réduites à une dans le texte reçu (un faux
  « === FIN === » ne ferme plus le cadre) ; un mail qui refuse et propose à
  la fois va dans « Vérifier », quelle que soit la catégorie de l'IA.
- **Isolation** : nouveau test, une ligne de A dans chaque table d'un compte
  (le test échoue si une table nouvelle n'en a pas), chaque paramètre de
  chemin, de requête et de corps rempli tour à tour avec chaque identifiant
  de A, et chaque route essayée au-delà de la validation. Vérifié en
  cassant un filtre : l'ancien test passait, le nouveau échoue.
  `database/boite_db.py` : les quatre fonctions citées par l'audit
  cherchent l'entreprise avec le compte (`_entreprise`).
- **Connexion** : plafond de 20 échecs par compte en 15 min, toutes adresses
  IP confondues, en plus des 5 par email et adresse IP. Il ne bloque jamais
  un appareil où le compte s'est déjà connecté (cookie signé, réservé à
  /login, posé à chaque connexion réussie), et tombe de lui-même avec la
  fenêtre : personne ne peut bloquer durablement le compte d'un autre.
  Même réponse pour un email inconnu. Compteurs bornés en mémoire.
- **Fichiers** : `UMask=0077` dans les deux services. L'aperçu de la lettre
  était déjà dans un bac à sable sans scripts (`sandbox="allow-same-origin"`,
  depuis D149 : l'audit s'était trompé) ; un test le garde. HEBERGEMENT.md :
  jamais le `.env` avec les sauvegardes.
- **Adresses d'exemple** (`shared/adresses_fictives.py`) : johnedoe@gmail.com,
  lue sur un site et validée par l'IA, avait reçu une vraie candidature
  (Vinci Construction SI). Certaines (john doe et variantes, jean dupont,
  mots de gabarit seuls, exemple, test, domaines d'exemple) : écartées, même
  sur le domaine du site. Dans le doute (« rh.test@ », « doe@ ») : à valider
  à la main, jamais soumises à l'IA. Jamais un nom de famille seul
  (dupont@, claire.dupont@) ni test-entreprise.fr. Elles ne partent jamais
  sans validation à la main et passent après toutes les autres au choix
  du destinataire.
- **Envoi annulé** : `scripts/annuler_envoi_fictif.py` (lecture seule par
  défaut, services arrêtés pour --appliquer) note l'adresse invalide,
  remet la candidature « non contactée » (plus comptée, aucune relance,
  recontactable), écarte les relances proposées ; garde la ligne d'envoi,
  une ligne d'historique « correction » et `extra.envois_annules`.
- **Base** (lecture seule, 20 décembre 2026) : 117 candidatures de stage
  envoyées (compte 1). Une seule adresse d'exemple (Vinci, n° 118) ; les 180
  autres adresses sont toutes du domaine du site vérifié. Sites partagés par
  deux entreprises d'un même groupe (Talan, Fiducial, Ingenico et
  Worldline, Rothschild) : pas une autre société.
- Aucune migration.

## D292 : ciblage (21 décembre 2026)

- **Adresses régionales, étrangères ou techniques** (`strasbourg@`,
  `benelux@acme.fr`, `contactasia@`, `infofi@`, `compta@`) : jamais visées
  d'office, même en secours, et après toutes les autres. Seule adresse de
  l'entreprise : « à valider » (Spontanées), y compris une adresse
  étrangère, jusque-là simplement écartée (D261). Elle part une fois validée
  à la main, confirmée ou donnée par une réponse. Listes : `[lieux]` et
  `[mots_techniques]` du référentiel. Paris et l'Île-de-France ne sont pas
  des régions à part. Une adresse de La Bonne Alternance est celle de
  l'établissement : gardée, sauf autre pays. Calcul à la lecture, aucune
  migration.
- **Relances** : la meilleure des adresses à qui la candidature est partie,
  par la même règle de rang que l'envoi, jamais la dernière de la liste ;
  une adresse donnée dans une réponse d'abord. Les relances déjà proposées
  sont remises à la bonne adresse au moment de partir. S'il ne reste qu'une
  adresse réservée ou écartée : aucune relance automatique.
- **Accusés des plateformes** (Devoteam, SmartRecruiters) : les liens et
  adresses du pied de page ne comptent plus dans la règle
  (`contactsupport@` la bloquait) ; un accusé reconnu à son objet, sans
  invitation à candidater ailleurs, n'est plus une redirection.
  `scripts/reclasser_accuses.py` corrige les réponses déjà enregistrées.
- **Rappel de 18 h** : sans réseau, il part au premier tour où la connexion
  est revenue, avant 22 h ; après, il est abandonné. Jamais deux fois.
- **Mails reportés** : `scripts/retirer_de_la_liste.py` retire des
  entreprises nommées des mails validés qui attendent. Elles ne sont pas
  marquées contactées et leurs adresses repassent « à valider ».
- **Vinci (n° 118)** : la candidature est aussi partie à une vraie adresse,
  contact@vinci-construction.com. `annuler_envoi_fictif.py` (D291) refuse
  donc de l'annuler, à raison ; sa relance vise désormais cette adresse.
- Aucune migration.
