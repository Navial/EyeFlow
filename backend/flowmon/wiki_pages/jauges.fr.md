---
title: Stocks sans capteur
parent: mesures
order: 60
---
Sans sonde, flowmon ne peut ni voir le niveau ni détecter un camion. Il les déduit de ce que vous lui dites :

**niveau = dernier relevé de jauge + livraisons saisies − sorties mesurées**

Ce niveau porte toujours le signe **≈**.

## 1. Relever la jauge

Sur l'écran [Usine](wiki:usine), ouvrez le stock et cliquez sur **Saisir un relevé de jauge** : la date, l'heure et le niveau lu. Sans un premier relevé, il n'y a **pas de niveau** : flowmon ne devine pas un point de départ. 0 est accepté, pour un réservoir vide.

## 2. Saisir chaque livraison

![Saisir une livraison](img:livraison.png)

**Saisir une livraison**, sur l'écran [Prix](wiki:prix) ou dans le panneau du stock :

- la date et l'heure ;
- la quantité reçue ;
- le prix par unité, facultatif : sans prix, la livraison attend dans la liste **À chiffrer**.

Une livraison saisie par erreur se supprime dans la liste.

## 3. Recaler de temps en temps

De petites erreurs s'accumulent. Relevez la jauge une fois par mois : le niveau repart de votre lecture. Le panneau montre l'écart entre ce que flowmon annonçait et ce que vous avez lu. Un écart qui revient toujours dans le même sens désigne un débitmètre à vérifier.

## Bon à savoir

- Il faut que la **sortie** du stock ait une valeur. Si elle manque, la déduction s'arrête jusqu'au relevé suivant.
- L'alerte **Stock bas** fonctionne aussi sur un niveau déduit.
- Livraisons et relevés sont saisis par les administrateurs et les responsables.

Quand une sonde est installée, déclarez-la dans [Capteurs](wiki:capteurs) : le niveau est alors lu, et les livraisons détectées.
