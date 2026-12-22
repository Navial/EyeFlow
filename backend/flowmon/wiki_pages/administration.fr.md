---
title: Administration
parent: guide
order: 40
---
L'écran **Administration** regroupe cinq sections, affichées selon vos droits : **Comptes** (administrateurs), **Capteurs** (administrateurs et responsables), **Notifications** (administrateurs), **Journal** (administrateurs) et **Données** (administrateurs et responsables). Une section qui ne vous est pas ouverte n'apparaît pas dans les onglets.

![La section Comptes de l'Administration](img:administration.png)

## Comptes

Réservée aux administrateurs. Les comptes sont **communs à toutes les usines** : une personne qui a un compte voit toutes les usines de l'installation.

### Les demandes d'inscription

Toute personne peut demander un compte depuis l'écran de connexion ; il reste **en attente** (pas de vérification d'e-mail). Un administrateur **approuve** ou **refuse** : un refus supprime la demande.

### Tous les utilisateurs

Recherche par nom ou e-mail, filtre par statut (en attente, actif, désactivé). Pour chaque compte :

- **Modifier** : nom affiché, e-mail, rôle. Changer l'e-mail **déconnecte la personne partout** : elle se reconnecte avec la nouvelle adresse.
- **Sessions** : les navigateurs où la personne est connectée (navigateur et système reconnus simplement, adresse IP, dernière activité). On peut **déconnecter** une session ou toutes. Déconnecter sa propre session vous déconnecte aussi.
- **Désactiver** / **Activer** : désactiver déconnecte la personne immédiatement.
- **Réinitialiser le mot de passe** : le mot de passe est **temporaire** et affiché **une seule fois**, avec un bouton Copier. La personne devra en choisir un nouveau à sa prochaine connexion.
- **Supprimer** (dans « Modifier », zone sensible) : seulement pour un compte **désactivé**, jamais pour soi-même, en tapant l'e-mail du compte pour confirmer. La suppression est définitive : ce que la personne a saisi (livraisons, relevés, prix) reste dans les données, sans son nom ; le [journal](#journal) garde son nom et son e-mail.

Il doit toujours rester au moins un administrateur actif.

### Créer un compte

**Créer un compte** (e-mail, nom, rôle, langue) ouvre un compte directement actif, sans passer par l'inscription. Un mot de passe temporaire est affiché une seule fois ; communiquez-le à la personne, elle devra le changer à sa première connexion.

## Capteurs

Pour les administrateurs et les responsables. Cette section sert à **brancher un collecteur** (par exemple le module Home Assistant), à **voir quels capteurs envoient leurs lectures** et à **gérer les jetons d'envoi**.

- **Brancher un collecteur** : l'encadré du haut donne l'adresse de flowmon à saisir dans le collecteur. Le collecteur a aussi besoin d'un jeton (voir plus bas) et du code de chaque capteur, celui de la colonne **Capteur**.
- **La liste des capteurs** dit, pour chacun, ce qu'il mesure (un flux entre deux équipements, ou le niveau d'un stock), son état et sa dernière lecture. Les états :
  - **En ordre** : le capteur envoie. S'il n'a rien envoyé depuis plus de 3 heures mais reste dans son écart maximal, l'âge de la dernière lecture est écrit dessous (« Dernière lecture il y a 4 j ») : normal pour une sonde qui ne parle que lorsque le niveau change.
  - **Jamais reçu** : rien n'est encore arrivé. Aucune dernière lecture n'est affichée.
  - **Muet depuis 5 h** : la dernière lecture est plus ancienne que l'**écart maximal** réglé pour ce capteur (3 h au minimum).
  - **Prévu**, **En défaut**, **Retiré**, **Relié à rien** : le capteur ne reçoit rien tant que sa situation ne change pas, et aucune valeur n'en est attendue. Ce n'est pas détecté automatiquement : c'est le statut du matériel dans la configuration (par exemple « En défaut » = déclaré en panne). Une phrase sous l'état rappelle la cause. Pour un flux, la valeur vient alors de la source suivante, par ordre de priorité.
  - **Simulé** : valeur de démonstration, sans réception.
  Par défaut, les capteurs à traiter sont en tête (muets, puis jamais reçus). Un clic sur l'en-tête d'une colonne (**Capteur**, **Mesure**, **État**, **Dernière lecture**) trie la liste, un second clic inverse l'ordre. La **recherche** trouve un capteur par son code, son modèle, ce qu'il mesure ou le code de son flux ; le menu **Type** sépare les flux des niveaux de stock ; les pastilles (**Muets**, **Jamais reçus**, **Hors service**) filtrent par état, et leurs chiffres tiennent compte de la recherche. Le texte « n capteurs affichés sur N » rappelle ce que montrent les filtres, **Effacer les filtres** les retire. Sur chaque ligne, **Régler** ouvre l'onglet Valeur du flux (sources, facteur, délai) et **Voir le stock** la fiche du stock mesuré : les réglages se font là, pas dans ce tableau. La page se met à jour chaque minute.
- **Les jetons d'envoi** autorisent un collecteur à envoyer des lectures : on en crée un par collecteur. **Le jeton complet n'est affiché qu'une seule fois**, à sa création : copiez-le tout de suite dans le réglage du collecteur, et nulle part ailleurs. La liste ne garde que son début, pour le reconnaître, avec sa date de création et son dernier usage. Un jeton perdu ou devenu inutile se **révoque** (avec confirmation) : le collecteur qui l'utilise est refusé aussitôt, et le jeton reste dans la liste, marqué révoqué. La création et la révocation sont inscrites au Journal.

## Notifications

