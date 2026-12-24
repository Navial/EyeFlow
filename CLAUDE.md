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
- **Une base, plusieurs usines = les PROJETS** (lot 5, `NOTES_G.md`) : un projet = un schéma PostgreSQL (`p_<code>`) + un fichier YAML (`FLOWMON_PROJECTS_DIR`, volume `projects` en prod) ; le projet par défaut est le schéma `public` (usine du fichier `--config`). Comptes et table `project` communs à tous les projets (tous les comptes voient tous les projets). Choix par `?project=<code>` (`get_conn` règle `search_path`). Un projet neuf est VIDE ; à la création on peut reprendre toutes les ressources et/ou toutes les machines d'un autre projet, jamais les flux. Pas de multi-clients cloisonné.
- **Ordre d'affichage** (lot 4) = position dans le fichier d'usine (`position` en base) ; clé YAML `groups:` pour l'ordre des groupes de ressources ; `PUT /order` permute les frères du fichier.
- Modèle : `entity` (nœuds), `resource` (unité + couleur), `flow` (flèche orientée, une ressource),
  `measurement` (format long : ts, flow_id, quantity). Voir `db/schema.sql`.
- Une mesure = **quantité** écoulée pendant l'heure qui commence à `ts` (pas une puissance). 1 mesure/heure.
- Un échange dans les deux sens = **2 flux**. Une perte = un flux `is_loss` (marqué « Output (perte) » à l'édition ; destination quelconque, en général une entité de la zone frontière `out`).
- **Modèle sans rôle ni type** (lot 2, `NOTES_G.md`) : une entité n'a ni `kind`, ni `type`, ni `attributes` ; tout est déduit des lignes de flux. `flow.usage` dit comment la
  DESTINATION utilise le flux : `consumption` (défaut), `transit` (tableau, collecteur) ou `storage` (stock) ; `flow.max_quantity` = consommation max par heure (ou capacité
  du stock), dans l'unité de la ressource. `zone.boundary` (`in`|`out`|NULL) marque l'extérieur de l'usine (« Extérieur : Input / Output »). YAML : clés `usage`, `max`, `boundary`.
  Migration `005_no_roles.sql`.
- **Les coûts ne sont jamais stockés** : calculés à la lecture (`v_flow_cost`) avec le tarif de l'heure locale
  (heures pleines/creuses, week-end, changements de prix datés). Portée d'un tarif : flux > entité source > ressource.
- Un stock (silo) = une entité qui a une entrée d'usage `storage` pour une ressource (capacité = `max`). Sans capteur de niveau (silo de polystyrène), son niveau n'est **pas mesuré** : il est calculé (`v_storage_level` =
  0,5 × capacité au départ (valeur fixe) + cumul entrées - sorties) et peut dériver. La citerne de mazout, elle, a un capteur de niveau (`storage_reading`).
- Chaîne polystyrène : fournisseur_pse -> **silo_pse_brut** (stock livré, a des pleins) -> premousseur (+ vapeur, air, électricité) -> **silo_pse** -> formeuse -> expedition ;
  rebuts vers `dechets_matiere`. Le prémousseur n'est pas en flux tendu : il remplit le silo, les formeuses le vident.
- **Groupes de ressources = `resource.category`** (energy, utility, water, material) : pas de table de plus. Libellés et ordre côté
  front (`GROUP_LABEL`, `GROUP_ORDER` dans `frontend/src/lib/icons.ts`), catégorie inconnue = groupe en fin de liste.
- **Icônes** : `resource.icon` et `entity.display.icon` (nom Lucide en minuscules-tirets, validé par regex dans `config.py`) ;
  catalogue réel dans `frontend/src/lib/icons.ts` ; nom inconnu = icône de repli par catégorie/type (jamais une erreur).
- **Euros en temps réel** : `resource.valuation = 'tariff'` (seule valeur pour l'instant ; électricité et mazout). Rien n'est stocké :
  `/graph` joint `v_flow_cost` à l'heure demandée et ne renvoie `cost`/`unit_price` que pour les ressources valorisées. Un montant par
  flux est une valeur au tarif du réseau (le solaire entre à 0 € : une sortie peut dépasser une entrée) ; la dépense réelle est la
  facture nette (flux qui touchent une entité de la zone frontière `in` : achats moins injection), affichée sur l'écran Facture (`/costs/bill`). Les autres ressources seront valorisées plus tard par **commandes/livraisons saisies par commande**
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
- **Simulation en continu** (`backend/flowmon/live.py`) : `flowmon serve --simulate` (ou `FLOWMON_SIMULATION=on`) lance un fil daemon (connexion propre) qui rattrape les heures manquantes puis écrit chaque heure terminée (`ts + 1 h + marge de 5 s <= maintenant`) ;
  `flowmon simulate --live` fait la même chose au premier plan ; ÉTEINTE PAR DÉFAUT (`FLOWMON_SIMULATION` : `on|1|true|yes|oui` / `off|0|false|no|non`, autre valeur = erreur ; `--simulate` l'emporte ; `--no-live` et `FLOWMON_LIVE` supprimés, erreur claire si présents : `live.simulation_requested`, NOTES_O.md §9.2). Parties FACULTATIVES (`FLOWMON_SIMULATION_PARTS` ou `--simulate-parts`, sur `serve` et `simulate` ; absente = toutes, `none` = aucune, nom inconnu = erreur ; sans effet si la simulation est éteinte) : `computed` (flux de mode `computed` sans source), `stocks` (`advance_tanks` : niveaux, pleins, livraisons, jauges, opérateur), `prices` (`price_hourly`) ; les mesures des capteurs simulés (`values`) sont toujours écrites ; une partie désactivée n'écrit aucune ligne (jamais 0) ; `live.parse_simulation_parts`, NOTES_O.md §11.1. Toute ligne écrite porte `origin = 'simulated'` dans les 8 tables (`measurement`, `flow_source_value`, `flow_source_reading` (migration 022), `price_hourly`, `storage_reading|refill|delivery|gauge`) ; `GET /site/settings.simulated` les regarde toutes. Un verrou consultatif PostgreSQL (`pg_try_advisory_lock`) garantit un seul écrivain entre plusieurs processus ;
  écriture `ON CONFLICT DO NOTHING` (idempotente, n'écrase jamais une mesure existante). Elle ne lit/écrit que `origin = 'simulated'`. Le plan de production d'un jour (`_day_plan`) ne dépend que de (graine, date) : heure par heure
  = jour entier, y compris le silo (tests `test_live.py`) : ne pas casser cette propriété. Une base sans mesure repart de minuit local, 60 jours en arrière. État : bloc `live` de `GET /site` (lu en base).
  Plus tard (capteurs) : la clé `(flow_id, ts)` n'autorise qu'une valeur par flux et par heure : décider comment garder estimation ET mesure réelle (voir NOTES_A.md) avant de brancher le premier capteur.
- **Comptes et authentification** : tables `role`, `app_user`, `app_session` (migration `002_auth.sql` + `schema.sql` section 5). Inscription libre, compte `pending` jusqu'à validation par un admin, pas de vérification
  d'e-mail. Rôles `admin|manager|ouvrier|viewer` ; permissions déclarées dans le CODE (`flowmon/auth/permissions.py` : `PERMISSIONS`, `ROLE_PERMISSIONS`), seules `data.read` (tous) et `users.manage` (admin) existent ;
  pour un droit futur : `Depends(require_permission("..."))`. Session = cookie `flowmon_session` (HttpOnly, SameSite=Lax), seul le SHA-256 du jeton est en base, durée absolue `FLOWMON_SESSION_HOURS` (168). Mots de passe : `hashlib.scrypt`
  (bibliothèque standard, aucune dépendance), 8 caractères minimum. CSRF : `Content-Type: application/json` obligatoire sur POST/PATCH/DELETE (415) + SameSite. Connexions limitées (5 échecs par (IP, e-mail) → 60 s, en mémoire).
  `FLOWMON_AUTH=off` / `serve --no-auth` : développement seulement, TOUT est ouvert (administration comprise). Une nouvelle route de données se range dans la boucle de `api/app.py` (permission `data.read`) ; un test vérifie qu'aucune route n'est ouverte par oubli.
  Le garde-fou « il reste toujours un admin actif » (`last_admin`) est sous verrou SQL. Contrat détaillé des routes et des codes d'erreur : `NOTES_B.md`.
- **Langues** (en, fr, it ; anglais par défaut) : i18n maison (pas de bibliothèque) dans `frontend/src/i18n/` : `en.ts` est la référence, `fr.ts` et `it.ts` doivent avoir les mêmes clés
  (TypeScript + `i18n.test.ts`). Tout texte visible passe par `useT()` / `translate()` ; jamais de français en dur dans un composant. Langue de départ : mémorisée (`flowmon.lang`) > langue du compte > langue du navigateur (en/fr/it) > anglais.
  Vocabulaire : « Input » / « Output » dans toutes les langues ; seuls les titres de la fiche d'un équipement disent « Reçoit (Input) » / « Fournit (Output) » (maquette choisie par Victor le 07/12/2026). Noms traduits : colonnes `name_i18n` (et `description_i18n` pour les flux, migration `003`), API `name` + `names`, front `select: localize`.
  Les messages du code et des tests restent en français, les textes de l'interface sont dans les dictionnaires. Termes italiens à faire relire par une personne du métier (liste dans `NOTES_C.md`).
- **Sources de valeur d'un flux (flux H, `NOTES_H.md`)** : un flux peut avoir plusieurs SOURCES (`flow_source` : capteurs, estimations `fixed_rate` / `flow_ratio` / `nominal_power` / `hourly_profile` / `stock_balance` (bilan de stock, migration 029), relevés manuels d'index). Chaque source écrit sa série dans `flow_source_value` ;
  la valeur de RÉFÉRENCE (première source utilisable par priorité, bascule AUTOMATIQUE après `stale_after_hours`, événements `flow_source_event`) est écrite dans `measurement` (`source_id`, `quality = 1` si estimée) : toutes les vues restent inchangées. Un flux sans source se comporte comme avant.
  Code : `flowmon/sources.py` (résolveur + méthodes ; `refresh_all` est le point d'entrée), `api/routes_sources.py`, `estimated_share` / `source_kind` dans graphe / séries / coûts, `GET /coverage`. Front : `features/sources/*` (gestion), `lib/provenance.ts` + `components/Provenance.tsx` (≈ et pointillés = valeur estimée).
  Démo : 5 flux à sources, pannes simulées. `flowmon load-config` avant `serve` / `simulate`. Retirer une source recalcule l'historique sans elle : utiliser `valid_to` pour la clore.
- **Pleins de tout stock livré (flux F, `NOTES_F.md`)** : un plein = hausse du niveau d'un stock dont l'entrée `computed` vient d'une zone `boundary: in` (fournisseur) ; un stock rempli par un équipement interne (`silo_pse`) n'en a jamais, quelle que soit la ressource. Exemple détaillé avec la citerne de mazout : `citerne_mazout` est un stock `storage` AVEC capteur de niveau (`storage_reading`, niveau de fin d'heure) et un flux de livraison `fournisseur_mazout -> citerne_mazout`
  (`measurement_mode: computed`). Quand le niveau monte, un plein est DÉTECTÉ (`storage_refill`, `flowmon/storage.py`) et son prix se saisit dans la section « Pleins et livraisons » de l'écran Prix (`#/prix?section=pleins`)
  (`finance.edit` = admin, manager ; `finance.read` pour la liste). Prix par litre (le total se déduit), jamais 0. Les coûts restent calculés : chaque prix saisi recalcule des tarifs dérivés `plein_<id>` (prix moyen
  pondéré du stock) et `achat_<id>` (facture du jour du plein) ; un plein non chiffré n'a pas de tarif. Recoupement niveau / débitmètre sur `GET /storage/{code}/consistency` (heures sans plein, ok <= 3 %, warning <= 8 %).
  Simulation : `flowmon/tank_sim.py` + bloc `tanks:` du YAML de simulation (déterministe ; `flowmon simulate` rejoue niveau, pleins et prix saisis) ; elle disparaît avec le vrai capteur, qui écrira `storage_reading`.
- **Paramètres de l'usine / édition de projet (`NOTES_N.md`)** : page `#/settings` (icône d'engrenage dans l'en-tête, `?section=identity|region|hours|measures|danger`) : identité (UN nom, unique entre projets (comparaison sans casse ni accents ni espaces superflus, 409 `name_taken`) et NON traduit : `site.name` chaîne, `name_i18n` NULL ; + `site.description`, migration `018_site_description.sql`), région et unités (fuseau MODIFIABLE (`PATCH /site {timezone}`, `config.edit`, audit `config.timezone_change`, recrée l'agrégat journalier, redistribue les sources manuelles, refusé si la simulation tourne ; TimescaleDB non vérifié) ; devise en lecture seule), horaires d'ouverture (ex-onglet « Horaires » des Alertes, mêmes routes `GET/PUT /site/schedule`), mesures (lecture seule), zone sensible (suppression, `users.manage`). API : `GET /site/settings`, `PATCH /site` (`{name, description}`, `config.edit` ; écrit le YAML du projet via `config_edit.update_site` ET la base ET `public.project.name`), `POST /projects` (+ `timezone`, `currency`), `POST /projects/{code}/delete` avec `{confirm, password}` (double confirmation : code de l'usine puis mot de passe du compte, vérifié côté serveur ; admin seul ; jamais le projet par défaut ; supprime schéma, fichier YAML, ligne `project` ; remplace l'ancien `DELETE`, voir NOTES_O §9.3). Chaque rubrique a une description et un lien vers la page de doc `projet`. Le pointillé des flux estimés est retiré (`provenanceDash` : trait plein, « ≈ » conservé ; un flux à zéro garde ses tirets). `db/schema.sql` s'applique en entier sur une base vierge (la clé étrangère `tariff.created_by` est ajoutée après le bloc GLOBAL).
- **Administration : journal d'audit, comptes, données (`NOTES_N.md` §7, RÉALISÉ le 23/11/2026)** : demandé par le client (équivalent d'une vue admin type Django, sans accès libre aux tables). Trois chantiers validés par Victor le 23/11/2026 : (1) journal d'audit append-only `audit_log` (table COMMUNE, migration 019, `audit.record(...)` appelé dans la transaction du changement, jamais de secret, test de couverture de toutes les routes d'écriture, permission `audit.read` = admin) ; (2) comptes complets (créer, modifier nom / e-mail, supprimer un compte désactivé, sessions et déconnexion forcée, e-mail d'alerte d'un autre compte ; migration 020) ; (3) vue « Données » : valeurs horaires brutes d'un flux et correction avec motif (`measurement_correction`, migration 021, permission `data.correct` = admin + manager ; la correction écrit `measurement` avec `origin='manual'` et `source_id NULL`, que le résolveur n'écrase jamais ; annulable). Écran `#/admin?section=accounts|audit|data`. Hors périmètre : rôles personnalisés et accès par usine (point 4). Questions ouvertes au client : NOTES_N §7.7. Non vérifié (TimescaleDB absent du bac à sable) : rafraîchissement de l'agrégat par fenêtre et UPDATE sur tranche compressée (409 `compressed_range` prévu). Page de doc `administration` réécrite (3 captures).
- **Alertes (lot 1, `NOTES_M.md` §5)** : horaires de l'usine (`site_hours`, `site_closure`, YAML `site.hours` / `site.closures`, `flowmon/schedule.py`, `GET/PUT /site/schedule`) ; table `alert` (cycle ouverte -> acquittée -> résolue, `dedupe_key`, hystérésis `clear_hours`, jamais supprimée), `alert_rule` (écarts aux valeurs par défaut), `alert_notification` ; migration `017_alerts.sql` (+ `flow.low_level_pct`). Destinataires des e-mails : table GLOBALE `public.alert_recipient` (par usine : un compte actif OU une adresse libre + langue, gravité minimale ; migrations `026` global, `027` rattache `alert_notification.recipient_id`, reprise des anciens réglages `app_user.alert_email|alert_min_severity` puis colonnes supprimées) ; routes `GET|POST /alert-recipients`, `PATCH|DELETE /alert-recipients/{id}` (`users.manage`, journalisées `config.alert_recipient_*`) ; écran Administration > Notifications (pas de réglage personnel). Module `flowmon/alerts.py` : 7 règles (`no_data`, `off_hours_consumption`, `abnormal_high`, `max_exceeded`, `stock_low`, `source_fallback`, `source_drift`), fonctions pures + `evaluate` incrémental (appelé par `live.py`) + `backfill` (rejeu par `flowmon simulate`) ; CLI `flowmon alerts evaluate|list`. Le message d'une alerte est une clé `alerts.msg.*` + paramètres (traduits côté front, `features/alerts/messages.ts`). Absent n'est jamais 0 ; sans horaires déclarés la règle « hors ouverture » est inactive. E-mail : `flowmon/notify.py`, SMTP par variables `FLOWMON_SMTP_*` (dans `.env` : `SMTP_*`, mappées par le compose) UNIQUEMENT dans `.env` (jamais dans le dépôt) ; sans SMTP = journalisé `skipped`. Permission `alerts.ack` (admin, manager, ouvrier). Front : `#/alerts` (onglets Alertes / Règles), pastille de navigation (`GET /alerts/summary`, 60 s). Démo : un cas ouvert par règle au 18/11/2026 12 h (`flowmon simulate --days 60 --end "2026-11-18 12:00"`, NOTES_K §10). Le champ « max » d'un flux de consommation déclenche `max_exceeded`. Doc : page `alertes.fr.md`.
- **Démo cohérente (`NOTES_L.md` §A)** : aucun flux `measured` sans capteur déclaré ; tous ont un capteur `protocol: simulated` (affiché « Simulé » dans Flux, pastille « Données simulées » dans l'en-tête ; `/flows/overview.simulated`, `/site.measurements.simulated`). Seuls les flux `computed` (bilans) sont écrits directement. Les 4 flux « sans capteur » de la démo sont des scénarios volontaires (sans valeur mesurée, jamais 0). Une valeur sans source n'existe pas.
- **Capteur de niveau déclaré, livraisons saisies, niveau déduit (`NOTES_L.md` §B)** : le capteur de niveau se déclare sur l'équipement (`level_sensor: { code, protocol, status, model }`, ligne de `sensor` avec `entity_code` + `resource_code`, `flow_id` NULL). Un stock livré SANS capteur déclaré est en niveau DÉDUIT (`storage.level_mode`) : niveau = dernier relevé de jauge (`storage_gauge`) + livraisons saisies (`storage_delivery`) - sorties mesurées, heure par heure, affiché « ≈ » (`estimated`) ; sans relevé de jauge il n'y a pas de niveau (jamais 0) ; une mesure de sortie manquante interrompt la déduction jusqu'au relevé suivant. Saisie (`POST /storage/{code}/deliveries|gauges`) : `finance.edit` ; lecture : `finance.read` ; `GET /storage/stocks`, `/state`, `/level`, `/consistency` : `data.read`. Une livraison saisie est AUSSI la mesure du flux de livraison de son heure (jamais en double d'un plein détecté : `refill_exists`) et crée les tarifs `plein_d<id>` / `achat_d<id>`. Démo : `stock_sel` (sel de régénération, sans capteur) alimenté par un « opérateur » simulé (`operator: true` dans `tanks:`) ; migration `016_storage_deliveries.sql`.
- Mobile : application web responsive / PWA (pas d'application native).
- Hébergement : hébergeur externe (à choisir plus tard).

## Stack prévue

| Couche | Choix |
|---|---|
| Base | PostgreSQL 16 + TimescaleDB (Docker) |
| Backend | Python + FastAPI (package `flowmon` existant : config, loader, simulateur, CLI) |
| Front | React + TypeScript + Vite, **React Flow** + **elkjs** (diagramme, placement automatique), **Apache ECharts** (couches), TanStack Query |
| Déploiement | Docker Compose |

## État actuel

Fait : schéma SQL, configuration YAML de l'usine démo (12 ressources, 21 entités, 34 flux, 9 tarifs, 1 série de prix),
validation + loader idempotent, simulateur cohérent (bilans respectés, fuites d'air 24 h/24, dérive du compresseur,
silo équilibré chaque jour, prix du marché simulés), CLI (`check-config`, `load-config`, `simulate`, `status`),
**API FastAPI** (`backend/flowmon/api/`, routes sous `/api/v1`, `flowmon serve`, doc sur `/docs`),
tests pytest, dont une partie sur une base `*_test` (`TEST_DATABASE_URL`, la base est VIDÉE ; aides communes dans `tests/helpers.py`) +
`backend/scripts/verify_costs.py` (27 contrôles SQL). Vérifié sur PostgreSQL 16.
Règles de l'API : périodes en dates locales (from inclus, to exclu), converties en UTC en interne (ne jamais soustraire deux dates de
même fuseau : faux au changement d'heure) ; connexions avec `jit=off` (le JIT PostgreSQL multiplie par 20 le temps des vues de coûts) ;
`/graph` renvoie tout et le navigateur filtre.

Vérifié sur TimescaleDB (23/12/2026) : schéma complet et changement de fuseau. Non vérifié : correction d'une valeur sur une
tranche compressée.

**Front (`frontend/`, version 1.2 faite)** : vue d'usine + écran « Consommations » (ex-« Couches ») + filtre commun (arbre à cases usine > zone > machine,
ressources groupées par famille, pertes), thème clair/sombre, mobile, icônes SVG (lucide-react), vue schématique, euros. Détails à respecter :
- Le diagramme est placé par **elkjs** (algorithme en couches, zones imbriquées, `INCLUDE_CHILDREN`, tracés orthogonaux
  `elk.json.edgeCoords: ROOT`) : le placement dépend de la structure et du repli des zones, **jamais des filtres** (les positions
  restent stables quand on coche/décoche). Une zone = un groupe (les zones frontière « Extérieur : Input / Output » sont des zones comme les autres ; `nodeRoles` déduit origine / extérieur / stock). Nœuds non déplaçables (les tracés ELK ne suivraient pas).
