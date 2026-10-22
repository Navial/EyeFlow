# flowmon (nom provisoire)

Monitoring des flux d'énergie et de matières d'une usine : entités (machines, sources, pertes) reliées
par des flux colorés par ressource, mesures horaires stockées pour analyser les moyennes (semaine, mois, année)
et les coûts (heures pleines/creuses incluses). Une installation = une usine = une base, décrite par un fichier YAML.

## État actuel (POC, étape 1)

| Brique | Statut |
|---|---|
| Base PostgreSQL + TimescaleDB (`db/schema.sql`) | fait |
| Configuration d'usine (`config/usine_demo.yaml`) + validation + chargement en base | fait |
| Simulateur de mesures horaires cohérentes | fait |
| API (FastAPI) | à faire |
| Application web / mobile (diagramme de flux, graphiques) | à faire |

## Prérequis (à installer une fois)

- **Docker Desktop** (fait tourner la base de données)
- **Python 3.11 ou plus récent**
- **Git**
- Un éditeur (VS Code) et, pour regarder dans la base, **DBeaver** (ou tout client PostgreSQL) — optionnel

## Démarrage

À la racine du projet :

```bash
docker compose up -d                       # démarre la base (schéma appliqué au 1er démarrage)

python -m venv .venv
source .venv/bin/activate                  # Windows : .venv\Scripts\activate
pip install -e "backend[dev]"

flowmon load-config config/usine_demo.yaml
flowmon simulate --config config/usine_demo.yaml --sim-config config/usine_demo.simulation.yaml --days 90
flowmon status

cd backend && pytest                       # 31 tests, sans base de données
```

Si tu changes le mot de passe dans `.env` (voir `.env.example`), exporte aussi `DATABASE_URL` dans ton terminal.

## Commandes

| Commande | Rôle |
|---|---|
| `flowmon check-config <fichier>` | valide un fichier d'usine (liste toutes les erreurs), sans toucher à la base |
| `flowmon load-config <fichier> [--dry-run]` | charge l'usine en base ; rechargeable à volonté ; `--dry-run` montre sans enregistrer |
| `flowmon simulate --config ... --sim-config ... [--days N] [--start AAAA-MM-JJ] [--end AAAA-MM-JJ]` | écrit des mesures fictives (rejouable, mêmes valeurs pour la même heure) |
| `flowmon status` | résume le contenu de la base |

## Ajouter ou retirer une machine

1. Édite `config/usine_demo.yaml` : une entrée dans `entities`, ses flèches dans `flows`.
2. `flowmon check-config config/usine_demo.yaml`
3. `flowmon load-config config/usine_demo.yaml`

Retirer une machine du fichier la **désactive** (elle disparaît du diagramme) mais ses mesures restent en base.
Pour changer un prix, **ajoute un nouveau tarif** avec une nouvelle `valid_from` au lieu de modifier l'ancien :
l'historique reste valorisé au prix de l'époque.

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
```

## Organisation du dépôt

```
config/    usine_demo.yaml (l'usine), usine_demo.simulation.yaml (paramètres du simulateur)
db/        schema.sql (tables, hypertable, agrégat journalier, vues)
backend/   package Python `flowmon` (config, loader, simulateur, CLI) + tests
```

## Choix de conception à connaître

- Les coûts ne sont jamais stockés : calculés à la lecture avec le tarif de l'heure locale (`v_flow_cost`).
- Un échange dans les deux sens = deux flux. Une perte = un flux vers une entité `sink`.
- Le simulateur est propre à l'usine démo ; il disparaît quand les vrais capteurs arrivent.
- Le fuseau `Europe/Brussels` est écrit dans l'agrégat journalier de `schema.sql` : à adapter pour un site ailleurs.

## À savoir

La partie TimescaleDB de `schema.sql` (hypertable, compression, agrégat journalier) n'a été vérifiée que
syntaxiquement : le reste (tables, vues, coûts, loader, simulateur) a été exécuté sur PostgreSQL 16.
Au premier `docker compose up`, regarde `docker compose logs db` ; en cas d'erreur sur l'agrégat, copie le message.
