# Kit de test de l'usine pilote (Raspberry Pi + Home Assistant)

> **Simulation complète (37 flux, pertes, bascules, 7 jours) : voir `SIMULATION_PILOTE.md`.** Ce fichier décrit l'essai « citerne seule » (tous les autres capteurs silencieux), conservé pour mémoire.

But : vérifier la chaîne **capteur simulé dans Home Assistant → collecteur → flowmon**, sur l'usine `usine_pilote` (l'usine démo sans aucun capteur simulé).

Ce qui parle : **le niveau de la citerne de mazout** (simulé dans HA, `collector/ha-simulation/`). Tous les autres capteurs sont déclarés « installés » mais **silencieux** : flowmon n'invente rien pour eux (« pas de valeur », jamais 0), sauf là où une estimation est déclarée sur le flux.

Pour les scénarios de bascule capteur → secours / estimation (capteur muet, trou, rebouclage, lecture corrigée...), voir le kit « données réelles » existant : `SCENARIOS.md` (usine de test). Il reste séparé : il n'a pas besoin de Home Assistant.

## 1. Installation de l'usine pilote (une fois)

Sur le serveur (bepos.be) ou en local, depuis la racine du dépôt :

```
flowmon load-project config/projects/usine_pilote.yaml
flowmon ingest-token create --name "Collecteur Raspberry" --project usine_pilote
```

- Sur bepos.be : `docker compose -f docker-compose.prod.yml exec api flowmon …` (le dossier des projets est déjà réglé par `FLOWMON_PROJECTS_DIR`).
- Le jeton `fmi_…` ne s'affiche qu'une fois : le coller dans la configuration du collecteur (HA), **jamais dans un fichier du dépôt**.
- L'usine apparaît dans le sélecteur d'usines de l'application. Les comptes sont communs à toutes les usines.
- `load-project` peut être relancé après un changement du fichier : il recharge sans doublon.

## 2. Deux façons de tester

**A. Avec le vrai Home Assistant** (Pi branché) : installer `collector/ha-simulation/flowmon_citerne.yaml` dans HA et régler le collecteur (`collector/ha-simulation/README.md`). Attendre une heure pleine, puis lancer seulement le contrôle (§3).

**B. Sans Home Assistant** (avant que le Pi soit prêt, ou pour rejouer plusieurs jours d'un coup) : le script joue HA et le collecteur, avec les mêmes règles.

```powershell
$env:FLOWMON_INGEST_TOKEN = "<jeton de l'usine pilote>"           # dans la console seulement
python tools\test_kit\essai_pilote.py --url https://bepos.be historique --days 6 --start-level 27
flowmon evaluate --project usine_pilote --hours 170                  # sinon attendre l'heure pleine suivante
```

`--start-level 27` fait passer le niveau sous 20 % puis déclenche un plein en quelques jours. Ne pas mélanger A et B sur la même base (deux séries de niveaux).

## 3. Contrôle automatique

```powershell
python tools\test_kit\essai_pilote.py --url https://bepos.be verifier --days 6 --start-level 27 --email admin@... --password ...
```

Sans `--email`, seulement possible quand l'API tourne sans compte (`--no-auth`, développement). Avec le vrai HA, `--days` et `--start-level` ne servent qu'à calculer les repères (niveaux attendus) : ils ne s'appliquent que si le scénario B a été utilisé.

Le script contrôle :

| Bloc | Résultat attendu |
|---|---|
| Capteurs | niveau de la citerne : « ok » ; les 25 autres capteurs « jamais reçu » |
| Citerne | niveaux horaires égaux à la simulation (écart 5 L au plus) ; chaque plein simulé détecté (environ 6 000 L, prix à saisir) |
| Alertes | « Stock bas » ouverte ou résolue si le niveau est passé sous 20 % ; aucune alerte de consommation anormale |
| Flux | 37 flux ; débit de mazout = estimation (« Débit fixe pendant les horaires ») ; compresseur sans aucune valeur (jamais 0) |
| Prix | prix en vigueur pour l'électricité, le mazout, l'eau, le polystyrène, le sel |

Chaque ligne est `[OK]`, `[ÉCHEC]` ou `[À VÉRIFIER]` ; code de sortie 0 si aucun échec.

## 4. À regarder dans l'application (usine « Usine pilote », à la main)

| N° | Écran | Résultat attendu |
|---|---|---|
| 1 | Usine, clic sur la citerne | niveau relevé par le capteur (baisse régulière en journée ouvrée, stable la nuit et le week-end), jamais de valeur à 0 sans raison |
| 2 | Usine, fenêtre orange | après un plein : « Plein détecté : Citerne mazout », prix demandé. Saisir par exemple 0,92 €/L : le plein passe en « chiffré » |
| 3 | Facture, jour du plein | achat de mazout = quantité x prix saisi ; avant la saisie du prix : montant vide (« — »), jamais 0 € |
| 4 | Alertes | « Stock bas » (citerne sous 20 %) puis résolue après le plein ; jusqu'à 4 « Bascule de source » (info) : capteur muet remplacé par son estimation (mazout, électricité chaudière, eau adoucie, eau de ville) |
| 5 | Flux | 6 flux avec une valeur **estimée** (≈) : mazout de la chaudière, électricité de la chaudière, eau osmosée, eau adoucie, air de la formeuse, eau de ville ; les autres capteurs affichent « Pas de valeur » |
| 6 | Flux, fiche d'un flux muet (ex. Tableau → Compresseur) | « Compteur d'énergie » **Jamais reçu** ; aucune valeur, aucune alerte (rien n'est calculé sans donnée) |
| 7 | Prix | électricité HP/HC (0,28 / 0,19 € le kWh en 2026), mazout 0,95, eau de ville 4,50, eau de pluie 0, polystyrène 1,65, sel 0,30 ; injection solaire en revenu (0,06) ; aucune série du marché |
| 8 | Administration > Données, flux du mazout | valeurs « estimée » aux heures ouvrées (32 L) et 0 ailleurs ; source « Débit fixe pendant les horaires » |
| 9 | Usine, instant présent | suit l'horloge (« En direct ») tant que le niveau de la citerne arrive depuis moins de 24 h |
| 10 | Arrêt de HA ou du collecteur | les heures sans niveau restent vides (jamais 0, rien d'inventé) ; au retour, le collecteur rattrape ce que HA a gardé en historique (jusqu'à 10 jours) |
| 11 | Plein à la demande (HA) | exécuter le script « Citerne mazout : livrer un plein maintenant » : +60 % en 25 minutes ; flowmon détecte le plein dès que l'heure est terminée |

## 5. Limites connues

- Les valeurs de la simulation (32 L/h, seuil 20 %, +60 %) sont des exemples : si on les change dans HA, changer aussi `est_mazout_fixe` dans `usine_pilote.yaml` (sinon le recoupement niveau / débit s'écarte).
- Un capteur de niveau en pourcentage est converti en litres par le `factor` du capteur (100 pour une citerne de 10 000 L). La conversion hauteur → volume n'existe pas.
- Une heure avec un niveau trop ancien (plus de 30 minutes avant la fin de l'heure) n'a pas de niveau : trou visible, jamais 0.
- L'historique de plus de 72 h n'est évalué par les alertes qu'avec `flowmon alerts evaluate --since AAAA-MM-JJ` (rejeu) : en fonctionnement normal la passe horaire les ouvre au fil de l'eau.
