---
title: Les méthodes d'estimation
parent: mesures
order: 20
---
Une estimation donne un ordre de grandeur quand il n'y a pas de capteur, ou prend le relais quand il se tait. Toute valeur estimée porte le signe **≈**.

![Le formulaire d'une estimation](img:source-estimation.png)

## Choisir la bonne méthode

| Ce que vous savez | Méthode |
|---|---|
| le débit est constant | **Débit fixe** |
| le flux suit un autre flux déjà mesuré | **Ratio d'un autre flux** |
| la puissance de la machine et quand elle tourne | **Puissance nominale** |
| le total d'une journée type | **Profil horaire** |
| le niveau de la cuve d'où il vient ou qu'il remplit | **Bilan de stock** |

## Débit fixe

La même quantité chaque heure. On peut la limiter à des plages : hors des plages, la valeur est 0. *Exemple : une pompe de 0,5 m³/h, de 6 h à 20 h en semaine.*

## Ratio d'un autre flux

La valeur d'un autre flux, multipliée par un nombre, avec un décalage facultatif. *Exemple : l'air d'une machine suit son électricité.* Si l'autre flux n'a pas de valeur, l'estimation n'en a pas non plus.

## Puissance nominale

Le débit à pleine charge, compté seulement quand un autre flux montre que la machine tourne. *Exemple : un moteur de 15 kW, quand le compresseur consomme.*

## Profil horaire

Un total par jour, réparti sur les heures selon une journée type, différente en semaine et le week-end. Le total peut être **calé** sur les relevés manuels du même flux : la forme vient du profil, la quantité vient du compteur.

## Bilan de stock

Ce qui entre dans une cuve ou en sort, déduit de la variation de son niveau et de ses autres flux. *Exemple : l'eau produite par l'osmoseur est la hausse de la cuve plus l'eau qui en est partie.*

- Il faut un capteur de niveau sur la cuve.
- Une sonde n'est précise qu'à environ 1 % : le résultat est donc **lissé** sur quelques heures. Le total est juste, le détail d'une heure ne l'est pas toujours.
- Si le niveau ou l'un des autres flux manque, il n'y a pas de valeur.

> Une estimation vieillit. Après un changement de machine ou de production, revoyez ses réglages. Si le flux a aussi un capteur, l'alerte de [dérive](wiki:sources) vous le rappellera.
