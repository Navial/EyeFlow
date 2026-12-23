---
title: Travailler sur le code
parent: technique
order: 70
---
## Installer

Il faut Docker Desktop, Python 3.11 à 3.14, Node.js 20.19 ou plus récent, et git. À la racine du dépôt, sous Windows :

```powershell
docker compose up -d
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e "backend[dev]"
flowmon load-config config\usine_demo.yaml
flowmon create-user --email vous@exemple.be --role admin
flowmon serve --simulate
```

Dans un second terminal :

```powershell
cd frontend
npm install
npm run dev
```

L'application s'ouvre sur `http://localhost:5173`, la description de l'API sur `http://127.0.0.1:8000/docs`. `flowmon serve --no-auth` évite la connexion ; à réserver à votre poste.

## Où trouver quoi

| Dossier | Contenu |
|---|---|
| `backend/flowmon` | l'API, les calculs, les commandes |
| `backend/flowmon/wiki_pages` | cette documentation |
| `frontend/src` | l'interface ; textes traduits dans `i18n` |
| `db` | schéma de la base et migrations |
| `config` | l'usine d'exemple |
| `collector` | le collecteur Home Assistant |

## Tester

```powershell
cd backend; pytest
cd frontend; npm test; npm run build
```

Les tests qui utilisent une base la **vident**. Ils ne tournent que si `TEST_DATABASE_URL` désigne une base dont le nom finit par `_test`.

## Écrire une page de documentation

Un fichier `slug.fr.md` par page, avec `title`, `parent` (le dossier) et `order` en tête. Un lien vers une autre page a pour adresse `wiki:` suivi de son slug ; une image, `img:` suivi du nom du fichier, rangé dans `wiki_pages/img`. `flowmon load-docs` charge le résultat et signale les liens cassés.