Réservé aux administrateurs. Cette section dit **qui reçoit par e-mail les nouvelles alertes de l'usine affichée** : chaque usine a sa propre liste.

- Un destinataire est soit un **compte** actif (le message part dans la langue du compte), soit une **adresse e-mail libre** (un service, un prestataire : on choisit alors la langue du message).
- Chaque destinataire a une **gravité minimale** (Information, Avertissement ou Critique) : les alertes moins graves ne lui sont pas envoyées. Elle se change directement dans la liste.
- **Ajouter** : choisir un compte actif ou saisir une adresse. Une même personne ou adresse ne figure qu'une fois. **Retirer** demande une confirmation.
- Un compte **désactivé** reste dans la liste, signalé, mais ne reçoit rien ; un compte supprimé disparaît de la liste.
- Si le serveur n'a **pas de serveur d'envoi** configuré, la liste s'enregistre mais rien ne part : un avertissement le dit en haut de la section.
- Ajouts, changements et retraits sont inscrits au [journal](#journal). Le contenu des e-mails est décrit dans la page [Alertes](wiki:alertes).

## Journal

Réservé aux administrateurs. Le journal répond à « qui a fait quoi, quand, sur quelle usine ». Une entrée ne peut **jamais être modifiée ni supprimée** : c'est volontaire, c'est ce qui la rend fiable en cas de litige.

![Le journal d'audit](img:administration-journal.png)

Chaque ligne indique la date et l'heure (dans le fuseau de l'usine affichée), la personne, l'action, l'usine concernée (ou « Commun » pour les comptes). **Détail** déplie l'ancienne et la nouvelle valeur des champs modifiés, l'adresse IP et si l'action vient de l'application ou de la ligne de commande. Les filtres : période (7 jours par défaut), catégorie, personne, usine, et une recherche par texte. **Charger plus** affiche les entrées plus anciennes.

Ce qui est enregistré :
- **Connexions** : connexions réussies, tentatives avec un mauvais mot de passe **sur un compte existant**, connexions refusées (compte en attente ou désactivé), changements de mot de passe. Une tentative sur une adresse inconnue n'écrit rien, sinon n'importe qui pourrait remplir le journal.
- **Comptes** : inscription, création, approbation, refus, modification, changement de rôle, désactivation, activation, réinitialisation du mot de passe, sessions coupées, suppression.
- **Configuration** de chaque usine : équipements, zones, ressources, flux, ordre d'affichage, paramètres de l'usine, horaires, règles d'alerte, destinataires des e-mails d'alerte, sources de valeur et relevés d'index, prix, livraisons, relevés de jauge, création et suppression d'une usine.
- **Données** : corrections de valeurs horaires et leur annulation.

Ce qui n'est **pas** enregistré : les consultations, la déconnexion, l'acquittement d'une alerte (déjà inscrit sur l'alerte elle-même), les pages de documentation (elles ont leur propre historique de versions) et les réglages de son propre profil. Jamais un mot de passe, un jeton ou un identifiant technique n'est écrit dans le journal.

## Données

Pour les administrateurs et les responsables. Cette section sert à **repérer une valeur fausse** (capteur bloqué, saisie erronée) et à la **corriger sans rien perdre**.

![La section Données](img:administration-donnees.png)

- Choisissez un **flux** (recherche par machine, ressource ou code) et une **période** (7 jours par défaut, 31 jours au plus). La courbe et le tableau montrent chaque heure avec sa **provenance** (mesurée, estimée, manuelle, et la source) et son état : **trou** (aucune valeur), **valeur suspecte**, **corrigée**. Les heures à venir ne sont pas affichées.
- **Corriger** une heure : indiquez la nouvelle valeur et un **motif** obligatoire (5 caractères au moins). La valeur d'origine est **conservée** et la correction est inscrite au journal. On peut aussi renseigner une heure restée sans valeur. Les coûts, les niveaux de stock et les graphiques utilisent aussitôt la valeur corrigée.
- L'onglet **Corrections** garde l'historique de l'usine : valeur avant et après, motif, auteur, date. **Rétablir** remet la valeur d'origine (pour un flux avec capteur, c'est la valeur du capteur qui revient).
- Une valeur corrigée n'est **jamais réécrite** par le calcul de la valeur de référence. Les séries des capteurs, elles, ne sont pas touchées : on peut toujours comparer avec ce que le capteur a réellement envoyé.

Limites à connaître :
- Une heure à la fois, pas de correction par plage ni d'interpolation automatique.
- Les **flux calculés** (pertes, livraisons) sont en lecture seule : leurs valeurs viennent d'une formule de démonstration, pas d'un capteur.
- Les alertes déjà levées à cause d'une valeur fausse ne sont pas recalculées : acquittez-les. Les prochaines évaluations utilisent la valeur corrigée.
- Une valeur très supérieure au maximum du flux déclenche un avertissement dans la fenêtre de correction, sans bloquer.

## Les rôles

| Rôle | Peut |
|---|---|
| Administrateur | tout : comptes, capteurs et jetons, destinataires des alertes, journal, corrections de données, configuration, coûts, documentation |
| Responsable | consulter, voir les coûts, saisir un prix de plein, ajouter et modifier l'usine, écrire la documentation, **corriger des valeurs horaires** (section Données), **gérer les capteurs et leurs jetons d'envoi** (section Capteurs) |
| Lecteur | consulter les données et les coûts |
| Ouvrier | consulter les données (pas les montants en euros) et acquitter les alertes |

> **Pleins de citerne.** Ils se chiffrent depuis l'écran [Prix](wiki:prix), section **Pleins et livraisons** : les responsables peuvent ainsi saisir un prix sans avoir accès à la gestion des comptes.
