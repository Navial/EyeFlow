---
title: Alertes
parent: guide
order: 17
---
flowmon **ouvre une alerte** quand quelque chose sort de l'ordinaire : une donnée qui ne vient plus, une consommation quand l'usine est fermée, un seuil dépassé, un stock bas, une source qui dérive. Chaque alerte se **traite** (on l'acquitte avec un commentaire) et se **referme toute seule** quand la situation redevient normale.

> **Quand les règles sont évaluées.** Seulement quand de nouvelles heures arrivent par la simulation de la démonstration, ou quand quelqu'un lance la commande `flowmon alerts evaluate`. Rien d'autre ne les évalue automatiquement pour l'instant : sans l'un des deux, aucune alerte ne s'ouvre ni ne se referme.

Menu **Alertes** : la pastille indique le nombre d'alertes ouvertes que personne n'a encore acquittées (rouge s'il y en a une critique, orange sinon).

![La liste des alertes, avec le détail de l'une d'elles](img:alertes-liste.png)

## Lire une alerte

Chaque ligne donne la **gravité** (information, avertissement, critique), l'**état**, un message clair, l'équipement, un lien vers le **flux** concerné, la date de début et la durée. **Détails** montre les chiffres (valeur mesurée, niveau habituel, heures concernées) et la règle qui l'a déclenchée.

Sous le message, une **phrase d'action** dit quoi faire (vérifier le capteur, regarder les consommations de l'équipement, prévoir une livraison...), avec un bouton qui mène à l'endroit utile : le flux, les consommations de l'équipement ou le stock. Une alerte résolue n'a plus d'action.

| État | Signification |
|---|---|
| **Ouverte** | la situation anormale dure |
| **Acquittée** | quelqu'un l'a prise en charge, avec un commentaire ; elle reste visible, sans nouvel e-mail |
| **Résolue** | la situation est redevenue normale (après quelques heures normales d'affilée) ; l'alerte reste dans l'historique |

Une alerte résolue n'est jamais effacée : si le problème revient, une **nouvelle** alerte s'ouvre. Acquitter demande la permission d'acquitter (administrateur, responsable, ouvrier ; pas le lecteur).

## Les règles

| Règle | Se déclenche quand… | Réglages principaux |
|---|---|---|
| **Données absentes** | un flux mesuré n'a plus aucune valeur depuis plusieurs heures (aucune source ne répond) | heures avant l'alerte (3 h), heures avant « critique » (12 h) |
| **Consommation hors ouverture** | l'usine est fermée et un flux consomme bien plus que son niveau habituel hors ouverture | part du niveau d'ouverture (35 %), heures consécutives (2 h) |
| **Consommation anormalement haute** | un flux consomme bien plus qu'aux mêmes jour et heure des 8 dernières semaines | sensibilité (4 écarts), heures consécutives (2 h) |
| **Maximum dépassé** | un flux de consommation dépasse le **maximum** saisi dans sa fiche | le maximum se règle dans la fiche du flux |
| **Stock bas** | le niveau d'un stock livré (mesuré ou déduit) passe sous son seuil ; une cuve remplie par l'usine est surveillée dès qu'on lui donne un seuil | **Seuil de stock bas** (15 % par défaut pour un stock livré), réglable par stock dans la fiche du flux qui le remplit |
| **Bascule de source** | la source principale ne répond plus et une autre prend le relais | délais de la source (voir [Origine de la valeur](wiki:sources)) |
| **Dérive de source** | deux sources du même flux ne s'accordent plus | écart toléré de la source |

Quelques principes qui évitent les fausses alertes :
- **Une valeur absente n'est jamais prise pour zéro.** Sans donnée, la règle ne conclut pas.
- **Hors ouverture ne veut pas dire zéro** : le froid, les veilles et les fuites d'air consomment normalement. La règle compare à ce que l'équipement consomme **d'habitude** quand l'usine est fermée.
- Il faut **plusieurs heures consécutives** (sauf pour le maximum) et un retour à la normale de **2 heures** avant de fermer l'alerte, pour éviter les allers-retours.
- Pendant une **fermeture déclarée** (congé, pont), les règles « hors ouverture » et « anormalement haute » sont suspendues.
- Il faut un historique suffisant pour juger ce qui est « habituel » : sans lui, la règle ne s'applique pas.

Onglet **Règles** : une ligne par règle (nom, gravité, réglage principal) ; cliquez dessus pour la déplier. Chaque règle s'active ou se désactive, change de gravité et règle ses seuils (avec la valeur par défaut et un bouton pour y revenir). La modification demande le droit de configuration ; elle s'applique à la prochaine évaluation. Les seuils par défaut sont des **valeurs de départ raisonnables**, pas calibrées : elles se règlent sur les vraies données.

![L'onglet Règles](img:alertes-regles.png)

## Les horaires de l'usine

La règle « hors ouverture » a besoin de savoir **quand l'usine tourne**. Les horaires se règlent dans **Paramètres de l'usine > Horaires d'ouverture** (icône d'engrenage en haut à droite) : voir [Paramètres de l'usine](wiki:projet).

**Sans horaires déclarés, la règle « hors ouverture » reste inactive** : flowmon ne suppose jamais que l'usine est fermée. Les horaires servent aussi à éviter les fausses alertes pendant les fermetures, et serviront plus tard aux indicateurs par heure ouvrée.

## Recevoir les alertes par e-mail

Les destinataires se règlent par les administrateurs, usine par usine, dans [Administration > Notifications](wiki:administration) : un compte ou une adresse libre, chacun avec sa gravité minimale. Il n'y a pas de réglage personnel.

- Un **seul e-mail** regroupe les nouvelles alertes (jamais un e-mail par alerte), dans la langue de la personne, avec un lien vers l'écran Alertes.
- Une alerte **acquittée** ou déjà notifiée n'est pas renvoyée.
- Le serveur doit connaître un serveur d'envoi (SMTP) : ces réglages se placent **uniquement** dans le fichier `.env` du serveur (variables `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS`, voir `env.prod.example`), jamais dans le dépôt ni dans une page. **Sans SMTP configuré, rien ne plante** : l'envoi est simplement noté comme non effectué.

## Dans la démonstration

À la date de référence (mercredi 18 novembre 2026, 12 h) la démonstration affiche **10 alertes ouvertes** ; chaque règle a au moins un cas visible, et l'historique des 60 jours contient les alertes déjà résolues (filtre **Résolue**).

| Règle | Où le voir |
|---|---|
| Consommation anormalement haute, maximum dépassé, hors ouverture | **Prémousseur** : une pompe à vide défaillante fait monter sa consommation d'électricité depuis la nuit du 17 au 18 |
| Données absentes | **Osmoseur** : plus de valeur depuis 8 h le 18 |
| Stock bas | **Silo de billes brutes** : sous 15 % depuis 10 h le 18 |
| Bascule de source | **Tableau électrique** (depuis le 17 à 14 h) et **eau de ville** (depuis le 9 à 8 h) |
| Dérive de source | **Chaudière** (+19 %) et **air du prémousseur** (+21 %) |

Limite de la démonstration : l'eau de ville est alimentée par un relevé hebdomadaire réparti sur les heures, d'où une petite alerte « hors ouverture » chaque dimanche matin. Ce n'est pas un défaut du moteur.

> **À dire à l'oral.** Les alertes de la démonstration sont fabriquées par le simulateur à partir de pannes scénarisées. Avec de vraies données, les seuils se règlent pendant quelques semaines : on préfère peu d'alertes utiles à beaucoup d'alertes ignorées.
