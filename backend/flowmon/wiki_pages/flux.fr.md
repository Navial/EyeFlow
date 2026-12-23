---
title: Flux
parent: guide
order: 30
---
La liste de tous les flux et, pour chacun, une fiche qui répond à la question : **peut-on se fier à ce chiffre ?**

![La liste des flux](img:flux.png)

## La liste

Les flux sont groupés par ressource. La colonne **Origine de la valeur** est la plus utile :

| Mention | Sens |
|---|---|
| **Mesurée par un capteur** | la valeur vient d'un appareil |
| **≈ Estimée** | elle est calculée |
| **≈ Mixte** | mesurée une partie du temps, estimée le reste |
| **Relevé manuel** | un index lu sur place |
| **Sans capteur** | perte ou livraison, qui ne se mesure pas directement |
| **Aucune source** | personne n'a encore dit d'où vient la valeur |

Les pastilles au-dessus du tableau (**Sans valeur**, **Capteur à vérifier**, **Estimés**, **En alerte**, **Sans source**) filtrent d'un clic ce qui demande de l'attention. Une pastille à zéro ne s'affiche pas.

## La fiche en trois étapes

Sous le titre, des liens mènent aux fiches des deux équipements et, si vous pouvez corriger les données, aux [valeurs heure par heure](wiki:donnees).

### 1. Trajet

![L'étape Trajet](img:flux-trajet.png)

La ressource, le départ, l'arrivée, l'[usage](wiki:notions) et un **maximum** facultatif : la quantité par heure à ne pas dépasser, ou la capacité s'il s'agit d'un stock. Un dépassement ouvre une [alerte](wiki:regles-alertes). Pour un stock, on règle aussi ici le **seuil de stock bas**.

Le départ, l'arrivée et la ressource ne changent plus après la création : ils identifient l'historique. Pour un autre trajet, créez un nouveau flux. **Supprimer** retire le flux des écrans sans effacer son [historique](wiki:ajouter).

### 2. Valeur

![L'étape Valeur](img:flux-valeur.png)

Les sources du flux, dans l'ordre où elles sont essayées, et leur historique comparé. C'est ici qu'on ajoute un capteur, une estimation ou un relevé. Voir [D'où vient une valeur](wiki:sources).

### 3. Contrôle

![L'étape Contrôle](img:flux-controle.png)

L'**écart toléré** entre chaque source et celle qui sert de comparaison, et la liste des bascules et dérives passées.

## Créer un flux

**Nouveau flux**, ou **Ajouter > Flux**.

![La création d'un flux](img:flux-nouveau.png)

1. **Trajet** : ressource, départ, arrivée, usage. Si ce flux existe déjà, l'application propose de l'ouvrir.
2. **Première source** : capteur, estimation, relevé manuel, ou **Plus tard**.

Modifier un flux demande le [droit de configuration](wiki:roles). Sans lui, la fiche se consulte.
