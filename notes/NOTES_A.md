# NOTES_A : simulateur en continu (`flowmon simulate --live`, lancé par défaut par `flowmon serve`)

Flux A du projet flowmon. Migration créée : **aucune** (le schéma ne change pas ; `measurement.origin` est conservé).

## Ce qui a changé

| Fichier | Changement |
|---|---|
| `backend/flowmon/live.py` (NOUVEAU) | logique pure (heures à générer, marge, fuseau/DST, état pour l'API) + `LiveSimulator` (verrou, rattrapage par lots, boucle, reprise après erreur, fil d'arrière-plan) |
| `backend/flowmon/cli.py` | `simulate --live` ; `serve` lance la simulation (`--no-live`, `--config`, `--sim-config`, `--days`, `--margin`) ; `--config` / `--sim-config` de `simulate` deviennent facultatifs (défaut = fichiers du dépôt) |
| `backend/flowmon/api/app.py` | `create_app(url, live=None)` : démarre/arrête le simulateur dans le `lifespan` ; `app_factory` lit l'environnement (workers) |
| `backend/flowmon/api/routes_core.py` | `GET /api/v1/site` : nouveau bloc `live` (champs existants inchangés) |
| `backend/flowmon/simulator.py` | `write_measurements` / `write_prices` : paramètre `overwrite=True` (défaut = comportement d'avant) ; `False` = `ON CONFLICT DO NOTHING`. Aucune valeur simulée n'a changé. |
| `frontend/src/api/types.ts` | type `LiveInfo` + `SiteInfo.live?` (rien d'autre, pas d'UI) |
| `backend/tests/test_live.py` (NOUVEAU) | 27 tests purs (sans base) |
| `backend/tests/test_live_db.py` (NOUVEAU) | 14 tests sur base de test (`TEST_DATABASE_URL`) |

## Fonctionnement

- Une mesure d'heure `ts` = quantité écoulée pendant [ts, ts+1 h) : elle n'est écrite qu'une fois `ts + 1 h + marge <= maintenant` (marge 5 s, réglable).
  Exemple : l'heure 14:00 est écrite à 15:00:05 ; le log dit « heure 2026-11-02 14:00 écrite ».
- **Rattrapage** au démarrage : de `max(ts) des mesures origin='simulated'` + 1 h jusqu'à la dernière heure terminée, par lots d'au plus 168 h (une transaction par lot : mesures + prix ensemble). Un trou
  de 170 h (la base de dev) prend 0,1 s. Base sans mesure : départ à **minuit local** de « aujourd'hui − `--days` » (60 par défaut) ; minuit et pas « il y a N x 24 h » car le niveau calculé du silo n'est juste
  que si l'historique commence par un jour complet.
- **Prix du marché** (`spot_be`) générés et écrits pour les mêmes heures. **Agrégat journalier** : `refresh_daily_aggregate` après le premier lot, après un rattrapage de >= 24 h, puis au plus toutes les 6 h
  (l'agrégat est « temps réel », une lecture reste exacte entre deux rafraîchissements). Sur PostgreSQL simple c'est un no-op (message de log).
- **Boucle** : attend la prochaine heure pleine + marge par tranches d'1 s (indispensable : sous Windows, `Event.wait(3600)` ne se laisse pas interrompre par Ctrl+C ; l'horloge est relue à chaque tranche, donc une mise
  en veille du PC est rattrapée au réveil). Toute erreur (base injoignable, base sans usine, autre usine, modèle incohérent) est journalisée en une ligne puis réessayée avec attente croissante (30 s, 60, 120, 240, 300 s max),
  avec reconnexion ; **rien ne remonte jusqu'à l'API**.
- **Plusieurs processus** : verrou consultatif PostgreSQL `pg_try_advisory_lock` (lié à la connexion, libéré tout seul si le processus meurt) : un seul écrit, les autres attendent (nouvelle demande toutes les 15 s) et
  prennent le relais. En plus, l'écriture est `ON CONFLICT DO NOTHING` : idempotente, et elle n'écrase jamais une mesure existante (par exemple une vraie mesure de capteur).
- **Garde-fou** : si la base contient une autre usine (`site.code`) que celle du fichier de simulation, ou aucune usine, le simulateur refuse d'écrire (message clair, nouvelle tentative plus tard).
- Seules les mesures `origin = 'simulated'` sont lues/écrites par ce module.

### Déterminisme (le point essentiel)
**Aucun changement n'a été nécessaire dans le simulateur** : `_day_plan` calcule déjà le plan de production d'un jour local COMPLET à partir de (graine, date) seulement (rien ne dépend de la plage demandée),
donc générer une heure, un jour ou trois mois donne les mêmes valeurs. Prouvé :
- `test_live.py` : heure par heure (`generate(ts, ts+1h)`) = lot du 23 au 26/10/2026 (dimanche 25/10 de 25 h), égalité exacte flux par flux, prix compris ; chemin réel `pending_hours` + lots coupant les jours ; redémarrage
  à 13 h ; niveau du silo identique à chaque heure et revenu à son niveau de départ (0,5 × capacité) à la fin de chaque jour local (y compris le 25 h) ;
- `test_live_db.py` : rattrapage depuis une base vide et depuis une base arrêtée en milieu de journée = lot complet, niveau du silo lu dans `v_storage_level` ;
- en vrai : la base de dev (historique `simulate` jusqu'au 25/10 17 h + 170 h rattrapées par `serve`) est **identique au lot complet** régénéré sur toute la plage (1 610 heures, 53 130 mesures, 0 doublon).

## Utilisation

```powershell
flowmon serve                              # API + simulation en continu (rattrapage au démarrage, puis une heure de plus chaque heure pleine)
flowmon serve --no-live                    # API seule (aussi : $env:FLOWMON_LIVE = "off")
flowmon simulate --live                    # simulation seule, au premier plan, Ctrl+C pour arrêter (mêmes options que simulate)
flowmon simulate --live --days 90 --config config\usine_demo.yaml --sim-config config\usine_demo.simulation.yaml
uvicorn flowmon.api.app:app_factory --factory --workers 2     # plusieurs workers : un seul écrit (verrou)
```

| Option / variable | Effet | Défaut |
|---|---|---|
| `--no-live` ou `FLOWMON_LIVE=off` (aussi 0, false, no, non) | coupe la simulation dans `serve` / `app_factory` | active |
| `--config`, `FLOWMON_CONFIG` | configuration d'usine | `config/usine_demo.yaml` du dépôt, trouvé depuis l'emplacement du paquet puis depuis le dossier courant (marche de n'importe quel dossier, Windows et Linux) |
| `--sim-config`, `FLOWMON_SIM_CONFIG` | paramètres du simulateur | `config/usine_demo.simulation.yaml` |
| `--days N`, `FLOWMON_LIVE_DAYS` | historique créé si la base n'a aucune mesure simulée | 60 (`simulate` sans `--live` : 30, comme avant) |
| `--margin S`, `FLOWMON_LIVE_MARGIN` | secondes entre la fin d'une heure et son écriture | 5 |

Fichiers introuvables ou invalides : `serve` affiche « Avertissement : simulation en continu désactivée, l'API démarre sans elle (...) » et démarre l'API quand même ; `simulate --live` s'arrête avec le message (code 1).
`simulate --live` avec `--start`/`--end` : refusé (la simulation suit l'horloge).

### `GET /api/v1/site` : bloc `live`
```json
"live": { "enabled": true, "mode": "simulated", "last_generated_hour": "2026-11-01T19:00:00+01:00",
          "next_hour_at": "2026-11-01T21:00:05+01:00", "lag_hours": 0 }
```
- `enabled` : simulateur actif sur CE serveur (faux avec `--no-live`) ; `mode` : `"simulated"` (plus tard `"sensor"`) ;
- `last_generated_hour` : dernière heure `origin='simulated'` en base (ISO local) ou `null` ; `lag_hours` : heures terminées pas encore en base (0 = à jour), `null` si aucune mesure ;
- `next_hour_at` : prochaine heure pleine + marge à laquelle une heure sera écrite (toujours dans le futur), `null` si coupé.
- Le bloc est lu en base (pas en mémoire) : tous les workers répondent pareil. `measurements.current_hour` est inchangé (dernière heure COMPLÈTE) et suit donc le direct.

## Vérifié en vrai (Linux, PostgreSQL 16 simple, pas de TimescaleDB)
- `serve` sur la base de dev (dernière mesure : 25/10 17 h, système au 01/11 20 h) : « rattrapage de 170 heures (du 2026-10-25 18:00 au 2026-11-01 19:00) », 5 610 mesures + 170 prix en 0,1 s ;
  `/site` : `current_hour = 2026-11-01T19:00`, `lag_hours 0`, `next_hour_at 21:00:05` ; `/graph` renvoie cette heure (écrite à 20:00:05, l'heure 19-20 h venait de se terminer : première vérification de la marge en temps réel).
- Dimanche soir : 11 flux sur 33 non nuls (fuites d'air, veille chaudière, électricité résiduelle) ; production, vapeur des formeuses, produit fini = 0. Mercredi 28/10 10 h (heure rattrapée) : usine active (vapeur 300 kg, produit fini 140 kg).
  Captures lues : `/tmp/flux-A/shots/live_sunday.png` (« En direct » = dim. 1 nov. 19 h-20 h, message « Peu de flux actifs ») et `caught_up_wed.png`.
- Heure pleine suivante : l'échéance (21:00:05) était à plus de 10 min, donc non attendue en réel ; couverte par `test_the_loop_writes_each_new_hour_when_it_ends_and_never_one_ahead` (horloge simulée de 09:59:50 à 12:00:20 :
  heures 09, 10, 11 écrites une par une à hh:00:05, jamais en avance). Une surveillance (`watch.sh`) de `/site` tournait pendant le travail.
- Ctrl+C sur `serve` (« simulation en continu arrêtée » puis arrêt d'uvicorn) et sur `simulate --live` (code de sortie 0) ; second processus `simulate --live` pendant que `serve` tourne : « un autre processus génère déjà... », en attente.
- `uvicorn ... app_factory --factory --workers 2` : un worker actif, l'autre en attente ; `kill -9` du worker actif : le verrou change de détenteur en quelques secondes et l'écriture continue.
- `--no-live`, `FLOWMON_LIVE=off`, `--config` introuvable (avertissement, API démarrée), lancement depuis `/` : conformes. Base vide (`flowmon_a_test`) : `simulate --live --days 2` crée 68 h depuis le 30/10 00:00 local.
- Tests : `pytest` **124 passés** (84 sans base, +40 avec `TEST_DATABASE_URL` : 26 API + 14 nouveaux) ; `tsc --noEmit` sans erreur ; `vitest` 46 passés. Mutations essayées (marge supprimée, `DO NOTHING` -> upsert) : les tests échouent bien.

## Décisions et ambiguïtés tranchées
- Dernière heure en base = `max(ts) WHERE origin = 'simulated'` (et non toutes origines) : de vraies mesures de capteurs ne doivent pas faire croire que la simulation est à jour.
- `next_hour_at` = prochaine échéance future (heure pleine + marge) même en cas de retard ; le retard se lit dans `lag_hours`. `enabled: false` -> `next_hour_at: null`.
- `create_app(url)` sans `live` = pas de simulation (les 26 tests d'API n'ont pas bougé). `app_factory` (uvicorn --workers) est actif par défaut comme `serve`, coupé par `FLOWMON_LIVE=off`.
- Pas de plafond au rattrapage (une base arrêtée depuis des mois est comblée en entier, par lots ; un an ~ 290 000 mesures, quelques secondes).
- Le journal `flowmon.*` est configuré par `configure_logging()` (stderr, format `AAAA-MM-JJ HH:MM:SS INFO ...`) ; messages sans caractère hors Latin-1 (console Windows).
- Le jour du retour à l'heure d'hiver, l'heure 02:00 existe deux fois : le log ajoute alors le décalage (`2026-10-25 02:00 (UTC+01:00)`).

## Limites connues / problèmes hors périmètre (non corrigés)
- **TimescaleDB non vérifié** : `refresh_continuous_aggregate` n'a pas pu tourner ici (PostgreSQL simple). Il est appelé hors transaction (connexion autocommit), au plus toutes les 6 h ; si l'appel échoue, un avertissement est journalisé et la simulation continue.
- **Windows non testé** (sandbox Linux). Conçu sans API POSIX (pas de signal/fcntl/fork), chemins en `pathlib`, attente par tranches d'1 s pour que Ctrl+C reste réactif. À essayer une fois sous PowerShell.
- Un trou **au milieu** de l'historique n'est pas réparé (le rattrapage ne prolonge qu'à partir de la dernière heure simulée).
- `closed_dates` de `config/usine_demo.simulation.yaml` s'arrête au 01/01/2027 : au-delà, les jours fériés sont simulés comme des jours ouvrés (le serveur tournera jusque-là et après). À compléter (jours fériés belges 2027) : n'affecte aucune valeur déjà en base.
- La base de dev commence le 26/08 à 19 h (pas à minuit) : le niveau calculé du silo (`v_storage_level`) porte un décalage constant d'environ -436 kg (2 564 kg le soir du 01/11 au lieu de 3 000 : le départ coupe la journée du 26/08). Une base neuve créée par `simulate --live` commence à minuit et n'a pas ce défaut.
- La base de test `flowmon_a_test` était **vide** (sans schéma) : j'y ai chargé le schéma de la base de dev (`pg_dump -s` de `flowmon_a_dev` puis `psql -f`) pour pouvoir lancer les tests API/DB. Rien dans le dépôt.
- Les chiffres de tests de `README.md` / `CLAUDE.md` (53/77/83) sont périmés : voir ci-dessous.
- `flowmon status` n'affiche pas l'état de la simulation en continu (non demandé).

## Plus tard : source `sensor` à côté de `simulated` (rien n'est implémenté)
- Ce module ne lit et n'écrit que `origin = 'simulated'`, et `ON CONFLICT DO NOTHING` ne remplace jamais une mesure existante : brancher des capteurs ne le casse pas ; on coupe alors la simulation (`FLOWMON_LIVE=off`) ou, mieux, on la
  retire avec le reste du simulateur. `live.mode` vaut déjà `"simulated"` pour pouvoir devenir `"sensor"`.
- **Attention pour la comparaison estimation / réel** : la clé primaire de `measurement` est `(flow_id, ts)`, donc **une seule valeur par flux et par heure**, toutes origines confondues. Pour garder à la fois la valeur
  estimée (simulateur) et la valeur réelle (capteur) d'une même heure, il faudra soit étendre la clé à `(flow_id, ts, origin)` (et choisir l'origine à lire dans les vues : capteur sinon simulée), soit mettre les
  estimations dans une table à part (`measurement_estimate`). À décider avant le premier capteur ; aujourd'hui rien ne l'empêche (aucune donnée de capteur).
- L'écart ne devra pas se calculer en direct sur l'heure en cours : seule une heure terminée existe (même règle de marge pour le capteur).

---

## Texte à ajouter à README.md

**Tableau « Commandes »** : remplacer les lignes `simulate` et `serve` par :

| Commande | Rôle |
|---|---|
| `flowmon simulate [--config ...] [--sim-config ...] [--days N] [--start AAAA-MM-JJ] [--end AAAA-MM-JJ]` | écrit des mesures fictives et les prix horaires du marché (rejouable, mêmes valeurs pour la même heure) ; les deux fichiers sont facultatifs (défaut : ceux du dépôt) |
| `flowmon simulate --live [--days N] [--margin S]` | simulation EN CONTINU au premier plan : rattrape le retard, puis écrit chaque nouvelle heure dès qu'elle est terminée ; Ctrl+C pour arrêter |
| `flowmon serve [--port N] [--no-live]` | démarre l'API ; lance aussi la simulation en continu (coupée par `--no-live` ou `FLOWMON_LIVE=off`) |

**Nouvelle section après « L'API »** :

```markdown
### Simulation en continu (« En direct »)

`flowmon serve` lance aussi, en arrière-plan, le simulateur : au démarrage il **rattrape** toutes les heures manquantes depuis la dernière mesure (même après des semaines d'arrêt), puis il écrit
**une heure de plus à chaque heure pleine** (l'heure 14 h est écrite à 15 h 00 min 05 s). « En direct » affiche donc toujours la dernière heure terminée. L'usine démo est fermée la nuit et le dimanche :
des flux quasi nuls à ces heures-là sont normaux (fuites d'air et veille de la chaudière continuent).

- Couper : `flowmon serve --no-live` ou `$env:FLOWMON_LIVE = "off"`. Simulation seule : `flowmon simulate --live`.
- Fichiers : `--config` / `--sim-config` (ou `FLOWMON_CONFIG` / `FLOWMON_SIM_CONFIG`) ; par défaut `config/usine_demo.yaml` et `config/usine_demo.simulation.yaml`. Introuvables : l'API démarre sans simulation (avertissement).
- Base sans mesure : la simulation repart de 60 jours en arrière (`--days`). Plusieurs processus : un verrou PostgreSQL désigne un seul écrivain. État : bloc `live` de `GET /api/v1/site`.
- Les valeurs sont les mêmes que si on avait lancé `flowmon simulate` sur la même période (déterministe).
```

Mettre aussi à jour « Tests » : `cd backend && pytest` = 124 tests (84 sans base ; 40 avec `TEST_DATABASE_URL`) ; front : 46 tests.

## Texte à ajouter à CLAUDE.md

À la liste « Décisions prises » :
```markdown
- **Simulation en continu** (`backend/flowmon/live.py`) : `flowmon serve` lance par défaut un fil daemon (connexion propre) qui rattrape les heures manquantes puis écrit chaque heure terminée (`ts + 1 h + marge de 5 s <= maintenant`) ;
  `flowmon simulate --live` fait la même chose au premier plan ; coupée par `--no-live` / `FLOWMON_LIVE=off`. Un verrou consultatif PostgreSQL (`pg_try_advisory_lock`) garantit un seul écrivain entre plusieurs processus ;
  écriture `ON CONFLICT DO NOTHING` (idempotente, n'écrase jamais une mesure existante). Elle ne lit/écrit que `origin = 'simulated'`. Le plan de production d'un jour (`_day_plan`) ne dépend que de (graine, date) : heure par heure
  = jour entier, y compris le silo (tests `test_live.py`) : ne pas casser cette propriété. Une base sans mesure repart de minuit local, 60 jours en arrière. État : bloc `live` de `GET /site` (lu en base).
  Plus tard (capteurs) : la clé `(flow_id, ts)` n'autorise qu'une valeur par flux et par heure : décider comment garder estimation ET mesure réelle (voir NOTES_A.md) avant de brancher le premier capteur.
```
À « État actuel » : « simulateur en continu (`live.py`), 124 tests pytest (84 sans base, 40 avec `TEST_DATABASE_URL`), 46 tests vitest ».
À « Commandes » : `flowmon serve   # API + simulation en continu` et `flowmon simulate --live`.
