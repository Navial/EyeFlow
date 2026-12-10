# Simulation de l'usine pilote (7 jours, puis en continu)

Une usine **cohérente** (bilans d'énergie, d'eau et de matière) jouée par des capteurs envoyés à flowmon. Usine `usine_pilote` uniquement, jamais une usine cliente. Toutes les valeurs sont des **exemples fictifs** ; aucun secret dans ces fichiers.

Résultat attendu sur 7 jours : **36 flux sur 37** avec des valeurs (le 37e, la livraison de mazout, attend un plein de la citerne dans HA), **9 flux de perte sur 9**, 8 bascules de source, une dérive de capteur, 1 alerte « Maximum dépassé », 2 pleins de silo à chiffrer.

## Qui envoie quoi

| Origine | Capteurs |
|---|---|
| **Home Assistant** (5 entités) | citerne de mazout (déjà en place) + **4 nouveaux capteurs** (ci-dessous) |
| **Script** `simulation_pilote.py` | les 22 autres capteurs « simulés », dont 3 qui se taisent à heures fixes (les « bascules ») |
| **Saisies à la main** (script) | relevé du compteur d'eau de ville (chaque jour 6 h), jauge et livraison de sel |
| Jamais d'envoi | `cpt_eau_osmosee` (statut « prévu »), `cpt_circuit_aller` (statut « en défaut ») |

### Les 4 capteurs à ajouter dans HA (fichier `collector/ha-simulation/flowmon_usine.yaml`)

| Nom affiché | entity_id attendu | unique_id | Unité | state_class | device_class | Code flowmon | Nature | Ce que c'est |
|---|---|---|---|---|---|---|---|---|
| Débit mazout chaudière | `sensor.debit_mazout_chaudiere` | `flowmon_debit_mazout_chaudiere` | L/h | measurement | — | `debitmetre_mazout` | débit (moyenne pondérée) | 32 L/h lundi-vendredi 4 h-22 h |
| Débit vapeur formeuse | `sensor.debit_vapeur_formeuse` | `flowmon_debit_vapeur_formeuse` | kg/h | measurement | — | `cpt_vapeur_formeuse` | débit | 120 kg/h en production (6 h-22 h, semaine) |
| Énergie compresseur | `sensor.energie_compresseur` | `flowmon_energie_compresseur` | kWh | total_increasing | energy | `cpt_compresseur_elec` | **index** (cumul) | pic le mardi 15 h (41,5 kWh, dépasse le maximum de 37) |
| Niveau silo billes brutes | `sensor.niveau_silo_billes_brutes` | `flowmon_niveau_silo_billes_brutes` | % | measurement | — | `niv_silo_pse_brut` | niveau (120 kg par %) | plein à 90 % mardi et vendredi 10 h |

Ces quatre capteurs sont des **fonctions du temps** (heure locale de HA, rapport toutes les 5 minutes) : aucun état, rien à initialiser, rien à perdre au redémarrage. Le script connaît les mêmes tables et peut donc rejouer sur 7 jours exactement ce que HA enverra (les doublons sont ignorés par flowmon).

**À vérifier après installation** : *Paramètres > Appareils et services > Entités* : les 4 `entity_id` ci-dessus doivent exister (sinon corriger `collecteur`, voir plus bas). Fuseau de HA = **Europe/Brussels**.

### Mappage collecteur (`python tools\test_kit\simulation_pilote.py collecteur` l'affiche)

```json
"sensors": [
  {"entity_id": "sensor.niveau_citerne_mazout",      "sensor": "niv_citerne_mazout",    "unit": "%"},
  {"entity_id": "sensor.debit_mazout_chaudiere",     "sensor": "debitmetre_mazout",     "unit": "L/h"},
  {"entity_id": "sensor.debit_vapeur_formeuse",      "sensor": "cpt_vapeur_formeuse",   "unit": "kg/h"},
  {"entity_id": "sensor.energie_compresseur",        "sensor": "cpt_compresseur_elec",  "unit": "kWh"},
  {"entity_id": "sensor.niveau_silo_billes_brutes",  "sensor": "niv_silo_pse_brut",     "unit": "%"}
]
```

## Scénario de la semaine

