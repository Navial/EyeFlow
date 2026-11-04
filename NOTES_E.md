# NOTES_E : écrans de compte, menu utilisateur, administration

Flux E. `README.md` et `CLAUDE.md` n'ont PAS été modifiés : le texte à y reporter est en dernière section. Le backend n'a pas été touché
(aucune migration, aucune route ajoutée). `measurement.origin` non touché.

## 1. Ce qui a changé

Tout est dans `frontend/src/` (aucune dépendance ajoutée).

| Fichier | Rôle |
|---|---|
| `api/client.ts` (réécrit) | `request()` unique : `credentials: 'same-origin'`, `Content-Type: application/json` sur tout ce qui n'est pas GET, 204 -> `undefined`. `ApiError` porte `status`, `detail`, `code`, `retryAfter`. Événements de session (`onAuthEvent`) + « époque » de session (`bumpSessionEpoch`) |
| `api/authTypes.ts`, `api/auth.ts` | types et appels : `/health`, `/auth/*`, `/admin/users`, `/admin/roles` |
| `auth/model.ts` (pur) | `resolveAuthState(health, me)` -> `loading / unreachable / off / anonymous / must_change / ready`, `hasPermission`, `adminAccess`, règles du mot de passe (`MIN_PASSWORD = 8`), `secondsLeft`... |
| `auth/errors.ts` (pur) | code d'erreur du flux B -> clé de traduction (`authErrorKey(error, contexte)`), ton (info/erreur), `retryAfterOf` |
| `auth/labels.ts` | libellés des rôles et permissions (tables littérales : le test i18n exige des clés écrites en toutes lettres) |
| `auth/AuthContext.tsx` | `AuthProvider`, `useAuth()`, `useCan(permission)` : démarrage (/health puis /auth/me), connexion/déconnexion (cache TanStack vidé), langue du compte, rafraîchissement de `me` |
| `auth/AuthGate.tsx` | n'affiche l'application (donc aucune requête de données) que si l'état est `ready` ou `off` |
| `auth/AccountScreens.tsx` | connexion, inscription, « compte créé, en attente », changement de mot de passe forcé |
| `auth/ChangePasswordForm.tsx`, `auth/AuthErrorText.tsx`, `auth/UserMenu.tsx` | formulaire (mode forcé ou boîte de dialogue), message d'erreur traduit, menu utilisateur + badge de rôle |
| `features/admin/` (`model.ts` pur, `hooks.ts`, `AdminView.tsx`) | page `#/admin` |
| `components/Form.tsx`, `Dialog.tsx`, `Brand.tsx`, `ThemeButton.tsx` | briques communes ; `Brand` et `ThemeButton` sortent de `App.tsx` |
| `lib/clipboard.ts`, `lib/useNow.ts` | copie avec repli `execCommand`, horloge pour les comptes à rebours |
| `auth.css` (nouveau) | tout le style des comptes et de l'administration ; `styles.css` n'est pas touché |
| `App.tsx`, `main.tsx`, `state/route.ts` | `App` = `<AuthGate><Workspace/></AuthGate>` ; `AuthProvider` dans `main.tsx` ; route `admin` + `parseRoute` exporté |
| `i18n/en.ts`, `fr.ts`, `it.ts` | nouveaux blocs : `common.*`, `nav.admin`, `user.*`, `role.*`, `permission.*`, `auth.*`, `account.*`, `admin.*` |

Tests ajoutés (46) : `auth/model.test.ts`, `api/client.test.ts`, `state/route.test.ts`, `features/admin/admin.test.ts`.

## 2. Lancer et tester

```powershell
# premier administrateur (une seule fois, base vide de comptes)
flowmon create-user --email vous@exemple.be --role admin
# API AVEC authentification (le simulateur tourne dedans), puis le front
flowmon serve
cd frontend; npm run dev
```

- Sans comptes : le flux B fournit `flowmon create-user`. Avec `flowmon serve --no-auth`, l'interface s'ouvre directement, sans connexion ni
  onglet Administration (`#/admin` affiche « Administration indisponible »).
- Tests : `cd backend; pytest` (241 : 146 sans base, 95 avec `TEST_DATABASE_URL`), `cd frontend; npx tsc --noEmit; npx vitest run` (136 tests, 9 fichiers).

## 3. Comment ça marche (à savoir avant de modifier)

- **Démarrage** : `GET /health` puis `GET /auth/me`. `auth: "off"` -> l'app s'ouvre. `/health` en 503 porte quand même `auth`.
  API injoignable -> écran « L'API ne répond pas » avec bouton Réessayer (pas de boucle infinie).
