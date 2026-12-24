# Décisions du projet flowmon

Une entrée par décision : **date, décision, raison, ce qui est reporté**. Les plus récentes en haut.
À lire avant de proposer une fonctionnalité : ce qui est « reporté » ou « écarté » ici ne se repropose pas sans raison nouvelle (demande du client, donnée réelle).
Le détail des analyses reste dans `NOTES_*.md` ; le Kanban n'est qu'une vue et renvoie ici.

---

## 23/12/2026

**Nom d'une source de flux : déduit, plus saisi (demande de Victor).** Méthode + donnée principale, court : « Ratio · 1/10 de Eau osmosée → Cuve C3 », « Débit fixe · 145 m³/h », « Bilan de stock · Cuve C5 ». Raison : un nom écrit à la main devient faux dès qu'on change le réglage.
- *Calcul :* `flowmon/source_names.py`, à la lecture, en fr / en / it ; même nom dans la fiche, le graphique, les alertes, les e-mails et le journal. Rien n'est stocké.
- *Fraction :* « 1/n » seulement si elle tombe juste, sinon le nombre (0,08). Parenthèses des noms retirées. Doublon sur un même flux : « (2) ».
- *Capteur :* nom saisi facultatif (principal, secours) ; vide = modèle, sinon code.
- *Anciens noms* des estimations et relevés : gardés en base et dans le fichier d'usine, plus affichés.

**Sources d'un flux : retirées masquées, couleurs repérables (demande de Victor).** Une source retirée n'est plus affichée (ni fiche, ni courbe) ; ses valeurs restent en base. Chaque fiche porte la couleur de sa courbe (petit trait et bord gauche). « Sert de référence » devient « Source utilisée » et suit la source de la dernière heure, relais compris (une mise en avant fixe de la priorité 1 a été essayée puis retirée : elle contredisait le graphique).

**Une heure à venir n'est pas une heure sans valeur.** Niveau d'un stock et Consommations : l'axe s'arrête à la dernière heure terminée (`buildAxis`, `until`) ; plus de zone « Aucune valeur » dans le futur, et ces heures ne comptent plus dans « x h sur y ». La barre du jour en cours reste marquée incomplète.

**Heures de fermeture sur les graphiques :** une bande unie et discrète par fermeture (plus de rayures) ; légende avec un carré de la vraie teinte (« Usine fermée », « Aucune valeur »), affichée seulement si le graphique en contient.

**Bascule d'une estimation : délai fixe de 1 h, pas de validation.** Une estimation tirée d'un autre flux ou d'un niveau de stock attend 1 h (`ESTIMATE_GRACE_HOURS`) avant que la source suivante prenne le relais ; son relais est inscrit dans les événements de bascule, comme pour un capteur. Le retour est automatique et recalcule les heures concernées. Demander une validation est écarté (trous la nuit et le week-end).

## 22/12/2026

**La sonde de la citerne « clignote » : vraie cause des faux pleins.** Lectures du 22/12 : 65 %, puis 68 à 75 % pendant une à trois secondes, puis 65 %, plusieurs fois par minute. flowmon gardait la dernière lecture de l'heure : un tirage au sort, à 250 L par point.
- *Niveau de fin d'heure :* médiane, pondérée par la durée, des 15 dernières minutes (`ingest.LEVEL_WINDOW`) dès 3 lectures ; sinon la dernière lecture, comme avant. Vaut pour toutes les sondes de niveau.
- *Écarté :* volume minimum de livraison réglable (il cachait le symptôme). La confirmation sur 3 heures reste, en second filet.
*À vérifier :* dimensions de la citerne (65 % = 0,91 m d'après Tuya, donc 1,40 m de haut : peu pour 25 000 L) ; C5, un mois sans variation, sonde peut-être bloquée ; C2 à 100 %.

**Capteurs à installer à l'usine Fixolite, par priorité (réponses de Sébastien, 22/12/2026) : EN ATTENTE, à reprendre.**
1. Compteur électrique sur l'arrivée générale (achat et injection) : accord. Manque : photo du compteur du réseau et du disjoncteur général ; demander au gestionnaire de réseau si son compteur peut transmettre les deux.
2. Débitmètre de mazout au brûleur : « c'est fait », À VÉRIFIER (confusion possible avec le compteur d'eau d'alimentation de la chaudière). Pas de retour de mazout vers la citerne : un seul débitmètre suffit. En attendant, estimation de 0,08 L par litre d'eau.
3. Compteur électrique sur le compresseur : accord. Manque : photo de la plaque et du départ dans le tableau.
4. Compteur d'eau adoucie : existe, à relier. Manque : a-t-il une sortie impulsion ? Permettra de contrôler les 10 L pour 1 L de l'osmoseur.
Rien à coder : ils s'ajoutent dans Administration > Capteurs.

**Silence d'un capteur et faux pleins (citerne à mazout : 3 594 L « consommés » pour ~500 L de baisse).** Cause : trois sauts de la sonde pris pour des livraisons (750, 1 000, 1 250 L), puis comptés comme brûlés par le bilan de stock.
- *Plein :* confirmé seulement si la hausse tient 3 heures (`CONFIRM_HOURS`) ; un saut isolé est ignoré ; un plein en attente qui se révèle être un saut est retiré (jamais un plein chiffré) ; « Pas une livraison » recalcule les flux déduits du niveau.
- *État d'un capteur :* une seule durée de silence, `max_gap_minutes` (3 h au minimum). Un capteur OK silencieux affiche l'âge de sa dernière lecture.
- *Niveau :* pointillé plat pendant le silence, puis droite pointillée vers la nouvelle lecture. Un niveau recopié n'est pas une mesure : la consommation déduite reste « sans valeur » (jamais 0 L) jusqu'à la lecture suivante, puis est répartie sur la durée du silence.
- *Compteur (index) :* un silence entre deux lectures = moyenne réelle, marquée ≈ ; un silence en cours = trou.
- *Graphique des sources (fiche du flux, étape Valeur) :* une couleur par source, trait épais = source utilisée, pointillé = pas de lecture, dès une source, par heure ou par jour. Pas de courbe « référence » en double.
- *Historique :* `flowmon evaluate --hours N` rejoue les lectures réelles de la fenêtre.
*Limites acceptées :* un plein apparaît 3 h après le camion ; un saut de sonde de plus de 3 h compte encore comme un plein (à écarter à la main) ; une estimation mal réglée est de la responsabilité de l'utilisateur.
*Reporté :* transmettre l'état « indisponible » de Home Assistant (vérifier d'abord que les sondes Tuya le signalent) ; le collecteur n'est pas modifié.