- **Bascules** (le capteur se tait, le flux passe sur son secours ou son estimation, puis revient) : compteur réseau mer 9 h-15 h (→ compteur de secours) ; compteur électrique chaudière jeu 14 h → ven 7 h (→ puissance nominale) ; compteur d'eau douce de l'osmoseur lun 10 h-14 h (→ ratio de l'eau osmosée).
- **Dérive** : le débitmètre d'air du prémousseur lit **+25 %** toute la semaine face à son estimation (tolérance 15 %). flowmon ne juge la dérive que sur les **dernières 24 h** : visible tant que le script tourne.
- **Silo** : deux pleins (mar/ven 10 h), à chiffrer dans l'app ; niveau recoupé avec la sortie mesurée de la balance doseuse (écart nul).
- **Sel** (stock sans capteur) : jauge 300 kg, livraison de 500 kg à 9 h le lendemain, jauge de contrôle.
- **Bilans** : consommations des 5 postes = réseau + solaire à moins de 1 % ; eau de ville = eau douce + appoint + régénération − pluie.
- **Pertes** : 9 flux de perte fonctionnels (fuites d'air, chaleur du compresseur, de la chaudière, de la formeuse, du prémousseur, déchets matière, etc.), mesurés, pesés ou estimés.

## Commandes (dans l'ordre)

Jeton `fmi_…` de l'usine pilote dans `FLOWMON_INGEST_TOKEN` (jamais dans un fichier du dépôt). Options globales (`--url`, `--email`, `--password`, `--sans-compte`) **avant** le nom de la commande.

1. **PC et serveur** : `git pull`.
2. **Home Assistant** : copier `collector/ha-simulation/flowmon_usine.yaml` dans `/config/packages/` (à côté de `flowmon_citerne.yaml`) ; *Outils de développement > YAML > Vérifier la configuration* ; redémarrer HA ; contrôler les 4 entités. Contrôle des valeurs attendues à l'instant : `python tools\test_kit\simulation_pilote.py valeurs-ha`.
3. **Collecteur** : ajouter les 4 lignes `sensors` ci-dessus (garder `catchup_days: 10`), redémarrer le module.
4. **Serveur (SSH `victor@bepos.be`, dossier `~/flowmon`)** :
   ```
   docker compose -f docker-compose.prod.yml up -d --build
   docker compose -f docker-compose.prod.yml exec api flowmon load-project config/projects/usine_pilote.yaml
   ```
5. **Historique de 7 jours** (PC, PowerShell, depuis la racine du dépôt) :
   ```
   $env:FLOWMON_INGEST_TOKEN = "fmi_..."
   python tools\test_kit\simulation_pilote.py --url https://bepos.be --email VOTRE_EMAIL --password VOTRE_MOT_DE_PASSE historique --days 7 --avec-ha
   ```
   Ajouter `--avec-citerne --niveau-depart 45` **seulement** si HA n'a jamais envoyé le niveau de la citerne.
6. **Calcul immédiat** (serveur) : `docker compose -f docker-compose.prod.yml exec api flowmon evaluate --project usine_pilote --hours 200`
7. **Contrôle** : `python tools\test_kit\simulation_pilote.py --url https://bepos.be --email … --password … verifier --hours 168`
8. **En continu** : `python tools\test_kit\simulation_pilote.py --url https://bepos.be --email … --password … continuer` (un envoi toutes les 5 minutes, relevé d'eau chaque jour ; `--rattrapage-heures 48` après une coupure).
9. Dans l'app : chiffrer les pleins en attente (silo de billes brutes).

Autres commandes : `plan` (qui envoie quoi), `valeurs-ha`, `ha-paquet` (régénère le YAML HA : `> collector/ha-simulation/flowmon_usine.yaml`), `collecteur`.

## Limites connues

- **`continuer` doit rester allumé** : sans lui, les 22 capteurs simulés se taisent. Sur le serveur : `docker run -d --restart unless-stopped --env-file ~/sim.env -v ~/flowmon:/app -w /app python:3.12-slim sh -c "pip install -q tzdata && python tools/test_kit/simulation_pilote.py --url https://bepos.be --email … continuer"` (`~/sim.env` contient `FLOWMON_INGEST_TOKEN=…`, hors dépôt).
- **« Consommation hors ouverture » et « Consommation anormale »** demandent 2 semaines de données : ces alertes n'apparaissent qu'à partir de la semaine 2.
- **Dérive** : jugée sur les dernières 24 h ; elle ne se « rejoue » pas dans le passé.
- **Samedi sans production** (règle HA de la citerne : lundi-vendredi).
- **Passage heure d'été/hiver** : une heure sans valeur (heure locale naïve dans HA).
- **Citerne** : le niveau vient uniquement de HA ; sans lui, le flux « livraison de mazout » n'a pas de valeur (c'est le 37e flux).
- **Eau de ville** : relevé manuel quotidien à 6 h ; entre deux relevés le flux bascule brièvement sur son estimation (normal pour une source manuelle).