- **Perte de session** : on réagit au CODE, jamais au seul statut. 401 `not_authenticated` = session perdue (retour à la connexion, message
  « session expirée », cache vidé, écran demandé conservé dans le hash et retrouvé après connexion). 401 `invalid_credentials` n'est PAS une session
  perdue. 403 `must_change_password` -> écran de changement forcé. Un 401 d'une requête partie AVANT une connexion/déconnexion est ignoré
  (époque de session) : il ne doit pas déconnecter la session toute neuve.
- **État** : un compte dont le statut n'est pas `active` est traité comme anonyme. Le serveur relit rôle et permissions à chaque requête ;
  `me` est rafraîchi toutes les 5 minutes et au retour sur l'onglet, pour que l'interface suive un changement de rôle fait par un admin.
- **Langue** : à la connexion, la langue du compte PRIME (`applyAccountLanguage`, qui écrase le localStorage du visiteur). Si le compte n'en a
  pas, la langue courante est enregistrée (`PATCH /auth/me`). Le persistor (`registerLanguagePersistor`) n'est branché que connecté. L'inscription
  envoie la langue courante. Connecté, le sélecteur de langue est DANS le menu utilisateur (bureau : fenêtre déroulante ; téléphone : carte dans la feuille) ;
  non connecté (écrans de compte) ou `auth: off`, c'est le `LanguageSwitch` de l'en-tête.
- **Administration** : visible avec la permission `users.manage`. URL directe sans permission : « Accès refusé » traduit. La page ne dépend pas
  des données d'usine (elle marche même si `site`/`tree` échouent). Pastille du nombre de demandes en attente dans l'onglet (rafraîchie toutes
  les 60 s). Mot de passe temporaire : boîte de dialogue, affiché une fois, bouton Copier ; si le presse-papiers est refusé, message + texte
  sélectionnable. `last_admin` expliqué. Rétrograder soi-même demande une confirmation. Aucune confirmation par `window.confirm` : tout est dans la page.
- **Mobile (390 px)** : le tableau des utilisateurs devient une liste de cartes (`data-label`) ; aucune barre de défilement horizontale sur aucun écran.

## 4. Décisions prises (consignes ambiguës)

- Onglet Administration masqué si `auth: off` (il n'y a pas de comptes) ; la route affiche « indisponible » plutôt qu'« accès refusé ».
- Inscription : validation à l'envoi (pas à chaque frappe), liste de contrôle du mot de passe (8 caractères, confirmation identique ; au changement : différent de l'actuel).
- `#/admin` n'a pas de sous-routes (onglets de filtre dans la page, pas dans l'URL).
- Les en-têtes de langue : tutoiement en italien, vouvoiement en français (comme C).
- Style dans `auth.css` séparé pour limiter les conflits de fusion avec `styles.css`.
- Un compte en attente apparaît à la fois dans « Demandes en attente » et dans le tableau (filtre « En attente » pour les isoler).

## 5. Vérifié dans un navigateur (Playwright, Chromium)

