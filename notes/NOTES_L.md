# NOTES_L — Démo cohérente, stocks sans capteur, et feuille de route « données réelles » (19/11/2026)

Décisions de Victor (19/11) : (1) démo cohérente : « chaque flux mesuré a un capteur simulé déclaré, plus de valeur sans source » ; (2) stocks : capteur de niveau (simulé dans la démo), livraison saisie à la main ou niveau déduit sans capteur ; (3) entrée des données réelles : OK, planning détaillé (§C) ; (4) simulation d'un nouveau projet : à étudier (§E) ; (5) maximum d'un flux : information seulement pour l'instant, alertes plus tard (optionnel).

## A. Démo cohérente (agent demo-l)

Règle : dans la démo, TOUT flux à `measurement_mode: measured` a au moins une source `kind: sensor, protocol: simulated` (comme les 8 flux déjà dotés de sources). Aucune mesure n'est écrite sans source. Les flux `computed` (pertes, livraisons déduites) n'ont pas de source (valeur déduite d'un bilan).
- Le simulateur écrit la série de chaque capteur simulé = vérité × (1 + biais + bruit) (mécanisme existant du bloc `sensors:` de `usine_demo.simulation.yaml`) ; les flux qui n'avaient pas de source reçoivent un capteur par défaut (biais / bruit faibles, pas de panne sauf scénarios existants). Les UC de NOTES_K restent vrais (mêmes valeurs observées, à vérifier) ; un flux ne doit pas être écrit en double.
- Les mesures `origin 'simulated'` du simulateur direct disparaissent pour les flux mesurés. Une base existante est reconstruite (`flowmon simulate`), pas migrée.
- Badge « Simulé » dans l'application (pas de nouveau champ de base : `measurement.origin = 'simulated'` suffit) : visible sur la liste des flux (colonne Origine de la valeur : « Simulé » quand la référence vient d'un capteur `simulated`), dans la section Sources (déjà « Simulé » sur le matériel), et une mention discrète sur l'écran (bandeau ou pastille près de la date des données : « Données simulées ») quand les dernières mesures sont simulées. Textes en 3 langues.
- La liste des flux : l'origine « Aucune source » ne subsiste que pour un flux réellement sans source.
- Doc : mettre à jour `wiki_pages/flux.fr.md`, `sources.fr.md`, `technique.fr.md`, `demo.fr.md` si nécessaire ; NOTES_K.md (catalogue) à jour.

### A.1 Réalisé (demo-l, 19/11/2026)

* **Config** : `usine_demo.yaml` : 18 flux mesurés reçoivent une source `kind: sensor, protocol: simulated, status: simulated` (nom en/fr/it, `model: "... (exemple, simulé)"`), en style bloc ; `citerne_mazout>chaudiere:mazout` perd son ancien champ `sensor:` (remplacé par la source `debitmetre_mazout`).
  `usine_demo.simulation.yaml` : 18 entrées ajoutées au bloc `sensors:` (biais de l'ordre de ±1,5 % au plus, bruit de quelques dixièmes de pour cent à 2 %, aucune panne ni dérive nouvelle). Résultat : 26 flux avec sources (8 d'avant + 18), 9 flux sans source, tous `computed` (7 pertes / bilans + 2 livraisons dérivées des pleins).
* **Simulateur** : `split_series` ne met en direct (dans `measurement`) que les flux `computed` ; `purge_direct_measurements` ne purge que ceux-là ; nouvelle fonction `unsourced_measured_flows` ; `flowmon simulate` écrit « N mesures (7 flux calculés x H heures) » et signale par « Flux mesurés SANS source » un flux mesuré resté sans source (aucune valeur écrite, jamais 0).
  Les coupures `data_gaps: all` touchent maintenant tous les capteurs (bascules / trous), sauf les flux qui vident un stock suivi par capteur de niveau (inchangé).
