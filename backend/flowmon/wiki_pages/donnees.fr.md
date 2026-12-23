---
title: Corriger une donnée
parent: administration
order: 60
---
Pour repérer une valeur fausse et la remplacer, sans rien perdre.

![Les valeurs horaires d'un flux](img:admin-data.png)

## Trouver l'erreur

Choisissez un flux et une période (31 jours au plus). La courbe et le tableau montrent chaque heure, sa provenance et son état : **trou**, **valeur suspecte**, **corrigée**.

## La corriger

![Corriger une valeur](img:data-corriger.png)

1. **Corriger** sur la ligne de l'heure.
2. La nouvelle valeur, et un **motif** (« compteur remplacé à 10 h, valeur lue sur l'ancien »).
3. Enregistrez : coûts, niveaux et graphiques en tiennent compte aussitôt.

On peut aussi remplir une heure restée vide.

## Revenir en arrière

L'onglet **Corrections** liste toutes les corrections, avec leur auteur et leur motif. **Rétablir** remet la valeur d'origine.

## Bon à savoir

- Une valeur corrigée n'est jamais écrasée par le capteur.
- Les lectures du capteur restent intactes : on peut toujours comparer.
- On corrige une heure à la fois. Si des semaines entières sont fausses, le réglage du [capteur](wiki:capteurs) est sans doute en cause : corrigez-le plutôt que les valeurs.
- Les flux calculés (certaines pertes, les livraisons) ne se corrigent pas ici.
