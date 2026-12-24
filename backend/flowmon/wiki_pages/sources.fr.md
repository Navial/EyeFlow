---
title: D'où vient une valeur
parent: mesures
order: 10
---
Un flux peut avoir plusieurs **sources**. Pour chaque heure, flowmon prend la première qui a une valeur.

| Type | Ce que c'est | Exemple |
|---|---|---|
| **Capteur** | un appareil qui envoie ses lectures | le compteur de la chaudière |
| **Estimation** | une valeur calculée | puissance × temps de marche |
| **Manuel** | un relevé fait par une personne | le compteur d'eau, chaque lundi |

## Le nom d'une source

Il se construit tout seul, à partir du type et du réglage principal. Si vous changez le réglage, le nom change aussi.

| Source | Nom affiché |
|---|---|
| Ratio d'un autre flux | Ratio · 1/10 de Eau osmosée → Cuve C3 |
| Débit fixe | Débit fixe · 145 m³/h |
| Puissance nominale | Puissance nominale · 4,5 kWh/h |
| Profil horaire | Profil horaire · 115 kWh/jour |
| Bilan de stock | Bilan de stock · Cuve C5 |
| Relevé manuel | Relevé de compteur, ou Saisie par jour |
| Capteur | Capteur · son modèle, sinon son code |

Seul un capteur peut recevoir un nom choisi, dans le champ **Nom (facultatif)** : utile pour distinguer un compteur principal de son secours. Deux noms identiques sur un même flux sont numérotés : « (2) ».

## Priorité et bascule

Chaque source a une **priorité** : 1 est essayée d'abord. Si elle ne répond plus, la suivante prend le relais ; quand elle revient, elle reprend sa place. Tout est automatique.

![Qui fournit la valeur, heure par heure](img:sources-principe.png)

- flowmon attend avant de basculer : **3 heures** pour un capteur ou un relevé (réglable), **1 heure** pour une estimation qui dépend d'une autre mesure.
- Si les lectures manquantes arrivent plus tard, les heures concernées sont **recalculées** et la source prioritaire reprend sa place.
- Les valeurs de toutes les sources sont conservées, même quand elles ne sont pas utilisées.

## Le signe ≈

Il précède toute valeur qui n'est pas entièrement mesurée. Un total peut préciser « dont 12 % estimé ». Sans ce signe, la valeur vient d'un appareil ou d'une [correction](wiki:donnees).

## Lire l'historique des sources

Dans la fiche d'un [flux](wiki:flux), étape **Valeur** :

![Les sources d'un flux et leur historique](img:flux-valeur.png)

- **Trait épais** : la source utilisée à ce moment.
- **Trait fin** : les autres sources, pour comparer.
- **Pointillé** : le capteur s'est tu ; c'est la moyenne entre deux lectures.
- **Trou** : aucune valeur.

La barre **Origine des valeurs utilisées** donne la part des **heures** venues d'un capteur, d'une estimation ou d'un relevé.

Un relevé manuel ou une moyenne n'a pas la même forme qu'un compteur heure par heure. Comparez-les plutôt **par jour**.

## L'état d'une source

| État | Sens |
|---|---|
| **OK** | elle fournit des valeurs |
| **Source utilisée** | c'est elle qui donne la dernière valeur |
| **Silencieux** | plus de valeur récente |
| **Jamais reçu** | capteur déclaré, rien n'est encore arrivé |
| **Aucune valeur** | l'estimation ne peut pas être calculée ; la raison s'affiche au survol |
| **Prévu**, **En défaut** | déclaré ainsi par vous : aucune valeur n'est attendue |

## Deux sources qui ne s'accordent plus

flowmon compare les sources sur les dernières 24 heures. Si l'écart dépasse l'**écart toléré** (15 % par défaut), une alerte de **dérive** s'ouvre. Elle dit que deux sources s'écartent, pas laquelle a tort : un capteur peut se dérégler, une estimation peut vieillir. L'écart toléré se règle à l'étape **Contrôle** ; 0 coupe la comparaison.

## Gérer les sources

![Ajouter une source](img:source-type.png)

- **Ajouter une source** : son type, ses réglages, sa priorité et, si besoin, ses dates de validité.
- **Modifier** : change aussi la priorité.
- **Saisir un relevé** : pour une source manuelle.
- **Retirer** : la source ne sert plus, et l'historique est recalculé **sans elle**.

> **Un capteur est remplacé ?** Ne le retirez pas : donnez-lui une date de fin (**Valable jusqu'au**) et ajoutez le nouveau à partir de cette date. L'historique de l'ancien est gardé.

Pour brancher un appareil réel, voir [Brancher un capteur](wiki:capteurs).
