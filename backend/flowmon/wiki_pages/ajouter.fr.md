---
title: Ajouter et modifier l'usine
parent: guide
order: 50
---
Les administrateurs et les responsables peuvent faire évoluer l'usine sans toucher à un fichier : le bouton **Ajouter** (en haut à droite) crée, la modification se fait depuis l'élément concerné.

![Le menu Ajouter](img:menu-ajouter.png)

## Ce qu'on peut ajouter

| Élément | À quoi ça sert |
|---|---|
| **Équipement** | une chaudière, un fournisseur, une cuve, une sortie… et ses flux |
| **Ressource** | électricité, eau, matière… avec unité, couleur et pictogramme |
| **Zone** | un regroupement d'équipements (un niveau de zoom) |
| **Flux** | une flèche entre deux éléments, pour une ressource ; ouvre l'assistant de l'écran [Flux](wiki:flux) (trajet, puis première source de valeur) |
| **Projet** | une autre usine, vide ou reprenant ressources et équipements d'une usine existante |

## Créer un équipement

Le formulaire demande le nom, la zone, le pictogramme, puis ses flux. Le **nom** est un seul texte, identique dans toutes les langues de l'interface ; il doit être **unique** parmi les équipements (une zone ou une ressource peut porter le même nom qu'un équipement), sans tenir compte des majuscules ni des espaces au début ou à la fin. Le formulaire le signale tout de suite si le nom est déjà pris. Même règle pour les zones (entre elles) et les ressources (entre elles).

Un élément plus ancien peut encore avoir un nom traduit (français, anglais, italien) dans le fichier de l'usine : le formulaire montre son nom français, et l'enregistrer remplace les traductions par ce seul nom. Les éléments qu'on n'enregistre pas gardent leurs traductions. La description d'un flux (écran [Flux](wiki:flux)) suit la même règle, sans obligation d'unicité. Le champ **Documentation** permet de rédiger tout de suite la fiche de l'équipement (rôle, réglages, maintenance…) : voir [Fiches d'équipement](wiki:equipements).

Le choix du **pictogramme** propose d'abord les **symboles techniques**, rangés par famille (stockage, machines, chaleur et froid, électricité, instruments…), puis les pictogrammes. Une ressource a aussi ses propres symboles (vapeur, liquide, gaz, granulés…). Dans la vue schématique, un pictogramme courant est remplacé par le symbole équivalent ; un symbole technique choisi est toujours respecté.

![Le formulaire d'un équipement](img:formulaire-equipement.png)

> **À savoir.** Les flux ne sont jamais repris quand on copie une usine : on les retrace dans le nouveau projet, avec **Ajouter > Flux**.

## Les projets (plusieurs usines)

Le sélecteur **Projet** (en haut à gauche) permet de passer d'une usine à l'autre. Chaque projet a ses propres équipements, mesures et documentation ; les comptes, eux, sont communs.

![Changer de projet](img:menu-projets.png)

Le nom, la description, les horaires et la suppression d'une usine se règlent dans [Paramètres de l'usine](wiki:projet). Un projet neuf est vide : il se remplit en ajoutant des ressources, des zones, des équipements, puis les flux entre eux. Les valeurs apparaissent quand des mesures arrivent.

## Ranger l'ordre des équipements

Dans le filtre **Zones et équipements**, une poignée à gauche de chaque ligne permet de glisser un équipement ou une zone pour changer l'ordre du diagramme.

> **Côté fichier.** Tout cela est écrit dans le fichier de l'usine (`config/usine_demo.yaml`). Retirer un équipement le désactive : elle disparaît du diagramme mais ses mesures restent. Détails dans le [guide technique](wiki:technique).
