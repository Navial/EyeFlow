# Pages à nettoyer : une question, et ce qui la sert

Point 2 de la charte (`CHARTE_UI.md`). Inventaire fait le 10/12/2026 sur l'usine pilote (local), avant l'audit détaillé.
Pour chaque bloc : **Garder**, **Déplacer** (vers une autre page), **Retirer**, ou **À décider**.
Rien n'est changé avant la décision de Victor.

---

## Usine

**Question :** que se passe-t-il dans l'usine maintenant (ou à l'heure choisie) ?
**Secondaires :** où va chaque ressource ? quel équipement regarder de plus près ?

| Bloc actuel | Sert la question ? | Proposition |
|---|---|---|
| Plan de l'usine (zones, équipements, flux, valeurs de l'heure) | Oui, c'est la réponse | Garder |
| Barre de temps (heure / jour, date, « En direct ») | Oui | Garder |
| Filtres usine, zones et équipements, ressources | Oui | Garder |
| Bandeau des prix (prix, heure affichée, aujourd'hui, par ressource) | Non : question de Prix et Facture | **Déplacer** : n'afficher les montants qu'en mode « Euros » |
| 10 réglages d'affichage (horizontal / vertical, détaillé / schématique, quantités / euros, déplier / replier, pertes, animation) | Utiles, mais trop visibles | **À décider** : garder « Quantités / Euros » et « Pertes » visibles, regrouper le reste dans un menu « Affichage » |
| Panneau de détail : documentation, Input / Output / Pertes de l'heure, niveau du stock | Oui | Garder |
| Panneau de détail : « Bilan des 7 derniers jours » | Non : autre période que celle choisie, doublon de Consommations | **Retirer**, garder le bouton « Voir la fiche » |
| Panneau de détail : plus-value / revenu de l'heure | Oui en mode Euros | Garder, en mode Euros seulement |
| Fenêtre « Plein détecté : quel prix ? » (en bas à gauche) | Non : tâche d'achat sur une page de lecture | **À décider** : la remplacer par un rappel discret qui mène à Prix > Pleins à chiffrer |
| Message « Peu de flux actifs à cette heure » | Oui | Garder |

## Alertes

**Question :** qu'est-ce qui demande une action, et laquelle ?
**Secondaires :** qu'est-ce qui a déjà été vu ? depuis quand ça dure ?

| Bloc actuel | Sert la question ? | Proposition |
|---|---|---|
| Liste des alertes, filtres (statut, gravité, règle, recherche) | Oui | Garder |
| Détail de chaque alerte déplié (chiffres, dates, ressource, règle) | En partie : noie la liste | **À décider** : détail replié par défaut, une ligne par alerte |
| Alertes d'information (« Bascule de source ») mêlées aux autres | Non : rien à faire | **À décider** avec Q6 : séparées des alertes à traiter, ou repliées |
| Texte de l'alerte : ce qui s'est passé | Oui | Garder, et **ajouter quoi faire** (« Vérifier le capteur X », « Ouvrir le flux ») |
| Onglet « Règles » (seuils de chaque règle) | Non pour la lecture ; utile au Responsable | **À décider** : garder l'onglet, lecture seule sans droit (déjà le cas) |
| « Mes notifications » (dans l'onglet Règles) | Non : réglage personnel | **À décider** : déplacer vers le compte de l'utilisateur |

## Flux

**Question :** d'où vient la valeur de chaque flux, et peut-on s'y fier ?
**Secondaires :** quel capteur est muet ? quelle estimation a pris le relais ?

| Bloc actuel | Sert la question ? | Proposition |
|---|---|---|
| Liste des flux : ressource, de → vers, usage, origine de la valeur, alertes | Oui | Garder |
| Filtres : recherche, ressource, « Sans source », « En alerte » | Oui | Garder |
| « Origine de la valeur » : Estimée / Pas de valeur / Sans capteur | Oui, mais ne dit pas *depuis quand* ni *quelle source* | **À décider** : afficher la source qui donne la valeur et la dernière réception |
| Fiche d'un flux en 3 étapes (Trajet, Valeur, Contrôle) | Oui pour le Responsable ; c'est un éditeur | Garder ; vérifier que la lecture vient avant l'édition |
| Bouton « Nouveau flux » | Réglage, pas lecture | Garder (Responsable) |

## Administration

**Question :** qui a accès, qui a changé quoi, comment les capteurs sont branchés ?
**Secondaire :** corriger une valeur fausse.

| Bloc actuel | Sert la question ? | Proposition |
|---|---|---|
| Comptes (création, rôles, sessions) | Oui | Garder |
| Journal (qui a changé quoi) | Oui | Garder |
| Données (corriger une valeur horaire avec motif) | Oui (secondaire) | Garder |
| Capteurs et jetons d'envoi | **Absent** : ligne de commande sur le serveur | **Ajouter** une section « Capteurs » (carte O8) |

## Partout (en-tête)

| Bloc actuel | Proposition |
|---|---|
| Menu « Ajouter » (zone, équipement, ressource, flux) sur toutes les pages | **À décider** : le garder pour le Responsable, le masquer sans le droit de modifier (à vérifier dans l'audit) |
| « Données jusqu'à … » | Garder (rejoint « En direct » / « Dernières données ») |

---

## Décisions du 10/12/2026 (validées par Victor)

**Usine**
1. Bandeau des prix retiré de la page (montants : mode Euros du plan ; prix : Prix ; total : Facture).
2. « Bilan des 7 derniers jours » retiré du panneau ; bouton « Voir ses consommations » en haut du panneau, sous le titre (fiche Consommations, période en cours).
3. Fenêtre « Plein détecté » retirée du plan. À la place : compteur sur l'onglet « Prix » (seulement pour qui peut chiffrer) et ligne « N plein(s) à chiffrer » dans le panneau du stock. Liste Prix > Remplissages : filtres « Stock » et « Statut » (à chiffrer / chiffré / écarté) ; les pleins à chiffrer restent en tête, le reste du plus récent au plus ancien ; pas de tri par colonne.
4. Une seule barre : filtres (usine, zones et équipements, ressources) à gauche ; barre de temps à droite ([Heure|Jour] [‹] [date · heure] [›] [▶] [En direct]) ; le libellé redondant « jeu. 10 déc., 15 h – 16 h » disparaît. Options du plan posées sur le plan : [Quantités|Euros] [Pertes] [Affichage ▾] (le menu regroupe horizontal/vertical, détaillé/schématique, déplier/replier, animation).

**Alertes**
1. Liste : déjà repliée par défaut (rien à faire). Onglet Règles restructuré : une ligne par règle (nom, activée, gravité, résumé du seuil), dépliée pour modifier.
2. Q6 : l'alerte « Bascule de source » reste (on l'acquitte). Liste triée par gravité (critique, avertissement, information).
3. Chaque alerte dit quoi faire : une phrase d'action et un bouton par règle (tableau dans la réponse du 10/12), remplis avec les données de l'alerte.
4. Administration > Notifications : liste de destinataires gérée par l'admin (comptes ou adresses libres), chacun avec une gravité minimale. « Mes notifications » quitte l'onglet Règles.

**Flux**
1. Colonne « Origine de la valeur » de la liste : résumé de la source qui donne la valeur et de l'état du capteur (« ≈ Débit fixe · capteur jamais reçu », « Capteur muet depuis 3 h »).
2. À corriger (audit) : « Jamais reçu » affiché sur une estimation (ratio) ; le texte doit dire que le flux dont elle dépend n'a pas de valeur.

**Administration**
1. Comptes, Journal, Données : gardés.
2. Section « Capteurs » dans l'interface web : jetons d'envoi, connexion et état des capteurs (O8).

**Partout**
1. Menu « Ajouter » masqué sans le droit de modifier.
