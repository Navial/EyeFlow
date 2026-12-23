---
title: Consommations
parent: guide
order: 20
---
Pour une ressource et une période : combien, qui, quand.

![La vue d'ensemble d'une ressource](img:consommations.png)

## Les réglages

- **Ressource** : les premières sont en accès direct, les autres dans la liste.
- **Période** : 24 heures, 7, 30 ou 90 jours, ou deux dates (trois ans au plus).
- **Valeur** : la quantité ou les euros, si la ressource a un prix.
- **Exporter en CSV** : les valeurs de chaque flux, à ouvrir dans un tableur.

## Les quatre chiffres du haut

- **Entré dans l'usine** : ce qui est arrivé pendant la période.
- **Mesuré par équipement** : la part dont on connaît le consommateur.
- **Non mesuré** : la différence entre les deux.
- **Pendant que l'usine est fermée** : ce qui coule hors des [horaires d'ouverture](wiki:projet). C'est souvent la première piste d'économie.

## Qui consomme ?

Les équipements sont classés du plus gros au plus petit. La partie claire de la barre est consommée usine fermée. Un clic sur un nom ouvre sa fiche. À droite, **D'où vient** la ressource : réseau, panneaux solaires, chaudière…

Les équipements sont comparés **sur les mêmes heures**, celles où l'arrivée est mesurée. La page signale ce qui a été consommé en dehors.

## Jour par jour

![Le détail jour par jour](img:consommations-jours.png)

- Fond gris : l'usine est fermée.
- Barre atténuée avec « 5 h/24 » : la journée n'a que cinq heures de valeurs.
- Jour sans barre, « pas de mesures » : on ne sait pas, ce n'est pas zéro.
- Au-dessus du graphique, un bandeau prévient si des valeurs ou des prix manquent.

Jusqu'à 100 jours, on peut passer **par heure**.

## « Non mesuré », d'où cela vient

Un équipement qui ne fait que distribuer, comme un tableau électrique, reçoit autant qu'il redonne. S'il reçoit 100 kWh et que ses départs mesurés totalisent 97 kWh, il manque 3 kWh : un départ sans compteur, ou un compteur muet. flowmon fait ce calcul heure par heure et montre l'écart en hachures.

Un écart qui grossit mérite une vérification : nouveau branchement, compteur en panne, fuite.

## La fiche d'un équipement

![La fiche d'une chaudière](img:fiche.png)

- **Reçoit** et **Fournit** : une ligne par flux, avec sa quantité, sa part et son coût. **Flux ↗** ouvre la fiche du flux, pour savoir d'où vient le chiffre. Les barres ne se comparent qu'au sein d'une ressource.
- **Rendement** : seulement si une transformation a été déclarée (mazout vers vapeur, par exemple). Il est calculé sur les heures où tout est mesuré, et comparé à la valeur attendue.
- **Consommation usine fermée** et **Coût connu des Input**.
- **Voir sur le plan** revient à l'écran Usine, centré sur l'équipement.

Pour un stock, la différence entre ce qui entre et ce qui sort est une variation de niveau, pas une perte.
