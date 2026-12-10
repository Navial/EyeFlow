---
title: Écran Prix
parent: guide
order: 35
---
Où chaque prix est défini, ce qu'il vaut aujourd'hui et comment il a évolué, y compris le prix de chaque plein des stocks livrés. L'écran ne cible aucune ressource en particulier : électricité, mazout, eau, matière première… toutes se règlent de la même façon, et vous pouvez en ajouter d'autres.

![L'écran Prix](img:prix.png)

> **Droits.** Les prix sont visibles par les administrateurs, responsables et lecteurs ; seuls les administrateurs et responsables peuvent les modifier. Le rôle « ouvrier » n'y a pas accès.

## Lire l'écran

À gauche, **toutes les ressources** de l'usine, avec leur prix actuel et leur rythme. Une ressource **sans prix** est signalée : ses coûts ne sont pas calculés (ils restent inconnus, jamais comptés à zéro). À droite, le détail de la ressource choisie :

- une carte par **ligne de prix** : le prix maintenant, son rythme, **d'où il vient** (fichier d'usine, saisi dans l'application, calculé depuis les livraisons), s'il est estimé, et le prochain changement connu ;
- l'**historique** : toutes les versions, avec leur date de début ;
- la **courbe** : le prix jour par jour (une interruption = un jour sans prix, pas un prix nul) ;
- les **séries de prix** de la ressource (voir plus bas).

## Où un prix s'applique

Trois portées, de la plus large à la plus précise. Quand plusieurs prix s'appliquent à la même heure, **le plus précis gagne** :

1. **Toute l'usine** : un prix pour la ressource, partout où elle est consommée.
2. **Un équipement** : un prix pour tout ce qui sort de cet équipement (un stock, un fournisseur).
3. **Un flux précis** : un prix pour un seul flux entre deux équipements.

On peut aussi marquer un prix comme **revenu** (vente, injection) plutôt que comme coût.

## Les cinq rythmes

| Rythme | Ce que c'est | Exemple |
|---|---|---|
| **Fixe** | Une valeur, jusqu'à ce que vous en saisissiez une autre | Eau, polystyrène |
| **Grille horaire** | Le prix dépend du jour et de l'heure (24 h × 7 jours), avec les plages que vous définissez | Heures pleines et creuses |
| **Prix du marché** | Le prix suit une série de valeurs, avec un coefficient et un supplément | Électricité indexée sur une série de prix saisie |
| **Période limitée** | Un prix valable entre deux dates | Promotion, estimation en attendant la facture |
| **Par livraison** | Moyenne pondérée de vos livraisons, calculée à partir des pleins détectés | Mazout |

Le rythme « par livraison » n'est pas à créer : il apparaît tout seul pour les stocks dont les pleins sont détectés. Le prix de chaque plein se saisit dans la section **Pleins et livraisons** de cet écran (voir plus bas).

## Ajouter ou changer un prix

Le bouton **Ajouter un prix** (ou **Changer le prix** sur une ligne) ouvre un assistant en trois étapes : *où* le prix s'applique, *comment* il évolue (le rythme), puis le formulaire de ce rythme.

**Règle d'or : on ne réécrit jamais le passé.** Changer un prix, c'est ajouter une **nouvelle version à partir d'une date** ; la version précédente se termine ce jour-là et les coûts déjà calculés ne bougent pas. Une version saisie dans l'application peut être **corrigée** ou **supprimée** (la précédente reprend alors sa place). Les versions venues du fichier d'usine ne se modifient pas ici : on ajoute une nouvelle version par-dessus.

Pour la **grille horaire**, on définit des plages (nom + prix : « Heures pleines », « Heures creuses »…), puis on les peint sur la semaine en cliquant ou en glissant ; un clic sur un jour ou une heure remplit toute la ligne ou la colonne. Les 168 heures de la semaine doivent toutes avoir une plage : un trou serait un coût inconnu.

Un prix peut être marqué **estimé** : c'est un prix provisoire, signalé à l'écran, en attendant la facture.

## Séries de prix (prix du marché)

Une **série** est une suite de prix datés, par heure ou par jour. Un prix « marché » la suit : *prix appliqué = valeur de la série × coefficient + supplément* (taxes, marge, transport…). On crée une série par ressource, puis on la remplit :

- **un prix sur une période** : le même prix pour chaque jour entre deux dates ;
- **coller une liste** : une ligne par jour ou par heure, `date ; prix` (un copier-coller depuis un tableur fonctionne).

Les séries du fichier d'usine ne se modifient pas ici. Aucune série ne se remplit automatiquement : ses valeurs sont celles que vous saisissez (dans la démonstration, celles du simulateur). Une série dont la dernière valeur date de plus de 48 heures est signalée : les heures récentes n'ont alors pas de prix.

## Pleins et livraisons : le prix de chaque plein

Sous la liste des ressources, la section **Pleins et livraisons** liste les pleins des stocks livrés (citerne, silo…), détectés par le capteur de niveau ou saisis à la main, avec leur date, leur quantité, leur prix, leur total et leur état (**à chiffrer**, **chiffré**, **pas une livraison**). C'est ici qu'on saisit ou corrige le prix d'un plein, et qu'on saisit une livraison reçue dans un stock sans capteur (**Saisir une livraison**). Un prix marqué « fictif » a été inventé par le simulateur pour l'historique. Détails : [Stocks livrés et pleins](wiki:stocks).

La section n'apparaît que si l'usine a des stocks livrés. Le rappel « pleins à chiffrer » de l'écran [Facture](wiki:couts) y mène directement. Les lecteurs voient la liste ; seuls les administrateurs et responsables chiffrent et saisissent.

## Bon à savoir

- Tous les écrans qui montrent des euros (diagramme, Facture, Consommations) utilisent ces prix : un changement se répercute immédiatement.
- L'ancienne comparaison de « scénarios » de contrats n'existe plus : pour tester un autre prix, ajoutez-le à partir d'une date.
