# NOTES_M : évaluation du produit et justification auprès de Fixolite (20/11/2026)

## 1. Questions de Fixo et réponses de Victor

Question : « Qu'est-ce qui fait que tu n'as pas pris un service qui existait déjà ? »
Réponse : je n'ai pas trouvé de système qui permettait de faire ça, ou alors à des prix trop élevés.

Question : « Quelle créature va réellement profiter à Fixo et comment ? » (formulation d'origine)
Réponse : maîtrise des coûts, examen des postes qui consomment beaucoup, vue d'ensemble du fonctionnement de l'usine, alertes.

À garder en tête : ces quatre bénéfices annoncés (coûts, gros postes, vue d'ensemble, alertes) sont l'engagement vis-à-vis de Fixo. Les alertes ne sont pas encore faites (voir §3).

## 2. Évaluation du modèle (avis de Claude, sans vraie usine vue)

Solide :
- modèle de flux (ressource, de A vers B, par heure), proche du raisonnement d'un responsable énergie ;
- traçabilité de la valeur (mesurée, estimée, manuelle, dérive) : le point le plus sérieux, car une vraie usine n'a jamais de capteurs partout ;
- prudence : inconnu jamais compté 0, prix inconnu jamais 0 €, coûts calculés à la lecture ;
- stocks (niveau mesuré ou déduit) et dérive capteur / estimation.

À corriger ou à prouver face à une vraie usine :
1. aucune donnée réelle (tout est simulé) : compteurs cumulatifs, remises à zéro, trous, changements d'heure, unités ;
2. pas de quart d'heure : en Belgique, le tarif capacité repose sur la pointe au quart d'heure ; l'heure est trop grossière pour l'électricité ;
3. pas d'indicateur de performance : consommation spécifique (kWh par tonne produite), référence, correction production / météo ;
4. pertes inventées par le simulateur, pas de vrai bilan (voir NOTES_L §H) ;
5. pas d'alertes ni de rapports exportables pour un audit ;
6. exploitation : réseau d'usine sans connexion entrante, donc collecteur sur site qui envoie vers l'extérieur (prévu NOTES_L §C, pas fait).

Où l'on est « au feeling » : surtout dans les priorités, pas dans le modèle. Rien ne prouve que les gens d'usine veulent d'abord une vue de flux plutôt qu'une consommation spécifique avec alertes.

## 3. Suite recommandée

- Brancher UN vrai flux (compteur électrique, même par import CSV) : meilleur test du modèle.
- Montrer l'outil à une ou deux personnes d'usine (énergie, maintenance, production), trois questions : qu'est-ce que vous regardez chaque jour ; quelle décision ça vous aide à prendre ; qu'est-ce qui vous manque.
- Décisions encore ouvertes pour l'ingestion : cadence des relevés bruts (envisager le quart d'heure), nature des compteurs (cumulatifs ou instantanés), fuseau horaire.
- À préparer sur demande : guide d'entretien et critères du test avec un vrai compteur.

## 4. Alertes : plan validé le 20/11/2026 (priorité 1, pour la démo ; ensuite : terrain pour brancher les capteurs = NOTES_L §C)

Décisions de Victor : alertes en priorité pour la démo ; e-mail suffit comme notification ; horaires d'ouverture / fermeture réglables dans les paramètres de l'usine par un tableau hebdomadaire.
Réponse de Claude sur les horaires : nécessaires. « Consommation hors production » se définit par rapport aux heures d'ouverture, plus fiable que de déduire l'arrêt de la production mesurée ; elles servent aussi à éviter les fausses alertes et plus tard aux indicateurs (consommation par heure ouvrée). Une consommation hors ouverture n'est pas forcément anormale (froid, veille, fuites d'air) : la règle compare à un niveau habituel, pas à zéro.

Lots : (1) moteur + écran + règles + horaires + e-mail + démo ; (2) réduction du bruit avancée (regroupement fin, arrêts planifiés par équipement) ; (3) autres canaux (téléphone, webhook). Ce document fige le lot 1.

## 5. Contrat technique du lot 1 (backend = agent alerts-back ; frontend = agent alerts-front)

