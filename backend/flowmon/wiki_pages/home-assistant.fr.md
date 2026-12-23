---
title: Installer le collecteur Home Assistant
parent: configurer
order: 70
---
**Home Assistant** est un logiciel libre qui réunit les capteurs d'un site, souvent sur un petit ordinateur Raspberry Pi. Le **collecteur flowmon** est un module qu'on y ajoute : il lit les capteurs choisis et envoie leurs lectures.

## Avant de commencer

- Les capteurs sont visibles dans Home Assistant.
- Ils sont [déclarés dans flowmon](wiki:capteurs), et vous avez un **jeton d'envoi**.
- Vous connaissez le nom de chaque **entité** dans Home Assistant (par exemple `sensor.niveau_citerne`), à lire dans *Paramètres > Appareils et services > Entités*.

## Installer

1. *Paramètres > Modules complémentaires > Boutique*.
2. Menu **⋮ > Dépôts** : ajoutez l'adresse du dépôt flowmon, donnée par la personne qui gère l'installation.
3. Rechargez la page, ouvrez **flowmon collector**, puis **Installer**. Comptez quelques minutes.

## Régler

Onglet **Configuration** :

```yaml
flowmon_url: https://adresse-de-flowmon
flowmon_token: fmi_...
sensors:
  - entity_id: sensor.niveau_citerne
    sensor: niv_citerne_mazout
    unit: "%"
interval_minutes: 5
catchup_days: 10
log_level: info
```

| Réglage | Rôle |
|---|---|
| `flowmon_url` | l'adresse affichée en haut de **Administration > Capteurs** |
| `flowmon_token` | le jeton d'envoi |
| `entity_id` / `sensor` | l'entité Home Assistant et le **code** du capteur dans flowmon |
| `unit` | facultatif : si l'entité change d'unité, rien n'est envoyé pour elle |
| `interval_minutes` | temps entre deux envois |
| `catchup_days` | rattrapage au plus long après une coupure |

Enregistrez, puis **Démarrer**. Laissez actifs le démarrage automatique et le chien de garde.

## Vérifier

L'onglet **Journal** montre un contrôle de chaque capteur au démarrage, puis une ligne par envoi. Dans flowmon, l'état passe à **OK**.

## Comment il se comporte

- Il envoie les lectures **telles quelles**, avec l'instant où Home Assistant les a reçues. Il ne convertit rien : c'est le rôle du **facteur** dans flowmon.
- Un capteur indisponible n'envoie rien ; jamais un zéro à la place.
- Après une coupure d'Internet, il renvoie ce qui manque, dans la limite de l'historique gardé par Home Assistant (10 jours par défaut).
- Renvoyer deux fois la même lecture est sans effet.

> **Une sonde qui ne parle que lorsque la valeur change** paraît muette quand tout est stable. Augmentez son **écart maximal** dans flowmon, à la durée pendant laquelle vous acceptez de croire la dernière valeur.
