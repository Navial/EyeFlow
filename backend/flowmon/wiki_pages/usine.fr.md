---
title: Écran Usine
parent: guide
order: 10
---
Le diagramme de toute l'usine : les zones sont des cadres, les équipements des vignettes, les flux des flèches. **Couleur = ressource, épaisseur = quantité** de l'heure choisie.

![Vue détaillée : les valeurs apparaissent sur les flèches quand on zoome](img:usine-vue-detaillee.png)

## Lire le diagramme

- **Zoomer** (molette ou boutons en bas à gauche) : de loin, seuls les noms restent ; plus près, des pastilles de valeurs ; tout près, les quantités et unités sur chaque flèche.
- **Zone** : un clic sur son titre zoome dessus ; le bouton « – » la replie en un seul bloc (les flux sont alors additionnés).
- **Tout replier / Tout déplier** : pour passer d'une vue d'ensemble aux détails.
- **Sens** : horizontal ou vertical.
- **Détaillé ou Schématique** : la vue schématique est un schéma technique, sans cartes ni valeurs :
  - chaque équipement est un **symbole** (cuve, pompe, compresseur, échangeur…) avec son nom ; le niveau connu d'un stock remplit la cuve ;
  - une ressource sort d'un équipement par **une seule conduite**, qui se ramifie vers ses destinations ; toutes les conduites ont la même épaisseur ;
  - une ligne **grise** n'a pas de flux à cette heure, ou aucune valeur ; une ligne en **tirets** est une perte ;
  - passer sur un équipement isole ses flux et affiche leurs quantités.

![Vue schématique](img:usine-vue-schematique.png)

## Valeurs mesurées et valeurs estimées

Une valeur précédée de **≈** n'est pas une mesure : elle est estimée (en tout ou en partie), par exemple parce qu'un compteur est en panne et qu'une autre source a pris le relais. Voir [Origine de la valeur d'un flux](wiki:sources).

## Choisir l'heure

La barre d'heure permet de choisir un jour et une heure, d'avancer pas à pas, de lancer la lecture heure par heure, ou de revenir aux **dernières données** : le bouton affiche la dernière heure terminée présente en base et relit la base chaque minute. Il ne porte la mention **En direct** (point vert) que si la simulation de la démonstration tourne et est à jour ; sans simulation, rien n'arrive tout seul dans la base.

> **À savoir.** L'usine de démonstration est fermée la nuit et le dimanche : des flux presque nuls à ces heures-là sont normaux (les fuites d'air et la veille de la chaudière continuent).

## Filtrer

- **Zones et équipements** : un menu à cases en arborescence (usine, zone, équipement), avec recherche, « Tout cocher » et « Tout décocher ». On peut y glisser un équipement pour changer son ordre.
- **Ressources** : même principe, regroupé par famille (Énergie, Fluides industriels, Eau, Matières).
- **Pertes** et **Animation** : deux cases pour afficher ou masquer les pertes et le mouvement des flèches.

![Le filtre Zones et équipements](img:menu-zones-equipements.png)

## Le détail d'un équipement

Un clic sur un équipement ou une flèche ouvre un panneau : flux de l'heure, bilan des 7 derniers jours et, pour une cuve, son niveau. Pour un flux, le panneau montre aussi **d'où vient sa valeur** (section **Sources**, avec les alertes en cours) et le bouton **Configurer ce flux** ouvre sa fiche sur l'écran [Flux](wiki:flux). Sous le bilan, la **Documentation** montre le début de la fiche de l'équipement ; « Lire la fiche complète » l'ouvre dans la documentation, et le crayon permet de la rédiger ou de la corriger (voir [Fiches d'équipement](wiki:equipements)).

![Panneau de détail d'un équipement](img:usine-panneau-equipement.png)

## Les euros

Le bouton **Euros** affiche la valeur de chaque flux et, en haut, la **facture réelle** : achats au réseau moins l'injection du surplus solaire, pour l'heure et pour la journée. Les montants sur les flèches sont des valeurs au tarif du réseau (le solaire entre à 0 €, une sortie peut donc dépasser une entrée) ; seule la bande du haut représente de l'argent réellement dépensé.

![Vue en euros](img:usine-euros.png)

## Stocks livrés : le plein détecté

Quand le niveau d'une citerne ou d'un silo livré monte, flowmon détecte un **plein** et demande son prix (fenêtre orange). Détails, états et recoupement du niveau : voir [Stocks livrés et pleins](wiki:stocks).

![Un plein détecté, en attente de prix](img:usine-plein-detecte.png)