### 5.1 Horaires de l'usine
- Table `site_hours` (weekday 1..7 ISO, start_time TIME, end_time TIME, plusieurs intervalles par jour possibles, heures LOCALES du site `site.timezone`, fin exclue, pas de passage minuit : un poste de nuit s'écrit en deux intervalles sur deux jours) et `site_closure` (id, date_from, date_to inclus, label, kind `closed`|`open` : ouverture exceptionnelle). Migration `017_alerts.sql` + `schema.sql` (section 10, identique).
- Par défaut (site sans horaires) : pas d'horaires déclarés = aucune règle « hors ouverture » (règle inactive, jamais « toujours fermé »).
- YAML : `site.hours: { mon: ["06:00-22:00"], tue: [...], ..., sun: [] }` et `site.closures: [{ from: 2026-12-24, to: 2027-01-02, label: "Fermeture annuelle" }]` ; `origin` file|app comme les sources (le chargement du fichier n'écrase pas ce qui a été modifié dans l'application).
- Fonction partagée `is_open(ts_utc) -> bool|None` (None = horaires non déclarés) dans `flowmon/schedule.py`. Démo : horaires cohérents avec les plannings du simulateur (`schedules` de usine_demo.simulation.yaml) ; jours fériés belges déjà gérés par le simulateur = fermetures.
- API : `GET /site/schedule` (data.read) -> `{"timezone": "...", "weekly": {"1": [["06:00","22:00"]], ..., "7": []}, "closures": [{"id": 1, "from": "2026-12-24", "to": "2027-01-02", "label": "...", "kind": "closed"}], "declared": true}` ; `PUT /site/schedule` (config.edit) même corps (sans `declared`), remplace tout, valide (début < fin, pas de chevauchement).

### 5.2 Modèle d'alerte (migration 017)
- `alert` : `alert_id`, `rule` (code), `severity` (`info`|`warning`|`critical`), `flow_id` NULL, `entity_code` NULL, `resource_code` NULL, `started_at` TIMESTAMPTZ (première heure concernée), `last_seen_at`, `ended_at` NULL, `status` (`open`|`acknowledged`|`resolved`), `dedupe_key` TEXT (unique tant que l'alerte n'est pas résolue : index unique partiel), `detail` JSONB, `ack_user` NULL, `ack_at` NULL, `ack_comment` NULL, `notified_at` NULL.
- Cycle de vie : ouverte -> (acquittée) -> résolue automatiquement quand la règle n'est plus vraie pendant `clear_hours` heures consécutives (hystérésis) ; une alerte acquittée ne renotifie pas ; si la condition revient après résolution : NOUVELLE alerte. Jamais de suppression (historique d'audit).
- `alert_rule` : `rule` PK, `enabled` BOOL, `severity`, `params` JSONB (valeurs par défaut en code ; la ligne ne contient que les écarts), `updated_by`, `updated_at`. Réglage par règle (pas par flux) au lot 1 ; une surcharge par flux est prévue (`alert_rule_override`, lot 2), ne pas la faire.

