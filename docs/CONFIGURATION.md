# Configuration

Toutes les variables se règlent dans le fichier `.env`, copié depuis `.env.example`. Une variable vide prend sa valeur par défaut. Les modifications valent au lancement suivant de l'application.

## Application

| Variable | Rôle | Défaut |
|---|---|---|
| `SECRET_KEY` | Clé de signature des cookies de session, 32 caractères au moins. Obligatoire : sans elle, l'application refuse de démarrer. Générer : `venv/bin/python -c "import secrets; print(secrets.token_urlsafe(48))"` | aucun |
| `CHASSEUR_DEV` | `true` : mode développement, la documentation de l'API (`/docs`, `/openapi.json`) est servie aux utilisateurs connectés ; sinon ces adresses répondent 404 (D266). | `false` |
| `COOKIE_SECURE` | `true` pour n'envoyer le cookie de session qu'en HTTPS (production), `false` en local. Le conteneur le met à `true` (compose.yaml), l'essai du portable à `false`. | `false` |
| `APP_URL` | Adresse de l'application vue de l'extérieur, en HTTPS : `https://<machine>.<tailnet>.ts.net` (`tailscale serve`). Sert de contact des notifications (VAPID) si `VAPID_SUJET` est vide. | vide |
| `VAPID_CLE_PRIVEE`, `VAPID_CLE_PUBLIQUE` | Clés des notifications push, données par `scripts/generer_cles_vapid.py`. Absentes : notifications coupées (Paramètres le dit). Les changer désabonne tous les appareils. | vide |
| `VAPID_SUJET` | Contact exigé par Apple dans chaque envoi : `mailto:...` ou `https://...`. | `APP_URL` |
| `PROXY_DE_CONFIANCE` | IP ou réseaux (séparés par des virgules) du seul proxy dont `X-Forwarded-For` et `X-Forwarded-Proto` sont crus. Vide : aucun en-tête de proxy n'est cru. Le conteneur y met la passerelle de son réseau (`CHASSEUR_PASSERELLE`, défaut `172.31.250.1`). | vide |
| `CODE_INVITATION` | Premier compte seulement : code de `/register` tant que la base n'a aucun compte ; ce compte devient administratrice. Ensuite, codes à usage unique créés dans Paramètres (sept jours), et celui-ci n'est plus jamais accepté. | vide |
| `FUSEAU_AFFICHAGE` | Fuseau d'affichage des dates (elles sont stockées en UTC). | `Europe/Paris` |

## Base et fichiers

| Variable | Rôle | Défaut |
|---|---|---|
| `DATABASE_URL` | Base SQLite, créée par `venv/bin/alembic upgrade head`. Chemin absolu : quatre barres obliques après `sqlite:`. Le fichier `.env.example` contient un chemin d'exemple, à remplacer ou à vider. | `DATA_DIR/chasseur_v2.db` |
| `DATA_DIR` | Dossier des données : base par défaut et pièces jointes. Chemin relatif : depuis la racine du projet. | `data/` |
| `UPLOADS_DIR` | Pièces jointes envoyées par les utilisateurs (CV...). | `DATA_DIR/uploads` |
| `LETTRES_PDF_DIR` | PDF des lettres de motivation générées (avant le ménage : `lettres_pdf/` à la racine, `scripts/deplacer_lettres_pdf.py` pour déplacer les fichiers). | `DATA_DIR/lettres_pdf` |
| `SAUVEGARDES_DIR` | Sauvegardes de la base faites par l'application : avant l'écriture d'un relevé, avant une migration, avant une restauration (D272). Les 14 dernières sont gardées ; celles d'avant migration ou restauration ne sont jamais supprimées. Dans le conteneur, un volume à part, imposé par `compose.yaml`. | `DATA_DIR/sauvegardes` |

La base, `UPLOADS_DIR` et `LETTRES_PDF_DIR` sont à sauvegarder ensemble. La base est en mode WAL (D213) : la copier application et campagne arrêtées, ou avec `sqlite3 data/chasseur_v2.db ".backup copie.db"`.

## Sources

