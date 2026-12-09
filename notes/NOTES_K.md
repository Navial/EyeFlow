# NOTES_K — Catalogue des cas d'usage (UC) de la démo

Agent sim-k, 18/11/2026. Objectif de Victor : « améliorer la simulation de l'usine pour avoir un MAXIMUM de cas d'usage à observer sur l'application ».
Ce document est le **catalogue** : pour chaque cas d'usage, ce qui est simulé (et dans quel paramètre du fichier de simulation), quand, quels codes de
flux / équipements / sources, où l'observer dans l'application, et les valeurs relevées en base ou par l'API (chaque chiffre cité a été lu dans la base
`flowmon_k_scratch` après `flowmon load-config` + `flowmon simulate --days 60`, ou par l'API sur le port 8130 qui lit cette base).
Toutes les valeurs sont **fictives** (démo), les ordres de grandeur sont réalistes, les bilans de masse et d'énergie sont respectés.

**Mise à jour demo-l (NOTES_L.md §A, 19/11/2026) :** tout flux mesuré de la démo a désormais un capteur `protocol: simulated` (plus aucune valeur « directe » sans source ; seuls les flux calculés
restent sans source). Les chiffres ci-dessous ont été relus en base (`flowmon_l_demo`, port 8131) après cette refonte : les dates, les événements et les structures sont inchangés, seuls les chiffres
des flux touchés par le biais / bruit des nouveaux capteurs ont bougé de quelques pour cent (électricité, vapeur, eau…). Le détail est dans NOTES_L.md §A.1.

« Aujourd'hui » dans la démo = **mercredi 18/11/2026** (la base est reconstruite à cette date ; voir §9 pour décaler les dates). Heures = heure locale du site (Europe/Brussels).

---------------------------------------------------------------------------------------------------------------------------------------------------------

## 0. Reconstruire et vérifier

```
cd backend
flowmon load-config ../config/usine_demo.yaml
flowmon simulate --days 60            # 60 jours d'historique jusqu'à l'heure courante (mesures, capteurs, prix, niveaux, pleins, bascules, dérives)
```

* Le serveur (`flowmon serve`) continue ensuite heure par heure (simulation en continu) : les scénarios datés sont déjà dans le passé, sauf la panne du
  compteur réseau principal, **sans fin** (bascule ouverte tant que le fichier ne change pas).
* Tout est déterministe : même graine + même date = mêmes valeurs, que l'on génère 1 heure, 1 jour ou 2 mois d'un coup. Rejouer `flowmon simulate` ne change rien
  (ni mesures, ni événements : testé).
