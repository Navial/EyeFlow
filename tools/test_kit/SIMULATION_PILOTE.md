# Simulation de l'usine pilote avec Home Assistant

Tous les capteurs de l'usine pilote sont simulés **dans Home Assistant** par un seul paquet YAML, et remontent à flowmon par le collecteur. Plus aucun script à laisser tourner. Usine `usine_pilote` uniquement, jamais une usine cliente. Valeurs : **exemples fictifs**, aucun secret dans ces fichiers.

Résultat attendu une fois l'historique accumulé : **36 flux sur 37** avec des valeurs (le 37ᵉ, la livraison de mazout, attend un plein de la citerne simulée), **9 flux de perte sur 9**, 3 bascules par semaine, 1 dérive, 1 alerte « Maximum dépassé », 2 pleins de silo à chiffrer. Contrôlé dans le bac à sable avec une semaine complète.

## Ce que le paquet simule (`collector/ha-simulation/flowmon_usine.yaml`)

26 capteurs, plus la citerne de mazout (paquet `flowmon_citerne.yaml`, déjà en place). Chaque capteur est une **fonction du temps** (heure locale de HA, un rapport toutes les 5 minutes) : rien à initialiser, rien à perdre au redémarrage. L'usine est cohérente : bilans d'énergie (réseau + solaire = consommations), d'eau et de matière à l'équilibre.

| Nom dans HA | entity_id attendu | Unité | Nature | Code flowmon |
|---|---|---|---|---|
| Débit mazout chaudière | `sensor.debit_mazout_chaudiere` | L/h | débit | `debitmetre_mazout` |
| Débit vapeur formeuse | `sensor.debit_vapeur_formeuse` | kg/h | débit | `cpt_vapeur_formeuse` |
| Énergie compresseur | `sensor.energie_compresseur` | kWh | index (cumul) | `cpt_compresseur_elec` |
| Niveau silo billes brutes | `sensor.niveau_silo_billes_brutes` | % | niveau | `niv_silo_pse_brut` |
| Débit vapeur prémousseur | `sensor.debit_vapeur_premousseur` | kg/h | débit | `cpt_vapeur_premousseur` |
| Débit air prémousseur | `sensor.debit_air_premousseur` | m³/h | débit | `cpt_air_premousseur` |
| Débit billes brutes | `sensor.debit_billes_brutes` | kg/h | débit | `cpt_billes_brutes_sortie` |
| Débit billes préexpansées entrée | `sensor.debit_billes_preexpansees_entree` | kg/h | débit | `cpt_billes_preexpansees_entree` |
| Débit billes préexpansées sortie | `sensor.debit_billes_preexpansees_sortie` | kg/h | débit | `cpt_billes_preexpansees_sortie` |
| Débit expédition | `sensor.debit_expedition` | kg/h | débit | `cpt_pesage_expedition` |
| Débit rebuts formeuse | `sensor.debit_rebuts_formeuse` | kg/h | débit | `pesage_rebuts_formeuse` |
| Débit sel adoucisseur | `sensor.debit_sel_adoucisseur` | kg/h | débit | `cpt_sel_adoucisseur` |
| Débit retour circuit | `sensor.debit_retour_circuit` | m³/h | débit | `cpt_circuit_retour` |
| Énergie chaudière | `sensor.energie_chaudiere` | kWh | index (cumul) | `cpt_chaudiere_elec` |
| Énergie osmoseur | `sensor.energie_osmoseur` | kWh | index (cumul) | `cpt_osmoseur_elec` |
| Énergie prémousseur | `sensor.energie_premousseur` | kWh | index (cumul) | `cpt_premousseur_elec` |
| Énergie formeuse | `sensor.energie_formeuse` | kWh | index (cumul) | `cpt_formeuse_elec` |
| Compteur production solaire | `sensor.compteur_production_solaire` | kWh | index (cumul) | `cpt_pv_production` |
| Compteur injection réseau | `sensor.compteur_injection_reseau` | kWh | index (cumul) | `cpt_pv_injection` |
| Compteur réseau principal | `sensor.compteur_reseau_principal` | kWh | index (cumul) | `cpt_reseau` |
| Compteur réseau secours | `sensor.compteur_reseau_secours` | kWh | index (cumul) | `cpt_reseau_secours` |
| Index eau de pluie | `sensor.index_eau_de_pluie` | m³ | index (cumul) | `cpt_eau_pluie` |
| Index eau douce osmoseur | `sensor.index_eau_douce_osmoseur` | m³ | index (cumul) | `cpt_eau_douce_osmoseur` |
| Index appoint circuit | `sensor.index_appoint_circuit` | m³ | index (cumul) | `cpt_appoint_circuit` |
| Index rejet régénération | `sensor.index_rejet_regeneration` | m³ | index (cumul) | `cpt_rejet_regeneration` |
| Index rejet concentrat | `sensor.index_rejet_concentrat` | m³ | index (cumul) | `cpt_rejet_concentrat` |

