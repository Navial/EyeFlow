#!/usr/bin/env python3
"""Lot 8 (prix) : met à jour README / CLAUDE / NOTES_G / config/usine_demo.yaml. Idempotent, CRLF-aware, n'écrase rien d'autre."""
import re, sys, pathlib
root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else '.')

def patch(name, fn):
    p = root / name
    if not p.exists():
        print("absent :", name); return
    raw = p.read_bytes()
    crlf = b"\r\n" in raw
    text = raw.decode("utf-8").replace("\r\n", "\n")
    new = fn(text)
    if new != text:
        p.write_bytes((new.replace("\n", "\r\n") if crlf else new).encode("utf-8"))
        print("modifié :", name)
    else:
        print("déjà à jour :", name)

def sub(text, old, new):
    return text.replace(old, new)

def readme(t):
    t = sub(t, "| Tarifs indexés sur le marché + comparaison de contrats (scénarios) | fait |",
            "| Prix des ressources : écran Prix (fixe, grille horaire, marché, période limitée, par livraison), versions datées, séries de prix | fait |")
    t = sub(t, "(silo, prix du marché, scénarios)", "(silo, prix du marché, prix versionnés)")
    t = sub(t, "`scenario` = jeu de tarifs (défaut `actual`) ; ", "")
    t = sub(t, "`/costs/by-entity`, `/costs/compare`, `/costs/scenarios`, `/tariffs`", "`/costs/by-entity`, `/tariffs`")
    if "/pricing/overview" not in t:
        t = sub(t, "| 6. Documentation |", "| 4b. Prix | `/pricing/overview`, `/pricing/resources/{code}`, `/pricing/curve`, `/pricing/versions` (POST, PUT et DELETE : droit `finance.edit`), `/pricing/series` et `/pricing/series/{code}/values` |\n| 6. Documentation |")
    t = sub(t, "Quatre repères (facture nette, moyenne par jour, plus gros poste,\n  contrat le moins cher)", "Trois repères (facture nette, moyenne par jour, plus gros poste)")
    t = re.sub(r"  la \*\*comparaison de contrats\*\* \(la même consommation[^\n]*\n  et le coût", "  et le coût", t)
    t = re.sub(r"SELECT scenario, round\(sum\(cost\)::numeric\) AS euros[^\n]*\n  FROM v_site_bill_by_scenario\n  WHERE[^\n]*\n", "", t)
    if "## Prix des ressources" not in t:
        t = re.sub(r"## Prix de l'électricité et comparaison de contrats\n.*?(?=\n## Organisation du dépôt)", """## Prix des ressources

Écran **Prix** (`#/prix`) : où chaque prix est défini, sa valeur, son historique. Aucune ressource n'est ciblée en dur : n'importe laquelle peut recevoir un prix.

- Un **prix** = une ligne (ressource + portée : toute l'usine, un équipement — les flux qui en sortent —, ou un flux précis ; coût ou revenu) faite de **versions datées** (table `tariff`).
- **Cinq rythmes** : `fixed` (une valeur), `schedule` (grille 24 h x 7 jours, plages nommées), `market` (série de prix x coefficient + supplément), `period` (entre deux dates), `delivery` (moyenne pondérée des pleins, dérivée par `storage.py`).
- On ne réécrit jamais le passé : changer un prix = ajouter une version à partir d'une date (la précédente saisie dans l'application se ferme ce jour-là). À portée égale, la version la plus récente couvrant l'heure l'emporte. Heure sans prix = trou (coût NULL), jamais zéro.
- Origine d'une version : `file` (YAML, non modifiable dans l'interface), `app` (saisie dans l'écran Prix, modifiable), `delivery`. Un tarif du YAML qui change = nouveau `valid_from`.
- **Séries de prix** (`price_series` + `price_hourly`) : créées et remplies dans l'application (un prix sur une période, ou liste collée), ou alimentées par un connecteur (ENTSO-E plus tard ; ramener les quarts d'heure à l'heure). Les prix du marché de la démo sont **simulés** (`prices:` dans `usine_demo.simulation.yaml`).
- L'ancienne comparaison de contrats (`scenario`) a été retirée ; un tarif YAML avec `scenario` est ignoré avec un avertissement. Codes réservés : `app_`, `plein_`, `achat_`.
- `backend/scripts/verify_costs.py` contrôle les calculs de coût sur une base de test (voir son en-tête).
""", t, flags=re.S)
    return t

