---
title: Paramètres du projet
parent: configurer
order: 30
---
L'icône d'engrenage, en haut à droite. Tout le monde peut lire ces réglages ; administrateurs et responsables les modifient. Chaque rubrique a son propre bouton **Enregistrer**.

![Les paramètres : identité](img:param-identity.png)

## Identité

- **Nom** : unique parmi vos projets, le même dans toutes les langues.
- **Description** : ce qu'on y fabrique, qui contacter.
- **Code** : l'identifiant technique, fixé à la création.

## Région et unités

- **Fuseau horaire** : il décide à quelle heure commence chaque journée. Le changer redécoupe les totaux quotidiens et déplace les plages d'horaires et de prix ; une fenêtre l'explique avant de valider.
- **Devise** : fixée à la création. La changer fausserait tous les montants.

## Horaires d'ouverture

![Les horaires d'ouverture](img:param-hours.png)

- **Semaine type** : un ou plusieurs intervalles par jour. **Copier sur les jours ouvrés** évite de tout ressaisir. Un poste de nuit s'écrit en deux morceaux : 22:00 à 24:00, puis 00:00 à 06:00 le lendemain.
- **Fermetures et ouvertures exceptionnelles** : congés, jours fériés, samedi travaillé.

Ces horaires servent à calculer la consommation **usine fermée** sur l'écran [Consommations](wiki:couches), et à l'alerte [hors ouverture](wiki:regles-alertes). Sans horaires, ces deux fonctions restent inactives.

## Mesures

En lecture seule : l'intervalle (une heure) et la période couverte par les données.

## Zone sensible

La suppression du projet. Voir [Plusieurs projets](wiki:usines).
