---
title: Commandes
parent: technique
order: 20
---
Toutes les commandes commencent par `flowmon`. Sur le serveur, elles s'exécutent dans le conteneur :

```bash
docker compose -f docker-compose.prod.yml exec api flowmon status
```

Ajoutez `--help` à n'importe laquelle pour voir ses options.

## Comptes

| Commande | Rôle |
|---|---|
| `create-user --email E --role admin` | crée un compte actif ; rôles : `admin`, `manager`, `ouvrier`, `viewer` |
| `reset-password --email E` | donne un mot de passe temporaire |
| `list-users` | liste les comptes |

## Projets

| Commande | Rôle |
|---|---|
| `status` | résume le contenu de la base |
| `check-config FICHIER` | vérifie un fichier de projet sans rien changer |
| `load-config FICHIER` | charge le projet par défaut, puis les autres ; `--dry-run` pour essayer à blanc |
| `load-project FICHIER` | installe ou recharge un projet supplémentaire |
| `load-docs` | charge la documentation livrée dans tous les projets ; `--project CODE` pour un seul ; `--force` remet le texte et le rangement d'origine, même sur les pages modifiées |

## Capteurs et calculs

| Commande | Rôle |
|---|---|
| `ingest-token create --name N --project CODE` | crée un jeton d'envoi ; aussi `list` et `revoke ID` |
| `evaluate` | recalcule les sources et les alertes des 48 dernières heures |
| `evaluate --project CODE --hours 720` | remonte 30 jours en arrière, à partir des lectures d'origine : utile après avoir corrigé un facteur ou un écart maximal |
| `alerts list` | liste les alertes en cours ; `--all` pour l'historique |

Ajoutez `--no-notify` à `evaluate` pour ne pas envoyer d'e-mails lors d'un recalcul.

## Divers

| Commande | Rôle |
|---|---|
| `purge-simulated` | montre les données simulées à supprimer ; `--yes` les supprime |
| `deepl-check` | vérifie la clé de traduction |