**Usine Fixolite : chaque valeur vient d'un capteur réel, ou n'existe pas.** Révision complète des sources de `config/projects/usine_fixolite.yaml` (tableau « D'où vient chaque valeur » en tête du fichier). Retirées, car reprises du pilote et sans base réelle : électricité de la chaudière (4,5 kW, 115 kWh/jour), mazout fixe (32 L/h), eau de ville fixe (0,33 m³/h), fuites d'air (55 m³/h), air, chaleur et déchets du prémousseur, maximum de 60 L/h du brûleur. Ajoutées : production de l'osmoseur, remplissage et puisage de C5, eau douce et rejet de l'osmoseur, mazout d'après l'eau vaporisée.
*Raison :* Victor : « la chaudière consomme du mazout et de l'électricité, mais basé sur quoi ? ».
*Donné par Victor :* l'osmoseur prend 10 L d'eau adoucie pour 1 L d'eau osmosée (9 L à l'égout) ; très bas face aux 50 à 75 % courants en industrie, à contrôler avec le compteur d'eau adoucie.
*Hypothèses à confirmer, comparées à des équipements courants :* 0,08 L de mazout par litre d'eau (plage 0,074 à 0,086 ; à recaler sur la baisse de la citerne), 12 % de pertes de la chaudière (plage 10 à 15 %).
*Reporté, faute de mesure :* électricité, air, polystyrène, partage de la vapeur entre machines, boucle C2 / C4, puits, eau adoucie totale (relier le compteur existant).

**Toutes les eaux se comptent en litres** (brute, adoucie, osmosée, rejets ; cuves C1 à C5), demandé par Victor. C3 : 15 000 L, confirmé. Conséquences : prix de l'eau de ville en €/L (0,0045 = 4,50 €/m³), index du compteur de ville saisi en litres. Seul l'air comprimé reste en m³.

**Méthode d'estimation « bilan de stock » (`stock_balance`, migration 029).** Flux inconnu = variation du niveau de la cuve + autres flux de la cuve, en moyenne glissante sur `window_hours` (une sonde lit à 1 % près). Pas de valeur s'il manque un niveau ou un autre flux ; `ignore` déclare un flux nul ; `min_change` néglige le tremblement de la sonde. Réglable dans l'application.

**Trous dans les niveaux : `max_gap_minutes` de 30 min à 3 jours (citerne, C3) et 7 jours (C1, C2, C5).** Hypothèse : ces sondes ne parlent guère que lorsque le niveau change. Prix à payer : une sonde en panne garde son dernier niveau pendant ce temps. La passe horaire écrit aussi le niveau d'une sonde silencieuse (`ingest.settle_levels`). Remplace la consigne du 18/12 (« relever à 90 min seulement si… »).
*À vérifier :* cadence réelle des sondes Tuya (`check` du collecteur).

**Alerte « stock bas » aussi pour une cuve remplie par l'usine, si elle a un seuil (`low_pct`).** Avant : stocks livrés seulement. C3 (eau osmosée) : seuil de 20 %, soit 3 000 L, à ajuster.
*Raison :* sans eau osmosée, la chaudière s'arrête.

**Recharger un fichier d'usine recalcule l'historique des flux dont les sources ont changé.** Un flux en service sans plus aucune source perd les valeurs que ses estimations retirées avaient calculées (les séries des sources restent en base ; les valeurs mesurées ne bougent pas).

