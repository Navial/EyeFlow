---
title: Technique
order: 70
---
Pour la personne qui installe flowmon et veille sur le serveur.

- [Installer et mettre à jour](wiki:deploiement)
- [Commandes](wiki:commandes)
- [Le fichier de l'usine](wiki:fichier-usine)
- [Envoyer des lectures par programme](wiki:envoi-lectures)
- [Sauvegarder et restaurer](wiki:sauvegarde)
- [Données simulées](wiki:simulation)
- [Travailler sur le code](wiki:developpement)
- [Dépannage](wiki:depannage)

## En deux mots

| Conteneur | Rôle |
|---|---|
| **db** | la base de données (PostgreSQL et TimescaleDB) |
| **api** | le programme : calculs, droits, réception des lectures, alertes |
| **web** | le site, qui relaie les demandes vers l'api |

Une base contient toutes les usines : chacune y a son propre espace, plus un fichier de configuration. Les comptes et le journal sont communs.

Toutes les heures, l'api recalcule les sources des dernières 48 heures puis évalue les alertes de chaque usine.
