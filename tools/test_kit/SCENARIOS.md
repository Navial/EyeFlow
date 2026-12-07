# Kit de test « données réelles »

But : vérifier que l'usine fonctionne avec de vraies lectures de capteurs, sans simulation. Le kit charge la même usine que la démo (`usine_demo`), mais 12 capteurs de flux et le capteur de niveau de la citerne deviennent réels (`tools/test_kit/usine_test.yaml`, liste en tête du fichier). Le script `envoyer_lectures.py` leur envoie 3 jours de lectures fabriquées, relatives à maintenant, par `POST /api/v1/ingest/readings`.

Le kit est fait pour **un envoi sur une base sans données simulées**. Faites les tests de données dans l'heure qui suit l'envoi : ensuite, faute de nouvelles lectures, les capteurs « se taisent » (voir test 29).

## 1. Préparation (PowerShell, à la racine du dépôt)

Terminal habituel : environnement Python activé, `DATABASE_URL` comme d'habitude, simulation éteinte (pas de `FLOWMON_SIMULATION=on`).

```powershell
docker compose up -d
flowmon purge-simulated --yes                              # retire les données simulées de la démo (sans effet sur une base vide)
flowmon load-config tools\test_kit\usine_test.yaml
flowmon create-user --email admin@test.local --role admin  # seulement si vous n'avez pas de compte admin
flowmon ingest-token create --name "kit de test"           # copier le jeton fmi_... affiché (une seule fois)
$env:FLOWMON_INGEST_TOKEN = "fmi_62ba5tlugeFfvpI45V_U9pdB7ARGztGT5UWNS_3bbm0"
```

Deuxième terminal (API, **avec le fichier de test** : les changements faits dans l'interface s'écrivent dans ce fichier, pas dans `config\usine_demo.yaml`) :

```powershell
flowmon serve --config tools\test_kit\usine_test.yaml
```

Troisième terminal : `cd frontend; npm run dev` (http://localhost:5173).

Envoi, puis passe d'évaluation immédiate (sinon il faut attendre l'heure pleine suivante) :

```powershell
python tools\test_kit\envoyer_lectures.py --email admin@test.local --password "..."
flowmon evaluate
```

Le script affiche une ligne par scénario (acceptées, doublons, corrigées, refusées), contrôle lui-même les réponses dont le résultat est connu (`[OK]`), puis les **repères** : l'heure locale de chaque événement (silence, trou, plein...). Les tests ci-dessous y renvoient (« repère S2 »). Sans `--email`, les saisies manuelles S13 et S14 sont sautées.

Écrans utilisés :
- **Données** : Administration > Données (`#/admin?section=data`), choisir le flux et la période : valeur de chaque heure, source, origine. « — » = pas de valeur (jamais 0).
- **Fiche du flux** : Flux (`#/flux`), clic sur le flux, étape **Valeur** (sources et leur état) ; en bas, **Alertes et historique** (bascules).
- **État des capteurs** : http://localhost:5173/api/v1/sensors (connecté) ; pas encore d'écran (O8).

## 2. Batterie de tests

### Données reçues (après l'envoi et `flowmon evaluate`)

