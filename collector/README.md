# Collecteur Home Assistant → flowmon

Programme qui tourne **sur le Raspberry Pi**, à côté de Home Assistant (HA) : il lit les capteurs choisis dans HA et envoie leurs lectures à flowmon (`POST /api/v1/ingest/readings`, voir la page de doc `capteurs`). flowmon n'a jamais besoin d'atteindre l'usine : c'est le collecteur qui sort vers Internet.

```
capteur ──► Home Assistant ──► collecteur (même Pi) ──HTTPS + jeton fmi_──► flowmon
```

- Python 3.10 ou plus récent, **bibliothèque standard seulement** (aucune dépendance, aucun lien avec le code du backend).
- Deux façons de le lancer : **module complémentaire HA** (recommandé, section 2) ou **script** (tests, autre machine, section 3).

## 1. Ce qui est envoyé (règle « on n'invente rien »)

- Les **lectures brutes**, à la cadence du capteur ; flowmon calcule lui-même les heures (DECISIONS D1).
- Une lecture porte **toujours un instant où HA a réellement reçu la valeur** :
  - chaque ligne de l'historique HA : `last_changed` (la valeur a changé) et `last_updated` ;
  - l'état courant : `last_reported` = dernier rapport du capteur, **même si la valeur n'a pas changé** (HA ≥ 2024.3).
- `unavailable`, `unknown`, texte, NaN : **rien n'est envoyé** (jamais 0).
- **Aucune conversion d'unité.** L'unité de HA s'affiche dans `check` ; la conversion se règle dans flowmon (`factor` du capteur). Option `unit` : si l'entité annonce une autre unité, rien n'est envoyé pour elle.

Vérifié sur un vrai Home Assistant 2026.2.3 (et dans le code de HA) :
- HA n'écrit une ligne d'historique que si l'état **change**. Un niveau stable n'ajoute aucune ligne.
- L'API d'historique (`/api/history/period`) **ne donne pas** `last_reported`. Le premier état qu'elle renvoie est horodaté à l'**instant de début demandé** (horodatage fabriqué par HA) : le collecteur l'écarte toujours.
- `GET /api/states/<entité>` renvoie un `last_reported` **figé** (réponse mise en cache par HA), et `/api/template` est réservée aux administrateurs. Le collecteur lit donc l'état courant par le **websocket** (`render_template`), permis à un utilisateur non administrateur, qui donne le vrai `last_reported`.

## 2. Installation comme module complémentaire (pas à pas)

### Avant de commencer
1. **Dans flowmon**, le capteur existe et reçoit des lectures. Pour la citerne : `level_sensor:` de l'équipement dans le fichier d'usine, `status: installed`, `protocol` autre que `simulated` (page de doc `capteurs`), puis `flowmon load-config`.
2. **Un jeton d'envoi** pour l'usine, sur le serveur : `flowmon ingest-token create --name "Collecteur Pi usine" --project <code_usine>`. Le noter dans le gestionnaire de mots de passe (il ne s'affiche qu'une fois).
3. **Dans HA**, le nom de l'entité du capteur (ex. `sensor.niveau_citerne`) : *Paramètres > Appareils et services > Entités*.

### Ajouter le dépôt
Le fichier `repository.yaml` est à la **racine** du dépôt (exigence de HA) ; le module est dans `collector/ha-addon/flowmon_collector/` (le Supervisor cherche les dossiers qui contiennent un `config.yaml`).

1. HA : *Paramètres > Modules complémentaires* (« Applications » dans les versions récentes) *> Boutique des modules complémentaires*.
2. Menu **⋮** en haut à droite > **Dépôts**. Coller `https://github.com/Navial/EyeFlow` > **Ajouter** > **Fermer**.
3. Recharger la page : une section « flowmon (Fixolite) » apparaît avec **flowmon collector**. Sinon : *Paramètres > Système > Journaux*, choisir **Supervisor** : il dit pourquoi.