## 09/12/2026

**Fiche d'un stock : courbe « Niveau du stock ».** Sur la page Consommations, la fiche d'un stock (citerne, silo) affiche l'évolution de son niveau sur la période choisie (heure ou jour), avec la capacité en pointillés. Source : `GET /storage/{code}/level` (déjà existant) : niveau du capteur, ou niveau déduit (« ≈ », trait pointillé), ou calculé. Un trou de relevé reste un trou (jamais 0). La courbe garde TOUTE la période choisie (heure par heure jusqu'à 7 jours, puis jour par jour) : un historique plus court laisse une zone grisée « Pas de relevé » et une note (« Pas de relevé de niveau avant … ; niveau connu pour N points sur M »). Les pleins détectés ou livrés (non écartés) sont marqués « +quantité » sur la courbe (réservé aux personnes qui voient les coûts, comme la liste des pleins).
*Raison :* test de l'usine pilote — aucun écran ne montrait l'évolution du volume de mazout, seulement la valeur de l'heure sur le plan.

**Capteur jamais entendu : pas de délai de grâce ; un niveau qui parle = « En direct ».** (1) Un capteur de flux installé qui n'a jamais donné AUCUNE valeur n'attend plus `stale_after_hours` : l'estimation prend le relais tout de suite (avant, la dernière heure affichée restait vide 1 à 3 h pour tous les flux concernés). Ses premières valeurs, si elles arrivent plus tard, redonnent la référence au capteur (les heures sont recalculées, la bascule disparaît). Un capteur qui a déjà parlé puis se tait garde son délai de grâce. (2) La donnée « réelle la plus récente » (`last_real_ts`) compte aussi les relevés de niveau des stocks : la barre de temps affiche « En direct » (point vert) quand le capteur de niveau envoie, même si aucun flux n'a de mesure réelle.
*Raison :* test de l'usine pilote à 16 h 10 — dernière heure vide et barre « Dernières données » alors que le collecteur envoyait toutes les 5 min.

