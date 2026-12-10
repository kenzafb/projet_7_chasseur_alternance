# Audit avant hébergement (10/12/2026, lecture seule, D271)

Objet : ce qui empêche de passer d'une application lancée à la main pour une
personne à un conteneur multi-utilisateur, joint par Tailscale seulement.
Lecture du code uniquement : rien n'est corrigé ici. Telegram est déjà
retiré (D268) et n'est pas audité.

Priorités :
- **B** : bloque le conteneur ou le multi-utilisateur, à traiter dans la branche conteneur ;
- **S** : sécurité, à traiter avant d'ouvrir à d'autres personnes ;
- **N** : à noter, sans urgence.

## Ce qui est déjà solide

- **Isolement des données en base** : toutes les tables portent `user_id`, sauf `users` et `domaines_mx` (cache DNS commun, sans donnée personnelle). Chaque routeur privé exige une session (`routes.commun.routeur_prive`). Les tests appellent toutes les routes avec un second compte (`test_isolation_toutes_routes`) et tiennent l'inventaire des routes protégées (`test_routes_protegees`).
- **Fichiers** : pièces jointes et lettres PDF rangées dans `user_<id>/`. Chemins relus par `_chemin_sous` (pas de sortie du dossier). Une pièce jointe n'est servie que si elle figure dans le profil de la personne connectée, et le chemin n'est jamais saisi par le client.
- **Authentification** : argon2, temps constant pour un email inconnu, cinq échecs par email et IP en quinze minutes, inscription sur code d'invitation comparé à temps constant. Session signée de 14 jours, avec une empreinte du mot de passe : changer le mot de passe ferme toutes les sessions. Mot de passe temporaire obligatoire à changer (D123).
- **CSRF** : SameSite=Lax, plus le contrôle Origin/Referer de toute requête non sûre (D134). Déconnexion en POST.
- **Contenu des mails reçus** : tout passe par `esc()` avant `innerHTML` ; un lien d'action n'est rendu cliquable que s'il est en `http(s)`, avec `rel="noopener noreferrer"`. Jinja échappe les gabarits.
- **PDF** : texte échappé, `url_fetcher` qui refuse toute ressource (ni fichier local ni réseau).
- **SMTP et import de CV** : hôtes locaux et privés refusés (protection SSRF).
- **Secrets en base** : mot de passe SMTP/IMAP chiffré (Fernet, `CLE_CHIFFREMENT`) ; l'application démarre sans la clé, mais l'envoi est coupé.
- **SQLite partagé entre processus** : WAL, `busy_timeout`, verrous `flock` entre l'application, le relevé et la campagne (D213).

## Bloquants pour le conteneur (B)

1. **Le relevé planifié ne traite qu'un compte.** `chasseur-boite.service` lance `scripts/boite.py --utilisateur 1 --appliquer`, et la campagne fait de même (`--utilisateur 1`). Le planificateur interne doit parcourir les comptes qui ont un compte d'envoi configuré, l'un après l'autre (verrou `boite_<id>` par compte, déjà en place). Une erreur sur un compte ne doit pas arrêter les autres.
2. **Unités systemd et chemins `%h/Bureau/workspace/chasseur`** : à remplacer par le planificateur interne. Le relevé aujourd'hui se fait toutes les heures, avec sauvegarde, `MemoryMax=2G` et `Nice=10`.
3. **Sauvegardes avant écriture dans `DATA_DIR/sauvegardes`** (`boite/lancement.sauvegarder_base`), une par relevé qui écrit quelque chose. Elles ne sont jamais supprimées : avec plusieurs comptes relevés chaque heure, le volume `data/` grossit sans fin. Il faut une rotation (garder les N dernières). Les sauvegardes manuelles restent dans `~/sauvegardes_chasseur`, hors du volume.
4. **États des tâches en mémoire** (`shared/pipelines.py`) : un seul processus uvicorn est possible (pas de `--workers`). Un redémarrage du conteneur coupe les recherches en cours. À documenter dans HEBERGEMENT.md : un seul processus, `restart: unless-stopped`.
5. **Dépendances système de l'image** : Pango et Cairo pour WeasyPrint, `pdftotext` (poppler-utils) pour l'import de CV, une police Carlito pour les lettres. `nmcli` est absent d'un conteneur, mais `shared/reseau._etat_systeme` renvoie déjà "" ; seul le message de coupure perd un détail.
6. **Adresse de l'IA** : `IA_BASE_URL` vaut `localhost:11434` par défaut, alors qu'il faudra `http://ollama:11434` dans compose. L'IA est partagée par tous les comptes : deux relevés ou analyses en même temps se mettent en file. À mesurer sur la tour avant d'ouvrir à plusieurs.
7. **Lancement** : `main.py` lancé directement écoute sur `0.0.0.0` avec `reload=True`. Dans l'image, lancer `uvicorn main:app --host 0.0.0.0 --port 5002`, sans reload, et publier le port sur `127.0.0.1` seulement (compose).

