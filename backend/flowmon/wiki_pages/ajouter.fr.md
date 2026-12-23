---
title: Ajouter et modifier
parent: configurer
order: 20
---
Le bouton **Ajouter**, en haut à droite, crée tous les éléments du projet.

![Le menu Ajouter](img:menu-ajouter.png)

Pour **modifier** : cliquez sur l'équipement ou la flèche, puis sur le crayon. Pour une ressource ou une zone, le crayon se trouve sur sa ligne dans les menus de filtre.

## Règles communes

- **Le nom** est le même dans toutes les langues et doit être unique parmi les éléments du même type.
- **Le code** est proposé d'après le nom. C'est l'identifiant technique ; il ne change plus.

## Un équipement

![Le formulaire d'un équipement](img:form-equipement.png)

Nom, zone, pictogramme et **documentation** (sa [fiche](wiki:equipements)). En bas du formulaire, **+ Input** et **+ Output** ajoutent ses flux en une fois.

![Les flux d'un équipement](img:form-equipement-flux.png)

## Une ressource

![Le formulaire d'une ressource](img:form-ressource.png)

- **Unité** : celle des mesures et des prix. La changer plus tard ne convertit rien.
- **Famille** : le groupe dans le filtre des ressources.
- **Euros** : à cocher pour voir ses coûts sur les écrans Usine et Consommations. Il faut aussi un [prix](wiki:prix).

## Une zone

![Le formulaire d'une zone](img:form-zone.png)

Une zone peut en contenir d'autres. Le champ **Extérieur de l'usine** marque les zones d'où l'on reçoit (**Input**) et vers lesquelles on envoie (**Output**). Une zone vide n'apparaît pas sur le schéma.

## Un flux

Il se crée avec l'assistant décrit dans [Flux](wiki:flux).

## Changer l'ordre d'affichage

Dans les menus **Zones et équipements** et **Ressources**, saisissez la poignée à gauche d'une ligne et glissez-la. L'ordre vaut pour tout le monde et influence le dessin de l'usine.

## Supprimer un élément

Ouvrez l'élément avec le crayon (ou la fiche du flux, étape **Trajet**), puis **Supprimer**. Il faut le même droit que pour le modifier.

| Élément | Ce qui se passe |
|---|---|
| **Flux** | supprimé avec ses prix particuliers |
| **Équipement** | supprimé avec tous ses flux ; la fenêtre en donne la liste avant de confirmer |
| **Zone** | doit d'abord être vide |
| **Ressource** | ne doit plus servir à aucun flux |

![Confirmer la suppression d'un équipement](img:supprimer-equipement.png)

L'élément disparaît des écrans, mais **son historique est conservé** : les mesures restent en base et les factures passées ne changent pas. Si l'estimation d'un autre flux s'appuie sur ce que vous supprimez, l'application refuse et vous dit laquelle corriger d'abord.

Pour simplement ne plus le voir, décochez-le dans les filtres.
