# NOTES_D : écran « Couches », mode « Par machine » (Sankey)

Flux D. `README.md` et `CLAUDE.md` n'ont PAS été modifiés : le texte à y reporter est en dernière section.

## 1. Ce qui a changé

L'écran Couches a deux modes, choisis par un sélecteur « Vue » : **Par ressource** (existant, inchangé) et **Par machine** (nouveau).
Par machine : un Sankey ECharts à trois colonnes. À gauche, les entités d'origine (Input) ; au centre, la machine ; à droite, les
destinations (Output, pertes comprises). Un tableau « Totaux sur la période » (colonnes Input | Output | Total | Part du sens | Valeur)
donne les mêmes flux sous forme accessible, avec export CSV.

### Backend
- `GET /api/v1/entities/{code}/flows?from&to&scenario[&format=csv]` (`routes_graph.py`, donc déjà dans la boucle `data_read`).
  404 si l'entité est inconnue, 422 si `format` est invalide. Une période sans mesure, ou une usine à l'arrêt, renvoie `rows: []` (pas une erreur).
- `queries.py` : `ENTITY_FLOWS_COLUMNS`, `assemble_entity_flows` (pure, testée sans base), `entity_flow_rows` (SQL).
- Tests : `backend/tests/test_entity_flows.py` (6, purs) et 5 tests ajoutés à `test_api.py` (cohérence avec `/balance` et les coûts, tableau
  électrique fermé + injection solaire en revenu, scénario qui change les euros et pas les quantités, usine arrêtée / période vide, CSV).