| N° | Scénario | Où regarder | Résultat attendu |
|---|---|---|---|
| 1 | Envoi | Terminal du script | Toutes les lignes `[OK]`, code de sortie 0. Les lots S1 à S12 sont entièrement acceptés. |
| 2 | État des capteurs | `/api/v1/sensors` | `state` : `silent` pour `cpt_reseau`, `cpt_chaudiere_elec`, `cpt_vapeur_premousseur` ; `never` pour `cpt_osmoseur_elec` (et pour `cpt_circuit_aller`, `cpt_eau_osmosee` : anomalie 4) ; `ok` pour les autres capteurs réels, dont `niv_citerne_mazout` (`kind: level`, `factor` 100). Capteurs simulés : `ingestable: false`. |
| 3 | En-tête et liste des flux | En-tête ; Flux | Pas de pastille « Données simulées », aucune mention « Simulé » dans la colonne « Origine de la valeur ». |
| 4 | S1 index normal | Données, Tableau électrique général → Compresseur (`tableau_elec>compresseur:elec`) | Une valeur par heure sur 3 jours : environ 28 kWh aux heures d'ouverture, 7 kWh sinon ; source `cpt_compresseur_elec`, mesurée. 41,5 kWh à l'heure du repère S1. |
| 5 | S1 maximum dépassé | Alertes | « Maximum dépassé », Compresseur, **résolue** : une heure (repère S1), 41,5 kWh pour un maximum de 37. |
| 6 | S2 relais par le capteur de secours | Fiche du flux Soutirage sur le réseau (`reseau_elec>tableau_elec:elec`) ; Données ; Alertes | « Compteur réseau (principal) » **Silencieux**, « secours » **OK** ; bascule **en cours** depuis le repère S2. Dans Données, à partir du repère S2 : source `cpt_reseau_secours`, valeurs environ 1 % plus hautes (mesurées, pas « ≈ »). Alerte « Bascule de source » (info) en cours. |
| 7 | S3 relais par une estimation | Fiche du flux Tableau → Chaudière (électricité) ; Données ; Alertes | Compteur chaudière **Silencieux** ; à partir du repère S3 : source « Puissance nominale x marche », valeurs **≈** 4,5 kWh quand la chaudière brûle plus de 2 L/h, 3,0 kWh sinon. Alerte « Bascule de source » (info) en cours. |
| 8 | Délai avant relais (S2, S3, S14) | Données | La dernière heure terminée reste vide jusqu'à la passe horaire suivante (délai de grâce d'1 h), puis se remplit par le relais. Relancer `flowmon evaluate` après l'heure pleine. |
| 9 | S4 rebouclage | Données, Eau de pluie → Adoucisseur | Aucun trou à l'heure du repère S4 (le compteur passe de 99 9xx à 0 litre) : environ 0,30 m³ en ouverture, 0,02 sinon. |
| 10 | S5 remise à zéro | Données, Adoucisseur → Égout (régénération) | **Une seule** heure vide, celle du repère S5 ; les heures voisines normales (0,04 à 0,08 m³). Pas d'alerte. |
| 11 | S6 débit normal | Données, Citerne mazout → Chaudière | Environ 32 L/h en ouverture, 1,5 L/h sinon ; source `debitmetre_mazout`. |
| 12 | S7 trou de débit > écart maximal | Données, Chaudière → Formeuse (vapeur) | L'heure du repère S7 est vide (40 min sans lecture, écart maximal 10 min) ; ailleurs environ 260 kg/h aux heures de la formeuse, 0 sinon. Pas d'alerte (une heure). |
| 13 | S8 lecture corrigée | Données, Tableau → Prémousseur (électricité) ; Alertes | Les deux heures du repère S8 sont normales (environ 14,5 ou 0,8 kWh), pas environ 55 kWh, ni vide. Aucune alerte « Maximum dépassé » sur le prémousseur. |
| 14 | S9 lectures en retard | Données, Tableau → Formeuse (électricité) | Les deux heures du repère S9 ont une valeur (environ 22 kWh en production, 1,2 sinon) : le second lot les a complétées. |
| 15 | S10 niveau | Usine, clic sur Citerne mazout (panneau de détail, partie stock) | Niveau relevé par le capteur : baisse régulière jusqu'à 1 700 L (17 %), puis environ 8 700 L à l'heure du repère S10. Recoupement niveau / débitmètre : écart 0 %, état correct. |
| 16 | S10 plein détecté | Usine (fenêtre orange) ; Coûts > Remplissages | « Plein détecté : Citerne mazout », 7 000 L ajoutés à l'heure du repère S10, prix demandé. Saisir 0,92 €/L : le plein passe en « chiffré », Coûts, jour du plein : achat de mazout 6 440 €. |
| 17 | S10 stock bas | Alertes | « Stock bas », Citerne mazout, **résolue** à l'heure du plein (niveau minimum 17 %, seuil 20 %). |
| 18 | S11 jamais reçu | Flux ; fiche du flux Tableau → Osmoseur | « Pas de valeur » ; aucune heure dans Données ; aucune alerte. Voir aussi l'anomalie 5. |
| 19 | S12 muet sans relais | Alertes | « Données absentes », Chaudière → Prémousseur (vapeur), avertissement, **en cours** depuis le repère S12 (5 h). |
| 20 | S13 quantité par jour | Fiche du flux Formeuse → Expédition, étape Valeur, « Voir les jours » ; Données | Deux jours saisis (les jours entièrement dans la période et terminés ; un samedi = 1 300 kg, un dimanche = 0, sinon 2 700 kg). Valeurs **≈** réparties sur les heures de la formeuse (2 700 / 16 = 168,75 kg/h ; samedi 1 300 / 8 = 162,5 kg/h). Aujourd'hui : pas de valeur et **pas** d'alerte (délai de 24 h). |
| 21 | S14 relevés d'index | Fiche du flux Eau de ville → Adoucisseur (relevés) ; Données ; Alertes | Avec `--days 3` : 7 relevés (toutes les 12 h, le dernier 4 h avant l'envoi). Entre deux relevés, la consommation est répartie selon le profil de la source (total exact) ; après le dernier : « Débit fixe pendant les horaires » (0,5 m³/h aux heures de la formeuse, 0 sinon). Alerte « Bascule de source » (info) en cours. |
| 22 | S15 refus | Terminal du script | 9 lectures refusées avec la bonne raison (`unknown_sensor`, `not_ingestable` x 2, `bad_value` x 3, `future_ts`, `bad_ts`, `too_old`), 1 doublon dans le même lot ; renvoi identique : 12 doublons, rien d'écrit. |
| 23 | Effet de bord attendu | Alertes ; Flux | Bascule (info) en cours sur Adoucisseur → Osmoseur : le débitmètre d'eau adoucie est simulé, donc muet sans simulation, et l'estimation (eau osmosée, calculée depuis le mazout réel) le remplace. |
| 24 | Effet de bord attendu | Alertes (résolues) | Deux bascules d'**une heure**, résolues, juste avant le début des lectures (chaudière → profil journalier, eau de ville → débit fixe). Voir l'anomalie 1. |
| 25 | Instant présent | Usine | Le diagramme s'ouvre sur **hier 23:00** (22:00 si le trou S7 ou la remise à zéro S5 tombe à 23:00), pas sur l'heure écoulée : c'est la dernière heure où tous les flux qui ont des données en ont une (la saisie par jour d'aujourd'hui manque). Voir l'anomalie 6. |
| 26 | Coûts | Coûts ; Usine en mode euros | Électricité sans montant (« — », jamais 0 €) : contrat dynamique sans prix du marché (purgés avec la simulation). Mazout valorisé (0,95 €/L, puis le prix du plein). |