### 5.3 Règles du lot 1 (module `flowmon/alerts.py`, une fonction pure par règle testable sans base)
Une valeur absente n'est JAMAIS traitée comme 0. Une règle n'évalue que les heures complètes déjà écrites.
1. `no_data` : un flux actif de mode `measured` n'a aucune valeur (aucune source ne répond) depuis `hours` (défaut 3) heures. gravité `warning` (`critical` à 12 h). Pas d'alerte pour les flux `computed`.
2. `off_hours_consumption` : flux d'usage `consumption`, heure FERMÉE (schedule) : valeur > `ratio` (défaut 0,35) x niveau habituel d'ouverture (médiane des heures ouvertes des 14 jours précédents ; au moins 24 heures ouvertes de référence, sinon pas d'évaluation) pendant `min_hours` (défaut 2) heures consécutives. Ignorée si horaires non déclarés ou jour de fermeture déclaré (arrêt planifié). `warning`.
3. `abnormal_high` : valeur > médiane + `k` x MAD (défaut 4, MAD mise à l'échelle 1,4826) des mêmes (jour de semaine, heure) sur les 8 semaines précédentes (au moins 4 points) pendant `min_hours` (défaut 2) heures consécutives. `warning`. Ignorée pendant les fermetures déclarées.
4. `max_exceeded` : flux dont `flow.max_quantity` est défini et d'usage `consumption` : valeur horaire > max. `warning`, 1 heure suffit (`min_hours` défaut 1). Le champ « max » cesse d'être informatif ; mettre à jour `edit.flowUsageHint` (fr/en/it) : « ... Une alerte est levée quand la consommation dépasse ce maximum. » et la doc.
5. `stock_low` : stock livré dont le niveau (mesuré ou déduit) < seuil. Nouveau champ `entity_storage.low_level_pct`? NON : utiliser une colonne `flow.low_level_pct NUMERIC` sur l'entrée d'usage `storage` (migration 017, YAML clé `low_pct`, API Flux PATCH `/flows/{code}` accepte `low_pct`), défaut règle 15 %. Niveau absent = pas d'évaluation. `warning` (`critical` sous la moitié du seuil).
6. `source_fallback` et `source_drift` : reprise des événements `flow_source_event` (kind fallback|drift) : une alerte est ouverte / résolue en miroir (`dedupe_key` = `event:<event_id>`), gravité `warning` (dérive) ou `info` (bascule vers une autre source qui répond) ; `critical` si le flux n'a plus aucune source.
- Évaluation : `alerts.evaluate(conn, as_of=None)` incrémentale (idempotente), appelée par `live.py` après chaque heure écrite et par `flowmon simulate` en fin de rejeu (`backfill` heure par heure sur les 60 jours pour que la démo ait un historique d'alertes résolues et quelques alertes ouvertes à la date de référence). Verrou consultatif PostgreSQL distinct de celui de `live.py`.
- Commande CLI : `flowmon alerts evaluate [--since DATE]`, `flowmon alerts list`.

### 5.4 API (auth : lecture `data.read`)
- `GET /alerts?status=open,acknowledged&severity=&rule=&flow=&entity=&since=&limit=100&offset=0` -> `{"total": 12, "rows": [{"id": 7, "rule": "off_hours_consumption", "severity": "warning", "status": "open", "flow": "tableau_elec>compresseur:elec"|null, "entity": "compresseur"|null, "resource": "elec"|null, "title": "...", "started_at": "ISO UTC", "last_seen_at": "...", "ended_at": null, "detail": {...}, "ack": null | {"user": "nom", "at": "...", "comment": "..."}}]}`. `title` est une CLÉ de traduction + paramètres : `"message": {"key": "alerts.msg.off_hours", "params": {...}}` (le front traduit en en/fr/it ; jamais de texte français dans la base).
- `GET /alerts/summary` -> `{"open": 3, "by_severity": {"critical": 0, "warning": 3, "info": 0}, "unacknowledged": 2}` (pour la pastille).
- `POST /alerts/{id}/ack` corps `{"comment": "..."}` (permission NOUVELLE `alerts.ack` : admin, manager, ouvrier ; pas viewer) ; `POST /alerts/{id}/unack` (même permission).
- `GET /alerts/rules` -> `[{"rule": "no_data", "enabled": true, "severity": "warning", "params": {"hours": 3}, "defaults": {"hours": 3}, "param_schema": [{"key": "hours", "type": "int", "min": 1, "max": 48, "unit": "h"}]}]` ; `PUT /alerts/rules/{rule}` corps `{"enabled": true, "severity": "...", "params": {...}}` (`config.edit`, validation par le schéma).
- Destinataires e-mail : colonnes `app_user.alert_email` BOOL défaut FALSE et `app_user.alert_min_severity` TEXT défaut `warning` ; `GET/PUT /me/alert-notifications` (l'utilisateur règle les siens) et `PUT /users/{id}/alert-notifications` (users.manage). 
- Sans authentification (`--no-auth`, démo locale) : tout est accessible comme les autres routes.

### 5.5 E-mail
- `flowmon/notify.py` : SMTP via variables d'environnement `FLOWMON_SMTP_HOST`, `FLOWMON_SMTP_PORT`, `FLOWMON_SMTP_USER`, `FLOWMON_SMTP_PASSWORD`, `FLOWMON_SMTP_FROM`, `FLOWMON_SMTP_STARTTLS` ; JAMAIS de valeur dans le dépôt, les exemples (`env.prod.example` : noms de variables vides seulement), la doc ou les compose (secret : seul `.env` git-ignoré). Sans configuration SMTP : aucune erreur, les envois sont journalisés (« notification non envoyée : SMTP non configuré ») et marqués `skipped`.
- Un seul e-mail par évaluation et par destinataire, regroupant les NOUVELLES alertes (non notifiées) de gravité >= son seuil ; sujet « [flowmon] N nouvelle(s) alerte(s) — <site> » ; corps en texte simple dans la langue du destinataire (`app_user.language` s'il existe, sinon en), liste groupée par équipement, lien vers `FLOWMON_PUBLIC_URL`/#/alerts. Table `alert_notification` (alert_id, user_id, sent_at, status sent|failed|skipped, error). Pas de renvoi pour une alerte acquittée ou déjà notifiée. Pas de notification pour des alertes antérieures à 24 h (rejeu historique : `skipped`).
- Jamais de mot de passe dans les logs. Tests avec un faux SMTP (`smtpd`/serveur local ou monkeypatch), jamais de vrai envoi.

### 5.6 Frontend (agent alerts-front)
- Route `#/alerts` (`?status=`, `?tab=alerts|rules|hours`), entrée de navigation « Alertes » après « Flux » (nav : Usine, Couches, Flux, Alertes, Coûts, Prix, Documentation) avec pastille du nombre d'alertes ouvertes non acquittées (rouge si une critique, sinon orange ; invisible à 0) via `GET /alerts/summary` rafraîchi toutes les 60 s.
- Onglet « Alertes » : filtres (statut ouvert / acquitté / résolu, gravité, règle, recherche), liste (gravité, message traduit, équipement / flux avec lien `#/flux?flow=`, début, durée), détail dépliable (valeurs : mesuré vs attendu, graphique minimal facultatif), bouton Acquitter avec commentaire (si `alerts.ack`), état vide clair.
- Onglet « Règles » (lecture pour tous, modification `canEditConfig`) : une carte par règle (activée, gravité, paramètres avec unité, valeur par défaut, bouton réinitialiser) ; section « Mes notifications » (case « Recevoir les alertes par e-mail », gravité minimale).
- Onglet « Horaires de l'usine » : tableau hebdomadaire (7 lignes, un ou plusieurs intervalles par jour, bouton « copier sur tous les jours ouvrés »), liste des fermetures / ouvertures exceptionnelles (ajout, suppression), enregistrement explicite (pas d'enregistrement à chaque frappe), message sur le fuseau horaire du site ; lecture seule sans `config.edit`.
- Champ « Seuil de stock bas » (`low_pct`) dans le formulaire Flux (étape Trajet, usage Stockage), à côté de « max ».
- i18n en/fr/it, tests (états, filtrage, validation des horaires, pastille), pas de nouvelle dépendance, styles dans le design existant.

### 5.7 Démo et documentation
- Chaque règle a au moins un cas visible à la date de référence 18/11/2026 : voir NOTES_K (catalogue UC) pour réutiliser les incidents existants (`extra_load only_idle`, `data_gaps`, `sensors.outages`, `tanks.delays`...) ; ajouter UC-35.. au catalogue et à `usine_demo.simulation.yaml` si une règle n'a aucun cas. Mettre `max` sur au moins un flux de consommation de la démo pour `max_exceeded` (sans changer le total des flux), `low_pct` sur les citernes.
- Doc (après intégration, par le chef de projet) : page `alertes.fr.md` avec captures ; mise à jour de `couts`/`flux`/`usine` si nécessaire.

### 5.8 Réalisé (backend, agent alerts-back, 22/11/2026) et écarts au contrat
Lot 1 backend livré en entier (§5.1 à §5.5, §5.7), puis les demandes du front de §5.9 appliquées. Aucun commit, aucun secret dans le dépôt, fins de ligne LF. `frontend/` : seule la clé `edit.flowUsageHint` (fr / en / it) a été modifiée. `CLAUDE.md` n'est PAS touché (à mettre à jour par le chef de projet : modules `alerts.py`, `notify.py`, `schedule.py`, `api/routes_alerts.py`, migration 017, commandes `flowmon alerts`).

**Fichiers**
- Base : `db/migrations/017_alerts.sql` et `db/schema.sql` section 10 (même contenu, testé) : `site_hours`, `site_closure`, `site.schedule_origin`, `flow.low_level_pct`, `alert`, `alert_rule`, `alert_notification`, `app_user.alert_email` / `alert_min_severity`. Idempotente (appliquée deux fois dans les tests).
- `backend/flowmon/schedule.py` (horaires, fermetures, `is_open`), `alerts.py` (7 règles, fonctions pures + évaluation + rejeu), `notify.py` (SMTP), `api/routes_alerts.py` (toutes les routes), `config.py` / `loader.py` / `config_edit.py` / `api/routes_flows.py` / `api/routes_edit.py` (horaires du fichier, `low_pct`), `auth/permissions.py` (`alerts.ack`), `live.py` (évaluation après chaque lot d'heures, erreur journalisée jamais bloquante), `cli.py` (`flowmon alerts evaluate|list`, `simulate`).
- Démo : `config/usine_demo.yaml` (`site.hours`, `site.closures`, `low_pct: 20` sur la citerne, `max` : mazout de la chaudière 15 -> **60** (15 levait 998 alertes), électricité du prémousseur **17**, `injection_pv` en `usage: transit`), `config/usine_demo.simulation.yaml` (UC-35), `NOTES_K.md` (UC-35 et §10 : un cas par règle, chiffres).
- `env.prod.example` et `docker-compose.prod.yml` : NOMS de variables seulement (`PUBLIC_URL`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS`, vides), valeurs dans `.env` (git-ignoré, lu aussi par `flowmon` en local).
- Tests : `tests/test_alerts_unit.py` (41, sans base), `tests/test_alerts_db.py` (51, base de test), ajustements (permission dans `test_auth_*`, attente de la fin de passe dans `test_live_db.py`). Suite complète backend : **770 tests verts** (678 avant ce lot), `pytest -q` avec `TEST_DATABASE_URL` sur `flowmon_m_test`, environ 2 min 40.

**Commandes**
`flowmon load-config ../config/usine_demo.yaml` puis `flowmon simulate --days 60` (rejoue aussi les 60 jours d'alertes, sans e-mail) ; la base de la démo à la date de référence : `flowmon simulate --days 60 --end "2026-11-18 12:00"` (`--end` accepte `AAAA-MM-JJ HH:MM` ; « maintenant » = la fin du rejeu). `flowmon alerts evaluate [--since DATE] [--as-of DATE] [--no-notify] [--project CODE]`, `flowmon alerts list [--all] [--limit N]`. Évaluation idempotente : 0,4 s pour 72 h, 1 s pour 60 jours.

**Écarts au contrat (§5.1 à §5.5) et précisions**
1. `title` n'existe pas : le message est `message: {key, params}` seul (§5.9 demande 1).
2. Clés de message : `alerts.msg.off_hours_consumption` (et non `off_hours`) et `alerts.msg.source_none` (flux sans autre source) en plus ; paramètres = nombres BRUTS (voir le tableau ci-dessous), alignés sur `frontend/src/features/alerts/messages.ts`.
3. `GET /alerts/summary` : `open` = alertes en cours (ouvertes + acquittées) ; `by_severity` et `unacknowledged` ne comptent que les NON acquittées (la pastille ne rougit pas pour une critique acquittée).
4. `GET /alerts` : `status`, `severity`, `rule` acceptent une liste séparée par des virgules ; ajout du filtre `resource` ; `since` = alertes encore en cours à cet instant ou terminées après lui ; `limit` de 1 à 500 (défaut 100) ; tri : en cours (ouvertes, puis acquittées), puis résolues, puis gravité, puis récence ; valeur de filtre inconnue = 422 `invalid_filter`. Les alertes de stock (`stock_low`) ont `flow: null` et `entity` = le stock.
5. `ack` : `{user: nom d'affichage, at, comment}` ; `user` vaut `null` sans authentification (le commentaire est conservé). `POST /alerts/{id}/ack` (corps facultatif, commentaire de 500 caractères au plus, vide = aucun) et `/unack` renvoient l'alerte (200). Erreurs : 404 `not_found`, 409 `alert_resolved` / `already_acknowledged` / `not_acknowledged`, 422 commentaire trop long. Une alerte acquittée garde son acquittement en se résolvant ; la même condition qui revient plus tard est une NOUVELLE alerte, non acquittée.
6. `GET /alerts/rules` : paramètres en plus de l'exemple, tous modifiables : `clear_hours` (heures normales avant résolution, 2 par défaut ; toutes les règles de mesure), `critical_hours` (no_data, 12), `min_excess_pct` (abnormal_high, 10 %). Codes de réglages réels : no_data `hours`, `critical_hours`, `clear_hours` ; off_hours_consumption `ratio`, `min_hours`, `clear_hours` ; abnormal_high `k`, `min_hours`, `min_excess_pct`, `clear_hours` ; max_exceeded `min_hours`, `clear_hours` ; stock_low **`low_pct`** (15 %), `clear_hours` ; source_fallback / source_drift : aucun. `PUT /alerts/rules/{rule}` : `enabled`, `severity`, `params` facultatifs (absent = inchangé, `params` partiel fusionné avec l'existant) ; seul l'écart avec le défaut est enregistré ; 422 `rule_invalid` + `errors` (liste) ; 404 règle inconnue. Effet à la prochaine évaluation (pas de recalcul immédiat) ; désactiver une règle résout ses alertes en cours, la réactiver rouvre une NOUVELLE alerte si la condition dure. Gravité des deux règles miroir : `source_fallback` est `info` par défaut et monte à `critical` quand aucune autre source ne prend le relais ; une gravité réglée à la main (toutes règles) remplace ces montées automatiques.
7. Horaires : `GET /site/schedule` = forme du contrat ; `PUT` renvoie la même forme. Fin d'intervalle `"24:00"` acceptée ; des fermetures qui se recoupent sont ACCEPTÉES (la période la plus courte l'emporte, à durée égale l'ouverture exceptionnelle l'emporte sur la fermeture) ; chevauchement de deux intervalles du MÊME jour = 422 `schedule_invalid` + `errors` (messages français). Tous les jours vides et aucune fermeture = `declared: false` (règle « hors ouverture » inactive, jamais « toujours fermé »). L'enregistrement depuis l'application passe l'origine à `app` : `flowmon load-config` n'y touche plus (même principe que les sources) ; origine `file` : le fichier est rechargé à chaque `load-config`.
8. Notifications : `GET/PUT /me/alert-notifications` corps `{alert_email, alert_min_severity}` (PUT partiel) ; la réponse ajoute `smtp_configured` (le serveur sait-il envoyer ?). Sans authentification : 403 `auth_disabled` (pas de compte). `PUT /users/{id}/alert-notifications` : `users.manage`, 404 `not_found`, 403 `auth_disabled` sans authentification (comme les autres routes de comptes).
9. **Règle `off_hours_consumption` : garde-fou ajouté** (non prévu au contrat). Un équipement qui tourne habituellement la nuit (chaudière, compresseur : socle de nuit déjà > 35 % du niveau d'ouverture) levait une alerte permanente depuis le début de l'historique. L'heure n'est donc en infraction que si la valeur dépasse AUSSI 1,5 x son niveau habituel hors ouverture (médiane des heures fermées des 14 jours précédents, au moins 24 heures ; sans cette référence l'heure n'est pas évaluée). Le contrat « > ratio x niveau d'ouverture » reste la première condition.
10. E-mails : une alerte n'est envoyée que si elle est OUVERTE (ni acquittée ni résolue) et a commencé il y a moins de 24 h ; les autres sont marquées `skipped` (rejeu d'historique) ; un échec SMTP est `failed`, retenté à chaque évaluation jusqu'au succès (pas de délai croissant) ; sans SMTP : « notification non envoyée : SMTP non configuré » dans le journal et `skipped`. Le mot de passe n'apparaît ni dans les journaux, ni dans `alert_notification.error`, ni dans `repr`. Sujet « [flowmon] N nouvelle(s) alerte(s) — <site> » dans toutes les langues ; corps dans `app_user.language` (en par défaut).
11. `GET /flows/overview` et `GET /config/editable` (`flows[]`) renvoient `low_pct` (nombre ou `null`) ; `PATCH /flows/{code}` accepte `low_pct` (0 < x < 100 ou `null`) avec `usage: "storage"` dans la même requête ; `low_pct` sur un flux qui n'est pas un stock = 422 ; repasser un flux en consommation efface son `low_pct`.
12. Évaluation : fenêtre de 72 h relue à chaque heure écrite (plus 48 h de contexte) ; une donnée corrigée plus ancienne se rejoue avec `flowmon alerts evaluate --since`. Seuls les flux d'usage `consumption`, ni pertes ni `computed`, sont évalués par `off_hours_consumption`, `abnormal_high` et `max_exceeded` ; `no_data` ne concerne que les flux mesurés déjà vus au moins une fois. Une valeur absente n'est jamais traitée comme 0 (heure « inconnue » : elle n'ouvre ni ne ferme une alerte).

**Messages `alerts.msg.*` (à traduire par le front ; déjà dans `messages.ts` sauf mention)**
| Clé | Paramètres (bruts ; `value`, `expected`, `max`, `level`, `threshold` partagent `unit`) | Règle |
|---|---|---|
| `alerts.msg.no_data` | `hours`, `since` (ISO UTC) | no_data |
| `alerts.msg.off_hours_consumption` | `value`, `expected`, `unit`, `hours` (+ `baseline`, `peak`) | off_hours_consumption |
| `alerts.msg.abnormal_high` | `value`, `expected`, `unit`, `hours` (+ `median`, `peak`) | abnormal_high |
| `alerts.msg.max_exceeded` | `value`, `max`, `unit`, `hours` (+ `peak`) | max_exceeded |
| `alerts.msg.stock_low` | `level`, `threshold` (même unité, ex. kg), `unit` (+ `capacity`, `pct`, `threshold_pct`) | stock_low |
| `alerts.msg.source_fallback` | `source`, `other` (source de remplacement), `since` (+ `source_names`, `other_names` : `{en, fr, it}`) | source_fallback |
| `alerts.msg.source_none` | `source`, `since` (+ `source_names`) | source_fallback sans remplaçant (gravité `critical`) |
| `alerts.msg.source_drift` | `source`, `other` (source de comparaison), `gap_pct`, `tolerance_pct` (+ `source_names`, `other_names`) | source_drift |
Un paramètre inconnu vaut `null` (jamais 0). Les paramètres entre parenthèses ne sont pas lus par le front (ils servent aux e-mails et au détail). Les noms de sources sont donnés en `source` (anglais ou texte par défaut) et en `source_names` (par langue) : le front peut préférer `source_names[lang]`. Le libellé de la permission : « Acquitter les alertes » (déjà fait côté front).

**Points ouverts**
- Textes italiens des e-mails (`notify.py`) et de `edit.flowUsageHint` à faire relire ; aucun envoi réel n'a été testé (faux SMTP seulement).
- Pas d'écran pour `PUT /users/{id}/alert-notifications` ; pas de surcharge par flux (lot 2, `alert_rule_override`).
- L'évaluation automatique (`live.py`) ne concerne que le projet par défaut, comme la simulation en continu ; les autres projets : `flowmon alerts evaluate --project CODE` (à planifier si besoin). Un flux jamais mesuré n'est pas signalé par `no_data` (aucune première valeur).
- Démo : une base construite un autre jour que le 18/11 n'a plus de cas ouvert pour `no_data`, `off_hours_consumption`, `abnormal_high`, `max_exceeded` (incidents datés) : décaler les dates (NOTES_K §9) ou utiliser `--end "2026-11-18 12:00"`. Petite consommation « hors ouverture » de l'eau de ville chaque dimanche matin (relevé hebdomadaire réparti) : limite de la démo, pas du moteur (NOTES_K §10).
- E-mails : en production, renseigner `PUBLIC_URL` et `SMTP_*` dans `.env` ; sans eux, tout est journalisé et `skipped`. À faire par le chef de projet : page de documentation `alertes.fr.md`, mise à jour de `CLAUDE.md`, vérification dans un navigateur (acquittement, horaires) sur la base `--end "2026-11-18 12:00"`.

### 5.9 Retours d'intégration front / back (lot 1 des alertes)

#### Demandes au backend (écarts et précisions du contrat, par alerts-front)
Le front est écrit contre les formes de §5.1 et §5.4 ; ce qui suit précise ce qu'il lit et envoie, et demande les écarts.
1. **`title` ou `message`** : l'exemple de §5.4 écrit `"title": "..."`, le texte écrit `"message": {key, params}`. Le front lit `message`, à défaut `title` s'il a la même forme `{key, params}`. À figer : `message` seul.
2. **Clés `alerts.msg.<variante>`** reconnues : `no_data`, `off_hours_consumption`, `abnormal_high`, `max_exceeded`, `stock_low`, `source_fallback`, `source_drift`, plus `source_none` (flux sans aucune source : aussi acceptées `alerts.msg.source_fallback.none` et `alerts.msg.source_fallback_none`). Alias tolérés : `off_hours` (exemple du contrat), `abnormal`, `max`, `stock`, `fallback`, `drift`. Un suffixe inconnu (`alerts.msg.no_data.critical`) retombe sur la variante ; une clé inconnue retombe sur la variante de la règle, puis sur « Alerte (<règle>) » : jamais la clé brute.
3. **Paramètres lus** (tous facultatifs ; nombres BRUTS, pas de texte formaté) : `hours`, `value`, `expected`, `max`, `level`, `threshold`, `unit`, `flow`, `entity`, `source` (ou `source_name`), `other` (ou `fallback_to` / `against`), `gap_pct`, `tolerance_pct`. `value`, `expected`, `max`, `level`, `threshold` partagent l'unique `unit` : pour `stock_low`, `level` et `threshold` doivent donc être dans la MÊME unité (tous deux en kg, ou tous deux en `%` avec `unit: "%"`). Les mêmes clés sont relues dans `detail` (le message l'emporte). Un paramètre absent, `null`, vide ou non numérique n'est jamais écrit : le front choisit une forme de phrase plus courte (jamais « undefined », jamais 0 inventé ; un vrai 0 s'écrit).
4. **`GET /alerts/summary`** : `by_severity` doit compter les alertes ouvertes NON acquittées (sinon une critique déjà acquittée rougirait la pastille). Le front met la pastille en rouge si `unacknowledged > 0` ET `by_severity.critical > 0`, orange sinon, rien à 0.
5. **`low_pct`** : `GET /flows/overview` (et `GET /editable`, `flows[]`) doit renvoyer `low_pct: number | null` pour une entrée d'usage `storage` (null = seuil par défaut de la règle) ; sans cela le champ du formulaire s'affiche vide. `PATCH /flows/{code}` : le front envoie `low_pct` (nombre > 0 et ≤ 100, ou `null` pour revenir au défaut) SEULEMENT quand le flux sera `storage` et que la valeur change, parfois dans la même requête que `usage: "storage"` (à accepter). `POST /flows` : le front n'envoie jamais `low_pct` (l'assistant de création ne le demande pas ; on le règle ensuite dans la fiche).
6. **`PUT /site/schedule`** : le front envoie `weekly` avec les 7 clés `"1"` à `"7"` (`[]` = fermé), des paires `["HH:MM","HH:MM"]` triées, et `closures: [{from, to, label, kind}]` sans `id`. La FIN peut valoir **`"24:00"`** (première moitié d'un poste de nuit : `22:00-24:00`, puis `00:00-06:00` le lendemain) : à accepter (PostgreSQL TIME accepte `24:00:00`). Si tous les jours sont vides et sans fermeture, le front prévient que les horaires seront « non déclarés » (`declared: false`) : à confirmer. Des fermetures de même nature qui se recoupent (un férié dans une fermeture annuelle) ne sont qu'un avertissement côté front : le serveur ne doit pas les refuser. `GET` : heures `"HH:MM"` ou `"HH:MM:SS"` acceptées.
7. **`/me/alert-notifications`** (GET/PUT) : corps `{ "alert_email": bool, "alert_min_severity": "info"|"warning"|"critical" }` (noms des colonnes). Sans authentification (`--no-auth`) le front n'appelle pas cette route et explique qu'il n'y a pas de compte à notifier. `PUT /users/{id}/alert-notifications` (admin) n'a PAS d'écran au lot 1 (hors §5.6) : point ouvert.
8. **`GET/PUT /alerts/rules`** : `param_schema[].type` `int` = entier exigé, `float` / `number` = nombre ; `min` / `max` inclus ; `unit` affichée. Libellés traduits par le front pour les réglages `hours`, `critical_hours`, `ratio`, `min_hours`, `k`, `clear_hours`, `low_pct`, `threshold_pct` ; tout autre code est affiché lisible (`bonus_level` -> « bonus level ») : donner les vrais codes pour que j'ajoute le libellé. Le front envoie TOUS les réglages de la règle (ceux qu'il ne connaît pas gardent leur valeur). Gravité modifiable pour les 7 règles ; `source_fallback` / `source_drift` ont une gravité propre à l'événement côté serveur : si la gravité de la règle n'y a pas de sens, le dire.
9. **`POST /alerts/{id}/ack`** : corps `{ "comment": "..." }` (chaîne éventuellement vide) ; `POST /alerts/{id}/unack` sans corps ; toute réponse 2xx (y compris 204) convient, le front relit la liste.
10. **`GET /alerts`** : le front envoie `status=open,acknowledged` (liste séparée par des virgules), `severity` (une seule valeur ou absente), `rule`, `limit` (100, puis +100 par clic sur « Afficher plus » ; pas d'`offset`). `total` = nombre de lignes qui passent les filtres serveur (pas la recherche de texte, faite dans le navigateur sur les lignes chargées). `flow` / `entity` / `resource` = CODES ; les noms sont résolus par le front (arbre, flux, ressources).
11. **Permission `alerts.ack`** : doit figurer dans `permissions` de `/auth/me` (admin, manager, ouvrier) et dans `/admin/roles` (libellé front : « Acquitter les alertes »).
12. `edit.flowUsageHint` : non touché (agent backend). Le front a sa propre clé `flows.lowPct.hint` pour le seuil de stock bas.

#### Réalisé (front) : lot 1 des alertes (agent alerts-front, 21/11/2026)
Commandes vérifiées dans `frontend/` : `npx tsc --noEmit -p .` (0 erreur), `npx vitest run` (32 fichiers, 661 tests ; 544 avant), `npm run build` (OK). Aucun commit, aucune dépendance, aucun serveur lancé ; le backend, `db/` et `config/` n'ont pas été touchés.

Écrans livrés (`frontend/src/features/alerts/`, API dans `src/api/alerts.ts` + `src/api/alertTypes.ts`) :
- **Route `#/alerts`** (`?tab=alerts|rules|hours`, `?status=open,acknowledged,resolved`), entrée « Alertes » de la navigation après « Flux » (`state/route.ts`, `App.tsx`), sans barre de filtres d'usine. **Pastille** = `unacknowledged` de `GET /alerts/summary` (relu toutes les 60 s), rouge si critique, orange sinon, invisible à 0 ou sans réponse ; aussi dans la barre mobile.
- **Onglet Alertes** : filtres (statuts cochables, gravité, règle, recherche sans accents), liste triée (ouvertes avant acquittées avant résolues, puis gravité, puis récence), ligne = gravité + statut (icône ET mot), message traduit, équipement, flux (lien `#/flux?flow=` à l'étape utile : Valeur / Contrôle / Trajet), début et durée ; détail dépliable (chiffres mesuré / habituel / maximum / niveau / seuil, barres de comparaison, dates, règle, acquittement avec auteur et commentaire, lien vers le flux) ; **Acquitter** (fenêtre avec commentaire) et **Annuler l'acquittement** avec `alerts.ack`, lecture seule expliquée sans ; états chargement / erreur avec « Réessayer » / aucune alerte / aucun résultat / « Afficher plus ».
- **Onglet Règles** : une carte par règle (activée, gravité, réglages avec unité, défaut, bornes, « Valeurs par défaut », enregistrement explicite, erreurs par champ) ; lecture seule sans `config.edit` ; règle ou réglage inconnu du front = libellé lisible ; section **Mes notifications** (e-mail oui/non, gravité minimale ; explication si le serveur tourne sans comptes).
- **Onglet Horaires de l'usine** : semaine type (7 lignes, plusieurs intervalles par jour, saisie `HH:MM` tolérante, `24:00` permis en fin), « Copier sur les jours ouvrés » (lundi à vendredi), liste de fermetures / ouvertures exceptionnelles (ajout, suppression, dates, libellé), message sur le fuseau du site et sur les postes de nuit (deux intervalles), avertissement si aucun intervalle n'est rempli, enregistrement explicite, validation (début < fin, pas de chevauchement dans un jour, dates réelles, dernier jour pas avant le premier), lecture seule sans `config.edit`.
- **Registre de messages** (`messages.ts`) : 8 variantes × 1 à 3 formes en en/fr/it, repli par paramètres manquants (voir demandes 1 à 3).
- **Formulaire Flux** : champ « Seuil de stock bas » (`low_pct`, en %) à côté du maximum pour un usage Stockage (étape Trajet), lecture seule affichée, résumé « … · bas sous 20 % » dans la liste ; PATCH `low_pct` (demande 5).
- **Permission `alerts.ack`** : `Permission`, `PERMISSION_KEYS` / libellé (`permission.alerts.ack`), `canAckAlerts(state)` (ouvert sans authentification, comme les autres).
- i18n : 194 clés en/fr/it (`alerts.*`, `nav.alerts`, `permission.alerts.ack`, `flows.lowPct*`), ajoutées avec `scratch/i18n_add.py` ; les tests de parité et d'usage passent. Tests : `alerts.test.ts` (filtrage, tri, durées, chiffres, pastille, registre de messages et robustesse), `schedule.test.ts` (horaires, fermetures, copie, corps du PUT), `rules.test.ts`, `render.test.ts` (rendu de chaque onglet, états, droits, pastille) ; ajouts dans `flows.test.ts`, `flows/render.test.ts`, `auth/model.test.ts`, `state/route.test.ts`.

Écarts et choix à connaître :
- `title` / `message` : voir demande 1. Messages sans nom d'équipement dans la phrase : l'équipement et le flux sont dans la ligne de méta, à côté (le paramètre `entity` / `flow` ne sert pas dans le texte).
- Les filtres de la liste ne sont pas écrits dans l'adresse (seuls l'onglet et `?status=` de départ le sont).
- Le lien de la pastille est `#/alerts` (ouvertes + acquittées) ; `#/alerts?status=open` existe mais n'est pas utilisé par la navigation.
- Pas de graphique d'historique dans le détail (facultatif au §5.6) : deux barres de comparaison seulement.
- L'assistant de création de flux ne propose pas `low_pct` (demande 5).

Points ouverts :
- Vérification navigateur à faire après intégration : fenêtre d'acquittement, saisie des horaires au clavier et sur téléphone, thème sombre, pastille qui change après acquittement (le SSR ne couvre pas les interactions).
- Écran admin de réglage des e-mails d'un autre utilisateur (`PUT /users/{id}/alert-notifications`) : non fait (hors §5.6).
- Doc / CLAUDE.md : à mettre à jour par le chef de projet (nouvelle route `#/alerts`, dossier `features/alerts`, permission `alerts.ack`, 661 tests).
