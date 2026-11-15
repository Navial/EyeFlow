---
title: Fiches d'équipement
parent: guide
order: 55
---
Chaque équipement de l'usine peut avoir sa **fiche** : une page de documentation qui dit à quoi il sert, comment il est réglé, qui contacter. Les fiches vivent dans la documentation, sous cette page, et restent reliées à l'équipement dans le schéma de l'usine.

## Écrire la fiche d'un équipement

La fiche se rédige depuis l'endroit le plus pratique :

- depuis l'écran [Usine](wiki:usine) : cliquez sur l'équipement, puis sur le **crayon** du panneau de détail. Le champ **Documentation** contient la description ;
- depuis la documentation : la fiche est une page comme les autres, sous « Fiches d'équipement ».

**La première description écrite crée la page.** Tant qu'aucune description n'existe, il n'y a pas de page pour l'équipement ; dès qu'on en écrit une, la page est créée avec le nom de l'équipement pour titre. Les fiches se modifient ensuite depuis l'un ou l'autre endroit : c'est le même texte.

Une fiche s'écrit comme n'importe quelle page : gras, listes, tableaux, images, et une version par langue (français, anglais, italien). La version modifiée est celle de la langue dans laquelle on a ouvert la fiche.

> **Droits.** Écrire une fiche demande le droit d'écrire la documentation, et la modifier depuis le panneau de l'usine demande aussi celui de modifier l'usine : administrateurs et responsables. Tout le monde peut la lire.

## Lire la fiche depuis l'usine

Dans le panneau de détail d'un équipement, la section **Documentation** montre le début de la fiche. **Lire la fiche complète** l'ouvre dans la documentation.

## Relier une page à un équipement

Dans l'éditeur d'une page, le bouton **Lien vers un équipement** (la clé à molette) ouvre une liste de recherche : tapez le début du nom, choisissez l'équipement.

- Si du texte est sélectionné, il devient le lien ;
- sinon, le nom de l'équipement est inséré.

Au clic sur le lien, l'application ouvre l'écran **Usine**, avec le panneau de l'équipement ouvert et le diagramme **cadré** sur lui (et ses voisins). Si l'équipement était masqué par un filtre, il est réaffiché.

Sur la fiche elle-même, le bouton **Voir dans l'usine** fait la même chose.

## Retrouver un équipement dans une grande usine

Quand l'usine compte des centaines d'équipements, la documentation sert aussi de moteur de recherche : cherchez le nom ou un mot de la fiche (un emplacement, une référence, un contact) dans la barre de recherche, ouvrez la fiche, puis **Voir dans l'usine**. On peut aussi bâtir une page « Atelier peinture » qui liste, avec des liens, les équipements de cet atelier.

> **À savoir.** Les descriptions déjà présentes dans le fichier de l'usine (`config/usine_demo.yaml`) sont reprises une seule fois en fiches, en français, au chargement de la documentation. Ensuite la fiche fait foi : le fichier n'est plus relu pour cette description.