| Variable | Rôle | Défaut |
|---|---|---|
| `FT_CLIENT_ID` | Identifiant de l'application sur francetravail.io (API Offres d'emploi v2). Nécessaire pour chercher des offres. | vide |
| `FT_CLIENT_SECRET` | Secret associé à `FT_CLIENT_ID`. | vide |
| `LBA_API_KEY` | Clé de l'API de La Bonne Alternance (api.apprentissage.beta.gouv.fr), mode alternance. | vide |
| `INSEE_API_KEY` | Clé de l'API Sirene 3.11 (portail-api.insee.fr), pour les entreprises à contacter. | vide |
| `RECHERCHE_BACKENDS` | Moteurs de recherche web (bibliothèque ddgs) essayés dans l'ordre pour trouver le site d'une entreprise, séparés par des virgules ; le suivant seulement si le précédent refuse ou ne trouve rien (D187). Noms : `brave`, `mojeek`, `duckduckgo`, `yahoo`, `yandex`, `google`. | `brave, mojeek, duckduckgo, yahoo, yandex` |
| `JOOBLE_API_KEY` | Clé de l'API de Jooble, source cochée dans le profil (D223). | vide |
| `JOOBLE_URL` | Adresse de l'API Jooble ; la clé y est ajoutée. | `https://jooble.org/api/` (pas `fr.jooble.org`, qui répond 403, D243) |
| `JOOBLE_LIEUX` | Lieux demandés à Jooble, séparés par des virgules (D246). Chaque lieu est essayé avec chaque mot-clé, dans la limite de 3 requêtes par mode et par recherche ; seules les offres placées en Île-de-France sont gardées (D244). « Île-de-France » ne ramène que des offres « France », sans commune. | `Paris` |
| `JOOBLE_PLAFOND_JOUR` | Requêtes Jooble par jour au plus, application et campagne confondues, remises à zéro à minuit UTC ; jamais plus de 100 (offre gratuite). | `80` |
| `GEOCODAGE_URL` | Service d'adresses qui situe les points de départ du profil (domicile, école), une fois à l'enregistrement (D220). Même format que l'API Adresse. | `https://api-adresse.data.gouv.fr/search/` |
| `PRIM_API_KEY` | Jeton PRIM (Île-de-France Mobilités) pour les temps de trajet en transports (D256) ; envoyé dans l'en-tête `apikey`, jamais journalisé. Vide : fonction désactivée, sans erreur. | vide |
| `PRIM_URL` | Calculateur d'itinéraires Navitia de PRIM. | `https://prim.iledefrance-mobilites.fr/marketplace/v2/navitia/journeys` |
| `PRIM_PLAFOND_JOUR` | Appels PRIM par jour au plus, remis à zéro à minuit UTC ; 4 par seconde au plus. | `500` |
| `NOMENCLATURE_NAF` | `NAFRev2` ou `NAF2025` pour forcer la nomenclature cherchée sur Sirene. Vide (conseillé) : NAF rév. 2 jusqu'au 31 décembre 2026, NAF 2025 à partir du 1er janvier 2027. | vide |

## IA locale

| Variable | Rôle | Défaut |
|---|---|---|
| `ANALYSE_IA` | Interrupteur général. `false` : aucun appel à l'IA, les offres restent sans note, la lettre et la validation des emails douteux se font à la main. | `true` |
| `IA_API` | `ollama` (API native) ou `openai` (serveur compatible OpenAI). | `ollama` |
| `IA_BASE_URL` | Adresse du serveur d'IA. Avec `openai`, terminer par `/v1`. | `http://localhost:11434` |
| `IA_API_KEY` | Clé, seulement si le serveur en demande une (Ollama : vide). | vide |
| `IA_MODELE_ANALYSE` | Modèle qui note les offres. | `ministral-3:3b` |
| `IA_MODELE_LETTRE` | Modèle qui rédige le paragraphe de la lettre. | `ministral-3:8b` |
| `IA_MODELE_EXTRACTION` | Modèle qui tranche les emails douteux. | `ministral-3:3b` |
| `IA_DELAI_S` | Attente maximale d'une réponse, en secondes, chargement du modèle compris. | `600` |
| `IA_LONGUEUR_DESCRIPTION` | Plafond de sécurité de la description d'une offre envoyée à l'IA : les deux appels de l'analyse lisent la description entière ; seul un texte plus long est coupé, et c'est journalisé (D193). La lettre lit toujours 2 000 caractères. | `20000` |
| `IA_VERSION_ANALYSE` | Prompt d'analyse des offres : `v2`, un appel d'extraction sans le profil puis un appel de jugement en un mot (D170), ou `v1`, un seul appel. | `v2` |
| `IA_NUM_CTX` | Contexte demandé à Ollama, en tokens, au moins, hors analyse des offres (lettre, emails) ; un prompt estimé plus long relève le contexte de son appel, jusqu'à 16 384 (D189). L'analyse des offres envoie 4 096 à ses deux appels, relevé pour l'offre seulement si son prompt estimé plus la réponse n'y tient pas, avec une ligne dans le journal (D194). | `8192` |
| `IA_KEEP_ALIVE` | Durée pendant laquelle Ollama garde le modèle chargé après un appel. | `10m` |
| `IA_REFLEXION` | Mode de réflexion des modèles qui en ont un. | `false` |

Sur une machine avec peu de mémoire, Ollama peut être limité à un modèle chargé à la fois : `sudo systemctl edit ollama`, puis ajouter `Environment="OLLAMA_MAX_LOADED_MODELS=1"` dans la section `[Service]`, et `sudo systemctl restart ollama`.

## Envoi des candidatures

