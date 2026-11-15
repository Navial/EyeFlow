---
title: Guide technique
order: 30
---
Pour lancer flowmon sur son poste, le mettre en ligne, et savoir à quoi servent ses commandes. Les commandes sont données pour **PowerShell (Windows)** ; sous macOS ou Linux, seules l'activation de l'environnement Python et la forme des chemins changent.

> **À savoir.** flowmon se compose de quatre morceaux : une **base de données** (PostgreSQL + TimescaleDB, dans Docker), une **API** (Python, FastAPI), une **application web** (React) et un **simulateur** de mesures, lancé avec l'API.

## 1. Ce qu'il faut installer (une fois)

- **Docker Desktop** : fait tourner la base de données.
- **Python 3.11 à 3.14** (3.13 recommandé ; pas encore 3.15).
- **Node.js** LTS (20.19 ou plus) : `node --version` pour vérifier.
- **Git**, et un éditeur (VS Code).

## 2. Lancer l'application en local

À la racine du projet.

```powershell
docker compose up -d                          # la base (schéma appliqué au 1er démarrage)
py -3.13 -m venv .venv                        # une seule fois
.venv\Scripts\Activate.ps1                    # « (.venv) » doit apparaître devant l'invite
pip install -e "backend[dev]"                 # une seule fois (et si les dépendances changent)

flowmon load-config config/usine_demo.yaml    # charge l'usine en base
flowmon create-user --email vous@exemple.be --role admin   # premier administrateur
flowmon serve                                 # API + simulation sur http://127.0.0.1:8000
```

Dans un **second terminal** :

```powershell
cd frontend
npm install                                   # une fois, puis après chaque mise à jour du dépôt
npm run dev                                   # l'application sur http://localhost:5173
```

> **Astuce.** `flowmon serve --no-auth` démarre sans connexion : pratique en développement, **jamais** sur un serveur. Le premier lancement simule 60 jours d'historique tout seul.

Repartir de zéro (la base seulement ; les données fictives se régénèrent) :

```powershell
docker compose down -v        # efface la base ET son volume
docker compose up -d
```

## 3. Les commandes `flowmon`

| Commande | Rôle |
|---|---|
| `flowmon check-config <fichier>` | valide un fichier d'usine, sans toucher à la base |
| `flowmon load-config <fichier>` | charge l'usine en base (rechargeable ; `--dry-run` pour simuler) |
| `flowmon simulate --days N` | écrit des mesures fictives et des prix de marché |
| `flowmon simulate --live` | simulation en continu au premier plan |
| `flowmon status` | résume le contenu de la base |
| `flowmon serve` | démarre l'API (authentification active) et la simulation |
| `flowmon create-user --email E --role R` | crée un compte actif ; le mot de passe est demandé sans écho |
| `flowmon reset-password --email E` | génère un mot de passe temporaire |
| `flowmon list-users` | liste les comptes |
| `flowmon load-docs` | charge les pages de documentation livrées (ne remplace jamais un texte modifié) |
| `flowmon deepl-check` | vérifie la clé DeepL : consommation et traduction d'essai |

Options utiles de `serve` : `--port N`, `--no-live` (sans simulation), `--no-auth` (développement). L'API documente ses routes sur `http://127.0.0.1:8000/docs`.

## 4. Tests

```powershell
cd backend ; pytest                           # tests de l'API
cd frontend ; npm test                        # tests de l'interface
cd frontend ; npm run build                   # vérifie les types et produit frontend/dist
```

Les tests de l'API qui touchent la base **la vident** : ils exigent une base dédiée dont le nom finit par `_test` (variable `TEST_DATABASE_URL`).

## 5. Regarder dans la base

```powershell
docker compose exec db psql -U flowmon -d flowmon
```

Ou DBeaver : hôte `localhost`, port `5432`, base et utilisateur `flowmon`. Quelques vues utiles : `v_flow_latest` (dernière mesure de chaque flèche), `v_site_bill` (facture), `v_storage_level` (niveau des cuves).

## 6. Traduction automatique (DeepL)

La clé DeepL est un **secret** : elle ne se met jamais dans le dépôt, dans la documentation ni dans un fichier suivi par git.

1. Copier `.env.example` en `.env` (ignoré par git) et renseigner `DEEPL_KEY=` avec la clé (une clé gratuite se termine par `:fx`).
2. Vérifier : `flowmon deepl-check`.
3. Relancer `flowmon serve` : le bouton « Traduire automatiquement » apparaît dans la documentation.

Sans clé, le bouton est simplement absent. Le texte des pages traduites est envoyé à DeepL.

## 7. Mettre en ligne (serveur avec Docker)

Trois conteneurs (`docker-compose.prod.yml`) : **db**, **api** et **web** (nginx, qui sert l'interface et relaie `/api`). Le domaine et le HTTPS restent gérés par le nginx du serveur, qui redirige vers `127.0.0.1:8080`.

**Premier démarrage**, sur le serveur :

```bash
git clone <adresse du dépôt> flowmon && cd flowmon
cp env.prod.example .env
nano .env        # POSTGRES_PASSWORD (openssl rand -hex 24), comptes de test, DEEPL_KEY
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml logs -f api     # attendre « rattrapage terminé »
curl -s http://127.0.0.1:8080/api/v1/health               # "status":"ok"
```

**Mise à jour :**

```bash
git pull
docker compose -f docker-compose.prod.yml up -d --build
```

Les données (volume `pgdata`) sont conservées et les migrations de base s'appliquent toutes seules. Au démarrage, l'API recharge l'usine **et la documentation livrée**.

**Au quotidien :**

| Besoin | Commande |
|---|---|
| État des conteneurs | `docker compose -f docker-compose.prod.yml ps` |
| Logs | `docker compose -f docker-compose.prod.yml logs -f api` (ou `web`, `db`) |
| Arrêter / reprendre | `... down` / `... up -d` |
| Créer un administrateur | `... exec api flowmon create-user --email E --role admin` |
| Mot de passe oublié | `... exec api flowmon reset-password --email E` |
| Sauvegarder la base | `... exec -T db pg_dump -U flowmon flowmon \| gzip > flowmon_$(date +%F).sql.gz` |

> **Attention.** Ne jamais faire `down -v` sur un serveur qui contient des données à garder. Les comptes de test (`SEED_TEST_USERS=1`) ont un mot de passe connu : acceptable pour une démonstration, jamais pour un vrai usage.

Images dans la documentation : le nginx du serveur doit accepter des envois de plusieurs Mo (`client_max_body_size 8m;` dans son bloc `server`), sinon l'insertion d'une capture échoue.

## 8. En cas de problème

| Symptôme | Piste |
|---|---|
| `flowmon` : commande introuvable | l'environnement Python n'est pas activé (`(.venv)` absent) |
| L'installation Python réclame Visual C++ | Python 3.15 trop récent : utiliser 3.13 |
| Erreur 415 sur une requête | les requêtes qui modifient doivent porter `Content-Type: application/json` |
| La base ne se met pas à jour | le schéma complet ne s'applique qu'à un volume vide ; les migrations passent au démarrage de l'API |
| Pas de bouton de traduction | `DEEPL_KEY` vide ou API pas relancée : tester avec `flowmon deepl-check` |
| Écran vide après un déploiement | regarder `logs -f api` ; vérifier `/api/v1/health` |
| Valeurs presque nulles la nuit | normal : l'usine de démonstration est fermée la nuit et le dimanche |