def claude(t):
    old = re.search(r"- \*\*Scénarios de tarifs\*\*[^\n]*\n[^\n]*\n", t)
    if old:
        t = t.replace(old.group(0), """- **Prix versionnés** (migration `013_pricing.sql`, `backend/flowmon/pricing.py`, `api/routes_pricing.py`, écran `#/prix`) : une ligne de prix (ressource + portée site | équipement | flux, coût ou revenu) est faite de versions (`tariff`) avec `rhythm` (fixed | schedule | market | period | delivery), `origin` (file | app | delivery), `status` (estimated | confirmed). On n'écrit jamais le passé : nouvelle version à partir d'une date, la précédente `app` est fermée ; la plus récente couvrant l'heure gagne (`v_flow_cost`). Plus de scénarios : `v_flow_cost_by_scenario` et `v_site_bill_by_scenario` n'existent plus. Seules les versions `app` se modifient ; `delivery` reste dérivé par `storage.py`. Codes réservés `app_`, `plein_`, `achat_`.
""")
    t = t.replace("Le bloc « Quel contrat coûterait le moins ? » a été retiré de l'écran (l'API `/costs/compare` et les scénarios existent toujours).", "Le bloc « Quel contrat coûterait le moins ? » a été retiré de l'écran, puis l'API `/costs/compare` et les scénarios ont disparu au lot 8.")
    if "**Prix (`#/prix`)**" not in t:
        t = re.sub(r"(- \*\*Coûts \(`#/couts`\)\*\*[^\n]*\n)", lambda m: m.group(1) + "- **Prix (`#/prix`)** : `features/prices/` (`model.ts` pur + `prices.test.ts`, `hooks.ts`, `PricesView.tsx` liste + détail, `VersionDialog.tsx` assistant en 3 étapes portée > rythme > formulaire, `PriceGrid.tsx` grille horaire peinte, `SeriesManager.tsx`, `PriceChart.tsx`), alimenté par `/pricing/*`. Visible avec `finance.read` (`canSeeCosts`), modifiable avec `finance.edit` (`canEditPrices`). Les DELETE envoient aussi un `Content-Type: application/json` (le client le fait). Une courbe interrompue = jour sans prix, jamais zéro.\n", t, count=1)
    return t

def notes(t):
    t = t.replace("l'API `/costs/compare` et les scénarios restent.", "l'API `/costs/compare` et les scénarios ont été retirés au lot 8.")
    if "## Lot 8 — gestion des prix" not in t:
        t = t.rstrip("\n") + """

## Lot 8 — gestion des prix (15 nov. 2026)

Demande de Victor : « manque d'abstraction : voir où est défini une ressource et sa valeur ; fluctuation de prix » ; responsables dans l'application ; pas de ressource en dur ; 5 rythmes ; sandbox / configurable au maximum ; scénarios de contrats retirés.

- **Modèle** : une ligne de prix = ressource + portée (usine | équipement | flux) + coût/revenu, faite de **versions** (table `tariff` : `rhythm`, `origin`, `status`, `label`, `created_by`, `updated_at`). Migration `013_pricing.sql` (par projet, idempotente ; rejouée à chaque démarrage) : retire `tariff.scenario` et les vues par scénario, recrée `v_flow_cost`, `v_entity_input_cost`, `v_site_bill`. `005_no_roles.sql` protégée par un test d'existence de vue.
- **Règles** : jamais de réécriture du passé ; la version la plus récente couvrant l'heure gagne à portée égale ; la précédente version `app` est fermée à la date de la nouvelle ; supprimer une version rouvre la précédente ; seules les versions `app` se modifient (`file` et `delivery` : ajouter une version par-dessus) ; prix absent = trou (NULL).
- **API** (`/pricing/*`, lecture `finance.read`, écriture `finance.edit`) : `overview`, `resources/{code}`, `curve`, `versions` (POST, PUT, DELETE), `series` (+ `values`). Codes d'erreur métier traduits côté interface (`prices.error.*`).
- **Interface** : écran Prix (`#/prix`) — liste des ressources (sans prix / à vérifier), détail par ligne (prix maintenant, origine, prochain changement, historique, courbe), assistant d'ajout en 3 étapes, grille horaire peinte à la souris, séries (créer, saisir des valeurs en plage ou par collage). Page de documentation « Écran Prix » (`prix.fr.md`, capture `prix.png`).
- **Retraits** : scénarios, `/costs/compare`, `/costs/scenarios`, paramètre `scenario`, tarif YAML `elec_dynamique` (un tarif YAML avec `scenario` est ignoré avec un avertissement).
- **Limites connues / à discuter** : le rythme « par livraison » n'existe que pour les stocks où des pleins sont détectés (une livraison manuelle sur un stock sans capteur reste à imaginer) ; une série de marché alimentée seulement à la main laisse des trous (coûts inconnus) ; pas encore de lien depuis les écrans Coûts / Usine vers l'écran Prix ; les captures de la documentation datent d'avant l'onglet « Prix » dans le menu.
- Tests : backend 389 (dont une dizaine de tests de prix), frontend 264 (`features/prices/prices.test.ts`). Pas de nouvelle dépendance (`npm install` inutile).
"""
    return t

def yaml_(t):
    t = t.replace("""#   `scenario` (défaut `actual` = facture réelle) : jeu de tarifs alternatif pour comparer des
#   contrats sur la même consommation ; il remplace les tarifs `actual` de même portée.
""", """#   Les prix peuvent aussi se créer dans l'application (écran Prix) ; changer un prix ici =
#   ajouter un tarif avec un nouveau `valid_from` (le passé n'est jamais réécrit).
#   Codes réservés : `app_*`, `plein_*`, `achat_*`. `scenario:` n'existe plus (tarif ignoré).
""")
    t = re.sub(r"\n  # SCÉNARIO « contrat_dynamique »[^\n]*\n[^\n]*\n  - code: elec_dynamique\n(?:    [^\n]*\n)+", "\n", t)
    return t

patch("README.md", readme); patch("CLAUDE.md", claude); patch("NOTES_G.md", notes); patch("config/usine_demo.yaml", yaml_)
