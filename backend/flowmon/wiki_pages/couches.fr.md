---
title: Écran Couches
parent: guide
order: 20
---
Quand le diagramme de l'usine ne suffit plus, **Couches** zoome sur un équipement ou sur une ressource. Deux modes, au même filtre que l'écran Usine.

## Par équipement

Un diagramme de Sankey (flux proportionnels à la quantité) centré sur un équipement : **Input à gauche, l'équipement au centre, Output à droite**. Les pertes sont hachurées.

![Un équipement et ses flux](img:couches-par-equipement.png)

- Le survol donne la quantité, la part et les euros.
- Un clic sur un voisin recentre le schéma sur lui.
- L'épaisseur est normalisée **par ressource** : on ne compare pas l'électricité et l'eau entre elles.
- Un tableau et un export CSV donnent les mêmes chiffres.
- En mode **euros**, une ressource **sans prix** reste affichée, en ruban gris hachuré « Aucun prix », pour qu'on ne la croie pas gratuite : on voit les mêmes ressources qu'en quantités. Le prix se définit sur l'écran [Prix](wiki:prix).
- Un lien direct est possible : `#/couches?entity=chaudiere`.

## Par ressource

Le graphe empilé d'**une ressource** sur une période (de 24 heures à 90 jours, ou deux dates libres ; pas d'une heure, d'un jour, d'une semaine ou d'un mois).

![Une ressource dans le temps](img:couches-par-ressource.png)

- **Bilan** : ce qui est fourni au-dessus de zéro, ce qui est consommé en dessous.
- **Consommation** ou **Production** : une seule moitié.
- Tableau des totaux et export CSV en dessous.
