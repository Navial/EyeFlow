# DEPLOY.md : mettre flowmon sur un serveur (Docker Compose derrière le nginx du serveur)

Trois conteneurs (`docker-compose.prod.yml`) : **db** (PostgreSQL + TimescaleDB, aucun port publié), **api** (`flowmon serve` : API ; simulation en continu éteinte par défaut, voir « Simulation »)
et **web** (nginx : sert l'interface et relaie `/api` vers l'API ; publié seulement en local sur `127.0.0.1:8080`).
Le domaine et le HTTPS restent gérés par le **nginx du serveur**, qui redirige le domaine vers `127.0.0.1:8080`. Rien n'est changé aux ports 80/443 ni aux autres sites.

## Avant de commencer (une fois)

1. **Docker Compose** (si `docker compose version` échoue), pour ton utilisateur seulement :
   `mkdir -p ~/.docker/cli-plugins && curl -SL https://github.com/docker/compose/releases/latest/download/docker-compose-linux-x86_64 -o ~/.docker/cli-plugins/docker-compose && chmod +x ~/.docker/cli-plugins/docker-compose`
2. **DNS** : l'enregistrement `A` du domaine doit pointer vers l'IP du serveur (`getent hosts bepos.be`). Déjà fait pour `bepos.be`.
3. **Libérer le port de test** : `docker rm -f sleepy_moore`.
4. **Code sur le serveur** : `git clone <adresse du dépôt> flowmon && cd flowmon` (dépôt privé : jeton d'accès GitHub ou clé de déploiement).

## Configuration du nginx du serveur

Le site existe déjà (`/etc/nginx/sites-enabled/bepos.be`) : il gère le HTTPS (certbot) et redirige vers `http://127.0.0.1:8080`. **Rien à modifier** : l'application prend ce port
(`WEB_PORT=8080` dans le `.env`, après `docker rm -f sleepy_moore` qui l'occupait). Condition à garder : ce bloc doit envoyer `proxy_set_header X-Real-IP $remote_addr;`
(c'est le cas) : c'est la seule source de l'adresse réelle du visiteur pour l'API, car nginx écrase cet en-tête (contrairement à `X-Forwarded-For`, qu'un visiteur peut falsifier).

Pour un autre domaine ou un autre serveur : créer un site nginx dont le `location /` fait `proxy_pass http://127.0.0.1:<WEB_PORT>;` avec `Host`, `X-Real-IP $remote_addr` et
`X-Forwarded-Proto $scheme`, puis `sudo nginx -t && sudo systemctl reload nginx` et `sudo certbot --nginx -d <domaine>`.

## Premier démarrage

```bash
cp env.prod.example .env
nano .env        # POSTGRES_PASSWORD (openssl rand -hex 24), SIMULATION (on pour un site d'essai), comptes de test (voir plus bas)
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml logs -f api      # Ctrl+C pour quitter ; avec SIMULATION=on, attendre « rattrapage terminé » (une à deux secondes)
```

La première construction prend quelques minutes (installation des dépendances, compilation de l'interface). Au démarrage de l'API : chargement du fichier d'usine,
création des comptes de test (si demandé). La base reste vide de mesures tant que la simulation n'est pas allumée (voir ci-dessous).

## Simulation (éteinte par défaut)

La simulation en continu n'est **pas** lancée par défaut : sans elle, l'application ne contient que des données réelles, saisies ou importées. La variable `SIMULATION` du `.env`
(transmise à l'API sous le nom `FLOWMON_SIMULATION`) la commande : `off` (défaut, variable absente ou vide = off) ou `on`. Valeurs acceptées : `on`, `1`, `true`, `yes`, `oui` / `off`, `0`, `false`, `no`, `non` ;
toute autre valeur empêche l'API de démarrer (message dans les logs). L'ancienne variable `FLOWMON_LIVE` et l'option `--no-live` n'existent plus : si `FLOWMON_LIVE` est encore dans l'environnement,
l'API refuse de démarrer et renvoie vers `FLOWMON_SIMULATION`.

- **Site de démonstration / d'essai** (ex. bepos.be) : `SIMULATION=on` dans `.env`. Au démarrage l'API simule 60 jours d'historique (mesures, prix du marché, niveau et pleins de la citerne), puis une heure de plus à chaque heure pleine ; tout ce qui est écrit porte `origin = 'simulated'`.
- **Chez un client réel** : `SIMULATION=off`, jamais `on`.
- **Parties de la simulation** (sans effet si `SIMULATION=off`) : la variable `SIMULATION_PARTS` du `.env` (transmise sous le nom `FLOWMON_SIMULATION_PARTS`) choisit ce que la simulation écrit en plus des mesures
  de ses capteurs simulés (toujours écrites) : `computed` (flux calculés : pertes, rendement), `stocks` (niveaux, pleins, livraisons et jauges simulés), `prices` (prix du marché). Liste séparée par des virgules
  (casse et espaces ignorés) ; variable absente ou vide = toutes ; `none` = aucune ; un nom inconnu empêche l'API de démarrer. Ex. `SIMULATION_PARTS=stocks,prices`. Un flux qui n'a plus de valeur reste
  absent (jamais 0). Désactiver une partie n'efface rien de ce qui est déjà en base (voir `flowmon purge-simulated`).
- Un site déjà installé avant ce changement et qui doit garder sa simulation : ajouter `SIMULATION=on` dans son `.env` avant `up -d --build` (sinon elle s'arrête ; les valeurs déjà écrites restent, marquées `simulated`).
- Le fichier d'usine chargé au démarrage (`FLOWMON_CONFIG`) ne change pas.

Vérifier d'abord en local sur le serveur : `curl -s http://127.0.0.1:8080/api/v1/health` (réponse `"status":"ok"`), puis ouvrir `https://<domaine>`.

## Comptes

- **Essai rapide** : `SEED_TEST_USERS=1`, `TEST_USERS_PASSWORD=...`, `TEST_USERS_ADMINS=seb@example.com vic@example.com` dans `.env` créent ces administrateurs
  s'ils n'existent pas (relançable sans danger, un compte existant n'est jamais modifié). **Mot de passe connu = n'importe qui connaissant l'adresse du site
  peut entrer en administrateur** : acceptable pour un essai sur données fictives, jamais pour un vrai usage.
- **Vrai usage** : `SEED_TEST_USERS=0`, puis créer un administrateur avec un vrai mot de passe :
  `docker compose -f docker-compose.prod.yml exec api flowmon create-user --email vous@exemple.be --role admin` (le mot de passe est demandé sans écho),
  et désactiver ou supprimer les comptes de test dans la page Administration. Passer `SEED_TEST_USERS` à 0 ne supprime pas les comptes déjà créés.
- Les autres personnes s'inscrivent elles-mêmes (compte « en attente ») ; un administrateur les valide dans Administration.
- Lister : `docker compose -f docker-compose.prod.yml exec api flowmon list-users` ; mot de passe oublié : `... exec api flowmon reset-password --email ...`.

## Mise à jour

```bash
git pull
docker compose -f docker-compose.prod.yml up -d --build
```
Les données (volume `pgdata`) sont conservées ; les migrations de base s'appliquent toutes seules au démarrage. Le schéma complet (`db/schema.sql`) ne s'exécute qu'à la création
du volume : ne jamais faire `down -v` sur un serveur qui contient des données à garder.

## Recevoir les lectures de vrais capteurs

`POST /api/v1/ingest/readings` accepte les lectures avec un jeton (`Authorization: Bearer`), sans compte. Créer un jeton :
`docker compose -f docker-compose.prod.yml exec api flowmon ingest-token create --name "Collecteur atelier"` (affiché une seule fois ; `list`, `revoke N`).
Le nginx doit laisser passer les requêtes POST de cette route et l'en-tête `Authorization`. La limite de débit (60 appels / minute / jeton) est propre à chaque processus de l'API.
Sous TimescaleDB, la table `sensor_reading` devient une hypertable : à vérifier au premier déploiement (non testé hors PostgreSQL simple).

## Évaluation horaire (sources et alertes)

L'API recalcule chaque heure, pour chaque usine, les sources des dernières 48 h (bascule d'un capteur muet vers la source suivante) puis évalue les alertes. Allumée par défaut (`SCHEDULER=on`), `SCHEDULER=off` dans `.env` pour l'éteindre ; `SCHEDULER_HOURS` change la fenêtre. Un seul processus de l'API fait le travail (verrou en base). L'usine simulée est sautée tant que la simulation tourne (elle s'évalue elle-même).

## Sauvegarde (à programmer dès que les données comptent)

```bash
docker compose -f docker-compose.prod.yml exec -T db pg_dump -U flowmon flowmon | gzip > flowmon_$(date +%F).sql.gz
```
(à lancer chaque nuit avec `crontab -e`, et à copier hors du serveur). Restauration : `gunzip -c fichier.sql.gz | docker compose -f docker-compose.prod.yml exec -T db psql -U flowmon flowmon` sur une base vide.

## Bon à savoir

- **Projets (autres usines)** : chaque projet créé depuis l'interface est un schéma de la même base PostgreSQL (donc couvert par `pg_dump` ci-dessus) + un fichier YAML dans le volume `projects`
  (`/app/projects`), qui survit aux reconstructions. À sauvegarder aussi : `docker run --rm -v flowmon_projects:/p alpine tar czf - -C /p . > projects_$(date +%F).tgz`. Au démarrage, `flowmon load-config`
  relit les fichiers de tous les projets (un fichier modifié à la main est pris en compte). Les comptes sont communs à tous les projets.
- **Fichier d'usine modifié depuis l'interface** : l'API écrit dans `config/usine_demo.yaml` à l'intérieur du conteneur. Ces modifications survivent à un simple redémarrage mais sont
  **perdues à la prochaine reconstruction** (`--build` repart du fichier du dépôt). Pour un vrai client : monter le fichier d'usine depuis un dossier du serveur (volume) ou le versionner.
- **Adresse IP réelle** : le nginx du serveur envoie l'IP du visiteur (`X-Real-IP`), le conteneur web la transmet à l'API, et l'API s'y fie (`FORWARDED_ALLOW_IPS=*` dans le compose). Ne jamais publier le port 8000 de l'API ni ouvrir le port web hors de 127.0.0.1 :
  avec cette valeur, un visiteur qui l'atteindrait directement pourrait falsifier son adresse et contourner les limites de connexion et d'inscription.
- **Documentation** : les pages sont dans la base (schéma de chaque projet, donc couvertes par `pg_dump`). La recherche demande les extensions PostgreSQL `unaccent` et `pg_trgm` (livrées avec l'image officielle ; créées au démarrage par la migration 008, `CREATE EXTENSION` doit donc être permis à l'utilisateur de la base). La traduction automatique est facultative : mettre `DEEPL_KEY=...` dans `.env` (clé gratuite `...:fx` ou payante), puis `docker compose -f docker-compose.prod.yml up -d`. **Le texte des pages traduites est envoyé à DeepL** ; une clé gratuite peut conserver les textes (voir les conditions de DeepL). Sans clé, le bouton n'apparaît pas. **Pages livrées** : l'API exécute `flowmon load-docs` à chaque démarrage, pour toutes les usines (idempotent, un texte modifié dans l'application n'est jamais écrasé ; un échec n'empêche pas l'API de démarrer). **Images** : elles sont envoyées en JSON base64 (5 Mo au plus, ~7 Mo sur le réseau) : `client_max_body_size 8m;` est déjà dans `deploy/nginx.conf` (conteneur web), mais le **nginx du serveur** (bloc de `bepos.be`) doit AUSSI l'autoriser, sinon un envoi d'image échoue en 413 (défaut nginx : 1 Mo) ; recharger avec `sudo nginx -t && sudo systemctl reload nginx`. Vérifier la clé DeepL : `docker compose -f docker-compose.prod.yml exec api flowmon deepl-check`.
- **Logs** : `docker compose -f docker-compose.prod.yml logs -f api` (ou `web`, `db`). État : `docker compose -f docker-compose.prod.yml ps`.
- **Arrêt** : `docker compose -f docker-compose.prod.yml down` (données conservées). Reprise : `up -d`.
- **TimescaleDB** : `db/schema.sql` n'a jamais été exécuté ici sur une vraie TimescaleDB, seulement sur le Docker Desktop de Victor ; à la première mise en ligne, vérifier `docker compose ... logs db`
  (aucune erreur au premier démarrage) et que l'écran Coûts s'affiche.
- Les points « Avant le déploiement » de `CLAUDE.md` sont couverts ici : IP réelle (nginx du serveur + `FORWARDED_ALLOW_IPS`), cookie `Secure`, authentification toujours active, mot de passe de base dans `.env`,
  base non exposée. À faire soi-même : sauvegardes, et CORS inutile (même adresse pour l'interface et l'API). 
