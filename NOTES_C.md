# NOTES_C : internationalisation (en / fr / it)

Flux C. Tout ce qui suit est vérifié (tests + navigateur, voir la fin). `README.md` et `CLAUDE.md` n'ont PAS été modifiés : le texte à y
reporter est en dernière section.

## 1. Contrat final (ce que les autres flux peuvent utiliser)

Tout est exporté par `frontend/src/i18n/index.ts` (importer depuis `'../i18n'`, jamais depuis les fichiers internes).

| Export | Rôle |
|---|---|
| `I18nProvider` | racine (déjà dans `main.tsx`) : `<html lang>`, titre de l'onglet, synchronisation entre onglets |
| `useT()` -> `t(clé, params?)` | traduction dans la langue courante ; `{nom}` pour l'interpolation ; `{ n }` choisit le pluriel (`xxx.one` / `xxx.other`) |
| `translate(clé, params?)` | idem hors React (formats, tests, `buildLayers`...) ; `translateIn(lang, ...)` pour une langue précise |
| `useLang()` | `{ lang, setLang, locale }` ; `setLang` = choix de la personne (appliqué, mémorisé, signalé au persistor) |
| `Lang`, `LANGS`, `LANG_NAMES`, `LOCALES` | `'en' \| 'fr' \| 'it'`, liste, nom de chaque langue dans sa langue, locale Intl (en-GB, fr-BE, it-IT) |
| `resolveInitialLang({ stored, account, navigatorLanguages })` | fonction PURE (testée) : mémorisé > compte > navigateur > `en` |
| `registerLanguagePersistor(fn)` | le flux E y branche l'écriture de la langue sur le compte ; renvoie la fonction qui débranche |
| `applyAccountLanguage(lang)` | à la connexion : la langue du compte prime. Elle est appliquée et copiée dans localStorage, mais le persistor n'est PAS appelé (on ne réécrit pas ce qu'on vient de lire). Langue inconnue ou vide : ignorée |
| `LanguageSwitch` | boutons EN / FR / IT ; déjà dans l'en-tête (à côté du thème) et, comme l'en-tête est dans la feuille du menu, dans le menu mobile. Aussi sur les écrans d'erreur / chargement |
| `localName(item)`, `useName()` | nom d'un élément de l'API : `item.names?.[lang] ?? item.name` |
| `localizeNames(data, lang)`, `useLocalizer()` | remplace en profondeur `name` par `names[lang]` (aussi `from_names`/`from_name`, `descriptions`/`description`...) |
| `RichText` | texte traduit contenant des éléments : `<RichText k="app.error.hint" values={{ command: <code>...</code> }} />` |
| `hasKey`, `translateOptional` | pour les clés construites à l'exécution (`attr.${nom}`), `null` si absente |
| `setCurrentLang(lang)` | change la langue SANS mémoriser (tests) |

Ordre de résolution au démarrage : localStorage `flowmon.lang` > langue du compte (`applyAccountLanguage`) > `navigator.languages`
(premier `en`/`fr`/`it`, région ignorée) > anglais. `<html lang>` et `document.title` suivent la langue. Si `localStorage` est
inaccessible (navigation privée), tout fonctionne sans mémorisation.

Le flux E branchera donc, à la connexion : `applyAccountLanguage(compte.language)` ; au démarrage de l'application :
`registerLanguagePersistor((lang) => api.patch('/me', { language: lang }))` (adapter au vrai appel).

### Noms venant de l'API
Partout où l'API renvoie un `name`, elle renvoie aussi `names` : `{ "en": ..., "fr": ..., "it": ... }` (les langues fournies par le
fichier d'usine) ou `null` (texte simple valable pour toutes les langues). `name` n'est jamais supprimé : c'est l'anglais s'il est
fourni, sinon le texte donné. Champs : `site`, `resources`, `zones`, `tree` (site/zones/entités, y compris la zone fictive `_none`
« No zone / Sans zone / Senza zona »), `entities`, `entity/{code}` (+ `from_names`, `to_names`, `resource_names`, `zone_names`),
`graph` (nodes, zones, resources, edges avec `names`, `description`, `descriptions`), `series` (`flow_names`), `sankey`, `losses`
(`from_names`), `costs` (`entity_names`), `admin/status`. Les requêtes TanStack du front passent par `select: localize`
(`useLocalizer`) : les écrans reçoivent donc déjà `name` dans la langue courante. Un nouvel écran qui appelle l'API doit faire de même
(ou utiliser `useName()`).

