---
title: Paramètres de l'usine
parent: guide
order: 18
---
Une **usine** (on dit aussi un **projet**) rassemble ses équipements, ses flux, ses mesures, ses prix et ses alertes. Ses réglages se trouvent dans **Paramètres de l'usine** : l'icône d'engrenage en haut à droite, ou « Paramètres de l'usine » dans le menu des projets. Tout le monde peut les lire ; les modifier demande le droit de modifier la configuration (administrateur, responsable).

![Les paramètres de l'usine : identité et région](img:projet-identite.png)

## Identité

- **Nom** : un seul nom, **identique dans toutes les langues** (il n'est pas traduit), de 80 caractères au plus. Il doit être **unique** : deux usines ne peuvent pas porter le même nom, en ignorant les majuscules, les accents et les espaces en trop. Le renommer ne change pas le code ni l'historique.
- **Description** : ce que fabrique l'usine, ses sites, qui contacter. Même mini-format que la description d'un équipement (titres, listes, gras, liens), 5 000 caractères au plus, dans une seule langue.
- **Code** : l'identifiant technique de l'usine, choisi à la création. Il ne change jamais (les fichiers et l'historique s'y rattachent).
- **Usine par défaut** : celle qui s'ouvre quand on ne choisit rien. Elle ne peut pas être supprimée.

Chaque enregistrement est **explicite** (bouton Enregistrer par rubrique, Annuler pour revenir en arrière). Le nom et la description sont écrits dans le fichier de configuration de l'usine **et** dans la base : les deux restent d'accord.

## Région et unités

Le **fuseau horaire** se modifie (droit de modifier la configuration) ; la **devise** est choisie **à la création** et ne se modifie plus : la changer sans convertir les prix fausserait tous les montants.

Changer le fuseau :
- redécoupe les journées (totaux quotidiens) et déplace l'heure locale à laquelle s'appliquent les horaires d'ouverture et les périodes de prix ;
- redistribue les relevés manuels et les quantités par jour sur les heures, et recalcule les estimations ;
- laisse les alertes déjà ouvertes telles quelles ;
- est refusé tant que la simulation tourne ;
- est inscrit au journal d'audit. Une fenêtre d'avertissement le rappelle avant de valider.

Pour une usine dans un autre pays, on crée un **nouveau projet** avec son fuseau et sa devise (menu **Ajouter > Projet (autre usine)**). Par défaut, ils reprennent ceux de l'usine dont on copie des éléments, sinon ceux de l'usine par défaut. Un nouveau projet est vide : on peut y reprendre les ressources et les équipements d'une autre usine, jamais les flux.

## Horaires d'ouverture

![Les horaires d'ouverture](img:projet-horaires.png)

Quand l'usine est censée tourner, semaine par semaine, avec ses fermetures.

- **Semaine type** : pour chaque jour, un ou plusieurs intervalles d'ouverture, en heure locale de l'usine, heure de fin exclue. « Copier sur les jours ouvrés » évite de tout ressaisir. Un poste de nuit s'écrit en deux intervalles : jusqu'à 24:00, puis dès 00:00 le lendemain.
- **Fermetures et ouvertures exceptionnelles** : un congé annuel, un jour férié, un pont (fermeture) ou un samedi travaillé (ouverture), avec ses dates et un libellé.

Ces horaires servent à l'alerte **consommation hors ouverture** et évitent les fausses alertes pendant les fermetures (voir [Alertes](wiki:alertes)). **Sans horaires déclarés, cette alerte reste inactive** : flowmon ne suppose jamais que l'usine est fermée.

## Mesures

En lecture seule : l'**intervalle de mesure** (une valeur par heure dans la démonstration), la **période couverte** par les données et le fuseau d'affichage des dates. Une pastille **Données simulées** s'affiche dans l'en-tête tant que des données simulées sont présentes (mesures, relevés, prix, niveaux ou livraisons de stock). Ces valeurs dépendent des capteurs, pas d'un réglage.

## Supprimer une usine

Réservé aux administrateurs, et jamais pour l'usine par défaut.

La suppression se fait en **deux étapes**, dans la même fenêtre.

![Première étape : le code de l'usine](img:projet-suppression.png)

**Étape 1.** La fenêtre rappelle ce qui sera effacé, **définitivement** : toutes les mesures et l'historique de l'usine (avec la période couverte, s'il y en a une), sa configuration (zones, équipements, ressources, flux, prix, alertes) et son fichier de configuration sur le serveur. Il n'y a pas de retour en arrière. Pour continuer, il faut **taper le code de l'usine**.

![Deuxième étape : le mot de passe](img:projet-suppression-2.png)

**Étape 2, « Dernière confirmation ».** Il faut **ressaisir son propre mot de passe**, vérifié par le serveur : sans lui, rien n'est supprimé. « Retour » ramène à l'étape 1 sans perdre le code. Un mot de passe refusé laisse la fenêtre ouverte ; après plusieurs essais ratés, l'application demande d'attendre une minute. Une fois l'usine supprimée, l'application revient à l'usine par défaut. L'opération est inscrite dans le journal d'audit (qui, quand, quelle usine).

> **Bon à savoir.** Les comptes utilisateurs sont communs à toutes les usines : supprimer une usine ne touche pas aux comptes.
