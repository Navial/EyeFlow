# CLAUDE.md : contexte du projet flowmon

Ce fichier donne à Claude Code le contexte d'une longue conversation de cadrage. Lis-le en entier avant de coder.
Réponds en français. Le développeur a peu d'expérience du domaine industriel : explique brièvement le vocabulaire
(kWh, vapeur, osmose, rendement...) quand il apparaît.

## Le projet

Mission réalisée pour **Fixolite** : un système de monitoring des flux d'énergie et de matières d'une **usine**
(web + mobile). Inspiration : une offre concurrente (EcoPilot, Domintell) = capteurs + tableau de bord temps réel
+ réduction de la facture énergétique. Le produit doit être **facilement adaptable à d'autres usines/clients**.

Besoins de base :
- Plusieurs machines ; chacune consomme 0 à n ressources (électricité, air, eau, vapeur...) et produit 1 à n sorties.
- Suivre toutes les consommations/productions entre machines et leur coût.
- Diagramme des échanges entre entités de l'usine : flèches colorées par ressource, zoom pour voir le détail
  (usine > zone > machine). Le diagramme montre l'**instant présent** ; les vues d'analyse ont une période au choix.
- Stocker l'historique de chaque flux pour des moyennes par semaine/mois/année et analyser un maximum de données.
- Tout est paramétrable par un **fichier de configuration** (ajouter/retirer des entités sans toucher au code).
- Les pertes (système non étanche, chaleur, eau sale...) font partie du modèle.

Périmètre actuel : **POC avec données fictives**, mais développé comme si des capteurs envoyaient une valeur par
heure (le matériel réel vient après). Hors périmètre pour l'instant : main d'œuvre (heures), droits fins par rôle,
propagation des coûts le long de la chaîne (coût d'un produit), connecteur réel du prix du marché (ENTSO-E).

**Première vue de l'application** (exigence du client) : le diagramme de TOUTE l'usine, dézoomé, avec tous les flux ;
zoom possible sur une zone ou une machine ; page dynamique : des **filtres** (ressources affichées ou masquées, zones
et machines...) mettent le diagramme à jour en direct. Le filtre de sélection est un **menu déroulant à cases à cocher en
arborescence** : usine > zone > machine (cocher une zone coche toutes ses machines ; on peut en décocher certaines).

Analyse fonctionnelle (document partagé, à garder à jour) : https://claude.ai/artifact/2fuSVWqTjeTU9KJY6NyQk4

## Décisions prises (ne pas remettre en cause sans raison)

- Base : **PostgreSQL + TimescaleDB** (config relationnelle + séries temporelles dans une seule base).
- **Une installation = une usine = une base.** Pas de multi-clients partagé.
- Modèle : `entity` (nœuds), `resource` (unité + couleur), `flow` (flèche orientée, une ressource),
  `measurement` (format long : ts, flow_id, quantity). Voir `db/schema.sql`.
- Une mesure = **quantité** écoulée pendant l'heure qui commence à `ts` (pas une puissance). 1 mesure/heure.
- Un échange dans les deux sens = **2 flux**. Une perte = un flux `is_loss` vers une entité `kind = 'sink'`.
- **Les coûts ne sont jamais stockés** : calculés à la lecture (`v_flow_cost`) avec le tarif de l'heure locale
  (heures pleines/creuses, week-end, changements de prix datés). Portée d'un tarif : flux > entité source > ressource.
- Un stock (silo) est une entité `kind: storage`. Sans capteur de niveau (silo de polystyrène), son niveau n'est **pas mesuré** : il est calculé (`v_storage_level` =
  `attributes.initial_level` + cumul entrées - sorties) et peut dériver. La citerne de mazout, elle, a un capteur de niveau (`storage_reading`).
- Chaîne polystyrène : fournisseur_pse -> premousseur (+ vapeur, air, électricité) -> **silo_pse** -> formeuse -> expedition ;
  rebuts vers `dechets_matiere`. Le prémousseur n'est pas en flux tendu : il remplit le silo, les formeuses le vident.
- **Groupes de ressources = `resource.category`** (energy, utility, water, material) : pas de table de plus. Libellés et ordre côté
  front (`GROUP_LABEL`, `GROUP_ORDER` dans `frontend/src/lib/icons.ts`), catégorie inconnue = groupe en fin de liste.
