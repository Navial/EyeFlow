---
title: Les relevés manuels
parent: mesures
order: 30
---
Beaucoup de compteurs n'ont pas de sortie électronique. Il suffit de les lire de temps en temps.

## Relever un index

L'**index** est le chiffre affiché par le compteur.

1. Ouvrez le [flux](wiki:flux), étape **Valeur**. S'il n'y a pas encore de source manuelle : **Ajouter une source > Manuel**.
2. Cliquez sur **Saisir un relevé** : date, heure, index.
3. Au relevé suivant, flowmon calcule la différence et la **répartit sur les heures** entre les deux, à parts égales ou selon un profil horaire.

Il faut donc **deux relevés** pour obtenir une première valeur. Le total entre deux relevés est exact ; sa répartition heure par heure est une hypothèse.

Relevez toujours au même rythme, par exemple chaque lundi matin. Entre le dernier relevé et aujourd'hui, le flux n'a pas de valeur manuelle : une estimation en deuxième source comble l'attente, et ses heures sont recalculées au relevé suivant.

## Saisir une quantité par jour

Au moment de créer la source manuelle, on peut choisir **quantité par jour** au lieu de l'index. On indique alors ce qui a été consommé chaque jour.

- Ces valeurs portent le signe **≈** : elles ne viennent pas d'un compteur.
- Un jour sans saisie reste sans valeur ; ce n'est pas un zéro.
- Ce choix ne change plus après la création.

## Une erreur de saisie

Dans la même fenêtre, un relevé se supprime puis se ressaisit ; une journée se modifie ou se supprime. Les heures concernées sont recalculées aussitôt.

Pour corriger une seule heure d'un flux mesuré par un capteur, c'est un autre outil : [Corriger une donnée](wiki:donnees).
