---
title: Capteurs et jetons
parent: administration
order: 30
---
Pour voir d'un coup d'œil quels appareils envoient leurs lectures. Pour en brancher un nouveau, suivez [Brancher un capteur](wiki:capteurs).

![La section Capteurs](img:admin-sensors.png)

## Lire la liste

- **Capteur** : son code, celui que le collecteur utilise.
- **Mesure** : le flux ou le niveau de stock.
- **État** : **OK** ou **NOK**, avec la raison dessous.
- **Dernière lecture** : quand elle est arrivée.

Un capteur est **NOK** s'il n'a jamais rien envoyé, s'il se tait depuis plus longtemps que son écart maximal (3 heures au moins), ou s'il est déclaré en défaut. La pastille **NOK** filtre la liste, qui se met à jour chaque minute.

> Un capteur peut être **OK** avec une dernière lecture ancienne : une sonde de niveau ne parle parfois que lorsque le niveau bouge. C'est son **écart maximal** qui décide.

## Agir

- **Modifier** : tout sauf le code. Changer le facteur ou l'écart maximal vaut pour les lectures à venir ; pour recalculer le passé, voir la commande `evaluate` dans [Commandes](wiki:commandes).
- **Ouvrir le flux** ou **Voir le stock** : l'endroit où la valeur est utilisée.
- **Retirer** : le capteur ne reçoit plus rien. Son code ne pourra pas resservir.

Un appareil en panne pour longtemps ? Passez-le **En défaut** plutôt que de le retirer : la source suivante prend le relais, et vous le remettrez en service d'un clic.

## Les jetons

Un jeton autorise un collecteur à envoyer des lectures, et rien d'autre.

- Le jeton complet ne se voit qu'à sa création.
- **Dernier usage** montre lequel sert encore.
- **Révoquer** le coupe immédiatement. Faites-le dès qu'un jeton est perdu, visible sur une capture d'écran, ou que le collecteur est retiré.
