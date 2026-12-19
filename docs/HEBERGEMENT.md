# Hébergement dans des conteneurs (D272)

Le Chasseur tourne sur une machine toujours allumée (la tour), dans Docker,
et n'est joignable que par Tailscale. Rien n'est ouvert sur Internet ni sur
le réseau local.

## Ce qui tourne

| Service | Rôle |
|---|---|
| `app` | L'application web : `uvicorn main:app`, **un seul processus**, sans rechargement. Au démarrage, migre la base si besoin, après une sauvegarde protégée. Port publié sur `127.0.0.1:5002` seulement. |
| `planificateur` | Un tour par minute (D274) : relevé de la boîte tous les quarts d'heure de 7 h à 22 h, toutes les heures pleines sinon (D277 ; pendant la recherche de la nuit, un seul relevé vers 6 h 30, fait par la campagne), pour chaque compte qui a un compte d'envoi configuré ; recherche de la nuit et envoi programmé réglés dans Paramètres ; notifications. Traitements de l'IA **l'un après l'autre, jamais en parallèle**. Le même programme tourne sur le portable (`chasseur-planificateur.service`). |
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
- `CODE_INVITATION` : seulement pour une installation sans base à
  reprendre (premier compte, qui devient administratrice) ; sinon vide ;
- `COOKIE_SECURE` : inutile, `compose.yaml` le met à `true` (l'accès passe
  par HTTPS) ;
- les clés des sources (France Travail, La Bonne Alternance, Sirene...) ;
- `DATA_DIR`, `DATABASE_URL`, `UPLOADS_DIR`, `LETTRES_PDF_DIR`,
  `SAUVEGARDES_DIR`, `IA_BASE_URL`, `PROXY_DE_CONFIANCE` : inutiles,
  `compose.yaml` les impose ;
- `CHASSEUR_SOUS_RESEAU` et `CHASSEUR_PASSERELLE` : seulement si la plage
  `172.31.250.0/24` est déjà prise sur la tour (`docker network ls`,
  `ip route`). La passerelle est le seul proxy cru par l'application : tout
  ce qui joint `127.0.0.1:5002` sur la tour, donc `tailscale serve`, arrive
  par elle, avec l'adresse Tailscale de l'appareil dans `X-Forwarded-For`
  (compteur d'échecs de connexion par appareil).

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

### 4. Construire, puis les modèles de l'IA

```bash
docker compose build
docker compose up -d ollama
docker compose exec ollama ollama pull ministral-3:3b    # une fois, environ 9 Go en tout
docker compose exec ollama ollama pull ministral-3:8b
```

**Ne pas lancer `app` avant l'étape 5** si la base vient du portable : au
premier démarrage, sans base, l'application en crée une **vide**.

### 5. Reprendre les données du portable

Sur le portable, application arrêtée et minuteurs coupés **pour de bon**
(sinon deux relevés lisent la même boîte et la base du portable continue
de vivre seule). La copie passe par l'API de sauvegarde de SQLite, puis en
`journal_mode=DELETE` : un seul fichier, lisible même sur un montage en
lecture seule.

```bash
systemctl --user disable --now chasseur-app.service chasseur-planificateur.service
mkdir -m 700 -p ~/transfert_chasseur
venv/bin/python -c "import sqlite3; s = sqlite3.connect('data/chasseur_v2.db'); d = sqlite3.connect('$HOME/transfert_chasseur/chasseur_v2.db'); s.backup(d); d.execute('PRAGMA journal_mode=DELETE'); d.close(); s.close()"
tar -C data -czf ~/transfert_chasseur/fichiers.tgz uploads lettres_pdf quotas \
    lba_recruteurs_idf.jsonl.gz lba_recruteurs_idf.json lba_sites_par_siren.json
```

Copier `~/transfert_chasseur` sur la tour (par exemple `scp -r` à travers
Tailscale), puis sur la tour, **avant tout démarrage de `app`** :

```bash
cd ~/chasseur
docker compose stop app planificateur 2>/dev/null
if docker compose run --rm --no-deps -v ~/transfert_chasseur:/import:ro,z --entrypoint python app \
       scripts/restaurer_base.py /import/chasseur_v2.db --appliquer \
   && docker compose run --rm --no-deps -v ~/transfert_chasseur:/import:ro,z --entrypoint tar app \
       -xzf /import/fichiers.tgz -C /donnees
then docker compose up -d
else echo "❌ Reprise échouée : application NON démarrée. Lire l'erreur ci-dessus."
fi
docker compose logs app | grep -i "base\|migration\|attention"
```

Le script dit combien de comptes il a repris ; au démarrage, le journal de
`app` redit le nombre de comptes. **« ATTENTION : la base n'a AUCUN
compte »** veut dire que la reprise n'a pas eu lieu : arrêter `app` et
`planificateur`, corriger, recommencer. L'application migre la base si
elle vient d'une version plus ancienne du code. Supprimer ensuite
`~/transfert_chasseur` des deux machines.

Installation neuve, sans base à reprendre : `docker compose up -d` ; le
journal affiche alors cet avertissement jusqu'à la première inscription.

```bash
docker compose ps        # app « healthy », planificateur et ollama « running »
docker compose logs -f app planificateur
```

### 6. Accès par Tailscale

```bash
sudo tailscale serve --bg 5002
tailscale serve status
```

L'application est alors à `https://<nom-de-la-tour>.<tailnet>.ts.net`, pour
les machines du tailnet seulement. Pour arrêter : `sudo tailscale serve reset`.

### 7. SELinux (Fedora) : `:z` sur les dossiers de l'hôte

Avec SELinux en mode Enforcing (`getenforce`), un conteneur ne lit pas un
dossier de l'hôte qui n'a pas l'étiquette des conteneurs : la base copiée
paraît absente (« unable to open database file »). D'où le `:z` sur chaque
dossier de l'hôte monté par `-v` (`~/transfert_chasseur`,
`~/sauvegardes_chasseur`) : Docker lui donne l'étiquette partagée
`container_file_t`, que les programmes de l'utilisateur lisent toujours.
Sans SELinux (Debian, Ubuntu), `:z` ne fait rien.

