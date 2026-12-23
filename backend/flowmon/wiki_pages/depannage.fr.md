---
title: Dépannage
parent: technique
order: 80
---
## Regarder ce qui se passe

```bash
docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml logs --tail 100 api
```

## Le site

| Symptôme | Piste |
|---|---|
| Le site ne répond pas | `ps` : les trois conteneurs tournent-ils ? puis les journaux de `web` et du nginx |
| « Le serveur ne répond pas » dans l'application | l'api est arrêtée ou redémarre : journaux de `api` |
| L'api s'arrête au démarrage | lisez la dernière ligne du journal : une variable de `.env` invalide y est nommée |
| Personne ne peut se connecter | `flowmon list-users`, puis `reset-password` |
| Connexion acceptée puis perdue aussitôt | `COOKIE_SECURE=1` alors que le site est en HTTP |
| Une image est refusée dans la documentation | `client_max_body_size` manque dans le nginx |

## Les données

| Symptôme | Piste |
|---|---|
| Plus aucune nouvelle valeur | le collecteur tourne-t-il ? voir [Capteurs](wiki:admin-capteurs) |
| Un seul capteur muet | pile, réseau, code, écart maximal : [Brancher un capteur](wiki:capteurs) |
| Valeurs mille fois trop grandes | le **facteur** (W et kWh, litres et m³) |
| Valeurs énormes à chaque heure | un index déclaré comme débit |
| Réglage corrigé, passé toujours faux | `flowmon evaluate --project CODE --hours N` |
| Des pleins qui n'ont pas eu lieu | la sonde saute : écartez-les avec **Pas une livraison** et vérifiez la sonde |

## Les alertes

| Symptôme | Piste |
|---|---|
| Aucune alerte ne s'ouvre | `SCHEDULER` doit être à `on` ; la règle est-elle active ? |
| Pas d'e-mail | [Notifications](wiki:notifications), puis les variables `SMTP_*` |
| Trop d'alertes | relevez les seuils : [Les règles d'alerte](wiki:regles-alertes) |