## Sécurité avant d'ouvrir à d'autres personnes (S)

1. **Derrière un proxy (Tailscale Serve, HTTPS)** :
   - **Contrôle d'origine** : `ControleOrigine` compare Origin à l'en-tête Host. Si le proxy réécrit Host, tous les POST seront refusés en 403. À tester sur le portable, au moment de la branche conteneur.
   - **IP vue par l'application** : sans `--proxy-headers` et `--forwarded-allow-ips`, l'IP vue est celle du proxy. Le compteur d'échecs devient alors « par email » seulement, pour tout le monde. C'est acceptable sur Tailscale, mais il faut le savoir.
   - **Cookie de session** : `COOKIE_SECURE` vaut `false` par défaut, il faut le mettre à `true` dès que l'accès est en HTTPS.
2. **Pas d'en-têtes de sécurité** : ni `Content-Security-Policy`, ni `X-Frame-Options` / `frame-ancestors`, ni `X-Content-Type-Options: nosniff`. Le risque est faible sur Tailscale ; un petit middleware suffit (CSP `default-src 'self'`, à vérifier contre les styles en ligne des gabarits).
3. **Pièces jointes reconnues par l'extension `.pdf` seulement**, sans vérification de l'en-tête `%PDF-`. Elles sont servies en `application/pdf`, donc pas d'exécution dans la page, mais un fichier quelconque peut être joint aux candidatures envoyées. Vérifier les premiers octets.
4. **Une seule clé `CLE_CHIFFREMENT` pour tous les comptes**, dans le fichier d'environnement : qui administre la tour peut lire les mots de passe d'application Gmail de tous les comptes. C'est inévitable pour un relevé automatique ; à dire clairement aux personnes invitées, et à leur demander un mot de passe d'application, jamais leur vrai mot de passe.
5. **Sessions sans révocation côté serveur** : la déconnexion efface le cookie du navigateur, mais un cookie copié reste valable 14 jours, sauf changement de mot de passe ou de `SECRET_KEY`. C'est acceptable ; une durée plus courte peut se régler.
6. **Code d'invitation unique et durable** : qui le connaît peut créer autant de comptes qu'il veut. Le retirer du fichier d'environnement après les inscriptions, ou en changer à chaque invitation.
7. **Sauvegardes et base en clair dans le volume** : CV, lettres, mails reçus. Le volume doit appartenir à l'utilisateur non root du conteneur, en droits 700. Les sauvegardes manuelles doivent garder les mêmes droits.

## À noter (N)

- **Quotas journaliers des API externes** (Jooble, PRIM) : ils sont **communs à tous les comptes** (`DATA_DIR/quotas/<source>.json`). Un compte qui lance beaucoup de recherches épuise le quota des autres. Un partage par compte est à prévoir quand il y aura plusieurs personnes actives.
- **Plafond d'envois** : par compte (`PLAFOND_ENVOIS_JOUR`), il est correct.
- **Documentation de l'API** (`/docs`) : réservée aux sessions et à `CHASSEUR_DEV`. À laisser éteinte dans le conteneur.
- **Compteur d'échecs de connexion en mémoire** : il est remis à zéro à chaque redémarrage du conteneur.

## Ordre proposé dans la branche conteneur

1. Dockerfile : utilisateur non root, paquets système du point B5, pas de `.env` dans l'image.
2. Compose : service application et service Ollama, volume `data/`, port sur `127.0.0.1`, fichier d'environnement.
3. Planificateur interne : relevé horaire de tous les comptes configurés, rotation des sauvegardes (B1 à B3).
4. Derrière Tailscale : Host et Origin, `COOKIE_SECURE`, en-têtes de proxy (S1), puis en-têtes de sécurité (S2).
5. HEBERGEMENT.md : sauvegardes, clé de chiffrement, code d'invitation, un seul processus, test sur le portable.

Les points S3 (en-tête `%PDF-`) et N (quotas par compte) peuvent attendre une petite branche après le conteneur.