**Jamais `:z` sur un dossier système ou sur tout le dossier personnel** :
l'étiquette change pour de bon. Pour un dossier système lu seulement (les
modèles de l'Ollama du portable), `compose.portable.yaml` coupe plutôt
l'étiquetage pour ce seul service (`label=disable`).

Les volumes nommés (`donnees`, `sauvegardes`, `ollama`) n'en ont pas
besoin.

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

Ne jamais ranger le `.env` avec les sauvegardes (D291) : il contient
`CLE_CHIFFREMENT`, qui déchiffre les mots de passe des boîtes mail gardés
dans la base. Une sauvegarde et le `.env` réunis donnent accès aux boîtes :
garder le `.env` à part, sur un autre support.

Copier hors de la tour (à faire régulièrement : le volume est sur le même
disque que les données) :

```bash
mkdir -m 700 -p ~/sauvegardes_chasseur
docker compose run --rm --no-deps -v ~/sauvegardes_chasseur:/sortie:z --entrypoint sh app \
    -c 'cp -p /sauvegardes/*.db /sortie/'
```

Une sauvegarde complète prend aussi les fichiers (pièces jointes, lettres) :

```bash
docker compose run --rm --no-deps -v ~/sauvegardes_chasseur:/sortie:z --entrypoint tar app \
    -czf /sortie/fichiers_$(date +%Y%m%d).tgz -C /donnees uploads lettres_pdf
```

## Restaurer une sauvegarde

```bash
cd ~/chasseur
docker compose stop app planificateur
# 1. vérifier (lecture seule)
docker compose run --rm --no-deps --entrypoint python app \
    scripts/restaurer_base.py /sauvegardes/chasseur_v2_avant_boite_20261214-140001.db
# 2. remplacer la base, puis redémarrer seulement si c'est fait
if docker compose run --rm --no-deps --entrypoint python app \
       scripts/restaurer_base.py /sauvegardes/chasseur_v2_avant_boite_20261214-140001.db --appliquer
then docker compose up -d
else echo "❌ Restauration échouée : application NON redémarrée."
fi
```

La base remplacée est d'abord gardée (`..._avant_restauration_<date>.db`,
jamais supprimée) : une restauration se défait de la même façon. Le script
refuse si un relevé, une campagne ou un envoi tient encore un verrou, et
si un journal `-wal` non vide est à côté de la sauvegarde (il lit le
fichier en lecture seule immuable, sans ce journal).

## Droits des volumes

Un volume neuf reprend le propriétaire et les droits de l'image
(`chasseur`, 700). Si le démarrage s'arrête sur « appartient à
l'utilisateur ... pas à celui du conteneur » (volume créé par une autre
image, ou UID changé), le remettre à l'utilisateur du conteneur :

