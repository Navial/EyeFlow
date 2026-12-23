---
title: Usine
parent: guide
order: 10
---
Toute l'usine en une image, à l'heure de votre choix. La **couleur** d'une flèche donne la ressource, son **épaisseur** la quantité.

![L'usine entière, à 10 h](img:usine.png)

> L'épaisseur se compare **au sein d'une même ressource** : une flèche d'eau épaisse et une flèche d'électricité épaisse n'ont rien de comparable.

## Se déplacer et zoomer

Molette ou boutons en bas à gauche pour zoomer, glisser pour se déplacer. Le détail augmente avec le zoom : d'abord les noms, puis les valeurs des équipements, enfin les quantités sur les flèches.

![De plus près : les quantités apparaissent](img:usine-zoom.png)

- Un clic sur le titre d'une zone la cadre ; son bouton **–** la replie en un seul bloc, dont les flux sont additionnés.
- Le bouton en forme de cadre revient à l'usine entière.
- La petite carte, en bas à droite, montre où vous êtes.

## Choisir le moment

- **Heure** ou **Jour** : une seule heure, ou le total de la journée.
- Les flèches **‹** et **›** avancent d'un pas ; le bouton de lecture déroule les heures.
- **Dernières données** (ou **En direct**) indique que l'écran suit la dernière heure terminée ; **Revenir au direct** y ramène après une visite dans le passé.

La nuit et le week-end, la plupart des flux sont proches de zéro : c'est souvent là que se voient les fuites et les veilles.

## Choisir ce qu'on voit

| Commande | Effet |
|---|---|
| **Quantités / Euros** | remplace les quantités par leur coût, pour les ressources qui ont un prix |
| **Pertes** | montre ou masque les flux perdus |
| **Affichage** | sens horizontal ou vertical, vue détaillée ou [schématique](wiki:schema), replier ou déplier les zones, animation |
| **Zones et équipements**, **Ressources** | les [filtres](wiki:interface) |

Le placement des équipements ne bouge pas quand on filtre : on retrouve toujours chaque machine au même endroit.

En **Euros**, chaque flèche est valorisée au tarif de l'heure. Ce n'est pas la dépense de l'usine : pour cela, voir la [Facture](wiki:couts).

## Le détail d'un équipement

Cliquez sur un équipement : ses flux restent en couleur, les autres s'effacent, et un panneau s'ouvre.

![Le panneau d'un équipement](img:usine-equipement.png)

- **Input**, **Output** et **Pertes** de l'heure, avec l'équipement à l'autre bout de chaque flux.
- **Voir ses consommations** ouvre sa [fiche](wiki:couches) sur une période.
- **Documentation** montre le début de sa [fiche écrite](wiki:equipements).
- Le crayon le modifie, si vous en avez le droit.

## Le détail d'un stock

Pour une citerne ou un silo, le panneau ajoute le **niveau**, sa courbe, les livraisons à chiffrer et la comparaison entre la baisse du niveau et la sortie mesurée. Tout est expliqué dans [Stocks et livraisons](wiki:stocks).

![Le panneau d'une citerne](img:usine-stock.png)

## Le détail d'un flux

Cliquez sur une flèche : le panneau dit d'où vient sa valeur et compare ses sources dans le temps. **Configurer ce flux** ouvre sa fiche sur l'écran [Flux](wiki:flux).

![Le panneau d'un flux](img:usine-flux.png)
