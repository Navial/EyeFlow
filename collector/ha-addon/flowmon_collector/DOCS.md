# flowmon collector

Lit les capteurs choisis dans Home Assistant et envoie leurs lectures à flowmon avec un jeton d'envoi (`fmi_…`).
Documentation complète : `collector/README.md` du dépôt.

## Réglages

```yaml
flowmon_url: https://bepos.be
flowmon_token: fmi_exemple_a_remplacer
sensors:
  - entity_id: sensor.niveau_citerne      # entité Home Assistant
    sensor: niv_citerne_mazout           # code du capteur dans flowmon
    unit: "%"                            # facultatif : unité attendue
interval_minutes: 5
catchup_days: 10
log_level: info
```

- `flowmon_token` : créé sur le serveur flowmon (`flowmon ingest-token create --project <code_usine>`). Jamais affiché dans le journal.
- `ha_token` : laisser vide (accès par le Supervisor). Le remplir avec le jeton longue durée d'un utilisateur non administrateur pour limiter les droits du module.

## Ce que fait le module

- Au démarrage, une vérification est écrite dans le journal : accès à Home Assistant, état, unité, `state_class` et dernier rapport de chaque entité ; jeton et codes de capteur acceptés par flowmon (sans rien écrire).
- Toutes les `interval_minutes` : les lectures nouvelles depuis le dernier envoi (historique de Home Assistant + dernier rapport du capteur), par lots de 5 000 au plus.
- Une lecture porte toujours l'instant où Home Assistant a reçu la valeur. `unavailable`, `unknown` et les valeurs non numériques ne sont jamais envoyés (jamais 0). Aucune conversion d'unité (le facteur se règle dans flowmon).
- Coupure d'Internet ou du Pi : rattrapage au passage suivant, dans la limite de `catchup_days` et de l'historique gardé par Home Assistant.

## Limite à connaître

Home Assistant ne garde une nouvelle ligne d'historique que si la valeur change. Un capteur qui ne rapporte qu'au changement ne donne aucune lecture tant que sa valeur est stable ; flowmon laisse alors l'heure sans niveau si aucune lecture n'est arrivée dans `max_gap_minutes` avant la fin de l'heure. Le collecteur ne fabrique jamais de lecture pour combler.
