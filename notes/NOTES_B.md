# NOTES_B : comptes, authentification, rôles (backend + CLI)

Flux B. Pas d'interface (c'est le flux E). Tout ce qui suit a été exécuté pour de vrai dans `/home/claude/ws/B` (PostgreSQL 16, Python 3.13) :
pytest 185 tests verts (111 sans base + 74 avec `TEST_DATABASE_URL`), `tsc --noEmit` propre, vitest 46 verts, séquence curl ci-dessous.

## 1. Ce qui a changé

| Fichier | Rôle |
|---|---|
| `db/migrations/002_auth.sql` + `db/schema.sql` (section 5, même contenu, vérifié par un test) | tables `role`, `app_user`, `app_session` ; 4 rôles semés |
| `backend/flowmon/auth/` (nouveau, **sans FastAPI**, réutilisé par la CLI) | `passwords.py` (scrypt, politique, mot de passe temporaire), `tokens.py`, `permissions.py` (registre unique), `ratelimit.py`, `settings.py` (variables `FLOWMON_*`), `store.py` (accès base : comptes, sessions, garde-fou last_admin) |
| `backend/flowmon/api/auth_deps.py` (nouveau) | `ApiError`, cookie, `optional_session`, `current_session`, **`require_permission("...")`** |
| `backend/flowmon/api/routes_auth.py` (nouveau) | `/health`, `/auth/register|login|logout|me|change-password` |
| `backend/flowmon/api/routes_users.py` (nouveau) | `/admin/users...`, `/admin/roles` (nommé ainsi car `routes_admin.py` existe déjà et contient l'écran 5 : config, capteurs, qualité) |
| `backend/flowmon/api/middleware.py` (nouveau) | garde ASGI : 415 sans JSON sur POST/PUT/PATCH/DELETE sous `/api/`, `Cache-Control: no-store` sur `/auth` et `/admin` |
| `backend/flowmon/api/app.py` (modifié) | réglages, gestionnaires d'erreurs, middleware, CORS, `data.read` sur les routeurs de données, nettoyage des sessions au démarrage |
| `backend/flowmon/api/routes_core.py` (modifié, 4 lignes) | l'ancienne route `/health` retirée (la nouvelle est ouverte, dans `routes_auth.py`) |
| `backend/flowmon/cli.py` (modifié) | `create-user`, `reset-password`, `list-users`, `serve --no-auth` |
| `backend/tests/test_auth_core.py`, `test_auth_api.py` (nouveaux) ; `test_api.py` (fixture seulement) | 54 + 48 tests nouveaux ; les 26 tests d'API tournent maintenant avec une VRAIE session d'admin |

Aucune dépendance ajoutée (scrypt, hmac, secrets, hashlib : bibliothèque standard ; rien de POSIX seul). `README.md`, `CLAUDE.md`, `frontend/` : non touchés.

## 2. Lancer et tester (PowerShell, depuis la racine du dépôt, environnement Python activé)

```powershell
cd backend
flowmon create-user --email admin@exemple.be --name "Victor" --role admin   # mot de passe demandé sans écho (2 fois) ; crée un compte ACTIF
flowmon serve                       # authentification ACTIVE (défaut)
flowmon serve --no-auth             # développement : tout ouvert, avertissement très visible (équivaut à $env:FLOWMON_AUTH = "off")
flowmon list-users
flowmon reset-password --email admin@exemple.be       # affiche un mot de passe temporaire UNE fois
pytest                              # 111 sans base ; 185 avec TEST_DATABASE_URL
```

Variables : `FLOWMON_AUTH=on|off` (défaut on ; toute autre valeur = refus de démarrer), `FLOWMON_SESSION_HOURS` (168), `FLOWMON_COOKIE_SECURE=1` (défaut 0),
`FLOWMON_CORS_ORIGINS` (existante ; le joker `*` est maintenant ignoré car incompatible avec les cookies).

**Tant que le flux E n'a pas fait l'écran de connexion, l'application web actuelle reçoit des 401 : la lancer avec `flowmon serve --no-auth`.**
Les migrations (dont 002) sont appliquées par `load-config`, `serve` ET par les trois commandes de comptes : vérifié sur une base créée avec l'ancien `schema.sql`
(les trois créent bien `role`, `app_user`, `app_session` et les 4 rôles).

Comptes de la base de dev `flowmon_b_dev` : aucun (table vide, j'ai nettoyé mes essais). Le premier admin se crée avec la CLI ci-dessus.

## 3. Contrat d'API tel qu'implémenté (préfixe `/api/v1`)

Respecté à la lettre : routes, codes, statuts, noms de champs, cookie `flowmon_session` (32 octets `token_urlsafe`, `HttpOnly; SameSite=Lax; Path=/; Max-Age=durée`, `Secure` si
`FLOWMON_COOKIE_SECURE=1`, seul le SHA-256 est en base), 415 sans `Content-Type: application/json`, limiteur 5 échecs → 60 s (429 + `Retry-After`), garde-fou `last_admin`.

Précisions et extensions (rien ne contredit le contrat ; **à lire par le flux E**) :

1. **Forme de `{user}`** : j'ai lu `{user}` comme un objet enveloppé `{"user": {...}}` pour `POST /auth/login`, `PATCH /auth/me`, `POST /admin/users/{id}/approve` et `PATCH /admin/users/{id}`
   (comme `{temporary_password}`, `{users}`, `{roles}`), alors que `GET /auth/me` renvoie l'objet **à plat**. Le `user` de login et de PATCH /auth/me a exactement la forme de `/auth/me` (avec `permissions`) ;
   celui des routes `/admin` a la forme d'`/admin/users` (sans `permissions`). Si E attendait autre chose : un seul endroit à changer (`me_payload`/`login` dans `routes_auth.py`).
2. **Même les requêtes SANS corps doivent envoyer `Content-Type: application/json`** : `POST /auth/logout`, `/admin/users/{id}/approve|reject|reset-password`. Un `fetch(url, {method: "POST"})` nu reçoit 415. Le client API de E doit toujours mettre l'en-tête.
3. **Les erreurs HTTP 401 n'ont pas toutes le même sens** : `not_authenticated` = pas de session (rediriger vers la connexion) ; `invalid_credentials` = mauvais mot de passe (y compris le « mot de passe actuel » de `change-password`, avec le message
   « Current password is incorrect ») : ne PAS déconnecter l'utilisateur. Se baser sur `code`, pas sur le statut.
4. **`must_change_password` bloque aussi `/admin/*`** (pas seulement les routes de données). Restent utilisables : `GET/PATCH /auth/me`, `POST /auth/change-password`, `POST /auth/logout`.
5. Codes AJOUTÉS (le contrat n'en avait pas pour ces cas) : `invalid_email` (422), `invalid_display_name` (422), `invalid_state` (409 : approuver un compte désactivé, rejeter un compte déjà validé), `unsupported_media_type` (415),
   `validation_error` (422 : corps mal formé, champ manquant, langue/statut hors liste). Toutes les erreurs de ce module ont donc `{"detail": "...", "code": "..."}`. Pour `validation_error`, `detail` reste la **liste** FastAPI habituelle
   (`type`, `loc`, `msg`) ; je retire le champ `input` qui recopiait le corps de la requête (mots de passe compris). Ce changement s'applique à toutes les routes (additif : `code` en plus, `input`/`ctx` en moins).
6. `weak_password` couvre aussi : plus de 256 caractères, et « nouveau mot de passe identique à l'actuel » (sinon le mot de passe temporaire pourrait être « changé » pour lui-même).
7. `POST /admin/users/{id}/approve` est **idempotent** sur un compte déjà actif (200, rien ne change : deux admins qui valident ensemble). `PATCH /admin/users/{id}` avec `status:"active"` sur un compte en attente l'active aussi (et fixe `approved_at/by`) ; `status:"pending"` est refusé (422).
   `PATCH` ignore les clés absentes ou `null`. `reject` ne supprime qu'un compte en attente.
8. `GET /admin/users` : trié du plus ancien au plus récent (file d'attente de validation). Dates en UTC (`+00:00`).
9. `GET /health` → `{"status":"ok","database":true,"auth":"on"|"off"}` ; 503 `{"status":"error","database":false,"auth":...}` si la base ne répond pas (3 s). L'ancien champ `last_measurement` est supprimé (route ouverte : on n'y expose pas de données).
   `POST /auth/logout` est volontairement ouvert : sans session il répond quand même 204 et efface le cookie.
10. `FLOWMON_AUTH=off` : plus AUCUNE exigence sur les données et l'édition de la configuration, mais la **gestion des comptes reste fermée** : `/admin/*` répond 403 `auth_disabled` (il n'y a pas de comptes à gérer ; on les crée en CLI). `/auth/me` répond toujours 401 `not_authenticated`, `/health` dit `"auth":"off"`. Login/register fonctionnent mais ne servent à rien.
11. CORS : `allow_credentials=True` et méthodes GET/POST/PATCH/DELETE pour les origines listées seulement (inutile avec le proxy Vite, qui rend tout same-origin ; nécessaire si `VITE_API_URL` pointe ailleurs, avec `credentials: 'include'`).
12. Langue : `language` vaut `null` tant que la personne n'a rien choisi (`PATCH /auth/me {"language":null}` l'efface) ; `register` accepte `language` optionnel. La base prime : c'est à E de la lire dans la réponse de login/`me`.
13. Inscriptions limitées (ajout) : `POST /auth/register` compte chaque demande par IP (5 par heure, fenêtre glissante, y compris les refus 409/422 : pas de sondage d'e-mails) -> 429 `too_many_registrations` + `Retry-After` ; et au plus 50 comptes `pending` -> 503 `registrations_full`. Réglable via `create_app(registration_limiter=..., max_pending=...)` ; état en mémoire (même limite que le limiteur de connexion).

Permissions : `data.read` (4 rôles), `finance.read` (admin, manager, viewer : euros, tarifs, prix, écran Coûts ; l'ouvrier reçoit 403 sur `/costs/*`, `/tariffs*`, `/prices*` et des réponses SANS champs d'euros ailleurs), `finance.edit` (admin, manager : prix des pleins de citerne, voir NOTES_F.md), `config.edit` (admin, manager ; lecture de `GET /config?full=true`) et `users.manage` (admin). Pour un droit futur : l'ajouter à `PERMISSIONS`, l'attribuer dans `ROLE_PERMISSIONS` (`flowmon/auth/permissions.py`), puis
`@router.get(..., dependencies=[Depends(require_permission("le.droit"))])` ou `user=Depends(require_permission("le.droit"))` (donne l'utilisateur). Une faute de frappe dans le nom fait échouer le démarrage.

**Nouvelle route de données = l'ajouter à la boucle de `app.py`** (ou lui mettre `require_permission`). Le test `test_every_route_is_closed_without_a_session` parcourt tout l'OpenAPI et échoue si une route (hors `/health`, `register`, `login`, `logout`) répond autre chose que 401 sans cookie.

## 4. Séquence curl vérifiée (API sur `$API_PORT`, base de dev, `bash` ; script : `/tmp/flux-B/curl_demo.sh`)

```bash
B=http://127.0.0.1:$API_PORT/api/v1; J='Content-Type: application/json'
python3 -m flowmon create-user --email admin@flowmon.test --name Admin --role admin --password 'admin-passe-1'   # -> Compte créé et actif
curl -X POST $B/auth/register -H "$J" -d '{"email":"Ouvrier@Flowmon.test","password":"ouvrier-passe-1","display_name":"Olivier Ouvrier","language":"fr"}'   # 201 {"status":"pending"}
curl -X POST $B/auth/login -H "$J" -d '{"email":"ouvrier@flowmon.test","password":"mauvais"}'            # 401 invalid_credentials
curl -X POST $B/auth/login -H "$J" -d '{"email":"ouvrier@flowmon.test","password":"ouvrier-passe-1"}'   # 403 account_pending
curl $B/zones                                                                                           # 401 not_authenticated
curl -c admin.jar -X POST $B/auth/login -H "$J" -d '{"email":"admin@flowmon.test","password":"admin-passe-1"}'   # 200 {"user":{...,"permissions":["data.read","users.manage"]}} + Set-Cookie: flowmon_session=...; HttpOnly; Max-Age=604800; Path=/; SameSite=Lax
curl -b admin.jar "$B/admin/users?status=pending"                                                       # 200 {"users":[{id:2,...,"status":"pending"}]}
curl -b admin.jar -X POST $B/admin/users/2/approve -H "$J"                                              # 200 {"user":{...,"status":"active","approved_at":...}}
curl -c user.jar -X POST $B/auth/login -H "$J" -d '{"email":"ouvrier@flowmon.test","password":"ouvrier-passe-1"}'   # 200
curl -b user.jar $B/auth/me                                                                             # 200 {id,email,display_name,role:"viewer",status:"active",language:"fr",must_change_password:false,permissions:["data.read"]}
curl -b user.jar $B/zones                                                                               # 200
curl -b user.jar $B/admin/users                                                                         # 403 forbidden
curl -b user.jar -X PATCH $B/auth/me -H "$J" -d '{"language":"it"}'                                      # 200 {"user":{...,"language":"it"}}
curl -b user.jar -X POST $B/auth/change-password -H "$J" -d '{"current_password":"ouvrier-passe-1","new_password":"ouvrier-passe-2"}'   # 204
curl -b admin.jar -X POST $B/admin/users/2/reset-password -H "$J"                                       # 200 {"temporary_password":"baej-MaJG-MNJ2"} ; ses sessions sont coupées
curl -b user.jar $B/auth/me                                                                             # 401 not_authenticated
curl -b admin.jar -X PATCH $B/admin/users/1 -H "$J" -d '{"role":"viewer"}'                              # 409 last_admin
curl -b admin.jar -X PATCH $B/admin/users/2 -H "$J" -d '{"role":"manager","status":"disabled"}'         # 200
curl -X POST $B/auth/logout                                                                             # 415 unsupported_media_type
curl -b admin.jar -X POST $B/auth/logout -H "$J"                                                        # 204 + Set-Cookie: flowmon_session=""; Max-Age=0
# 6 mauvais mots de passe de suite : 401 x5 puis 429 too_many_attempts + en-tête Retry-After (57 observé)
```

Vu aussi : connexion avec le mot de passe temporaire → `must_change_password:true`, `/zones` et `/admin/users` en 403 `must_change_password`, `/auth/me` et `PATCH /auth/me` en 200, `change-password` → 204 puis `/zones` en 200 ;
cookies à travers le proxy Vite (`$VITE_PORT` → `/api/v1/auth/login`, `/auth/me`, `/graph` : 200 avec cookie, 401 sans) ; 40 connexions simultanées : 40 × 200 en 1,4 s ; `serve --no-auth` : bannière, `/health` `auth:"off"`, données ouvertes, `/auth/me` 401.
Version PowerShell (`Invoke-RestMethod ... -ContentType application/json -SessionVariable s` puis `-WebSession $s`) : **non testée ici** (pas de PowerShell dans le bac à sable) ; les commandes `flowmon ...` sont indépendantes du shell.

## 5. Décisions prises (options simples et sûres)

- **Session de durée ABSOLUE** (168 h à partir de la connexion, pas de prolongation). `last_seen_at` est mis à jour au plus une fois par minute (information seulement). Un écran mural devra se reconnecter chaque semaine ; une session glissante serait un changement de `find_session` seul.
- Permissions et rôle relus **en base à chaque requête** : un changement de rôle ou une désactivation agit immédiatement, sans attendre l'expiration d'une session.
- Limiteur : clé (IP, e-mail normalisé) ; les échecs de 15 min glissantes comptent ; le 5e échec répond encore 401, le 6e 429 ; un succès remet à zéro. Il protège aussi `change-password` (mauvais mot de passe actuel). Mémoire bornée (10 000 entrées).
- Vérification d'un hachage **même si l'e-mail est inconnu** (hachage factice) : le temps de réponse ne révèle pas quels comptes existent. Le mot de passe est vérifié avant de révéler `account_pending`/`account_disabled`.
- Nouvelle connexion = nouveau jeton, et l'éventuelle session du cookie présenté est supprimée (pas de fixation de session).
- Garde-fou `last_admin` sous verrou (`SELECT ... FOR UPDATE` sur les admins actifs) : testé avec deux admins qui se rétrogradent simultanément ; sans le verrou le test échoue à chaque fois (vérifié en le retirant), avec lui il en reste toujours un.
- `create-user` crée un compte `active` avec `approved_at` mais `approved_by` NULL ; `--role` défaut `viewer` ; `--name` défaut = partie de l'e-mail avant `@`.
- Mot de passe temporaire : 12 caractères tirés de `secrets` (alphabet sans 0/O/1/l/I), affichés par groupes de 4 (`baej-MaJG-MNJ2`, 14 caractères, ~69 bits).
- Dans `test_api.py`, seule la fixture change (migration appliquée, admin créé, connexion) : les 26 tests sont intacts et passent avec l'authentification ACTIVE (réglage explicite, indépendant de `FLOWMON_AUTH` du shell).

## 6. Limites connues / points ouverts

- **Inscription non limitée** : n'importe qui peut remplir la table avec des comptes `pending` (chaque appel coûte un hachage scrypt). Pas de vérification d'e-mail (décision du client) : l'admin doit vérifier l'identité hors ligne. À limiter plus tard (par IP) si l'API est exposée.
- Le limiteur est **en mémoire** (perdu au redémarrage, propre à chaque processus) et se base sur l'IP de la connexion : derrière un proxy inverse, toutes les requêtes ont l'IP du proxy, le blocage joue alors par e-mail seulement (un tiers peut bloquer 60 s la connexion d'un e-mail connu). Pas de lecture de `X-Forwarded-For` (falsifiable).
- Pas de « mot de passe oublié » en libre-service (décision : seul l'admin réinitialise). Pas de changement d'e-mail, pas de suppression de compte validé (on le désactive), pas de liste des sessions ouvertes.
- Politique de mot de passe minimale (8 caractères) : pas de liste de mots de passe courants.
- `GET /config?full=true` (YAML complet) est réservé à `config.edit` (admin, manager) : 403 `forbidden` sinon. `GET /config` sans `full` reste ouvert à tous.
- Avec TimescaleDB (prod) rien de spécifique : les nouvelles tables sont ordinaires, hors hypertable. Non exécuté sur un vrai TimescaleDB (comme avant).
- Si l'API est servie derrière un proxy/CDN : ne pas mettre `/api` en cache (réponses protégées par cookie) ; activer `FLOWMON_COOKIE_SECURE=1` dès qu'il y a HTTPS.
- Les autres flux touchent probablement `app.py` (`lifespan`, boucle des routeurs) et `cmd_serve` : conflits à résoudre à la main, mes modifications y sont localisées (paramètre `auth=`, `data_read` dans la boucle, bloc d'avertissement dans `cmd_serve`). Toute nouvelle route POST/PATCH/DELETE ajoutée par un autre flux sous `/api/` exigera `Content-Type: application/json` (garde ASGI).

## 7. Hors périmètre, constaté

- **La base de test `flowmon_b_test` était VIDE (aucune table)** : les tests d'API (TRUNCATE) auraient échoué. Je l'ai initialisée avec `db/schema.sql` sans le bloc TimescaleDB (remplacé par une vue ordinaire `measurement_daily`, comme dans la base de dev) avec `/tmp/flux-B/mk_schema.py`. Les autres flux ont peut-être le même souci.
- `routes_admin.py` (config, capteurs, qualité des données) porte un nom trompeur à côté des vraies routes d'administration : à renommer un jour (`routes_config.py`).
- Le client TypeScript (`frontend/src/api/client.ts`) ne fait que des GET sans `credentials` ni `Content-Type` : à étendre par le flux E (POST/PATCH JSON, gestion de `code`).
- Le texte « Hors périmètre ... sécurité/authentification » de CLAUDE.md et le compteur de tests des README/CLAUDE sont périmés (voir §8).

## 8. Texte exact à ajouter

### README.md

Dans le tableau « État actuel » (nouvelle ligne) :

```
| Comptes et authentification (inscription validée par un admin, rôles, sessions par cookie, CLI) | fait (backend ; écrans à faire) |
```

Dans « Démarrage », après `flowmon load-config` (et remplacer « 53 tests ... 77 avec la base de test » par « 111 tests sans base ; 185 avec la base de test ») :

```
flowmon create-user --email vous@exemple.be --role admin   # premier administrateur (mot de passe demandé sans écho)
```

Nouvelle section après « L'API » :

```markdown
## Comptes et authentification

L'API exige une session (cookie `flowmon_session`) pour toutes les routes de données. Restent ouvertes : `GET /api/v1/health`, `POST /api/v1/auth/register`, `POST /api/v1/auth/login` (+ `logout`), `/docs`, `/openapi.json`.

- **Inscription libre, compte « en attente »** : un administrateur le valide (ou le refuse) dans l'administration ; pas de vérification d'e-mail.
- **Rôles** : `admin`, `manager`, `ouvrier`, `viewer`. Pour l'instant seul `admin` a un effet (gestion des comptes) ; les autres lisent les données.
- **Mot de passe temporaire** : un admin (ou `flowmon reset-password --email ...`) en génère un, affiché une seule fois ; la personne doit le changer à sa connexion suivante.
- **Premier administrateur** : `flowmon create-user --email vous@exemple.be --role admin`. Autres commandes : `flowmon list-users`, `flowmon reset-password --email ...`.
- **Développement sans connexion** : `flowmon serve --no-auth` (ou `$env:FLOWMON_AUTH = "off"`). Les données sont alors ouvertes, mais pas la gestion des comptes (403 `auth_disabled`) ; un avertissement s'affiche au démarrage. Ne jamais l'utiliser sur un serveur accessible par d'autres.
- Réglages : `FLOWMON_AUTH` (on/off), `FLOWMON_SESSION_HOURS` (168), `FLOWMON_COOKIE_SECURE=1` (cookie réservé à HTTPS : à activer dès qu'il y a HTTPS), `FLOWMON_CORS_ORIGINS`.
- Les requêtes qui modifient (POST/PATCH/DELETE) doivent porter `Content-Type: application/json`, même sans corps (sinon 415). Contrat détaillé : `NOTES_B.md`.
```

Dans le tableau « Commandes » :

```
| `flowmon serve [--port N] [--no-auth]` | démarre l'API (authentification active par défaut) |
| `flowmon create-user --email E [--name N] [--role R] [--password P]` | crée un compte actif (premier admin) ; mot de passe demandé sans écho si omis |
| `flowmon reset-password --email E` | mot de passe temporaire (à changer à la prochaine connexion) |
| `flowmon list-users` | liste les comptes |
```

### CLAUDE.md

Dans « Décisions prises » :

```
- **Comptes et authentification** (backend fait, écrans à faire) : tables `role`, `app_user`, `app_session` (migration `002_auth.sql` + `schema.sql` section 5). Inscription libre, compte `pending` jusqu'à validation par un admin, pas de vérification
  d'e-mail. Rôles `admin|manager|ouvrier|viewer` ; permissions déclarées dans le CODE (`flowmon/auth/permissions.py` : `PERMISSIONS`, `ROLE_PERMISSIONS`), seules `data.read` (tous) et `users.manage` (admin) existent ;
  pour un droit futur : `Depends(require_permission("..."))`. Session = cookie `flowmon_session` (HttpOnly, SameSite=Lax), seul le SHA-256 du jeton est en base, durée absolue `FLOWMON_SESSION_HOURS` (168). Mots de passe : `hashlib.scrypt`
  (bibliothèque standard, aucune dépendance), 8 caractères minimum. CSRF : `Content-Type: application/json` obligatoire sur POST/PATCH/DELETE (415) + SameSite. Connexions limitées (5 échecs par (IP, e-mail) → 60 s, en mémoire).
  `FLOWMON_AUTH=off` / `serve --no-auth` : développement seulement, les données sont ouvertes mais pas la gestion des comptes (403 `auth_disabled`). Une nouvelle route de données se range dans la boucle de `api/app.py` (permission `data.read`) ; un test vérifie qu'aucune route n'est ouverte par oubli.
  Le garde-fou « il reste toujours un admin actif » (`last_admin`) est sous verrou SQL. `measurement.origin` n'est pas touché.
```

Dans « Le projet » : remplacer « sécurité/authentification » par « droits fins par rôle » dans la liste des exclusions du périmètre, et dans « Prochaines étapes » point 3 retirer « authentification ».

Dans « État actuel » : « 57 tests pytest sans base + 26 tests d'API » → « 111 tests pytest sans base + 74 tests d'API/comptes sur une base `*_test` ».
Dans « Commandes » (bloc PowerShell) ajouter : `flowmon create-user --email vous@exemple.be --role admin` et `flowmon serve --no-auth  # développement sans connexion`.

## 9. Pour le flux E (liste de contrôle)

1. Au chargement : `GET /health` → `auth` (`off` = pas d'écran de connexion). Sinon `GET /auth/me` : 200 = connecté (utiliser `language`, `permissions`, `must_change_password`), 401 `not_authenticated` = écran de connexion.
2. `must_change_password:true` → écran de changement de mot de passe obligatoire avant tout le reste (les routes de données répondent 403 `must_change_password`).
3. Toujours `Content-Type: application/json` (même `logout`, `approve`...). Les 401 `invalid_credentials` ne sont pas des sessions perdues. 429 : lire `Retry-After` (secondes).
4. Page admin : `GET /admin/users?status=pending`, `approve`/`reject`, `PATCH` rôle/statut, `reset-password` (afficher `temporary_password` UNE fois, il n'est plus récupérable), `GET /admin/roles` pour la liste déroulante. Gérer `last_admin` (409).
5. Messages : `detail` est en anglais ; l'interface doit traduire à partir de `code`. `permissions` dans `/auth/me` est la source pour afficher/masquer l'entrée « Administration » (`users.manage`).