```bash
docker compose run --rm --no-deps --user root --entrypoint chown app -R "$(id -u):$(id -g)" /donnees /sauvegardes
```

## Mot de passe oublié

Choisi au clavier (saisi deux fois, sans écho, jamais en argument) ; la
base est d'abord sauvegardée dans `~/sauvegardes_chasseur` sur la tour :

```bash
cd ~/chasseur
mkdir -m 700 -p ~/sauvegardes_chasseur
docker compose run --rm --no-deps -v ~/sauvegardes_chasseur:/sortie:z --entrypoint python app \
    scripts/changer_mot_de_passe.py prenom@exemple.fr --dossier-sauvegarde /sortie
docker compose restart app     # remet à zéro le compteur d'échecs de connexion (en mémoire)
```

Pour un mot de passe temporaire tiré au hasard, à transmettre à quelqu'un :
`scripts/reinitialiser_mot_de_passe.py` de la même façon (sans le `-v`).

## Inviter quelqu'un

1. Dans **Paramètres, Invitations** (visible de l'administratrice seule,
   le premier compte) : « Créer un code d'invitation ». Le code n'est
   affiché qu'une fois : le copier. Il sert **une seule fois** et expire au
   bout de **sept jours** ; « Retirer » l'annule tant qu'il n'a pas servi.
2. Lui donner l'adresse Tailscale (la machine doit être partagée avec son
   compte Tailscale) et le code.
3. À l'inscription, une page l'avertit d'abord : ses données sont sur la
   tour, le mot de passe de sa boîte est chiffré avec une clé que
   l'administratrice détient, donc un mot de passe d'application seulement.
   La case « j'ai lu » est exigée par le serveur.

`CODE_INVITATION` du `.env` ne sert que pour le premier compte d'une base
vide ; dès qu'un compte existe, il n'est plus accepté.

Le relevé de son compte commence tout seul, à l'heure pleine qui suit la
configuration de son compte d'envoi dans Paramètres.

## Essai sur le portable

Avant la tour, tout s'essaie sur le portable, à côté de l'installation
habituelle : autre nom de projet (`chasseur-essai`), autres volumes, port
5012. `compose.portable.yaml` fait lire au service ollama les modèles déjà
téléchargés par l'Ollama du portable (lecture seule), et impose une boîte
lue seulement (ni brouillons ni libellés Gmail) et aucun envoi programmé
(`PROGRAMMATION_ACTIVE=non`).

Pendant l'essai, `chasseur-planificateur.service` du portable est arrêté : jamais deux
traitements de l'IA en même temps, jamais deux relevés de la même boîte.

> ⚠️ **Toujours finir l'essai par `dc down -v`** (« Fin de l'essai »
> ci-dessous). Une pile seulement arrêtée, ou laissée en marche, **redémarre
> seule au prochain démarrage du PC** (`restart: unless-stopped`), et
> `chasseur-planificateur.service`, lui aussi relancé au démarrage, **double alors les
> relevés** des mêmes boîtes. Vérifier après coup : `docker ps -a` ne doit
> plus montrer aucun `chasseur-essai-…`.

```bash
cd ~/Bureau/workspace/chasseur-conteneur
systemctl --user stop chasseur-planificateur.service
export COMPOSE_PROJECT_NAME=chasseur-essai CHASSEUR_PORT=5012 CHASSEUR_ENV=../chasseur/.env
alias dc='docker compose -f compose.yaml -f compose.portable.yaml'

# Copie de la base du portable (API de sauvegarde de SQLite, puis un seul
# fichier en journal_mode=DELETE), hors de data/
mkdir -m 700 -p ~/transfert_chasseur
../chasseur/venv/bin/python -c "import sqlite3; s = sqlite3.connect('../chasseur/data/chasseur_v2.db'); d = sqlite3.connect('$HOME/transfert_chasseur/chasseur_v2.db'); s.backup(d); d.execute('PRAGMA journal_mode=DELETE'); d.close(); s.close()"

# Image et IA d'abord ; l'application seulement si la base est reprise
dc build
dc up -d ollama
if dc run --rm --no-deps -v ~/transfert_chasseur:/import:ro,z --entrypoint python app \
       scripts/restaurer_base.py /import/chasseur_v2.db --appliquer
then dc up -d
else echo "❌ Restauration échouée : application NON démarrée."
fi
dc logs app | grep -i "base\|migration\|attention"
```