* **API** : `GET /flows/overview` : champ `simulated` (la dernière valeur de référence vient d'un capteur au protocole simulé) ; `GET /site` : `measurements.simulated` (au moins une mesure `origin = 'simulated'`). Pas de nouveau champ en base.
* **Application** : badge **Simulé** à côté de la pastille d'origine dans la liste des flux (aussi dans la fiche), pastille **Données simulées** près de « Données jusqu'à… » dans la barre du haut ; textes en/fr/it (`flows.origin.simulated(.hint)`, `app.simulated(Hint)`) ; « Aucune source » ne s'affiche que pour un flux réellement sans source.
* **Docs** : `flux`, `sources`, `technique`, `demo` (fr) ; `NOTES_K.md` relu en base (`flowmon_l_demo`, port 8131) : dates, événements, statuts, nombre de flux par heure (UC-27) inchangés ; chiffres recalés de quelques pour cent pour les flux qui ont maintenant un biais / bruit (UC-01 à 08, 14 à 17, 22, 26, 29, 30) ; les « depuis le » des dérives ouvertes dépendent de l'heure de construction.
* **Tests** : `test_simulator` (3 nouveaux : tout flux mesuré sourcé, aucun capteur oublié, directs = flux calculés), `test_live_db`, `test_sources_demo`, `test_config`, `test_config_edit`, `test_api_flows` (+ champ `simulated`), `render.test.ts` (badge). Suites complètes vertes à la fin : pytest 647, vitest 539, `tsc`, `npm run build`.

**Écarts / points ouverts**
1. Quatre flux des scénarios n'ont PAS de capteur simulé : `compresseur>formeuse:air`, `eau_ville>adoucisseur:eau_brute`, `osmoseur>chaudiere:eau_osmosee`, `radiateur>formeuse:eau_douce`. Ils ont déjà des sources (estimation, relevé manuel, capteur `faulty`), nécessaires aux UC-24, 25 et 26 (couverture, bascule, capteur en défaut) : un capteur simulé les ferait disparaître. Ils respectent la règle (jamais de valeur sans source) mais s'affichent « Estimée » / « Relevé manuel », sans badge Simulé.
2. Les capteurs en sortie des stocks livrés (`debitmetre_mazout`, `cpt_billes_brutes_sortie`, `cpt_sel_adoucisseur`) ont un biais 0 : `tank_sim` déduit le niveau de leur mesure (le biais du débitmètre se règle par `tanks.<stock>.meter_bias`). Les deux compteurs du silo pré-expansé ont le MÊME biais (0,4 %) pour que son niveau calculé ne dérive pas.
3. Aucun capteur par défaut dans le code : un flux mesuré ajouté plus tard sans capteur simulé n'a pas de valeur (signalé par la commande `simulate`). C'est volontaire (« pas de valeur sans source »).
4. Les noms italiens des 18 capteurs sont à relire par un locuteur.
5. Une base existante doit être reconstruite (`load-config` + `simulate --days 60`) : les anciennes mesures directes des flux mesurés ne sont purgées que par ce rejeu.
6. Bruit des environnements : PostgreSQL de test relancé à la main après redémarrage du bac à sable (sockets périmés) ; serveur de relecture `flowmon_l_demo` sur le port 8131 (code à jour) ; ne pas toucher `flowmon_int2_dev` / ports 8120 et 5220.

## B. Stocks : capteur de niveau déclaré, livraison manuelle, niveau déduit (agent stock-l)

Trois cas par stock livré (entité `storage` dont l'entrée est `computed` depuis une zone `boundary: in`) :
1. **Capteur de niveau** : déclaré comme un vrai matériel (`sensor` rattaché à l'entité, protocole `simulated` dans la démo, `status`, modèle), au lieu de relevés « posés » par le simulateur ; les `storage_reading` viennent de ce capteur. Détection des pleins inchangée (hausse de niveau).
2. **Sans capteur : livraisons saisies** (`storage_delivery` : stock, ressource, instant, quantité, prix par unité facultatif, origine `manual`, auteur). Bouton « Saisir une livraison » (écran Coûts, bloc Remplissages, et panneau du stock) réservé à `finance.edit` ; une livraison avec prix est « chiffrée » tout de suite (mêmes tarifs dérivés `plein_<id>` / `achat_<id>` que les pleins détectés), sans prix elle est « à chiffrer ». Une livraison saisie fixe aussi l'entrée `computed` du stock (la quantité livrée à l'heure donnée).
3. **Niveau déduit** quand il n'y a pas de capteur : niveau = dernier niveau connu (relevé de jauge) + livraisons − sorties mesurées ; affiché « ≈ » (valeur estimée). **Relevé de jauge** (`storage_gauge` : stock, instant, niveau, auteur) saisi à la main, recale le niveau déduit ; l'écart déduit / jauge alimente le recoupement (mêmes seuils que niveau / débitmètre : ok ≤ 3 %, à surveiller ≤ 8 %).
- Pas de capteur ET pas de jauge : pas de niveau (jamais 0), seulement les livraisons.
- Un stock avec capteur peut aussi recevoir une livraison manuelle (livraison non détectée, correction) ; éviter le double comptage avec un plein détecté à la même heure (rapprocher ou refuser avec message clair).
- API : `POST/GET/DELETE /storage/{code}/deliveries`, `POST/GET/DELETE /storage/{code}/gauges`, niveau déduit dans les routes de niveau existantes avec un indicateur `estimated`.
- Démo : `citerne_mazout` et `silo_pse_brut` gardent un capteur de niveau simulé (déclaré) ; ajouter UN petit stock livré SANS capteur (ex. « Sel de régénération » : fournisseur -> stock -> adoucisseur, ressource `sel` en kg, prix fictif) avec livraisons saisies et jauge mensuelle simulées comme le fait déjà le simulateur pour les relevés manuels (un « opérateur » qui saisit), niveau déduit visible en ≈.
- Doc : `stocks.fr.md` (nouveaux cas), `demo.fr.md`, NOTES_K.md.

Propriété des fichiers : demo-l = simulateur (flux mesurés / capteurs), `usine_demo*.yaml` côté flux et capteurs de flux, frontend liste des flux + badge ; stock-l = `storage.py`, `tank_sim.py`, routes et schéma des stocks, frontend `features/refills/*` + panneau stock, entités et flux du nouveau stock dans `usine_demo.yaml` (ajoutés avec leurs capteurs simulés). Fichiers communs (i18n via `scratch/i18n_add.py`, `styles.css` avec `flock /tmp/css.lock`, `usine_demo*.yaml` : éditer par remplacements ciblés, jamais réécrire le fichier entier).

### B.1 Réalisé (stock-l, 19/11/2026)

* **Base** : migration idempotente `016_storage_deliveries.sql` (+ section 9 de `schema.sql`) : `sensor.flow_id` devient facultatif, `sensor.entity_code` / `resource_code` (contrainte : un capteur vise un flux OU un stock), tables `storage_delivery` et `storage_gauge` (instant unique par stock, quantité > 0, prix > 0 ou absent, niveau >= 0, origine `manual` / `simulated`).
* **Configuration** : `level_sensor: { code, protocol, status, model, connection, resource }` sur un équipement (validé : stock uniquement, code unique parmi capteurs et sources) ; le chargeur le range dans `sensor` ; retiré du fichier = `status: removed` = le stock repasse en niveau déduit.
* **Backend** (`storage.py`) : `level_mode` (`sensor` / `deduced` / None), niveau déduit heure par heure (`_walk`), `add/price/delete_delivery`, `add/delete_gauge`, `gauge_consistency`, tarifs `plein_d<id>` / `achat_d<id>` (le niveau avant livraison vient du niveau déduit ; inconnu = le prix de la livraison). Routes (`routes_storage.py`) : `GET /storage/stocks`, `GET/POST /storage/{code}/deliveries`, `POST .../deliveries/{id}/price`, `DELETE .../deliveries/{id}`, `GET/POST/DELETE .../gauges`, `GET .../state` ; `/storage/{code}/level`, `/graph` (champs `estimated`, `source`, `since`) et `/storage/{code}/consistency` (mode `gauge`) étendus ; `/sensors` et le détail d'un équipement listent les capteurs de niveau. Droits : saisie `finance.edit`, listes `finance.read`, état / niveau / stocks `data.read`.
* **Simulation** : `tank_sim` mode « opérateur » (`operator: true` dans `tanks:`) : livraisons (palette, prix fictif d'historique pour les anciennes) et relevé de jauge mensuel déduits de la sortie mesurée, fonction pure rejouable (lot = heure par heure aux prix d'historique près) ; `simulator.py` : flux `stock_sel>adoucisseur:sel` (`utilities.softener.salt_kg_per_m3`) ; `cli.py` : phrase adaptée.
* **Démo** : capteurs de niveau simulés DÉCLARÉS sur `citerne_mazout` et `silo_pse_brut` ; nouveau stock « Stock de sel » (`fournisseur_sel -> stock_sel -> adoucisseur`, ressource `sel` kg, tarif fictif 0,30 €/kg, capteur de sortie `cpt_sel_adoucisseur` simulé) : 13 ressources, 24 équipements, 37 flux. Cas d'usage UC-31 à UC-34 dans `NOTES_K.md` ; UC-14 à UC-18 relus et inchangés.
* **Application** : « Saisir une livraison » (Coûts / Remplissages et panneau du stock), « Saisir un relevé de jauge » (panneau des stocks sans capteur), niveau « ≈ » (nœud, panneau), états vides explicites (aucun relevé de jauge, déduction interrompue, capteur muet, aucun remplissage), liste des derniers relevés avec suppression, livraisons saisies dans la liste des remplissages (étiquette, suppression à deux clics) et dans la fenêtre orange, recoupement de la jauge. Textes en/fr/it.
* **Docs** : `stocks.fr.md` (trois cas + schéma `stocks-trois-cas.png`), `demo.fr.md`, `NOTES_K.md`, `CLAUDE.md`.
* **Tests** : nouveau `test_stock_deliveries.py` (config, migration rejouable, niveau déduit, interruption, recoupement, tarifs pondérés, codes d'erreur, opérateur déterministe) + 10 tests d'API (permissions, états vides, double comptage) ; comptes de la démo mis à jour dans les tests existants. Suites vertes : pytest 678, vitest 544, `tsc`, `npm run build`.

**Écarts / points ouverts**
1. Un relevé de jauge ou une livraison saisi APRÈS la dernière heure mesurée ne change le niveau affiché qu'à l'arrivée des mesures suivantes (la déduction s'appuie sur les sorties mesurées) : il apparaît dans les listes tout de suite.
2. Le prix d'historique d'une livraison simulée est posé au moment où elle est écrite (comme pour les pleins détectés) : « lot de 40 jours » et « jour par jour » donnent les mêmes livraisons et relevés, mais les livraisons récentes écrites jour par jour restent à chiffrer.
3. Le recoupement par jauge regarde les 3 derniers mois (92 jours) côté application ; l'API accepte n'importe quelle période. Un seul relevé dans la fenêtre = pas de recoupement affiché.
4. `GET /storage/{code}/gauges` est en `finance.read` (comme les livraisons), alors que `state` / `level` / `consistency` sont en `data.read` : un ouvrier voit le niveau déduit mais pas la liste des relevés.
5. Un stock avec capteur accepte une livraison saisie (livraison non vue) mais pas de relevé de jauge (`has_level_sensor`) ; une livraison à l'heure d'un plein détecté est refusée (`refill_exists`).
6. Les équipements repris dans un nouveau projet « sans flux » gardent leur `level_sensor` : validation tolérante quand le fichier n'a aucun flux, le chargeur l'ignore tant que le stock n'existe pas.
7. Les noms italiens (stock, sel) et les textes it/fr/en des nouveaux écrans sont à relire par un locuteur ; l'image `stocks-trois-cas.png` est en français seulement.
8. `live.py` : le journal parle toujours de « plein(s) » pour le stock de sel (livraisons de l'opérateur) ; sans conséquence fonctionnelle.
9. Bases existantes : appliquer la migration (démarrage du serveur / `apply_migrations`), puis `flowmon load-config` et `flowmon simulate --days 60` pour obtenir le stock de sel et les capteurs de niveau.

## C. Entrée des données réelles : planning détaillé

Principe : l'usine est sur un réseau local, le serveur d'hébergement ne peut pas l'atteindre -> les données arrivent par POUSSÉE (HTTP) depuis un « collecteur » local ou un import de fichier. Un seul chemin d'entrée pour tout (collecteur, import CSV, et plus tard le simulateur lui-même, qui devient un client de la même API : la démo teste alors le vrai chemin).

| Lot | Contenu | Taille |
|---|---|---|
| L0 | Modèle : table `sensor_reading` brute (capteur, instant, valeur, qualité, reçu à), clé `(sensor_id, ts)`, hypertable ; paramètres du capteur : nature de la valeur (`index` cumulatif, `rate` puissance / débit instantané, `pulses`, `quantity`, `level`), unité, facteur / décalage, valeur de rebouclage du compteur. Agrégation HORAIRE vers `flow_source_value` (index : différence entre bornes d'heure ; rate : intégrale ; pulses : somme × poids ; heure incomplète, retard, rebouclage, trou -> pas de valeur, jamais 0) puis `refresh_all` (le résolveur, les bascules et dérives existent déjà) | M |
| L1 | API `POST /ingest/readings` (lot de lectures, idempotent, rapport accepté / refusé avec raisons), jetons d'API par collecteur (hachés, révocables, limités à des capteurs / une zone, droit `ingest.write` à créer), validations (instant futur, trop ancien, unité), limitation de débit ; `GET /sensors` avec dernière valeur reçue et état | M |
| L2 | Interface : dans la fiche d'un flux (étape Valeur), panneau « Connexion » du capteur : jeton (affiché une fois), adresse d'envoi, exemple de requête, bouton « Tester » (dernière valeur reçue), nature de la valeur / unité / facteur | M |
| L3 | Import CSV / Excel : assistant (fichier -> colonnes date et valeur -> format de date, séparateur décimal, fuseau -> capteur cible -> aperçu et validation -> import) ; sert au rattrapage d'historique et aux relevés de compteurs / factures ; réutilise le chemin L1 | M |
| L4 | Collecteur local `flowmon-collector` (paquet / image Docker séparée, dans le réseau de l'usine) : configuration YAML appareil -> capteur ; pilotes Modbus TCP, MQTT (abonnement topic -> capteur), HTTP en interrogation ; M-Bus / OPC UA via passerelle plus tard ; tampon local (SQLite) quand le serveur est injoignable, reprise sans doublon, battement de cœur ; pilote « simulé » pour les tests | L |
| L5 | Exploitation : surveillance (capteur muet = bascule déjà gérée, collecteur muet = alerte), rétention / compression Timescale, sauvegardes, documentation (page « Brancher un capteur »), revue de sécurité | S |
| L6 | Pilote sur site : 3 compteurs réels, comparaison avec des relevés manuels (la dérive sert de contrôle), ajustements | pilote |

Ordre : L0 -> L1 -> L3 (import = premier usage réel sans matériel) -> L2 -> L4 -> L5 -> L6. L0-L1 sont le socle ; L3 peut être livré dès L1.
À décider avant L0 : cadence brute attendue (1 min / 15 min / horaire ?), nature réelle des compteurs (index cumulatif le plus fréquent), fuseau et changement d'heure (stockage UTC, agrégation en heure locale du site).

## D. Prix du marché réels : bibliothèque de connecteurs

- Cadre `price_source` (type, paramètres, planification, dernière réussite / erreur) qui alimente une `price_series` (`price_hourly`). Conversion d'unité (€/MWh -> €/kWh), fuseau, moyenne des quarts d'heure en heure (marché au pas de 15 min depuis le 1er oct. 2025), reprises sur erreur, historique rattrapé.
- Connecteurs fournis : **Energy-Charts** (Fraunhofer ISE, API publique `api.energy-charts.info`, aucune clé, zone `BE`, licence CC BY 4.0 : attribution obligatoire, limitation de débit) ; **ENTSO-E Transparency** (gratuit, jeton à demander par e-mail à transparency@entsoe.eu, XML, document A44 day-ahead, domaine Belgique) ; **manuel** (saisie / import CSV, déjà présent).
- **Connecteur « par lien »** (faisable) : l'utilisateur donne une URL qui renvoie du CSV ou du JSON, indique la colonne / le chemin de la date (+ format, fuseau) et de la valeur (+ unité, facteur), la fréquence d'actualisation ; bouton « Tester » avec aperçu des premières lignes. Garde-fous : HTTPS seulement, adresses privées / locales interdites (SSRF), taille et durée limitées, pas de secret en base (un éventuel jeton d'accès est référencé par un NOM de variable d'environnement, jamais stocké), réservé aux responsables.
- Autres ressources : gaz (TTF) et mazout n'ont pas de source libre évidente -> à vérifier ; en attendant, tarifs fixes ou prix de livraison.

## E. Simulation d'un nouveau projet

Proposition (légère, rentable) : un **capteur simulé configurable depuis l'application**, qui réutilise les 4 méthodes d'estimation (débit fixe, ratio d'un autre flux, puissance nominale, profil horaire) + bruit + pannes facultatives, pour produire des mesures plausibles sur la structure propre à chaque projet (« Générer des données de démonstration » depuis la fiche d'un flux ou du projet). Pas de simulateur physique générique : la cohérence des bilans reste à la charge de l'utilisateur via les ratios. Une fois L1 livré, ce générateur pousse ses données par la même API d'entrée que les vrais capteurs.

## F. Alertes (optionnel, à planifier)

Aujourd'hui : événements de bascule et de dérive seulement. Pour de vraies alertes : table d'alertes unifiée (type, flux / équipement, gravité, ouverture / fermeture, acquittement par qui et quand) ; règles : maximum dépassé (le champ « max »), aucune donnée depuis N heures, consommation hors production, stock sous un seuil (champ à créer), cohérence niveau / débitmètre, prix négatif / manquant ; écran Alertes (liste, filtres, acquitter, commenter) + pastille dans la navigation ; notifications (e-mail, notification du téléphone, webhook Slack / Teams) selon rôle / zone, regroupement, heures calmes ; réglage des seuils dans l'interface.

## G. Valorisation

Donner un prix en euros aux quantités. Trois façons : tarif daté (électricité, eau), série de prix du marché, prix de livraison (mazout, billes). Les deux premières existent ; la troisième existe pour les stocks (pleins détectés) et, avec §B, pour les livraisons saisies à la main. `valuation: orders` (commandes saisies pour une ressource sans stock) reste réservé, sans besoin pour l'instant.

## §H. Bilan réel des flux « computed » (à faire, décidé 19/11)

Constat : un flux `computed` (pertes, livraisons) n'a aucun calcul dans l'application ; en démo, `simulator.py` écrit sa valeur avec des formules propres à la démo
(ex. pertes du prémousseur = 0,30 x énergie vapeur reçue + 0,5 x électricité ; chaudière = énergie du mazout - énergie de la vapeur ; compresseur = 0,9 x électricité).
Étiquette UI renommée « Valeur de démo (non mesurée) » (ex. « Calculée (bilan) »).

À faire : formule de bilan déclarée par flux (ex. `balance: { in: [...], out_useful: [...], factor }` : entrées - sorties utiles), évaluée par l'application heure par heure,
valeur marquée ≈ (estimée) ; les `conversions` (rendements nominaux) servent de référence pour repérer une perte anormale. À traiter avec l'ingestion (lots L1+), pour que les
pertes viennent de vraies mesures et non du simulateur. Une perte sans toutes ses entrées mesurées = valeur absente (jamais 0).
