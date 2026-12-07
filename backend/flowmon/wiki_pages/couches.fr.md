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

Le graphe empilé d'**une ressource** sur une période (de 24 heures à 90 jours, ou deux dates libres). Le pas est choisi tout seul ; jusqu'à 100 jours, une bascule **Par jour / Par heure** se trouve au-dessus du graphique (aires par heure, barres sinon).

![Une ressource dans le temps](img:couches-par-ressource.png)

- **Consommation** (affichée au départ) : qui consomme la ressource. **Production** : qui la fournit.
- **Bilan** : ce qui est fourni au-dessus de zéro, ce qui est consommé en dessous.
- Les couleurs suivent le classement des consommateurs de la période : le plus gros en premier. Décocher un équipement ou passer en euros ne repeint rien.
- Tableau des totaux et export CSV en dessous.

## Ce que contient vraiment la période

- Le graphique dessine **toute la période demandée**. Un jour sans aucune mesure reste visible sur fond gris (« pas de mesures »), jamais à zéro.
- Une barre incomplète est atténuée et le dit sous sa date : « 5 h/24 ».
- Un bandeau indique de quand à quand il y a des données et, en euros, pour combien d'heures le **prix est connu**. Les montants ne couvrent que ces heures ; si seuls certains flux ont un prix, il le dit aussi. Le bandeau disparaît quand tout est complet.
- Deux dates libres couvrent au plus 1 100 jours (environ trois ans).

## Non attribué

La couche hachurée **Non attribué** est ce qui entre dans un **relais** (un équipement qui ne fait que distribuer, comme le tableau électrique) moins ce qui est mesuré à sa sortie, pertes déclarées comprises. Elle révèle les départs sans compteur ou sans valeur.

- Un relais est un équipement de l'intérieur de l'usine dont tous les Input de la ressource sont en **transit**. Les stocks, les boucles internes et les zones « Extérieur » n'en sont pas. Un tableau qui injecte son surplus sur le réseau reste un relais.
- L'écart se calcule **heure par heure**. Une heure où un des Input n'a pas de mesure n'est pas calculée, et le bandeau le dit.
- Si les sorties mesurées dépassent l'entrée, la barre affiche 0 et le bandeau le signale.
- En euros, la couche n'existe pas (un écart n'a pas de tarif) : le bandeau rappelle la quantité qui manque aux montants.
- La fiche du relais (mode **Par équipement**) donne le même écart en toutes lettres. L'export CSV ne contient que les valeurs des flux.

