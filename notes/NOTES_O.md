# NOTES_O : règle « on n'invente rien » — TODO, ordre de priorité, analyses (03/12/2026)

Statut : analyse (03-04/12) ; VAGUES 1 (O1, O2, O5, §10) et 2 (O3, O4, O19, O23, §12) RÉALISÉES le 04/12 ; le reste n'est pas codé. Point de départ : l'audit du 03/12 (10 points) et les décisions de Victor (réponses aux points 1 à 10).
Règle (CLAUDE.md, Conventions) : le produit approche de l'implémentation avec de vrais capteurs ; on n'ajoute rien que le client ne puisse pas reproduire dans l'application (réglage, saisie, calcul réel) ; aucune valeur / seuil / scénario codé en dur « pour la démo » ; ce qui n'est pas implémenté n'apparaît ni à l'écran ni dans la documentation ; toute donnée issue du simulateur est signalée ; le simulateur ne reçoit aucun nouveau scénario.

## 1. Principe directeur

Tout ce qui est « de démonstration » passe par le simulateur, et le simulateur est éteint par défaut. Simulateur éteint = les seules données de l'application sont réelles, saisies ou importées. Une valeur manquante reste absente (jamais 0, jamais inventée). Ce qui est écrit par le simulateur porte `origin = 'simulated'` (déjà vrai pour `measurement` ; à vérifier pour les relevés, livraisons, prix et jauges, tâche O3).

## 2. Décisions de Victor -> tâches

| Pt | Sujet | Décision | Tâche |
|---|---|---|---|
| 1 | Simulation lancée au démarrage du serveur | Désactivée par défaut, lancée seulement sur demande | O2 |
| 2 | Paramètre de lancement | Oui, avec le point 1 | O2 |
| 3 | Réglages / biais / scénarios taillés pour la démo | Paramètre (partie `values`) | O3 |
| 4 | Flux calculés (formules de démo) | Paramètre + saisie d'une valeur estimée JOURNALIÈRE par l'utilisateur ; estimation par le reste de l'usine si assez précise | O3, O14, O15, O16 |
| 5 | Stocks (opérateur et historique fictifs) | Paramètre ; déclencheurs réels : capteur de niveau (hausse) ou saisie manuelle ; autres pistes à signaler | O3, O17 |
| 6 | Prix du marché simulés | Paramètre ; solution à trouver quand la simulation est éteinte (« gros point noir ») | O3, O12, O13 |
| 7 | Capteurs jamais lus | Paramètre ; l'ajout d'un vrai capteur doit être parfaitement fonctionnel ; « on en est où ? » | O6 à O11 |
| 8 | Seuils fixes dans le code | Piste validée : les exposer en réglages ou les documenter ; analyse notée | O18 |
| 9 | Données de l'usine démo | Rien à changer ; MAIS suppression d'une usine (admin seul) avec DOUBLE confirmation | O5 |
| 10 | `staticDemo.ts` | Supprimer | O1 |

## 3. Ordre de priorité (mis à jour le 04/12 après les réponses D1 à D9)

