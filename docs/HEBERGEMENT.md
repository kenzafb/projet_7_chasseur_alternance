# Hébergement dans des conteneurs (D272)

Le Chasseur tourne sur une machine toujours allumée (la tour), dans Docker,
et n'est joignable que par Tailscale. Rien n'est ouvert sur Internet ni sur
le réseau local.

## Ce qui tourne

| Service | Rôle |
|---|---|
| `app` | L'application web : `uvicorn main:app`, **un seul processus**, sans rechargement. Au démarrage, migre la base si besoin, après une sauvegarde protégée. Port publié sur `127.0.0.1:5002` seulement. |
| `planificateur` | Relevé de la boîte toutes les heures pleines, 24 h sur 24, pour chaque compte qui a un compte d'envoi configuré, **l'un après l'autre, jamais en parallèle**. Campagne désactivée par défaut (`PLANIFICATEUR_CAMPAGNE`, docs/CONFIGURATION.md). Remplace les minuteurs systemd. |
| `ollama` | L'IA, partagée par tous les comptes : un modèle chargé et une requête à la fois (`OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`). Aucun port publié. |

| Volume | Contenu |
|---|---|
| `donnees` (`/donnees`) | Base, pièces jointes, lettres PDF, verrous, quotas, export LBA. |
| `sauvegardes` (`/sauvegardes`) | Sauvegardes de la base faites par l'application, à part des données. |
| `ollama` | Modèles de l'IA. |

**Un seul processus `app`** : l'état des recherches en cours est en mémoire.
Jamais de `--workers`, jamais de `docker compose up --scale app=2`. Un
redémarrage du conteneur coupe les recherches en cours (ce qui est déjà en
base reste).

**Sauvegardes** : une avant chaque relevé qui écrit quelque chose, une avant
chaque migration, une avant chaque restauration. Les **14 dernières** sont
gardées ; celles d'avant migration ou restauration ne sont **jamais
supprimées**.

**Droits** : le conteneur tourne sous l'utilisateur `chasseur` (non root,
sans aucune capacité). Les volumes lui appartiennent, en droits 700 ; tout
fichier créé est en 600 (umask 077).

## Installer sur la tour

### 1. Docker et Tailscale

