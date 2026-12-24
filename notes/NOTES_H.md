# NOTES_H : sources de valeur d'un flux (capteurs, estimations, relevés manuels)

Demande (Victor, 18/11/2026) : plusieurs valeurs possibles pour chaque flux (une ou plusieurs ESTIMATIONS calculées différemment, plusieurs CAPTEURS par
flux), comparables entre elles, avec bascule AUTOMATIQUE (et événement d'alerte) quand un capteur n'a plus de valeur. Les deux séries (capteur et
estimation) serviront plus tard aux alertes (écarts). Décisions : bascule auto avec alerte ; plusieurs estimations actives en parallèle (une seule sert
de référence) ; méthodes : débit fixe, ratio d'un autre flux, puissance nominale x heures de marche, profil horaire type ; plus les relevés manuels.

Ce document est LE CONTRAT : tout agent le suit à la lettre (noms, champs, signatures). Un écart nécessaire = le signaler dans son rapport final.

## 1. Principe

- Un flux SANS source se comporte exactement comme avant : mesures écrites directement dans `measurement`. Rien ne change pour lui.
- Un flux AVEC sources (`flow_source`) : chaque source écrit SA série dans `flow_source_value` ; la valeur de RÉFÉRENCE de chaque heure est écrite dans
  `measurement` (avec `source_id`). Toutes les vues, tous les écrans et tous les coûts continuent de lire `measurement` : aucune vue ne change.
- Une ligne de `measurement` avec `source_id IS NULL` (mesure directe, d'avant) n'est JAMAIS écrasée par le résolveur.
- Schéma : `db/migrations/014_value_sources.sql` = `db/schema.sql` SECTION 8 (déjà écrits, ne pas les modifier sans prévenir).
  Tables : `flow_source`, `flow_source_value`, `flow_source_reading` (index de compteur saisis à la main), `flow_source_event` ; colonne `measurement.source_id`.

## 2. Valeur de référence (heure `ts`, un flux)

1. Candidates : sources du flux de statut `active`, valides à `ts` (`valid_from <= ts < valid_to`, bornes NULL = ouvertes), triées par `priority` croissante puis `source_id`.
   (`planned`, `faulty`, `retired` ne fournissent jamais de valeur.)
2. Une source est UTILISABLE à `ts` si elle a une ligne `flow_source_value` à `ts` de qualité < 2.
3. Référence = première candidate utilisable. `measurement(flow, ts)` := quantité de cette source, `source_id`, et
   - `quality` = 0 pour un capteur ou une valeur manuelle directe ; 1 pour une estimation ou une valeur répartie depuis un index (= « estimée ») ;
   - `origin` = `'sensor'` (capteur ; `'simulated'` si le protocole du capteur est `simulated`), `'manual'` (manuel), `'computed'` (estimation).
4. **Délai de grâce** : une valeur de CAPTEUR (ou manuelle) attendue pour l'heure `ts` peut arriver jusqu'à `ts + 1 h + stale_after_hours`. Avant cette échéance
   (`now` < échéance) l'heure reste SANS ligne `measurement` (en attente) ; après, la source suivante prend le relais (bascule). Les estimations n'attendent pas.
5. Si plus aucune source n'est utilisable après l'échéance : pas de ligne `measurement` pour cette heure (trou, comme aujourd'hui).
6. Quand une source prioritaire fournit enfin une valeur (retardataire), le résolveur (rejoué sur la fenêtre) REMPLACE la ligne de repli.
7. **Événements** (`flow_source_event`, kind `fallback`) : quand la source la plus prioritaire des candidates (de type capteur/manuel) n'est pas utilisable à `ts`
   (échéance dépassée) et qu'une autre la remplace, un événement est ouvert (`started_at` = première heure concernée, `detail = {"fallback_to": "<code>"}`) ; il est fermé
   (`ended_at` = première heure où elle refournit une valeur) quand elle redevient utilisable. Un seul événement ouvert par (flux, source). Idempotent.
8. Les sources sont résolues flux par flux dans l'ordre des DÉPENDANCES : une estimation `flow_ratio` / `nominal_power` lit la valeur de référence d'un AUTRE flux
   (`measurement`), qui doit donc être résolue avant (la validation interdit les cycles).

## 3. Module `backend/flowmon/sources.py` (agent backend-core) : signatures figées

```python
def refresh_estimates(conn, start, end, flow_codes=None) -> int          # calcule les estimations de [start, end[ (heures UTC pleines) -> flow_source_value (origin 'computed', quality 1) ; retourne le nb de lignes
def refresh_manual(conn, source_code: str) -> int                         # (re)répartit les relevés d'index d'une source manuelle -> flow_source_value (origin 'manual', quality 1)
def resolve(conn, start, end, now=None, flow_codes=None) -> dict          # écrit measurement (référence) + événements sur [start, end[ ; now=None -> heure courante ; retourne {"written": n, "events_opened": n, "events_closed": n}
def refresh_all(conn, start, end, now=None, flow_codes=None) -> dict      # refresh_estimates + manuels + resolve, dans le bon ordre (une transaction par appel appelant) : le point d'entrée du simulateur et de l'API
def source_flow_codes(conn) -> list[str]                                  # flux ayant au moins une source non retirée, dans l'ordre de résolution (dépendances d'abord)
def value_sources_config_errors(cfg) -> list[str]                         # (utilisé par config.validate) erreurs de la section `sources:` des flux
```
Toutes les fonctions sont IDEMPOTENTES (rejouables sur la même fenêtre) et travaillent en `INSERT ... ON CONFLICT DO UPDATE`. Heures = débuts d'heure `timestamptz`; le fuseau du site
sert pour « jour de semaine », « heure locale » (profils, horaires).

## 4. Méthodes d'estimation (`flow_source.method` + `params` JSONB)

Toutes les quantités sont dans l'unité de la ressource PAR HEURE. Une estimation n'invente rien : sans entrée nécessaire (autre flux sans valeur à `ts`), elle ne produit PAS de ligne.

| method | params | valeur à l'heure ts |
|---|---|---|
| `fixed_rate` | `quantity_per_hour` (nombre >= 0), `schedule` (facultatif, liste de `{days: [1..7], from: 0..24, to: 0..24}`, ISO : 1 = lundi, heures locales du site ; absent = toujours) | `quantity_per_hour` si `ts` (heure locale) est dans une plage, sinon 0 |
| `flow_ratio` | `flow` (code d'un AUTRE flux), `ratio` (>= 0), `offset_per_hour` (facultatif, défaut 0) | `ratio` x référence(`flow`, ts) + `offset_per_hour` |
| `nominal_power` | `power_per_hour` (>= 0, débit à pleine charge), `running_flow` (code d'un autre flux), `running_threshold` (défaut 0 : « en marche » si référence(running_flow, ts) > seuil), `load` (0..1, défaut 1), `idle_per_hour` (défaut 0) | `power_per_hour` x `load` si en marche, sinon `idle_per_hour` |
| `hourly_profile` | `weekday`: 24 poids >= 0, `weekend`: 24 poids >= 0 (samedi, dimanche), puis SOIT `total_per_day` (quantité par jour local), SOIT `anchor` (code d'une source manuelle du MÊME flux : le total journalier vient de ses relevés, voir ci-dessous) | `total` du jour x poids[heure locale] / somme des poids du type de jour (somme > 0 exigée) |

**Source manuelle** (`kind = 'manual'`, `params`: `distribute`: `"flat"` (défaut) ou `"profile"` avec `weekday` / `weekend` comme ci-dessus). Les relevés (`flow_source_reading`, index CUMULÉ du compteur) sont
convertis par `refresh_manual` : la consommation entre deux relevés consécutifs (différence d'index, jamais négative ; une baisse d'index = remise à zéro du compteur : l'intervalle est ignoré) est répartie sur les heures de
l'intervalle (à parts égales, ou selon le profil). Qualité 1, origin `manual`. Avant le premier relevé : rien. Après le dernier : rien (en attente du prochain relevé).
Pour `hourly_profile` avec `anchor` : total par jour local = consommation moyenne par jour de l'intervalle de relevés qui couvre ce jour ; après le dernier relevé, on garde la dernière moyenne ; avant le premier : rien.

**Capteur** (`kind = 'sensor'`) : ses valeurs viennent du terrain (plus tard : protocoles) ou, dans la démo, du simulateur (`origin 'simulated'`). `sensor_id` pointe la ligne `sensor` (matériel). Plusieurs capteurs par flux possibles.

## 5. Configuration YAML (fichier d'usine) : `sources:` d'un flux

```yaml
flows:
  - from: compresseur
    to: reseau_air
    resource: air
    sources:                                   # liste ORDONNÉE : par défaut priority = rang (1, 2, 3...) ; une priority explicite l'emporte
      - { code: cpt_air_1, kind: sensor, protocol: modbus, model: "Débitmètre air", status: installed, stale_after_hours: 3,
          name: { en: "Air flow meter", fr: "Débitmètre d'air", it: "Misuratore d'aria" } }
      - { code: est_air_nominal, kind: estimate, method: nominal_power, name: "Puissance nominale",
          params: { power_per_hour: 120, running_flow: elec_compresseur, running_threshold: 1 } }
      - { code: est_air_profil, kind: estimate, method: hourly_profile, status: active,
          params: { weekday: [0,0,0,0,0,0,1,3,4,4,4,4,3,4,4,4,3,1,0,0,0,0,0,0], weekend: [0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0], total_per_day: 2400 } }
      - { code: rel_air_index, kind: manual, params: { distribute: flat } }
```
Champs d'une source : `code` (obligatoire, unique dans toute l'usine ET différent des codes de capteurs de `sensor:`), `kind` (sensor|estimate|manual), `name` (texte ou {en,fr,it} ; affiché pour un capteur seulement, les autres noms sont déduits : `source_names.py`), `priority`,
`status` (défaut `active` ; un capteur `status: planned`/`installed`... : pour kind sensor, `status` du YAML est celui du MATÉRIEL (`sensor.status` : planned|installed|simulated|faulty|removed) ; la source est `active` si le matériel est
`installed`/`simulated`, `planned` si `planned`, `faulty` si `faulty`, `retired` si `removed`), `valid_from`/`valid_to` (dates ISO, fuseau du site), `stale_after_hours` (défaut 3),
capteur : `protocol` (obligatoire), `model`, `connection` ; estimation : `method` + `params` ; manuel : `params` facultatifs.
Le raccourci historique `sensor:` d'un flux est CONSERVÉ tel quel (remplit seulement la table `sensor`, ne crée AUCUNE source). Une même usine peut mélanger.
Un flux `mode: computed` ne peut PAS avoir de `sources` (erreur de validation). Cycles de dépendance (`flow_ratio` / `nominal_power` / `running_flow` / `anchor`) : erreur.
Chargement (`loader.py`) : les sources `origin 'file'` sont créées / mises à jour ; celles qui ne sont plus dans le fichier passent en `retired` (leurs valeurs restent) ; celles créées dans l'application (`origin 'app'`) ne sont JAMAIS touchées.
Retrait d'un `sensor_id` : le capteur d'une source `sensor` est créé / mis à jour dans la table `sensor` (code = code de la source).

## 6. API (`backend/flowmon/api/routes_sources.py`, agent backend-api)

Lecture : `data.read` (routeur `router`, dans la boucle `data_read` de `app.py`). Écriture : `config.edit` (routeur `edit_router`, dans le dernier tuple). Aucun euro dans ces routes.
Dates `from` / `to` comme les autres routes (voir `period_params`), heure LOCALE du site en sortie (`local_iso`). Textes traduits comme ailleurs (`names`).

| Route | Rôle |
|---|---|
| `GET /flows/{code}/sources?from&to` | `FlowSourcesResponse` (voir `frontend/src/api/types.ts`) : sources ordonnées par priorité, `state` calculé, `stats` sur la période, `reference_shares`, événements du flux sur la période |
| `GET /flows/{code}/sources/series?from&to&granularity=hour\|day` | `FlowSourcesSeriesResponse` : série de la référence + de chaque source (pour comparer) ; `day` = somme par jour local |
| `POST /flows/{code}/sources` | crée une source `origin 'app'` (`SourceInput`) ; 201 + la source ; recalcule (`refresh_all`) sur la plage de données ; kind `sensor` : crée aussi le matériel |
| `PUT /sources/{code}` | modifie (champs absents inchangés ; une source `origin 'file'` modifiée dans l'application devient `origin 'app'`), recalcule |
| `DELETE /sources/{code}` | `status = 'retired'` (jamais de suppression de valeurs), recalcule |
| `PUT /flows/{code}/sources/order` | corps `{"codes": [...]}` : toutes les sources actives/planifiées du flux dans le nouvel ordre -> priorités 1..n, recalcule |
| `GET /sources/{code}/readings` / `POST /sources/{code}/readings` (`{ts, index_value}`) / `DELETE /sources/{code}/readings/{id}` | relevés d'index (kind manual seulement, sinon 422) ; `refresh_manual` + `resolve` après chaque écriture |
| `GET /sources/events?open=true&from&to` | `SourceEvent[]` (`open=true` : seulement les événements en cours) |
| `GET /coverage?from&to` | `CoverageResponse` : parts mesurée / estimée de la quantité de référence (par ressource aussi) |

Erreurs : même forme que les autres routes d'édition (`ApiError` : code stable + message). 404 flux/source inconnus ; 422 paramètres invalides (mêmes règles que la validation YAML : `value_sources_config_errors`).

**Provenance dans les routes existantes** (tous optionnels, défaut 0 / null, jamais d'erreur si la table est vide) :
- `GET /graph` : par flux `estimated_share` (0..1 = quantité de l'heure / de la période avec `quality = 1` ÷ quantité totale ; pour une heure : 0 ou 1 par flux) et `source_kind` (`sensor|estimate|manual|mixed|null` : type de la source de référence ; null = flux sans source) ;
- `GET /entities/{code}/flows` : `estimated_share` par ligne ; `GET /series`, `GET /entities/{code}/series` : `estimated_share` par flux ;
- `GET /costs/bill` (par ligne + `meta.estimated_share`) : `estimated_share` = part du MONTANT (valeur absolue de `cost`) dont la quantité est de qualité 1.

## 7. Frontend

- Types partagés : `frontend/src/api/types.ts` (déjà écrits : `FlowSource`, `FlowSourcesResponse`, `SourceInput`, `CoverageResponse`, champs `estimated_share` / `source_kind`). Ajouter un type = à la FIN du fichier, sans toucher aux autres.
- **Affichage de la provenance** (agent frontend-display) : un flux estimé se reconnaît à `≈` devant la valeur et à un trait en POINTILLÉS dans le diagramme d'usine ; `estimated_share` entre 0 et 1 = « mixte » (≈ + pointillés fins) ; sous un total en euros : « dont 18 % estimé » ; infobulles et tableaux de Couches : colonne / ligne « Source » ;
  bandeau « taux de couverture mesurée » (Coûts) via `GET /coverage` ; libellé du mode dans le panneau de détail (`panel.measure`) : Mesurée / Estimée / Mixte / Calculée (bilan) selon `source_kind` puis `mode`.
- **Gestion des sources** (agent frontend-manage) : composant `SourcesSection` (`features/sources/SourcesSection.tsx`, déjà branché dans `DetailPanel.tsx` sous le tableau d'un flux : NE PAS retoucher ce branchement) : liste des sources (badge Capteur / Estimation / Manuel,
  état, priorité modifiable par monter / descendre, dernière valeur, écart à la référence en %), alerte visible si un événement `fallback` est en cours, bouton « Ajouter une source » (dialogue par type : capteur ; estimation avec les 4 méthodes et leurs champs ; manuel + saisie des relevés d'index), modification, retrait.
  Visible par tous en lecture ; édition seulement avec `canEditConfig` (voir `auth/model.ts`).
- i18n : clés des 3 langues (en, fr, it) ajoutées avec `/home/claude/ws/scratch/i18n_add.py` (verrou de fichier : plusieurs agents écrivent en parallèle). Préfixes réservés : `prov.*` (affichage), `sources.*` (gestion). Tests i18n existants : toutes les clés présentes dans les 3 langues ET utilisées.
- CSS : ajouter à la FIN de `styles.css` avec `flock /tmp/css.lock sh -c "cat >> ..."` ; préfixes de classes `prov-` (affichage) et `src-` (gestion).

## 8. Répartition des fichiers (aucun fichier en commun, sauf indication)

| Agent | Possède |
|---|---|
| backend-core | `backend/flowmon/sources.py` (nouveau), `config.py` (section sources + validation), `loader.py` (sources + capteurs), `backend/tests/test_sources.py` (nouveau), tests de config des sources |
| backend-api | `backend/flowmon/api/routes_sources.py` (nouveau), `api/app.py` (enregistrement), `api/routes_graph.py`, `api/routes_costs.py`, `api/routes_analysis.py`, `api/queries.py` (provenance), `api/auth_deps.py` si besoin, tests `test_api_sources.py` (nouveau) + mises à jour de tests d'API |
| sim-demo | `backend/flowmon/simulator.py`, `live.py`, `config/usine_demo.yaml`, `config/usine_demo.simulation.yaml`, tests `test_simulator.py` / `test_live*.py`, `cli.py` |
| frontend-display | `frontend/src/features/factory/*` (sauf la ligne de branchement de `SourcesSection`), `features/costs/*`, `features/layers/*`, `components/Provenance.tsx` + `lib/provenance.ts` (nouveaux) |
| frontend-manage | `frontend/src/features/sources/*` (nouveau), `frontend/src/api/` (hooks `useFlowSources`... dans `api/sources.ts`, nouveau) |
| Victor / orchestrateur | schéma, types partagés, contrat, intégration, docs (`CLAUDE.md`, ce fichier), vérification navigateur |

## 9. Environnement de travail (chaque agent)

- Backend : `cd /home/claude/ws/INT2/backend`, tests avec `TEST_DATABASE_URL` PROPRE À L'AGENT (la base est VIDÉE à chaque test : ne jamais partager) :
  backend-core `postgresql://claude@/flowmon_int2_a_test?host=/home/claude/.cache/pgtest&port=55432` ; backend-api `..._b_test` ; sim-demo `..._c_test` (même hôte et port). PostgreSQL tourne déjà (port 55432).
  `python -m pytest -q tests/...` ; les tests de l'agent doivent rester verts avec l'ensemble de la suite à la fin (les autres agents modifient d'autres fichiers en parallèle : un échec dans un fichier qui n'est pas le tien est à signaler, pas à corriger).
- Frontend : `cd /home/claude/ws/INT2/frontend` ; `npx tsc --noEmit -p .` ; `npx vitest run` ; `npm run build`. Pas de navigateur (l'orchestrateur vérifie à l'intégration). Textes en français dans les commentaires et tests (comme le reste du dépôt), noms de code en anglais.
- Conventions : fins de ligne LF ; ne rien inventer (une valeur inconnue = absente, jamais zéro) ; secrets jamais dans le dépôt ; pas de commit ni de push.

## 10. Réalisé (18/11/2026) : écarts au contrat, décisions, points ouverts

Livré : `backend/flowmon/sources.py`, validation et chargement YAML, routes `routes_sources.py` + provenance dans graphe / séries / coûts, `/coverage`, démo (5 flux à sources, pannes simulées), simulateur et simulation en continu,
affichage de la provenance (≈, pointillés, « dont x % estimé », bandeau de couverture) et section « Sources » du détail d'un flux. Suites : 527 tests backend, 450 frontend ; `resolve()` sur 35 flux x 90 jours : < 1 s.

Écarts et précisions retenus :
- `hourly_profile` : au moins un des deux profils (semaine, week-end) non nul (le week-end peut être à zéro) ; avec `anchor`, le total journalier est choisi heure par heure selon l'intervalle de relevés qui couvre l'heure.
- Une source prioritaire (capteur / manuelle) encore dans son délai de grâce bloque les suivantes : l'heure reste « en attente » (pas de ligne) jusqu'à l'échéance. Conséquence : l'instant présent (`latest_complete_hour`) peut être en retard de `stale_after_hours` sur l'heure écrite.
- `latest_complete_hour` ne laisse de côté que les lignes `computed` des flux `mode: computed` (livraisons de citerne) : les estimations comptent.
- `/coverage` : la part globale est la MOYENNE à poids égal des parts par ressource (les unités ne s'additionnent pas) ; elle diffère donc du « dont x % estimé » de la facture, pondéré par les euros.
- `DELETE /sources/{code}` met la source en `retired` : ce n'est pas un historique figé. Toute réécriture ultérieure de la plage (modification d'une autre source, relevé...) recalcule les anciennes heures SANS elle. Pour clore une source en gardant l'historique : lui donner une date de fin (`valid_to`).
- Dates de validité saisies dans l'application : `AAAA-MM-JJ` (comme le fichier d'usine), fuseau du site. Code de source déjà pris : 422 (pas 409). Erreurs de validation : `{"errors": [...], "code": "source_invalid"}`.
- Démo : les capteurs simulés ont `protocol: simulated` (la référence porte alors `origin 'simulated'`) ; avec du vrai matériel, mettre le vrai protocole. Aucun flux de la citerne ni des silos n'a de source (leurs niveaux sont calculés sur des mesures directes).
- Démo : une panne sans fin du capteur principal de `reseau_elec>tableau_elec:elec` (depuis le 17/11 14 h) laisse en permanence un événement de bascule ouvert ; la retirer de `usine_demo.simulation.yaml` (bloc `sensors:`) si la démo ne doit plus l'afficher. Le relevé manuel d'eau de ville ouvre et ferme un événement chaque semaine en simulation continue.
- Il faut `flowmon load-config` AVANT `serve` / `simulate` (sinon « Charge d'abord la configuration »). Une base existante reçoit la migration 014 automatiquement.
- Non testé : TimescaleDB en production sur des tranches déjà compressées (> 90 jours) pour les upserts de `measurement` / `flow_source_value` ; heure répétée du changement d'heure d'automne : tout est converti en UTC dans `sources.py`, à garder en tête pour tout nouveau code.
- Pas encore : « ≈ » dans la vue Couches par ressource et dans « Jour par jour » ; drag-and-drop des priorités (boutons monter / descendre seulement) ; détection de dérive (`flow_source_event.kind = 'drift'` réservé) et écran d'alertes ; permission dédiée pour saisir des relevés (aujourd'hui `config.edit`).

## 11. Flux J (18/11/2026) : détection de dérive + page « Flux » (configuration d'un flux en un seul endroit)

Décisions de Victor : « Oui on peut faire ça » (dérive) ; « Retravaille le flow de configuration des flux. Qu'en penses-tu d'une page dédiée ? » -> page dédiée retenue.

### 11.1 Dérive (backend)

- Schéma : migration 015 (`backend/flowmon/...` comme la 014) : colonne `flow_source.drift_tolerance_pct NUMERIC NULL` (NULL = défaut 15 ; `0` = contrôle désactivé pour cette source ; sinon 1..100). Champ YAML `drift_tolerance_pct` dans une source ; champ API `drift_tolerance_pct` (SourceInput, `FlowSource`, GET/POST/PUT) ; validé comme les autres paramètres (422 hors bornes).
- Règle (dans `sources.py`, appelée à la fin de `_resolve_flow`, même transaction, rejouable sans doublon) : pour un flux, la source « de comparaison » est la première source ACTIVE de type capteur ou manuelle qui a des valeurs (`flow_source_value`) sur la fenêtre. Toute AUTRE source active (estimation ou autre capteur) ayant des valeurs est comparée à elle sur les heures COMMUNES des dernières 24 h (fenêtre glissante se terminant à `now` arrondi à l'heure ; au moins 6 heures communes, sinon pas de verdict). Écart = |Σ autre − Σ comparaison| / Σ comparaison (Σ comparaison > 0 ; si 0 : écart 100 % dès que Σ autre > 0). Si écart > tolérance DE LA SOURCE COMPARÉE -> événement `drift` ouvert (un seul ouvert par (flux, source)) ; s'il revient dans la tolérance -> `ended_at` = heure courante. `detail` = `{"against": code de la source de comparaison, "gap_pct": écart signé en % (autre − comparaison), "tolerance_pct": ...}` mis à jour tant qu'il est ouvert. Pas de dérive pour une source `retired`/`planned`/`faulty`, ni quand la source de comparaison est elle-même en bascule (événement fallback ouvert). L'événement est rattaché à la source comparée (pas à la source de comparaison) mais le libellé reste neutre : « écart de X % entre A et B ».
- `GET /sources/events` et `GET /flows/{code}/sources` (`events`) : `SourceEvent` gagne `against: string | null`, `gap_pct: number | null`, `tolerance_pct: number | null` (null pour `fallback`). `kind` vaut déjà `'fallback' | 'drift'`.
- Démo : une dérive visible sur un flux (ex. biais plus fort du capteur de `tableau_elec>chaudiere:elec` par rapport à `nominal_power`) sans casser les tests existants ; les valeurs inconnues restent absentes.

### 11.2 Page Flux (API + frontend)

- Nouvelle route API `GET /flows/overview` (permission `data.read`, tous les flux ACTIFS) : liste de `{code, resource, from, to, from_name, to_name, loss, usage, max, description, mode ('measured'|'computed'), unit, sources_count, active_sources_count, reference_kind ('sensor'|'estimate'|'manual'|null), reference_source, estimated_share (7 derniers jours), open_events: {fallback: n, drift: n}, has_data: bool}` (noms résolus dans la langue, comme les autres routes). Aucune N+1 : requêtes agrégées.
- Nouvelle route `PATCH /flows/{code}` (permission `config.edit`, même mécanisme et mêmes erreurs que `PATCH /entities/{code}` : réécrit le fichier d'usine, recharge la base) : champs modifiables `usage`, `max` (null = enlever), `loss`, `description` ; le trajet (de / vers / ressource) ne change pas (il fait le code du flux). Réponse `SaveResult`. 404 flux inconnu, 422 valeurs invalides (mêmes règles que le formulaire : `max` > 0, pas de max pour `transit`...).
- Frontend : route `#/flux` (+ `#/flux?flow=<code>` ouvre la fiche), lien « Flux » dans la navigation (visible pour tous en lecture, édition avec `canEditConfig`). Dossier `frontend/src/features/flows/*`, `api/flows.ts`.
  - Tableau : colonnes Ressource, De → Vers, Usage / max, Valeur actuelle (pastille mesurée / estimée / manuelle / « aucune source »), Alertes (bascule, dérive) ; filtres ressource, texte, « sans source », « en alerte » ; tri ; bouton « Nouveau flux » (réservé config.edit).
  - Fiche d'un flux (panneau latéral ou page) en 3 étapes dans cet ordre : « Trajet » (ressource, de, vers, perte, usage + max, description ; trajet en lecture seule après création), « Valeur » (la section Sources EXISTANTE `SourcesSection` réutilisée, avec ajout guidé), « Contrôle » (tolérance de dérive par source, événements bascule / dérive en cours et récents). Création d'un flux = assistant : étape Trajet puis proposition immédiate d'ajouter une première source (capteur / estimation / relevé manuel / plus tard).
  - « Ajouter ▸ Flux » (AddMenu) ouvre l'assistant de la page Flux ; le crayon du panneau de détail d'un flux et le bouton « Configurer ce flux » y renvoient (`#/flux?flow=...`) ; `FlowForm` de `EditDialog` disparaît au profit de la page (la création depuis la fiche d'un équipement, `EntityForm`, ne change pas).
  - Tolérance : champ « Écart toléré (%) » dans `SourceDialog` (vide = défaut 15 %, 0 = pas de contrôle).
  - Dérive affichée : alerte dans `SourcesSection` (« Écart de X % entre A et B depuis le … ») et pastille dans le tableau.
- i18n en/fr/it via `scratch/i18n_add.py` ; CSS en fin de `styles.css` (`flock /tmp/css.lock`) préfixe `fx-` ; pas de commit.

### 11.3 Répartition

| Agent | Possède |
|---|---|
| backend-j | `sources.py` (dérive), `config.py` (champ + validation), `loader.py`, migration 015 + `schema.sql`, `api/routes_sources.py`, nouveau `api/routes_flows.py` (overview + PATCH), `config_edit.py`, `api/app.py`, config démo, tests backend ; types TS partagés `api/types.ts` (SEULEMENT les ajouts `SourceEvent`, `FlowSource.drift_tolerance_pct`, `SourceInput.drift_tolerance_pct`, `FlowOverview`) -> écrits en premier |
| frontend-j | `frontend/src/features/flows/*`, `api/flows.ts`, `state/route.ts`, `App.tsx`, `AddMenu.tsx`, `EditDialog.tsx` (retrait de FlowForm), `features/sources/*` (alerte dérive, champ tolérance), `DetailPanel.tsx` (bouton Configurer), i18n, CSS |

### 11.4 Réalisé (backend, agent backend-j, 18/11/2026) : écarts au contrat, décisions, points ouverts

Livré : migration `015_drift_tolerance.sql` (+ `schema.sql` section 8), détection de dérive (`sources.py::_sync_drift`, appelée en fin de `_resolve_flow`), champ `drift_tolerance_pct` (YAML, loader, validation, API), `against` / `gap_pct` / `tolerance_pct` dans `SourceEvent`,
`api/routes_flows.py` (`GET /flows/overview`, `PATCH /flows/{code}`), `config_edit.update_flow`, démo avec une dérive, types TS partagés. Suite : 582 tests backend verts avec base (259 sans base, le reste ignoré), `tsc` propre pour les ajouts de types.

Écarts et précisions retenus :
- **`started_at` / `ended_at` d'un événement de dérive** : ouvert à la DERNIÈRE heure complète (`now` arrondi - 1 h), fermé à `now` arrondi (`GREATEST(started_at, …)`). Ouvrir à `now` arrondi aurait placé l'événement APRÈS la fin des données : `_events` (`started_at < période.end`) l'aurait caché de la période par défaut jusqu'à l'heure suivante.
- **Compteurs de `resolve` / `refresh_all`** : `events_opened` / `events_closed` ne comptent QUE les bascules (compatibilité des tests existants, dont l'égalité stricte de `resolve()`) ; les événements de dérive sont écrits sans être comptés.
- **La dérive est un constat « maintenant »**, pas une série reconstituable : elle n'est évaluée que si la fenêtre recalculée touche les 24 dernières heures avant `now`. Rejouer un vieil historique (`simulate --days 90`, plage ancienne) ne crée, ne ferme ni ne modifie aucune dérive ; un lot d'un coup n'a donc pas les épisodes qu'un suivi heure par heure aurait vus passer. `test_live_db.py` (équivalence lot / heure par heure) compare les bascules seulement.
- **Règle précisée** : source de comparaison = première source ACTIVE (par priorité) de type capteur ou manuelle qui a des valeurs de qualité < 2, valides à l'heure, dans la fenêtre. Les « autres » sources comparées sont toutes les autres sources actives (estimations, autres capteurs, manuelles). La tolérance est celle de la source COMPARÉE (celle de la source de comparaison n'est jamais utilisée). `0` : source ignorée et événement ouvert fermé. Événement ouvert conservé tel quel quand la source a des valeurs mais moins de 6 heures communes ; fermé si elle n'a plus aucune valeur dans la fenêtre, si elle n'est plus active, si la source de comparaison passe en bascule (événement `fallback` ouvert) ou disparaît.
- **Valeurs** : `gap_pct` arrondi à 0,01, signé (autre - comparaison) ; `tolerance_pct` = tolérance appliquée (15 par défaut). Un seul événement ouvert par (flux, source) ; un doublon éventuel est refermé.
- **`drift_tolerance_pct`** : `NULL` en base = défaut ; API : `null` explicite en PUT = retour au défaut, absent = inchangé ; 0 ou nombre de 1 à 100 (décimaux acceptés, 0,5 refusé) ; erreur `source_invalid` (comme les autres paramètres) ; booléen / texte : 422 `validation_error`. Contrainte `CHECK` en base.
- **Types TS** : les champs ajoutés à `FlowSource` / `SourceEvent` / `SourceInput` sont `?:` (optionnels, `| null`) pour ne pas casser les fixtures de tests déjà écrites côté `features/sources` ; l'API les renvoie toujours. `FlowOverview` a en plus `from_names`, `to_names`, `descriptions` (traductions, comme `names` ailleurs). Pas de type de corps de PATCH (hors contrat).
- **`GET /flows/overview`** : 5 requêtes agrégées (nombre fixe, testé). `mode` : `computed` ou `measured` (un ancien `estimated` de la base sort `measured`). `estimated_share` et `reference_*` portent sur les 7 jours qui précèdent la FIN DES DONNÉES (pas `now`), `estimated_share` vaut 0 sans donnée ; `reference_kind` / `reference_source` = source de la dernière valeur du flux dans cette fenêtre, null pour une mesure directe (flux sans source) ou sans valeur. `sources_count` = sources non retirées. `open_events` compte tous les événements en cours, `has_data` = au moins une mesure en base. Ordre = `flow_id` (ordre du fichier à la création).
- **`PATCH /flows/{code}`** : corps `{usage?, max?, loss?, description?}` (absent = inchangé, `max: null` retire, `description: null` retire, `description` = texte ou `{en, fr, it}` pour ne pas perdre les traductions). Plus strict que le formulaire d'équipement, qui ignore en silence : un usage autre que `consumption` ou un maximum pour une perte, un maximum pour un flux en transit, `usage: null`, `loss: null` -> 422 `edit_invalid` ; passer en transit ou en perte retire le maximum existant ; champ inconnu (`from`, `to`, `resource`, `code`) -> 422 `validation_error` ; erreurs du fichier complet -> 422 `config_invalid` + `errors` ; flux absent du fichier -> 404 `not_found` ; sans fichier d'usine -> 409 `edit_disabled` ; sans `config.edit` -> 403. Réponse : `{code, file, warnings, deactivated, reactivated}`. Un maximum entier est écrit sans « .0 ». `config_edit._value` écrit maintenant une date (`valid_from: 2026-01-01` d'une source) : sans cela, modifier un flux à sources datées échouait.
- **Démo** : la dérive vient du PROFIL de la chaudière (`est_chaudiere_profil`, 115 kWh par jour au lieu de 90, environ +19 % face au compteur de `tableau_elec>chaudiere:elec`), et non d'un biais plus fort du capteur : `test_simulator.py` fixe son biais (-0,01) et `test_sources_demo.py` demande à l'estimation de puissance nominale de rester à ±10 % de la vérité. Une dérive ouverte en permanence sur ce flux ; la retirer = remettre `total_per_day: 90`. Tests de la démo adaptés : bande de l'estimation (≤ 1,35 pour ce profil), événements filtrés sur `kind = 'fallback'` (`test_sources_demo`, `test_live_db`, aide `events()` de `test_sources.py`).
- Environnement : le cluster PostgreSQL de test (`/home/claude/.cache/pgtest`, port 55432) était arrêté (socket périmé) ; il a été relancé tel quel avec `pg_ctl`. Le serveur de dev du port 8120 n'a pas été touché (sa base recevra la migration 015 à son prochain démarrage).

Points ouverts :
- Aucune notification ni écran d'alertes : la dérive n'existe que comme événement lisible (`GET /sources/events`, `events` d'un flux, `open_events` de l'aperçu).
- Un suivi interrompu (arrêt de la simulation en continu) laisse une dérive ouverte telle quelle jusqu'à la reprise : la fenêtre n'est réévaluée qu'à chaque calcul.
- Le contrôle ignore les écarts d'une heure à l'autre : seule la somme sur les heures communes des 24 dernières heures compte (un profil horaire décalé mais de bon total ne dérive pas).
- Une source manuelle (index de compteur relevé chaque semaine) n'a de valeurs que jusqu'à son dernier relevé : sans 6 heures communes avec les autres sources, pas de verdict.
- Non testé : migration 015 sur TimescaleDB réel (la table n'est pas une hypertable) ; `?project=` sur `/flows/overview` (même `get_conn` que les autres routes).
- Un `PATCH` qui change `loss` ou `usage` ne recalcule rien (aucune valeur stockée n'en dépend, les coûts restent calculés à la lecture).

### 11.5 Réalisé (frontend, agent frontend-j, 18/11/2026) : écarts au contrat, décisions, points ouverts

Livré : page « Flux » (`#/flux`) avec liste (filtres ressource / texte / « sans source » / « en alerte », tri par colonne, table utilisable au clavier), fiche en 3 étapes (`?flow=<code>&step=trajet|valeur|controle`), assistant de création (`?new=1`),
rebranchement de « Ajouter ▸ Flux » et du panneau de détail, champ « Écart toléré (%) » dans `SourceDialog`, alerte de dérive dans `SourcesSection`. `FlowForm` n'existe plus dans `EditDialog` (`EntityForm` reste).
Fichiers : `features/flows/*` (`model.ts` pur, `FlowList`, `FlowSheet`, `TrajetStep`, `ControlStep`, `FlowWizard`, `FlowsView`, `parts.tsx`), `api/flows.ts`, `state/route.ts` (route `flux`, `routeHref`), `features/sources/*` (`SourceStarter.tsx` nouveau),
`features/edit/*`, `AddMenu.tsx`, `App.tsx` (lien « Flux » dans la navigation, visible de tous), `DetailPanel.tsx`, i18n (en / fr / it), `styles.css` (bloc `fx-*` en fin de fichier).
Vérifié : `tsc` propre, `npm run build` OK, 538 tests verts (dont `features/flows/flows.test.ts` : filtres, tri, résumé, trajet, assistant, contrôle, événements ; `features/flows/render.test.ts` : liste, fiche, assistant, droits, états vides).
Playwright (scripts `scratch/flux1..6.js`, captures `scratch/out_flux/`) : liste, fiche, assistant complet, doublon, filtres, tri, clavier, sombre, mobile 390 px, en / fr / it, lecture seule, bouton du panneau ; API simulée (`flux_mock.js`) puis, en lecture seule, contre l'API réelle (liste de 35 flux, fiche Valeur et Contrôle du flux `tableau_elec>chaudiere:elec` avec sa dérive, assistant).

Écarts et décisions :
- **Crayon du panneau de détail** : pour un flux seul, il ouvre la page Flux (`#/flux?flow=…`) comme demandé ; pour une arête fusionnée (plusieurs flux d'une même ressource) il garde l'édition de la ressource. Le bouton « Configurer ce flux » n'existe que pour un flux seul ; sans droit d'édition il devient « Voir la fiche du flux » (lecture), et le crayon disparaît.
- **`EditTarget.type`** n'a plus `'flow'` (`'resource' | 'zone' | 'entity'`) ; `Field`, `UsageControls`, `LossCheck`, `USAGE_OPTIONS` sont exportés par `EditDialog.tsx` et réutilisés par la fiche et l'assistant.
- **`FlowPatchBody`** est défini dans `api/flows.ts` (il n'est pas dans `api/types.ts`). La mise à jour envoie SEULEMENT les champs modifiés ; un plafond ≤ 0 n'est jamais envoyé.
- **Colonne** : « Origine de la valeur » (pastille mesurée / estimée / mixte / relevé manuel / calculée (bilan) / « Aucune source » / « Pas de valeur » / « Ni source, ni mesure »), via `ProvenanceBadge` existant.
- **« Sans source »** exclut les flux `mode = computed` (jamais de source possible) : ils n'encombrent pas le filtre qui sert à repérer ce qu'il reste à configurer. Les cases affichent leur effectif sur l'ensemble des flux.
- **Étalon (étape Contrôle)** : première source ACTIVE par priorité de type capteur ou relevé manuel avec `stats.hours > 0` (copie de la règle serveur, §11.1 / 11.4). Il n'a pas d'écart propre : seule une source COMPARÉE a un champ « Écart toléré » ; l'écart d'une source qui sert d'étalon se règle dans sa propre boîte « Modifier » (le champ y est toujours présent). Si l'étalon change (ajout d'un capteur, source qui n'a plus de valeurs), la fiche suit à la prochaine lecture.
- **Dérive** : texte « Écart de X % entre « A » et « B » depuis le … (toléré : T %) » ; pour d'anciens événements sans `against` / `gap_pct` / `tolerance_pct` (champs optionnels côté types), la phrase sans écart est affichée au lieu d'une valeur inventée.
- **`SourcesSection`** reçoit une prop `embedded` : dans l'étape « Valeur » elle s'affiche sans bloc repliable (`fx-srcpage`) et, sans source, propose les trois cartes de départ (capteur / estimation / relevé manuel) au lieu du seul bouton. Dans le panneau de détail elle reste repliable comme avant.
- **`PUT /sources/{code}`** envoie toujours `drift_tolerance_pct` (`null` = défaut, vide dans le formulaire) : modifier une source ne laisse donc pas une ancienne tolérance. Une source d'origine fichier devient `origin 'app'` après un PUT (comportement existant du serveur, inchangé).
- **Localisation** : le localiseur de l'API attend `from_names` / `to_names` (fournis par `/flows/overview`) ; sans eux, `from_name` / `to_name`, puis le code.
- **`isAffectedKey`** (sources/model.ts) invalide aussi la clé `flows` : toute modification d'une source rafraîchit la liste (pastille, alertes).
- Assistant : le titre réutilise `edit.title.newFlow` ; à la création, un toast annonce le flux, puis trois cartes proposent la première source ; « Plus tard » renvoie à la liste (le flux y apparaît « Aucune source »), l'enregistrement de la source ouvre l'étape Valeur de la fiche. Un flux déjà existant (même code) est signalé avec un lien vers sa fiche et bloque la création (le serveur répondrait 409).
- Le bouton « Nouveau flux » et l'assistant exigent `useCanEdit()` (permission `config.edit` + édition activée) ; sans droit, `?new=1` explique le refus. Les fiches restent lisibles en lecture seule (pas de formulaire, pas de bouton d'enregistrement).

Points ouverts :
- Création, modification et ajout de source n'ont été exercés que contre l'API simulée (Playwright) : aucune écriture dans le fichier d'usine réel n'a été faite pour ne pas modifier la démo. Les corps envoyés (`POST /flows`, `PATCH /flows/{code}`, `PUT /sources/{code}`) sont vérifiés par les tests et les scripts.
- Sur mobile (390 px) le tableau défile horizontalement dans sa carte (pas de défilement de la page) ; une présentation en cartes serait plus lisible mais n'est pas demandée.
- Le repli de la comparaison (graphique de la section Sources) partage son état mémorisé dans le navigateur avec celui du panneau de détail.
- Aucune notification ni écran d'alertes dédié (voir 11.4) : la colonne « Alertes » et l'étape Contrôle sont les seuls endroits où les bascules et dérives en cours sont visibles.
- Le tri de la colonne « Alertes » est décroissant au premier clic (les plus nombreuses d'abord), les autres colonnes croissantes ; l'ordre n'est pas conservé en quittant la page (filtres et tri sont locaux à la liste).
