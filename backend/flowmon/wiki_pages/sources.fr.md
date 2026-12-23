---
title: Origine de la valeur d'un flux
parent: guide
order: 16
---
Un flux peut avoir **plusieurs sources** : un compteur, un deuxième compteur de secours, une estimation, un relevé fait à la main. flowmon choisit pour chaque heure **la meilleure valeur disponible**, la marque clairement quand elle est estimée, et prévient quand deux sources ne racontent plus la même histoire.

## Trois types de source

| Type | C'est… | Exemple |
|---|---|---|
| **Capteur** | un appareil de mesure qui envoie ses lectures à flowmon | compteur d'énergie de la chaudière |
| **Estimation** | une valeur calculée, quand il n'y a pas de mesure | puissance nominale × temps de marche |
| **Manuel** | l'index d'un compteur relevé à la main | compteur d'eau de ville relevé chaque lundi |

Les cinq **méthodes d'estimation** :

| Méthode | Principe |
|---|---|
| **Débit fixe** | la même quantité chaque heure, éventuellement seulement certains jours et certaines heures |
| **Ratio d'un autre flux** | la valeur d'un autre flux × un ratio (+ un décalage) ; l'air d'une formeuse suit son électricité |
| **Puissance nominale** | le débit à pleine charge, compté seulement quand un autre flux montre que la machine tourne |
| **Profil horaire** | un total par jour réparti sur les heures selon une journée type (semaine, week-end) ; le total peut être calé sur les relevés manuels |
| **Bilan de stock** | ce qui entre ou sort d'une cuve, déduit de la variation de son niveau et de ses autres flux ; par exemple l'eau produite par un osmoseur = hausse de la cuve + eau qui en est partie |

Le **bilan de stock** demande un capteur de niveau sur la cuve. Une sonde n'est précise qu'à 1 % près : la valeur est donc une **moyenne** sur les dernières heures (réglable), pas le débit de l'heure exacte ; le total, lui, reste juste dans la durée. S'il manque le niveau ou la valeur d'un autre flux de la cuve, l'estimation n'a pas de valeur, sauf pour les flux que vous déclarez nuls et pour une livraison (pas de plein détecté = rien de livré).

Un **relevé manuel** se saisit sous forme d'**index** (le chiffre du compteur). flowmon répartit la consommation entre deux relevés sur les heures qui les séparent, à parts égales ou selon un profil horaire.

Une source manuelle peut aussi se saisir en **quantité par jour** (choix fait à la création, non modifiable ensuite) : on indique la quantité estimée de chaque jour de l'usine, et flowmon la répartit sur les heures de ce jour, à parts égales ou selon un profil horaire. Ces valeurs sont toujours marquées **estimées** (≈). Un jour sans saisie reste sans valeur (jamais 0) ; un jour futur est refusé.

## Quelle valeur est affichée ?

Les sources d'un flux ont une **priorité** (1 = utilisée en premier). Pour chaque heure, la valeur affichée est celle de **la première source qui a une valeur**. Si le capteur principal se tait, la source suivante prend le relais **automatiquement**, et quand il revient, il reprend sa place.

![Priorité et bascule : qui fournit la valeur, heure par heure](img:sources-principe.png)

- Un capteur (ou un relevé manuel) a un **délai avant bascule** (3 heures par défaut) : on laisse à la valeur le temps d'arriver avant de passer à la source suivante.
- Une **estimation** calculée à partir d'un autre flux ou du niveau d'un stock attend **1 heure** (fixe) : son capteur peut être un peu en retard. Les autres estimations n'attendent pas.
- Si la valeur arrive après la bascule, les heures concernées sont **recalculées** et la source prioritaire reprend sa place, sans rien valider.
- Une source **Prévue** (pas encore installée), **En défaut** ou **Retirée** ne fournit jamais de valeur ; un capteur de flux dans l'un de ces états refuse aussi les lectures envoyées.
- Dans la démonstration, les capteurs sont **simulés** : leurs valeurs sont générées, d'où le badge **Simulé** dans la liste des flux. Un flux mesuré sans aucune source n'a pas de valeur.
- Les valeurs de toutes les sources sont conservées : on peut les comparer, même quand ce n'est pas elles qui font référence.

### L'historique des sources

À l'étape **Valeur** de la fiche d'un flux, un graphique montre chaque source avec sa **couleur** : par heure sur 7 jours, ou par jour sur 30 jours.

- **Trait épais** : la source que flowmon utilise. Lors d'une bascule, l'épaisseur passe d'une courbe à l'autre.
- **Pointillé** : le capteur n'a rien envoyé ; c'est la moyenne entre deux lectures.
- **Trou** : aucune valeur (jamais 0).

Une moyenne et un compteur n'ont pas la même forme heure par heure ; la vue **Par jour** les compare mieux.

> **Rien n'est perdu.** Quand un capteur en retard envoie enfin ses valeurs, elles remplacent celles de l'estimation qui avait pris le relais.