**Si le dépôt GitHub est privé**, le Supervisor ne peut pas le lire tel quel. Trois possibilités :
- **le rendre public** : le dépôt ne contient aucun secret (règle du projet ; un test du collecteur vérifie le module) ; à décider par Victor ;
- **adresse avec un jeton GitHub** : `https://<utilisateur>:<jeton>@github.com/Navial/EyeFlow.git`, avec un jeton « fine-grained » limité à ce dépôt, permission *Contents : lecture seule*. Signalé comme fonctionnel sur le forum HA, mais pas toujours ; le jeton reste écrit **en clair** dans la configuration du Supervisor et dans ses sauvegardes ;
- **module local** (sans GitHub) : copier le dossier `collector/ha-addon/flowmon_collector` (il est complet) dans le dossier des modules locaux du Pi (partage `addons` du module Samba ou du module « Terminal & SSH » ; la doc récente de HA l'appelle `local_apps`), puis *Boutique > ⋮ > Rechercher des mises à jour* : il apparaît sous « Modules locaux ». À refaire à chaque nouvelle version.

### Installer et régler
1. Ouvrir **flowmon collector** > **Installer**. Le Pi **construit** le module (quelques minutes : il télécharge l'image de base de HA et Python).
2. Onglet **Configuration** : remplir, en mode YAML (⋮ > Modifier en YAML) :
   ```yaml
   flowmon_url: https://bepos.be
   flowmon_token: fmi_exemple_a_remplacer
   sensors:
     - entity_id: sensor.niveau_citerne
       sensor: niv_citerne_mazout
       unit: "%"
   interval_minutes: 5
   catchup_days: 10
   log_level: info
   ```
   `ha_token` reste vide : le module passe par le Supervisor (pas de jeton longue durée à créer).
3. **Enregistrer**, onglet **Info** > **Démarrer** (laisser « Démarrage au boot » et « Chien de garde » activés).
4. Onglet **Journal** : au démarrage, le module affiche sa vérification (comme `check`, section 4), puis une ligne par passage : `passage : N lecture(s)… acceptées…`.
5. Dans flowmon, `/api/v1/sensors` (connecté) : `last_reading` et `reading_count` du capteur avancent.

À savoir : par le Supervisor, le module a les **droits d'un administrateur** de HA (documentation HA). Pour le limiter à l'utilisateur « flowmon » (non administrateur), mettre le jeton longue durée de cet utilisateur dans `ha_token` : le module joint alors HA directement (`http://homeassistant:8123`).

Les curseurs sont dans `/data/flowmon_collector_state.json` du module (gardés aux redémarrages et mises à jour, inclus dans les sauvegardes HA).

## 3. Mode script (tests, autre machine)

```bash
cd collector
cp exemple.collector.json collector.json        # collector.json est ignoré par git : ne jamais le commiter
# éditer collector.json : flowmon_url, ha_url, sensors ; laisser les jetons hors du fichier :
export FLOWMON_INGEST_TOKEN=fmi_...              # PowerShell : $env:FLOWMON_INGEST_TOKEN="fmi_..."
export HA_TOKEN=...                              # jeton longue durée de l'utilisateur HA « flowmon »
python -m flowmon_collector --config collector.json check   # vérifie tout, n'envoie rien
python -m flowmon_collector --config collector.json once    # un passage (code de sortie 0 = tout envoyé)
python -m flowmon_collector --config collector.json run     # boucle
```
L'utilisateur « flowmon » de HA (non administrateur, accès local seulement) suffit : historique, état courant et websocket lui sont permis (vérifié).

## 4. Réglages

| Clé | Rôle | Défaut |
|---|---|---|
| `flowmon_url` | adresse de flowmon (`https://…`) | obligatoire |
| `flowmon_token` | jeton d'envoi `fmi_…` (ou variable `FLOWMON_INGEST_TOKEN`) ; jamais journalisé | obligatoire |
| `sensors` | liste `{entity_id, sensor, unit?}` : entité HA → code du capteur flowmon ; `unit` = unité attendue | obligatoire |
| `interval_minutes` | temps entre deux passages (1 à 60) | 5 |
| `catchup_days` | rattrapage maximal après une coupure (1 à 30 jours) | 10 (rétention par défaut de l'historique HA) |
| `ha_url`, `ha_token` | mode script : adresse de HA et jeton longue durée (ou variable `HA_TOKEN`) | module : Supervisor |
| `state_file` | fichier des curseurs | à côté du fichier de réglages |
| `log_level` | `debug`, `info`, `warning`, `error` | `info` |

`check` affiche, pour chaque correspondance : état, unité, `state_class`, dernier changement, **dernier rapport** (`last_reported`), lignes d'historique sur 24 h, dernière lecture envoyée ; puis, côté flowmon, si le jeton est accepté et si chaque code de capteur est **connu et reçoit des lectures**, **inconnu** ou **refusé** (`not_ingestable`). Pour cela il envoie un lot de sondage dont chaque lecture a un instant vide : flowmon contrôle le capteur avant l'instant et n'écrit rien. `GET /api/v1/sensors` (unité, facteur, état) demande un compte connecté : le jeton d'envoi ne l'ouvre pas (réponse 401).

## 5. Robustesse

- **Curseur par correspondance** (instant de la dernière lecture traitée par flowmon), écrit de façon atomique ; il n'avance qu'après la réponse de flowmon. Coupure d'Internet ou du Pi : au passage suivant, l'historique est relu depuis le curseur, et les derniers rapports vus mais pas encore confirmés (réserve `pending` du fichier) sont renvoyés.
- **Rattrapage** limité à `catchup_days` (au-delà, HA a déjà effacé l'historique ; le journal le signale).
- **Lots** de 5 000 lectures au plus. **429** : attente de `Retry-After` puis même lot. **Erreur réseau ou 5xx** : nouvel essai après 5 s, 10 s, 20 s… (6 essais), sinon reprise au passage suivant. **401** : arrêt du passage (jeton faux ou révoqué).
- **Refus** de flowmon : journalisés avec leur raison. `bad_value`, `bad_ts`, `too_old` sont définitifs (le curseur passe). `unknown_sensor`, `not_ingestable`, `future_ts` peuvent se corriger : ces lectures sont renvoyées à chaque passage (dans la limite du rattrapage).
- **Idempotent** : renvoyer une lecture est sans effet (flowmon la compte en `duplicates`).
- Horodatages ISO 8601 avec fuseau (UTC, tels que HA les donne).

## 6. Limites et points ouverts

- **Capteur qui ne rapporte qu'au changement.** Si le capteur (ou son intégration) ne renvoie rien tant que la valeur ne bouge pas, HA ne reçoit rien et le collecteur n'a **aucune lecture** à envoyer : il n'en fabrique pas. flowmon calcule le niveau de fin d'heure avec la dernière lecture **reçue dans `max_gap_minutes`** avant la fin de l'heure (15 min par défaut, 30 dans l'usine de test) : un niveau stable plus longtemps laisse des **heures vides**. Le vérifier sur le vrai capteur : dans `check`, le « dernier rapport » avance-t-il alors que la valeur ne change pas ? Option la plus honnête, côté flowmon et **non faite ici** : pour un tel capteur, augmenter `max_gap_minutes` de son `level_sensor:` dans le fichier d'usine, à la durée pendant laquelle on accepte de considérer la dernière valeur comme encore vraie (ex. quelques heures). Prix à payer : un capteur tombé en panne en silence garde sa dernière valeur pendant cette durée. De plus, flowmon ne calcule les heures qui suivent une lecture qu'à l'arrivée de la lecture suivante (limite connue de l'ingestion) : avec un capteur qui ne rapporte qu'au changement, ces heures apparaissent au changement suivant.
- **Coupure d'Internet** : chaque dernier rapport vu à un passage est gardé dans le fichier des curseurs jusqu'à ce que flowmon le confirme : rien n'est perdu (une lecture par passage au plus). **Arrêt du collecteur ou du Pi** : seul l'historique de HA permet le rattrapage ; il garde les changements de valeur, pas les rapports intermédiaires (`last_reported` n'y est pas exposé). Un niveau stable pendant l'arrêt peut donc laisser des heures vides.
- Une intégration qui **restaure** sa dernière valeur au redémarrage de HA écrit un état horodaté au redémarrage, sans nouveau rapport du capteur. Le collecteur ne peut pas le distinguer d'un vrai rapport.
- **Tuya** (intégration cloud) : à quel rythme elle met à jour l'entité de la citerne n'est pas connu ; à lire dans `check` sur le vrai capteur. Une intégration locale reste préférable (RASPBERRY_PI.md §9).
- **Non vérifié ici** (pas de Supervisor ni de Docker dans l'environnement de développement) : la construction du module sur le Pi, l'accès par le proxy du Supervisor (`http://supervisor/core/api`, `ws://supervisor/core/websocket`), et la découverte du module dans un sous-dossier du dépôt (le Supervisor cherche les `config.yaml` dans tout le dépôt). Le mode script, lui, a été testé de bout en bout avec un vrai HA.
- Copie du code : le dossier du module contient une **copie** de `collector/flowmon_collector` (le Supervisor ne construit qu'avec le dossier du module). Après une modification : `python collector/sync_addon.py` et augmenter `version` dans `config.yaml` (sinon HA ne propose pas la mise à jour). Un test vérifie la copie.

## 7. Tests

```bash
cd collector
python -m pytest
```
Faux Home Assistant et faux flowmon sur de vrais sockets locaux (`tests/fakes.py`), reproduisant le comportement mesuré sur HA 2026.2.3. Aucune base de données nécessaire.