* Fenêtre d'observation à connaître : la fiche d'un flux (page **Flux** → un flux → étapes Valeur / Contrôle, et section **Sources** du panneau de détail de l'Usine)
  affiche les bascules et dérives des **7 derniers jours** (du 12/11 au 18/11 inclus, `PERIOD_DAYS = 7`, voir `frontend/src/features/sources/model.ts`). Les épisodes plus anciens
  existent en base mais ne sont visibles que sur les séries (Sources) et via `GET /sources/events?from=&to=`. C'est pourquoi les épisodes « fermés » ajoutés ici
  (UC-20, UC-21) sont **dans les 7 derniers jours**.

Légende des écrans : **Usine** (diagramme + curseur de temps + panneau de détail d'un flux/équipement), **Couches**, **Coûts** (facture, pleins des stocks, bande
« Couverture mesurée »), **Prix** (prix des ressources, versions, séries), **Flux** (liste, filtre « En alerte », fiche d'un flux : Trajet / Valeur / Contrôle),
**Administration**. `≈` = quantité estimée (qualité 1) ; pas de `≈` = mesurée.

---------------------------------------------------------------------------------------------------------------------------------------------------------

## 1. Production : incidents planifiés (bloc `incidents:` du fichier de simulation)

Chaque incident = `machine` + `type` + début + durée (`hours`) ou fin (`until`), heures locales. Types : `stop`, `reduced`, `degraded`, `leak`, `standby`, `extra_load`.
La production du prémousseur suit toujours celle des formeuses sur la journée (les silos reviennent à leur niveau de départ, même un jour de panne).
Où les voir (communs à UC-01 à UC-07) : **Usine** avec le curseur de temps (`/graph?at=...`) sur l'heure concernée, panneau de détail d'un flux (graphique de série) et
**Couches**/**Coûts** sur la période (`/entities/{code}/flows`, `/costs/by-entity`).

### UC-01 — Charge réduite (carnet de commandes creux)
* **Simulé** : `incidents[charge_reduite]` — formeuse, `reduced`, `load_factor: 0.5`, du 20/10 06:00 au 21/10 22:00.
* **Flux** : `silo_pse>formeuse:polystyrene_preexpanse`, `formeuse>expedition:produit_fini`, `chaudiere>formeuse:vapeur`, `tableau_elec>formeuse:elec`.
* **Où** : Usine → équipement Formeuse, période 20/10–21/10 ; Coûts → par équipement.
* **Relevé** : pièces finies par jour (kg) — lun 19/10 : 2421 ; **mar 20/10 : 1167 ; mer 21/10 : 1167** ; jeu 22/10 : 2379. Électricité formeuse 643 → 371 → 363 → 635 kWh.
  Vapeur 5503 → 2705 → 2800 → 5648 kg.

### UC-02 — Billes humides : semaine de rebuts élevés
* **Simulé** : `incidents[billes_humides_formeuse]` (`degraded`, `yield: 0.915`, `steam_factor: 1.07`, 26/10 06:00 → 30/10 22:00) et `billes_humides_premousseur` (`degraded`, `yield: 0.96`, 26/10 04:00 → 30/10 16:00).
* **Flux** : `formeuse>dechets_matiere:polystyrene_preexpanse` (rebuts de moulage), `premousseur>dechets_matiere:polystyrene` (écarts du prémousseur), `chaudiere>formeuse:vapeur`.
* **Où** : Usine → flèches vers « Déchets matière » (Sankey plus épais), panneau de détail ; Couches → polystyrène. Le rendement/efficacité n'a pas d'écran dédié (voir §4).
* **Relevé** : rebuts formeuse par jour ~80 kg avant (78, 82, 80) → **209 à 218 kg** du 26/10 au 30/10 ; prémousseur 31–37 kg → **103–106 kg/j** ;
  vapeur formeuse ~5 500–5 650 → 5 870–6 100 kg/j (+7 %). Part de rebuts : ~8,5 % (209/2 463) contre ~3,3 %. Bilans de masse inchangés (entrées = pièces + rebuts, testé heure par heure).

### UC-03 — Chaudière : veille anormale tout un week-end
* **Simulé** : `incidents[veille_chaudiere]` — chaudière, `standby`, `extra_litre_per_h: 5.5`, `extra_elec_per_h: 1.0`, du 31/10 14:00 au 02/11 05:00 (purgeur de vapeur resté ouvert).
* **Flux** : `citerne_mazout>chaudiere:mazout` (L), `tableau_elec>chaudiere:elec`, `chaudiere>pertes_chaleur:chaleur`.
* **Où** : Usine / panneau de la Chaudière sur le week-end du 31/10–01/11 : consommation de mazout sans demande de vapeur ; Couches → mazout.
* **Relevé** : mazout du dimanche **01/11 : 167,7 L** contre 36 L les autres dimanches (18/10 : 36,0 ; 25/10 : 37,7 ; 08/11 : 35,7 ; 15/11 : 36,2) ; samedi 31/10 : 380 L contre ~320 L.
  Chaleur perdue 1677 contre ~360 kWh le dimanche.

### UC-04 — Panne de la formeuse un jour ouvré (10 h)
* **Simulé** : `incidents[panne_formeuse]` — formeuse, `stop`, vendredi 06/11 de 08:00, `hours: 10`.
* **Flux** : tous les flux de la formeuse tombent à l'arrêt (électricité au repos 0,6 kWh/h au lieu de ~36), pas de vapeur, pas d'air, pas de polystyrène consommé ; le prémousseur produit moins ce jour-là (rattrapage sur la journée).
* **Où** : Usine avec le curseur à 06/11 10:00 (diagramme quasi éteint côté production) ; panneau de détail Formeuse, période 06/11.
* **Relevé** : électricité formeuse 06/11 07:00 : 36,3 → 08:00–17:00 : **0,6** → 18:00 : 36,9 kWh ; pièces finies 06/11 : **850** (contre ~2 350 un jour ouvré) ; mazout 247,5 L (contre ~620).

### UC-05 — Maintenance du compresseur (arrêt complet, week-end)
* **Simulé** : `incidents[maintenance_compresseur]` — compresseur, `stop`, du samedi 07/11 14:00 au dimanche 08/11 18:00 (28 h, hors horaires de production : aucune perte de pièces).
  Un arrêt du compresseur coupe l'air : **cascade** — formeuses et prémousseur s'arrêteraient aussi (testé avec un arrêt en semaine ; ici l'arrêt tombe quand l'usine est fermée).
* **Flux** : `tableau_elec>compresseur:elec`, `compresseur>fuites_air:air`, `compresseur>premousseur:air`, `compresseur>formeuse:air`.
* **Où** : Usine curseur au 08/11 12:00 ; Couches → air comprimé (plus de fuites ni de production) ; panneau de détail du Compresseur.
* **Relevé** : électricité compresseur 07/11 13:00 : 25,5 kWh → **14:00–08/11 17:00 : 0,2 kWh/h** → 08/11 18:00 : 6,3 ; fuites d'air 08/11 : 239 m3 (seulement 18 h–24 h) contre ~940 m3/j.
  `≈` : le débit d'air de la formeuse reste estimé par ratio (voir §4, point d'attention).

### UC-06 — Électricité anormale hors production (chauffage des moules oublié)
* **Simulé** : `incidents[chauffage_moule_oublie]` — formeuse, `extra_load`, `extra_kwh_per_h: 14`, `only_idle: true`, du 09/11 18:00 au 13/11 06:00 (la nuit, et tout le jour férié du 11/11).
* **Flux** : `tableau_elec>formeuse:elec` (+ `reseau_elec>tableau_elec:elec`).
* **Où** : Usine, curseur la nuit du 09→10/11 ou le 11/11 ; Coûts → par équipement (Formeuse) ; courbe du flux sur la semaine : le « plancher » de nuit monte de 0,6 à 14,6 kWh/h.
* **Relevé** : 10/11 02:00 : **14,55 kWh** (contre 0,6) ; mercredi **11/11 (férié) : 351,5 kWh** contre ~14 un dimanche ; mardi 10/11 : 732,8 kWh contre 635,1 le mardi 17/11 ; 13/11 23:00 : 0,6 (fin de l'anomalie).

### UC-07 — Grosse fuite d'air comprimé
* **Simulé** : `incidents[fuite_air]` — compresseur, `leak`, `extra_m3_per_h: 55`, du vendredi 13/11 12:00 au dimanche 15/11 06:00 (réparée par l'astreinte).
* **Flux** : `compresseur>fuites_air:air` (flux de perte), `tableau_elec>compresseur:elec`.
* **Où** : Usine → flux « Fuites d'air » (perte) ; panneau de détail Compresseur ; Couches → air ; indicateur de pertes sur la période.
* **Relevé** : fuite horaire 13/11 11:00 : 40,8 m3 → **12:00 : 96,1** → 14/11 02:00 : 99,0 → 15/11 06:00 : 41,0 ; par jour 944 (normal) → 1595 → **2291** → 1273 m3 ;
  compresseur la nuit 14/11 02:00 : 13,4 kWh contre 5,8–6,8 les autres nuits.

### UC-35 — Pompe à vide du prémousseur restée en marche (EN COURS le jour de la démo) — ajouté par alerts-back (NOTES_M.md §5.7)
* **Simulé** : `incidents[pompe_vide_oubliee]` — prémousseur, `extra_load`, `extra_kwh_per_h: 6`, du 17/11 22:00 au 18/11 22:00, sans `only_idle` (la nuit comme le jour). C'est le cas « en cours à 12 h » de trois règles d'alerte (voir §10).
* **Flux** : `tableau_elec>premousseur:elec` (+ `reseau_elec>tableau_elec:elec`) ; son `max` est maintenant **17 kWh/h** (le prémousseur ne dépasse jamais ~16,5 en marche normale).
* **Où** : Usine au curseur 17/11 23:00 ou 18/11 10:00 ; courbe du flux sur 2 jours ; **Alertes** (onglet Alertes).
* **Relevé** : prémousseur la nuit **6,2 kWh/h** (contre 0,15), le jour 17,3 à 18,3 (contre ~11-12) ; 17/11 : 150,2 kWh (+12 kWh de nuit), 18/11 : 165,1 kWh ; réseau 17/11 : **1 303,5 kWh** (1 291 avant UC-35).

---------------------------------------------------------------------------------------------------------------------------------------------------------

## 2. Météo, électricité, prix

### UC-08 — Météo : jour couvert, samedi couvert, dimanche ensoleillé (injection), mardi ensoleillé (autoconsommation)
* **Simulé** : `weather.overrides` (date → `sun` 0,1..1 et `rain_share`). `sun` pilote le solaire, le creux de prix de mi-journée et la part d'eau de pluie.
  * 10/11 (mar) `sun 0.08`, pluie 65 % ; 14/11 (sam) `sun 0.10`, pluie 60 % ; **15/11 (dim) `sun 0.97`** ; **17/11 (mar) `sun 0.95`**.
* **Flux** : `panneau_solaire>tableau_elec:elec` (autoconsommation), `injection_pv` (surplus injecté, tarif de revenu 0,06 €/kWh), `reseau_elec>tableau_elec:elec`, `eau_pluie>adoucisseur:eau_brute`.
* **Où** : Usine → panneau solaire et flèche d'injection vers le Réseau (curseur de temps à 12:00 le 15/11 puis le 17/11) ; Coûts → facture (barre du 15/11 plus basse : revenu d'injection) ; Couches → électricité.
* **Relevé** (kWh/jour, PV autoconsommé / injecté / réseau) : **10/11 : 11,3 / 0 / 1492** ; 14/11 : 13,0 / 0 / 964 ; **15/11 (dim, ensoleillé) : 75,9 / 49,6 / 215** ; **17/11 (mar, ensoleillé) : 120,1 / 0 / 1303** (1 291 avant UC-35 : +12 kWh de pompe à vide entre 22 h et minuit) — le même soleil n'injecte rien en semaine, tout est autoconsommé.
  Eau de pluie 10/11 : 7,1 m3 (65 % de l'eau brute réelle).

### UC-09 — Changement de contrat tarifaire daté (HP/HC → contrat dynamique)
* **Simulé** (fichier d'usine) : `tariffs[elec_2026].valid_to: 2026-11-01` (HP/HC, prix inchangés) ; nouveau `tariffs[elec_dynamique_2026]` (série `spot_be` × 1 + 0,02 €/kWh) du 01/11/2026 au 01/01/2027 ; `elec_2027` inchangé.
* **Où** : **Prix** → Électricité : trois versions datées (2026 HP/HC, dynamique, 2027), courbe jour par jour ; Coûts → facture (changement de niveau au 01/11).
* **Relevé** (`GET /pricing/curve?resource=elec`) : 30/10 min 0,19 / max 0,28 (HP/HC) ; **01/11 : moyenne 0,0997** (min 0,066, max 0,147, marché + 0,02). `GET /pricing/resources/elec` → versions `elec_2026`, `elec_dynamique_2026`, `elec_2027`.
  L'historique d'octobre reste valorisé au prix HP/HC (9 tarifs, 1 série de prix : `check-config` OK).

### UC-10 — Prix du marché NÉGATIF (dimanche ensoleillé)
* **Simulé** : `prices.spot_be.events` — `{ date: 2026-11-15, type: negative, depth: 0.07, hours: [9, 17] }`.
* **Où** : **Prix** → Électricité → courbe (minimum négatif le 15/11) et valeurs horaires de la série `spot_be` ; Coûts → facture ; Usine au 15/11 à 09:00 ou 16:00.
* **Relevé** : 8 prix de marché négatifs, **uniquement le 15/11 de 9 h à 16 h**, minimum **-0,0702 €/kWh à 12:00** (`price_hourly`). Prix appliqué (marché + 0,02) : min **-0,0502** le 15/11 (`/pricing/curve`).
  Le réseau ne fournit rien au milieu de la journée (le solaire couvre tout, 0 kWh de 10 h à 15 h) : le coût est **négatif** aux deux bords — `v_flow_cost` du flux réseau : **09:00 : 1,90 kWh à -0,0115 €/kWh = -0,022 €** ; **16:00 : 6,57 kWh à -0,0086 €/kWh = -0,056 €** ;
  08:00 (9,5 kWh à 0,1095) et 17:00 (10,5 kWh à 0,1207) restent positifs. La valeur est surtout lisible sur l'écran Prix.

### UC-11 — Jour de pic de prix
* **Simulé** : `prices.spot_be.events` — `{ date: 2026-11-12, type: peak, factor: 3.2, hours: [16, 21] }`.
* **Où** : **Prix** → courbe (maximum du 12/11) ; Usine au 12/11 à 17:00 : prix unitaire de la flèche réseau très haut ; Coûts → facture du jeudi 12/11.
* **Relevé** : prix appliqué max **0,4027 €/kWh le 12/11** (autres jours ≤ 0,24) ; moyenne du jour 0,148 (min 0,074).

### UC-12 — Heures SANS prix (coût inconnu, jamais zéro)
* **Simulé** : `prices.spot_be.gaps` — `{ from: "2026-11-10 14:00", hours: 6 }` (aucune valeur de marché de 14 h à 20 h).
* **Où** : Coûts → bandeau « 6 heures n'ont pas de tarif : leur coût n'est pas compté » (`costs.uncosted`) ; Usine au 10/11 à 15:00 : flèche réseau sans prix (infobulle « 1 heure sans tarif ») ;
  Prix → courbe interrompue (« Une interruption de la courbe = un jour sans prix, pas un prix nul »).
* **Relevé** : `GET /costs/bill?from=2026-11-10&to=2026-11-11` → électricité `uncosted_hours: 6`, coût 178,45 € ; `v_flow_cost` : 14 h–19 h, quantités 63–84 kWh, `unit_price` et `cost` **NULL** (jamais 0) ;
  `/pricing/curve` du 10/11 : `priced_hours: 18` sur 24.

### UC-13 — Ressources sans prix
* **Simulé** : rien de nouveau (configuration d'usine) : aucun tarif pour vapeur, chaleur, air, eau douce, eau osmosée, eau sale, polystyrène pré-expansé, produit fini.
* **Où** : **Prix** → badge « Sans prix » et texte « les coûts de … ne sont pas calculés : ils restent inconnus, jamais comptés à zéro » ; Usine → flèches grises hachurées ; Coûts → absentes de la facture.
* **Relevé** : `GET /pricing/overview` → `priced: false` pour 8 ressources sur 12 ; `graph` : `compresseur>formeuse:air` → `unit_price: null`, `cost: null`.

---------------------------------------------------------------------------------------------------------------------------------------------------------

## 3. Stocks (citerne de mazout, silo de billes brutes, stock de sel sans capteur)

Où (communs) : **Usine** (niveau mesuré sur le nœud du stock, curseur de temps), **Coûts** → pleins des stocks (prix à saisir / chiffrés), `GET /storage/{stock}/consistency`.
Capacités : citerne 10 000 L, silo de billes brutes 12 000 kg.

### UC-14 — Niveau BAS à l'instant présent, livraison en retard (citerne)
* **Simulé** : `tanks.citerne_mazout.delays` — `{ from: 2026-11-17, until: 2026-11-20 }` : le plein prévu le 17/11 est reporté au 20/11 (le seuil de commande est 2 500 L).
* **Où** : Usine → citerne de mazout : niveau mesuré bas ; curseur de temps : la courbe descend sans plein depuis le 13/11.
* **Relevé** : `storage_reading` et `/graph` : **1 923 L sur 10 000 (19 %) le 18/11 à 12:00** (2 165 L à 08:00), sous le seuil de commande de 2 500 L.

### UC-15 — Plein de citerne PARTIEL, à chiffrer (en attente de prix)
* **Simulé** : `tanks.citerne_mazout.refill_overrides` — `{ date: 2026-11-13, fraction: 0.46 }` (camion à moitié plein).
* **Où** : **Coûts** → section pleins : un plein « à chiffrer » (statut `pending`), les cinq autres déjà chiffrés avec un prix fictif d'historique ; action « saisir le prix » (permission finance).
* **Relevé** : `GET /storage/refills?entity=citerne_mazout` → plein du **13/11 08:00 : 2 479 L** (niveau avant 2 089 L, après 4 529 L), `pending`, sans prix ; les cinq précédents `priced` (0,84 à 0,95 €/L) :
  25/09 (5 231 L), 06/10, 14/10, 26/10, 03/11 (4 815 L à 0,9085 €/L = 4 374 €).

### UC-16 — Livraison tardive du silo : quasi rupture, camion d'urgence
* **Simulé** : `tanks.silo_pse_brut.delays` — `{ from: 2026-10-30, until: 2026-11-02 }` : le plein du 30/10 n'arrive pas, le silo se vide, un camion d'urgence passe à 9 h le 31/10 (hors horaire normal de 14 h).
* **Où** : Usine → silo de billes brutes avec le curseur au 31/10 08:00 puis 09:00 ; Coûts → pleins.
* **Relevé** : niveau **731 kg le 31/10 à 08:00** (6 %), puis **9 558 kg à 09:00** (plein de 9 082 kg ; avant, 3 691 kg le 30/10 à 06:00) ; plein chiffré 1,7332 €/kg.

### UC-17 — Silo bas à l'instant présent + trois pleins à chiffrer
* **Simulé** : cadence normale du silo (`refill_below: 3000`, livraison un jour ouvré à 14 h) : le niveau est passé sous le seuil le matin du 18/11, la livraison de 14 h n'a pas encore eu lieu.
* **Où** : Usine → silo de billes brutes ; **Coûts** → pleins : 3 pleins en attente (04/11, 09/11, 13/11) + onze chiffrés.
* **Relevé** : niveau **1 395 kg sur 12 000 (12 %) le 18/11 à 12:00** ; `storage_refill` du silo : 04/11 14:00 (5 852 kg), 09/11 14:00 (8 941 kg), 13/11 14:00 (7 238 kg) en `pending` ; 14 pleins détectés, 11 chiffrés.
  À 14 h le jour même, la simulation en continu ajoutera un plein.

### UC-18 — Cohérence niveau / débitmètre : « avertissement » sur un stock, « ok » sur l'autre
* **Simulé** : `tanks.citerne_mazout.meter_bias: 0.06` (le débitmètre de sortie lit ~6 % de trop bas) et `tanks.silo_pse_brut.meter_bias: 0.003`.
* **Où** : Usine → panneau du stock → « Cohérence niveau / débitmètre » ; `GET /storage/{stock}/consistency?from=&to=`.
* **Relevé** (19/10 → 18/11) : citerne **status `warning`, écart 6,33 %** (717 h comparées) ; silo **`ok`, écart 0,48 %** (713 h). Sur 12/10 → 26/10 : 7,06 % et 0,46 %.
  L'autre statut (« alerte », > 8 %) n'est pas présent dans la démo (voir le test de seuil `tests/test_storage.py`).

### Mise à jour stock-l (NOTES_L.md §B, 19/11/2026) : capteur de niveau déclaré et stock de sel SANS capteur

UC-14 à UC-18 sont **inchangés** (relus en base `flowmon_l_stock`, port 8132) : citerne **1 923 L** le 18/11 à 12:00 (2 165 L à 08:00) ; plein partiel du **13/11 08:00 : 2 479 L** (avant 2 089, après 4 529), `pending`, cinq pleins chiffrés avant lui ;
silo **731 kg** le 31/10 à 08:00 puis **9 558 kg** à 09:00 (plein de 9 082 kg à 1,7332 €/kg) ; silo **1 395 kg** le 18/11 à 12:00 ; cohérence du 12/10 au 26/10 : citerne `warning` 7,06 %, silo `ok` 0,46 %.
Deux nuances : (1) la base ayant été reconstruite le 19/11, le plein du silo du 04/11 est maintenant « ancien » (plus de 14 jours avant la fin des données) donc chiffré d'office, et un plein du 18/11 14:00 (8 806 kg) attend son prix ; (2) la fenêtre « 7 derniers jours » glisse avec la date.
La différence visible : les niveaux de la citerne et du silo viennent maintenant d'un **capteur de niveau déclaré** (`niv_citerne_mazout`, `niv_silo_pse_brut`, protocole `simulated`, état *Simulé*, liste `GET /sensors` → champs `level_entity` / `level_resource`), au lieu de relevés « posés ».

### UC-31 — Stock SANS capteur : niveau déduit « ≈ » (stock de sel)
* **Simulé** : nouveau stock `stock_sel` (« Stock de sel », zone Utilités, capacité 800 kg) : `fournisseur_sel -> stock_sel -> adoucisseur`, ressource `sel` (kg), flux de sortie mesuré par `cpt_sel_adoucisseur` (capteur simulé), consommation `utilities.softener.salt_kg_per_m3: 1,8` kg par m3 d'eau adoucie. **Pas de `level_sensor`** : niveau déduit. Un « opérateur » simulé (`tanks.stock_sel.operator: true`) saisit les livraisons et les relevés de jauge.
* **Où** : Usine → *Stock de sel* : niveau **« ≈ 523 kg »** sur 800 (19/11 01:00), « déduit depuis le relevé de jauge du 1 nov. 2026, 08:00 », dernière livraison 500 kg le 5 nov. ; jauge du nœud en ≈.
* **Relevé** : `GET /storage/stock_sel/state` → `mode: deduced`, `sensor: null`, dernier relevé 260 kg (01/11 08:00) ; `/graph` → `{estimated: true, source: "deduced", since: 2026-11-01T08:00}` ; niveau 176,1 kg à 05/10 09:00 puis **674,7 kg à 10:00** (livraison de 500 kg à 10 h 15 le 5/10, comptée dans l'heure de 10 h).
* **Observer l'état vide** : supprimer les relevés de jauge du stock (panneau, corbeille) : « Niveau inconnu : ce stock n'a pas de capteur de niveau et aucun relevé de jauge n'est saisi », bouton « Saisir un relevé de jauge » mis en avant ; aucun niveau n'est inventé.

### UC-32 — Livraison SAISIE, à chiffrer / chiffrée (étiquette « saisie »)
* **Simulé** : palette de 500 kg (`delivery_quantity`), un jour ouvré à 10 h 15 quand le niveau passe sous 200 kg (`refill_below`) ; prix fictif d'historique (0,31 €/kg ± 10 %) pour les livraisons de plus de 14 jours avant la fin des données.
* **Où** : Coûts → *Remplissages* (étiquette *saisie*, bouton **Saisir une livraison**, **Supprimer**) ; fenêtre orange « Livraison à chiffrer : Stock de sel ».
* **Relevé** : `GET /storage/stock_sel/deliveries` → **05/10 10:15 : 500 kg, chiffrée 0,3077 €/kg** (fictif) ; **05/11 10:15 : 500 kg, `pending`**. La mesure du flux `fournisseur_sel>stock_sel:sel` à l'heure de la livraison vaut 500 kg (une seule fois).

### UC-33 — Relevé de jauge mensuel et recoupement déduit / lu
* **Simulé** : `tanks.stock_sel.gauge` : relevé le 1er du mois à 8 h (arrondi à 5 kg, bruit 0,4 %), `meter_bias: 0.045` (le débitmètre de sel lit ~4,5 % de trop bas).
* **Où** : Usine → panneau du *Stock de sel* → « Recoupement de la jauge (3 derniers mois) » ; `GET /storage/stock_sel/consistency?from=&to=`.
* **Relevé** : relevés 20/09 04:00 : 395 kg, 01/10 08:00 : 225 kg, 01/11 08:00 : 260 kg. Recoupement : 01/10 lu 225, déduit **229,2** (écart +4,2 kg, 2,5 %) ; 01/11 lu 260, déduit **276,0** (+16,0 kg, 3,6 % de la sortie de 449 kg, livraison de 500 kg comprise) ; global **`warning`, 3,29 %**.

### UC-34 — Capteur de niveau déclaré (matériel)
* **Où** : `GET /sensors` (`niv_citerne_mazout`, `niv_silo_pse_brut` : `flow_code: null`, `level_entity`, `level_resource`, protocole `simulated`, dernière mesure) ; panneau de la citerne : « Capteur : Sonde de niveau radar (exemple, simulée) » ; *Saisir un relevé de jauge* n'existe pas pour un stock à capteur (message « Un capteur de niveau relève ce stock »).

---------------------------------------------------------------------------------------------------------------------------------------------------------

## 4. Sources de valeur, bascules, dérives (flux avec `sources:`)

Où (communs) : page **Flux** (filtre « En alerte (4) », « Sans source (0) » (aucun flux mesuré sans source depuis NOTES_L.md §A ; le filtre ne montre un flux que si une source lui est retirée), colonne « Origine de la valeur », « Alertes »), fiche d'un flux → **Valeur** (liste des sources, état, part de
la référence) et **Contrôle** (écart toléré, « Alertes et historique » sur 7 jours) ; section **Sources** du panneau de détail dans Usine ; **Coûts** → bande « Couverture mesurée ».
Flux avec sources : 26 sur 35 (les 9 autres sont les flux calculés : 7 pertes / bilans et 2 livraisons dérivées des pleins ; les 8 flux des cas d'usage 19 à 25 gardent leurs sources, les autres ont un capteur `protocol: simulated`) (`GET /flows/overview` : `sources_count`, `reference_source`, `estimated_share`, `open_events`).

### UC-19 — Bascule EN COURS : compteur réseau principal muet, le secours prend la référence
* **Simulé** : `sensors.cpt_reseau.outages` — `{ from: "2026-11-17 14:00" }` (sans fin).
* **Flux** : `reseau_elec>tableau_elec:elec` ; sources `cpt_reseau` (principal) → `cpt_reseau_secours`.
* **Où** : Flux → colonne Alertes « 1 bascule » ; fiche → « Bascule : « Compteur réseau (principal) » ne fournit plus de valeur depuis le 17/11 14:00. « Compteur réseau (secours) » la remplace. » ; Usine → section Sources du flux.
* **Relevé** : `flow_source_event` : fallback ouvert depuis **2026-11-17 14:00**, `fallback_to: cpt_reseau_secours` ; `flows/overview` : `reference_source: cpt_reseau_secours`, `estimated_share: 0.0` (le secours est un capteur).

### UC-20 — Bascules TERMINÉES récentes (visibles dans les 7 jours)
* **Simulé** : `sensors.cpt_reseau.outages` — `{ from: "2026-11-13 09:00", hours: 5 }` ; `sensors.cpt_chaudiere_elec.outages` — `{ from: "2026-11-12 09:00", hours: 6 }` (+ pannes plus anciennes : 03/11 8 h–15 h réseau, 05/11 chaudière, pannes aléatoires).
* **Flux** : `reseau_elec>tableau_elec:elec` (bascule sur le secours), `tableau_elec>chaudiere:elec` (bascule sur l'estimation `est_chaudiere_nominale` : puissance nominale × marche).
* **Où** : fiche du flux → Contrôle → « Alertes et historique » : lignes « Terminée » ; chaudière : l'estimation prend le relais (≈ sur le flux pendant 6 h).
* **Relevé** : réseau **13/11 09:00 → 14:00** (`cpt_reseau` → `cpt_reseau_secours`) ; chaudière **12/11 09:00 → 15:00** (→ `est_chaudiere_nominale`). Antérieures (hors 7 jours) : réseau 03/11 08:00–15:00 ; chaudière 04/11 09:00–12:00 et 05/11 09:00–17:00.

### UC-21 — Dérive FERMÉE : capteur encrassé puis recalibré
* **Simulé** : `sensors.cpt_eau_douce_osmoseur.bias_changes` — `{ from: "2026-11-04 08:00", bias: 0.30 }` (encrassement : lit 30 % de trop) puis `{ from: "2026-11-13 08:00", bias: 0.01 }` (recalibré). Source `est_eau_douce_ratio` (ratio 1,37 de l'eau osmosée) en comparaison.
* **Flux** : `adoucisseur>osmoseur:eau_douce` ; sources `cpt_eau_douce_osmoseur` (capteur) / `est_eau_douce_ratio`.
* **Où** : fiche du flux → Contrôle → « Dérive : écart entre « Ratio de l'eau osmosée (1 / 0,73) » et « Débitmètre d'eau adoucie » du 05/11 08:00 au 14/11 09:00 » (Terminée) ;
  section Sources : graphique des deux séries (le capteur dépasse l'estimation jusqu'au 13/11, puis les deux se superposent).
* **Relevé** : `GET /flows/adoucisseur%3Eosmoseur%3Aeau_douce/sources?from=2026-11-12&to=2026-11-19` → événement `drift`, **05/11 08:00 → 14/11 09:00** (217 h), `gap_pct: -20,21`, tolérance 15 % ;
  totaux journaliers capteur / estimation (m3) : 04/11 11,89 / 9,83 ; 10/11 11,89 / 9,56 ; 12/11 11,87 / 9,53 ; **13/11 9,97 / 9,82** ; 16/11 9,86 / 10,66.
  Aucun autre épisode de dérive fermé (l'historique des dérives est rejoué par `flowmon simulate` aux instants de changement de biais).

### UC-22 — Dérives OUVERTES (deux flux, deux causes)
* **Simulé** : (a) chaudière : estimation `est_chaudiere_profil` volontairement trop haute (115 kWh/j au lieu de ~97, ancienne chaudière) ; (b) air du prémousseur : estimation `est_air_premousseur_ratio` (ratio 0,36 m3/kg, ancien réglage) face au capteur `cpt_air_premousseur`.
* **Flux** : `tableau_elec>chaudiere:elec` (profil contre `cpt_chaudiere_elec`), `compresseur>premousseur:air` (ratio contre `cpt_air_premousseur`).
* **Où** : Flux → filtre « En alerte » ; colonne Alertes « 1 dérive » ; fiche → « Dérive : écart de +19 % … » ; section Sources du panneau de détail (« Dérive en cours »).
* **Relevé** : événements `drift` ouverts : chaudière **+20,3 %**, air prémousseur **+22,0 %** (tolérance 15 %), `started_at` = dernière heure complète à la construction de la base (ici 19/11 02:00 ; ces deux écarts dépendent de l'heure de construction).

### UC-23 — Capteur POSÉ TARDIVEMENT (`valid_from`) : 100 % estimé avant, mesuré après
* **Simulé** : source `cpt_air_premousseur` avec `valid_from: 2026-10-28` (fichier d'usine) ; avant : aucune valeur du capteur, la référence est l'estimation par ratio.
* **Flux** : `compresseur>premousseur:air`.
* **Où** : fiche du flux → Valeur : capteur « posé le 28/10 » ; Sources : part de la référence ; Coûts → Couverture (air) ; Usine : `≈` sur le flux avant le 28/10 si on remonte le curseur.
* **Relevé** : première valeur du capteur dans `flow_source_value` = **28/10 00:00** ; référence le 20/10 10:00 = `est_air_premousseur_ratio`, le 03/11 10:00 = `cpt_air_premousseur` ; parts de la référence : 7 jours **100 % capteur** ; 30 jours (19/10→19/11) **66 % capteur / 34 % estimé**.

### UC-24 — Source `faulty` (capteur en défaut définitif)
* **Simulé** : fichier d'usine : `cpt_circuit_aller` (`status: faulty`) sur `radiateur>formeuse:eau_douce`, avec l'estimation `est_circuit_aller_ratio` (ratio 0,0167 de l'eau osmosée). Un capteur `faulty` n'est jamais simulé : aucune valeur.
* **Où** : Flux → fiche → Valeur : source « en défaut », estimation en référence ; Origine de la valeur « estimée ».
* **Relevé** : `GET /flows/radiateur%3Eformeuse%3Aeau_douce/sources` → `cpt_circuit_aller` `status: faulty`, `state: faulty`, 0 valeur ; `reference_shares: {estimate: 1.0}` ; `active_sources_count: 1` sur 2.

### UC-25 — Relevé manuel d'index OUBLIÉ (compteur d'eau de ville)
* **Simulé** : `manual_readings.rel_eau_ville_index.skip: [2026-11-16]` : le lundi 16/11 à 8 h, personne n'a relevé le compteur (relevé hebdomadaire du lundi 8 h).
* **Flux** : `eau_ville>adoucisseur:eau_brute` ; sources : `rel_eau_ville_index` (manuelle) → `est_eau_ville_fixe` (estimation à débit fixe) ; `est_eau_ville_profil` (profil calé sur les relevés).
* **Où** : Flux → « En alerte » ; fiche → « Bascule : « Relevé du compteur d'eau de ville » ne fournit plus de valeur depuis le 09/11 08:00 » (en cours) ; Coûts → couverture (eau brute 20 % mesurée sur 30 j).
  **Action de démonstration** : saisir le relevé manquant (Valeur → relevés d'index) fait passer 7 jours de « ≈ estimé » à « relevé » ; l'alerte repart alors du lundi suivant (en attente du prochain relevé).
* **Relevé** : dernier relevé **09/11 08:00 : 18 867,8 m3** ; l'index attendu au 16/11 08:00 est **18 899,6 m3** (18 921,7 le 18/11 08:00), calculé par `manual_indices` ; `flow_source_event` : fallback ouvert depuis **2026-11-09 08:00** vers `est_eau_ville_fixe` ;
  7 jours : 100 % estimé ; 30 jours : 69 % relevé / 31 % estimé. Vérifié en saisissant 18 899,6 au 16/11 08:00 sur la base de travail : l'événement repart du 16/11 08:00 et les valeurs du 09→16/11 deviennent « relevé » (puis base reconstruite).

### UC-26 — Couverture mesurée très variée selon la ressource
* **Simulé** : combinaison des cas précédents (flux entièrement mesurés, estimés, mixtes).
* **Où** : **Coûts** → « Couverture mesurée » (détail « Par ressource »), `GET /coverage?from=&to=`.
* **Relevé** (19/10 → 19/11) : global **72,0 % mesuré / 28,0 % estimé** ; par ressource : électricité 99,9 % ; mazout, polystyrène (brut et pré-expansé), vapeur, eau sale, produit fini 100 % ; eau douce 55,6 % ; **eau brute 20,2 %** ;
  **air 16,4 %** ; **eau osmosée 0 %** (100 % estimée : capteur « planned »). Flux estimés à 100 % sur 7 jours : air formeuse, eau de ville, eau osmosée, circuit d'eau de la formeuse.

---------------------------------------------------------------------------------------------------------------------------------------------------------

## 5. Données manquantes

### UC-27 — Coupure de communication GLOBALE (trou de données)
* **Simulé** : `data_gaps[coupure_passerelle]` — `{ from: "2026-10-23 14:00", hours: 4, flows: all }` : aucune mesure n'est remontée de 14 h à 18 h (tous les flux sauf ceux qui vident un stock suivi par capteur de niveau, pour garder le niveau cohérent).
  Les capteurs sont muets (bascules), les estimations qui ont leurs entrées prennent le relais, les autres flux ont un vrai trou.
* **Flux** : tous. Trou franc sur `reseau_elec>tableau_elec:elec` (deux compteurs muets, pas d'estimation) ; bascule sur estimation pour la chaudière, l'eau douce, l'air formeuse (`est_air_formeuse_fixe` : sans l'électricité de la formeuse, le ratio n'a plus d'entrée).
* **Où** : Usine → curseur de temps : les heures 14 h–17 h du 23/10 ont 8–9 flux au lieu de 33 (`/graph/hours`) ; panneau de détail des flux : creux de 4 h dans les séries ; Flux → historique (30 jours).
* **Relevé** : `GET /graph/hours` le 23/10 : 13:00 → 33 flux ; **14:00 → 9 ; 15:00 → 8 ; 16:00 → 8 ; 17:00 → 8** ; 18:00 → 33. Journée 23/10 : pièces finies 1 757 kg (au lieu de ~2 350 : le creux est le trou, pas la production).
  Bascules terminées 23/10 14:00 → 18:00 pour `cpt_chaudiere_elec` et `cpt_eau_douce_osmoseur`.

### UC-28 — Remontée EN RETARD : la dernière heure complète recule (jour de la démo)
* **Simulé** : `data_gaps[retard_osmoseur]` — `{ from: "2026-11-18 08:00", hours: 6, flows: [tableau_elec>osmoseur:elec, osmoseur>egout:eau_sale] }`.
* **Où** : Usine → l'« instant présent » du diagramme reste à l'heure précédente tant que ces deux flux n'ont pas de valeur ; la fiche des deux flux montre un trou de 6 h.
* **Relevé** : `GET /site` → `measurements.last: 2026-11-18T12:00`, **`current_hour: 2026-11-18T07:00`** (la dernière heure où tous les flux mesurés ont une ligne) ; le retard n'est visible que le **18/11 de 9 h à 15 h** (heures terminées 08:00 à 13:00 incomplètes) : à partir de 15 h, `current_hour` rattrape l'heure courante,
  mais le trou de 6 h reste dans l'historique de ces deux flux. **Dépend de la date** : voir §9.

---------------------------------------------------------------------------------------------------------------------------------------------------------

## 6. Autres rythmes

### UC-29 — Pic hebdomadaire du lundi matin (remise en température de la chaudière)
* **Simulé** : `weekly_startup: { weekday: 1, hours: [5, 7], extra_litre_per_h: 18, extra_elec_per_h: 3 }` (rien si le lundi est férié).
* **Flux** : `citerne_mazout>chaudiere:mazout`, `tableau_elec>chaudiere:elec`.
* **Où** : panneau de la Chaudière, courbe sur 2 semaines : bosse chaque lundi de 5 h à 7 h.
* **Relevé** (mazout, L sur 5 h–7 h) : lun 09/11 **79,5** ; mar 10/11 48,9 ; jeu 12/11 44,9 ; **lun 16/11 85,5** ; mar 17/11 51,6. Mercredi férié 11/11 : 3,0.

### UC-30 — Jour férié (usine fermée, mercredi 11/11)
* **Simulé** : `closed_dates` (existant) ; combiné à UC-06 (chauffage des moules oublié).
* **Où** : Usine au 11/11 : aucune production ; Coûts → par équipement.
* **Relevé** : pièces finies 11/11 : 0 ; mazout 35,8 L (veille) ; électricité réseau 494 kWh (dont 336 kWh de chauffage oublié).

---------------------------------------------------------------------------------------------------------------------------------------------------------

## 7. NON OBSERVABLE aujourd'hui (fonction d'écran absente — rien n'a été développé)

* **Dérive de rendement / efficacité** (UC-02, billes humides) : les routes `efficiency`, `losses`, `compare`, `totals`, `stats`, `data-quality` existent côté serveur mais **aucun écran ne les affiche**. Les rebuts se voient seulement par les quantités (flèches vers « Déchets matière », panneau de détail).
* **Seuil de commande des stocks** (2 500 L / 3 000 kg / 200 kg de sel) : n'est affiché nulle part ; « niveau bas » se lit sur la barre de niveau (19 % et 12 %).
* **Statut de tarif « estimé » / prix d'une livraison « à confirmer »** : se saisit dans l'application ; la démo ne peut pas en poser.
* **Libellé « Non communiqué »** : n'existe pas dans cette version.
* **Historique fermé de plus de 7 jours dans la fiche d'un flux** : visible seulement par les séries et `GET /sources/events?from=&to=` (voir §0).
* **Bilan air produit / consommé** (écart compresseur ↔ consommateurs) : pas d'écran ; il existe pourtant en données (l'estimation par ratio de l'air de la formeuse suit l'électricité de la formeuse, donc gonfle pendant UC-06).
* **Alerte de cohérence niveau/débitmètre « alert »** (> 8 %) : un seul stock peut être en `warning`, aucun stock n'est en `alert` dans la démo (volontaire : les deux autres états suffisent).
* **UC-28 (instant présent en retard)** n'existe qu'à la date de la démo (voir §8 et §9).

---------------------------------------------------------------------------------------------------------------------------------------------------------

## 8. Points d'attention pour le script de démo

1. **Événements en base** (vérifié) : 12 en tout. 9 bascules dont 2 ouvertes (réseau depuis le 17/11 14:00, relevé d'eau depuis le 09/11 08:00) ; 3 dérives dont 1 fermée (eau douce, UC-21) et 2 ouvertes (UC-22). Aucun épisode parasite.
2. **Air de la formeuse = estimé** (UC-26) : `est_air_formeuse_ratio` = 3,6 × électricité de la formeuse. Pendant UC-06 (chauffage oublié) l'estimation d'air gonfle (11/11 férié : 1 262 m3 d'air « estimés » contre 0 réel) ; c'est la limite d'une estimation, à dire à l'oral plutôt que de la masquer.
3. **Eau de ville = estimée** depuis le relevé oublié : débit fixe 0,5 m3/h aux horaires (8,0 m3 par jour ouvré), alors que le jour couvert 10/11 la pluie fournit 65 % de l'eau (la valeur d'eau de ville est donc surestimée ce jour-là, jusqu'à la saisie du relevé).
4. **Date de démo** : « depuis le … » des dérives ouvertes = heure de construction de la base ; UC-28 n'est visible que le jour J. Si la démo a lieu un autre jour : voir §9 (décaler) ou ajuster `data_gaps[retard_osmoseur].from` à une heure du jour J (elle doit tomber dans les 6 heures qui précèdent le moment de la démo) puis relancer `flowmon simulate --days 60`.
5. Rôle « ouvrier » : aucun montant en euros (prix, coûts, pleins).

---------------------------------------------------------------------------------------------------------------------------------------------------------

## 9. Annexe technique

### Décaler les dates (documenté aussi en tête de `config/usine_demo.simulation.yaml`)
Ajouter N jours (multiple de 7 : lundi reste lundi) à chaque date : `incidents`, `weather.overrides`, `data_gaps`, `prices.spot_be.events` / `gaps`, `sensors.*.outages` / `bias_changes`, `manual_readings.rel_eau_ville_index.skip`,
`tanks.*.delays` / `refill_overrides`, `closed_dates` ; et dans `config/usine_demo.yaml` : les dates de `site.closures` (mêmes jours fériés que `closed_dates`), `valid_from` / `valid_to` des tarifs (`elec_2026`, `elec_dynamique_2026`) et des sources (`cpt_air_premousseur.valid_from`). Puis `flowmon load-config` et `flowmon simulate --days 60`.
Les dates sont validées au démarrage (`validate_scenarios`) : une faute de frappe donne une erreur claire.

### Nouveaux paramètres du fichier de simulation (tous optionnels)
`incidents:` (types `stop | reduced | degraded | leak | standby | extra_load`, cascade du compresseur, bilans respectés), `weather.overrides`, `data_gaps`, `weekly_startup`,
`prices.<série>.events` (`peak`, `negative`) et `.gaps`, `sensors.<code>.bias_changes`, `manual_readings.<code>.skip`, `tanks.<stock>.delays` / `.refill_overrides` / `.meter_bias`.
Source de vérité `valid_from` / `valid_to` d'une source de capteur : lue dans `usine_demo.yaml`.
Pour voir la base telle qu'elle est le jour de la démo : `flowmon simulate --days 60 --end "2026-11-18 12:00"` (`--end` accepte aussi `AAAA-MM-JJ HH:MM`, heure locale ; « maintenant » vaut alors la fin du rejeu).

### Fichiers modifiés
* `backend/flowmon/simulator.py` : incidents, météo imposée, coupures de données, événements de prix, changements de biais, validité des capteurs, relevés oubliés, `validate_scenarios`, `drift_checkpoints`.
* `backend/flowmon/tank_sim.py` : `delays`, `refill_overrides`, niveaux relevés à 6 décimales (reprise heure par heure sans écart).
* `backend/flowmon/live.py` : coupures et prix avec trous dans l'écriture, `validate_scenarios` au démarrage, rejeu de l'historique des dérives (`drift_replay_steps`, `replay_drift_history`).
* `backend/flowmon/cli.py` : `flowmon simulate` applique les mêmes scénarios et le rejeu des dérives, puis rejoue les alertes (§10) ; `--end` accepte une heure ; `flowmon alerts evaluate|list`.
* `config/usine_demo.simulation.yaml`, `config/usine_demo.yaml` (nouveau tarif dynamique ; trois flux avec sources : air du prémousseur, eau douce, circuit d'eau de la formeuse).
* Tests : `backend/tests/test_incidents.py` (nouveau, 46 tests sans base : validation des incidents, effet de chaque type, cascade du compresseur, bilans de masse et d'énergie sur tout l'historique, déterminisme, météo, prix, coupures, stocks, capteurs, relevé oublié),
  `backend/tests/test_scenarios_db.py` (nouveau, 13 tests sur base : prix négatifs / sans prix, trous, stocks, cohérence, relevé oublié, capteur tardif, rejeu sans doublon),
  `backend/tests/test_live_db.py` (+4 : lot = heure par heure sur quatre fenêtres de scénarios), adaptations dans `test_sources_demo.py`, `test_simulator.py`, `test_storage.py`, `test_api.py`, `test_config.py`.

### Vérifications automatiques utiles
`python -m pytest -q` (base de test vidée à chaque module) : tout vert. Aucun test du frontend ne dépend du contenu de `usine_demo.yaml` (seulement le code de site `usine_demo`).

---------------------------------------------------------------------------------------------------------------------------------------------------------

## 10. Alertes du lot 1 (NOTES_M.md §5) : un cas visible par règle le 18/11/2026

Ajouté par alerts-back (22/11/2026). `flowmon simulate` rejoue les alertes sur tout l'historique (sans e-mail) ; `flowmon alerts list --all` les liste. Chiffres lus en base
(`flowmon_m_demo`, `flowmon simulate --days 60 --end "2026-11-18 12:00"`, c'est-à-dire la base telle qu'elle est le 18/11 à 12 h) : **93 alertes, dont 10 en cours** (8 `warning`, 2 `info`) et 83 résolues.
Horaires de l'usine (`site.hours`) : lundi-vendredi 04:00-22:00, samedi 04:00-14:00, dimanche fermé ; fermetures 11/11, 25/12, 01/01 (les `closed_dates` du simulateur).

| Règle | En cours le 18/11 à 12 h | Résolues (historique) |
|---|---|---|
| `no_data` | **2** : `tableau_elec>osmoseur:elec` et `osmoseur>egout:eau_sale`, depuis le 18/11 08:00 (UC-28, 4 h à 12 h) | **18** : coupure globale du 23/10 14:00-18:00 (UC-27, un seul épisode par flux) |
| `off_hours_consumption` | **1** : `tableau_elec>premousseur:elec`, depuis le 17/11 22:00 (UC-35) | 10 : formeuse du 09/11 22:00, **78 h** (UC-06 : une seule alerte pour les quatre nuits, le jour férié 11/11 est neutre) ; compresseur 13/11 22:00 (fuite, UC-07) ; air de la formeuse (estimé) ; eau de ville chaque dimanche matin (relevé hebdomadaire réparti, voir « limites ») |
| `abnormal_high` | **1** : `tableau_elec>premousseur:elec`, depuis le 18/11 09:00 (UC-35) | 31 : compresseur 13/11 21:00 (+12 h) et 14/11 14:00 (+16 h) (UC-07), formeuse 09/11-12/11 (UC-06), mazout, eau osmosée et électricité de la chaudière le 31/10 14:00 (UC-03, 39 h), eau douce (UC-21, capteur encrassé), eau de pluie (part de pluie tirée selon la météo) |
| `max_exceeded` | **1** : `tableau_elec>premousseur:elec`, depuis le 18/11 04:00 (max 17 kWh/h, 7 h, UC-35) | 6 : compresseur (max 37) 13/11 12:00 (4 h), 14/11 08:00, 16/11 10:00 (UC-07) ; mazout de la chaudière (max 60 L/h) les lundis 28/09, 05/10, 19/10 (pic de remise en température, UC-29) |
| `stock_low` | **1** : silo de billes brutes 13,5 % < 15 % depuis le 18/11 10:00 (UC-17). La citerne (seuil `low_pct: 20`) passe sous les 20 % **à 12 h** : 2 048 L à 11 h, 1 923 L à 12 h (UC-14), l'alerte s'ouvre donc à 12 h 00 (visible à partir de 13 h) | 10 dont **2 `critical`** : silo 13/10 07:00 (5,8 %) et **30/10 15:00 -> 31/10 09:00 (6,1 % : 731 kg, UC-16)** ; citerne 06/10 et 03/11 (avant le plein) |
| `source_fallback` | **2** (`info`) : `reseau_elec>tableau_elec:elec` depuis le 17/11 14:00 (UC-19), `eau_ville>adoucisseur:eau_brute` depuis le 09/11 08:00 (UC-25) | 7 : UC-20 (13/11 09:00, 5 h ; chaudière 12/11 09:00, 6 h), UC-27 (23/10) |
| `source_drift` | **2** : chaudière (+19 %) et air du prémousseur (+21 %) (UC-22) ; début = heure de construction de la base | 1 : eau douce 05/11 08:00 -> 14/11 09:00, 217 h (UC-21) |

À 20 h le 18/11 : la pompe à vide (UC-35) est toujours là mais `max_exceeded` est résolu (le prémousseur est à l'arrêt) ; la citerne est sous son seuil (1 923 L).
Après la dernière heure de l'incident (le 18/11 à 22 h), tout ce qui est lié à UC-35 se résout (clear_hours = 2). Une base reconstruite plus tard (par exemple le 21/11) n'a plus que les alertes
de sources (UC-19, UC-22, UC-25) : voir §4 sur la dépendance à l'heure de construction.

Limites connues de la démo (pas des défauts du moteur) : (1) l'eau de ville est alimentée par un relevé d'index hebdomadaire réparti sur les heures (qualité « estimée »), d'où une petite consommation
le dimanche matin qui déclenche chaque semaine « hors ouverture » ; (2) l'air de la formeuse est estimé à partir de l'électricité de la formeuse (voir §8) : il reprend donc l'alerte de UC-06.
Les flux jamais mesurés ne déclenchent pas `no_data` (pas de première valeur), et un flux calculé (pertes, livraisons) n'est jamais évalué.

Modifications de configuration pour ces cas : `site.hours` / `site.closures`, `low_pct: 20` sur la citerne, `max: 60` sur le mazout de la chaudière (était 15, ce qui levait 998 alertes), `max: 17` sur l'électricité
du prémousseur, `usage: transit` sur `injection_pv` (le surplus injecté n'est pas consommé : sans cela, chaque dimanche ensoleillé levait « consommation anormalement haute »).