Docker Engine avec le greffon compose (https://docs.docker.com/engine/install/),
puis Tailscale (https://tailscale.com/download/linux) :

```bash
sudo tailscale up
```

Dans la console d'administration de Tailscale, activer **MagicDNS** et
**HTTPS Certificates** (DNS), nécessaires à `tailscale serve`.

### 2. Pare-feu : rien n'entre hors de Tailscale

Fedora (firewalld) :

```bash
sudo firewall-cmd --permanent --zone=trusted --add-interface=tailscale0
sudo firewall-cmd --set-default-zone=drop
sudo firewall-cmd --reload
sudo firewall-cmd --get-active-zones   # tailscale0 dans trusted, le reste dans drop
```

Debian ou Ubuntu (ufw) :

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow in on tailscale0
sudo ufw enable
```

SSH passe alors par Tailscale seulement (`ssh utilisateur@tour`). Docker
contourne ufw et firewalld pour les ports qu'il publie : c'est pourquoi
`compose.yaml` ne publie que sur `127.0.0.1`. **Ne jamais retirer ce
`127.0.0.1:`.**

Vérifier depuis une autre machine du réseau local, hors Tailscale :
`curl -m 5 http://<ip-locale-de-la-tour>:5002` doit échouer.

### 3. Code et configuration

```bash
git clone https://github.com/kenzafb/projet_7_chasseur_alternance.git ~/chasseur
cd ~/chasseur
cp .env.example .env
chmod 600 .env
```

Dans `.env` :

- `SECRET_KEY` : une nouvelle (`python3 -c "import secrets; print(secrets.token_urlsafe(48))"`) ;
- `CLE_CHIFFREMENT` : **la même que sur le portable** si la base en vient
  (sinon les mots de passe d'application enregistrés sont illisibles) ;
- `CODE_INVITATION` : vide sauf pendant une inscription ;
- `COOKIE_SECURE=true` (l'accès passe par HTTPS) ;
- les clés des sources (France Travail, La Bonne Alternance, Sirene...) ;
- `DATA_DIR`, `DATABASE_URL`, `UPLOADS_DIR`, `LETTRES_PDF_DIR`,
  `SAUVEGARDES_DIR`, `IA_BASE_URL` : inutiles, `compose.yaml` les impose.

Le `.env` n'entre jamais dans l'image (`.dockerignore`) : compose le passe
aux conteneurs au démarrage.

**Clé de chiffrement commune** : une seule `CLE_CHIFFREMENT` chiffre les
mots de passe d'application de tous les comptes. Qui administre la tour peut
les lire. Le dire aux personnes invitées, et leur demander un **mot de passe
d'application** Gmail, jamais leur vrai mot de passe.

Si l'utilisateur de la tour n'a pas l'UID 1000, l'indiquer dans `.env`
(compose le lit aussi pour construire l'image), pour que les dossiers de
l'hôte montés dans le conteneur (transfert, copie des sauvegardes) restent
à cet utilisateur :

```bash
echo "CHASSEUR_UID=$(id -u)" >> .env
echo "CHASSEUR_GID=$(id -g)" >> .env
```

### 4. Construire et lancer

```bash
docker compose up -d --build
docker compose ps        # app « healthy », planificateur et ollama « running »
docker compose logs -f app planificateur
```

Puis les modèles de l'IA (une fois, environ 9 Go) :

```bash
docker compose exec ollama ollama pull ministral-3:3b
docker compose exec ollama ollama pull ministral-3:8b
```

### 5. Accès par Tailscale

```bash
sudo tailscale serve --bg 5002
tailscale serve status
```

L'application est alors à `https://<nom-de-la-tour>.<tailnet>.ts.net`, pour
les machines du tailnet seulement. Pour arrêter : `sudo tailscale serve reset`.

### 6. Reprendre les données du portable

Sur le portable, application arrêtée et minuteurs coupés **pour de bon**
(sinon deux relevés lisent la même boîte et la base du portable continue
de vivre seule) :

```bash
systemctl --user disable --now chasseur-boite.timer chasseur-campagne.timer
mkdir -m 700 -p ~/transfert_chasseur
venv/bin/python -c "import sqlite3; s = sqlite3.connect('data/chasseur_v2.db'); d = sqlite3.connect('$HOME/transfert_chasseur/chasseur_v2.db'); s.backup(d); d.close(); s.close()"
tar -C data -czf ~/transfert_chasseur/fichiers.tgz uploads lettres_pdf quotas \
    lba_recruteurs_idf.jsonl.gz lba_recruteurs_idf.json lba_sites_par_siren.json
```

Copier `~/transfert_chasseur` sur la tour (par exemple `scp -r` à travers
Tailscale), puis sur la tour :

```bash
cd ~/chasseur
docker compose stop app planificateur
docker compose run --rm --no-deps -v ~/transfert_chasseur:/import:ro --entrypoint python app \
    scripts/restaurer_base.py /import/chasseur_v2.db --appliquer
docker compose run --rm --no-deps -v ~/transfert_chasseur:/import:ro --entrypoint tar app \
    -xzf /import/fichiers.tgz -C /donnees
docker compose up -d
```

Au démarrage, l'application migre la base si elle vient d'une version plus
ancienne du code. Supprimer ensuite `~/transfert_chasseur` des deux machines.

## Mettre à jour

```bash
cd ~/chasseur
git pull
docker compose up -d --build
docker compose logs app | grep -i "migration\|base"
```

Le planificateur reçoit SIGTERM et laisse deux minutes à une campagne en
cours pour s'arrêter proprement. S'il y a une migration, l'application fait
d'abord une sauvegarde protégée (`..._avant_migration_<ancienne>_<date>.db`).

Mettre à jour l'image d'Ollama : changer son étiquette dans `compose.yaml`,
puis `docker compose pull ollama && docker compose up -d ollama`.

## Sauvegardes

Lister :

```bash
docker compose exec app ls -l /sauvegardes
```

Copier hors de la tour (à faire régulièrement : le volume est sur le même
disque que les données) :

```bash
mkdir -m 700 -p ~/sauvegardes_chasseur
docker compose run --rm --no-deps -v ~/sauvegardes_chasseur:/sortie --entrypoint sh app \
    -c 'cp -p /sauvegardes/*.db /sortie/'
```

Une sauvegarde complète prend aussi les fichiers (pièces jointes, lettres) :

```bash
docker compose run --rm --no-deps -v ~/sauvegardes_chasseur:/sortie --entrypoint tar app \
    -czf /sortie/fichiers_$(date +%Y%m%d).tgz -C /donnees uploads lettres_pdf
```

## Restaurer une sauvegarde

```bash
cd ~/chasseur
docker compose stop app planificateur
# 1. vérifier (lecture seule)
docker compose run --rm --no-deps --entrypoint python app \
    scripts/restaurer_base.py /sauvegardes/chasseur_v2_avant_boite_20261214-140001.db
# 2. remplacer la base
docker compose run --rm --no-deps --entrypoint python app \
    scripts/restaurer_base.py /sauvegardes/chasseur_v2_avant_boite_20261214-140001.db --appliquer
docker compose up -d
```

La base remplacée est d'abord gardée (`..._avant_restauration_<date>.db`,
jamais supprimée) : une restauration se défait de la même façon. Le script
refuse si un relevé, une campagne ou un envoi tient encore un verrou.

## Droits des volumes

Un volume neuf reprend le propriétaire et les droits de l'image
(`chasseur`, 700). Si le démarrage s'arrête sur « appartient à
l'utilisateur ... pas à celui du conteneur » (volume créé par une autre
image, ou UID changé), le remettre à l'utilisateur du conteneur :

```bash
docker compose run --rm --no-deps --user root --entrypoint chown app -R "$(id -u):$(id -g)" /donnees /sauvegardes
```

## Inviter quelqu'un

1. Mettre un `CODE_INVITATION` dans `.env`, puis `docker compose up -d app`.
2. Lui donner l'adresse Tailscale (la machine doit être partagée avec son
   compte Tailscale) et le code.
3. Après son inscription, vider `CODE_INVITATION` et refaire
   `docker compose up -d app` : sinon le code reste valable pour d'autres
   comptes.

Le relevé de son compte commence tout seul, à l'heure pleine qui suit la
configuration de son compte d'envoi dans Paramètres.

## Essai sur le portable

Avant la tour, tout s'essaie sur le portable, à côté de l'installation
habituelle : autre nom de projet (`chasseur-essai`), autres volumes, port
5012. `compose.portable.yaml` fait lire au service ollama les modèles déjà
téléchargés par l'Ollama du portable (lecture seule), et impose une boîte
lue seulement (ni brouillons ni libellés Gmail) et aucune campagne.

Pendant l'essai, `chasseur-boite.timer` du portable est arrêté : jamais deux
traitements de l'IA en même temps, jamais deux relevés de la même boîte.

```bash
cd ~/Bureau/workspace/chasseur-conteneur
systemctl --user stop chasseur-boite.timer
export COMPOSE_PROJECT_NAME=chasseur-essai CHASSEUR_PORT=5012 CHASSEUR_ENV=../chasseur/.env
alias dc='docker compose -f compose.yaml -f compose.portable.yaml'

# Copie de la base du portable (API de sauvegarde de SQLite), hors de data/
mkdir -m 700 -p ~/transfert_chasseur
../chasseur/venv/bin/python -c "import sqlite3; s = sqlite3.connect('../chasseur/data/chasseur_v2.db'); d = sqlite3.connect('$HOME/transfert_chasseur/chasseur_v2.db'); s.backup(d); d.close(); s.close()"

dc up -d --build
dc stop app planificateur
dc run --rm --no-deps -v ~/transfert_chasseur:/import:ro --entrypoint python app \
    scripts/restaurer_base.py /import/chasseur_v2.db --appliquer
dc up -d
dc logs app | grep -i "base\|migration"
```

Puis sur http://127.0.0.1:5012 : connexion, « Actualiser la boîte », une
recherche courte, une lettre en PDF, l'import du CV. À l'heure pleine
suivante, `dc logs planificateur` montre le relevé des comptes configurés.

### Par Tailscale

```bash
sudo dnf install -y tailscale && sudo systemctl enable --now tailscaled
sudo tailscale up
sudo tailscale serve --bg 5012
tailscale serve status        # donne l'adresse https://<portable>.<tailnet>.ts.net
```

Depuis cette adresse (le téléphone sur le tailnet, par exemple) : connexion,
un enregistrement du profil, l'import du CV. Un refus « Requête refusée :
elle vient d'une autre page » voudrait dire que l'en-tête Host est réécrit
par le proxy. Fin : `sudo tailscale serve reset`.

### Fin de l'essai

```bash
dc down -v                     # conteneurs et volumes d'essai
rm -r ~/transfert_chasseur
systemctl --user start chasseur-boite.timer
```
