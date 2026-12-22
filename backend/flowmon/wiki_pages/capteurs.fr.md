---
title: Brancher un capteur (jeton et Home Assistant)
parent: guide
order: 17
---
Cette page explique comment des mesures **réelles** arrivent dans flowmon : le capteur (la source), le **jeton** qui autorise l'envoi, et le rôle de **Home Assistant** (le collecteur).

## Le principe : flowmon reçoit, il ne va pas chercher

L'usine est sur un réseau local, que le serveur de flowmon ne peut pas atteindre. Les mesures sont donc **envoyées** par un programme qui se trouve dans l'usine (le **collecteur**), ou par un script.

```
compteur  →  Home Assistant  →  collecteur  ──HTTPS + jeton──►  flowmon  →  valeur horaire du flux
(usine)       (usine)            (usine)                         (serveur)    graphiques, coûts, alertes
```

À l'arrivée, flowmon vérifie le jeton, contrôle les lectures, les garde telles quelles, puis calcule la **valeur de chaque heure terminée**.

## Les trois pièces

| Pièce | Rôle | Où ça se règle |
|---|---|---|
| **Source de type capteur** | dit à flowmon *ce que* le capteur envoie et comment en tirer une valeur par heure | fiche du flux > **Valeur** > **Ajouter une source** > **Capteur** |
| **Jeton** | le « badge » de l'expéditeur : il prouve le droit d'envoyer des lectures **pour une usine précise**, et ne permet rien d'autre | en ligne de commande, sur le serveur |
| **Collecteur** | lit les compteurs et envoie les lectures avec le jeton | chez le client (voir plus bas : Home Assistant) |

Le jeton **ne se colle pas dans l'application web**. On le crée sur le serveur *pour une usine*, puis on le donne au programme qui envoie les mesures (collecteur ou script). flowmon n'en garde qu'une empreinte : il ne peut pas le redonner.

## Étape 1 : créer la source capteur

Dans la fiche du flux, rubrique **Valeur** : **Ajouter une source**, type **Capteur**.

- **Ce que le capteur envoie** :
  - **un index cumulé de compteur** (par défaut) : la valeur d'une heure est l'index de fin d'heure moins l'index de début d'heure ;
  - **un débit ou une puissance instantanés** : la valeur d'une heure est la moyenne dans le temps, par heure.
- **Facteur** : multiplie chaque lecture pour obtenir l'unité de la ressource (1 : rien ne change).
- **Valeur de rebouclage** (index seulement, facultative) : la valeur à laquelle le compteur repart de zéro.
- **Écart maximal entre deux lectures** : 15 minutes par défaut. Il ne se règle pas dans la fiche : seulement dans le fichier de l'usine (`max_gap_minutes`) ou par l'API.
- **État du matériel** : seul un capteur **installé** reçoit des lectures. Un capteur **prévu**, **en défaut** ou **retiré** les refuse (voir l'étape 4).

## Étape 2 : créer le jeton

Sur le serveur, dans le dossier de l'application :

```
flowmon ingest-token create --name "Collecteur atelier" --project code_usine
```

Avec le déploiement Docker :

```
docker compose -f docker-compose.prod.yml exec api flowmon ingest-token create --name "Collecteur atelier" --project code_usine
```

- `--project` désigne l'**usine** (son code, visible dans Paramètres de l'usine). Sans lui, c'est l'usine par défaut. **Un jeton ne vaut que pour l'usine pour laquelle il a été créé.**
- Le jeton (qui commence par `fmi_`) s'affiche **une seule fois** : le noter tout de suite dans un endroit sûr. Il se traite comme un mot de passe : ne jamais le mettre dans un fichier du dépôt, un message ou une capture d'écran.
- `flowmon ingest-token list` montre les jetons (nom, début, dernier usage, révoqué ou non), jamais leur secret.
- `flowmon ingest-token revoke <numéro>` coupe un jeton **immédiatement**. S'il est perdu ou a fuité : le révoquer, en créer un autre, mettre le nouveau dans le collecteur.
- Prévoir un jeton par expéditeur (un collecteur, un script) : on peut en couper un sans toucher aux autres.

## Cas d'un capteur de niveau (citerne, silo)

Un capteur de niveau se déclare dans le fichier de l'usine, sur l'équipement qui stocke (`level_sensor:`), pas dans la fiche d'un flux. Il s'envoie avec le même jeton et le même format que les autres.
- La valeur d'une heure est le **niveau à la fin de l'heure** : la dernière lecture reçue dans l'écart maximal avant la fin de l'heure, multipliée par le **facteur**. Si la sonde a envoyé au moins 3 lectures dans le dernier quart d'heure, flowmon prend leur **valeur centrale** : un saut de quelques secondes ne fausse pas le niveau. Pas de lecture assez proche : pas de niveau pour cette heure.
- Seul le facteur convertit la lecture : si le capteur donne une hauteur (cm) ou un pourcentage, flowmon ne sait pas encore la transformer en volume selon la forme de la citerne.
- Une montée du niveau qui **dure trois heures** est reconnue comme un **plein**, à chiffrer dans l'écran [Prix](wiki:prix).