- **Icônes** : `resource.icon` et `entity.display.icon` (nom Lucide en minuscules-tirets, validé par regex dans `config.py`) ;
  catalogue réel dans `frontend/src/lib/icons.ts` ; nom inconnu = icône de repli par catégorie/type (jamais une erreur).
- **Euros en temps réel** : `resource.valuation = 'tariff'` (seule valeur pour l'instant ; électricité et mazout). Rien n'est stocké :
  `/graph` joint `v_flow_cost` à l'heure demandée et ne renvoie `cost`/`unit_price` que pour les ressources valorisées. Un montant par
  flux est une valeur au tarif du réseau (le solaire entre à 0 € : une sortie peut dépasser une entrée) ; la dépense réelle est la
  facture nette (flux sortant des entités `source` : achats moins injection), affichée dans la bande `CostStrip` (heure via `/graph`,
  jour via `/costs/bill`). Les autres ressources seront valorisées plus tard par **commandes/livraisons saisies par commande**
  (quantité + prix) : `valuation: orders` est réservé, pas implémenté. Le mazout est le premier cas : voir « Citerne de mazout » ci-dessous.
- **Migrations** : `db/migrations/NNN_*.sql`, idempotentes, appliquées par `apply_migrations(conn)` dans `flowmon load-config` (même
  transaction) et `flowmon serve` (au mieux). `db/schema.sql` contient aussi les nouveautés pour les bases neuves. Plus besoin de
  `docker compose down -v` pour ces changements-là.
- Prix du marché : `price_series` (YAML) + table `price_hourly` (prix par unité de ressource, ex. €/kWh, peut être négatif).
  Un tarif indexé (`series`, `multiplier`, `adder`) = prix horaire x multiplier + adder. Prix manquant -> coût NULL.
- **Scénarios de tarifs** (`scenario`, défaut `actual` = facture réelle) : comparer des contrats sur la même consommation
  (`v_flow_cost_by_scenario`, `v_site_bill_by_scenario`). Un tarif de scénario remplace celui d'`actual` de même portée.
- Le marché européen est au pas de 15 min depuis le 1er oct. 2025 : le futur connecteur moyenne 4 quarts d'heure en 1 heure.
- Retirer une entité/flux du YAML la **désactive** (`active = FALSE`), l'historique reste.
- Pour changer un prix : **nouveau tarif avec nouvelle `valid_from`**, jamais modifier l'ancien.
- **Édition depuis l'interface** (zones, ressources, entités + leurs flux ; permission `config.edit` = admin et manager) : le
  **fichier YAML reste la référence**. `flowmon serve` l'active sur le même fichier que la simulation (`--config`, sinon
  `FLOWMON_CONFIG`, sinon le fichier du dépôt) ; fichier invalide = API en lecture seule. Chemin unique (`api/routes_edit.py`,
  `ConfigEditor.change`) : modification **ciblée du texte** (`config_edit.py` : positions PyYAML, seul l'élément change ;
  commentaires, alignements et HYPOTHÈSE conservés ; noms `{en, fr, it}` gardés entre guillemets) -> `config.parse_config` ->
  `apply_config` -> écriture du fichier, **dans une transaction** (échec = ni base ni fichier changés), puis
  `LiveSimulator.reload_config`. Routes : `GET /config/editable` (le FICHIER), `POST /resources|/zones|/entities`,
  `PATCH .../{code}`. Erreurs `{detail, code}` : `edit_disabled` 409, `not_found` 404, `edit_conflict` 409, `edit_invalid` 422,
  `config_invalid` 422 + `errors` (liste en français, comme `check-config`). Codes non modifiables. Entité : `flows` = liste
  COMPLÈTE (`{code}` = garder, sinon nouveau ; absent = retiré -> désactivé). Le simulateur ne simule pas un flux sans modèle ;
  au démarrage il refuse toujours une config à laquelle manque un flux simulé (test), en cours de route il l'ignore (`strict=False`).