| Variable | Rôle | Défaut |
|---|---|---|
| `CLE_CHIFFREMENT` | Clé Fernet qui chiffre les mots de passe SMTP des comptes d'envoi. Absente : l'application démarre, mais l'envoi de mails est désactivé. Ne plus la changer une fois des comptes enregistrés. Générer : `venv/bin/python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` | vide |
| `PLAFOND_ENVOIS_JOUR` | Mails envoyés au plus par utilisateur et par jour, tous lancements confondus. | `50` |
| `BOITE_BROUILLONS_GMAIL` | `true` : à chaque relevé de la boîte (horaire, ou « Actualiser la boîte »), un brouillon de réponse est déposé dans les Brouillons de Gmail pour chaque réponse qui en appelle une (positive, demande d'informations, redirection, pas encore répondue), dans le fil du mail reçu (In-Reply-To, References). Jamais envoyé ; jamais deux pour le même mail (date du dépôt en base, et recherche dans les Brouillons avant chaque dépôt). Seule écriture dans la boîte avec les libellés (D267). | `false` |
| `BOITE_LIBELLES_GMAIL` | `true` : le relevé horaire de la boîte range dans Gmail les mails rattachés nouveaux ou de catégorie changée (libellé `Chasseur/<Mode>/<Catégorie>`, archivage ; D250). Le premier rangement se fait à la main : `scripts/libelles_gmail.py --appliquer` ; annulation : `scripts/annuler_libelles_gmail.py`. | `false` |
| `DEBUG_SCRAPER` | `true` pour des journaux détaillés de la recherche d'emails. | `false` |

Chaque utilisateur configure son propre compte d'envoi (Gmail avec un mot de passe d'application, ou un serveur SMTP sur le port 465 ou 587) dans Paramètres. Les plafonds de chaque lancement se règlent par mode dans Paramètres, section Réglages avancés.

## Campagne automatique

Voir [CAMPAGNE.md](CAMPAGNE.md). Une valeur illisible empêche la campagne de démarrer.

| Variable | Rôle | Défaut |
|---|---|---|
| `CAMPAGNE_VALIDATION` | `interface` : rien n'est envoyé, la liste reste dans « Prêtes » ; `auto` : envoi sans attendre, jusqu'à `CAMPAGNE_HEURE_LIMITE`. `telegram` est refusé (D268). | `interface` |
| `CAMPAGNE_HEURE_LIMITE` | Validation `auto` : après cette heure, rien n'est envoyé. | `16:00` |
| `CAMPAGNE_HEURE_BUTOIR` | Sans connexion à internet, attendue jusqu'à cette heure (30 min au moins pour une coupure commencée peu avant ou après) ; ensuite, arrêt propre et message au retour. | `13:00` |
| `CAMPAGNE_DUREE_MAX_MODE` | Durée maximale de la recherche, en minutes, par mode et par campagne, quand la campagne part après `CAMPAGNE_HEURE_FIN_RECHERCHE` ; au bout, passage au mode suivant (D226). Remplace `CAMPAGNE_DUREE_MAX_MIN`, refusée. | `90` |
| `CAMPAGNE_HEURE_FIN_RECHERCHE` | Campagne de nuit (D258) : lancée avant cette heure, la recherche continue jusqu'à elle ou jusqu'à la cible (stage d'abord, au moins un tiers du temps restant pour le mode suivant). | `07:30` |
| `CAMPAGNE_ENTREPRISES_MAX_MODE` | Entreprises examinées au plus, par mode et par campagne, indépendamment du plafond d'entreprises du profil (D226). Remplace `CAMPAGNE_MAX_ENTREPRISES`, refusée. | `150` |
| `CAMPAGNE_OFFRES_DUREE_MAX` | Minutes accordées au plus, au début de chaque campagne, à la recherche et à l'analyse des offres de chaque mode (D249) ; le stage en a 10 et le job 20 au plus (D277), l'alternance ce réglage ; au bout, la campagne passe aux candidatures spontanées et le reste de l'analyse se fera à la campagne suivante. `0` : pas d'étape « offres ». | `30` |
| `CAMPAGNE_ENVOI_PARALLELE` | `oui` : un mode validé part tout de suite, dans un fil à part, pendant la préparation des modes suivants (un seul envoi à la fois, D230) ; `non` : les envois attendent la fin de toutes les préparations. | `oui` |

## Planificateur du conteneur

Planificateur unique (D274) : service `planificateur` de `compose.yaml`, ou `chasseur-planificateur.service` sur le portable (`docs/HEBERGEMENT.md`). Un tour par minute : relevé de la boîte tous les quarts d'heure de 7 h à 22 h, toutes les heures pleines sinon (D277 ; pendant la recherche de la nuit, un seul relevé vers 6 h 30, fait par la campagne) pour chaque compte qui a un compte d'envoi configuré ; recherche de la nuit et envoi programmé réglés **dans Paramètres, pour chaque mode** (plus de variable). `PLANIFICATEUR_CAMPAGNE`, `PLANIFICATEUR_CAMPAGNE_MODES` et `PLANIFICATEUR_CAMPAGNE_CIBLE` n'existent plus : renseignées, le planificateur refuse de démarrer (code 1) et dit de les retirer.

| Variable | Rôle | Défaut |
|---|---|---|
| `PROGRAMMATION_ACTIVE` | `non` : relevés seulement, ni recherche de la nuit ni envoi programmé (imposé par l'essai du conteneur sur le portable). | `oui` |
