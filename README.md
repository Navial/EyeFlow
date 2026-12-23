# flowmon

Suivi des flux d'énergie et de matières d'une usine : équipements reliés par des flux colorés par ressource, une valeur par heure, coûts, alertes et stocks. Une installation suit une ou plusieurs usines, décrites chacune par un fichier YAML modifiable depuis l'application.

| Brique | Technologie | Dossier |
|---|---|---|
| Base | PostgreSQL 16 + TimescaleDB (Docker) | `db/` |
| API, calculs, commandes `flowmon` | Python 3.11 à 3.14, FastAPI | `backend/` |
| Interface (en, fr, it) | React, TypeScript, Vite, React Flow, ECharts | `frontend/` |
| Collecteur des capteurs | module Home Assistant, Python sans dépendance | `collector/` |

## Démarrer sur son poste

Prérequis : Docker Desktop, Python (3.13 conseillé, pas 3.15), Node.js 20.19 ou plus, git.

```powershell
docker compose up -d
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1                                  # macOS, Linux : source .venv/bin/activate
pip install -e "backend[dev]"
flowmon load-config config\usine_demo.yaml                  # usine d'exemple, valeurs fictives
flowmon create-user --email vous@exemple.be --role admin    # mot de passe demandé sans écho
flowmon load-docs                                           # documentation intégrée
flowmon serve --simulate                                    # API sur http://127.0.0.1:8000 (/docs), avec données simulées
```

Dans un second terminal : `cd frontend`, `npm install`, `npm run dev`, puis `http://localhost:5173`.

La simulation est éteinte sans `--simulate`. `flowmon serve --no-auth` ouvre tout sans connexion : sur son poste seulement. `docker compose down -v` efface la base.

## Tester

```powershell
cd backend; pytest
cd frontend; npm test; npm run build
cd collector; python -m pytest
```

Les tests qui utilisent une base la **vident**. Ils ne tournent que si `TEST_DATABASE_URL` désigne une base dont le nom finit par `_test` et qui a reçu `db/schema.sql` :

```powershell
docker compose exec db createdb -U flowmon flowmon_test
Get-Content db\schema.sql | docker compose exec -T db psql -q -U flowmon -d flowmon_test
$env:TEST_DATABASE_URL = "postgresql://flowmon:flowmon@localhost:5432/flowmon_test"
```

## Déployer

```bash
cp env.prod.example .env      # à remplir : mot de passe de la base, SMTP...
docker compose -f docker-compose.prod.yml up -d --build
```

Détails (nginx, sauvegardes, mise à jour) : `notes/DEPLOY.md`.

## Documentation

- **Utiliser, administrer, installer flowmon** : dans l'application, écran Documentation. Les pages sont dans `backend/flowmon/wiki_pages/` ; l'API les charge dans toutes les usines à chaque démarrage (`flowmon load-docs`), sans remplacer une page modifiée dans l'application.
- **Collecteur** : `collector/README.md`.
- **Décisions de conception** : `notes/DECISIONS.md`, à lire avant de proposer un changement. Les `notes/NOTES_*.md` gardent l'historique détaillé des lots.
- **Contexte pour Claude Code** : `CLAUDE.md`.

## Règles à connaître

- Une mesure est la quantité écoulée pendant l'heure qui commence à `ts`. Une valeur absente n'est jamais 0.
- Les coûts ne sont jamais stockés : ils sont calculés avec le prix de l'heure. Un prix ne se modifie pas, on en ajoute un nouveau avec sa date de début.
- Retirer un élément du fichier d'usine le désactive ; son historique reste.
- Toute évolution de la base passe par `db/schema.sql` et une migration idempotente dans `db/migrations/`.
- Aucun secret dans le dépôt : `.env` seulement.