Parcours complet avec captures lues (bureau 1280 px et mobile 390 px, clair et sombre, en/fr/it) : inscription -> « compte créé, en attente »
-> connexion refusée avec le message « en attente » -> connexion admin -> approbation -> connexion du nouvel utilisateur (aucun onglet Administration) ->
changement de rôle -> réinitialisation du mot de passe (mot de passe temporaire affiché une fois, copie, repli sans presse-papiers) -> changement
forcé (les données restent bloquées avant) -> déconnexion. Aussi : langue du compte retrouvée dans un autre navigateur vierge et sur un navigateur
dont le localStorage contenait une autre langue ; trop de tentatives (compte à rebours Retry-After) ; session perdue (retour à l'écran demandé) ;
erreur `last_admin` ; API injoignable puis Réessayer ; mode `--no-auth` (pas de connexion, pas d'onglet, `#/admin` indisponible) ; clavier (Entrée
valide, Échap ferme le menu et les boîtes de dialogue, focus piégé dans la boîte et rendu à la fermeture).
Mutations de contrôle : les tests purs échouent bien quand on casse le mappage des codes, `resolveAuthState` ou l'ignorance des 401 périmés.

## 6. Limites connues

- Les polices (`@fontsource`) répondent 403 dans CE bac à sable (lien symbolique de `node_modules`) : captures avec la police système. Sans effet ailleurs.
- La console Chromium journalise le 401 attendu de `GET /auth/me` pour un visiteur non connecté (c'est la façon de savoir qu'on n'est pas connecté).
- Les filtres du visiteur (`flowmon.filters.v2`) sont partagés entre les comptes d'un même navigateur (stockage local, pas par compte).
- Un admin qui change de langue sur un appareil ne met pas à jour ses autres appareils avant leur prochaine connexion (la langue du compte est lue à la connexion, pas à chaque rafraîchissement).
- L'écran de connexion ne pré-remplit pas l'e-mail après une session perdue.
- Pas de mémorisation « rester connecté » configurable (durée fixée par `FLOWMON_SESSION_HOURS`, côté B).

## 7. Observations hors périmètre (non corrigées)

- B : en mode `FLOWMON_AUTH=off`, `GET /auth/me` répond quand même 401 `not_authenticated` (le résumé de la route laisse entendre le contraire). Sans effet : l'interface décide
  d'après `/health`, mais un autre client pourrait s'y tromper.
- B : l'inscription n'a pas de limite de débit (seule la connexion en a une) : n'importe qui peut remplir la liste « en attente ». À traiter avant d'ouvrir à Internet.
- Pas de journal d'audit des actions d'administration (hors périmètre).

## 8. Texte à ajouter à README.md et CLAUDE.md

### README.md

Dans « L'application web » (après la liste des écrans) :

```
- **Compte** : l'application demande de se connecter (sauf `flowmon serve --no-auth`). « Créer un compte » envoie une demande : le compte reste « en attente » tant
  qu'un administrateur ne l'a pas validé (pas de vérification d'e-mail). Une personne dont un administrateur a défini un mot de passe temporaire doit en choisir un nouveau
  avant d'accéder aux données. Le menu en haut à droite (sur téléphone : dans le menu ☰) montre le nom et le rôle, donne le choix de la langue (mémorisé sur le compte et
  prioritaire à la connexion), le changement de mot de passe et la déconnexion.
- **Administration** (`#/admin`, réservée au rôle administrateur) : demandes en attente (Approuver / Refuser), tous les utilisateurs (rôle, activer/désactiver,
  mot de passe temporaire affiché UNE seule fois, avec bouton Copier), description des rôles. Une pastille indique le nombre de demandes en attente.
```

Dans « Tests » : `cd frontend; npm test` -> 136 tests ; `cd backend; pytest` -> 146 tests sans base, 241 avec la base de test (chiffres à recalculer après la fusion de D).

### CLAUDE.md

Dans « État actuel », bloc **Front** : remplacer « (vitest, 46 tests) » par « (vitest, 136 tests) » et ajouter :

```
- **Comptes (flux E)** : `AuthProvider` (`auth/AuthContext.tsx`) enveloppe tout ; `AuthGate` ne monte l'application (donc ne lance AUCUNE requête de données) que
  si `resolveAuthState(health, me)` vaut `ready` ou `off` (fonction pure, `auth/model.ts`). On réagit aux CODES d'erreur (`api/client.ts` : 401 `not_authenticated` = session
  perdue, 403 `must_change_password` = changement forcé ; un 401 `invalid_credentials` n'est PAS une session perdue), jamais au seul statut ; une réponse 401 partie avant
  une connexion/déconnexion est ignorée (`bumpSessionEpoch`). Le cache TanStack est vidé à chaque connexion/déconnexion. Tout appel passe par `request()` (cookie même origine,
  `Content-Type: application/json` sur les écritures). Les messages d'erreur viennent du `code`, jamais du `detail` serveur (anglais) : `auth/errors.ts`.
- Langue : celle du compte prime à la connexion (`applyAccountLanguage`) ; sinon la langue courante est enregistrée ; le persistor n'est branché que connecté. Connecté, le sélecteur est
  dans le menu utilisateur ; `LanguageSwitch` reste dans l'en-tête quand personne n'est connecté ou quand `auth: off`.
- Page `#/admin` (`features/admin/`) : permission `users.manage` (lue dans `/auth/me`, relue toutes les 5 min), indépendante des données d'usine, tableau -> cartes sur téléphone,
  confirmations dans la page (jamais `window.confirm`), mot de passe temporaire montré une seule fois. Styles dans `auth.css`.
- i18n : le test exige des clés écrites en toutes lettres : pour une clé choisie à l'exécution, utiliser une table littérale (`ROLE_KEYS`, `BY_CODE`...), jamais `` t(`x.${v}`) ``.
```

À la rubrique du backend, rien à changer. Points de fusion probables avec D : `App.tsx` (`Workspace`), `main.tsx` (ordre des providers), `state/route.ts`, `api/client.ts`
(tout appel passe par `request`/`getJson`), et les trois dictionnaires `i18n/*.ts` (blocs ajoutés en fin de fichier).