- **Plus-value (`gain` dans `/graph`)** : flux sortant d'une `source`, ressource valorisée : vers une autre source (injection)
  `-cost` ; sinon `quantité x prix réseau - cost` (prix réseau = tarif `actual` sans entité ni flux, `grid_prices`). Le réseau
  gagne 0. Front : `nodeMoney` (`model.ts`) -> `gain` (source, visible aussi en mode quantités) et `revenue` (entrées au coût
  négatif : le réseau qui rachète l'injection, mode euros), en vert (`--gain`, `fmtGain` « +0,61 € ») ; coût négatif = argent reçu.
- **ATTENTION, sessions parallèles** : ces deux fonctions ont déjà été effacées deux fois par une autre session repartie d'une
  ancienne copie des fichiers. Avant de réécrire un fichier entier, relire sa version actuelle sur le disque.
- **Simulation en continu** (`backend/flowmon/live.py`) : `flowmon serve` lance par défaut un fil daemon (connexion propre) qui rattrape les heures manquantes puis écrit chaque heure terminée (`ts + 1 h + marge de 5 s <= maintenant`) ;
  `flowmon simulate --live` fait la même chose au premier plan ; coupée par `--no-live` / `FLOWMON_LIVE=off`. Un verrou consultatif PostgreSQL (`pg_try_advisory_lock`) garantit un seul écrivain entre plusieurs processus ;
  écriture `ON CONFLICT DO NOTHING` (idempotente, n'écrase jamais une mesure existante). Elle ne lit/écrit que `origin = 'simulated'`. Le plan de production d'un jour (`_day_plan`) ne dépend que de (graine, date) : heure par heure
  = jour entier, y compris le silo (tests `test_live.py`) : ne pas casser cette propriété. Une base sans mesure repart de minuit local, 60 jours en arrière. État : bloc `live` de `GET /site` (lu en base).
  Plus tard (capteurs) : la clé `(flow_id, ts)` n'autorise qu'une valeur par flux et par heure : décider comment garder estimation ET mesure réelle (voir NOTES_A.md) avant de brancher le premier capteur.
- **Comptes et authentification** : tables `role`, `app_user`, `app_session` (migration `002_auth.sql` + `schema.sql` section 5). Inscription libre, compte `pending` jusqu'à validation par un admin, pas de vérification
  d'e-mail. Rôles `admin|manager|ouvrier|viewer` ; permissions déclarées dans le CODE (`flowmon/auth/permissions.py` : `PERMISSIONS`, `ROLE_PERMISSIONS`), existent `data.read` (tous), `finance.read` (euros, tarifs, prix du marché, écran Coûts : tous SAUF `ouvrier`), `finance.edit` (admin, manager : saisir le prix d'un plein de citerne, voir `NOTES_F.md`), `config.edit` (admin, manager ; aussi la lecture de `GET /config?full=true`) et `users.manage` (admin) ; les routes qui mêlent quantités et euros (`/graph`, flux et bilan d'une machine, `/losses`, `/resources`, `/site`) retirent les champs d'euros pour un rôle sans `finance.read` (`hide_costs`, `COST_KEYS` dans `api/auth_deps.py` : tout NOUVEAU champ d'euros doit y être ajouté) ;
  pour un droit futur : `Depends(require_permission("..."))`. Session = cookie `flowmon_session` (HttpOnly, SameSite=Lax), seul le SHA-256 du jeton est en base, durée absolue `FLOWMON_SESSION_HOURS` (168). Mots de passe : `hashlib.scrypt`
  (bibliothèque standard, aucune dépendance), 8 caractères minimum. CSRF : `Content-Type: application/json` obligatoire sur POST/PATCH/DELETE (415) + SameSite. Connexions limitées (5 échecs par (IP, e-mail) → 60 s, en mémoire). Inscriptions limitées (`RegistrationLimiter`, `auth/ratelimit.py`) : 5 demandes par heure et par IP (toute demande compte, réussie ou non) → 429 `too_many_registrations` + `Retry-After` ; au plus 50 comptes `pending` (`MAX_PENDING_ACCOUNTS`) → 503 `registrations_full`.
  `FLOWMON_AUTH=off` / `serve --no-auth` : développement seulement, les DONNÉES (et l'édition de la configuration) sont ouvertes, mais PAS la gestion des comptes : les routes `/admin/*` répondent 403 `auth_disabled` (`ACCOUNT_PERMISSIONS` dans `api/auth_deps.py`) ; les comptes se gèrent en CLI (`flowmon create-user`). Une nouvelle route de données se range dans la boucle de `api/app.py` (permission `data.read`) ; un test vérifie qu'aucune route n'est ouverte par oubli.
  Le garde-fou « il reste toujours un admin actif » (`last_admin`) est sous verrou SQL. Contrat détaillé des routes et des codes d'erreur : `NOTES_B.md`.
- **Langues** (en, fr, it ; anglais par défaut) : i18n maison (pas de bibliothèque) dans `frontend/src/i18n/` : `en.ts` est la référence, `fr.ts` et `it.ts` doivent avoir les mêmes clés
  (TypeScript + `i18n.test.ts`). Tout texte visible passe par `useT()` / `translate()` ; jamais de français en dur dans un composant. Langue de départ : mémorisée (`flowmon.lang`) > langue du compte > langue du navigateur (en/fr/it) > anglais.
  Vocabulaire : « Input » / « Output » dans toutes les langues (plus de « Reçoit / Fournit »). Noms traduits : colonnes `name_i18n` (et `description_i18n` pour les flux, migration `003`), API `name` + `names`, front `select: localize`.
  Les messages du code et des tests restent en français, les textes de l'interface sont dans les dictionnaires. Termes italiens à faire relire par une personne du métier (liste dans `NOTES_C.md`).
- **Citerne de mazout (flux F, `NOTES_F.md`)** : `citerne_mazout` est un stock `storage` AVEC capteur de niveau (`storage_reading`, niveau de fin d'heure) et un flux de livraison `fournisseur_mazout -> citerne_mazout`
  (`measurement_mode: computed`). Quand le niveau monte, un plein est DÉTECTÉ (`storage_refill`, `flowmon/storage.py`) et son prix est demandé : fenêtre orange sur la vue Usine + liste dans Administration et Coûts
  (`finance.edit` = admin, manager ; `finance.read` pour la liste). Prix par litre (le total se déduit), jamais 0. Les coûts restent calculés : chaque prix saisi recalcule des tarifs dérivés `plein_<id>` (prix moyen
  pondéré du stock) et `achat_<id>` (facture du jour du plein) ; un plein non chiffré n'a pas de tarif. Recoupement niveau / débitmètre sur `GET /storage/{code}/consistency` (heures sans plein, ok <= 3 %, warning <= 8 %).
  Simulation : `flowmon/tank_sim.py` + bloc `tanks:` du YAML de simulation (déterministe ; `flowmon simulate` rejoue niveau, pleins et prix saisis) ; elle disparaît avec le vrai capteur, qui écrira `storage_reading`.
- Mobile : application web responsive / PWA (pas d'application native).
- Hébergement : serveur OVH du client ; déploiement par Docker Compose (`docker-compose.prod.yml` : db + api + web nginx, derrière le nginx du serveur qui fait le HTTPS), mode d'emploi dans `DEPLOY.md`. Premier essai sur `bepos.be` avec des comptes de test optionnels (`SEED_TEST_USERS`, jamais par défaut).

## Stack prévue

| Couche | Choix |
|---|---|
| Base | PostgreSQL 16 + TimescaleDB (Docker) |
| Backend | Python + FastAPI (package `flowmon` existant : config, loader, simulateur, CLI) |
| Front | React + TypeScript + Vite, **React Flow** + **elkjs** (diagramme, placement automatique), **Apache ECharts** (couches, Sankey), TanStack Query |
| Déploiement | Docker Compose |

## État actuel

Fait : schéma SQL, configuration YAML de l'usine démo (12 ressources, 21 entités, 34 flux, 9 tarifs, 1 série de prix),
validation + loader idempotent, simulateur cohérent (bilans respectés, fuites d'air 24 h/24, dérive du compresseur,
silo équilibré chaque jour, prix du marché simulés), CLI (`check-config`, `load-config`, `simulate`, `status`),
**API FastAPI** (`backend/flowmon/api/`, 31 routes de données + comptes sous `/api/v1`, `flowmon serve`, doc sur `/docs`),
152 tests pytest sans base + 100 tests d'API/comptes/simulation sur une base `*_test` (`TEST_DATABASE_URL`, la base est VIDÉE) +
`backend/scripts/verify_costs.py` (27 contrôles SQL). Vérifié sur PostgreSQL 16.
Règles de l'API : périodes en dates locales (from inclus, to exclu), converties en UTC en interne (ne jamais soustraire deux dates de
même fuseau : faux au changement d'heure) ; connexions avec `jit=off` (le JIT PostgreSQL multiplie par 20 le temps des vues de coûts) ;
`/graph` renvoie tout et le navigateur filtre ; `/sankey` exige une seule ressource (unités non mélangeables).

**Le schéma a changé** : une base créée avant (sans silo ni prix) doit être recréée : `docker compose down -v` puis
`docker compose up -d` (le schéma ne s'applique qu'au premier démarrage).

**Non vérifié** : la partie TimescaleDB de `db/schema.sql` (hypertable, compression, agrégat continu
`measurement_daily`) n'a été vérifiée que syntaxiquement. Docker a démarré correctement chez l'utilisateur ;
confirmer avec `docker compose logs db` et `flowmon status`.

**Front (`frontend/`, version 1.2 faite)** : vue d'usine + écran « Couches » + filtre commun (arbre à cases usine > zone > machine,
ressources groupées par famille, pertes), thème clair/sombre, mobile, icônes SVG (lucide-react), vue schématique, euros. Détails à respecter :
- Le diagramme est placé par **elkjs** (algorithme en couches, zones imbriquées, `INCLUDE_CHILDREN`, tracés orthogonaux
  `elk.json.edgeCoords: ROOT`) : le placement dépend de la structure et du repli des zones, **jamais des filtres** (les positions
  restent stables quand on coche/décoche). Une zone qui contient sources ET sorties (« Extérieur ») est scindée en deux groupes
  (`buildStructure`). Nœuds non déplaçables (les tracés ELK ne suivraient pas).
- Niveaux de détail pilotés par le zoom (`lod` 0/1/2, seuils 0,42 et 0,9 dans `FactoryView.tsx`). Épaisseur des flèches relative au plus
  gros flux de la MÊME ressource. Repli d'une zone = agrégation côté navigateur (`aggregateEdges`), pas d'appel `level=zones`.
- Graphe en couches (`buildLayers.ts`) : pour une ressource, une entité d'origine « fournit », une entité de destination « reçoit » ;
  les entités `distribution` et `storage` sont des relais (pas de couche, sinon double compte). Palette de 8 teintes fixes
  (`palette.ts`), au-delà « Autres » ; la couleur suit l'entité, pas son rang, et ne change pas quand on filtre.
- Heures toujours dans le fuseau de l'usine (`lib/time.ts`), jamais celui du navigateur ; instants envoyés à l'API en ISO UTC.
- Filtres : on mémorise ce qui est MASQUÉ (localStorage `flowmon.filters.v1`).
- Menus : `CheckTreeSelect` générique (props `root`, `hidden`, `onChange`, `iconOf`...) ; `ZoneTreeSelect` et `ResourceTreeSelect` (groupes
  = catégories) en sont des habillages. `ResourceChips` = légende groupée. Les icônes sont teintées par `useIconColor()` (couleur de la
  ressource, éclaircie de 0,42 en thème sombre).
- Vue schématique (`filters.schematic`) : vignettes `SCHEMA_W x SCHEMA_H` (132 x 128, +12 avec jauge), grande icône, nom, rangée de
  petites icônes de ressources, pastille € en mode euros ; seuls les flux non nuls sont tracés (flèches `2,5 + 6,5*sqrt`), lod forcé
  à 1, positions recalculées (clé de layout préfixée `S`/`D`), vignettes inactives grisées. Même filtres, même panneau de détail.
- Mode euros (`filters.euro`) : montants sur flèches/pastilles/panneau + `CostStrip` (hauteur via variable CSS `--strip-h`). Ne valorise que
  les ressources `valuation: tariff`. Direct = `at` nul, rafraîchi toutes les 60 s.
- Filtres mémorisés dans `flowmon.filters.v2` (`state/storage.ts`, fonctions pures testées) : masqués + showLosses/animate/euro, et
  `schematic` / `direction` valant `null` tant que la personne n'a rien choisi (= suivre l'appareil : `resolveSchematic`,
  `resolveDirection`). L'ancienne clé `v1` est relue une fois (son `schematic:false` n'était que le défaut : ignoré).
- **Mode téléphone** = `COMPACT_QUERY` dans `lib/useMedia.ts`, la même requête que tous les `@media` de `styles.css` : largeur <= 760 px,
  ou hauteur <= 520 px avec pointeur tactile (téléphone en travers). Défauts : vue schématique ; sens vertical (`DOWN`) seulement si
  en plus l'écran est en portrait. Barre `.mbar` de 40 px + enveloppe `#app-chrome` (`display: contents` sur ordinateur ; sur téléphone
  masquée, ou feuille `position: fixed` par-dessus le diagramme avec `.chrome-backdrop`). Le menu s'ouvre/ferme via l'état `menuOpen`
  de `App.tsx` (jamais mémorisé : toujours rangé au chargement ; se ferme au changement d'écran, au toucher du fond, avec Échap).
- Diagramme : `ReactFlow` est enveloppé dans `.canvas-area` (haut = `--strip-h` + `--tools-h`) car React Flow impose `height:100%` en
  ligne, qui ignorait toute marge. Sur téléphone la rangée `.canvas-tools` est réservée (`--tools-h: 44px`), elle ne recouvre plus rien.
- Commandes : `cd frontend; npm install; npm run dev` (proxy `/api` vers `flowmon serve`), `npm test` (vitest, 205 tests), `npm run build`.
  `npm install` est obligatoire après la mise à jour qui ajoute `lucide-react`.
- **Couches / Sankey par machine** (`features/layers/buildSankey.ts` pur, `sankeyOption.ts`, `MachineSankey.tsx`, `MachineView.tsx`), alimenté par `GET /entities/{code}/flows`. Épaisseur normalisée PAR RESSOURCE (max(total Input, total Output) = 100, plancher 2), calculée avant les filtres : ne jamais la comparer entre ressources. Pertes = hachures. `layoutIterations: 0`. Filtres `flowmon.filters.v2` + `layersView` / `layersEntity`. Détails : `NOTES_D.md`.
- **Comptes (flux E)** : `AuthProvider` (`auth/AuthContext.tsx`) enveloppe tout ; `AuthGate` ne monte l'application (donc ne lance AUCUNE requête de données) que si `resolveAuthState(health, me)` vaut `ready` ou `off` (`auth/model.ts`). On réagit aux CODES d'erreur (`api/client.ts` : 401 `not_authenticated` = session perdue, 403 `must_change_password`), jamais au seul statut ; un 401 `invalid_credentials` n'est PAS une session perdue. Le cache TanStack est vidé à chaque connexion/déconnexion. Messages d'erreur issus du `code` (`auth/errors.ts`). Langue du compte prioritaire à la connexion (`applyAccountLanguage`). Page `#/admin` (`features/admin/`, permission `users.manage`). i18n : le test exige des clés écrites en toutes lettres (pas de `` t(`x.${v}`) ``). Détails : `NOTES_E.md`.
- **Coûts (`#/couts`)** : `features/costs/` (`model.ts` pur + `costs.test.ts`, `CostCharts.tsx`, `CostsView.tsx`), alimenté par `/costs/bill` (pas jour/semaine/mois selon la durée, + `granularity=total`), `/costs/compare` (courbe de l'ÉCART cumulé avec la référence : les factures cumulées se superposent) et `/costs/by-entity` (vue consommation, jamais additionnée à la facture). Pas de barre de filtres sur cet écran (`noToolbar` dans `App.tsx`). Nom d'un scénario = code humanisé (`actual` = « Contrat actuel », clé `costs.scenario.actual`).
- Reste côté front : lien Usine > Sankey d'une machine, qualité des données (/data-quality), PWA (manifeste + service worker),
  positions imposées dans le YAML (`position:` optionnel) pour corriger un placement, saisie des commandes/livraisons (valorisation en
  euros des autres ressources), mise en page du schéma plus étroite pour les téléphones (aujourd'hui l'ensemble est cadré très petit, on zoome au doigt).

Prochaines étapes :
1. (fait) API FastAPI, vérifiée sur la TimescaleDB du Docker de l'utilisateur (base `flowmon_test`, `/stats/periods` et
   `/efficiency` compris). Édition de la configuration depuis l'interface (fait) ; reste : supprimer une entité, éditer
   tarifs, rendements et capteurs depuis l'interface.
2. (fait en v1, voir ci-dessus) Front : **vue d'usine** = diagramme React Flow dézoomé (nœuds regroupés par zone, flèches colorées, épaisseur selon la
   quantité, 3 niveaux de zoom usine > zone > machine) + panneau de filtres en direct (ressources, zones, pertes) ;
   puis vues d'analyse avec sélecteur de période, comparaison de contrats, responsive/PWA.
3. Ensuite seulement : vrais capteurs (connecteurs qui convertissent compteurs d'index, puissances ou impulsions en
   quantité par heure ; Modbus, MQTT, M-Bus), connecteur ENTSO-E, hébergement.

## Hypothèses à valider avec Fixolite (marquées `HYPOTHÈSE` dans `config/usine_demo.yaml`)

- Prémousseur : entrées vapeur + électricité + air comprimé + polystyrène, sortie polystyrène pré-expansé vers les silos
  (confirmé par le client). Silo : capacité 8 000 kg et niveau initial 3 000 kg = valeurs d'exemple.
- Chaudière, osmoseur et formeuse sont alimentées en électricité par le tableau général.
- Les rendements nominaux, prix et puissances sont des exemples inventés.
- Questions ouvertes : machines et flux réels, capteurs existants (quels types, quelle fréquence), utilisateurs cibles,
  budget, produit à vendre ou outil interne, contrat d'électricité réel (fixe HP/HC ou dynamique), propagation des
  coûts (coût d'un produit). La liste complète est dans l'analyse fonctionnelle (section 11).

## Conventions

- Python 3.11 à 3.14 (**pas 3.15** : pas de wheel PyYAML sous Windows). Environnement : Windows + PowerShell,
  Docker Desktop. Dépôt : `C:\Users\victo\Documents\Fixolite\flowmon\flowmon`.
- Code et messages utilisateur en français ; identifiants de code (tables, fonctions) en anglais, codes de
  config en français sans accents (`chaudiere`).
- Toute évolution du schéma passe par `db/schema.sql` ET, si des données réelles peuvent exister, par un script idempotent
  `db/migrations/NNN_*.sql` (appliqué automatiquement par `load-config` et `serve`).
- Toute évolution du fichier d'usine passe par `flowmon check-config` puis `flowmon load-config`.
- Les tests ne doivent pas avoir besoin d'une base : `cd backend && pytest`.
- Le simulateur est propre à l'usine démo ; ne pas le généraliser, il disparaît avec les vrais capteurs. Il est
  déterministe (graine + heure) et équilibre le silo par jour local ; ne pas casser ces deux propriétés (tests). Il tourne en continu dans `flowmon serve`.
- Un test de base de données manuel existe : `python backend/scripts/verify_costs.py` (voir son en-tête).

## Avant le déploiement (à ne pas oublier au setup du serveur)

Promis à l'utilisateur : ces points ne gênent pas en local mais comptent dès que l'application est sur un serveur (OVH). `DEPLOY.md` / `docker-compose.prod.yml` couvrent les points 1 à 4 (sauf les sauvegardes, à programmer).
1. **Adresse IP réelle derrière un relais** (nginx, Caddy, Traefik) : sans réglage, toutes les demandes semblent venir du relais, donc la limite d'inscriptions (5/h/IP) devient globale et le limiteur de connexion ne joue plus que par e-mail. À faire : lancer uvicorn avec `--proxy-headers --forwarded-allow-ips <adresse du relais>` (ne JAMAIS faire confiance à `X-Forwarded-For` venant de n'importe qui) et vérifier que `client_ip()` (`api/auth_deps.py`) voit l'adresse du visiteur.
2. **HTTPS et cookie de session** : `FLOWMON_COOKIE_SECURE=1` dès qu'il y a HTTPS (le relais termine TLS) ; `FLOWMON_CORS_ORIGINS` = l'adresse publique du site.
3. **Jamais `FLOWMON_AUTH=off` / `--no-auth` sur le serveur** (les données et l'édition de la configuration sont ouvertes à tous ; la gestion des comptes est déjà refusée dans ce mode).
4. Mot de passe PostgreSQL (`POSTGRES_PASSWORD`) autre que `flowmon`, base non exposée hors Docker, sauvegardes.

## Commandes

```powershell
docker compose up -d
.venv\Scripts\Activate.ps1
flowmon load-config config\usine_demo.yaml
flowmon create-user --email vous@exemple.be --role admin   # premier administrateur
flowmon simulate --days 90                                  # historique de départ + prix du marché (facultatif)
flowmon serve                                               # API + simulation en continu (En direct)
flowmon serve --no-auth                                     # développement sans connexion
flowmon simulate --live                                     # simulation seule, au premier plan
docker compose down -v      # SEULEMENT pour repartir de zéro (efface la base) : obligatoire si db\schema.sql a changé
flowmon status
cd backend; pytest
```
