---
title: Mettre un projet en route
parent: configurer
order: 10
---
L'ordre conseillé, de la page blanche aux premières alertes. Rien n'oblige à tout faire d'un coup : une usine décrite à moitié fonctionne déjà.

## 1. Créer le projet

**Ajouter > Projet**, puis le nom, le fuseau horaire et la devise. La devise ne pourra plus changer. Voir [Plusieurs projets](wiki:usines).

## 2. Déclarer les ressources

Électricité, eau, vapeur… avec leur **unité**. Choisissez-la bien : c'est celle des mesures et des prix, et la changer ne convertit pas l'historique.

## 3. Créer les zones

Au minimum :

- une zone **Extérieur : Input** (réseau électrique, fournisseurs) ;
- une ou plusieurs zones dans l'usine ;
- une zone **Extérieur : Output** (égout, expédition, pertes).

Les deux zones extérieures sont essentielles : c'est grâce à elles que flowmon sait ce que l'usine achète et ce qu'elle perd.

## 4. Placer les équipements

Commencez par les gros consommateurs et les arrivées. Un tableau électrique ou un collecteur est aussi un équipement.

## 5. Tracer les flux

Un par flèche, avec le bon [usage](wiki:notions) : **transit** vers un tableau, **stockage** vers une cuve, **consommation** ailleurs. N'oubliez pas les pertes connues.

> **Vérifiez sur l'écran Usine.** Toute flèche qui manque sur le dessin manquera aussi dans les calculs.

## 6. Donner une source à chaque flux

| Situation | À faire |
|---|---|
| un capteur est installé | [Brancher un capteur](wiki:capteurs) |
| un compteur se lit à l'œil | [Relevé manuel](wiki:releves) |
| rien n'est mesuré | [Estimation](wiki:estimations) |
| on ne sait pas encore | **Plus tard** : le flux s'affichera sans valeur |

Une bonne habitude : une estimation en priorité 2 derrière chaque capteur important.

## 7. Saisir les prix

Au moins l'électricité et les ressources livrées. Voir [Prix](wiki:prix).

## 8. Déclarer les horaires

**Paramètres du projet > Horaires d'ouverture**. Ils servent à repérer ce qui consomme quand tout devrait être arrêté.

## 9. Ouvrir l'accès

[Créer les comptes](wiki:comptes), choisir les [destinataires des alertes](wiki:notifications), puis laisser passer deux à trois semaines avant d'ajuster les [seuils d'alerte](wiki:regles-alertes).