- Niveaux de détail pilotés par le zoom (`lod` 0/1/2, seuils 0,42 et 0,9 dans `FactoryView.tsx`). Épaisseur des flèches relative au plus
  gros flux de la MÊME ressource. Repli d'une zone = agrégation côté navigateur (`aggregateEdges`), pas d'appel `level=zones`.
- Graphe en couches (`buildLayers.ts`) : pour une ressource, une entité d'origine « fournit », une entité de destination « reçoit » ;
  un équipement qui reçoit la ressource en `transit` ou `storage` est un relais (pas de couche de production, et ce qu'il reçoit n'est pas une consommation : sinon double compte) ; couche « consommation » = lignes d'usage `consumption`. Palette de 8 teintes fixes
  (`palette.ts`), au-delà « Autres » ; teintes attribuées PAR RANG parmi les entités qui ont des données sur la période (consommateurs d'abord ; `assignSlots`, revue UX étape 2), calculées sur les quantités et avant les filtres : filtrer ou passer en euros ne repeint pas.
- Heures toujours dans le fuseau de l'usine (`lib/time.ts`), jamais celui du navigateur ; instants envoyés à l'API en ISO UTC.
- Filtres : on mémorise ce qui est MASQUÉ (localStorage `flowmon.filters.v1`).
- Menus : `CheckTreeSelect` générique (props `root`, `hidden`, `onChange`, `iconOf`...) ; `ZoneTreeSelect` et `ResourceTreeSelect` (groupes
  = catégories) en sont des habillages. Les icônes sont teintées par `useIconColor()` (couleur de la
  ressource, éclaircie de 0,42 en thème sombre).
- Vue schématique (`filters.schematic`, refaite le 23/12/2026) : symboles techniques sans carte (`SCHEMA_SIZE` 46, `lib/symbols.tsx`, noms `tech-*`), nom à l'extérieur du
  symbole (dessous, ou à droite en vertical : `schemaLabel`), conduites d'épaisseur unique (`SCHEMA_LINE`). Dans `layout.ts`, un PORT ELK par ressource et par sens : les flux qui
  le partagent forment une conduite qui se ramifie. Gris = flux nul ou sans valeur, tirets = perte, niveau connu = remplissage de la cuve. `schemaSymbol()` traduit les pictogrammes
  Lucide déjà choisis en symbole équivalent. lod forcé à 1, clé de layout préfixée `S`/`D`, mêmes filtres et même panneau. Téléphone : cadrage sur la première zone de l'usine.
- Mode euros (`filters.euro`) : montants sur flèches/pastilles/panneau. Ne valorise que
  les ressources `valuation: tariff`. Direct = `at` nul, rafraîchi toutes les 60 s.
- Filtres mémorisés dans `flowmon.filters.v2` (`state/storage.ts`, fonctions pures testées) : masqués + showLosses/animate/euro, et
  `schematic` / `direction` valant `null` tant que la personne n'a rien choisi (= suivre l'appareil : `resolveSchematic`,
  `resolveDirection`). L'ancienne clé `v1` est relue une fois (son `schematic:false` n'était que le défaut : ignoré).
