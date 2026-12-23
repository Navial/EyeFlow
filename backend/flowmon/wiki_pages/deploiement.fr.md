---
title: Installer et mettre à jour
parent: technique
order: 10
---
Le serveur a besoin de Docker avec Compose, de git, et d'un nginx qui gère le nom de domaine et le HTTPS.

## Première installation

```bash
git clone <adresse du dépôt> flowmon && cd flowmon
cp env.prod.example .env
nano .env
docker compose -f docker-compose.prod.yml up -d --build
curl -s http://127.0.0.1:8080/api/v1/health
```

La dernière commande doit répondre `"status":"ok"`. Créez ensuite le premier administrateur ; le mot de passe est demandé à l'écran :

```bash
docker compose -f docker-compose.prod.yml exec api \
  flowmon create-user --email vous@exemple.be --role admin
```

## Le fichier `.env`

Il contient les secrets : il reste sur le serveur, jamais dans git.

| Variable | Rôle |
|---|---|
| `POSTGRES_PASSWORD` | mot de passe de la base, lettres et chiffres (`openssl rand -hex 24`) |
| `WEB_PORT` | port local du site, 8080 par défaut |
| `COOKIE_SECURE` | 1 avec HTTPS |
| `PUBLIC_URL` | adresse du site, pour les liens dans les e-mails |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS` | envoi des e-mails d'alerte ; vides, rien ne part |
| `DEEPL_KEY` | traduction automatique de la documentation, facultative |
| `SCHEDULER` | évaluation de chaque heure ; laisser `on` |
| `SIMULATION` | `off` pour une vraie usine ; voir [Données simulées](wiki:simulation) |
| `SEED_TEST_USERS` | **0** pour un vrai usage : à 1, il crée des administrateurs au mot de passe connu |

## Le nginx du serveur

Il redirige le domaine vers `http://127.0.0.1:8080`. Son bloc `server` doit contenir :

```nginx
client_max_body_size 8m;
location / {
    proxy_pass http://127.0.0.1:8080;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

La première ligne permet d'insérer des images dans la documentation. Ne publiez jamais directement le port de l'api ou de la base.

## Mettre à jour

Faites une [sauvegarde](wiki:sauvegarde), puis :

```bash
git pull
docker compose -f docker-compose.prod.yml up -d --build
```

La base est mise à niveau toute seule. La configuration des projets et cette documentation sont rechargées au démarrage, sans écraser les pages que vous avez modifiées.

> **Jamais `down -v`** sur un serveur en service : cette option efface la base.