## 2. Ajouter une clé
1. La déclarer dans `frontend/src/i18n/en.ts` (référence), puis `fr.ts` et `it.ts` : TypeScript refuse un dictionnaire incomplet ou en trop.
2. L'utiliser : `t('domaine.sujet')`. Une clé inexistante ne compile pas.
3. Pluriel : deux clés `xxx.one` et `xxx.other` (les deux obligatoires), appel `t('xxx', { n })`. Ne jamais terminer une clé ordinaire par
   `.one/.other/.zero/.two/.few/.many` (le type la prendrait pour un pluriel).
4. Les `{marqueurs}` doivent être identiques dans les trois langues (test de parité).
5. Clés construites à l'exécution : seulement des familles existantes (`attr.*`, `tariff.period.*`, `kind.*`, `group.*`...) via
   `translateOptional` ; le test « clés utilisées » les connaît par préfixe (voir `i18n.test.ts`).
6. Vocabulaire : « Input » et « Output » (clés `io.input` / `io.output`) sont les mêmes mots dans les trois langues (test dédié).

## 3. Ajouter une langue (ex. `nl`)
Front : (1) `i18n/nl.ts` copié de `en.ts` avec `export const nl: Dict = {...}` ; (2) dans `core.ts` : type `Lang`, `LANGS`, `LOCALES`
(`nl: 'nl-BE'`), `LANG_NAMES`, `DICTS` ; (3) rien d'autre : `isLang`, le sélecteur, les formats, `localizeNames` suivent `LANGS`.
Backend : ajouter `"nl"` à `I18N_LANGS` dans `config.py` (les noms `{ nl: ... }` du fichier d'usine passent alors la validation ;
les colonnes `*_i18n` sont des JSONB libres, pas de migration). Tests : `i18n.test.ts` vérifie la parité de chaque langue de `LANGS`
automatiquement (ajouter `nl` dans `DICTS` du test).

## 4. Fichier d'usine et base
- `name` (site, ressource, zone, entité, flux) et `description` d'un flux : texte simple OU `{ en: ..., fr: ..., it: ... }` (au moins
  une langue, langues inconnues refusées). Les autres `description` restent des textes simples. Validation dans `config.py`
  (`i18n_split`, `_check_i18n`).
- Base : `name_i18n JSONB` sur `site`, `resource`, `zone`, `entity`, `flow` et `description_i18n` sur `flow`
  (`db/migrations/003_i18n_names.sql`, idempotente, appliquée seule par `flowmon load-config` / `serve` ; `db/schema.sql` identique).
  `name` / `description` gardent l'anglais (ou le texte donné) ; `NULL` dans `*_i18n` = texte simple.
- `flowmon load-config` recharge les traductions ; l'API les relit à chaque appel (pas de cache).
- `usine_demo.yaml` : 38 noms et 16 descriptions de flux traduits dans les trois langues. Orthographe anglaise = britannique (en-GB).

## 5. Formats
`lib/format.ts` et `lib/time.ts` suivent la langue : en-GB (24 h), fr-BE, it-IT. Milliers séparés dès 1 000 dans les trois langues
(`useGrouping: 'always'` : sans cela l'italien donne « 1404 » ou « 1.404 » selon le moteur JavaScript, Node et Chromium diffèrent).
Espace insécable avant les unités. Heures : « 14:00 » (en, it), « 14 h » (fr). Les libellés de période tarifaire (`tariff.period.*`),
de type d'élément (`kind.*`), de catégorie de ressource (`group.*`), les caractéristiques de configuration (`attr.*`, repli lisible
« puissance kw » -> « Puissance kw » pour une clé inconnue) sont des clés de dictionnaire.

## 6. Décisions et limites
- Messages d'erreur du serveur : non traduits (consigne). Le front affiche un message traduit par code HTTP (`error.*`, 0 = serveur
  injoignable) et garde le `detail` du serveur en petit dessous (`ApiError.detail`, composant `ErrorText`).