Les index (kWh, m³) sont `total_increasing` (classes `energy` et `water`) ; les débits et le niveau sont `measurement`. Le `unit` du collecteur doit être **identique** à l'unité de l'entité (le collecteur ne convertit rien et refuse l'envoi sinon).

Événements de la semaine :
- **Bascules** (le capteur devient « indisponible », donc rien n'est envoyé, et le flux passe sur son secours ou son estimation) : `Compteur réseau principal` mercredi 9 h-15 h ; `Énergie chaudière` jeudi 14 h → vendredi 7 h ; `Index eau douce osmoseur` lundi 10 h-14 h.
- **Dérive** : `Débit air prémousseur` lit +25 % toute la semaine face à son estimation (tolérance 15 %).
- **Pic** : compresseur mardi 15 h (41,5 kWh pour un maximum de 37).
- **Silo de billes brutes** : plein à 90 % mardi et vendredi 10 h (2 pleins à chiffrer dans l'app).
- **Solaire** : journée type de décembre, la même chaque jour (pas de météo variable).

## Installer

1. `git pull` sur le PC (et sur le serveur).
2. HA : copier `collector/ha-simulation/flowmon_usine.yaml` dans `/config/packages/` (à côté de `flowmon_citerne.yaml`) ; *Outils de développement > YAML > Vérifier la configuration* ; **redémarrer** HA. Fuseau de HA = **Europe/Brussels**.
3. HA > *Paramètres > Appareils et services > Entités* : vérifier que les 26 entités du tableau existent **avec ces identifiants exacts** (HA les déduit des noms). Sinon corriger le nom dans HA, ou régénérer le paquet.
4. Collecteur : remplacer la liste `sensors` par celle-ci (garder `catchup_days: 10`) puis redémarrer le module :
   ```
   python tools\test_kit\simulation_pilote.py collecteur --yaml      # module HA (YAML)
   python tools\test_kit\simulation_pilote.py collecteur             # fichier du collecteur (JSON)
   ```
5. Serveur (SSH `victor@bepos.be`, dossier `~/flowmon`) :
   ```
   git pull
   docker compose -f docker-compose.prod.yml up -d --build
   docker compose -f docker-compose.prod.yml exec api flowmon load-project config/projects/usine_pilote.yaml
   ```
6. Valeurs attendues à l'instant, à comparer à *Outils de développement > États* dans HA : `python tools\test_kit\simulation_pilote.py valeurs-ha`.

## Ensuite

- Les valeurs arrivent toutes les 5 minutes. À chaque redémarrage du collecteur, l'historique de HA (depuis l'installation du paquet) est renvoyé.
- Calcul immédiat des bascules et alertes (serveur) : `docker compose -f docker-compose.prod.yml exec api flowmon evaluate --project usine_pilote --hours 200`
- Dans l'application, à la main : chiffrer les pleins du silo ; saisir une livraison de sel (et une jauge) pour le stock de sel ; relever le compteur d'eau de ville (sinon ce flux reste sur son estimation).
- Contrôle (PC, jeton ou compte admin ; `--email` et `--password` ou variables `FLOWMON_EMAIL` / `FLOWMON_PASSWORD`) :
  ```
  python tools\test_kit\simulation_pilote.py --url https://bepos.be --email ... --password ... verifier --hours 72
  ```
  Attendu : ≥ 90 % des flux avec valeur, ≥ 2 flux de perte, aucun `[ÉCHEC]`. Les bascules et la dérive se voient dès qu'une semaine est passée (ou après le premier cycle correspondant).

## Facultatif : remplacer HA ou rejouer 7 jours sans attendre

Le même modèle sert au script (valeurs identiques à celles de HA, doublons ignorés par flowmon). Utile si HA est éteint, ou pour remplir 7 jours d'historique tout de suite :
```
$env:FLOWMON_INGEST_TOKEN = "fmi_..."
python tools\test_kit\simulation_pilote.py --url https://bepos.be --email ... --password ... historique --days 7 --avec-ha
python tools\test_kit\simulation_pilote.py --url https://bepos.be --email ... --password ... continuer --avec-ha      # à laisser allumé
```
Ne pas lancer `continuer --avec-ha` en même temps que HA : les valeurs seraient envoyées deux fois (sans conséquence, mais inutile). `--avec-citerne --niveau-depart 45` rejoue en plus la citerne, seulement si HA ne l'a jamais envoyée.

## Limites connues

- Les alertes « consommation hors ouverture » et « consommation anormale » demandent 2 semaines de données.
- La dérive n'est jugée que sur les dernières 24 h (permanente ici, donc toujours visible).
- Samedi sans production (comme la citerne simulée : lundi-vendredi).
- Passage heure d'été/hiver : une heure sans valeur.
- Après un redémarrage de HA, les capteurs reprennent à la prochaine échéance de 5 minutes.
- La citerne seule vient de `flowmon_citerne.yaml` : sans elle, le flux « livraison de mazout » n'a pas de valeur.
