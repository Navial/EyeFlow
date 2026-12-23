---
title: Stocks et livraisons
parent: mesures
order: 50
---
Une citerne de mazout, un silo, une réserve de sel : le camion les remplit, l'usine les vide. flowmon suit leur niveau, et valorise ce qui en sort au prix de ce qui y est entré.

![Trois façons de connaître un niveau](img:stocks-trois-cas.png)

| Le stock a… | Le niveau est… | Les livraisons sont… |
|---|---|---|
| un **capteur de niveau** | lu | détectées |
| **pas de capteur** | déduit (**≈**) | saisies à la main |

La suite de cette page traite du premier cas. Pour le second, voir [Stocks sans capteur](wiki:jauges).

## Un plein est détecté

Quand le niveau monte d'au moins **3 % de la capacité** et reste haut pendant **3 heures**, flowmon crée un **plein à chiffrer**. Il apparaît donc environ trois heures après le passage du camion. Une hausse qui retombe avant n'est pas retenue : c'était un saut de la sonde.

Seuls les stocks remplis **par un fournisseur** ont des pleins. Un silo rempli par une machine de l'usine n'en a pas : sa hausse est une production.

## Lui donner un prix

Un rappel apparaît à trois endroits : la pastille de l'écran [Prix](wiki:prix), le panneau du stock sur l'écran [Usine](wiki:usine) et l'écran [Facture](wiki:couts).

![Le panneau d'une citerne : un plein à chiffrer](img:usine-stock.png)

1. **Prix > Pleins et livraisons**, puis **Saisir le prix**.
2. Entrez le prix **par unité** (par litre, par kilo) lu sur la facture.
3. Si la hausse n'était pas un achat, choisissez **Pas une livraison**.

L'achat entre alors dans la facture du jour de la livraison, et ce que les machines consomment est compté au **prix moyen** du stock. *Exemple : 2 000 L restants à 0,90 € et 3 000 L livrés à 1,00 € donnent un stock à 0,96 € le litre.*

Tant que le prix n'est pas saisi, le coût de cette livraison est inconnu. Il n'est pas compté comme gratuit.

## Vérifier que tout concorde

Le panneau du stock compare, sur sept jours, la **baisse du niveau** et la **sortie mesurée** par le débitmètre.

| Verdict | Écart |
|---|---|
| **Cohérent** | jusqu'à 3 % |
| **À surveiller** | de 3 à 8 % |
| **Incohérent** | au-delà de 8 % |

Un écart durable signale une sonde décalée, un débitmètre mal réglé, une capacité mal renseignée, ou une fuite.

## Quand la sonde se tait

- Pendant son **écart maximal**, la dernière lecture est gardée, en pointillés : beaucoup de sondes ne parlent que lorsque le niveau change.
- Au-delà, flowmon repart du dernier niveau connu, ajoute les livraisons saisies et retire les sorties mesurées. Le niveau porte alors le signe **≈**.
- S'il manque une sortie mesurée, le niveau est inconnu jusqu'à la lecture suivante.

On peut aussi donner un point de départ avec un [relevé de jauge](wiki:jauges).

## La bonne capacité

Un niveau en pourcentage n'a de sens que si la **capacité** est juste. Elle se règle à deux endroits : le maximum du flux qui remplit le stock, et le **facteur** du capteur (capacité divisée par 100). Attention aux citernes couchées ou à fond bombé : la hauteur du liquide n'y est pas proportionnelle au volume.
