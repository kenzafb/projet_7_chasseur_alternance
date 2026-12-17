# Campagne

Pour chaque mode (stage, job, alternance) : recherche d'offres, puis recherche d'emails jusqu'à la cible d'entreprises prêtes. Décisions D213, D266, D268. Plus de Telegram ni d'extinction du PC (D268) : tout se suit et se valide dans l'interface.

**Depuis l'interface (D266)** : « Entreprises à contacter », « Lancer une recherche » (modes, entreprises prêtes par mode) lance la campagne en arrière-plan dans l'application, sans envoi (validation `interface`, aucun compte d'envoi exigé). Avancement affiché pendant qu'elle tourne, « Arrêter » pour un arrêt propre ; ensuite, état de la dernière recherche (date, état, résultat par mode). Les entreprises trouvées arrivent dans « Prêtes à envoyer » : coche celles qui partent, puis « Envoyer la sélection » (seulement elles, à l'adresse montrée). Une seule campagne à la fois sur le serveur.

**En ligne de commande** :

```bash
venv/bin/python scripts/campagne.py --utilisateur 1 --modes stage,job --cible 30
```

Mêmes réglages (`CAMPAGNE_*` du `.env`, docs/CONFIGURATION.md). `CAMPAGNE_VALIDATION=interface` (défaut) : rien n'est envoyé, la liste reste dans « Prêtes ». `auto` : chaque mode préparé part tout de suite, jusqu'à `CAMPAGNE_HEURE_LIMITE`. `CAMPAGNE_VALIDATION=telegram` est refusé. Ctrl+C ou SIGTERM : arrêt propre, ce qui est fait est déjà en base. Codes de sortie : 0 fait, 1 refus (réglage, utilisateur), 3 une campagne tourne déjà.

**Lancement automatique : l'envoi programmé** (D274, Paramètres, pour chaque mode). Le planificateur lance la campagne à minuit avant chaque jour d'envoi, en préparation seule (`--preparation` : rien n'est envoyé), avec l'objectif de chaque mode (`--cibles stage=30,job=20`) et la fin de recherche au début de la plage (`--fin-recherche HH:MM`). L'envoi est ensuite fait par le planificateur, mail par mail, étalé sur la plage (`shared/programmation.py`). Le minuteur `chasseur-campagne.timer` n'existe plus.

## Déroulé

- **Offres d'abord** (D249) : avant les candidatures spontanées, recherche d'offres de chaque mode de la campagne avec les sources du profil (France Travail ; La Bonne Alternance en alternance ; Jooble et sites carrières s'ils sont cochés), puis l'analyse habituelle (règles Python avant l'IA). Les offres notées sont dans l'onglet Offres. Durée bornée par `CAMPAGNE_OFFRES_DUREE_MAX` (30 min) : au bout, la campagne passe aux candidatures spontanées et le reste de l'analyse se fera à la campagne suivante. Une erreur ou une panne est notée au journal, la campagne continue. Si l'interface cherche ou analyse au même moment, cette partie est passée.
- **Préparation** des modes, l'un après l'autre. File vide : nouvelle recherche d'entreprises selon le profil du mode. Arrêt du mode : cible atteinte, budget du mode épuisé, recherche web en panne, plus rien à trouver.
- **Budget de chaque mode, à chaque campagne** : `CAMPAGNE_DUREE_MAX_MODE` minutes de recherche (90) et `CAMPAGNE_ENTREPRISES_MAX_MODE` entreprises examinées (150), indépendants du plafond d'entreprises du profil (5 000). Au bout, le mode suivant commence. Le temps sans connexion n'est pas compté : l'échéance est repoussée d'autant (D258), et la fin le dit (« durée maximale atteinte (90 min, coupure de 1 h 06 non comptée) »).
- **Campagne de nuit (D258)** : lancée avant `CAMPAGNE_HEURE_FIN_RECHERCHE` (07:30), la recherche continue jusqu'à la cible ou jusqu'à cette heure : le stage d'abord, le job garde au moins un tiers du temps restant.
- **Mode sans rien à chercher** : file vide, profil sans domaine ni secteur, « tous les secteurs » non cochée, et pas de La Bonne Alternance (job) : le journal le dit dès le début (« ⚠️ job : aucune entreprise à examiner, et rien à chercher… »), et la raison de fin le répète. À corriger dans le profil du mode, « Ce que tu cherches ».
- **Validation** : `interface`, la liste reste dans « Prêtes » ; `auto`, seules les entreprises et les adresses de la liste préparée peuvent partir, en mode essai si le compte d'envoi l'est (les mails arrivent chez toi), et jamais en réel si la liste a été préparée en essai.
- **Envoi** (`auto`) : celui de l'interface, 2 à 5 minutes entre deux mails. 30 mails prennent environ 1 h 45. Après `CAMPAGNE_HEURE_LIMITE` (16:00), rien ne part : la liste reste dans « Prêtes ».
- **Envoi pendant la préparation** (`CAMPAGNE_ENVOI_PARALLELE`, `oui` par défaut, D230) : le stage part dans un fil à part pendant que le job se prépare. Un seul envoi à la fois. Le plafond du jour est réservé mail par mail, en base : jamais un de plus, même si l'interface envoie en même temps. `non` : préparation puis envoi de chaque mode, l'un après l'autre.
- **Plafond du jour** (`PLAFOND_ENVOIS_JOUR`, 50). Un envoi fait à la main le même jour compte aussi.
- **Connexion à internet** : vérifiée au démarrage (recherche-entreprises.api.gouv.fr ou www.wikidata.org doit répondre). Absente, ou coupée pendant une recherche ou un envoi : pause, nouvel essai toutes les 30 s, jusqu'à `CAMPAGNE_HEURE_BUTOIR` (13:00 ; 30 min au moins pour une coupure qui commence peu avant ou après). Revenue avant : la campagne part, ou reprend là où elle en était (« Connexion revenue à 09:00, campagne lancée (coupure depuis 07:00) » au journal). Une entreprise lue pendant une coupure est refaite, un mail non parti est renvoyé, et la coupure ne compte pas comme une panne de la recherche web. Toujours absente à la butoir : arrêt propre, ni recherche ni envoi.
- **Connexion jugée absente** : chaque essai échoué est journalisé avec sa cause pour chaque cible (nom introuvable, délai dépassé, connexion refusée, proxy, certificat) et l'état vu par NetworkManager ; la même cause n'est redite que toutes les 10 min, avec le nombre d'essais.
- **Suivi** : avancement de chaque mode et de chaque envoi (étape, entreprises examinées / budget, emails prêts / cible, temps de recherche, entreprise en cours) sous « Lancer une recherche » ; tout le reste au journal de la campagne. Envois et statuts dans l'interface comme d'habitude.
- **Campagne interrompue** (PC éteint, processus tué) : marquée « interrompue » et notée au journal de la suivante ; ce qui était prêt reste prêt.
- **Entreprise en erreur** (D265) : une erreur imprévue pendant la recherche d'une entreprise n'arrête plus le mode. Le journal donne la trace complète et la dernière page demandée ; ce qui était déjà trouvé (site vérifié) est gardé ; l'entreprise est marquée (`erreur_recherche`), reprise une fois au lancement d'un autre jour, puis plus jamais.
- **Envoi coupé** (D265) : serveur SMTP injoignable ou connexion réinitialisée avant la remise du mail : le même mail est réessayé après 1, 2, 4, 8, puis 15 min à chaque fois, tant que l'heure limite n'est pas atteinte (« 🔁 stage : envoi en pause… » au journal). Au-delà : arrêt, et les mails non envoyés restent prêts. Coupée pendant la remise du mail, qui a pu partir : l'entreprise est marquée « envoi incertain », jamais renvoyée, à vérifier dans les messages envoyés.
- **Boîte** : relevée au début de chaque campagne (D240), comme par le minuteur de la boîte.

## Application ouverte en même temps

Oui. La base est en WAL, une écriture attend l'autre 30 s au plus, et chaque traitement n'écrit que les lignes qu'il a touchées. Un verrou empêche l'interface et la campagne de chercher ou d'envoyer en même temps : l'interface répond « Campagne automatique en cours », la campagne attend 15 minutes au plus. Une seule campagne à la fois.
