# NOTES_F : citerne de mazout (capteur de niveau), pleins à chiffrer, recoupement des capteurs

Demande : la citerne de mazout a un capteur de **niveau** (volume) à l'intérieur et aura un capteur de **sortie** ; on recoupe les
deux pour vérifier la cohérence. Le niveau s'affiche comme celui du silo. Quand le niveau **monte** (plein détecté), l'application
demande **le prix de ce plein** (zone Administration + fenêtre orange non invasive sur la vue Usine) ; le prix s'affiche comme les euros.

## 1. Modèle (migration `004_storage_refills.sql` + `db/schema.sql` section 6)

- `storage_reading` : niveau relevé à la FIN de l'heure `ts` (origine `sensor` / `simulated` / `manual`). Remplace le niveau « calculé »
  (`v_storage_level`) pour un stock qui en a ; le silo de polystyrène garde le niveau calculé (pas de capteur).
- `storage_refill` : plein détecté. `status` = `pending` (à chiffrer) / `priced` / `dismissed` (« pas une livraison »). `unit_price` = prix **par
  unité** (€/L) ; le total se déduit (quantité x prix) et peut être saisi à la place du prix par litre. `hours` = durée du plein (livraison lente
  sur plusieurs heures), `level_before` / `level_after`, `origin` (`detected` / `simulated` ; un prix saisi à la main repasse en `detected`).
- Contrainte : `(status = 'priced') = (unit_price IS NOT NULL)`. Un prix à 0 est refusé (faute de frappe : utiliser « Pas une livraison »).

## 2. Détection (`backend/flowmon/storage.py`)

Seuls les stocks qui ont un flux entrant `measurement_mode: computed` (le flux de **livraison**, ici `fournisseur_mazout -> citerne_mazout`) sont suivis.
Livré = hausse du niveau + sortie mesurée - autres entrées mesurées, retenu s'il dépasse 3 % de la capacité (seuil fixe depuis le lot 2).
Les heures consécutives sont fusionnées en un seul plein. La quantité livrée est écrite comme mesure (`origin = 'computed'`) du flux de livraison :
ce flux vaut donc 0 (pas « inconnu ») les heures sans plein.

## 3. Coût du mazout (jamais stocké : tarifs dérivés)

Coût moyen pondéré. `rebuild_fill_tariffs` fabrique deux familles de tarifs (codes `plein_<id>`, `achat_<id>`) à chaque saisie :
- `achat_<id>` : tarif du flux de livraison pendant l'heure du plein = prix payé (la facture du jour montre donc l'achat comptant : barre en pointe) ;
- `plein_<id>` : tarif de la citerne à partir du plein = prix moyen du stock après ce plein (ce que coûte le mazout consommé par la chaudière).
Un plein non chiffré ou écarté n'a pas de tarif et ne bouge pas la moyenne ; sa livraison reste « sans tarif » (« n heures sans tarif » sur l'écran Coûts)
jusqu'à la saisie. Base de départ : le tarif d'entité non dérivé (`mazout_2026`, 0,95 €/L). Ces tarifs sont ignorés par l'avertissement « tarif périmé »
du chargeur et conservés par `flowmon load-config`.

## 4. Recoupement niveau / débitmètre

`GET /storage/{code}/consistency` : sur les heures SANS plein, baisse du niveau comparée à la sortie mesurée. Écart <= 3 % : `ok` ; <= 8 % : `warning` ;
au-delà : `alert` ; sortie < 50 : `unknown`. Sans relevé : `available: false`. Affiché dans le panneau de détail de la citerne (7 derniers jours, aucun euro :
permission `data.read`).

## 5. API et droits

- `GET /storage/refills?status=&entity=&limit=` (`finance.read` : porte les prix ; réponse `meta.pending`) ;
- `POST /storage/refills/{id}/price` corps `{unit_price}` OU `{total_price}` (`finance.edit`, `extra=forbid`, > 0) ; `POST .../dismiss` (`finance.edit`) ;
- nouvelle permission **`finance.edit`** : admin et manager (`flowmon/auth/permissions.py`). Le lecteur voit la liste sans pouvoir la modifier ; l'ouvrier n'a ni liste ni euros.
- `/graph` : le niveau d'un stock vient de `storage_reading` quand il existe (`measured: true`) ; la citerne affiche « Niveau relevé par le capteur ».

## 6. Simulation (POC uniquement, `backend/flowmon/tank_sim.py`, bloc `tanks:` de `config/usine_demo.simulation.yaml`)

Déterministe par (graine, citerne, heure), reprise au dernier relevé : en un coup ou heure par heure, mêmes relevés. Plein un jour ouvré à `refill_hour` quand le niveau
passe sous `refill_below` (ou en urgence sous 5 % de la capacité), jusqu'à 62-80 % de la capacité ; bruit du capteur 0,3 % ; le débitmètre lit 1,5 % de moins (visible au recoupement,
dans la tolérance). Les pleins de plus de 14 jours reçoivent un prix fictif d'historique (étiquette « fictif ») ; le plus récent reste à chiffrer pour tester l'application.
`flowmon simulate` REJOUE le niveau, les pleins et les prix saisis depuis le début de la période ; `flowmon serve` (simulation en continu) complète les relevés et rattrape aussi
une base existante. Le simulateur disparaît avec les vrais capteurs : un connecteur écrira `storage_reading` (origine `sensor`) et la détection fonctionnera sans changement.

## 7. Interface (`frontend/src/features/refills/`)

- `RefillPrompt` : fenêtre orange (avertissement moyen) en bas à gauche de la vue Usine, jamais bloquante ; « Plus tard » la repousse (sessionStorage), « Pas une livraison » écarte ;
  visible seulement avec `canEditPrices`. Compacte sur téléphone.
- `RefillList` : liste complète (saisie, correction) sur l'écran Coûts uniquement (retiré de l'Administration au lot 5b ; un manager n'a de toute façon pas accès à Administration).
- Bandeau « argent » de l'Usine : le mazout y est affiché comme l'électricité (`hourBill` / `stripPrice` dans `features/factory/model.ts` : prix du stock entre deux livraisons, 0 € d'achat sans livraison).
- Clés i18n `refill.*`, `consistency.*`, `permission.finance.edit` en en/fr/it (termes italiens à faire relire, voir NOTES_C.md).

## 8. Après mise à jour (PowerShell, depuis la racine du dépôt)

```powershell
flowmon load-config config\usine_demo.yaml    # applique la migration 004 et la nouvelle citerne / le flux de livraison
flowmon simulate --days 90                    # (re)crée relevés et pleins ; facultatif : `flowmon serve` rattrape tout seul au démarrage
flowmon serve
```

## 9. Points ouverts

- Partie TimescaleDB non testée (voir CLAUDE.md) ; `storage_reading` n'est pas une hypertable pour l'instant.
- Estimation ET mesure réelle sur la même clé : voir NOTES_A.md avant de brancher les vrais capteurs.
- Valorisation des autres ressources par commande/livraison : la saisie du prix d'un plein en est le premier cas (`valuation: orders` reste réservé).
