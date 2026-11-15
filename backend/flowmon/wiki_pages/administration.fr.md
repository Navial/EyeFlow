---
title: Administration
parent: guide
order: 40
---
Réservée aux administrateurs : c'est ici qu'on valide les comptes et qu'on gère les droits.

![La page Administration](img:administration.png)

## Les demandes d'inscription

Toute personne peut demander un compte depuis l'écran de connexion ; il reste **en attente** (pas de vérification d'e-mail). Un administrateur **approuve** ou **refuse** : un refus supprime la demande.

## Tous les utilisateurs

Recherche par nom ou e-mail, filtre par statut (en attente, actif, désactivé). Pour chaque compte : changer le **rôle**, **désactiver** ou **activer**, **réinitialiser le mot de passe**.

- Un mot de passe réinitialisé est **temporaire** et affiché **une seule fois**, avec un bouton Copier. La personne devra en choisir un nouveau à sa prochaine connexion.
- Désactiver un compte déconnecte la personne immédiatement.
- Il doit toujours rester au moins un administrateur actif.

## Les rôles

| Rôle | Peut |
|---|---|
| Administrateur | tout : comptes, configuration, coûts, documentation |
| Responsable | consulter, voir les coûts, saisir un prix de plein, ajouter et modifier l'usine, écrire la documentation |
| Lecteur | consulter les données et les coûts |
| Ouvrier | consulter les données (pas les montants en euros) |

> **Pleins de citerne.** Ils se chiffrent depuis l'écran [Coûts](wiki:couts), pas d'ici : les responsables, qui n'ont pas accès à l'Administration, peuvent ainsi saisir un prix.
