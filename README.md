# flowmon (nom provisoire)

Monitoring des flux d'énergie et de matières d'une usine : entités (équipements, sources, pertes) reliées
par des flux colorés par ressource, mesures horaires stockées pour analyser les moyennes (semaine, mois, année)
et les coûts (heures pleines/creuses incluses). Une installation = une usine = une base, décrite par un fichier YAML.

## État actuel (POC, étape 1)

| Brique | Statut |
|---|---|
| Base PostgreSQL + TimescaleDB (`db/schema.sql`) | fait |
| Configuration d'usine (`config/usine_demo.yaml`) + validation + chargement en base | fait |
| Simulateur de mesures horaires cohérentes (33 flux) + prix horaires du marché | fait |
| Chaîne polystyrène (prémousseur, silo de stockage, formeuses) | fait |
| Prix des ressources : écran Prix (fixe, grille horaire, marché, période limitée, par livraison), versions datées, séries de prix | fait |
| API (FastAPI, lecture seule) : 30 routes, documentation interactive sur `/docs` | fait |
| Application web (`frontend/`) : diagramme de l'usine, filtres en arborescence, graphe en couches | fait (version 1) |
| Groupes de ressources, vue schématique, icônes, valeur en euros de l'électricité | fait (version 1.1) |
| Simulation en continu (« En direct » suit l'horloge, lancée par `flowmon serve --simulate`, éteinte par défaut) | fait |
| Comptes et authentification (inscription validée par un admin, rôles, sessions par cookie, CLI) | fait (backend ; écrans : voir plus bas) |
| Interface en anglais, français et italien (noms de l'usine traduits) | fait |
| Écran Coûts (facture, pleins de citerne, coût par équipement) | fait |
| Citerne de mazout : niveau par capteur, pleins détectés, prix demandé à chaque plein, recoupement niveau / débit (`NOTES_F.md`) | fait |
| Qualité des données, PWA installable | à faire (l'API de qualité est prête) |

## Prérequis (à installer une fois)

- **Docker Desktop** (fait tourner la base de données)
- **Python 3.11 à 3.14** (3.13 recommandé ; pas encore 3.15)
- **Node.js** (version LTS, 20.19 ou plus ; vérifier avec `node --version`) pour l'application web
- **Git**
- Un éditeur (VS Code) et, pour regarder dans la base, **DBeaver** (ou tout client PostgreSQL) — optionnel

## Démarrage

À la racine du projet :

```bash
docker compose up -d                       # démarre la base (schéma appliqué au 1er démarrage seulement)

# Environnement Python : voir ci-dessous (la commande dépend de ton système)

flowmon load-config config/usine_demo.yaml
flowmon create-user --email vous@exemple.be --role admin   # premier administrateur (mot de passe demandé sans écho)
flowmon simulate --days 90                 # historique de départ (facultatif : `flowmon serve --simulate` en crée 60 jours tout seul)
flowmon status

cd backend && pytest                       # 152 tests sans base ; 252 avec la base de test (voir « Tests de l'API »)
flowmon serve                              # API seule (simulation éteinte par défaut) sur http://127.0.0.1:8000 (documentation : /docs)
flowmon serve --simulate                   # API + simulation en continu (équivalent : FLOWMON_SIMULATION=on)
flowmon serve --no-auth                    # développement : sans connexion (tout est ouvert)
```

**Le schéma a changé depuis la première version** (silo, prix du marché, prix versionnés) : si ta base existait déjà,
repars de zéro (les données simulées se régénèrent, rien de précieux n'est perdu) :

```bash
docker compose down -v                     # supprime la base ET son volume
docker compose up -d
```

### Environnement Python (à faire avant les commandes `flowmon`)

Utilise **Python 3.11 à 3.14**. Python 3.15 est trop récent : certaines dépendances n'y ont pas encore de
version précompilée sous Windows (l'installation réclame alors les outils de compilation Visual C++).

Windows (PowerShell) :

```powershell
winget install Python.Python.3.13          # une seule fois, puis rouvrir PowerShell
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1                 # si bloqué : Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -e "backend[dev]"
```

macOS / Linux :

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e "backend[dev]"
```

`source` n'existe pas sous PowerShell, et `Activate.ps1` n'existe pas sous bash : ne mélange pas les deux.
Le terminal doit afficher `(.venv)` devant l'invite une fois l'environnement activé.

Si tu changes le mot de passe dans `.env` (voir `.env.example`), exporte aussi `DATABASE_URL` dans ton terminal.

## L'API

`flowmon serve` démarre l'API (lecture seule) sur http://127.0.0.1:8000 ; **http://127.0.0.1:8000/docs** liste toutes les routes
et permet de les essayer dans le navigateur. Après une mise à jour du dépôt, réinstalle les dépendances (FastAPI a été ajouté) :
`pip install -e "backend[dev]"`.

Conventions : préfixe `/api/v1` ; périodes en dates **locales** de l'usine, `from` inclus et `to` exclu (défaut : les 7 derniers jours de
données) ; `granularity` = hour, day, week, month ou year ; `format=csv` (séparateur `;`,
s'ouvre dans Excel) sur les routes de données.

| Écran | Routes |
|---|---|
| Socle | `/health`, `/site`, `/resources`, `/zones`, `/tree` (usine > zone > équipement), `/entities`, `/entities/{code}` |
| 1. Vue d'usine | `/graph` (graphe + valeurs d'une heure ; `level=zones` pour les flux entre zones), `/graph/hours` |
| 2. Équipement | `/entities/{code}/flows` (Input/Output d'un équipement sur une période, `format=csv`), `/entities/{code}/balance`, `/entities/{code}/series`, `/storage/{code}/level` |
| 3. Analyses | `/series`, `/totals`, `/stats/periods`, `/compare`, `/sankey`, `/losses`, `/efficiency` |
| 4. Coûts | `/costs/bill`, `/costs/by-entity`, `/tariffs`, `/tariffs/effective`, `/prices` |
| 4b. Prix | `/pricing/overview`, `/pricing/resources/{code}`, `/pricing/curve`, `/pricing/versions` (POST, PUT et DELETE : droit `finance.edit`), `/pricing/series` et `/pricing/series/{code}/values` |
| 6. Documentation | `/wiki/equipment/{code}` (GET lit, PUT écrit la fiche d'un équipement), `/wiki/config`, `/wiki/pages` (liste, `q=` recherche), `/wiki/pages/{id}`, `/wiki/pages/{id}/versions/{lang}` (+ `/auto`) |
| 5. Données | `/config`, `/config/loads`, `/sensors`, `/data-quality` |

Les filtres du diagramme (ressources, zones, équipements, pertes) se font dans le navigateur : `/graph` renvoie tout le graphe.

### Simulation en continu (« En direct »)

La simulation est **éteinte par défaut** : `flowmon serve` ne reçoit alors aucune donnée simulée. Avec `flowmon serve --simulate` (ou `FLOWMON_SIMULATION=on`), il lance aussi, en arrière-plan, le simulateur : au démarrage il **rattrape** toutes les heures manquantes depuis la dernière mesure (même après des semaines d'arrêt), puis il écrit
**une heure de plus à chaque heure pleine** (l'heure 14 h est écrite à 15 h 00 min 05 s). « En direct » affiche donc toujours la dernière heure terminée. L'usine démo est fermée la nuit et le dimanche :
des flux quasi nuls à ces heures-là sont normaux (fuites d'air et veille de la chaudière continuent).

- Lancer : `flowmon serve --simulate` ou `$env:FLOWMON_SIMULATION = "on"` (valeurs : `on`, `1`, `true`, `yes`, `oui` / `off`, `0`, `false`, `no`, `non` ; variable absente ou vide = éteinte ; autre valeur = erreur ; l'option l'emporte sur la variable). Simulation seule : `flowmon simulate --live`.
- Parties facultatives : `FLOWMON_SIMULATION_PARTS` ou `--simulate-parts` (liste séparée par des virgules : `computed` = flux calculés, `stocks` = niveaux / pleins / livraisons / jauges, `prices` = prix du marché ; absente ou vide = toutes ; `none` = aucune ; nom inconnu = erreur ; l'option l'emporte sur la variable ; sans effet si la simulation est éteinte). Les mesures des capteurs simulés sont toujours écrites ; une partie désactivée n'écrit aucune ligne (le flux reste sans valeur, jamais 0). Toute ligne simulée porte `origin = 'simulated'` (mesures, valeurs de capteurs, relevés d'index, prix, niveaux, pleins, livraisons, jauges).
- `--no-live` et `FLOWMON_LIVE` n'existent plus : l'option est refusée et la variable, si elle est encore présente (même dans un `.env`), empêche le démarrage avec un message qui renvoie à `FLOWMON_SIMULATION`.
- Fichiers : `--config` / `--sim-config` (ou `FLOWMON_CONFIG` / `FLOWMON_SIM_CONFIG`) ; par défaut `config/usine_demo.yaml` et `config/usine_demo.simulation.yaml`. Introuvables : l'API démarre sans simulation (avertissement).
- Base sans mesure : la simulation repart de 60 jours en arrière (`--days`). Plusieurs processus : un verrou PostgreSQL désigne un seul écrivain. État : bloc `live` de `GET /api/v1/site`.
- Les valeurs sont les mêmes que si on avait lancé `flowmon simulate` sur la même période (déterministe).

## Comptes et authentification

L'API exige une session (cookie `flowmon_session`) pour toutes les routes de données. Restent ouvertes : `GET /api/v1/health`, `POST /api/v1/auth/register`, `POST /api/v1/auth/login` (+ `logout`), `/docs`, `/openapi.json`.

- **Inscription libre, compte « en attente »** : un administrateur le valide (ou le refuse) dans l'administration ; pas de vérification d'e-mail. Freins : 5 demandes par heure et par adresse IP (429 `too_many_registrations`) et 50 comptes en attente au plus (503 `registrations_full` : un administrateur doit d'abord traiter la file).
- **Rôles** : `admin`, `manager`, `ouvrier`, `viewer`. `admin` gère les comptes ; `admin` et `manager` modifient la configuration (et lisent le contenu complet de `GET /config?full=true`) ; `ouvrier` ne voit **aucun euro** (ni l'écran Coûts, ni les montants sur le diagramme, ni les tarifs : le serveur retire ces champs) ; `viewer` lit tout, euros compris.
- **Mot de passe temporaire** : un admin (ou `flowmon reset-password --email ...`) en génère un, affiché une seule fois ; la personne doit le changer à sa connexion suivante.
- **Premier administrateur** : `flowmon create-user --email vous@exemple.be --role admin`. Autres commandes : `flowmon list-users`, `flowmon reset-password --email ...`.
- **Développement sans connexion** : `flowmon serve --no-auth` (ou `$env:FLOWMON_AUTH = "off"`). Les données sont alors ouvertes, mais pas la gestion des comptes (elle répond 403 ; les comptes se créent avec `flowmon create-user`) ; un avertissement s'affiche au démarrage. Ne jamais l'utiliser sur un serveur accessible par d'autres.
- Réglages : `FLOWMON_AUTH` (on/off), `FLOWMON_SESSION_HOURS` (168), `FLOWMON_COOKIE_SECURE=1` (cookie réservé à HTTPS : à activer dès qu'il y a HTTPS), `FLOWMON_CORS_ORIGINS`.
- Les requêtes qui modifient (POST/PATCH/DELETE) doivent porter `Content-Type: application/json`, même sans corps (sinon 415).

### Tests de l'API (base de test)

Les tests de l'API tournent sur une vraie base et **la vident** : utilise une base dédiée dont le nom finit par `_test`.

```powershell
docker compose exec db psql -U flowmon -d flowmon -c "CREATE DATABASE flowmon_test"
docker compose exec db psql -U flowmon -d flowmon_test -f /docker-entrypoint-initdb.d/10-schema.sql
$env:TEST_DATABASE_URL = "postgresql://flowmon:flowmon@127.0.0.1:5432/flowmon_test"
cd backend; pytest
```

## L'application web

Langues : l'interface existe en anglais, français et italien (sélecteur EN / FR / IT dans l'en-tête et dans le menu mobile). La langue
par défaut est celle du navigateur (si en/fr/it), sinon l'anglais ; le choix est mémorisé dans le navigateur (`flowmon.lang`) et, une fois
connecté, dans le compte. Les mots « Input » et « Output » sont les mêmes dans toutes les langues. Dans le fichier d'usine, `name` (et la
`description` d'un flux) peut être un texte ou `{ en: ..., fr: ..., it: ... }` ; l'API renvoie `name` et `names`.

Elle se trouve dans `frontend/` (React + TypeScript + Vite). Trois écrans de données (Usine, Couches, Coûts), un filtre commun aux deux premiers :

- **Usine** : le diagramme de toute l'usine (zones imbriquées, une flèche par flux, couleur = ressource, épaisseur = quantité
  de l'heure choisie). Molette ou boutons pour zoomer : de loin, seuls les noms restent ; plus près, les pastilles de
  valeurs ; tout près, les valeurs et unités sur chaque flèche. Clic sur le titre d'une zone : zoom sur la zone ; bouton
  « – » de la zone : la replier en un seul nœud (les flux sont alors additionnés) ; clic sur un équipement ou une flèche :
  panneau de détail (flux de l'heure, bilan des 7 jours, niveau du silo). Barre d'heure : jour, heure, pas à pas,
  lecture automatique, « En direct » (rafraîchi chaque minute).
- **Couches** : deux modes. **Par équipement** (Sankey) : Input à gauche, l'équipement au centre, Output à droite, pertes hachurées ; l'épaisseur est normalisée par ressource (non comparable entre ressources) ; survol = quantité, part, euros ; clic sur un voisin = recentrage ; tableau et CSV équivalents ; lien direct `#/couches?entity=chaudiere`. **Par ressource** : graphe empilé d'une ressource sur une période (24 h à 90 jours ou dates libres, pas heure/jour/semaine/mois).
  « Bilan » : ce qui est fourni au-dessus de zéro, ce qui est reçu en dessous ; « Consommation » ou « Production » seules.
  Tableau des totaux et export CSV.
- **Compte** : l'application demande de se connecter (sauf `flowmon serve --no-auth`). « Créer un compte » envoie une demande : le compte reste « en attente » tant
  qu'un administrateur ne l'a pas validé (pas de vérification d'e-mail). Une personne dont un administrateur a défini un mot de passe temporaire doit en choisir un nouveau
  avant d'accéder aux données. Le menu en haut à droite (sur téléphone : dans le menu ☰) montre le nom et le rôle, donne le choix de la langue (mémorisé sur le compte et
  prioritaire à la connexion), le changement de mot de passe et la déconnexion.
- **Administration** (`#/admin`, réservée au rôle administrateur) : demandes en attente (Approuver / Refuser), tous les utilisateurs (rôle, activer/désactiver,
  mot de passe temporaire affiché UNE seule fois, avec bouton Copier), description des rôles.
- **Filtres** (communs aux deux écrans) : « Zones et équipements » (menu à cases en arborescence usine > zone > équipement) ;
  « Ressources » (même principe, **groupé par famille** : Énergie, Fluides industriels, Eau, Matières : cocher ou décocher une
  famille en un clic) ; pertes ; thème clair/sombre/automatique. Les choix sont mémorisés dans le navigateur.
- **Vue schématique** (bouton « Schéma » de l'écran Usine) : le même diagramme, simplifié. Chaque équipement devient une grande
  vignette (grande icône, nom, petites icônes des ressources qui la traversent), seuls les flux actifs sont tracés, avec des
  flèches plus fines et sans valeurs sur les flèches. Les filtres, l'heure et le panneau de détail fonctionnent comme dans la
  vue détaillée.
- **Sur téléphone** (écran étroit, ou téléphone tenu en travers) : le menu est **rangé par défaut** derrière une barre très fine
  (bouton ☰, logo, nom de l'écran ; un point signale qu'un filtre est actif). Le bouton ouvre le menu en grand par-dessus le
  diagramme (écrans, filtres, heure, légende) ; il se referme avec la croix, en touchant le diagramme, avec Échap ou en
  changeant d'écran. Le diagramme s'ouvre en **vue schématique et verticale** (de haut en bas) ; les boutons d'affichage
  (sens, détail, euros) ont leur propre rangée sous la bande des euros. Un choix explicite (« Détaillé », « Horizontal »...)
  est mémorisé et remplace ce défaut ; sur ordinateur le défaut reste détaillé et horizontal.
- **Icônes** : chaque ressource et chaque équipement a une petite icône SVG (bibliothèque Lucide, installée avec `npm install`).
  Elles se règlent dans le fichier d'usine (voir « Ajouter ou retirer un équipement »).
- **Valeur en euros** (bouton « € » de l'écran Usine) : pour l'**électricité uniquement** pour l'instant. Les flèches et le
  panneau de détail montrent le montant de chaque flux au tarif du réseau de l'heure choisie ; la bande en haut du diagramme
  donne la **facture réelle** : achats au réseau moins injection, pour l'heure et pour la journée. Les montants par flux sont
  des valeurs au tarif du réseau (le solaire entre à 0 €, donc une sortie peut dépasser une entrée) ; seule la bande
  représente de l'argent réellement dépensé. Les autres ressources (mazout, polystyrène...) seront valorisées plus tard à
  partir de **commandes ou de livraisons saisies par commande** (quantité, prix) ; rien n'est stocké pour l'instant.

- **Coûts** (`#/couts`, sans filtre de zones) : période au choix (7, 30, 90 jours, mois en cours, dates). Trois repères (facture nette, moyenne par jour, plus gros poste), la facture par jour/semaine/mois empilée par ressource (l'injection du surplus solaire est un revenu, sous zéro), le tableau par ressource,
  et le coût de la consommation de chaque équipement (vue « consommation » : à ne pas additionner à la facture). Les heures sans tarif sont signalées, jamais comptées pour zéro. Export CSV de chaque bloc.
  Code : `features/costs/` (`model.ts` pur et testé, `CostCharts.tsx`, `CostsView.tsx`).

À lancer **dans deux terminaux** (l'API d'abord) :

```powershell
# terminal 1, à la racine, environnement Python activé
flowmon serve

# terminal 2
cd frontend
npm install          # une seule fois (et après chaque mise à jour du dépôt)
npm run dev          # http://localhost:5173
```

`npm run dev` relaie `/api` vers `http://127.0.0.1:8000` : pas de réglage CORS. Autre adresse d'API :
`$env:FLOWMON_API = "http://hote:8000"; npm run dev`. Autres commandes : `npm test` (164 tests, sans API ni navigateur),
`npm run build` (vérifie les types puis produit `frontend/dist`, à servir derrière le même nom de domaine que l'API).

La simulation est en continu : « En direct » suit l'heure réelle. L'usine démo est fermée la nuit et le dimanche : peu de flux à ces heures-là, c'est normal.

## Commandes

| Commande | Rôle |
|---|---|
| `flowmon check-config <fichier>` | valide un fichier d'usine (liste toutes les erreurs), sans toucher à la base |
| `flowmon load-config <fichier> [--dry-run]` | charge l'usine en base ; rechargeable à volonté ; `--dry-run` montre sans enregistrer |
| `flowmon simulate [--config ...] [--sim-config ...] [--days N] [--start AAAA-MM-JJ] [--end AAAA-MM-JJ] [--simulate-parts LISTE]` | écrit des mesures fictives et les prix horaires du marché (rejouable, mêmes valeurs pour la même heure) ; `--simulate-parts` (ou `FLOWMON_SIMULATION_PARTS`) écarte des parties facultatives (`computed`, `stocks`, `prices`, `none`) ; les deux fichiers sont facultatifs (défaut : ceux du dépôt) |
| `flowmon simulate --live [--days N] [--margin S] [--simulate-parts LISTE]` | simulation EN CONTINU au premier plan : rattrape le retard, puis écrit chaque nouvelle heure dès qu'elle est terminée ; Ctrl+C pour arrêter |
| `flowmon status` | résume le contenu de la base (configuration, mesures, prix du marché) |
| `flowmon purge-simulated [--project CODE] [--yes]` | supprime les données simulées d'une usine (mesures, relevés, prix, niveaux et livraisons de stock) ; SANS `--yes` : à blanc, affiche seulement ce qui serait supprimé ; refusée si la simulation en continu tourne ; le vrai (saisies, corrections, configuration, comptes) n'est jamais touché ; journalisée |
| `flowmon serve [--port N] [--simulate] [--simulate-parts LISTE] [--no-auth]` | démarre l'API (authentification active par défaut) ; la simulation en continu est éteinte par défaut, `--simulate` (ou `FLOWMON_SIMULATION=on`) la lance ; `--simulate-parts computed,stocks,prices` (ou `FLOWMON_SIMULATION_PARTS`) choisit ses parties facultatives |
| `flowmon create-user --email E [--name N] [--role R] [--password P]` | crée un compte actif (premier admin) ; mot de passe demandé sans écho si omis |
| `flowmon reset-password --email E` | mot de passe temporaire (à changer à la prochaine connexion) |
| `flowmon list-users` | liste les comptes |
| `flowmon load-docs [--project P] [--force] [--translate en,it]` | charge les pages de documentation livrées (`backend/flowmon/wiki_pages/`) ; ne remplace jamais un texte modifié dans l'application (sauf `--force`) ; `--translate` complète par DeepL |
| `flowmon deepl-check` | vérifie la clé DeepL (`DEEPL_KEY` du `.env`) : consommation et traduction d'essai |
| `cd frontend; npm run dev` | démarre l'application web sur http://localhost:5173 (l'API doit tourner) |

## Documentation livrée et traduction automatique

- Les pages de l'écran Documentation livrées avec l'application sont des fichiers Markdown : `backend/flowmon/wiki_pages/<slug>.<langue>.md` (en-tête `title`, `parent`, `order`), images dans `wiki_pages/img/`
  (`![légende](img:fichier.png)`), liens entre pages `[texte](wiki:slug)`. `flowmon load-docs` les charge (le conteneur API le fait à chaque démarrage). Un texte modifié dans l'application n'est jamais écrasé ; le rangement (parent, ordre) n'est fixé qu'à la création.
- DeepL : mettre `DEEPL_KEY=...` dans `.env` (ignoré par git ; clé gratuite = se termine par `:fx`), vérifier avec `flowmon deepl-check`. **Ne jamais** écrire la clé dans le dépôt ni dans une page.
- Après la mise à jour qui ajoute les images dans l'éditeur : `cd frontend; npm install` (dépendance `@tiptap/extension-image`).

## Ajouter ou retirer un équipement

1. Édite `config/usine_demo.yaml` : une entrée dans `entities`, ses flèches dans `flows`.
2. `flowmon check-config config/usine_demo.yaml`
3. `flowmon load-config config/usine_demo.yaml`

Retirer un équipement du fichier le **désactive** (il disparaît du diagramme) mais ses mesures restent en base.
Pour changer un prix, **ajoute un nouveau tarif** avec une nouvelle `valid_from` au lieu de modifier l'ancien :
l'historique reste valorisé au prix de l'époque.

### Groupes, icônes et euros (champs optionnels du fichier d'usine)

- **Groupe d'une ressource** = sa `category` (`energy`, `utility`, `water`, `material`). Une nouvelle catégorie crée
  automatiquement un nouveau groupe dans les menus (libellés dans les dictionnaires `frontend/src/i18n/*.ts`, clés `group.*`).
- **Icône** : `icon: zap` sur une ressource, `display: { icon: flame }` sur une entité. Les noms sont ceux de
  https://lucide.dev/icons ; ceux déjà utilisables sont listés dans `frontend/src/lib/icons.ts`. Pour en ajouter un :
  l'importer de `lucide-react` et l'ajouter à `ICONS` dans ce fichier. Un nom absent ou inconnu n'est pas une erreur : une
  icône par défaut est choisie d'après la catégorie (ressource) ou le type (entité).
- **Euros** : `valuation: tariff` sur une ressource (électricité et mazout aujourd'hui) affiche sa valeur en euros au tarif
  en vigueur. Sans cette ligne, aucun montant n'est affiché pour la ressource. Le prix du mazout n'est pas dans le fichier : il est
  demandé à chaque plein de la citerne (pop-up orange sur la vue Usine, ou liste dans Administration / Coûts), voir `NOTES_F.md`.
- `flowmon load-config` (et `flowmon serve`) applique tout seul les petites migrations de `db/migrations/` à une base existante :
  inutile de la recréer ni de perdre les mesures.

## Déploiement sur un serveur

`docker-compose.prod.yml` lance la base, l'API et l'interface web (derrière le nginx du serveur, qui gère domaine et HTTPS) : `cp env.prod.example .env`, adapter le mot de passe de la base,
puis `docker compose -f docker-compose.prod.yml up -d --build`. La simulation y est éteinte par défaut (`SIMULATION=off` dans `.env` ; `on` pour un site de démonstration ou d'essai seulement). Mode d'emploi complet (DNS, comptes de test, mise à jour, sauvegarde) : `DEPLOY.md`.

## Regarder dans la base

```bash
docker compose exec db psql -U flowmon -d flowmon
```

(ou DBeaver : hôte `localhost`, port `5432`, base/utilisateur `flowmon`, mot de passe `flowmon`.)

```sql
SELECT * FROM v_flow_latest;                               -- dernière mesure de chaque flèche
SELECT resource_code, round(sum(cost)::numeric, 2)         -- facture du site sur une semaine
  FROM v_site_bill WHERE ts >= '2026-10-12' AND ts < '2026-10-19' GROUP BY 1;
SELECT * FROM v_flow_period_stats WHERE period = 'week';   -- moyennes par semaine / mois / année
SELECT * FROM v_conversion_efficiency_daily;               -- rendement réel vs nominal, par jour
SELECT ts, level, capacity FROM v_storage_level            -- niveau calculé du silo de polystyrène
  WHERE entity_code = 'silo_pse' ORDER BY ts DESC LIMIT 24;
```

## Prix des ressources

Écran **Prix** (`#/prix`) : où chaque prix est défini, sa valeur, son historique. Aucune ressource n'est ciblée en dur : n'importe laquelle peut recevoir un prix.

- Un **prix** = une ligne (ressource + portée : toute l'usine, un équipement — les flux qui en sortent —, ou un flux précis ; coût ou revenu) faite de **versions datées** (table `tariff`).
- **Cinq rythmes** : `fixed` (une valeur), `schedule` (grille 24 h x 7 jours, plages nommées), `market` (série de prix x coefficient + supplément), `period` (entre deux dates), `delivery` (moyenne pondérée des pleins, dérivée par `storage.py`).
- On ne réécrit jamais le passé : changer un prix = ajouter une version à partir d'une date (la précédente saisie dans l'application se ferme ce jour-là). À portée égale, la version la plus récente couvrant l'heure l'emporte. Heure sans prix = trou (coût NULL), jamais zéro.
- Origine d'une version : `file` (YAML, non modifiable dans l'interface), `app` (saisie dans l'écran Prix, modifiable), `delivery`. Un tarif du YAML qui change = nouveau `valid_from`.
- **Séries de prix** (`price_series` + `price_hourly`) : créées et remplies dans l'application (un prix sur une période, ou liste collée), ou alimentées par un connecteur (ENTSO-E plus tard ; ramener les quarts d'heure à l'heure). Les prix du marché de la démo sont **simulés** (`prices:` dans `usine_demo.simulation.yaml`).
- L'ancienne comparaison de contrats (`scenario`) a été retirée ; un tarif YAML avec `scenario` est ignoré avec un avertissement. Codes réservés : `app_`, `plein_`, `achat_`.
- `backend/scripts/verify_costs.py` contrôle les calculs de coût sur une base de test (voir son en-tête).

## Organisation du dépôt

```
config/    usine_demo.yaml (l'usine), usine_demo.simulation.yaml (paramètres du simulateur)
db/        schema.sql (tables, hypertable, agrégat journalier, vues) ; migrations/ (scripts appliqués automatiquement aux bases existantes)
backend/   package Python `flowmon` (config, loader, simulateur, API, CLI) + tests + scripts/verify_costs.py
frontend/  application web React + TypeScript (Vite) : src/i18n (dictionnaires en/fr/it), src/features/factory (diagramme, vue schématique, bande des euros), src/features/layers (couches), src/lib/icons.ts (icônes et groupes)
```

## Choix de conception à connaître

- Les coûts ne sont jamais stockés : calculés à la lecture avec le tarif de l'heure locale (`v_flow_cost`).
- Un échange dans les deux sens = deux flux. Une perte = un flux vers une entité `sink`.
- Un stock (silo, cuve) est une entité `storage` : son niveau n'est pas mesuré, il est **calculé** (`v_storage_level`)
  à partir des entrées et sorties ; sans capteur de niveau il peut dériver, d'où `attributes.initial_level`.
- Le simulateur est propre à l'usine démo ; il disparaît quand les vrais capteurs arrivent.
- Le fuseau d'une usine se règle dans Paramètres (l'agrégat journalier est recréé) ; `schema.sql` contient `Europe/Brussels` par défaut. Sous TimescaleDB, ce changement n'est pas vérifié.

## À savoir

La partie TimescaleDB de `schema.sql` (hypertable, compression, agrégat journalier) n'a été vérifiée que
syntaxiquement : le reste (tables, vues, coûts, loader, simulateur) a été exécuté sur PostgreSQL 16.
Au premier `docker compose up`, regarde `docker compose logs db` ; en cas d'erreur sur l'agrégat, copie le message.