**Usine pilote : l'usine démo branchée sur du matériel réel (Raspberry Pi + Home Assistant), sans simulation.** Projet séparé `usine_pilote` (`config/projects/usine_pilote.yaml`, installé par `flowmon load-project`). Mêmes équipements, flux et sources que la démo ; plus aucun capteur simulé : ils sont « installés » mais silencieux, sauf le niveau de la citerne de mazout, alimenté par une citerne SIMULÉE dans Home Assistant (`collector/ha-simulation/`). Prix : électricité (HP/HC), mazout, eau, polystyrène, sel ; pas de contrat dynamique (pas de série de prix du marché).
*Raison :* tester toute la chaîne (HA → collecteur → flowmon) avant le vrai capteur, sans mélanger test et production. Une valeur simulée dans HA n'est PAS marquée « simulée » dans flowmon (choix de Victor pour ce test) ; elle reste dans l'usine pilote, jamais dans une usine cliente.
*Kit de test :* `tools/test_kit/essai_pilote.py` (rejoue la citerne simulée et contrôle l'affichage), `SCENARIOS_PILOTE.md`.

**Un capteur de niveau qui parle est une « donnée réelle » de l'usine.** Avant, seules les mesures de flux et les sources comptaient : une usine dont seule la citerne était branchée n'avait jamais d'estimation.

**Home Assistant et collecteur (O9) faits.** Raspberry Pi 5 installé avec Home Assistant OS sur carte SD (SSD plus tard : `RASPBERRY_PI.md` §6) ; compte HA propriétaire « fixolite », utilisateur « flowmon » (local seulement). Collecteur = module complémentaire HA (`collector/`, dépôt GitHub public, `repository.yaml` à la racine). Jeton d'envoi : un par usine, saisi dans la configuration du module, jamais dans le dépôt.
*Reporté :* panneau de connexion des capteurs dans l'application (O8), conversion hauteur → volume.

**Capteurs : le local au maximum.** Home Assistant doit rester le plus indépendant possible des services en ligne ; pour un nouveau capteur, préférer une liaison locale.
*Raison :* indépendance vis-à-vis d'Internet et des serveurs d'un fabricant.
*Reporté :* choix des capteurs, et façon de relier les appareils Tuya existants du client (intégration officielle en ligne ou solution locale).

## 07/12/2026

**Trois pages, une question chacune (Consommations, Facture, Prix).**
Consommations : qui consomme, quand, combien (le coût par équipement y est, bouton €). Facture (ex-Coûts) : combien l'usine paie, pour quoi, et est-ce que ça monte. Prix : à quel prix l'usine achète, y compris les pleins à chiffrer.
*Raison :* Coûts mélangeait la facture, une liste de tâches (pleins à chiffrer) et un coût par équipement en doublon avec Consommations. Les outils du métier (suivi énergétique, ISO 50001) séparent le point de vue technique du point de vue achats.
*Reporté :* comparaison avec les factures des fournisseurs, budget, projection de fin de mois. Rien n'est construit avant une demande du client.

**La page Couches devient « Consommations ».** Refonte faite par Victor (vue d'ensemble, fiche équipement). L'ancienne adresse `#/couches` redirige.

**Nettoyage page par page.** Chaque page est repensée pour le client (pratiques du métier, simplicité), une à la fois. Ordre : Consommations (fait), Facture, puis Usine, Flux, Alertes, Administration.

**Vocabulaire du nettoyage (10/12/2026).** « Aucune valeur » pour toute absence de valeur (plus de « Pas de relevé », « Pas de valeur », « Aucune mesure »). Section Prix « Remplissages » renommée « Pleins et livraisons » (plein = détecté, livraison = saisie). Cadre : notes/CHARTE_UI.md, PAGES.md, AUDIT_UI.md.

**Page Usine allégée (10/12/2026).** Bandeau des prix et bilan 7 jours retirés (montants : mode Euros ; prix : écran Prix ; total : Facture). Options du plan sur le plan : [Quantités|Euros], [Pertes], menu « Affichage » (disposition, détail, déplier/replier, animation). Barre du haut : filtres à gauche, temps à droite, plus de libellé d'heure en double. Bouton « Voir ses consommations » en haut du panneau. Fenêtre « Plein détecté » supprimée : pastille sur l'onglet Prix (si droit de chiffrer), ligne « N plein(s) à chiffrer » dans le panneau du stock, filtres Stock et État sur la liste des pleins.

**Page Prix : pas prioritaire.** Elle a du sens telle quelle ; les améliorations de textes viendront plus tard. La série « day-ahead » est gardée et affichée « Aucune valeur » tant qu'aucune vraie donnée ne l'alimente (option A).
*Reporté :* récupération des vrais prix du marché (O12).

**Un seul nom par élément, unique.** Zones, équipements, ressources et sources d'un flux ont un seul champ « Nom » (plus de champs fr/en/it). Le nom est unique par type (sources : par flux), sans tenir compte de la casse, des espaces ni de la langue. Un élément traduit garde ses traductions tant qu'on ne le modifie pas.
*Raison :* trois champs par nom alourdissaient tous les formulaires.

**« Sans capteur » au lieu de « Valeur de démo ».** « Valeur de démo » n'apparaît que pour une valeur réellement simulée.

**Écart maximal entre deux lectures : retiré de l'écran.** Le réglage reste possible dans le fichier d'usine et l'API (15 min par défaut).

**Capteur prévu (planned) ou en défaut : ses lectures sont refusées** (`not_ingestable`). Exception : un capteur de niveau en défaut reste accepté.

**Rien n'est calculé avant la première donnée réelle de l'usine** (estimations comprises). **Une valeur tirée de lectures réelles ne devient jamais « simulée »**, même si le capteur repasse en simulé.

**Questions Home Assistant (Q2) : après l'installation du Raspberry Pi.**

**Traçabilité des décisions : ce fichier.**

## 06/12/2026

**L'« instant présent » suit l'horloge quand les données sont à jour.** Si la dernière mesure réelle a moins de 24 h, les écrans s'ouvrent sur la dernière heure terminée ; un flux sans valeur y affiche « — ». « En direct » (pastille verte) quand la dernière heure terminée a une mesure réelle. Données anciennes : dernière heure complète, comme avant.
*Raison :* un seul flux en retard (saisie par jour, capteur muet) faisait reculer toute l'usine.

**Kit de test fonctionnel** (`tools/test_kit/`) : usine de test avec capteurs réels, script d'envoi de lectures, scénarios. Sert de test de non-régression après chaque vague.

## 04/12/2026 (soir) — informations du client

**Home Assistant sur un Raspberry Pi, installé dans l'usine.** Victor le commande et le configure. Le client utilise Tuya aujourd'hui ; peu de capteurs existants : l'installation part presque de zéro. `state_class` peut être exigé sur nos capteurs. Home Assistant a accès à Internet.
**Premier vrai capteur : le niveau de la citerne de mazout.**
**Matériel :** Raspberry Pi 5 (4 ou 8 Go), alimentation officielle 27 W, boîtier avec ventilateur, SSD NVMe, carte SD. L'analyse d'images par caméra, prévue plus tard, se fera sur une **machine séparée**.
*Reporté :* commande de vannes on/off (affichée comme un équipement), plus tard.

## 04/12/2026 — réponses D1 à D9

- **D1 Cadence :** l'application travaille à l'heure. Les lectures brutes arrivent à la cadence du capteur et sont agrégées en heures. Passer à 15 min seulement si le client le demande.
- **D2 Compteurs :** index cumulatif par défaut (robuste aux lectures perdues) ; `rate` pour une puissance ou un débit. Pas d'impulsions (Home Assistant sait les convertir).
- **D3 Fuseau horaire :** réglable par usine dans les Paramètres.
- **D4 Protocoles :** on commence par Home Assistant.
- **D5 Suppression d'une usine :** deuxième confirmation par le mot de passe, vérifiée côté serveur.
- **D6 :** `--no-live` et `FLOWMON_LIVE` supprimés, avec un message clair s'ils sont encore utilisés.
- **D7 :** `flowmon purge-simulated` pour retirer les données simulées (la démo ne peut pas être supprimée).
- **D8 Précision par capteur :** reportée après le bilan réel (O15, O21).
- **D9 :** remplacée par une question au client : comment chaque ressource est-elle facturée (Q1).

## 03/12/2026 — règle « on n'invente rien » (audit en 10 points)

**Règle :** rien qui ne puisse être reproduit par le client dans l'application ; aucune valeur, aucun seuil ni scénario codé en dur pour la démo ; ce qui n'est pas implémenté n'apparaît ni à l'écran ni dans la doc ; toute donnée simulée est signalée ; valeur manquante = absente, jamais 0 ; le simulateur ne reçoit plus de nouveaux scénarios.

1. Simulation **éteinte par défaut**, lancée seulement sur demande (paramètre de lancement).
2. Réglages, biais et scénarios de démo : déplacés en paramètres du simulateur.
3. Flux calculés : paramètre + saisie d'une valeur estimée par jour ; estimation par le reste de l'usine si assez précise (O14 fait, O15-O16 plus tard).
4. Stocks : déclencheurs réels uniquement (capteur de niveau ou saisie manuelle).
5. Prix du marché : simulés seulement avec la simulation ; vrais prix à trouver (O12).
6. Capteurs : un vrai capteur doit être parfaitement fonctionnel (O6, O24 faits ; O8, O9 à faire).
7. Seuils fixes dans le code : à exposer en réglages ou documenter (O18).
8. Usine de démo inchangée ; suppression d'une usine (admin seul) avec double confirmation.
9. `staticDemo.ts` supprimé.

## Une seule règle pour le niveau d'un stock (10/12/2026)

- Niveau = dernier niveau connu (capteur de niveau ou relevé de jauge, le plus récent) + livraisons saisies − sorties mesurées. Le capteur reprend la main dès qu'il parle.
- Niveau estimé affiché avec « ≈ », l'origine et la date du point de départ sont indiquées ; courbe en pointillés sur les heures estimées.
- Un relevé de jauge peut se saisir sur un stock à capteur (bouton affiché quand le capteur est muet ou n'a jamais transmis).
- Sans point de départ, ou si une sortie n'est pas mesurée : niveau inconnu, jamais 0. Pas de seuil arbitraire (le capteur est dit muet après 3 h, comme pour les autres capteurs), pas de « jours d'autonomie restants ».
- L'alerte « Stock bas » travaille sur le niveau estimé. Les prix pondérés restent calculés sur les seuls niveaux relevés.

## Page Alertes (10/12/2026)

- Chaque alerte non résolue dit quoi faire : une phrase d'action et un bouton selon la règle (flux, consommations de l'équipement, stock). Aucune action pour une alerte résolue ou d'une règle inconnue.
- Liste : déjà triée (ouvertes, acquittées, résolues ; dans chaque groupe, gravité puis date), inchangé.
- Onglet Règles : une ligne par règle (nom, gravité ou « Désactivée », réglage principal), dépliée pour modifier ; « Modifications non enregistrées » reste visible si la ligne est repliée.
- « Mes notifications » est resté en bas de l'onglet Règles jusqu'à l'étape 6, puis a été remplacé par Administration > Notifications (voir plus bas).

## Page Flux (10/12/2026)

- Colonne « Origine de la valeur » : sous la pastille, le nom de la source qui donne la valeur, et si un capteur en service ne parle pas, « Capteur jamais reçu » ou « Capteur muet depuis {durée} » (même règle d'état que la fiche du flux). Rien n'est écrit pour un flux sans capteur.
- « Jamais reçu » ne vaut que pour un capteur : une estimation ou des relevés manuels qui n'ont encore rien fourni affichent « Aucune valeur », avec la raison au survol (le flux dont l'estimation dépend n'a pas de valeur ; aucun relevé saisi).

## Flux : lisibilité (10/12/2026)

- Liste groupée par ressource (titre « Électricité (8) ») au lieu d'une colonne Ressource ; le tri joue à l'intérieur des groupes.
- Origine de la valeur sur une seule ligne : pastille, nom de la source (tronqué, nom complet au survol), icône d'avertissement si le capteur est muet ou jamais reçu ; « Aucune valeur · capteur jamais reçu » dans une seule pastille quand il n'y a rien.
- Résumé en pastilles cliquables (Sans valeur, Capteur à vérifier, Estimés, En alerte, Sans source) à la place des deux cases à cocher ; pastille à 0 masquée sauf si active. Tri par origine : à traiter d'abord.
- Cellule Alertes vide quand il n'y a rien.
- Refusé par Victor : fusionner « De → Vers » et « Usage / maximum » dans une même cellule. Les deux colonnes restent séparées.

## Administration > Capteurs (10/12/2026)

- Nouvel onglet « Capteurs » (droit de modifier la configuration : administrateur et responsable), entre Comptes et Journal : encadré « Brancher un collecteur » (adresse de flowmon, jeton, code du capteur), liste des capteurs avec ce qu'ils mesurent, leur état et leur dernière lecture, jetons d'envoi.
- États affichés : En ordre, Jamais reçu, Muet depuis {durée}, Prévu / En défaut / Retiré / Relié à rien (ne reçoit rien), Simulé. Jamais de dernière lecture inventée quand rien n'est arrivé. Pastilles Muets / Jamais reçus / Hors service ; tri : les muets depuis le plus longtemps d'abord.
- Jeton : le secret n'est affiché qu'une fois, dans une fenêtre, jamais conservé dans le navigateur ; la liste montre seulement son début ; révocation avec confirmation ; création et révocation au Journal.
- Lecture seule pour les réglages d'un capteur (facteur, écart maximal) : pas demandé par Victor.
- `/sensors` renvoie en plus les noms traduits (`from_name(s)`, `to_name(s)`, `level_entity_name(s)`).

## Administration > Notifications (10/12/2026)

- Nouvel onglet « Notifications » (administrateur), entre Capteurs et Journal : la liste de ceux qui reçoivent par e-mail les alertes de l'usine affichée. Une liste par usine.
- Un destinataire est un compte actif (langue du compte) ou une adresse libre (langue au choix, français par défaut), chacun avec sa gravité minimale. Ajout, changement de gravité ou de langue, retrait avec confirmation ; tout est inscrit au Journal.
- Plus de « Mes notifications » dans l'onglet Règles, plus de réglage d'alertes dans la fiche d'un compte : seuls les administrateurs gèrent les destinataires (réponses de Victor : oui / non / ok). Les administrateurs voient dans l'onglet Règles un renvoi vers Administration > Notifications.
- Les anciens réglages par compte sont repris à la mise à jour : chaque compte qui recevait des alertes devient destinataire de chaque usine, avec sa gravité minimale.
- Un compte désactivé reste dans la liste (signalé) mais ne reçoit rien ; un compte supprimé en sort. Avertissement en haut de l'onglet quand le serveur n'a pas de serveur d'envoi.
- Sans authentification il n'y a pas de comptes : la liste n'est pas gérable (403 `auth_disabled`).

## Administration > Capteurs : tableau utile (10/12/2026)

- En-têtes triables (Capteur, Mesure, État, Dernière lecture), tri par défaut « à traiter d'abord » ; second clic = ordre inverse.
- Recherche (code, modèle, ce que le capteur mesure, code du flux ; sans accents ni majuscules), menu Type (flux / niveaux de stock), pastilles d'état dont les chiffres suivent la recherche, « n capteurs affichés sur N », « Effacer les filtres », message quand rien ne correspond.
- Chaque ligne a un lien : « Régler » ouvre l'onglet Valeur du flux, « Voir le stock » la fiche du stock. Rien si on ne sait pas où le capteur est relié. Les réglages restent hors du tableau (lecture seule, comme décidé).
- Une phrase explique les états « hors service » (prévu / en défaut / retiré / relié à rien : statut du matériel déclaré dans la configuration, pas une détection) et « simulé ». Pas de phrase pour « Jamais reçu » ni « Muet » : ils se lisent d'eux-mêmes.

## Administration > Capteurs : se règlent depuis la page (15/12/2026)

Remplace « lecture seule » et « prévu / en défaut / retiré » de la section du 10/12.

- Le fichier d'usine ne déclare plus que le capteur réel `citerne_mazout`. Tous les autres capteurs « prévus » (27 sources de type capteur et `niv_silo_pse_brut`) sont retirés : ils n'existaient pas.
- La page a un bouton « Ajouter un capteur » (flux ou niveau d'un stock) et, par ligne, « Modifier » et « Retirer ». Réglages : modèle, protocole, état installé / en défaut, nature (index ou débit) et rebouclage pour un flux, facteur, écart maximal entre deux lectures. Tout se change à tout moment, y compris pour un stock.
- L'état affiché est OK ou NOK. Sous le NOK, la cause en une ligne (muet depuis X, aucune lecture reçue, en défaut, retiré). Plus de « prévu, pas encore posé » dans l'interface.
- Statut `planned` : retiré de l'interface, des choix, de l'API (refusé en écriture) et du fichier d'usine ; conservé en base et dans le chargeur pour ne pas casser les fichiers de démonstration. Un ancien capteur `planned` s'affiche NOK.
- Capteur retiré : retrait logique (les lectures restent), absent de la liste, son code n'est pas réutilisable.
- Origine : migration 028, colonne `sensor.origin` ('file' ou 'app'). Un capteur de niveau créé ou modifié dans l'application est 'app' : le rechargement du fichier d'usine ne le modifie ni ne le retire. Un capteur 'file' absent du fichier est retiré.
- Un stock n'a qu'un capteur de niveau. Le code d'un capteur et ce qu'il mesure ne changent pas (retirer puis ajouter). Changer le facteur ou l'écart maximal recalcule les heures passées.
- Journal : `config.sensor_add`, `config.sensor_edit`, `config.sensor_delete`.
- `citerne_mazout` : facteur 250 provisoire (25 000 L / 100 %), à confirmer avec la capacité réelle et la forme de la cuve. Écart maximal 30 min : à relever (ex. 90) seulement si la cadence réelle de Tuya via HA est horaire.
- La route Tuya cloud via HA est temporaire.

## Usine Fixolite : circuit d'eau réel d'après le synoptique du manager (18/12/2026)

- Source : fichier HTML « FIXOLITE — Portail Supervision, Maintenance & Magasin » remis par le manager. Repris : un nœud par équipement réel (puits, cuves C1 à C5, collecteurs COL 1 et COL 2, adoucisseurs T1 et T2, compteur d'eau adoucie, bâche chaudière, accumulateur vapeur, tour de refroidissement, réservoirs de vide RV-M1 à M4, formeuses M1 à M4, bâche d'eau récupérée).
- Pas repris : vannes (pas pour le moment), pompes (sans mesure ni flux propre : nommées dans les descriptions), filtres et vase d'expansion (sur un tuyau, ce qui entre en sort), mélangeur et WC ouvriers, by-pass MV20/MV21, et aucun chiffre du synoptique (débits, pressions, DN).
- `adoucisseur` et `formeuse` sont retirés (remplacés par T1/T2 et M1 à M4). Les estimations du pilote attachées à la formeuse unique (air, chaleur, rebuts, circuit du radiateur) ne suivent pas : elles seraient inventées par machine. `est_osmosee_mazout` disparaît : l'alimentation de la chaudière est mesurée.
- Capteurs réels (Home Assistant) : niveaux C1 (`c1_eau_dur`, 3 m³), C2 (`c2_eau_recyclee`, 10 m³), C3 (`c3_eau_osmosee`, 15 m³), C5 (`c5_eau_douce`, 15 m³), facteur = capacité / 100 ; compteur « Alimentation chaudière » total sur bâche -> chaudière (`debit_eau_osmosee_chaudiere_total`, index, facteur 0,001 L -> m³). Le compteur « session » n'est pas utilisé. Capacités C1 et C3 d'après les noms des capteurs (le synoptique dit 2 000 et 10 000 L), à confirmer.
- Toute la boucle de process (C2, formeuses, bâche récup., C4, tour) garde la ressource `eau_douce` ; « recyclée » n'est que le nom de la cuve C2.
- Gardés tels quels : électricité, compresseur, prémousseur, silos, sel, égout, pertes. Le radiateur est gardé (alimenté par COL 2, aller-retour avec M1 à M4). L'eau de pluie va dans C1.
- Estimations déduites des capteurs réels : C3 -> bâche = alimentation chaudière x 1 (petite bâche) ; vapeur chaudière -> accumulateur = 1 000 kg par m³ d'eau alimentée (plafond : purges non déduites).
- (Fait le 22/12/2026) méthode d'estimation « bilan de stock » (flux inconnu = variation du niveau + flux connus) pour le mazout brûlé (baisse de la citerne) et la production de l'osmoseur (sortie + hausse de C3). Limite : 1 % de niveau = 250 L de mazout, 150 L pour C3.

## Passe finale des écrans (10/12/2026)

- Audit rejoué sur tous les écrans (normal, mobile, erreur du serveur, chargement) : aucune erreur de script, aucun texte cassé (undefined, NaN, clé de traduction brute), aucun débordement horizontal ; essai complet avec vraie connexion pour Notifications, Capteurs, Règles et fiche de compte.
- Messages d'erreur réécrits pour l'usage : « Le serveur ne répond pas. Réessayez dans un instant ; si le problème persiste, prévenez la personne qui administre flowmon », avec un bouton « Réessayer ». Plus de commande de développeur (`flowmon serve`) dans les écrans ; l'édition désactivée renvoie à la documentation technique.
- Bouton « Réessayer » des cartes d'erreur plus étiré sur toute la largeur.
- Reste pour plus tard, à la demande de Victor : traduction des noms anglais de l'usine pilote, vocabulaire en/it, cartes restantes du Kanban.

## Simulation de l'usine pilote (10/12/2026)

- Tous les capteurs de l'usine pilote sont simulés DANS Home Assistant par un seul paquet YAML (`collector/ha-simulation/flowmon_usine.yaml`, 26 capteurs + la citerne déjà en place), remontés par le collecteur : plus de script à laisser tourner (demande de Victor : « trop de chipot »).
- Le paquet est généré par `tools/test_kit/simulation_pilote.py ha-paquet`. Chaque capteur est une fonction du temps (semaine type, heure locale) : rien à initialiser. Le solaire est une journée type de décembre (plus de météo variable) pour rester périodique.
- Bascules : 3 capteurs deviennent « indisponible » à heures fixes (modèle `availability` de HA), le collecteur n'envoie rien, le flux passe sur son secours ou son estimation. Dérive : débitmètre d'air du prémousseur +25 % toute la semaine.
- Usine pilote : les 7 flux de perte « calculés » deviennent des flux mesurés, pesés ou estimés (le bilan d'équilibre n'existe pas encore) ; résultat contrôlé sur une semaine complète dans le bac à sable : 36 flux sur 37 avec valeurs, 9 pertes sur 9.
- Le script reste facultatif : `historique` / `continuer --avec-ha` rejouent ce que HA enverra ; `verifier` contrôle flowmon (≥ 90 % de flux avec valeur, ≥ 2 pertes, bilan électrique ±1 %, bascules, dérive, alertes, pleins du silo, sel). Un test compare les gabarits Jinja de HA et le script (valeurs, silences).
- Limites dans `SIMULATION_PILOTE.md` : alertes « hors ouverture » et « anormale » dès la semaine 2 ; une heure sans valeur au changement d'heure ; sel et eau de ville saisis à la main.
- `essai_pilote.py` et `SCENARIOS_PILOTE.md` marqués comme remplacés pour la simulation complète.

## Vue schématique en symboles techniques (23/12/2026)

- Demande de Victor : une vue minimaliste pour quelqu'un qui connaît l'usine, sans grosse carte, avec les signes techniques. Maquette validée avant de coder.
- Un symbole et un nom par équipement ; une conduite par ressource, qui se ramifie. Remplace les anciennes vignettes (pas de troisième vue).
- Épaisseur constante (avant : proportionnelle au débit) : plus lisible, la quantité s'affiche au survol. La vue détaillée garde l'épaisseur proportionnelle.
- Flux nuls ou sans valeur dessinés en gris (avant : cachés) : le schéma garde la même forme jour et nuit. Pertes en tirets.
- Téléphone : s'ouvre sur la première zone de l'usine, l'ensemble y est illisible.
- Symboles dessinés par nous, dans l'esprit d'ISO 10628-2 / ISO 14617, ISA-5.1 et IEC 60617, sans prétendre à la conformité : seules les cuves et silos ont été comparés à l'aperçu public de l'ISO. À faire relire par une personne du métier.
- Les pictogrammes restent disponibles ; les plus courants sont traduits en symbole équivalent dans cette vue, pour ne rien avoir à ressaisir.

## Nettoyage et documentation (23/12/2026)

- Demande de Victor : retirer le superflu accumulé (fichiers, code mort, tests en double), tester toute l'application, écrire une documentation complète.
- Documentation réécrite de zéro, en français seulement, en 7 dossiers. Elle ne décrit que ce qui existe. Le « Parcours de démonstration » est retiré : il ne parlait que de l'usine fictive.
- Chargée dans toutes les usines, et à la création d'une usine (avant : seulement l'usine par défaut, donc vide chez Fixolite).
- Reporté : routes d'API que l'interface n'appelle pas, laissées en place.

## Suppression, vocabulaire et navigation (23/12/2026)

- **Supprimer** un équipement, une zone, une ressource ou un flux depuis l'application (`config.edit`). L'élément est masqué, jamais effacé : mesures en base, factures passées inchangées, le recréer retrouve son historique. Un équipement part avec ses flux ; une zone doit être vide ; une ressource ne doit plus servir. Refus si l'estimation d'un autre flux en dépend.
- **« Projet »** (terme de Fixolite) = ce qu'on crée, choisit, règle, supprime. **« Usine »** = le lieu réel (écran Usine, usine fermée, heure de l'usine).
- Prix : une ressource à plusieurs prix sans prix général montre le minimum et le maximum. Origine des valeurs : part des heures, comme sur les cartes des sources.
- **Réglages d'écran gardés** (recherche, filtres, période, heure, zoom, défilement) au changement d'écran et au rechargement. Dans l'onglet du navigateur seulement : une vieille recherche qui réapparaît des jours plus tard ferait croire que des flux ont disparu.
- **Liens entre écrans** : utiles à tous, pas seulement au développement (devant un chiffre étonnant, la question suivante est « d'où vient-il ? »). Règle : un nom ou un chiffre mène à SA fiche ; pas de boutons ajoutés pour le reste. Toute navigation est un vrai lien (clic molette).
- **Routes d'API inutilisées supprimées** (écrites avant les écrans, remplacées depuis) : `/sankey`, `/costs/by-entity`, `/tariffs`, `/tariffs/effective`, `/totals`, `/graph/hours`, `/config/loads`, `/compare`, `/losses`, `/efficiency`, `/stats/periods`, `/prices`, `/entities/{code}/balance`, `/config`. Gardée sans écran : `/data-quality` (heures manquantes, utile avec de vrais capteurs). Les vues SQL et l'agrégat journalier restent. Comparer deux périodes reste reporté : à refaire avec l'écran.

## Règles permanentes

- Les secrets (clé DeepL, SMTP, jetons) sont uniquement dans `.env` ou l'environnement, jamais dans le dépôt, la doc ni les exemples.
- Victor commite, pousse et redéploie lui-même.
- Réponses courtes et simples ; pas de fonctionnalité non demandée.
