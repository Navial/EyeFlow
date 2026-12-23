---
title: Écran Consommations
parent: guide
order: 20
---
Quand le diagramme de l'usine ne suffit plus, **Consommations** répond à trois questions sur une ressource : combien, qui, quand.

## La vue d'ensemble

Trois réglages : la **ressource** (les premières de la configuration en accès direct, les autres dans la liste), la **période** (de 24 heures à 90 jours, ou deux dates libres) et l'**unité** (quantité ou euros). L'export CSV donne les valeurs des flux, au pas affiché. En euros, un équipement mesuré mais sans prix est signalé comme tel.

![Une ressource dans le temps](img:couches-par-ressource.png)

- **Chiffres clés** : ce qui est entré dans l'usine (ou sorti d'un stock, ou produit sur place), ce qui est mesuré par équipement, le non mesuré et ce qui est consommé **usine fermée**.
- **Qui consomme ?** : les équipements du plus gros au plus petit. La partie claire d'une barre est consommée usine fermée. Un clic sur un nom ouvre sa fiche.
- **D'où vient la ressource ?** : les origines (réseau, panneaux solaires, chaudière, citerne...). Une livraison dans un stock n'est pas une consommation. Les filtres d'équipements et de pertes ne changent pas ces origines.
- **Jour par jour** (ou heure par heure, bascule jusqu'à 100 jours) : barres empilées sur toute la période, bande grise quand l'usine est fermée.
- « Usine fermée » suit les horaires des [paramètres de l'usine](wiki:projet) ; sans horaires déclarés, ces indications n'apparaissent pas. Une heure ouverte en partie compte comme ouverte.
- Les couleurs suivent le classement des consommateurs de la période. Décocher un équipement ou passer en euros ne repeint rien.

## La fiche d'un équipement

Elle s'ouvre en cliquant sur un nom dans la vue d'ensemble, ou avec **Voir la fiche** dans le panneau de l'Usine. Un lien direct est possible : `#/consommations?entity=chaudiere`. **Voir sur le plan** revient au diagramme de l'usine, centré sur l'équipement.

- **Rendement** : seulement pour une conversion déclarée dans la configuration (par exemple mazout vers vapeur). C'est la sortie utile, hors pertes, divisée par l'Input, sur les seules heures où tous ces flux sont mesurés. La valeur nominale configurée est rappelée à côté.
- **Consommé usine fermée** : pour la première ressource d'énergie que l'équipement consomme.
- **Coût connu des Input** : au tarif de chaque heure. La fiche dit quand un prix manque.
- **Input et Output** : une ligne par flux, avec la quantité, sa part, le coût et l'équipement à l'autre bout (cliquable). Les barres ne se comparent qu'à l'intérieur d'une même ressource. Un flux sans mesure est écrit « aucune valeur », jamais 0 ; un flux mesuré en partie indique ses heures (« mesuré 20 h sur 168 »).
- **Relais** (tableau électrique) : entrée, sorties mesurées et écart. Pour un **stock**, la différence entre Input et Output est une variation de niveau, pas un écart.
- **Jour par jour** : une ressource à la fois, avec les mêmes conventions que la vue d'ensemble.
- L'export CSV donne les totaux par flux sur la période.

## Ce que contient vraiment la période

- Le graphique dessine **toute la période demandée**. Un jour sans aucune mesure reste visible sur fond gris (« pas de mesures »), jamais à zéro.
- Une barre incomplète est atténuée et le dit sous sa date : « 5 h/24 ».
- Un bandeau indique de quand à quand il y a des données et, en euros, pour combien d'heures le **prix est connu**. Les montants ne couvrent que ces heures ; si seuls certains flux ont un prix, il le dit aussi. Le bandeau disparaît quand tout est complet.
- Deux dates libres couvrent au plus 1 100 jours (environ trois ans).

## Non mesuré

La couche hachurée **Non mesuré** est ce qui entre dans un **relais** (un équipement qui ne fait que distribuer, comme le tableau électrique) moins ce qui est mesuré à sa sortie, pertes déclarées comprises. Elle révèle les départs sans compteur ou sans valeur.

- Un relais est un équipement de l'intérieur de l'usine dont tous les Input de la ressource sont en **transit**. Les stocks, les boucles internes et les zones « Extérieur » n'en sont pas. Un tableau qui injecte son surplus sur le réseau reste un relais.
- L'écart se calcule **heure par heure**. Une heure où un des Input n'a pas de mesure n'est pas calculée, et le bandeau le dit.
- Si les sorties mesurées dépassent l'entrée, la barre affiche 0 et le bandeau le signale.
- En euros aussi la ligne reste : le courant sans compteur est chiffré au prix de chaque heure (estimation, marquée « ≈ »).
- Les équipements sont comparés sur les mêmes heures, celles où l'arrivée est mesurée ; la page dit ce qui a été consommé en dehors.
- La fiche du relais donne le même écart en toutes lettres. L'export CSV ne contient que les valeurs des flux.

