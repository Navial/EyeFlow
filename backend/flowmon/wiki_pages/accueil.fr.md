---
title: Bienvenue dans flowmon
order: 10
---
**flowmon** montre, heure par heure, ce qui entre, circule et sort d'une usine : électricité, eau, mazout, air comprimé, matières… Chaque équipement est relié aux autres par des flèches colorées dont l'épaisseur suit la quantité. On voit tout de suite où part l'énergie, où elle se perd et ce que cela coûte.

![La vue d'usine : zones, équipements et flux de l'heure choisie](img:usine-vue-detaillee.png)

> **À savoir.** Les données de cette installation sont fictives (une usine de démonstration qui fabrique des pièces en polystyrène). Rien de ce que vous voyez n'est une vraie mesure.

## Par où commencer

| Je veux… | Page |
|---|---|
| Voir où passe chaque flux, à l'heure près | [Usine](wiki:usine) |
| Comprendre un équipement ou une ressource en détail | [Consommations](wiki:couches) |
| Connaître la facture : combien, pour quoi, est-ce que ça monte | [Facture](wiki:couts) |
| Savoir d'où vient la valeur d'un flux, configurer ses capteurs et estimations | [Flux](wiki:flux), [Origine de la valeur](wiki:sources) |
| Être prévenu d'une anomalie (donnée absente, consommation hors ouverture, stock bas) | [Alertes](wiki:alertes) |
| Renommer l'usine, régler ses horaires d'ouverture, créer ou supprimer une usine | [Paramètres de l'usine](wiki:projet) |
| Suivre une citerne ou un silo et chiffrer les livraisons | [Stocks livrés et pleins](wiki:stocks), [Prix](wiki:prix) |
| Voir quoi observer dans la démonstration | [Parcours de démonstration](wiki:demo) |
| Voir ou changer le prix d'une ressource | [Prix](wiki:prix) |
| Gérer les comptes et les droits, lire le journal, corriger une valeur fausse | [Administration](wiki:administration) |
| Ajouter un équipement, une ressource, une zone ou une autre usine | [Ajouter et modifier](wiki:ajouter) |
| Retrouver un équipement dans une grande usine, lire sa fiche | [Fiches d'équipement](wiki:equipements) |
| Écrire ou traduire cette documentation | [Documentation](wiki:documentation) |
| Me connecter, changer de langue, utiliser le téléphone | [Compte et téléphone](wiki:compte) |
| Lancer l'application, la déployer, dépanner | [Guide technique](wiki:technique) |

## Le vocabulaire en six mots

- **Ressource** : ce qui circule (électricité, eau de ville, mazout, polystyrène…). Chacune a une unité, une couleur et un pictogramme.
- **Entité** : un point du schéma. Un équipement, un fournisseur, une cuve, une sortie vers l'extérieur.
- **Flux** : une flèche entre deux entités, pour une ressource donnée. Une quantité est mesurée pour chaque heure.
- **Zone** : un regroupement d'équipements (Énergie, Production…). On peut la replier en un seul bloc pour y voir plus clair.
- **Source** : d'où vient la valeur d'un flux (un capteur, une estimation, un relevé manuel). Un flux peut en avoir plusieurs : la première disponible fait foi.
- **Perte** : un flux qui sort de l'usine sans être utile (chaleur évacuée, fuite d'air comprimé, déchets). Elles sont signalées par des hachures.

Une **heure creuse** ou **heure pleine** désigne simplement la tranche tarifaire de l'électricité : le kWh coûte moins cher la nuit et le week-end. flowmon en tient compte pour calculer la facture.
