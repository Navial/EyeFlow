---
title: Prix
parent: guide
order: 60
---
À quel prix flowmon compte chaque ressource, aujourd'hui et dans le passé.

![Les prix d'une ressource](img:prix-fiche.png)

À gauche, les ressources et leur prix du moment. Une ressource **sans prix** n'a pas de coût calculé : son coût est inconnu, pas nul. Quand une ressource a plusieurs prix sans prix général, la liste montre le plus bas et le plus haut. À droite, les prix de la ressource choisie.

## Où s'applique un prix

1. **Toute l'usine** : partout où la ressource est consommée.
2. **Un équipement** : tout ce qui en sort (les panneaux solaires, une citerne).
3. **Un flux précis**.

Si plusieurs prix conviennent, **le plus précis l'emporte**. Un prix peut être marqué comme **revenu** : c'est le cas de l'électricité revendue.

## Comment il évolue

| Rythme | Pour quoi | Exemple |
|---|---|---|
| **Fixe** | une valeur jusqu'à nouvel ordre | l'eau |
| **Grille horaire** | un prix selon le jour et l'heure | heures pleines et creuses |
| **Prix du marché** | une suite de prix datés, avec un coefficient et un supplément | électricité indexée |
| **Période limitée** | un prix entre deux dates | une promotion |
| **Par livraison** | la moyenne des livraisons en stock, calculée toute seule | le mazout |

## Changer un prix

![L'assistant de prix](img:prix-assistant.png)

**Changer le prix** ou **Ajouter un prix** ouvre un assistant : où, comment, puis la valeur et sa **date de début**.

**On ne réécrit jamais le passé** : la nouvelle version commence à sa date, l'ancienne s'arrête là, et les coûts déjà calculés ne bougent pas. Une version saisie par erreur se corrige ou se supprime dans l'**Historique**. Une version marquée « Fichier du projet » ne se modifie pas ici : ajoutez une version par-dessus.

Pour une **grille horaire**, créez vos plages (nom et prix) puis peignez-les sur la semaine. Les 168 heures doivent être remplies.

En attendant une facture, cochez **estimé** : le prix est utilisé, et signalé comme provisoire.

## Voir l'évolution

**Courbe** montre le prix jour par jour. Une interruption est un jour sans prix.

![La courbe d'un prix](img:prix-courbe.png)

## Les séries de prix

Un prix du marché s'appuie sur une **série** de valeurs, par heure ou par jour. On la remplit à la main : un même prix sur une période, ou une liste collée depuis un tableur (`date ; prix`). Elle ne se met pas à jour toute seule ; si sa dernière valeur date de plus de 48 heures, l'écran le signale.

## Pleins et livraisons

![Les livraisons à chiffrer](img:pleins.png)

En bas de l'écran, la liste des livraisons reçues. Pour chacune, saisissez le **prix par unité** ; le total suit. Un prix de 0 est refusé : un prix inconnu n'est pas gratuit.

| État | Que faire |
|---|---|
| **À chiffrer** | **Saisir le prix**, facture du fournisseur en main |
| **Chiffré** | rien ; **Corriger** en cas d'erreur |
| **Pas une livraison** | la hausse de niveau n'était pas un achat |

**Saisir une livraison** sert aux stocks sans capteur de niveau. Tout le mécanisme est décrit dans [Stocks et livraisons](wiki:stocks).

Les lecteurs voient les prix, les administrateurs et responsables les modifient, les ouvriers n'y ont pas accès.