Le journal doit dire « Base : N compte(s). » ; « ATTENTION : la base n'a
AUCUN compte » veut dire que la restauration n'a pas eu lieu (`dc down -v`
et recommencer). Le `:z` est expliqué plus haut (« SELinux »).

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

Pour cette partie, relancer l'application avec le cookie réservé à HTTPS,
comme sur la tour : `COOKIE_SECURE=true dc up -d app`.

Depuis cette adresse (le téléphone sur le tailnet, par exemple) : connexion,
un enregistrement du profil, l'import du CV. Un refus « Requête refusée :
elle vient d'une autre page » voudrait dire que l'en-tête Host est réécrit
par le proxy. Fin : `sudo tailscale serve reset`.

### Fin de l'essai (obligatoire)

```bash
dc down -v                     # conteneurs et volumes d'essai : sinon la pile revient au démarrage du PC
docker ps -a | grep chasseur-essai || echo "pile d'essai supprimée"
rm -r ~/transfert_chasseur
systemctl --user start chasseur-planificateur.service
```

## Portable : application en service utilisateur (D275)

`chasseur-app.service` : uvicorn sur `127.0.0.1:5002`, un seul processus,
sans rechargement, relancé s'il tombe, limité à 1 Go (pic mesuré : 197 Mo).
Avec le linger (`loginctl enable-linger`), elle démarre avec le PC, sans
session ouverte, comme le planificateur. `tailscale serve --bg 5002` la sert
en HTTPS.

```bash
cd ~/Bureau/workspace/chasseur
cp deploy/systemd/chasseur-app.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now chasseur-app.service
journalctl --user -u chasseur-app -n 20
```

Après une mise à jour du code : `systemctl --user restart chasseur-app.service`.

## Portable : planificateur en service utilisateur (D274)

Le même planificateur que le conteneur, à la place de `chasseur-boite.timer`
et `chasseur-campagne.timer` : relevé de chaque compte tous les quarts d'heure de 7 h à 22 h et toutes les heures sinon (D277),
recherche de la nuit et envoi programmé (Paramètres), notifications. Il
tourne tant que le PC est allumé (avec le linger ; sans lui, tant que la
session est ouverte) (une mise en veille
suspend la recherche de la nuit et l'envoi ; rien n'est rattrapé hors de la
plage). **Écran rabattu = veille** : le 18 décembre 2026, l'écran rabattu à
16 h 02 a arrêté l'envoi jusqu'à 20 h 24 (D278). Pendant une plage d'envoi,
laisser l'écran ouvert, ou régler dans KDE (Configuration du système, Gestion
de l'énergie) « Lorsque l'écran est rabattu : ne rien faire » sur secteur. Le
planificateur note au journal chaque trou de plus de 5 min entre deux tours.
Les mails validés qui ne sont pas partis restent validés pour le jour d'envoi
suivant. Jamais en même temps que la pile de la tour sur la même base.

```bash
cd ~/Bureau/workspace/chasseur
systemctl --user disable --now chasseur-boite.timer chasseur-campagne.timer
rm -f ~/.config/systemd/user/chasseur-boite.{service,timer} ~/.config/systemd/user/chasseur-campagne.{service,timer}
cp deploy/systemd/chasseur-planificateur.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now chasseur-planificateur.service
journalctl --user -u chasseur-planificateur -f     # « démarré : un tour par minute… »
```

Code de sortie 1 au démarrage : d'anciennes variables `PLANIFICATEUR_CAMPAGNE*`
sont encore dans le `.env` ; les retirer, puis `systemctl --user restart
chasseur-planificateur.service`.

## Notifications sur le téléphone (D274)

Application installable (manifeste, service worker sans cache) et
notifications Web Push, iPhone d'abord (iOS 17 et plus). Il faut :

- les clés VAPID dans `.env` (`venv/bin/python scripts/generer_cles_vapid.py`,
  une fois ; les changer désabonne tous les appareils) ;
- l'adresse HTTPS de l'application dans `APP_URL` :
  `https://<machine>.<tailnet>.ts.net` ;
- l'application servie en HTTPS par `tailscale serve` (portable :
  `sudo tailscale serve --bg 5002` ; tour : le port publié de `app`).

Sur l'iPhone : ouvrir l'adresse dans Safari, Partager, « Sur l'écran
d'accueil », ouvrir le Chasseur **depuis son icône**, Paramètres,
« Activer les notifications sur cet appareil », puis « Envoyer une
notification d'essai ».