### Tests fonctionnels

| N° | Scénario | Où regarder | Résultat attendu |
|---|---|---|---|
| 27 | Changement de fuseau | Paramètres > Région et unités > « Changer de fuseau horaire… » : Asia/Kolkata, puis retour à Europe/Brussels | Fenêtre d'avertissement, puis « Fuseau horaire changé ». Toutes les heures affichées décalées de +4 h 30 (repère S1 12:00 → 16:30) ; les valeurs mesurées ne changent pas ; les quantités par jour (S13) sont réparties sur les journées de Kolkata (mêmes totaux par jour). Administration > Journal : deux entrées « changement de fuseau ». Après le retour : tout comme avant. Le fuseau est aussi écrit dans `usine_test.yaml`. |
| 28 | Source « quantité par jour » créée dans l'interface | Fiche du flux Tableau → Osmoseur, Valeur > Ajouter une source > Manuel, saisie « quantité par jour », répartition uniforme ; puis « Saisir les jours » | Saisir hier = 60 kWh : 24 heures à **≈** 2,5 kWh dans Données. Demain refusé (« jour dans le futur »), quantité négative refusée. Après `flowmon evaluate` : bascule (info) « compteur de l'osmoseur → nouvelle source ». Ne pas retirer la source ensuite (anomalie 2). |
| 29 | Alertes ouvertes par la passe | Terminal ; Alertes | `flowmon evaluate` relancé : « 0 créée(s) » (rien en double). Trois heures après l'envoi, sans nouvelle lecture : la passe horaire ouvre « Données absentes » sur chaque flux alimenté par un capteur réel (ou par une estimation qui en dépend, comme l'eau osmosée), mais pas sur Tableau → Chaudière ni Eau de ville, que des estimations sans entrée (profil, débit fixe) continuent de remplir. |
| 30 | Jeton révoqué | Terminal | `flowmon ingest-token create --name a-revoquer`, puis `flowmon ingest-token revoke <n°>` ; `python tools\test_kit\envoyer_lectures.py --token <ce jeton> --ping` : « réponse 401 invalid_token ». Le jeton du kit : `--ping` donne 200. `flowmon ingest-token list` : le jeton révoqué est marqué révoqué. |
| 31 | Purge | Terminal | `flowmon purge-simulated` (à blanc) : total 0 ligne ; les données réelles, saisies, jetons et alertes restent. |

