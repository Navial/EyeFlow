---
title: Écran Flux
parent: guide
order: 15
---
Tous les flux de l'usine dans un seul tableau, et **une fiche par flux** pour le configurer : son trajet, d'où vient sa valeur, et comment on la contrôle. C'est ici qu'on répond à la question « ce flux, est-ce que je peux lui faire confiance ? ».

![La liste des flux](img:flux-liste.png)

## La liste

Une ligne par flux, **groupée par ressource** : chaque groupe a son titre (« Électricité (8) ») et ses flux. Les colonnes se trient d'un clic sur leur titre ; le tri joue à l'intérieur de chaque groupe.

| Colonne | Ce qu'elle dit |
|---|---|
| **De → Vers** | les deux équipements reliés |
| **Usage / maximum** | consommation, transit, stockage ou perte, avec son maximum s'il y en a un |
| **Origine de la valeur** | **Mesurée par un capteur**, **≈ Estimée**, **≈ Mixte** (mesure et estimation sur la période), **Relevé manuel**, **Sans capteur** (pertes, livraisons : pas mesurables directement ; dans la démo le simulateur en fournit la valeur, signalée « Valeur de démo (non mesurée) » dans le panneau de détail de la vue Usine ; l'application ne calcule pas encore de bilan), ou **Aucune source** (voir ci-dessous). Dans la démonstration, un badge **Simulé** s'ajoute quand la valeur vient d'un capteur simulé Sur la même ligne, le **nom de la source** qui donne la valeur ; si un capteur en service ne parle pas, une icône d'avertissement le signale, avec « Capteur jamais reçu » ou « Capteur muet depuis 3 h » au survol. Un flux sans valeur affiche « Aucune valeur », avec « capteur jamais reçu » quand c'est la cause. Le tri par origine met en premier ce qu'il y a à traiter (sans valeur, capteur muet, estimations, relevés) et en dernier les capteurs en ordre. |
| **Alertes** | (vide quand il n'y en a pas) les bascules et dérives en cours (voir [Origine de la valeur](wiki:sources)) ; les autres alertes (maximum dépassé, hors ouverture…) sont dans [Alertes](wiki:alertes) |

Au-dessus, une recherche (ressource, équipement ou code) et un filtre par ressource. Dessous, une ligne de pastilles cliquables donne le compte de ce qui demande de l'attention : **Sans valeur**, **Capteur à vérifier**, **Estimés**, **En alerte**, **Sans source**. Un clic filtre la liste (on peut en combiner plusieurs) ; une pastille à zéro n'est pas affichée.

> **« Aucune source » ne veut pas dire « aucune valeur ».** Un flux sans source déclarée ne reçoit de valeurs que par saisie directe, une heure à la fois (vue **Données** de l'[Administration](wiki:administration)) ; il n'y a pas d'import de fichier. La mention signale que flowmon ne sait pas d'où elles viennent, donc qu'il ne peut ni basculer sur une autre source, ni détecter une dérive. Dans la démonstration, tous les flux mesurés ont une source : un capteur **simulé** (badge **Simulé**), et un flux sans source n'y reçoit aucune valeur.

## La fiche d'un flux

Un clic sur une ligne ouvre la fiche. Elle se lit en trois étapes, toujours dans le même ordre.

![La fiche d'un flux : l'étape Valeur](img:flux-fiche-valeur.png)

1. **Trajet** : la ressource, l'équipement de départ et d'arrivée, flux utile ou **perte**, usage (consommation, transit, stockage), maximum (une alerte est levée quand une consommation le dépasse), **seuil de stock bas** pour un stockage, description. Le trajet ne change plus après la création, parce qu'il identifie le flux et son historique ; l'usage, le maximum, la perte et la description restent modifiables.
2. **Valeur** : les sources du flux, par ordre de priorité. On y ajoute un capteur, une estimation ou un relevé manuel (voir [Origine de la valeur](wiki:sources)).
3. **Contrôle** : l'**écart toléré** de chaque source et l'historique des alertes.

![L'étape Contrôle : écart toléré et alerte de dérive](img:flux-controle.png)

Un lien direct ouvre une étape précise : `#/flux?flow=<code>&step=controle`.

## Créer un flux

**Ajouter ▸ Flux** (ou **Nouveau flux** sur cet écran) lance un assistant en deux temps :

1. **Trajet** : ressource, équipement de départ, équipement d'arrivée, usage. Si le flux existe déjà, l'assistant le dit et propose d'ouvrir sa fiche.
2. **Première source** : capteur, estimation, relevé manuel, ou **Plus tard**. Dans ce dernier cas, le flux apparaît dans la liste avec la mention « Aucune source ».

![L'assistant de création](img:flux-assistant.png)

## Qui peut quoi

Tout le monde peut **consulter** l'écran. **Modifier** un flux, ajouter une source ou régler l'écart toléré demande le droit de modifier la configuration (administrateurs et responsables). Sans ce droit, les champs sont en lecture seule.

> **Côté fichier.** Les modifications sont écrites dans le fichier de l'usine, comme pour tout le reste ; un flux retiré du fichier est désactivé et son historique reste. Voir le [guide technique](wiki:technique).
