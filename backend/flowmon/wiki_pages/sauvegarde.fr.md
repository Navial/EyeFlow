---
title: Sauvegarder et restaurer
parent: technique
order: 50
---
Deux choses à sauvegarder : la **base** (mesures, comptes, prix, documentation, journal) et les **fichiers des projets**. Gardez aussi une copie du fichier `.env` dans un coffre-fort de mots de passe.

## Sauvegarder

```bash
cd ~/flowmon
docker compose -f docker-compose.prod.yml exec -T db \
  pg_dump -U flowmon flowmon | gzip > flowmon_$(date +%F).sql.gz
docker run --rm -v flowmon_projects:/p alpine \
  tar czf - -C /p . > projects_$(date +%F).tgz
```

Programmez ces commandes chaque nuit avec `crontab -e`, et **copiez les fichiers hors du serveur**. Vérifiez de temps en temps qu'ils ne sont pas vides.

## Restaurer

Sur une installation neuve, dont la base est vide :

```bash
C="docker compose -f docker-compose.prod.yml"
$C up -d db
gunzip -c flowmon_2027-01-04.sql.gz | $C exec -T db psql -U flowmon flowmon
docker run --rm -i -v flowmon_projects:/p alpine tar xzf - -C /p < projects_2027-01-04.tgz
$C up -d --build
```

Une sauvegarde jamais essayée n'est qu'un espoir : faites l'exercice une fois sur une autre machine.