## 3. Anomalies de l'application relevées pendant la mise au point du kit

1. **Heure estimée avant toute donnée** : à la réception des premières lectures, l'heure qui PRÉCÈDE la première lecture est recalculée ; les flux dont une estimation n'a besoin d'aucune entrée (profil, débit fixe) y reçoivent une valeur estimée et une bascule d'une heure (test 24). La passe horaire, elle, ne remonte jamais avant la première donnée.
2. **Retirer la source de relais laisse la bascule ouverte** : l'événement (et l'alerte « Bascule de source » qui nomme la source retirée) reste en cours alors que plus rien ne remplace le capteur.
3. **Recharger la démo réétiquette les vraies données** : quand un capteur redevient `protocol: simulated`, la passe d'évaluation réécrit les valeurs de référence tirées de ses lectures réelles avec `origin = 'simulated'` (pastille « Données simulées », et `purge-simulated` les compterait).
4. **Capteur de flux prévu ou en défaut** : il accepte des lectures (`ingestable: true`, état `never`), alors qu'un capteur de niveau prévu est refusé (`not_ingestable`).
5. **État « Silencieux » d'un capteur jamais reçu** : l'écran des sources affiche « Silencieux » (« une autre source a pris le relais ») pour `cpt_osmoseur_elec`, qui n'a jamais rien envoyé et n'a pas de relais ; `/sensors` dit `never`.
6. **Instant présent en retard** : il suit la dernière heure où TOUS les flux ayant des données en ont une ; une saisie par jour (ou un capteur muet sans relais) ramène toute la vue Usine à la veille (point ouvert de NOTES_O §18).

## 4. Revenir à la démo

```powershell
flowmon load-config config\usine_demo.yaml
flowmon serve                       # sans --config (ou --config config\usine_demo.yaml)
```

Les données de test **restent** en base (lectures, valeurs horaires, relevés, plein, alertes, jeton), et une partie est réétiquetée « simulée » à la passe suivante (anomalie 3). Révoquer le jeton : `flowmon ingest-token revoke <n°>`.

Pour repartir propre (supprime TOUTE la base locale, comptes compris) :

```powershell
docker compose down -v
docker compose up -d                # le schéma s'applique au premier démarrage
flowmon load-config config\usine_demo.yaml
flowmon create-user --email admin@test.local --role admin
flowmon simulate --days 60          # si vous voulez retrouver l'historique simulé de la démo
```