## Étape 3 : retrouver le code du capteur

Chaque lecture envoyée désigne son capteur par son **code**. Ce code n'est pas encore affiché dans l'écran des sources. Pour le lire : être connecté à flowmon et ouvrir dans le navigateur l'adresse `/api/v1/sensors` du site (par exemple `https://mon-site/api/v1/sensors`) ; la liste donne, pour chaque capteur, son `code`, son flux, sa nature, et la dernière lecture reçue (`never` : rien reçu encore).

## Étape 4 : envoyer des lectures

```
POST /api/v1/ingest/readings
Authorization: Bearer fmi_...
Content-Type: application/json

{"readings": [
  {"sensor": "code-du-capteur", "ts": "2026-12-04T10:00:00+01:00", "value": 1234.5}
]}
```

- `ts` : l'instant de la lecture, **avec son fuseau** (ISO 8601). `value` : la valeur lue, telle que le capteur la donne (le facteur s'applique ensuite).
- Au plus **5 000 lectures par envoi**, et **60 envois par minute et par jeton**.
- La réponse dit combien de lectures sont **acceptées**, **déjà connues** (même instant, même valeur : sans effet), **corrigées** (même instant, autre valeur) et **refusées**, chaque refus avec sa raison : capteur inconnu, capteur qui ne reçoit pas de lectures (`not_ingestable` : simulé, prévu, en défaut, retiré, ou sans source en service ; pour un capteur de niveau : simulé, prévu, retiré, ou stock retiré, un capteur de niveau en défaut restant accepté), instant invalide, dans le futur ou de plus de 400 jours, valeur invalide (non numérique, ou négative pour un index). Une lecture refusée n'empêche pas les autres.
- Envoyer deux fois le même lot est sans danger.
- Jeton absent, inconnu ou révoqué : erreur 401, sans autre détail.

## Quand une heure a-t-elle une valeur ?

- Seules les heures **terminées** sont calculées. Les heures sont comptées en heure universelle (UTC), alignées sur l'heure pleine.
- Rien n'est calculé **avant la première donnée réelle de l'usine** : les premières lectures ne font apparaître ni estimation ni bascule sur l'heure qui les précède.
- **Index** : il faut une lecture proche du début de l'heure **et** une proche de la fin (dans l'écart maximal). Sinon, l'heure n'a **pas de valeur** tant que le compteur se tait. Quand il renvoie une lecture, la différence d'index est répartie à parts égales sur les heures du silence : le total est exact, ces heures sont marquées **≈**.
- **Débit** : il faut des lectures assez rapprochées pour couvrir toute l'heure. Sinon, pas de valeur.
- Un index qui **baisse** sans rebouclage connu (compteur remis à zéro) : l'heure concernée n'a pas de valeur. Avec une valeur de rebouclage, la baisse est comprise comme un tour complet du compteur.
- **Jamais 0 ni valeur devinée** : une heure sans lecture suffisante reste vide, et la source suivante (estimation, relevé manuel) prend le relais selon les priorités. Voir [Origine de la valeur d'un flux](wiki:sources).
- Envoyer plus tard une lecture manquante recalcule l'heure.

## Home Assistant

Le **collecteur flowmon** est un module complémentaire de Home Assistant (HA), installé sur le Raspberry Pi de l'usine. Installation et réglages : `collector/README.md` du dépôt.
- On lui donne l'adresse de flowmon, le **jeton** et, pour chaque capteur, l'**entité HA** et le **code du capteur** flowmon. Il n'a pas besoin de jeton HA.
- Il envoie les **lectures brutes** de HA (chaque changement de valeur, et le dernier rapport du capteur), avec l'instant où HA les a reçues. Une valeur absente (`unavailable`, `unknown`, texte) n'est jamais envoyée, et il ne convertit aucune unité : le **facteur** se règle dans flowmon.
- Après une coupure, il rattrape ce que l'historique de HA a gardé (10 jours par défaut).
- flowmon n'a pas besoin d'accéder à HA : c'est le collecteur qui sort vers flowmon, jamais l'inverse.

À savoir : HA ne garde une nouvelle ligne d'historique que si la valeur **change**. Un capteur qui ne rapporte qu'au changement ne donne aucune lecture tant que sa valeur est stable ; un niveau stable plus longtemps que l'écart maximal (`max_gap_minutes`) laisse alors l'heure **sans niveau** (jamais une valeur devinée).

## Limites actuelles

- Il n'y a pas encore d'écran pour créer les jetons ni pour suivre l'état des capteurs, et le code du capteur n'est pas affiché dans l'écran des sources (étapes 2 et 3).
- Les sources et les alertes sont réévaluées **une fois par heure** : un capteur qui se tait bascule sur la source suivante, et l'alerte s'ouvre, à la passe suivante.
- Un capteur de niveau ne se déclare que dans le fichier de l'usine (pas encore dans l'application), et la conversion hauteur → volume n'existe pas encore.