## Reconnaître une valeur estimée

Une valeur qui ne vient pas d'une mesure est **toujours signalée** :

- **≈** devant le chiffre (sur les flèches, dans les tableaux, sur les montants en euros) ;
- « **dont 12 % estimé** » dans les totaux.

Un flux mélangeant mesure et estimation sur la période (une panne de quelques heures, par exemple) montre la part estimée.

## La couverture mesurée

Sur l'écran [Facture](wiki:couts), le bandeau **Couverture mesurée** donne la part des quantités qui viennent d'une mesure plutôt que d'une estimation, sur la période choisie, avec le détail par ressource. C'est l'indicateur de la confiance qu'on peut accorder à la facture.

![Le bandeau de couverture mesurée](img:sources-couverture.png)

> **Bon à savoir.** Le chiffre global est la moyenne de la couverture de chaque ressource (on n'additionne pas des kWh et des m³) ; il peut donc différer du « dont x % estimé » de la facture, qui pèse chaque ressource par son montant en euros.

## Deux alertes

![La section Sources d'un flux : une dérive de 19 % entre une estimation et le compteur](img:sources-section.png)

**Bascule.** La source prioritaire ne fournit plus de valeur : une autre la remplace. L'alerte s'ouvre à la première heure manquante et se ferme quand la source revient. Elle ne se déclenche que pour un **capteur** ou une source **manuelle** (une estimation n'est jamais « en panne »).

**Dérive.** Deux sources existent mais **ne s'accordent plus**. Sur les 24 dernières heures, flowmon compare chaque source au capteur (ou au relevé manuel) prioritaire, sur les heures où elles ont toutes deux une valeur (au moins 6 heures). Si l'écart dépasse l'**écart toléré** de la source comparée, l'alerte s'ouvre : « écart de 19 % entre *Profil journalier* et *Compteur chaudière* ». Elle se ferme quand l'écart repasse sous la tolérance.

- L'écart toléré est de **15 %** par défaut, réglable par source à l'étape **Contrôle** de la fiche ; **0** désactive le contrôle de cette source.
- Il n'y a pas de dérive pendant qu'une bascule est ouverte (le capteur de comparaison est alors muet).
- Le message reste **neutre** : il dit que deux sources s'écartent, pas laquelle a tort. Un capteur peut se dérégler, une estimation peut être périmée : c'est à vous de trancher.

Les alertes en cours apparaissent dans la fiche du flux (étape **Contrôle**), dans la section **Sources** du panneau de détail, et dans la colonne **Alertes** de la liste des flux.

## Brancher un capteur

Un capteur **envoie ses lectures à flowmon** avec un jeton ; flowmon ne va pas les chercher. Le réglage, la création du jeton, le format d'envoi et le cas de Home Assistant sont décrits dans [Brancher un capteur (jeton et Home Assistant)](wiki:capteurs). Règle d'or : une heure sans lecture suffisante n'a **pas de valeur** (jamais 0), et la source suivante prend le relais.

## Gérer les sources d'un flux

Dans la fiche d'un flux, étape **Valeur** (ou section **Sources** du panneau de détail), pour les personnes autorisées à modifier la configuration :

- **Ajouter une source** : type, méthode, priorité, dates de validité (facultatives), délai avant bascule ;
- **Monter / Descendre** pour changer la priorité ;
- **Saisir un relevé** pour une source manuelle (date, heure, index) ;
- **Retirer** une source : elle cesse de fournir des valeurs. L'historique est recalculé **sans elle** ; pour clore une source en conservant ce qu'elle a fourni, mettez plutôt une date de fin de validité. Si c'était la source qui remplaçait un capteur muet, la bascule passe à la source suivante ; s'il n'y en a plus, la bascule se ferme (le capteur muet sans relais est signalé par l'alerte « Données absentes »).

Chaque source affiche son état (**OK**, **Silencieux** : plus de valeur récente, **Jamais reçu** : un capteur en service mais encore sans valeur (une estimation ou des relevés manuels sans valeur affichent **Aucune valeur**, avec la raison au survol : par exemple « le flux dont elle dépend n'a pas de valeur »), **Prévu**, **En défaut**), avec, au survol, si une autre source prend le relais ou non, sa dernière valeur, son **écart moyen avec la source utilisée** et la part des heures où elle a été utilisée. « Source utilisée » désigne celle qui donne la valeur de la dernière heure, même si c'est un relais. Un graphique compare les courbes des sources sur la période ; le petit trait de couleur devant le nom d'une source est la couleur de sa courbe. Une source retirée n'est plus affichée, ni dans la liste, ni sur le graphique ; ses valeurs restent enregistrées.

> **Côté fichier.** Les sources se déclarent aussi dans le fichier de l'usine (clé `sources:` d'un flux). Détails et contrat : `NOTES_H.md`. Une source créée ou modifiée dans l'application n'est plus écrasée par le fichier.