- **Mode téléphone** = `COMPACT_QUERY` dans `lib/useMedia.ts`, la même requête que tous les `@media` de `styles.css` : largeur <= 760 px,
  ou hauteur <= 520 px avec pointeur tactile (téléphone en travers). Défauts : vue schématique ; sens vertical (`DOWN`) seulement si
  en plus l'écran est en portrait. Barre `.mbar` de 40 px + enveloppe `#app-chrome` (`display: contents` sur ordinateur ; sur téléphone
  masquée, ou feuille `position: fixed` par-dessus le diagramme avec `.chrome-backdrop`). Le menu s'ouvre/ferme via l'état `menuOpen`
  de `App.tsx` (jamais mémorisé : toujours rangé au chargement ; se ferme au changement d'écran, au toucher du fond, avec Échap).
- Diagramme : `ReactFlow` est enveloppé dans `.canvas-area` (haut = `--tools-h`) car React Flow impose `height:100%` en
  ligne, qui ignorait toute marge. Sur téléphone la rangée `.canvas-tools` est réservée (`--tools-h: 44px`), elle ne recouvre plus rien.
- Commandes : `cd frontend; npm install; npm run dev` (proxy `/api` vers `flowmon serve`), `npm test` (vitest), `npm run build`.
  `npm install` est obligatoire après la mise à jour qui ajoute `lucide-react`.
- **Fiche d'un équipement** (`#/consommations?entity=`, `features/layers/EquipmentSheet.tsx`, calculs purs `sheet.ts`) : remplace le diagramme de Sankey (retiré, revue UX étape 4). Input / Output par ressource et par flux ; barres jamais comparées entre ressources ; « aucune valeur » (jamais 0) ; rendement seulement pour une conversion déclarée (`conversions:`), calculé sur les heures où tous ses flux sont mesurés ; coûts via `GET /entities/{code}/flows`, séries via `/entities/{code}/series` ; relais = entrée / sorties / écart, un stock n'a pas d'écart.
- **Couches : chiffres justes (revue UX du 07/12/2026, étape 1)** : les séries de l'écran sont demandées HEURE PAR HEURE et regroupées côté navigateur (`features/layers/buckets.ts`) : toute la période est dessinée, barres sans mesure grisées, barres incomplètes marquées (« 5 h/24 »), bandeau `PeriodNote` (couverture des mesures et, en euros, des prix). « Non attribué » (`unattributed.ts`) = Input − Output (pertes comprises) d'un relais : équipement interne (hors zone frontière) dont tous les Input de la ressource sont `transit`, hors boucle ; calcul horaire, heure ignorée si un Input manque ; affiché « Non mesuré », TOUJOURS visible (aussi en euros, chiffré au prix de chaque heure, marqué ≈) ; absent du CSV. Avec un relais, chiffres et classement comparent tous les équipements sur les mêmes heures (`commonHours`). La boucle ne se cherche qu'à l'intérieur (un tableau qui injecte reste un relais). En euros, seuls les flux AFFICHÉS comptent (`priceCoverage` : heures complètes / heures avec un montant ; une barre n'est vide que sans aucun montant). Période dessinée : 1100 jours au plus (`MAX_PERIOD_DAYS`). Coût mesuré des séries horaires : ~0,8 s et ~400 ko compressés par an et par ressource (électricité) ; les séries EN EUROS sont lentes quel que soit le pas (~27 s pour un an, vue `v_flow_cost`, antérieur à ce changement). Étape 2 faite : « Consommation » par défaut, réglages « Tracé » et « Pas » retirés (bascule Par jour / Par heure jusqu'à 100 jours), pas de bordure sur les barres de moins de 10 px. Étape 3 faite : l'écran est une vue d'ensemble par ressource (`Overview.tsx` + `OverviewParts.tsx`, calculs purs `figures.ts` : classement, origines, heures de fermeture = même règle que `schedule.py`, heure en partie ouverte = ouverte), la fiche d'un équipement s'ouvre par `#/consommations?entity=` ; lectures Bilan / Production et bascule « Par ressource / Par équipement » retirées ; pas de comparaison à la période précédente (reportée). Étape 4 faite : voir la ligne « Fiche d'un équipement ». Étape 5 faite : l'écran s'appelle **Consommations** (en « Consumption », it « Consumi »), adresse `#/consommations` ; `#/couches` y redirige. Les noms internes restent (`features/layers/`, clés `layers.*`, page de doc `couches`). Revue UX terminée, hors comparaison à la période précédente.
- **Comptes (flux E)** : `AuthProvider` (`auth/AuthContext.tsx`) enveloppe tout ; `AuthGate` ne monte l'application (donc ne lance AUCUNE requête de données) que si `resolveAuthState(health, me)` vaut `ready` ou `off` (`auth/model.ts`). On réagit aux CODES d'erreur (`api/client.ts` : 401 `not_authenticated` = session perdue, 403 `must_change_password`), jamais au seul statut ; un 401 `invalid_credentials` n'est PAS une session perdue. Le cache TanStack est vidé à chaque connexion/déconnexion. Messages d'erreur issus du `code` (`auth/errors.ts`). Langue du compte prioritaire à la connexion (`applyAccountLanguage`). Page `#/admin` (`features/admin/`, permission `users.manage`). i18n : le test exige des clés écrites en toutes lettres (pas de `` t(`x.${v}`) ``). Détails : `NOTES_E.md`.
- **Facture (`#/facture`, ex-Coûts ; `#/couts` redirige ; DECISIONS.md 07/12)** : combien l'usine paie, pour quoi, et l'évolution. `features/costs/` (`model.ts` pur + `costs.test.ts`, `CostCharts.tsx`, `CostsView.tsx`), alimenté par `/costs/bill` (pas jour/semaine/mois selon la durée, + `granularity=total`) et `/costs/compare`. Pas de coût par équipement (il est sur Consommations, bouton €) ; les pleins à chiffrer sont sur Prix (rappel « N pleins à chiffrer » avec lien). Pas de barre de filtres sur cet écran (`noToolbar` dans `App.tsx`). Nom d'un scénario = code humanisé (`actual` = « Contrat actuel », clé `costs.scenario.actual`).
- Reste côté front : qualité des données (/data-quality), PWA (manifeste + service worker),
  positions imposées dans le YAML (`position:` optionnel) pour corriger un placement, saisie des commandes/livraisons (valorisation en
  euros des autres ressources), mise en page du schéma plus étroite pour les téléphones (aujourd'hui l'ensemble est cadré très petit, on zoome au doigt).

Prochaines étapes :
1. (fait) API FastAPI. Seule `/data-quality` n'a pas encore d'écran.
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
  déterministe (graine + heure) et équilibre le silo par jour local ; ne pas casser ces deux propriétés (tests). Il tourne en continu dans `flowmon serve --simulate` (éteint par défaut).
- **RÈGLE (Victor, 03/12/2026) : on n'invente rien.** Le produit se rapproche de l'implémentation avec de vrais capteurs ; ce n'est plus une maquette. Ne rien ajouter qui ne puisse pas être reproduit par le client dans l'application (réglage, saisie, calcul réel) : pas de valeur, de scénario, d'écart ou de seuil posé « en dur » dans la démo ou dans le simulateur pour faire joli. Si une fonction n'est pas réellement implémentée, elle n'existe pas à l'écran (et pas dans la doc). Toute donnée issue du simulateur doit être signalée comme telle. Le simulateur ne reçoit plus de nouveaux scénarios ; il reste un outil de démonstration et de test, destiné à disparaître avec les vrais capteurs.
- **Décisions : `DECISIONS.md`** (une entrée par décision : date, décision, raison, ce qui est reporté). Le lire avant de proposer une fonctionnalité ; y ajouter chaque nouvelle décision de Victor.
- Analyse du 03/12/2026 (TODO O1 à O18, ordre de priorité, Kanban, avis sur flux calculés / stocks / prix / capteurs réels / seuils / suppression d'usine) : voir `NOTES_O.md`. Rien n'est codé tant que Victor n'a pas donné son accord tâche par tâche.
- Un test de base de données manuel existe : `python backend/scripts/verify_costs.py` (voir son en-tête).

## Commandes

```powershell
docker compose up -d
.venv\Scripts\Activate.ps1
flowmon load-config config\usine_demo.yaml
flowmon create-user --email vous@exemple.be --role admin   # premier administrateur
flowmon simulate --days 90                                  # historique de départ + prix du marché (facultatif)
flowmon serve                                               # API seule (simulation éteinte par défaut)
flowmon serve --simulate                                    # API + simulation en continu (En direct)
flowmon serve --no-auth                                     # développement sans connexion
flowmon simulate --live                                     # simulation seule, au premier plan
docker compose down -v      # SEULEMENT pour repartir de zéro (efface la base) : obligatoire si db\schema.sql a changé
flowmon status
cd backend; pytest
```
- Page « Flux » (`#/flux`, `features/flows/*`) : liste de tous les flux et fiche en 3 étapes (Trajet / Valeur / Contrôle) ; `GET /flows/overview`, `PATCH /flows/{code}` (usage, max, perte, description ; le trajet ne change pas). Dérive capteur ↔ estimation : événements `drift` (`flow_source_event`), tolérance `drift_tolerance_pct` par source (défaut 15 %, 0 = désactivé), comparaison sur 24 h glissantes (≥ 6 h communes). Contrat : NOTES_H.md §11.
- **Simulation de démo enrichie (`NOTES_K.md`)** : 30 cas d'usage datés (incidents, météo, prix négatifs / sans prix, stocks, bascules et dérives, trous de données) pilotés par `config/usine_demo.simulation.yaml` (`incidents:`, `weather.overrides`, `data_gaps`, `prices.*.events`, `sensors.*.bias_changes`, `tanks.*.delays`...) ; catalogue + où les observer dans l'app : NOTES_K.md ; décalage des dates : §9.
- **Documentation livrée** (`backend/flowmon/wiki_pages/`, 49 pages en français, refaite le 23/12/2026) : `<slug>.fr.md` avec `title`, `parent`, `order` ; images dans `img/`. Chargée dans TOUTES les usines par `flowmon load-docs` (au démarrage du conteneur) et à la création d'une usine ; une page modifiée dans l'application n'est pas écrasée, sauf `--force` (qui remet aussi le rangement livré). Toute fonction ajoutée ou changée met à jour sa page ; jamais de fonction prévue. `test_wiki.py` contrôle liens, dossiers et images. Slugs utilisés par le code : `projet`, `equipements`, `capteurs`.

- **Suppression depuis l'application (23/12/2026)** : `DELETE /resources|zones|entities|flows/{code}` (`config.edit`, journalisées `config.*_delete`) retirent l'élément du YAML ; `loader` le passe à `active = FALSE` (migration 030 : `resource.active`, `zone.active`), l'historique et les factures passées restent. 409 `in_use` + `errors` (noms bloquants). Front : `features/edit/DeleteItem.tsx`.
- **Nom d'une source** : DÉDUIT à la lecture (`flowmon/source_names.py`, fr/en/it : méthode + donnée principale), jamais stocké ; seul un capteur a un nom saisi facultatif (API `custom_name`). Lire un nom de source = `source_names(conn)[code]`, jamais `flow_source.name`. Le `name` d'une estimation ou d'un relevé dans le YAML n'est pas affiché.
- **Vocabulaire** : « projet » = ce qu'on crée, choisit, règle, supprime ; « usine » = le lieu réel.
- **Mémoire des écrans** : tout réglage d'écran (recherche, filtre, tri, période) utilise `useRemembered(clé, défaut)` (`state/remember.ts`, sessionStorage, par projet), jamais un simple `useState` ; adresse et défilement par écran : `state/screenMemory.ts`. Aller à un autre écran = un vrai `<a href>` ; ligne de tableau : `rowLink` (`lib/openLink.ts`) ; chiffre issu d'un flux : `FlowLink`.
- **Source manuelle « quantité par jour » (NOTES_O §13)** : `params.entry: day`, table `flow_source_day` (migration 023), routes `GET /sources/{code}/days`, `PUT|DELETE /sources/{code}/days/{day}` (`data.correct`), répartition par `refresh_manual`.
- **Entrée des données réelles (NOTES_O §15, O6)** : `sensor` (+ `nature` index|rate, `factor`, `rollover`, `max_gap_minutes`), table `sensor_reading` (migration 024), jetons `ingest_token` (GLOBAL, migration 025 ; `fmi_…`, SHA-256, affiché une fois), `POST /ingest/readings` (Bearer, 5 000 lectures, 60 appels/min/jeton), `GET /sensors`, `GET|POST /ingest/tokens`, `DELETE /ingest/tokens/{id}`, CLI `flowmon ingest-token`, module `ingest.py` (agrégation horaire UTC : heure incomplète = pas de ligne ; écrit `flow_source_value` origin `sensor` puis `refresh_all`). Écran jetons / état des capteurs : Administration > Capteurs (O8 fait, `features/admin/sensors/`, droit `config.edit` ; `/sensors` renvoie aussi les noms traduits `from_name(s)`, `to_name(s)`, `level_entity_name(s)`). Pas encore : recalcul périodique des capteurs muets (O22).
- **Vague 5 (NOTES_O §17-18)** : O24 capteurs de niveau reçus par `/ingest/readings` (niveau de fin d'heure dans `storage_reading`, origin `sensor`, détection des pleins ; `level_sensor:` du YAML accepte `factor`, `max_gap_minutes`) ; O22 `scheduler.py` : passe horaire refresh_all + alerts.evaluate par projet (verrou, `FLOWMON_SCHEDULER`, `--no-scheduler`, CLI `flowmon evaluate`). Image Docker : versions figées par `backend/constraints.txt`.
- **Silence des capteurs et faux pleins (DECISIONS.md, 22/12/2026)** : un plein n'est créé que si la hausse tient `storage.CONFIRM_HOURS` (3 h) ; `sync_refills` retire les pleins `pending` qui étaient des sauts. Niveau « tenu » (copie de la dernière lecture, `effective_levels`, `estimated` + `since`) ≠ mesure : `stock_balance` attend la lecture suivante (`balance_levels`) et répartit sur le silence. Index : silence entre deux lectures = moyenne, `quality = 1`. État d'un capteur = `max(3 h, max_gap_minutes)`. `flowmon evaluate --hours N` rejoue les lectures brutes (`ingest.recompute_window`). Graphique des sources : `buildComparison` / `comparisonStrokes` (`features/sources/model.ts`).
- **Collecteur Home Assistant (O9, `collector/`)** : package Python autonome (bibliothèque standard seule, aucun import du backend) + module complémentaire HA `collector/ha-addon/flowmon_collector/` (le Supervisor exige `repository.yaml` à la RACINE du dépôt : ne pas le déplacer). Le dossier du module contient une COPIE du package (contexte Docker du Supervisor) : après toute modification, `python collector/sync_addon.py` + `version` de `config.yaml` ; tests `cd collector && python -m pytest`. N'envoie que des lectures horodatées par HA (`last_changed`/`last_updated` de l'historique, `last_reported` par le websocket), jamais d'instant fabriqué. Détails et limites : `collector/README.md`.