### Frontend (`frontend/src/`)
- `features/layers/buildSankey.ts` : modèle PUR (testé) ; générique (nœuds `in:`/`out:`/`center`), prêt pour un Sankey multi-niveaux.
- `features/layers/sankeyOption.ts` (option ECharts : dimensions, hachures, étiquettes), `MachineSankey.tsx` (canvas + infobulle React),
  `MachineView.tsx` (note d'échelle, légende, tableau, états vides), `entityOptions.ts` (liste groupée par zone, entité par défaut),
  `LayersView.tsx` (sélecteur de vue, liste des machines ; les réglages propres au mode par ressource sont masqués en mode machine).
- `api/types.ts`, `api/queries.ts` (`useEntityFlows`, `useSeries` accepte `enabled`), `state/storage.ts` + `state/filters.tsx` (`layersView`,
  `layersEntity`), `i18n/{en,fr,it}.ts` (clés `layers.view*`, `layers.machine`, `sankey.*`), `styles.css` (section `.sk-*`).
- Tests : `sankey.test.ts` (24) + 4 tests de migration dans `storage.test.ts`.

## 2. Contrat de l'API

`GET /entities/{code}/flows?from=2026-10-19&to=2026-10-26&scenario=actual` (from inclus, to exclu, dates locales) renvoie
`{ entity (+names), period, scenario, hours, rows }`. Chaque ligne = un flux touchant l'entité qui a au moins une mesure dans la période :
`flow_code, direction ('in' si le flux ARRIVE sur l'entité, sinon 'out'), from_entity, from_name, to_entity, to_name (+ from_names/to_names),
resource, unit, is_loss, total, hours, cost, unit_price_avg, uncosted_hours`.
Tri : entrées d'abord, pertes en dernier, puis ressource, puis code. `cost` / `unit_price_avg` ne sont renseignés que pour les ressources
`valuation = 'tariff'` (électricité) ; `cost` est signé comme `v_flow_cost_by_scenario` (une injection solaire est un revenu, donc négatif) ;
`uncosted_hours` = heures sans prix (marché manquant), champ ajouté par rapport à la demande pour ne pas afficher un montant faussement complet.
CSV : `{code}_flux.csv`, séparateur `;`, UTF-8 avec BOM, noms en anglais (limite connue : pas de colonne par langue).

## 3. Décisions

- **Échelle par ressource** : pour une ressource et une machine, `échelle = max(total Input, total Output)` ; le plus gros côté vaut 100. Les
  épaisseurs de deux ressources ne se comparent donc pas (note discrète traduite + bulle d'explication). Sur le Sankey, une quantité très
  faible (dimanche, veille) peut paraître aussi épaisse qu'une grosse journée : c'est voulu.
- L'échelle est calculée sur TOUS les flux, avant les filtres Zones/Machines/Pertes : décocher un voisin ne grossit pas les autres.
- Plancher d'épaisseur (`MIN_VALUE = 2` sur 100) pour qu'un flux non nul reste visible. Les flux de total nul sont omis du diagramme
  mais gardés dans le tableau.
- La machine centrale est toujours affichée, même si le filtre la masque. Si tout est masqué : état vide « filtré » (message explicite).
- États vides traduits distincts : aucune donnée sur la période (`noData`), usine à l'arrêt (`stopped`, flux à total nul), tout masqué par
  les filtres (`filtered`), aucune machine sélectionnable.
- Pertes : nœud de destination hachuré à contour pointillé, lien rayé de la couleur de la ressource (motif canvas), légende « Perte (hachuré) ».
  Sous 7 px d'épaisseur le lien devient un trait plein (les rayures ne se liraient plus).
- Infobulle React (pas celle d'ECharts) : ressource (icône + nom), de / vers, quantité + unité + heures, part du total Input ou Output de la
  ressource, euros et prix moyen si la ressource est valorisée au tarif. Au toucher : reste affichée jusqu'au prochain toucher.
- Un nœud voisin sélectionnable (machine, stock, distribution) recentre le diagramme au clic ou au toucher ; sources et puits ne le sont pas.
  La liste déroulante des machines est groupée par zone (chemin `Zone › Sous-zone`) ; l'entité par défaut est la première machine.
- Quantité écrite sur un lien seulement si le lien est assez épais ET assez long pour la porter ; sinon survol / toucher / tableau.
- `layoutIterations: 0` : on garde l'ordre voulu des nœuds (familles de ressources, pertes en bas) plutôt que celui d'ECharts.
- Persistance : `flowmon.filters.v2` étendu de façon additive (`layersView`, `layersEntity`) ; la lecture de l'ancienne clé `v1` les remet
  à `resource` / `null`. Liens profonds : `#/couches?entity=chaudiere` ouvre le mode machine, `#/couches?resource=elec` le mode ressource. Le hash
  n'est lu qu'à l'ouverture de l'écran (comme `?resource=` avant) : il n'est pas réécrit quand on recentre.

## 4. Vérification

- `pytest` : 252 passés (241 avant, +11 nouveaux). `tsc --noEmit` : propre. `vitest` : 118 passés (90 avant, +28). `vite build` : OK.
- Navigateur (Playwright, chromium) : matrice 60 captures = 5 machines (Chaudière, Prémousseur, Silos de stockage, Tableau électrique,
  Compresseur) x clair/sombre x en/fr/it x ordinateur 1360 px / téléphone 390 px (dpr 2, tactile), semaine du 19 au 25 oct. 2026.
  Contrôles automatiques : aucune erreur console (hors 403 des polices, voir limites), pas de défilement horizontal de la page, canvas peint, tableau non vide.
  Plusieurs captures LUES (clair, sombre, trois langues, ordinateur et téléphone) ; corrections faites après lecture : en-tête de colonnes
  tronqué sur téléphone en italien, étiquettes qui mordaient sur les nœuds, bloc rose démesuré du silo, lien de perte fin qui paraissait blanc en sombre.
- Interactions vérifiées dans le navigateur : filtres Zones/Machines et Pertes via l'interface, persistance après rechargement, états vides,
  bulle d'aide de l'échelle (survol, clic, Échap), infobulle de lien au toucher, toucher dans le vide (ferme), toucher d'un nœud voisin
  (recentre), clic d'un nom dans le tableau (recentre), changement de langue en restant sur le Sankey, téléchargement du CSV (BOM, 8 lignes
  pour le tableau électrique), lien profond `?resource=` (mode par ressource inchangé).

## 5. Limites et points ouverts

- Le canvas n'est pas navigable au clavier : l'alternative accessible est le tableau (même contenu, avec boutons de recentrage).
- Les 403 de la console sont les fichiers de polices (artefact du bac à sable) ; la police de repli est utilisée, les largeurs de texte sont
  remesurées quand `document.fonts.ready` se résout.
- Traductions italiennes à faire valider par un italophone (ex. « Livelli », « Per macchina », « Lo spessore non è confrontabile... »).
- Étiquettes de quantité masquées sur les liens fins ou courts (téléphone : le plus gros lien d'un tableau électrique n'en a parfois pas) :
  la valeur est dans l'infobulle et le tableau.
- Colonnes CSV en anglais uniquement. Les euros ne suivent pas encore le bouton euros global (hors périmètre : toujours affichés quand valorisés).
- Hors périmètre, noté sans corriger : l'écran Usine n'a pas de lien vers le Sankey d'une machine (idée : bouton dans `DetailPanel`) ;
  Sankey multi-niveaux (le modèle est générique, pas l'interface) ; saisie des dates en format de la locale du navigateur (`mm/dd/yyyy` en en-US).
- Incident d'environnement : le serveur PostgreSQL partagé (port 55432) était arrêté en cours de session ; relancé avec
  `runuser -u claude -- /usr/lib/postgresql/16/bin/pg_ctl -D /home/claude/.cache/pgtest/data -o "-p 55432 -k /tmp" start` (il sert aussi les autres flux).

## 6. Texte à reporter

### README.md
- Tableau des routes, ligne « 2. Machine » : ajouter `/entities/{code}/flows` (entrées et sorties d'une entité sur une période, par flux ; `?format=csv`).
- Ligne de test (l. 42) : remplacer les comptes par « 252 tests pytest (dont 11 pour les flux d'une entité) » ; ligne 161 : « `npm test` (118 tests) ».
- Section Couches (l. 123) : ajouter : « Deux modes : **Par ressource** (graphe empilé) et **Par machine** (Sankey : Input à gauche, machine au
  centre, Output à droite, pertes hachurées ; l'épaisseur est normalisée par ressource, donc non comparable entre ressources ; survol = quantité,
  part, euros ; clic sur un voisin = recentrage ; tableau et CSV équivalents). Lien direct : `#/couches?entity=chaudiere`. »

### CLAUDE.md
- Dans « Front » : « Écran Couches : mode `Par machine` = Sankey ECharts (`features/layers/buildSankey.ts` pur, `sankeyOption.ts`, `MachineSankey.tsx`,
  `MachineView.tsx`), alimenté par `GET /entities/{code}/flows`. Épaisseur normalisée PAR RESOURCE (max(total Input, total Output) = 100, plancher 2),
  calculée avant les filtres ; ne jamais la comparer entre ressources. Pertes = hachures. `layoutIterations: 0` pour garder l'ordre des nœuds. »
- « Filtres mémorisés dans `flowmon.filters.v2` : + `layersView` (`resource` | `machine`) et `layersEntity` (additifs ; `v1` les réinitialise). »
- « Reste côté front : retirer « Sankey » de la liste (fait) ; idées : lien depuis le panneau de détail de l'usine, Sankey multi-niveaux. »
- « 252 tests pytest, 118 tests vitest. »
