---
title: Envoyer des lectures par programme
parent: technique
order: 40
---
Pour relier un autre système que Home Assistant : automate, script, passerelle.

## La requête

```
POST /api/v1/ingest/readings
Authorization: Bearer fmi_...
Content-Type: application/json

{"readings": [
  {"sensor": "cpt_chaudiere_elec", "ts": "2027-01-04T10:00:00+01:00", "value": 1234.5}
]}
```

| Champ | Contenu |
|---|---|
| `sensor` | le code du capteur |
| `ts` | l'instant de la lecture, **avec son fuseau** |
| `value` | la valeur lue, sans conversion |

Le [jeton](wiki:admin-capteurs) désigne le projet : inutile de le préciser.

## La réponse

Elle compte les lectures **acceptées**, **déjà connues**, **corrigées** (même instant, autre valeur) et **refusées**, avec la raison de chaque refus. Une lecture refusée n'empêche pas les autres.

| Raison | Sens |
|---|---|
| `unknown_sensor` | aucun capteur ne porte ce code |
| `not_ingestable` | le capteur est retiré, en défaut, prévu ou simulé |
| `bad_ts`, `future_ts`, `too_old` | instant invalide, dans le futur, ou de plus de 400 jours |
| `bad_value` | pas un nombre, ou index négatif |

## Limites

- 5 000 lectures par envoi, 60 envois par minute et par jeton (erreur 429 au-delà).
- Jeton absent, faux ou révoqué : erreur 401.

## Conseils

- Envoyez toutes les 5 minutes, pas à chaque lecture.
- En cas de coupure, gardez les lectures et renvoyez-les : les doublons sont sans effet, et les heures concernées sont recalculées.
- N'envoyez **rien** quand une valeur manque, surtout pas 0.