- Les routes `#/usine` et `#/couches` ne changent pas (liens existants).
- ECharts : `aria` désactivé (il génère de l'anglais) ; le conteneur du graphique porte un `aria-label` traduit.
- Les mémos qui dépendent de textes (`structureKey` du diagramme, modèle des couches) incluent la langue : l'agencement ELK est recalculé
  au changement de langue (les noms de zones changent la taille des cadres).
- `site.name_i18n` ajouté en plus de ce que demandait la mission (le nom de l'usine s'affiche dans l'en-tête).
- Le champ date du navigateur (`<input type="date">`) suit la langue de l'interface du navigateur / du système, pas `<html lang>` : on
  y voit « 10/23/2026 » même en français sous un navigateur en anglais. Non corrigeable sans remplacer le champ.
- Environnement de test seulement : dans ce bac à sable `node_modules` est un lien vers `/home/claude/flowmon`, hors de la liste de
  fichiers autorisés de Vite : les polices IBM Plex répondent 403 (repli sur la police système, le texte reste lisible). Sans lien sur
  la machine de Victor.
- Base de test PostgreSQL simple (sans TimescaleDB) : `db/schema.sql` contient un bloc `[[TIMESCALE:BEGIN]]...[[TIMESCALE:END]]` ; pour
  les tests API j'ai préparé la base avec un script jetable (`/tmp/flux-C/prep_test_db.py`, hors dépôt) qui recrée le schéma en remplaçant ce
  bloc par une vue `measurement_daily` simple. À rejouer après toute modification de `schema.sql`.

## 7. Termes italiens à faire relire (par une personne du métier qui parle italien)
Traduits avec soin mais à valider par quelqu'un du métier (EPS = polystyrène expansé) :
- **Mazout -> « Olio combustibile »** : en Belgique « mazout » désigne le fioul de chauffage ; l'équivalent exact en italien est plutôt
  « gasolio da riscaldamento » (« olio combustibile » est le fioul lourd). L'anglais « Heating oil » colle au gasolio. À trancher.
- **Utilités -> « Servizi ausiliari »** (variantes : « Utenze », « Servizi generali », ou l'anglicisme « Utilities » courant en usine).
- **Prémousseur -> « Preespansore »** et **Formeuse -> « Stampatrice »** (variantes possibles : « pressa di stampaggio », « formatrice »).
- **Polystyrène (billes brutes) -> « Polistirene (perle grezze) »** ; « perle » pour « billes » (EPS : « perle di polistirene »).
- **Osmoseur -> « Unità a osmosi inversa »**, **Eau osmosée -> « Acqua osmotizzata »** (ou « acqua demineralizzata »).
- **Eau brute -> « Acqua grezza »**, **Eau de ville -> « Acqua di rete »**, **Eau sale (rejets) -> « Acque reflue (scarichi) »**.
- **Tableau électrique général -> « Quadro elettrico generale »**, **Silos de stockage -> « Silos di stoccaggio »**.
- **Aller / Retour -> « Mandata / Ritorno »** (circuit de fluide), **Régénération -> « Rigenerazione »**, **Rejet du concentrat -> « Scarico del concentrato »**.
- **Chaleur perdue -> « Calore di scarto »**, **Déchets de matière -> « Scarti di materiale »**, **Rebuts de moulage -> « Scarti di stampaggio »**.
- Interface : **Layers -> « Livelli »** (écran en couches ; variante « Strati »), **Machine -> « Macchina »**, **Outlet (sink) -> « Uscita »**,
  **Source -> « Fonte »**, **ore di punta / ore vuote** (HP / HC) et **prezzo di mercato** (spot), **Stock -> « scorta »**.
- Formatage italien : pas de relecture nécessaire, c'est `Intl` (it-IT).

- Édition et plus-value solaire (clés `edit.*`, `panel.gain.*`, `panel.revenue.*`, `node.gain*`) : « guadagno » pour la plus-value,
  « ricavo » pour le revenu de l'injection, « immissione in rete », « riacquistato », « stoccaggio », « uscita » (sortie du système).
- Citerne de mazout (clés `refill.*`, `consistency.*`) : « rifornimento » (plein), « cisterna » (citerne), « consegna » (livraison), « fittizio » (prix d'historique inventé),
  « verifica incrociata dei sensori » (recoupement niveau / débitmètre), « livello rilevato » (niveau mesuré par le capteur).

## 8. Points de fusion probables (fichiers que d'autres flux modifient aussi)
`frontend/src/App.tsx` (en-tête : `<LanguageSwitch />` avant `ThemeButton`, textes), `main.tsx` (`I18nProvider`), `api/client.ts`
(`apiError`, `ApiError.detail`), `api/queries.ts` (`select: localize` sur chaque hook : un nouveau hook doit l'ajouter), `api/types.ts`
(`names`), `styles.css` (bloc « langue » en fin de fichier + resserrement de `.cost-strip` en mobile), `backend/flowmon/config.py`
et `loader.py`, `db/schema.sql`, `routes_*.py` (chaque route qui renvoie un nom ajoute `names`), `usine_demo.yaml` (noms au format
`{ en, fr, it }`). Toute chaîne visible d'un nouvel écran doit passer par `t()` : le test « aucun texte français en dur » et le test
« toute clé citée existe » l'imposent.

## 9. Hors périmètre / observé sans corriger
- Les valeurs numériques des « Caractéristiques » d'une entité (capacité, niveau initial) n'ont pas d'unité affichée (comportement d'avant).
- Les unités (`kWh`, `m³`, `kg`) ne sont pas traduites (symboles).
- Flux D (Sankey) : la route `/sankey` renvoie `names` ; l'écran lui-même n'existe pas encore dans ce flux.

## 10. Texte à reporter dans README.md / CLAUDE.md
**README.md** (section interface / fichier d'usine) :
> Langues : l'interface existe en anglais, français et italien (sélecteur EN / FR / IT dans l'en-tête et dans le menu mobile). La langue
> par défaut est celle du navigateur (si en/fr/it), sinon l'anglais ; le choix est mémorisé dans le navigateur (`flowmon.lang`).
> Les mots « Input » et « Output » sont les mêmes dans toutes les langues. Dans le fichier d'usine, `name` (et la `description` d'un
> flux) peut être un texte ou `{ en: ..., fr: ..., it: ... }` ; l'API renvoie `name` et `names`.
> Remplacer, ligne 191, « libellés français dans `frontend/src/lib/icons.ts`, `GROUP_LABEL` » par « libellés dans les dictionnaires
> `frontend/src/i18n/*.ts` (clés `group.*`) ».

**CLAUDE.md** (décisions / conventions) :
> - i18n maison (pas de bibliothèque) dans `frontend/src/i18n/` : `en.ts` est la référence, `fr.ts` et `it.ts` doivent avoir les mêmes clés
>   (TypeScript + `i18n.test.ts`). Tout texte visible passe par `useT()` / `translate()` ; jamais de français en dur dans un composant.
> - Vocabulaire : « Input » / « Output » dans toutes les langues (plus de « Reçoit / Fournit »).
> - Noms traduits : colonnes `name_i18n` (et `description_i18n` pour les flux), API `name` + `names`, front `select: localize`.
> - `buildLayers.ts` : la couche d'une entité qui « fournit » = Output, qui « reçoit » = Input (à adapter ligne 106).
> - Les messages du code et des tests restent en français, les textes de l'interface sont dans les dictionnaires.

## 11. Vérification faite
- `python3 -m pytest` : 98 tests passent (dont les tests de validation des noms traduits, du chargement idempotent, de l'API et de la migration).
- `npx tsc --noEmit` : propre. `npx vitest run` : 90 tests passent (46 d'origine mis à jour + 44 nouveaux : langue de départ, parité des clés et des
  `{marqueurs}`, pluriels, interpolation, persistance / persistor, `localizeNames`, `errorKey`, sélecteur et `RichText` rendus, garde sur le
  code source : clé inexistante, français en dur, clé du dictionnaire jamais utilisée). `npx vite build` : OK.
- Navigateur (Playwright, Chromium 141, `/tmp/flux-C/shots/`) : écran Usine (détail, schématique, euros, panneau de machine, de flux, de stock,
  zone repliée, deux menus de filtres), écran Couches (infobulle ECharts), mobile 390x844 (barre de 40 px, menu ouvert avec le sélecteur de langue),
  dans les trois langues. Contexte `locale: 'it-IT'` : italien automatique ; clic EN, rechargement : reste anglais (`flowmon.lang`) ;
  `de-DE` : anglais. Balayage du texte du DOM (texte, `aria-label`, `title`, `placeholder`) en en/it : aucun mot français, aucune clé brute ;
  en fr : aucun mot anglais ; aucun nom d'une autre langue ; contrôle négatif du balayage fait. Aucun défilement horizontal de 390 à 1440 px.
