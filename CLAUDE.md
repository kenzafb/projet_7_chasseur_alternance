# Chasseur : consignes pour une nouvelle session

## Le projet

Application web (FastAPI, SQLite, Alembic, Ollama) qui aide des étudiants
d'Île-de-France à chercher un **stage**, une **alternance** ou un **job** :
recherche d'offres (France Travail, La Bonne Alternance, Sirene), note par
une IA locale, lettres en PDF, suivi des candidatures, relevé de la boîte
mail. Plusieurs comptes sur invitation, un profil par mode, chacun ne voit
que ses données. Cap actuel : hébergement dans Docker sur une tour, accès
par Tailscale seulement (docs/HEBERGEMENT.md).

## Où lire avant d'agir

- `docs/DECISIONS.md` : toutes les décisions numérotées (Dnnn), la dernière
  en bas ; toute nouvelle décision s'y ajoute.
- `docs/AUDIT.md` : audit avant hébergement (D271), bloquants et sécurité.
- `docs/HEBERGEMENT.md` : conteneurs, tour, sauvegardes, restauration.
- `docs/CONFIGURATION.md` : variables d'environnement.

## Règles de travail

- Réponses en français, sans tirets cadratins ni esperluettes.
- Ne jamais toucher à `data/` ni à `.env` (une garde des tests échoue si
  `data/` change : ne jamais la modifier). Lecture seule de la base
  seulement, et seulement si on le demande.
- Ne jamais fusionner ni pousser : donner les commandes.
- Une branche à la fois, dans son worktree `../chasseur-<branche>` (venv :
  lien vers celui du dépôt principal, jamais commité).
- Tests sous `systemd-run --user --scope -q -p MemoryMax=2G`.
- Jamais deux traitements IA en parallèle (mémoire limitée).
- Mesurer au lieu d'estimer les performances.
- Tests compris dans chaque branche ; suite complète avant de rendre.

## Commandes de fusion (format habituel)

```bash
cd ~/Bureau/workspace/chasseur
systemctl --user stop chasseur-planificateur.service
pgrep -af "scripts/(campagne|boite|planificateur).py|uvicorn"
git merge --no-ff <branche> -m "Merge branch '<branche>'"
# s'il y a une migration : sauvegarde de la base dans ~/sauvegardes_chasseur
# par l'API de sauvegarde de SQLite, avant la ligne suivante
venv/bin/alembic upgrade head && venv/bin/alembic check
systemd-run --user --scope -q -p MemoryMax=2G venv/bin/python -m pytest -q -p no:cacheprovider && git push origin main; echo "code : $?"
rm ../chasseur-<branche>/venv && git worktree remove ../chasseur-<branche>
git branch -d <branche>
systemctl --user start chasseur-planificateur.service
```

Depuis D274, un seul service utilisateur (`chasseur-planificateur.service`)
remplace les minuteurs chasseur-boite et chasseur-campagne. L'envoi
programmé se règle dans Paramètres (désactivé par défaut). Dire quand
arrêter et relancer l'application.

## Pièges connus

- **Mémoire limitée** : un seul traitement IA à la fois (Ollama :
  `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`).
- **Application lancée à la main** sur le portable (pas de
  `chasseur.service`) : un seul processus uvicorn, jamais de `--workers`.
- **Sauvegardes** de la base faites à la main : `~/sauvegardes_chasseur`,
  toujours par l'API de sauvegarde de SQLite (jamais `cp` d'une base en WAL).
- **SELinux** (Fedora, Enforcing) : `:z` sur les dossiers de l'hôte montés
  dans un conteneur, jamais sur un dossier système (`label=disable` alors).
- Une copie par l'API de sauvegarde garde le mode WAL : la passer en
  `journal_mode=DELETE` avant de la monter en lecture seule.

## Étapes

- **En cours** : branche `automatisation` (D274) : notifications push
  (application installable, iPhone d'abord), envoi programmé par mode dans
  Paramètres, planificateur unique, service utilisateur sur le portable.
- **Étape suivante, à ne pas commencer avant** : revue complète de
  l'interface avant la tour, téléphone d'abord : pages trop chargées, textes
  trop longs, une information principale par écran, détails repliés.
