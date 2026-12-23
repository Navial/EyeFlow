---
title: Du capteur à la valeur d'une heure
parent: mesures
order: 40
---
Un capteur envoie des **lectures** à des instants quelconques. flowmon en tire **une quantité par heure**, une fois l'heure terminée.

## Deux sortes de capteurs

| Le capteur envoie | Calcul de l'heure | Exemple |
|---|---|---|
| **un index cumulé** | index à la fin de l'heure, moins index au début | compteur d'eau, d'énergie |
| **un débit ou une puissance** | moyenne sur l'heure | débitmètre, pince de courant |

Se tromper de sorte donne des chiffres absurdes : c'est la première chose à vérifier quand un nouveau capteur semble faux.

## Le facteur

Chaque lecture est multipliée par le **facteur** pour obtenir l'unité de la ressource.

| Le capteur donne | La ressource est en | Facteur |
|---|---|---|
| des watts | kWh | 0,001 |
| des litres | m³ | 0,001 |
| des impulsions de 10 litres | m³ | 0,01 |
| un niveau en %, cuve de 5 000 L | L | 50 (la capacité divisée par 100) |

## L'écart maximal

C'est le temps pendant lequel on accepte de se fier à la dernière lecture : **15 minutes** par défaut. Pour un appareil qui n'envoie qu'une lecture par heure, mettez 90. Pour une sonde qui ne parle que lorsque le niveau bouge, mettez plusieurs heures, voire plusieurs jours.

Le prix d'un écart long : une panne met plus de temps à se voir.

## Quand des lectures manquent

- **Index** : l'heure n'a pas de valeur tant que le compteur se tait. Quand il reparle, la différence est répartie à parts égales sur les heures du silence, marquées **≈**. Le total est juste.
- **Débit** : l'heure n'a pas de valeur. Ce qui n'a pas été mesuré est perdu.
- Dans les deux cas, la [source suivante](wiki:sources) prend le relais s'il y en a une.
- Une lecture qui arrive en retard fait recalculer son heure.

## Quand un compteur repart de zéro

Un compteur à cinq chiffres passe de 99 999 à 0. Indiquez **100 000** dans **Valeur de rebouclage** et flowmon comprendra. Sans cette valeur, une baisse d'index est vue comme une remise à zéro : l'heure concernée n'a pas de valeur.

## Le niveau d'une cuve

La valeur de l'heure est le niveau **à la fin de l'heure**. Si la sonde a envoyé au moins trois lectures dans le dernier quart d'heure, flowmon retient la valeur centrale : un saut de quelques secondes ne fausse rien.