Critère : d'abord ce qui est petit, sans dépendance et qui rend l'application honnête ; ensuite le socle des données réelles (sans lui l'application est vide quand la simulation est éteinte) ; ensuite ce qui s'appuie sur lui.

| # | Tâche | Taille | Dépend de |
|---|---|---|---|
| 1 | O1 Supprimer `staticDemo.ts` et son test | S | — |
| 2 | O2 Simulation éteinte par défaut + paramètre de lancement ; anciens `--no-live` / `FLOWMON_LIVE` supprimés (erreur claire si la variable existe encore) | S/M | — |
| 3 | O5 Suppression d'une usine : récapitulatif + code, puis mot de passe vérifié côté serveur | S | — |
| 4 | O3 Parties de la simulation + signalement `simulated` partout | M | O2 |
| 5 | O4 Écrans et documentation : retirer ce qui n'existe pas | S | O2 |
| 6 | O19 Commande de purge des données simulées (`flowmon purge-simulated`, à blanc par défaut) | S/M | O3 |
| 7 | O14 Valeur estimée du jour saisie par l'utilisateur | S/M | — |
| 8 | O20 Fuseau horaire réglable dans les Paramètres de l'usine + vérification de toutes les pages | M | — |
| 9 | O6 Entrée des données réelles : socle (L0 + L1), natures `index` et `rate` seulement | M + M | — |
| 10 | O9 Connecteur Home Assistant (statistiques horaires) = premier collecteur (L4 réduit) | M | O6 |
| 11 | O7 Import CSV / Excel (L3) | M | O6 |
| 12 | O12 Prix réels : connecteur Energy-Charts (NOTES_L §D) | M | — |
| 13 | O8 Panneau « Connexion » du capteur (L2) | M | O6 |
| 14 | O15 Flux calculés : bilan réel (NOTES_L §H) | M | O6 de préférence |
| 15 | O17 Stocks : import de bons de livraison | S | O7 |
| 16 | O18 Seuils de détection en paramètres de l'usine | M | — |
| 17 | O11 Simulateur = client de l'API d'entrée | M | O6 |
| 18 | O13 Retirer la simulation de prix | S | O12 |
| 19 | O16 Suggestion de ratio depuis l'historique | S/M | O15 (facultatif) |
| 20 | O10 Exploitation + pilote sur site (L5, L6) | S + pilote | O9 |
| 21 | O21 Précision (%) facultative par capteur, plage ± sur les valeurs calculées (D8, décidé le 04/12) | S/M | O15 |
| 23 | O23 Usine sans aucune mesure : l'application ne doit plus être bloquée (écran unique « Aucune mesure en base, générez des données fictives », sans menu) ; navigation complète, écrans vides propres, bandeau véridique. Trouvé le 04/12 en regardant la base purgée ; fait dans la vague 2 | S/M | O2 |
| 22 | O22 Évaluation des alertes SANS simulateur : aujourd'hui seules la simulation et `flowmon alerts evaluate` évaluent les règles ; simulation éteinte, aucune alerte ne s'ouvre (trouvé par O4 le 04/12). Tâche planifiée / boucle d'évaluation propre au serveur, à décider avec O6 | S/M | O6 |

## 4. Kanban

Colonnes : À décider / À faire (dans l'ordre) / En cours / Fait. Version visuelle : artefact « Kanban flowmon — règle on n'invente rien ». Ce tableau est la référence (à mettre à jour ici).

**À décider**
- Question au client (pas à Victor) : pour chaque ressource, comment est-il facturé : prix fixe, prix indexé sur un indice publié, ou prix à chaque livraison ? (remplace D9, voir 5.4)
- Questions au client sur Home Assistant : où tourne-t-il (matériel), quels capteurs y sont déjà branchés, ces capteurs ont-ils une `state_class` (compteurs `total_increasing`) ? (voir 5.9)

**Décidé le 04/12** (détails en section 8) : D1 mesures horaires dans l'application, brutes à la cadence du capteur ; D2 index cumulatif par défaut, débit en second ; D3 fuseau réglable par usine ; D4 Home Assistant d'abord ; D5 mot de passe ; D6 anciens paramètres supprimés ; D7 purge oui ; D8 reporté ; D9 reformulée.

**À faire** : tâches O1 à O20 de la section 3, dans cet ordre.

**En cours** : —

**Fait** : — (l'audit du 03/12, la présente note et ses réponses du 04/12)

## 5. Analyses

### 5.1 Paramètre de lancement (points 1, 2, 3, 5, 6)

Aujourd'hui : `flowmon serve` lance la simulation en continu sauf `--no-live` ou `FLOWMON_LIVE=off` ; `deploy/api-entrypoint.sh` annonce « simulation en continu comprise ».
Proposition :
- `FLOWMON_SIMULATION=off` par défaut ; `FLOWMON_SIMULATION=on` (ou `flowmon serve --simulate`) pour la lancer. Un seul interrupteur, inversion du défaut actuel. `.env` du site de test bepos.be : `on`.
- Parties, uniquement quand la simulation est allumée, via `FLOWMON_SIMULATION_PARTS` (liste ; défaut = toutes) : `values` (mesures, scénarios, anomalies, historique, réglages de démo), `computed` (formules de démo des flux calculés), `stocks` (opérateur, historique et biais fictifs), `prices` (série de prix simulée).
- La commande `flowmon simulate` (génération explicite par lots) reste telle quelle : c'est déjà une demande volontaire.
- Les tests n'en dépendent pas (ils appellent les fonctions directement).
- Le fichier `usine_demo.yaml` reste un exemple, chargé seulement si on le demande : l'entrypoint ne doit plus le charger par défaut (variable `FLOWMON_CONFIG` à fournir).
- Anciens `--no-live` / `FLOWMON_LIVE` : supprimés (décision D6 : avec la simulation éteinte par défaut, ils n'ont plus d'usage). Si `FLOWMON_LIVE` est encore présent dans un `.env`, démarrage avec un message d'erreur clair vers `FLOWMON_SIMULATION`, pour qu'un ancien réglage ne soit pas ignoré en silence.
- Base existante (démo déjà peuplée) : les valeurs simulées y restent, marquées `simulated`. Commande `flowmon purge-simulated` (O19, D7 : oui) : à blanc par défaut (compte ce qui serait supprimé), suppression seulement avec une confirmation explicite, réservée à l'administrateur, journalisée. C'est aussi le moyen de nettoyer la démo qui est le projet par défaut, donc non supprimable (5.7).

### 5.2 Flux calculés (point 4)

Aujourd'hui un flux `computed` (pertes, livraisons, rendement de chaudière) n'a aucun calcul dans l'application : seul le simulateur lui écrit des valeurs (formules de démo). Simulateur éteint, il est vide, ce qui est honnête. Trois moyens réels de le remplir, du plus simple au plus exigeant :
1. **Valeur du jour saisie (O14)** : nouvelle méthode d'estimation « valeur journalière » : l'utilisateur donne une quantité par jour (ou une valeur par défaut) ; elle est répartie sur les heures par le mécanisme de répartition qui existe déjà (heures d'ouverture / profil). Elle coexiste avec le capteur par le résolveur actuel (capteur d'abord, estimation en repli). Valeur marquée ≈. Utile tout de suite, sans capteur.
2. **Bilan (O15, NOTES_L §H)** : perte = somme des entrées − somme des sorties utiles, heure par heure, SEULEMENT si tous les termes sont mesurés (sinon valeur absente, jamais 0), marquée ≈. Précision : c'est une différence de grandeurs proches ; si les mesures sont indépendantes, l'incertitude absolue est la racine de la somme des carrés des incertitudes de chaque compteur (méthode usuelle de propagation, p. ex. [brevet de calcul d'incertitude de compteur] et la revue de Carstens sur l'incertitude des mesures énergétiques). Illustration de calcul (pas une donnée) : entrée 1000 ± 2 %, sortie 900 ± 2 % -> perte 100 ± 27 : l'incertitude relative sur la perte dépasse un quart. Conclusion : le bilan n'est pertinent que si la perte est grande devant l'incertitude cumulée des compteurs ; l'afficher avec une plage ± demande la précision de chaque capteur (D8) ; sinon l'afficher ≈ sans plage et le dire dans la documentation.
3. **Estimation par le reste de l'usine (O16)** : la méthode `flow_ratio` existe déjà (ratio d'un autre flux + constante). Pertinent seulement si le ratio est stable. Proposition réaliste : calculer, sur les jours où TOUT est mesuré, le ratio médian et sa dispersion, les montrer, et laisser l'utilisateur valider le ratio (aucun seuil de « assez précis » codé en dur : c'est l'utilisateur qui juge sur la dispersion affichée). Si pas assez de jours mesurés : rien proposé. Facultatif ; à faire après le bilan.

### 5.3 Stocks (point 5)

Aujourd'hui : niveau déduit (dernière jauge + livraisons − sorties mesurées) ; `detect_refills` repère un plein sur la hausse du capteur de niveau (seuil par défaut 3 % de la capacité) ; livraison saisie à la main (`add_delivery`) ; relevé de jauge manuel (stock sans capteur). Fictif : l'opérateur du stock de sel (livraisons inventées), `meter_bias`, historique de 14 jours, prix de base -> partie `stocks` (O3).
Déclencheurs réels : 1) hausse du capteur de niveau (existe) ; 2) saisie manuelle (existe). Autres pistes :
- **Import de bons de livraison** (CSV : date, quantité, prix) via l'assistant d'import (O17, après O7) : documents réels, saisie en masse, rattrape l'historique.
- **Débitmètre sur la ligne de dépotage** : la livraison devient un flux mesuré entrant ; dépend de l'ingestion (O6).
- **Ticket de pont-bascule** : même chemin que le bon de livraison (import ou saisie).
Rien d'autre à signaler ; surtout pas de livraison « devinée ».

### 5.4 Prix du marché sans simulation (point 6)

Aujourd'hui : la série de prix de l'usine démo est écrite par le simulateur ; la documentation (`prix.fr.md`, `couts.fr.md`) parle de connecteurs qui n'existent pas. Simulateur éteint il n'y a aucune source automatique de prix : c'est le vrai point noir. Valeur absente = coût « non communiqué » (jamais 0 €) : comportement à vérifier à l'écran (O4).
Avis : le problème n'est pas le simulateur, c'est l'absence d'une vraie source. Solution :
1. **Connecteur réel Energy-Charts** (O12, NOTES_L §D) : API publique du Fraunhofer ISE, sans clé, zone BE, licence CC BY 4.0 (attribution obligatoire). Prix réels, utiles au client ET à la démo. Conditions et quotas à revérifier avant de coder. Alternative : ENTSO-E (jeton à demander).
2. Une fois O12 livré, la simulation de prix n'a plus de raison d'être : on la supprime (O13) au lieu de la garder en option.
3. Ressources sans prix de marché automatique (gaz, mazout, eau, sel…) : l'application sait déjà valoriser par tarif daté (prix fixe sur une période), par prix de chaque livraison (ressources stockées) et par série de prix saisie ou importée (CSV de factures). Le seul cas non couvert est un prix INDEXÉ sur un indice publié (formule indice + marge) : à demander au client (question reformulée, voir section 4) avant de rien construire.
4. Prix saisis à la main / CSV : existent déjà.
Ailleurs : les simulateurs d'objets connectés publient par les mêmes protocoles que les vrais appareils (blog AWS IoT, article Digi-Key sur la simulation d'appareils industriels, labs MIMIC d'Eclipse Hono), de sorte que la démo teste le vrai chemin d'entrée. C'est ce que NOTES_L §C prévoyait : le simulateur devient un client de l'API d'entrée (O11) ; il n'a alors plus besoin de chemin d'écriture spécial ni de prix spécial.

### 5.5 Capteurs réels : où en est-on (point 7)

| Existe | Manque |
|---|---|
| Déclarer des capteurs sur un flux, principal / secours / estimation, bascules et dérives, relevés d'index manuels, corrections d'heures, alertes, audit, comptes | Table des lectures brutes ; API qui REÇOIT des lectures ; jetons d'API ; agrégation horaire (index, débit, impulsions) ; panneau de connexion dans l'interface ; import de fichiers ; collecteur dans l'usine |
| Résolveur : choisit la valeur parmi `flow_source_value` | Rien n'écrit dans `flow_source_value` hormis le simulateur, les relevés d'index manuels et les corrections |
| Champs `protocol` / `connection` du capteur | Ils sont stockés mais jamais lus : aujourd'hui, ajouter un vrai capteur le déclare sans qu'aucune valeur n'arrive |

Donc : l'ajout d'un vrai capteur n'est PAS fonctionnel aujourd'hui. Les lots L0 à L6 de NOTES_L §C sont décrits mais aucun n'est commencé. Chemin : O6 (L0 + L1 : socle) -> O7 (import CSV, premier usage réel sans matériel) -> O8 (panneau de connexion) -> O9 (collecteur) -> O10 (exploitation, pilote 3 compteurs). Décisions prises le 04/12 : voir 5.9 (Home Assistant), 5.10 (fuseau) et section 8 (cadence, nature des compteurs).
Critère « parfaitement fonctionnel » (liste de recette) : créer le flux et le capteur dans l'interface ; obtenir un jeton (affiché une fois, révocable) ; envoyer des lectures ; la valeur horaire apparaît ; capteur muet -> bascule vers le secours ou l'estimation ; rebouclage de compteur, trou, donnée tardive (recalcul), changement d'heure, envoi en double (idempotent) ; heure incomplète = absente ; création / révocation de jeton dans le journal d'audit ; page de documentation « Brancher un capteur ». Tant que O8 n'est pas livré, les champs `protocol` / `connection` ne doivent pas laisser croire à une connexion (à masquer ou à étiqueter, O4).

### 5.6 Seuils fixes dans le code (point 8)

Constantes qui décident d'un résultat visible. Proposition : les exposer comme réglages de l'usine (onglet « Seuils de détection » des Paramètres, droit `config.edit`, valeurs par défaut = valeurs actuelles, une phrase de description + lien documentation par seuil, journal d'audit), les autres seulement documentées.

| Constante | Valeur | Rôle | Proposition |
|---|---|---|---|
| `REFERENCE_DAYS` (alerts.py) | 14 jours | niveau habituel hors ouverture | réglage |
| `OFF_HOURS_USUAL_FACTOR` | 1,5 | garde-fou « hors ouverture » | réglage |
| `BASELINE_WEEKS` | 8 semaines | référence « anormalement haut » | réglage |
| `MIN_REFERENCE_HOURS` / `MIN_BASELINE_POINTS` | 24 h / 4 points | minimum pour juger | documenté |
| `MAD_SCALE` | 1,4826 | constante statistique | documenté |
| `CONSISTENCY_OK` / `CONSISTENCY_WARNING` (storage.py) | 3 % / 8 % | recoupement jauge / débitmètre | réglage |
| `CONSISTENCY_MIN_FLOW` | 50 (unité à confirmer dans le code) | volume sous lequel on ne juge pas | réglage |
| `DEFAULT_REFILL_MIN_FRACTION` | 3 % de la capacité | hausse minimale pour un plein | réglage (par stock si possible) |
| `GAUGE_CAPACITY_TOLERANCE` | 1,05 | une jauge peut lire jusqu'à 105 % | documenté |
| `MAX_WARN_FACTOR` (frontend, correction de données) | 1,5 x le max | avertissement de plausibilité | documenté |

Les règles d'alerte ont déjà leurs paramètres modifiables ; ce tableau ne concerne que ce qui ne l'est pas. Stockage : fichier YAML de l'usine (comme les autres éditions), donc pas de migration obligatoire. Risque : multiplier les réglages ; d'où le tri « réglage / documenté ».

### 5.7 Suppression d'une usine (point 9)

Avant la vague 1 : `DELETE /projects/{code}?confirm=<code>` (permission `users.manage` = administrateur seul), bouton « Zone sensible » des Paramètres de l'usine, entrée d'audit `config.project_delete`. Confirmation actuelle : retaper le code. Manque : la 2e confirmation.
Proposition (D5, acceptée le 04/12) : étape 1 = récapitulatif de ce qui sera détruit (nombre d'heures de mesures, période, fichier de l'usine) + retaper le code ; étape 2 = « Dernière confirmation » en ressaisissant son mot de passe, vérifiée CÔTÉ SERVEUR (sinon l'API reste appelable avec le seul code). Journalisé.
Contrainte : le projet par défaut (schéma `public`) n'est jamais supprimable : on ne peut pas supprimer le schéma qui porte aussi les tables globales. Aujourd'hui l'usine démo est le projet par défaut. Pour un vrai client : créer l'usine du client comme projet à part, ou la charger comme défaut dès l'installation ; la rendre supprimable demanderait de VIDER ses tables plutôt que de supprimer un schéma : hors périmètre, à ne faire que si besoin.

### 5.8 `staticDemo.ts` (point 10)

Seul `staticDemo.test.ts` l'importe (vérifié par recherche dans `frontend/src`) : code mort. Supprimer le fichier et son test, relancer tsc / vitest / build.

### 5.9 Home Assistant comme source de données (D4)

Verdict : oui, c'est un bon point de départ ; l'application n'a pas à dépendre d'autre chose. Ce que Home Assistant (HA) offre, d'après sa documentation :
- Il garde des statistiques pour les capteurs ayant une `state_class` (`measurement`, `total`, `total_increasing`) ; en détail 5 minutes pendant 10 jours par défaut, puis des valeurs HORAIRES conservées sans purge (source : https://www.home-assistant.io/docs/configuration/long-term-statistics/ et https://data.home-assistant.io/docs/statistics). Pour un compteur cumulatif, l'heure contient la lecture de fin d'heure (`state`) et le cumul (`sum`) ; pour une puissance, la moyenne horaire.
- Donc la granularité horaire de flowmon (mesure horaire) correspond exactement à ce que HA conserve : consommation de l'heure = différence de `state` / `sum` entre deux fins d'heure, ce que NOTES_L §C prévoit déjà pour les index.
- Accès : API REST (jeton d'accès longue durée, valable 10 ans, copié une seule fois depuis le profil HA) et WebSocket (`recorder/statistics_during_period`, utilisé par des outils tiers ; sa documentation officielle est moins complète que celle de l'action `recorder.get_statistics` : à vérifier avant de coder). HA peut aussi pousser vers un service externe via `rest_command` dans une automatisation.
- Réseau : HA n'est pas forcément joignable depuis Internet (source : tmssoftware.com/site/blog.asp?post=1052). Notre serveur est hors du réseau de l'usine : il faut donc un petit collecteur local qui INTERROGE HA et POUSSE vers notre API d'entrée.
Proposition (O9) : collecteur qui, toutes les heures, lit les statistiques horaires des capteurs déclarés, les envoie à `POST /ingest` (idempotent), et rattrape seul tout trou après une coupure (HA garde l'historique horaire). Préférable à « HA pousse » (une coupure réseau = trou, sans tampon). Le jeton HA reste une variable d'environnement du collecteur, jamais dans le dépôt ni en base.
Limites honnêtes : le collecteur ne voit que les capteurs qui ont une `state_class` ; la qualité dépend des intégrations HA du client (non connues) ; HA n'est pas un automate industriel (si le client a des automates, HA les lit via Modbus / MQTT / OPC UA selon les intégrations disponibles : à confirmer avec lui). Le reste de l'API d'entrée (O6) reste générique : un autre collecteur ou un CSV l'utilise de la même façon.

### 5.10 Fuseau horaire réglable (D3)

État : le fuseau se choisit à la création de l'usine puis est en lecture seule (NOTES_N §1). Raison technique : il est copié dans le schéma de l'usine à sa création (`projects.schema_statements` remplace `Europe/Brussels` dans la vue / l'agrégat journalier `measurement_daily`). Les mesures horaires sont stockées en UTC, donc elles ne changent pas ; seul le regroupement par jour (et les horaires d'ouverture, exprimés en heure locale) dépend du fuseau.
Proposition (O20) : réglage dans les Paramètres de l'usine (`config.edit`), avec avertissement (« les jours seront redécoupés, les horaires d'ouverture gardent leurs heures locales »), qui met à jour le YAML, la table `site` et RECRÉE l'agrégat journalier avec recalcul (comportement TimescaleDB sur bepos.be à vérifier, comme les autres points non vérifiés). Journal d'audit.
Vérification des pages (« bien caler toutes les pages ») : recherche faite dans `frontend/src` : aucun usage direct de l'heure locale du navigateur (`toLocale*String`, `getHours`, `getDate`, `getDay`, `getMonth` : aucune occurrence hors tests et hors `staticDemo`) ; les écrans reçoivent `site.timezone` et passent par les fonctions de formatage. À faire en plus : test automatique avec une usine en fuseau lointain (par exemple Asie / Amérique) qui vérifie les libellés d'heures, les jours, les horaires et les alertes ; relire côté serveur chaque endroit qui découpe par jour ou jour de semaine (alertes hors ouverture, répartition manuelle, agrégats). Cas limite à traiter ou à refuser : fuseaux à décalage de 30 ou 45 minutes (heures pleines locales différentes des heures pleines UTC).
Plusieurs usines : chaque usine garde son fuseau ; les écrans qui mélangent des usines (journal d'audit, comptes) affichent l'heure dans le fuseau de l'usine courante.

### 5.11 Précision par capteur (D8) : à quoi ça servirait

Chaque compteur a une précision (par exemple ± 1 % ou ± 2 % selon la fiche technique). Déclarer cette valeur permettrait : 1) d'afficher une plage « ± » sur une valeur calculée par bilan (perte = entrées − sorties) ; 2) de dire si un écart est significatif ou seulement du bruit de mesure : une perte de 5 ± 27 ne prouve rien, une perte de 100 ± 10 oui ; 3) de remplacer des seuils fixes (recoupement jauge / débitmètre à 3 % et 8 %) par des seuils déduits des précisions déclarées, donc moins arbitraires. Coût : une valeur de plus à renseigner par capteur, que le client doit connaître. Avis : ne pas le faire maintenant ; rouvrir la question quand le bilan (O15) existera, car c'est lui qui en a besoin. Décision : reporté.

## 8. Décisions de Victor du 04/12/2026

| Réf | Décision / réponse |
|---|---|
| D1 cadence | Pas d'incohérence. Deux niveaux : (a) l'application travaille à l'HEURE (mesure horaire, `sampling_interval_minutes = 60`, tout l'écran, les alertes et les agrégats en dépendent) ; (b) les lectures BRUTES sont reçues à la cadence propre du capteur, quelle qu'elle soit, puis agrégées en heures. Le « 15 minutes » de NOTES_L §C n'était qu'une question posée, pas une recommandation. Avec Home Assistant il n'y a même pas de brut à stocker : HA fournit déjà des statistiques horaires (5.9). Passer l'application à 15 minutes serait un gros chantier, à ne faire que si le client le demande ; les prix du marché au quart d'heure sont moyennés à l'heure (NOTES_L §D). |
| D2 nature des compteurs | Conseil : index cumulatif par défaut (compteurs d'énergie, d'eau, de gaz). Robuste aux données perdues : la consommation d'une heure est la différence entre deux lectures, même si les lectures intermédiaires manquent. Un débit ou une puissance instantanée doit être intégré dans le temps et perd ce qui se passe pendant un trou. Donc : deux natures seulement au départ, `index` (par défaut) et `rate` (puissance / débit moyen de l'heure). Les impulsions ne sont PAS construites (Home Assistant sait les convertir en compteur) ; à ajouter seulement si un capteur réel l'exige. Réglée par capteur dans l'interface (O8). |
| D3 fuseau | Réglable par usine dans les Paramètres, pages vérifiées : voir 5.10 (O20). |
| D4 capteurs / protocoles | Pas de détails du client ; il voulait Home Assistant : on commence par là, voir 5.9 (O9). |
| D5 2e confirmation | Mot de passe, vérifié côté serveur (O5). |
| D6 `--no-live` / `FLOWMON_LIVE` | Supprimés (inutiles quand la simulation est éteinte par défaut), avec un message d'erreur clair si l'ancienne variable existe encore (O2). |
| D7 purge | Oui, `flowmon purge-simulated` (O19), car la démo est le projet par défaut et ne peut pas être supprimée. |
| D8 précision par capteur | Expliquée en 5.11 ; reporté après le bilan réel (O15). |
| D9 | Mal posée : remplacée par une question générale au client sur la façon dont chaque ressource est facturée (section 4 et 5.4). |

## 9. Vague 1 : cadrage (04/12/2026) — O1, O2, O5

Décisions ajoutées le 04/12 : D4 : on définit tout nous-mêmes, Home Assistant sera déployé sur le même serveur SSH (réseau interne, jamais de port public) ; D8 : à faire APRÈS le bilan réel O15, comme tâche O21 (champ facultatif « précision (%) » par capteur ; sans valeur = pas de plage ±). Les autres réponses sont validées.

### 9.1 O1 (frontend) — supprimer `staticDemo.ts`

Supprimer `frontend/src/api/staticDemo.ts` et `staticDemo.test.ts` après avoir vérifié (recherche dans `frontend/src`, `README.md`, `CLAUDE.md`, `backend/flowmon/wiki_pages`) qu'aucun autre fichier ni aucun texte n'en dépend ; sinon, retirer aussi la mention. tsc / vitest / build verts.

### 9.2 O2 (backend + déploiement) — simulation éteinte par défaut

- Nouvelle variable `FLOWMON_SIMULATION` : `off` par défaut (variable absente ou vide = off). Valeurs vraies : `on`, `1`, `true`, `yes`, `oui`. Valeurs fausses : `off`, `0`, `false`, `no`, `non`. Toute autre valeur : erreur claire au démarrage (jamais d'interprétation silencieuse).
- `flowmon serve --simulate` = équivalent de `FLOWMON_SIMULATION=on` (l'option l'emporte sur la variable).
- Supprimés : l'option `--no-live` (si elle est passée, message d'erreur clair qui renvoie à `--simulate` / `FLOWMON_SIMULATION`) et la variable `FLOWMON_LIVE` (si elle est présente dans l'environnement, quelle que soit sa valeur : le démarrage échoue avec un message qui renvoie à `FLOWMON_SIMULATION`, pour qu'un ancien réglage ne soit pas ignoré en silence). Valable pour `flowmon serve` ET pour `app_factory` / `settings_from_env` (uvicorn `--factory`). `FLOWMON_LIVE_DAYS` et `FLOWMON_LIVE_MARGIN` ne changent pas.
- `live.live_disabled_by_env` est remplacée par une fonction `simulation_requested(env, flag=False) -> bool` (même module). La commande `flowmon simulate` (par lots) et `flowmon simulate --live` ne changent pas.
- Messages au démarrage : simulation éteinte = « Simulation éteinte (par défaut) : l'API ne reçoit pas de données simulées. Pour la lancer : --simulate ou FLOWMON_SIMULATION=on. » ; allumée = message actuel adapté.
- Déploiement : `deploy/api-entrypoint.sh` n'annonce plus « simulation en continu comprise » mais affiche l'état (`FLOWMON_SIMULATION`) ; le fichier d'usine chargé par défaut (`FLOWMON_CONFIG`) NE CHANGE PAS ; `docker-compose.prod.yml` et `docker-compose.yml` laissent passer la variable (`FLOWMON_SIMULATION: ${SIMULATION:-off}` dans prod, sur le modèle des autres variables) ; `env.prod.example` documente `SIMULATION=off` (mettre `on` pour un site de démonstration / d'essai, jamais chez un client réel) ; `DEPLOY.md` : même explication.
- Documentation à jour : `README.md`, `CLAUDE.md` (ligne « coupée par `--no-live` / `FLOWMON_LIVE=off` »), `backend/flowmon/wiki_pages/technique.fr.md`, commentaires de `live.py` / `app.py` / `cli.py`, `frontend/src/api/types.ts` (commentaire du champ `enabled`).
- Tests : adapter `backend/tests/test_live.py` (les tests de `live_disabled_by_env` / `settings_from_env` / `--no-live`) ; ajouter : défaut = éteinte, valeurs vraies / fausses, valeur inconnue = erreur, `FLOWMON_LIVE` présent = erreur, `--simulate` l'emporte, `--no-live` = erreur claire, `app_factory` sans variable = pas de simulation.
- Fichiers à NE PAS toucher : `simulator.py`, `usine_demo*.yaml`.

### 9.3 O5 (backend + frontend) — suppression d'usine : double confirmation

Backend (agent O5-back) :
- Nouvelle route `POST /projects/{code}/delete` (permission `users.manage`, comme aujourd'hui ; sans authentification `--no-auth` : pas de mot de passe à vérifier, route ouverte comme aujourd'hui) avec le corps JSON `{"confirm": "<code>", "password": "<mot de passe du compte connecté>"}` (`extra=forbid`). Elle REMPLACE `DELETE /projects/{code}`, qui est supprimée (sinon elle contournerait la 2e confirmation). Même logique qu'aujourd'hui (404 inconnu, 409 projet par défaut, 422 `confirm` différent du code, suppression du schéma, de la ligne de la liste, du fichier YAML, entrée d'audit `config.project_delete`, 204).
- Le mot de passe est vérifié CÔTÉ SERVEUR avec `auth.passwords.verify_password` contre le hash du compte de la session (comme `change-password`) ; refus = même famille d'erreur que `change-password` (code et statut à reprendre de cette route, sans révéler d'information supplémentaire) et RIEN n'est supprimé. Ne jamais journaliser le mot de passe. Un refus de mot de passe ne doit pas permettre d'essais illimités : reprendre le mécanisme de ralentissement / verrouillage de la connexion s'il existe et s'applique simplement ; sinon le signaler dans le compte rendu.
- Ordre des vérifications : permission -> projet existe -> pas le projet par défaut -> `confirm` -> mot de passe -> suppression.
- Mettre à jour : tests de `test_projects.py` et de `test_audit.py` (`AUDITED_ROUTES` : la route devient `("POST", "/projects/{code}/delete")`), documentation de l'API (résumé de la route), `NOTES_N.md §2` (une ligne signalant que la route a changé, renvoi à NOTES_O §9.3).
Frontend (agent front) :
- `api/settings.ts` : `useDeleteProject` envoie `POST /projects/{code}/delete` avec `{confirm, password}` ; la suppression de la route `DELETE` n'a pas d'autre appelant.
- `SettingsView.tsx` / `DeleteDialog` en DEUX ÉTAPES dans le même dialogue : étape 1 = récapitulatif (ce qui est supprimé, + période couverte par les mesures `data_start` -> `data_end` du `GET /site/settings` si elle existe, aucune autre donnée nouvelle) + saisie du code de l'usine, bouton « Continuer » ; étape 2 = titre « Dernière confirmation », phrase qui rappelle le nom de l'usine, champ « Votre mot de passe » (type password, `autoComplete="current-password"`), boutons « Retour » (revient à l'étape 1, le code reste saisi) et « Supprimer définitivement » (désactivé tant que le mot de passe est vide ; rouge). Mot de passe refusé : erreur affichée dans le dialogue, on reste à l'étape 2, le champ est vidé. Sans authentification (mode `--no-auth`, vérifier `useAuth().state`) : l'étape 2 est supprimée (pas de mot de passe à demander) et le bouton de l'étape 1 supprime directement.
- i18n en / fr / it (clés typées, parité testée ; les clés non utilisées font échouer le test d'usage) ; l'italien est à relire par un locuteur.
- Accessibilité : focus sur le champ de l'étape, `role`/`aria` comme les autres dialogues, Entrée valide l'étape.
- Tests vitest : la logique de passage d'étape et de désactivation des boutons dans `settings/model.ts` (fonctions pures testées), message d'erreur d'un mot de passe refusé (`auth/errors.ts` si pertinent).

### 9.4 Répartition

Agent `o2-back` : 9.2 ; agent `o5-back` : partie backend de 9.3 ; agent `o-front` : 9.1 + partie frontend de 9.3. Chaque agent ne modifie QUE ses fichiers ; base de test dédiée : o2-back = `flowmon_int2_a_test`, o5-back = `flowmon_int2_b_test`. La suite complète et l'intégration sont faites par le chef de projet.

## 10. Vague 1 : réalisée (04/12/2026) — O1, O2, O5

- **O1** : `staticDemo.ts` et son test supprimés. Restent, sans utilité : `frontend/scripts/export_demo_data.py` et `frontend/demo/demo-data.json` (2,5 Mo), qui ne servent plus qu'à cet ancien mode ; à supprimer sur ton accord (O1 bis).
- **O2** : `FLOWMON_SIMULATION` (défaut off) / `flowmon serve --simulate` ; `--no-live` et `FLOWMON_LIVE` refusés avec un message clair (`live.simulation_requested`, `SimulationSettingError`) ; `docker-compose.prod.yml` : `FLOWMON_SIMULATION: ${SIMULATION:-off}` ; `env.prod.example`, `DEPLOY.md` (section Simulation), README, technique.fr.md à jour. Le fichier d'usine chargé par défaut (`FLOWMON_CONFIG`) ne change pas. **bepos.be : ajouter `SIMULATION=on` dans son `.env` avant de redéployer, sinon plus aucune nouvelle heure simulée.** `.env` local (hors Docker) : la variable doit venir du terminal (`--simulate` ou `$env:FLOWMON_SIMULATION = "on"`), `_DOTENV_KEYS` n'est pas élargi.
- **O5** : `POST /projects/{code}/delete` avec `{confirm, password}` (remplace `DELETE`) ; mot de passe vérifié côté serveur, mêmes erreurs et même ralentissement que `change-password` (5 échecs = 60 s, partagé avec la connexion) ; dialogue en deux étapes ; sans authentification, pas d'étape 2 ; pas de nouvelle clé d'audit (`config.project_delete`). Page de doc `projet` mise à jour (2 images).
- Vérifié : backend 951 tests verts, frontend 839 tests, tsc et build verts, parcours navigateur (étape 1 -> 2, mauvais mot de passe refusé sans déconnexion, retour garde le code, bonne suppression, usine retirée de la liste).
- Points ouverts : italien à relire (« Ultima conferma », « Continua », « La tua password ») ; le refus de mot de passe affiche « Le mot de passe actuel est incorrect » (texte repris de `change-password`) ; le ralentissement est en mémoire, par processus ; `NOTES_A.md` cite encore `--no-live` (historique).

## 11. Vague 2 : cadrage (04/12/2026) — O3, O19, O4

Constat de départ (lecture du code) : presque toutes les tables de données portent déjà une colonne `origin` avec la valeur `simulated` (`measurement`, `flow_source_value`, `price_hourly`, `storage_reading`, `storage_refill`, `storage_delivery`, `storage_gauge`). Exception : `flow_source_reading` (relevés d'index manuels) n'avait AUCUNE origine -> migration `022_reading_origin.sql` (+ `schema.sql` section 13) DÉJÀ ÉCRITE par le chef de projet : colonne `origin` ('manual' par défaut, 'simulated'), reprise des lignes sans auteur dans une base qui a des mesures simulées. Lignes DÉRIVÉES sans marqueur propre : `flow_source_event` (dérives), `alert` / `alert_notification`, `tariff` d'origine `delivery` (reconstruits par `storage.rebuild_fill_tariffs`), `measurement` d'origine `computed` (livraisons déduites par `storage.py`). Les agents ne modifient NI la migration 022 NI `usine_demo*.yaml` ; AUCUN nouveau scénario de simulation.

### 11.1 O3 (agent `o3-back`) — parties de la simulation + signalement

- `FLOWMON_SIMULATION_PARTS` (liste séparée par des virgules, casse et espaces ignorés) et option `flowmon serve --simulate-parts a,b` (l'option l'emporte) : parties FACULTATIVES `computed`, `stocks`, `prices`. Variable absente ou vide = toutes ; `none` = aucune ; nom inconnu = `SimulationSettingError` (erreur claire, jamais ignoré). Sans effet si la simulation est éteinte (le dire dans le message de démarrage seulement si la variable est renseignée). Même option `--simulate-parts` pour la commande par lots `flowmon simulate` si c'est simple (même fonction d'analyse) ; sinon la signaler.
- Sens : `values` = la simulation elle-même (mesures des capteurs simulés, relevés manuels simulés, scénarios, incidents, biais, trous de données), NON facultative. `computed` désactivée : le simulateur n'écrit aucune ligne pour les flux de mode `computed` (formules de démo : pertes, rendement de chaudière…). `stocks` désactivée : `advance_tanks` n'est pas appelé, aucune ligne de niveau / plein / livraison / jauge simulée (opérateur, historique, `meter_bias`, prix de base). `prices` désactivée : aucune ligne `price_hourly`. Les flux qui n'ont alors plus de valeur restent ABSENTS (jamais 0).
- Signalement : toute ligne écrite par le simulateur ou par la partie stocks de la simulation porte `origin = 'simulated'`, y compris les relevés d'index manuels simulés (`simulator.write_manual_readings` : ajouter `origin` à l'INSERT). Un test écrit une petite simulation et vérifie, table par table (les 8 tables de données), qu'aucune ligne écrite par la simulation n'a une autre origine.
- `GET /site/settings` : `simulated` = vrai s'il existe au moins une ligne `origin = 'simulated'` dans l'une des 8 tables (requête `EXISTS` bon marché), au lieu de `measurement` seule (la pastille « Données simulées » reste donc juste après une purge partielle ou si seuls des prix simulés restent). Mettre à jour les tests de `test_api_site.py` concernés et le texte de la page `projet` (voir O4 : ne pas toucher `projet.fr.md`, le signaler dans le compte rendu).
- Déploiement et documentation : `docker-compose.prod.yml` (`FLOWMON_SIMULATION_PARTS: ${SIMULATION_PARTS:-}`), `env.prod.example` (ligne commentée `# SIMULATION_PARTS=computed,stocks,prices`), `DEPLOY.md`, `README.md` (tableau des commandes), `backend/flowmon/wiki_pages/technique.fr.md` (section Simulation), commentaires de `live.py` / `cli.py`, `CLAUDE.md` (ligne de la simulation en continu).
- Tests : analyse de la liste (cas valides / invalides / `none` / vide), chaque partie désactivée n'écrit pas ses lignes (une base de test, une heure simulée), partie activée par défaut écrit tout comme avant (les tests existants restent verts), signalement `simulated` partout, `simulated` de `/site/settings`.
- Fichiers autorisés : `live.py`, `simulator.py` (le strict nécessaire), la fonction `advance_tanks` où qu'elle soit, `cli.py` (options de `serve` et `simulate` UNIQUEMENT : un autre agent y ajoute une sous-commande, relire le fichier avant chaque modification), la route de `/site/settings`, les tests `test_live*.py`, `test_simulator*.py`, `test_api_site.py`, les fichiers de déploiement et de documentation listés. Base de test : `flowmon_int2_a_test`.

### 11.2 O19 (agent `o19-back`) — `flowmon purge-simulated`

- Nouveau module `backend/flowmon/purge.py` + sous-commande `flowmon purge-simulated [--project CODE] [--yes]` dans `cli.py` (n'ajouter QUE ce parseur et sa fonction ; relire le fichier avant de le modifier, un autre agent y touche aux options de `serve`). Projet : `--project` (défaut : le projet par défaut) ; reprendre la façon dont les autres commandes ciblent une usine, ou limiter à ce que la base permet (le dire).
- Par défaut : A BLANC. Affiche, par table, le nombre de lignes `origin = 'simulated'` et la période (min / max `ts`) pour `measurement`, `flow_source_value`, `flow_source_reading`, `price_hourly`, `storage_reading`, `storage_refill`, `storage_delivery`, `storage_gauge`, puis les lignes dérivées qui seraient touchées, puis l'avertissement sur les relevés manuels sans auteur (reprise de la migration 022 : nombre de relevés `simulated` dont `created_by` est NULL). `--yes` exécute, dans UNE transaction ; une erreur (par exemple blocs TimescaleDB compressés : comportement non vérifié ici) annule tout et s'affiche clairement.
- Effets de l'exécution : suppression des lignes `simulated` des 8 tables ; puis dérivés : `storage.rebuild_fill_tariffs(conn, entity, resource)` pour chaque stock concerné ; remise en état des `measurement` d'origine `computed` des livraisons déduites (utiliser les fonctions de `storage.py`, p. ex. celles qui recalculent après modification d'une livraison) ; `flow_source_event`, `alert`, `alert_notification` supprimés SEULEMENT s'il ne reste après la purge aucune mesure d'origine autre que `simulated` dans le projet, sinon laissés en place et listés comme « à examiner » ; rafraîchissement de l'agrégat journalier (`simulator.refresh_daily_aggregate`). La configuration (flux, capteurs, sources, équipements, horaires), les corrections manuelles, les relevés / livraisons / jauges saisis par des personnes, les comptes et le journal d'audit ne sont JAMAIS touchés.
- Audit : nouvelle action `data.purge_simulated` dans `audit.ACTIONS` (acteur NULL, `source="cli"`, projet, détails = nombre de lignes par table, jamais de secret). Côté frontend (seule incursion de cet agent) : libellé dans `features/admin/auditModel.ts` et clé `audit.action.data.purge_simulated` en / fr / it (parité et usage testés ; suivre le motif des autres actions), + test.
- Tests (`backend/tests/test_purge.py`) : à blanc ne change rien ; `--yes` ne supprime que le simulé ; les lignes `manual` (mesure corrigée, relevé, livraison, jauge, prix) sont conservées ; tarifs de livraison reconstruits ; règle des dérivés dans les deux cas (reste du réel / plus rien) ; entrée d'audit ; deuxième exécution = 0 ligne ; `simulated` de `/site/settings` retombe à faux ; mauvais projet = erreur claire.
- Fichiers autorisés : `purge.py`, `cli.py` (sa sous-commande), `audit.py`, `auditModel.ts`, i18n en / fr / it (clés `audit.action.*` seulement), tests `test_purge.py` et ajustements de `test_audit.py`. Pas de documentation (le chef de projet la rédige). Base de test : `flowmon_int2_b_test`.

### 11.3 O4 (agent `o4-docs`) — écrans et documentation : retirer ce qui n'existe pas

Règle : rien n'apparaît à l'écran ni dans la documentation s'il n'est pas implémenté. Faire un relevé, corriger les cas CLAIRS, signaler les autres.
1. Pages `backend/flowmon/wiki_pages/*.fr.md` (sauf `technique.fr.md`, `projet.fr.md` et `administration.fr.md`, réservées à d'autres) : retirer ou reformuler ce qui promet l'inexistant : connecteurs de prix (`prix.fr.md` : « alimentées par un connecteur »), « prix du marché simulés » (`couts.fr.md`), collecteur / connexion automatique des capteurs, import de fichiers, temps réel... Pour `demo.fr.md` : ajouter en tête un encadré qui dit que la page décrit le jeu de données de DÉMONSTRATION produit par le simulateur (éteint par défaut), qu'il n'existe que sur une usine de démonstration, et que ces situations ne se produisent jamais avec de vrais capteurs. Ne rien inventer : décrire l'existant (saisie manuelle, tarif fixe, import ou saisie de prix là où ils existent réellement : vérifier dans le code / l'interface avant d'écrire).
2. Interface : les champs `protocol` et `connection` d'un capteur sont stockés mais ne servent à rien (aucun code ne les lit : NOTES_O §5.5). Les retirer de TOUT affichage et formulaire du frontend (éditeur de capteur / flux, panneaux de détail), SANS toucher au contrat API ni au YAML ; retirer les clés i18n devenues inutiles (le test d'usage l'exige) et adapter les tests.
3. Interface : examiner le badge « En direct » et le texte de la barre de temps quand `live.enabled` est faux (simulation éteinte) ou que les dernières données sont anciennes : si l'interface affirme du temps réel qui n'existe pas, corriger au plus petit changement ; sinon expliquer pourquoi c'est correct. Examiner aussi tout autre libellé fr / en / it qui promet une fonction inexistante (mots à chercher : connecteur, collecteur, import, temps réel, automatique, synchronis) et corriger les cas clairs.
4. Compte rendu : tableau « fichier / avant / après / raison » de tout ce qui a été changé, plus la liste de ce qui a été vu mais laissé tel quel.
- Fichiers autorisés : les pages wiki indiquées, `frontend/src` (composants, i18n en / fr / it, tests), PAS de code backend. Les images des pages ne changent pas. Vérifications : `backend/tests/test_wiki.py` (base `flowmon_int2_c_test`), `npx tsc --noEmit -p .`, `npx vitest run`, `npm run build`. Le chef de projet fusionne ensuite avec les autres agents.

### 11.4 Intégration (chef de projet)

Sections du wiki `technique` (parties de la simulation, commande de purge) : par `o3-back` pour la simulation ; la purge est rédigée par le chef de projet. Ensuite : suite backend complète, frontend complet, parcours navigateur, `sync31`.

## 12. Vague 2 : réalisée (04/12/2026) — O3, O4, O19, O23

- **O3** : `FLOWMON_SIMULATION_PARTS` / `--simulate-parts` (`computed`, `stocks`, `prices` ; défaut toutes, `none` = aucune ; nom inconnu = erreur ; aussi sur `simulate`). Migration 022 (`flow_source_reading.origin`, par projet) ; `simulated` de `/site/settings` = existence de lignes simulées dans les 8 tables. Bug corrigé au passage : estimations écrites jusqu'à 9 jours avant le début de la simulation quand `computed` est coupée. Les valeurs DÉRIVÉES (référence d'une source manuelle ou estimée, livraisons déduites) gardent l'origine `manual` / `computed` : la purge les recalcule.
- **O19** : `flowmon purge-simulated [--project CODE] [--yes]` ; à blanc par défaut (même exécution annulée), refusée si la simulation en continu tourne, audit `data.purge_simulated`. Essai sur une copie de la base de démo : 79 988 lignes simulées supprimées, 34 tarifs de livraison, 93 alertes et 12 événements retirés (plus aucune donnée réelle), deuxième passage = 0 ligne. Les estimations de la période purgée sont SUPPRIMÉES, pas recalculées. TimescaleDB (blocs compressés, rafraîchissement de l'agrégat) NON vérifié.
- **O4** : champs `protocol` / `connection` retirés de l'interface (création : `protocol: 'other'` envoyé car l'API l'exige) ; « En direct » seulement si la simulation tourne et est à jour, sinon « Dernières données » ; pages de doc corrigées (prix, coûts, démo, usine, flux, sources, stocks, alertes) ; message du CLI sur « connecteur de marché » retiré.
- **O23** (nouveau, trouvé en regardant la base purgée) : l'usine par défaut sans mesure bloquait toute l'application (message « générez des données fictives », sans menu). Corrigé : navigation complète, bandeau véridique, écran Coûts sans « 0,00 € » inventé.
- Vérifié : backend 1014 tests verts, frontend 850 tests, tsc et build verts, parcours navigateur de tous les écrans sans mesure.
- **Trouvé, NON traité** : (1) O22 : aucune alerte ne s'ouvre sans simulateur (seuls la simulation et `flowmon alerts evaluate` évaluent les règles) ; (2) « Valeur de démo (non mesurée) » s'affiche sur les flux de perte même sans simulation ; (3) textes qui supposent une réception de capteur qui n'existe pas (`sources.kind.sensor.text`, `panel.storage.noReading`, `stocks.fr.md` cas 1), à arbitrer avec O6-O8 ; (4) exemple YAML de `stocks.fr.md` garde `protocol: modbus` ; (5) cartes « Rôles » de l'administration aux textes décalés (non regardé) ; (6) bandeau en `:has()` contrôlé seulement en 1280 px ; (7) pas d'index partiel sur `origin` (balayage complet de `measurement` pour `simulated` quand rien n'est simulé) ; (8) `NOTES_A.md` cite encore `--no-live`.
- Bases de test : la migration 022 doit être appliquée aux bases de test existantes (fait pour `flowmon_int2_a_test`) ; une base d'usine existante la reçoit au démarrage (`serve`) ou par `flowmon load-config`.

## 6. Autres éléments du backlog (inchangés, non commencés)

Lots L5 à L6 détaillés ci-dessus ; remplir `alert_email` / `alert_min_severity` dans `GET /admin/users` ; noms de flux vides en démo ; relecture italienne ; vérification TimescaleDB sur bepos.be (rafraîchissement des agrégats et correction sur blocs compressés) ; questions au client (NOTES_N §7.7) ; doublons de noms dans `sync_project_files`.

## 7. Sources

- Les simulateurs d'objets connectés utilisent les mêmes protocoles que les appareils réels : https://www.digikey.com/en/articles/accelerate-industrial-iot-application-development-part-1 ; https://aws.amazon.com/blogs/iot/device-simulation-with-aws-iot-and-aws-lambda ; https://marketplace.eclipse.org/content/mimic-mqtt-lab-hono/click
- Home Assistant : statistiques à long terme https://www.home-assistant.io/docs/configuration/long-term-statistics/ ; action `recorder.get_statistics` https://www.home-assistant.io/actions/recorder.get_statistics/ ; API REST et jetons https://developers.home-assistant.io/docs/api/rest/ et https://developers.home-assistant.io/docs/auth_api
- Incertitude de mesure en suivi énergétique : https://ideas.repec.org/a/eee/rensus/v82y2018ip3p2791-2805.html ; propagation par racine de la somme des carrés : https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/7130761

## 13. Vague 3 : cadrage — O14, O20 (04/12/2026)

Règle « on n'invente rien » : rien d'affiché ni de documenté qui ne soit réellement implémenté ; une valeur saisie à la main est marquée « estimée » ; absence de valeur = absence de ligne (jamais 0).

### 13.1 O14 (agent `o14`) — valeur estimée du jour saisie par l'utilisateur
Besoin : quand un flux n'a pas de capteur (ou en attendant), la personne saisit une quantité PAR JOUR (jour local de l'usine) ; l'app la répartit sur les heures et la traite comme une estimation, en repli ou à la place d'un capteur selon la priorité des sources.
Conception retenue :
- Nouvelle table par projet `flow_source_day (source_id, day date, quantity, created_by, created_at, updated_at, origin 'manual'|'simulated' défaut 'manual', PK (source_id, day))` : migration `023_source_day.sql` (par projet, hors bloc GLOBAL) + section 14 de `db/schema.sql` au corps identique (test existant).
- Nouvelle sorte de source `kind: manual` avec `params.entry: day` (sinon `index`, comportement actuel inchangé). Les saisies du jour sont réparties par `_distribute` (mêmes `distribute` flat | profile, `weekday`, `weekend`) en `flow_source_value` (origin `manual`, qualité 1), comme `refresh_manual`. Une fonction `refresh_manual_days` (ou extension de `refresh_manual`) + appel là où `refresh_manual` est déjà déclenché. Les validations `manual_params_errors` acceptent `entry` (`index` | `day`).
- API (dans `routes_sources.py` ou fichier voisin, suivre le motif des relevés d'index) : lister / ajouter-modifier / supprimer les valeurs du jour d'une source ; permission `data.correct` (comme les relevés) ; audit (nouvelles actions, motif des autres) ; refuse une quantité négative, un jour futur, une source non manuelle ou non `entry: day`.
- Interface : dans l'écran des sources du flux, pour une source manuelle `entry: day` : tableau jour / quantité + saisie, modification, suppression ; la valeur apparaît partout comme « estimée » (≈), exactement comme les relevés d'index. Création de source : choix du mode de saisie (index cumulé | quantité par jour).
- Tests : répartition (jour entier, jour de changement d'heure local, week-end), priorité / repli avec un capteur, suppression retire les lignes, permissions, audit, validation.
- Fichiers autorisés (propriété) : `sources.py`, `routes_sources.py`, `audit.py`, migration 023 + `schema.sql` §14, tests dédiés, `frontend/src/features/sources/*`, `frontend/src/api/sources*`, clés i18n préfixées `sources.day.*` et `audit.action.source.day*`. Base de test : `flowmon_int2_a_test` (y appliquer 023). Pas de documentation (le chef de projet la rédige).

### 13.2 O20 (agent `o20`) — fuseau horaire réglable par usine
Aujourd'hui : fuseau fixé à la création du projet, lecture seule ensuite ; `measurement_daily` (agrégat) embarque le fuseau en dur (`projects.schema_statements`).
Conception :
- Paramètres de l'usine (`config.edit`) : champ fuseau modifiable (liste IANA validée par `check_timezone`), avec avertissement clair avant validation : les jours sont redécoupés, les horaires sont lus en heure locale, l'historique d'estimation et les relevés manuels sont redistribués.
- Backend : changer le fuseau met à jour le YAML du projet ET la table `site`, recrée l'agrégat journalier avec le nouveau fuseau (vue simple en bac à sable ; avec TimescaleDB : recréation de l'agrégat continu, NON vérifiée ici — l'écrire dans le compte rendu et DEPLOY/technique), relance la répartition des sources manuelles (`refresh_manual` pour chaque source) et le recalcul des estimations de la fenêtre existante, écrit une entrée d'audit (nouvelle action, ancien -> nouveau fuseau). Opération atomique (transaction) ; refus si la simulation en continu tourne sur ce projet.
- Revue de TOUS les endroits qui découpent par jour / jour de semaine / heure locale côté serveur (alertes hors horaires, `schedule.py`, `storage.py` jours, coûts journaliers, `_distribute`, agrégats, export, CLI) : ils doivent lire le fuseau de la base à chaque usage, jamais une valeur en cache ou en dur ; corriger ou signaler chaque cas.
- Frontend : revue de toutes les pages (barre de temps, graphiques, tableaux, audit, alertes, stocks, coûts, admin données) : les dates / heures affichées et les bornes de jour envoyées à l'API suivent le fuseau de l'USINE (pas celui du navigateur). Corriger les écarts ; garder les helpers existants ; tests avec un fuseau éloigné (par exemple Pacific/Auckland) et un décalage de 30 / 45 minutes (Asia/Kolkata, Asia/Kathmandu).
- Fichiers autorisés : `projects.py`, `routes_projects.py` (ou la route des paramètres de site dans `routes_edit.py` : seulement sa partie fuseau), `schedule.py`, `alerts.py`, `storage.py`, `costs`/`routes_costs.py`, `audit.py` (UNE nouvelle action), tests dédiés, `frontend/src` (pages et helpers de date, i18n préfixée `settings.timezone.*`). NE PAS toucher à `sources.py` hormis l'appel à `refresh_manual` existant (l'agent `o14` y travaille) ni à `frontend/src/features/sources`. Base de test : `flowmon_int2_b_test`. Pas de documentation.

### 13.3 Contrat commun
Relire un fichier juste avant de le modifier (i18n et `audit.py` partagés : ajouts par Edit ciblé, jamais de réécriture complète). Suites vérifiées par chaque agent sur son périmètre ; le chef de projet fait ensuite les suites complètes, le parcours navigateur, la documentation et `sync32`.

## 14. Vague 3 : réalisée (04/12/2026) — O14, O20

- **O14** : source manuelle `params.entry: day` (non modifiable après création), table `flow_source_day` (migration 023, `schema.sql` §14), routes `GET /sources/{code}/days`, `PUT|DELETE /sources/{code}/days/{day}` (`data.correct`), répartition par `refresh_manual` (jours de 23/25 h gérés, `flat` | `profile`), valeurs en qualité 1 « estimée » ; refus : quantité négative, jour futur, source non manuelle / en mode index (les routes de relevés refusent à l'inverse, 422 `not_index_entry`) ; ancre `hourly_profile` interdite sur une source en mode jour. Audit `config.source_day_set|delete` (la table d'audit n'accepte que les catégories auth/account/config/data). Affichage de la quantité saisie SANS arrondi (`fmtExact`). Carte « Manuel » reformulée.
- **O20** : `PATCH /site {timezone}` (`config.edit`) : YAML + base + recréation de `measurement_daily` + rebase des dates de validité des tarifs / sources saisis dans l'app + `refresh_all` (relevés et estimations) + audit `config.timezone_change`, une transaction ; 409 `simulation_running` si la simulation écrit dans le projet ; `loader.apply_config` applique le même changement (load-config). Interface : champ + fenêtre d'avertissement ; `lib/time.ts` / `TimeBar` (minutes perdues avec demi-heures), `factory/when.ts`, repli UTC dans `App.tsx` corrigés. Revue serveur : voir tableau du compte rendu de l'agent (tout OK ou corrigé).
- **Signalé, NON traité** : `live.py` fige le fuseau au démarrage (changement refusé pendant la simulation) ; historique simulé déjà généré garde ses anciens jours ; `sources._distribute` et `v_flow_cost` / `routes_graph` prennent l'heure locale du DÉBUT de mesure (approximation sur fuseaux à 30/45 min, mesures alignées sur l'heure UTC) ; alertes déjà ouvertes non réévaluées ; la purge ne connaît pas `flow_source_day` (rien n'y écrit `simulated`) ; **TimescaleDB non vérifié** : recréation de l'agrégat continu et `refresh_continuous_aggregate` après transaction.
- Vérifié : backend 1067 verts, frontend 887, tsc et build verts ; navigateur : changement de fuseau Bruxelles → Kolkata → Bruxelles, création d'une source « quantité par jour », saisie d'un jour. Docs : `projet.fr.md`, `sources.fr.md`, CLAUDE.md, README.

## 15. Vague 4 : cadrage — O6 (entrée des données réelles : L0 + L1)

Règle « on n'invente rien » : une heure sans donnée complète = AUCUNE ligne (jamais 0, jamais interpolée sans le dire) ; toute valeur reçue est marquée réelle (`origin` ingestion) ; rien d'affiché ni de documenté qui ne soit réel. Décisions : D1 (app horaire, relevés bruts à la cadence du capteur), D2 (index cumulatif par défaut, `rate` en option ; PAS de `pulses`, `quantity`, `level` ici), D4 (le collecteur Home Assistant viendra en O9 et poussera des index horaires par cette même API). Jeton : un par collecteur / usage, au niveau de l'USINE, affiché UNE fois à la création, stocké haché, révocable ; jamais dans les journaux, le dépôt ni l'audit.

### 15.1 Backend (agent `o6-back`)
1. **Modèle** (migrations `024_sensor_reading.sql` par projet + `025_ingest_token.sql` GLOBALE, dans `GLOBAL_MIGRATIONS` et le bloc `[[GLOBAL:BEGIN]]..[[GLOBAL:END]]` ; `db/schema.sql` identique, test existant) :
   - `sensor` : colonnes `nature` ('index' défaut | 'rate'), `factor` (> 0, défaut 1), `rollover` (valeur de rebouclage d'un compteur d'index, NULL = aucun), `max_gap_minutes` (entier >= 1, défaut 15) ; mêmes champs acceptés par la config YAML (`sensor:` d'un flux / d'une source), la validation (`config.py`), `loader.py`, `config_edit.py` et les routes de sources (création / modification d'une source `kind: sensor`). Les capteurs de niveau des stocks ne sont PAS concernés (non ingérés dans ce lot : le dire).
   - `sensor_reading (sensor_id, ts, value, received_at, source_ip?, PK (sensor_id, ts))` : NON : pas d'IP ; colonnes `sensor_id`, `ts` (UTC, précision minute ou seconde au choix, à documenter), `value` (finie), `received_at` ; hypertable en prod comme `measurement` (motif existant).
   - `ingest_token` (GLOBAL, schéma public) : `token_id`, `project` (code), `name`, `prefix` (6-8 premiers caractères, pour reconnaître), `token_hash` (sha256 d'un secret aléatoire de 32 octets : haut entropie, pas de sel nécessaire), `created_by`, `created_at`, `last_used_at`, `revoked_at`. Format du jeton : `fmi_` + base64url.
2. **Agrégation horaire** (nouveau module `backend/flowmon/ingest.py`) : pour chaque capteur et chaque heure COMPLÈTE (UTC, alignée sur l'heure) :
   - `index` : valeur de l'heure = (index à la borne de fin − index à la borne de début) × `factor`, où l'index d'une borne = la dernière lecture dans `(borne − max_gap, borne]`. Pas de lecture assez proche d'une des deux bornes : pas de ligne. Baisse de l'index : si `rollover` est défini et que `ancien − nouveau` ≈ proche de `rollover` (nouveau + rollover − ancien >= 0 et < rollover), on boucle ; sinon (remise à zéro) : pas de valeur pour l'heure (jamais négative).
   - `rate` (grandeur par heure dans l'unité de la ressource) : moyenne pondérée dans le temps (valeur maintenue jusqu'à la lecture suivante) × `factor`, seulement si aucune plage de l'heure n'est sans lecture sur plus de `max_gap` ; sinon pas de ligne.
   - Écriture : `flow_source_value` de la source capteur (qualité 0 = mesuré, origine à choisir parmi celles existantes ou nouvelle origine documentée `ingest`), seulement pour les heures dont les lectures ont changé ; heures futures ou en cours jamais écrites ; puis `sources.refresh_all` sur la fenêtre touchée et les flux concernés (résolveur, bascules, dérives déjà existants). Un nouveau lot qui complète une heure la recalcule ; une correction (même `ts`, autre valeur) recalcule. Test avec heures à 23 / 25 h locales (agrégation en UTC, aucune dépendance au fuseau).
3. **API** (`api/routes_ingest.py`) :
   - `POST /ingest/readings` : authentifié par `Authorization: Bearer <jeton>` (PAS par cookie de session), le jeton désigne l'usine (comme les autres routes choisissent le projet : réutiliser le mécanisme existant). Corps `{readings: [{sensor: code, ts: ISO 8601 avec fuseau, value: number}]}`, 5 000 lectures au plus par appel. Réponse : `{accepted, duplicates, updated, rejected: [{index, sensor, reason}]}` (raisons : `unknown_sensor`, `not_a_flow_sensor`, `bad_ts`, `future_ts` (> maintenant + 5 min), `too_old` (> 400 jours), `bad_value` (non finie ; négative pour un index), `batch_too_large`). Idempotent : même (capteur, ts, valeur) = `duplicates` sans écriture ; même ts, autre valeur = `updated`. Un lot partiellement invalide est accepté pour ses lignes valides. Limitation de débit par jeton (mémoire, ex. 60 appels / minute ; 429 avec `Retry-After`). Jeton inconnu / révoqué : 401 sans détail ; met à jour `last_used_at`.
   - `GET /sensors` (`data.read`) : par capteur : code, flux, nature, unité de la ressource, `factor`, dernière lecture reçue (ts, valeur, reçue à), nombre de lectures, dernière heure agrégée, état (`never` jamais reçu | `ok` | `silent` quand la dernière lecture dépasse `stale_after_hours` de sa source).
   - Jetons : `GET/POST /ingest/tokens`, `DELETE /ingest/tokens/{id}` (révocation) réservés à `config.edit` ; le secret n'est renvoyé que par le POST, une seule fois. Audit : `config.ingest_token_create` / `config.ingest_token_revoke` (nom et préfixe, jamais le secret). CLI : `flowmon ingest-token create|list|revoke [--project CODE]`.
   - Pas d'écriture dans `measurement` directement ; la lecture des graphiques reste inchangée.
4. **Tests** (`test_ingest.py`, `test_ingest_api.py`) : index (heures pleines, trou, borne manquante, rebouclage, remise à zéro, `factor`), rate (couverture, trou), idempotence, correction, fenêtre future, jeton révoqué / inconnu / d'une autre usine, lot partiel, limitation de débit, heures 23 / 25 h, `GET /sensors` états, audit sans secret, séparation des usines (jeton A ne peut pas écrire en B), repli quand deux sources se disputent un flux. Rien d'inventé : aucun test ne doit s'appuyer sur des valeurs du simulateur.
5. Fichiers autorisés : `ingest.py`, `api/routes_ingest.py` + son branchement dans `api/app.py`, `api/auth_deps.py` (authentification par jeton, SANS toucher à l'authentification par cookie), `config.py`, `loader.py`, `config_edit.py`, `api/routes_sources.py` (champs capteur), `cli.py` (sous-commande), `audit.py`, `projects.py` (si le schéma d'un nouveau projet doit contenir la table), migrations 024 / 025 + `schema.sql`, tests dédiés ; `sources.py` en lecture seule SAUF l'appel public de rafraîchissement. Base de test : `flowmon_int2_a_test`. Pas de documentation.

### 15.2 Frontend (agent `o6-front`)
Contrat API : une source `kind: sensor` accepte et renvoie `sensor: {model, nature: 'index' | 'rate', factor, rollover, max_gap_minutes}` (mêmes noms dans le YAML). Dans `frontend/src/features/sources` (formulaire capteur) : choix « Ce que le capteur envoie » (Un index cumulé de compteur, par défaut | Un débit ou une puissance instantanés), facteur (nombre > 0, « 1 » par défaut), valeur de rebouclage (facultative, seulement pour l'index), écart maximal entre deux lectures en minutes (15 par défaut, avec l'explication : au-delà, l'heure reste sans valeur) ; affichage de ces réglages sur la carte de la source ; validation côté client identique au serveur. Ne PAS écrire de panneau « jetons » ni de page d'état (c'est O8). Corriger `sources.kind.sensor.text` pour ne plus promettre de réception automatique : « Un appareil de mesure qui envoie ses lectures à flowmon. » Fichiers : `frontend/src/features/sources/*`, `frontend/src/api/sources*`, clés i18n en / fr / it `sources.sensor.*` + la clé citée, tests. Attendre que l'API existe pour le test navigateur : écrire contre le contrat, vérifier par `tsc` / `vitest` / `build`.

### 15.3 Intégration (chef de projet)
Suites complètes, parcours navigateur (créer une source capteur nature rate, vérifier la carte), vrai essai bout en bout par `curl` sur une base d'essai (création de jeton par la CLI, envoi d'un lot, heures agrégées, source marquée, valeur visible dans les graphiques, jeton révoqué refusé), documentation (nouvelle section « Brancher un capteur » dans `sources.fr.md`, `technique.fr.md`, DEPLOY, CLAUDE.md), relecture de sécurité du chemin d'entrée (jeton haché, comparaison à temps constant, aucune fuite dans les journaux), `sync33`.

Précision 15.1 : `flow_source_value.origin` accepte déjà `'sensor'` : l'utiliser (pas de nouvelle origine). `sensor.protocol` reste obligatoire dans le schéma (`'other'` pour un capteur créé dans l'application) ; ne rien changer à ce champ. Un capteur au `protocol = 'simulated'` ne doit PAS être ingérable (raison `not_ingestable`) : l'ingestion ne vise que les capteurs réels.

## 16. Vague 4 : réalisée (04/12/2026) — O6

- **Fait** : `sensor` (+ `nature` index|rate, `factor`, `rollover`, `max_gap_minutes`), `sensor_reading` (migration 024), `ingest_token` (GLOBAL, migration 025, `fmi_` + 43 car., SHA-256, comparaison à temps constant, réponse unique 401 `invalid_token`), `ingest.py` (agrégation horaire UTC, heure incomplète = aucune ligne, rebouclage, écrit `flow_source_value` origin `sensor` puis `refresh_all`), `POST /ingest/readings` (Bearer, 5 000 lectures, 60 appels/min/jeton, rapport accepté / doublons / corrigé / refusé avec raisons), `GET /sensors` (états never | ok | silent ; l'ancienne route de `routes_admin` retirée), `GET|POST /ingest/tokens`, `DELETE /ingest/tokens/{id}`, CLI `flowmon ingest-token create|list|revoke`, audit `config.ingest_token_create|revoke`. Formulaire capteur (nature, facteur, rebouclage, écart maximal) et texte `sources.kind.sensor.text` honnête. Docs : `sources.fr.md` (« Brancher un capteur »), `technique.fr.md`, DEPLOY, CLAUDE.md.
- **Vérifié** : backend 1119, frontend 895, tsc et build ; essai bout en bout par curl (agent : jeton, lot, heures agrégées, 401 faux et révoqué, 429) ; navigateur : création d'une source capteur « débit » (carte avec nature, facteur, écart).
- **Limites connues, NON traitées** : capteurs de niveau non ingérés ; pas d'écran jetons ni d'état des capteurs (O8) ; un capteur muet ne fait basculer sur la source suivante qu'au prochain recalcul (rien de périodique hors simulateur : O22) ; limiteur de débit propre à chaque processus ; pas de garde de taille du corps avant analyse (à régler par nginx `client_max_body_size`) ; `reading_count` = `count(*)` exact (lent sur de grosses tables) ; TimescaleDB (hypertable `sensor_reading`) NON vérifié.

## 17. Vague 5 : cadrage — O24 (niveau des stocks reçu) et O22 (évaluation sans simulateur) — 04/12/2026

Contexte : premier vrai capteur prévu la semaine prochaine = niveau de la citerne de mazout (via Home Assistant sur Raspberry Pi, puis script d'envoi). Géométrie de la citerne et unité du capteur (cm, %, L) INCONNUES : ne rien inventer, rester linéaire (facteur) ; une conversion hauteur → volume viendra quand le client aura donné la forme et les dimensions.

### 17.1 O24 (agent `o24`) — recevoir les lectures d'un capteur de niveau
- Un capteur de niveau = ligne `sensor` rattachée à un stock (`entity_code` + `resource_code`, déjà déclarée par `level_sensor:` du YAML). Il devient ingérable par `POST /ingest/readings` (aujourd'hui refusé `not_a_flow_sensor`), sauf `protocol = 'simulated'` (refus `not_ingestable`, inchangé).
- Réglages applicables : `factor` (> 0, défaut 1 : convertit l'unité du capteur dans l'unité de la ressource), `max_gap_minutes` (défaut 15) ; `nature` et `rollover` ne s'appliquent PAS à un niveau (refuser ou ignorer explicitement ; à documenter). Accepter ces champs dans `level_sensor:` du YAML (validation `config.py`, `loader.py`).
- Lectures brutes dans `sensor_reading` (même table). Valeur horaire : `storage_reading.level` de l'heure `ts` = niveau À LA FIN de l'heure (convention existante, voir schema.sql §6) = dernière lecture dans `(fin − max_gap, fin]` × `factor` ; aucune lecture assez proche : PAS de ligne. Niveau négatif refusé (`bad_value`). Seules les heures terminées. `origin = 'sensor'`. Correction ou lecture tardive : l'heure est recalculée.
- Après écriture : mêmes suites que la simulation des citernes (`tank_sim.py`) mais pour des données réelles : `storage.detect_refills(conn, entity, resource, since=…)` puis `storage.rebuild_fill_tariffs` ; ne pas dupliquer la logique, réutiliser ces fonctions.
- `GET /sensors` liste aussi les capteurs de niveau (champ `kind: 'flow' | 'level'`, stock concerné).
- Si un réglage (`factor`, `max_gap_minutes`) change par rechargement du YAML : recalcul des niveaux depuis les lectures brutes (motif de O6).
- Tests : niveau en fin d'heure, trou (pas de ligne), facteur, correction, lecture tardive, montée de niveau → remplissage détecté, capteur `simulated` refusé, jeton d'une autre usine refusé, `GET /sensors`.
- Fichiers : `ingest.py`, `api/routes_ingest.py`, `config.py`, `loader.py`, migration `026_level_sensor.sql` par projet si des colonnes manquent (sinon aucune), `schema.sql`, tests dédiés. `storage.py` en lecture seule (appel de ses fonctions publiques). Base de test : `flowmon_int2_a_test`. Pas d'interface (la déclaration du capteur de niveau reste dans le YAML ; dire dans le compte rendu si une route d'édition existe déjà). Pas de documentation.

### 17.2 O22 (agent `o22`) — évaluation périodique sans simulateur
- Nouveau module `backend/flowmon/scheduler.py` : boucle de fond lancée par `flowmon serve` (thread démon ou tâche asyncio, suivre le motif de `live.py`). Toutes les heures (+ une première passe au démarrage), POUR CHAQUE PROJET : `sources.refresh_all` sur une fenêtre récente (par défaut 48 h, réglable) puis `alerts.evaluate(as_of=maintenant, since=début de fenêtre)`. Un capteur muet bascule ainsi sur la source suivante et les alertes s'ouvrent sans simulation.
- Un seul processus exécute la passe : verrou consultatif PostgreSQL dédié (clé distincte de celle de `live.py`). Si la simulation en continu tourne (elle évalue déjà), la passe ne fait rien pour le projet simulé. Une erreur sur un projet est journalisée et n'arrête ni la boucle ni les autres projets. Arrêt propre à la fermeture de l'API.
- Réglage : `FLOWMON_SCHEDULER` (on par défaut | off), `--no-scheduler` sur `serve` ; valeurs inconnues = erreur claire (motif `FLOWMON_SIMULATION`). CLI `flowmon evaluate [--project CODE] [--hours N]` pour une passe à la main (réutiliser `flowmon alerts evaluate` s'il existe : le compléter plutôt que dupliquer).
- Pas de notifications en double : `alerts.evaluate` gère déjà les doublons ; le vérifier par un test (deux passes = une seule alerte, une seule notification).
- Tests : passe unique avec deux « processus » (verrou), simulation active → rien, capteur muet → bascule puis alerte, erreur d'un projet n'arrête pas l'autre, réglage invalide refusé.
- Fichiers : `scheduler.py`, `api/app.py` (démarrage / arrêt seulement), `cli.py` (option et sous-commande), `docker-compose.prod.yml` + `env.prod.example` (variable `SCHEDULER`), tests dédiés. NE PAS toucher `ingest.py`, `routes_ingest.py`, `config.py`, `loader.py` (agent `o24`). Base de test : `flowmon_int2_b_test`. Pas de documentation.

### 17.3 Commun
Ne jamais commit/push ; règle « on n'invente rien » ; LF ; relire un fichier partagé juste avant un Edit ciblé ; pytest complet sur sa base, test « migration identique à schema.sql » compris. Compte rendu court : fichiers, décisions, non vérifié (TimescaleDB).

## 18. Vague 5 : réalisée (04/12/2026) — O24, O22, déploiement

- **O24** : capteurs de niveau ingérés (`not_ingestable` si simulé, `planned`, ou stock retiré ; `not_a_flow_sensor` supprimé) ; niveau de fin d'heure = dernière lecture de ]fin − max_gap, fin] × factor ; remplace une ligne `simulated` de la même heure, jamais `manual` ; `detect_refills` + `rebuild_fill_tariffs` ; `GET /sensors` champ `kind`. `nature`/`rollover` refusés dans `level_sensor:`. Limites : un plein déjà détecté n'est pas corrigé si le niveau change après coup ; état `silent` du niveau après 3 h fixes ; `tank_sim` encore configuré sur une citerne réelle peut écrire des heures simulées.
- **O22** : `scheduler.py` (passe au démarrage puis chaque heure +5 s ; fenêtre 48 h ne commençant jamais avant la première valeur du projet ; verrou dédié ; projet simulé sauté ; erreur d'un projet isolée) ; `flowmon evaluate` ; `SCHEDULER`/`SCHEDULER_HOURS` dans le compose. Corrections `alerts.py` : clore l'alerte « pas de données » avant d'en rouvrir une décalée (index unique) ; heures dans le délai de grâce ignorées pour un flux qui a une source de relais. Non vérifié : SMTP réel, plusieurs workers, passage d'heure en temps réel.
- **Déploiement bepos.be (04/12 soir)** : vagues 1 à 4 déployées, migrations 022 à 025 passées sous TimescaleDB, simulation éteinte, données simulées purgées par Victor. Incident : une version récente de FastAPI (télémétrie / OpenTelemetry) faisait échouer toutes les requêtes en 500 → versions figées dans `backend/constraints.txt` (Dockerfile `pip install -c`).
- Bandeau « aucune mesure » reformulé : il oriente vers les sources (capteur, estimation, relevé), plus vers la saisie heure par heure.
- Vérifié : backend 1144, frontend 895, build. O24 / O22 PAS encore déployés au moment d'écrire.
- **Usine sans mesure (04/12 soir, demande de Victor : « le temps doit toujours être visible »)** : `latest_complete_hour` renvoie la dernière heure terminée de l'horloge quand la base n'a AUCUNE mesure (avant : None, barre de temps remplacée par « Aucune mesure disponible ») ; `TimeBar` permet alors de remonter jusqu'à 366 jours. Corrigés au passage : « Aujourd'hui 0,00 € » inventé dans le bandeau des coûts (0 € seulement si l'usine a des mesures ce jour-là, sinon « — ») et message « production à l'arrêt ? » affiché alors qu'aucun flux n'a de valeur. Reste ouvert : libellé « Valeur de démo (non mesurée) » des flux de pertes même sans simulation ; quand les données s'arrêtent (capteur muet), « l'instant présent » reste sur la dernière heure mesurée (choix à faire : horloge ou dernières données).
