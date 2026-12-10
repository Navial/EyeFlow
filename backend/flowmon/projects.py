"""Projets : plusieurs usines dans une même base.

Un projet = une usine = UN SCHÉMA PostgreSQL (`p_<code>`) qui contient toutes les tables de configuration et de mesures
(site, resource, zone, entity, flow, measurement, tarifs...), + UN FICHIER YAML dans le dossier des projets (c'est la référence,
comme `config/usine_demo.yaml` pour le projet par défaut).
  * Le projet PAR DÉFAUT est le schéma `public` (les tables d'avant les projets) : rien ne change pour une installation existante.
  * Les comptes (app_user, app_session, role) et la table `project` sont COMMUNS : ils restent dans `public`, tous les comptes
    voient tous les projets. Le bloc `[[GLOBAL:BEGIN]]...[[GLOBAL:END]]` de db/schema.sql les délimite ; il n'est pas rejoué
    dans un schéma de projet, ni les migrations de GLOBAL_MIGRATIONS.
  * À chaque requête l'API choisit le projet (paramètre `project`) : `search_path` = schéma du projet puis `public` (voir api/util.py).
  * Un nouveau projet est VIDE : rien n'est repris d'une autre usine, sauf ce que l'utilisateur demande à l'import
    (ressources et groupes, équipements et zones ; jamais les flux).
"""
from __future__ import annotations

import os
import re
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from psycopg.rows import dict_row

# Scripts de db/migrations qui concernent les tables communes : exécutés une seule fois, dans `public`.
GLOBAL_MIGRATIONS = frozenset({"002_auth.sql", "006_projects.sql", "008_wiki_extensions.sql", "010_wiki_images.sql", "019_audit_log.sql", "020_account_admin.sql", "025_ingest_token.sql", "026_alert_recipient.sql"})
CODE_RE = re.compile(r"^[a-z][a-z0-9_]{0,29}$")
DEFAULT_TIMEZONE = "Europe/Brussels"
ROOT = Path(__file__).resolve().parents[2]
_TIMESCALE_BLOCK = re.compile(r"-- \[\[TIMESCALE:BEGIN\]\].*?-- \[\[TIMESCALE:END\]\]", re.S)
_DOLLAR_TAG = re.compile(r"\$(?:[A-Za-z_][A-Za-z_0-9]*)?\$")
_GLOBAL_BLOCK = re.compile(r"-- \[\[GLOBAL:BEGIN\]\].*?-- \[\[GLOBAL:END\]\]", re.S)

# Sans TimescaleDB (base de développement ou de test), `measurement_daily` est une vue ordinaire de même forme que l'agrégat continu.
_PLAIN_DAILY = """
CREATE VIEW measurement_daily AS
SELECT (date_trunc('day', ts AT TIME ZONE 'Europe/Brussels') AT TIME ZONE 'Europe/Brussels') AS day_start,
       flow_id, SUM(quantity) AS total_quantity, MIN(quantity) AS min_quantity, MAX(quantity) AS max_quantity, COUNT(*) AS samples
FROM measurement GROUP BY 1, flow_id;
"""


class ProjectError(Exception):
    """Création ou lecture d'un projet impossible ; `status` = code HTTP, `code` = code d'erreur du contrat de l'API."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code = status, code


# ----------------------------------------------------------------------------- codes
def schema_of(code: str) -> str:
    return f"p_{code}"


def slugify(name: str) -> str:
    """Code d'un projet d'après son nom : minuscules, sans accents, chiffres et `_` ; commence par une lettre (<= 30 caractères)."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    if not text or not text[0].isalpha():
        text = "projet_" + text if text else "projet"
    return text[:30].rstrip("_")


def unique_code(conn, base: str) -> str:
    taken = {r["code"] for r in _rows(conn, "SELECT code FROM public.project")}
    if base not in taken:
        return base
    for n in range(2, 1000):
        suffix = f"_{n}"
        candidate = base[: 30 - len(suffix)] + suffix
        if candidate not in taken:
            return candidate
    raise ProjectError(409, "edit_conflict", "Could not find a free project code")


# ----------------------------------------------------------------------------- unicité du nom (NOTES_N.md §6)
def normalize_name(name: str) -> str:
    """Forme de comparaison d'un nom d'usine : sans accents, en minuscules (casefold), espaces réduits et retirés aux extrémités."""
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.casefold().split())


def name_taken(conn, name: str, *, exclude_code: str | None = None, exclude_default: bool = False) -> bool:
    """Un autre projet (le projet par défaut compris) porte-t-il déjà ce nom, à la casse, aux accents et aux espaces en trop près ?
    `exclude_code` / `exclude_default` : le projet qu'on renomme (renommer avec son propre nom n'est pas un conflit)."""
    wanted = normalize_name(name)
    for row in _rows(conn, "SELECT code, name, is_default FROM public.project"):
        if (exclude_code is not None and row["code"] == exclude_code) or (exclude_default and row["is_default"]):
            continue
        if normalize_name(row["name"]) == wanted:
            return True
    return False


# ----------------------------------------------------------------------------- lecture (indépendante du row_factory de la connexion)
def _rows(conn, sql, params=()):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def _row(conn, sql, params=()):
    rows = _rows(conn, sql, params)
    return rows[0] if rows else None


def register_default(conn, code: str, name: str, config_file: str | None) -> None:
    """Le projet par défaut (schéma `public`) = l'usine du fichier chargé par `flowmon load-config` ; une seule ligne is_default."""
    done = conn.execute("UPDATE public.project SET code = %s, name = %s, config_file = COALESCE(%s, config_file) WHERE is_default",
                        (code, name, config_file)).rowcount
    if not done:
        conn.execute("INSERT INTO public.project (code, name, schema_name, config_file, is_default) VALUES (%s, %s, 'public', %s, TRUE) "
                     "ON CONFLICT (code) DO NOTHING", (code, name, config_file))


def ensure_default_project(conn) -> None:
    """Enregistre l'usine de `public.site` comme projet par défaut si aucune ligne ne le fait encore (base d'avant les projets)."""
    if _row(conn, "SELECT 1 AS x FROM public.project WHERE is_default"):
        return
    site = _row(conn, "SELECT code, name FROM public.site LIMIT 1")
    if site:
        register_default(conn, site["code"], site["name"], None)


def list_projects(conn) -> list[dict]:
    ensure_default_project(conn)
    return _rows(conn, "SELECT code, name, schema_name, config_file, is_default, created_at FROM public.project "
                       "ORDER BY is_default DESC, created_at, code")


def get_project(conn, code: str) -> dict | None:
    row = _row(conn, "SELECT code, name, schema_name, config_file, is_default FROM public.project WHERE code = %s", (code,))
    if row is None:
        ensure_default_project(conn)
        row = _row(conn, "SELECT code, name, schema_name, config_file, is_default FROM public.project WHERE code = %s", (code,))
    return row


# ----------------------------------------------------------------------------- schéma d'un projet
@contextmanager
def use_schema(conn, schema: str):
    """`search_path` = schéma du projet puis `public` (comptes), rétabli à la sortie. Pour le projet par défaut : rien à faire."""
    if schema == "public":
        yield
        return
    conn.execute("SELECT set_config('search_path', %s, false)", (f'"{schema}", public',))
    try:
        yield
    finally:
        conn.execute("RESET search_path")


def split_sql(script: str) -> list[str]:
    """Découpe un script SQL en instructions (`;` hors commentaires `--`, chaînes '...' et blocs entre dollars `$$...$$` / `$tag$...$tag$`)."""
    statements, current, i, n = [], [], 0, len(script)
    while i < n:
        ch = script[i]
        if script.startswith("--", i):
            j = script.find("\n", i)
            i = n if j < 0 else j
        elif ch == "$" and (tag := _DOLLAR_TAG.match(script, i)):
            end = script.find(tag.group(0), tag.end())
            j = n if end < 0 else end + len(tag.group(0))
            current.append(script[i:j])
            i = j
        elif ch == "'":
            j = i + 1
            while j < n and not (script[j] == "'" and script[j + 1: j + 2] != "'"):
                j += 2 if script[j] == "'" else 1
            current.append(script[i: j + 1])
            i = j + 1
        elif ch == ";":
            text = "".join(current).strip()
            if text:
                statements.append(text)
            current, i = [], i + 1
        else:
            current.append(ch)
            i += 1
    text = "".join(current).strip()
    if text:
        statements.append(text)
    return statements


def has_timescale(conn) -> bool:
    return _row(conn, "SELECT 1 AS x FROM pg_extension WHERE extname = 'timescaledb'") is not None


def schema_statements(timezone: str, timescale: bool) -> list[str]:
    """Instructions qui créent les tables d'UN projet : db/schema.sql sans les tables communes (comptes, projets)."""
    path = ROOT / "db" / "schema.sql"
    if not path.is_file():
        raise ProjectError(500, "project_schema_missing", "db/schema.sql not found: cannot create a project")
    sql = _GLOBAL_BLOCK.sub("", path.read_text(encoding="utf-8"))
    sql = sql.replace("CREATE EXTENSION IF NOT EXISTS timescaledb;", "") if timescale else _TIMESCALE_BLOCK.sub(_PLAIN_DAILY, sql)
    return [s.replace("Europe/Brussels", timezone) for s in split_sql(sql)]


def project_migrations() -> list[str]:
    folder = ROOT / "db" / "migrations"
    return sorted(p.name for p in folder.glob("*.sql") if p.name not in GLOBAL_MIGRATIONS) if folder.is_dir() else []


def create_schema(conn, code: str, timezone: str) -> str:
    """Crée le schéma `p_<code>` et ses tables. Instruction par instruction et hors transaction : avec TimescaleDB, la création de
    l'agrégat continu refuse de s'exécuter dans un bloc de transaction. En cas d'échec le schéma est supprimé (rien ne reste)."""
    schema = schema_of(code)
    timescale = has_timescale(conn)
    conn.execute(f'CREATE SCHEMA "{schema}"')
    try:
        with use_schema(conn, schema):
            for statement in schema_statements(timezone, timescale):
                conn.execute(statement)
            for name in project_migrations():             # schema.sql est à jour : ces scripts n'ont rien à refaire, on les marque faits
                conn.execute("INSERT INTO schema_migration (name) VALUES (%s) ON CONFLICT DO NOTHING", (name,))
    except BaseException:
        drop_schema(conn, schema)
        raise
    return schema


def drop_schema(conn, schema: str) -> None:
    conn.execute("RESET search_path")
    conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')


def migrate_projects(conn) -> dict[str, list[str]]:
    """Applique à chaque schéma de projet les migrations (hors GLOBAL_MIGRATIONS) qu'il n'a pas encore reçues."""
    from .loader import migrations_folder
    done: dict[str, list[str]] = {}
    folder = migrations_folder()
    if folder is None:
        return done
    for project in _rows(conn, "SELECT code, schema_name FROM public.project WHERE NOT is_default ORDER BY code"):
        schema = project["schema_name"]
        with use_schema(conn, schema):
            applied = {r["name"] for r in _rows(conn, "SELECT name FROM schema_migration")}
            for path in sorted(folder.glob("*.sql")):
                if path.name in GLOBAL_MIGRATIONS or path.name in applied:
                    continue
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_migration (name) VALUES (%s) ON CONFLICT DO NOTHING", (path.name,))
                done.setdefault(project["code"], []).append(path.name)
    return done


# ----------------------------------------------------------------------------- fichier YAML d'un projet
def projects_dir(config_path=None, explicit=None) -> Path | None:
    """Dossier des fichiers de projets : argument, sinon FLOWMON_PROJECTS_DIR, sinon `projects/` à côté du fichier d'usine, sinon None."""
    chosen = explicit or os.environ.get("FLOWMON_PROJECTS_DIR")
    if chosen:
        return Path(chosen).resolve()
    return Path(config_path).resolve().parent / "projects" if config_path else None


def _quote(text: str) -> str:
    import json
    return json.dumps(text, ensure_ascii=False)


def _section_texts(text: str) -> dict[str, str]:
    """Texte de chaque section de premier niveau du fichier source (de sa clé à la fin de sa valeur), commentaires internes conservés."""
    from .config_edit import _end
    try:
        root = yaml.compose(text)
    except yaml.YAMLError as exc:
        raise ProjectError(422, "edit_invalid", f"The source file is not readable: {exc}") from None
    if not isinstance(root, yaml.MappingNode):
        raise ProjectError(422, "edit_invalid", "The source file must contain a YAML dictionary")
    out = {}
    for key, value in root.value:
        out[key.value] = text[key.start_mark.index: _end(value)]
    return out


def render_project_yaml(code: str, name: str, timezone: str, currency: str, source_text: str | None = None, *,
                        copy_resources: bool = False, copy_machines: bool = False) -> str:
    """Fichier d'un nouveau projet : site seul, plus (à la demande) les ressources et groupes, les zones et équipements de la source.
    Les flux, tarifs, séries de prix et rendements ne sont JAMAIS repris."""
    sections = _section_texts(source_text) if source_text and (copy_resources or copy_machines) else {}
    parts = [
        f"# Usine « {name} » : fichier du projet `{code}`. Même format que config/usine_demo.yaml (voir ses commentaires).\n"
        "# Modifiable depuis l'interface (ressources, zones, équipements, flux) ou à la main puis `flowmon load-config`.\n",
        "version: 1\n",
        f"site:\n  code: {code}\n  name: {_quote(name)}\n  timezone: {timezone}\n  currency: {currency}\n  sampling_interval_minutes: 60\n",
    ]
    wanted = (("groups", "resources") if copy_resources else ()) + (("zones", "entities") if copy_machines else ())
    for key in ("groups", "resources", "zones", "entities"):
        if key in wanted and key in sections:
            parts.append(sections[key].rstrip() + "\n")
        elif key != "groups":
            parts.append(f"{key}: []\n")
    parts.append("flows: []\n")
    return "\n".join(parts)


def default_site(conn) -> dict:
    """Fuseau et devise proposés à un nouveau projet : ceux du projet par défaut."""
    row = _row(conn, "SELECT timezone, currency FROM public.site LIMIT 1")
    return row or {"timezone": DEFAULT_TIMEZONE, "currency": "EUR"}


def check_timezone(name: str) -> str:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):        # OSError : un dossier (« Europe ») n'est pas un fuseau
        raise ProjectError(422, "edit_invalid", f"Unknown time zone: {name}") from None
    return name


# ----------------------------------------------------------------------------- changement de fuseau horaire (NOTES_O.md §13.2)
_TZ_SQL_RE = re.compile(r"^[A-Za-z0-9_+\-/]+$")             # un nom IANA ne contient que ces caractères : garde-fou avant de l'écrire dans du SQL (DDL non paramétrable)


def _tz_literal(timezone: str) -> str:
    if not _TZ_SQL_RE.match(timezone):
        raise ProjectError(422, "edit_invalid", f"Unknown time zone: {timezone}")
    return timezone


def daily_aggregate_kind(conn) -> str | None:
    """`continuous` (agrégat continu TimescaleDB), `view` (vue ordinaire : bac à sable, tests) ou None, pour `measurement_daily` du projet courant."""
    if _row(conn, "SELECT 1 AS x FROM pg_extension WHERE extname = 'timescaledb'") is not None and _row(
            conn, "SELECT 1 AS x FROM timescaledb_information.continuous_aggregates WHERE view_name = 'measurement_daily' AND view_schema = current_schema()"):
        return "continuous"
    row = _row(conn, "SELECT c.relkind FROM pg_class c WHERE c.oid = to_regclass('measurement_daily')")
    return "view" if row and row["relkind"] == "v" else None


def daily_dependents(conn) -> list[dict]:
    """Vues qui lisent `measurement_daily` (directement ou de proche en proche), de la plus proche à la plus lointaine : {name, relkind, definition}.
    `pg_get_viewdef` rend la définition réellement déployée (plutôt qu'une copie de schema.sql qui pourrait avoir changé)."""
    return _rows(conn, """
        WITH RECURSIVE dep(oid, lvl) AS (
            SELECT r.ev_class, 1 FROM pg_depend d JOIN pg_rewrite r ON r.oid = d.objid
            WHERE d.refobjid = to_regclass('measurement_daily') AND r.ev_class <> d.refobjid
            UNION
            SELECT r.ev_class, dep.lvl + 1 FROM dep JOIN pg_depend d ON d.refobjid = dep.oid JOIN pg_rewrite r ON r.oid = d.objid
            WHERE r.ev_class <> dep.oid)
        SELECT quote_ident(n.nspname) || '.' || quote_ident(c.relname) AS name, c.relkind, pg_get_viewdef(c.oid, true) AS definition
        FROM (SELECT oid, max(lvl) AS lvl FROM dep GROUP BY oid) x JOIN pg_class c ON c.oid = x.oid JOIN pg_namespace n ON n.oid = c.relnamespace
        ORDER BY x.lvl, c.relname""")


def recreate_daily_aggregate(conn, timezone: str) -> dict:
    """Recrée `measurement_daily` avec le fuseau `timezone` (jours calendaires LOCAUX). À appeler DANS la transaction du changement de fuseau.

    * vue ordinaire (sans TimescaleDB) : `CREATE OR REPLACE VIEW` (mêmes colonnes et types : les vues qui la lisent ne bougent pas) ;
    * agrégat continu (TimescaleDB) : un agrégat continu ne se modifie pas. On relève les vues qui le lisent (`v_flow_period_stats`...), on les
      supprime, on supprime puis recrée l'agrégat (instructions de `db/schema.sql`, fuseau remplacé : une seule source de vérité) avec sa politique
      de rafraîchissement, et on recrée les vues. L'agrégat est `materialized_only = false` : il reste exact avant son rafraîchissement
      (`refresh_daily_aggregate`, hors transaction). NON VÉRIFIÉ ici : TimescaleDB est absent du bac à sable.
    Retourne {kind, dependents}."""
    timezone = _tz_literal(timezone)
    kind = daily_aggregate_kind(conn)
    if kind is None:
        return {"kind": None, "dependents": []}
    if kind == "view":
        conn.execute(_PLAIN_DAILY.replace("CREATE VIEW", "CREATE OR REPLACE VIEW").replace("Europe/Brussels", timezone))
        return {"kind": "view", "dependents": []}
    dependents = daily_dependents(conn)
    odd = [d["name"] for d in dependents if d["relkind"] != "v"]
    if odd:
        raise ProjectError(409, "edit_conflict", f"The daily aggregate is read by objects that are not plain views: {', '.join(odd)}")
    statements = [s for s in schema_statements(timezone, True) if "measurement_daily" in s
                  and (s.lstrip().startswith("CREATE MATERIALIZED VIEW") or "add_continuous_aggregate_policy" in s)]
    if len(statements) != 2:
        raise ProjectError(500, "project_schema_missing", "db/schema.sql: daily aggregate definition not found")
    for d in reversed(dependents):                                  # du plus lointain au plus proche
        conn.execute(f"DROP VIEW {d['name']}")
    conn.execute("DROP MATERIALIZED VIEW measurement_daily")
    for statement in statements:
        conn.execute(statement)
    for d in dependents:                                            # du plus proche au plus lointain
        conn.execute(f"CREATE VIEW {d['name']} AS {d['definition']}")
    return {"kind": "continuous", "dependents": [d["name"] for d in dependents]}


def refresh_daily_aggregate(conn) -> bool:
    """`CALL refresh_continuous_aggregate` sur tout l'historique, APRÈS la transaction (l'appel l'interdit dans un bloc de transaction). Sans agrégat continu
    (vue ordinaire) : rien à faire. Un échec est sans gravité (l'agrégat est exact sans rafraîchissement, sa politique horaire rattrape) : False."""
    import logging
    import psycopg
    if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
        return False
    try:
        if daily_aggregate_kind(conn) != "continuous":
            return False
        conn.execute("CALL refresh_continuous_aggregate('measurement_daily', NULL, NULL)")
        return True
    except psycopg.Error:
        logging.getLogger(__name__).exception("rafraîchissement de l'agrégat journalier impossible")
        return False


def rebase_local_midnights(conn, old: str, new: str) -> dict:
    """Une date de validité saisie dans l'application (tarif `origin = 'app'`, source `origin = 'app'`) est stockée comme le MINUIT LOCAL de ce jour. Après un
    changement de fuseau elle suit son jour : le même jour civil, à minuit dans le nouveau fuseau. Un instant qui n'était pas un minuit local (heure précise d'un
    tarif) ne bouge pas. Les tarifs et sources `origin = 'file'` sont recalculés par le chargement du fichier (loader), les autres origines (pleins, livraisons)
    sont des instants précis : jamais touchés. Retourne {tariffs, sources} = nombre de lignes modifiées."""
    old, new = _tz_literal(old), _tz_literal(new)
    out = {}
    for table, key in (("tariff", "tariffs"), ("flow_source", "sources")):
        shift = lambda col: (f"CASE WHEN {col} IS NOT NULL AND ({col} AT TIME ZONE %(old)s)::time = TIME '00:00' "
                             f"THEN ({col} AT TIME ZONE %(old)s) AT TIME ZONE %(new)s ELSE {col} END")
        cur = conn.execute(f"UPDATE {table} SET valid_from = {shift('valid_from')}, valid_to = {shift('valid_to')} "
                           f"WHERE origin = 'app' AND (valid_from IS DISTINCT FROM {shift('valid_from')} OR valid_to IS DISTINCT FROM {shift('valid_to')})",
                           {"old": old, "new": new})
        out[key] = cur.rowcount
    return out


def simulation_lock_held(conn) -> bool:
    """Un autre processus écrit-il des mesures simulées dans ce projet ? La simulation en continu (verrou consultatif de la base) n'écrit que dans le projet
    par défaut (schéma `public`) : pour un autre projet, jamais. Le verrou est pris puis relâché aussitôt s'il était libre."""
    if _row(conn, "SELECT current_schema() AS s")["s"] != "public":
        return False
    from .live import LOCK_KEY
    if _row(conn, "SELECT pg_try_advisory_lock(%s) AS got", (LOCK_KEY,))["got"]:
        _row(conn, "SELECT pg_advisory_unlock(%s) AS done", (LOCK_KEY,))
        return False
    return True


def timezone_audit_details(change: dict) -> dict:
    """`details` de l'entrée d'audit `config.timezone_change` d'après `summary["timezone_change"]` du chargement (liste blanche : jamais de contenu libre)."""
    recomputed = change.get("recomputed") or {}
    return {"changes": {"timezone": [change["from"], change["to"]]}, "aggregate": change["aggregate"]["kind"], "rebased": change["rebased"],
            "manual_rows": recomputed.get("manual", 0), "estimated_rows": recomputed.get("estimates", 0)}


def apply_timezone_change(conn, old: str, new: str, now) -> dict:
    """Tout ce qui dépend du fuseau, dans la transaction de l'appelant (`site.timezone` est déjà à jour, écrit par le chargement du fichier) :
    agrégat journalier recréé, dates de validité saisies dans l'application, puis répartition des relevés manuels (heures, jours de semaine et week-ends
    locaux), estimations et valeur de référence recalculées sur TOUTE la plage de données (`sources.refresh_all`). Retourne un résumé."""
    from . import sources
    if simulation_lock_held(conn):
        raise ProjectError(409, "simulation_running", "The continuous simulation is writing into this factory: stop it before changing the time zone")
    aggregate = recreate_daily_aggregate(conn, new)
    rebased = rebase_local_midnights(conn, old, new)
    window = _row(conn, "SELECT min(ts) AS first, max(ts) AS last FROM measurement")
    recomputed = None
    if window and window["first"] is not None:
        import datetime as dt
        recomputed = sources.refresh_all(conn, window["first"], window["last"] + dt.timedelta(hours=1), now=now)
    return {"aggregate": aggregate, "rebased": rebased, "recomputed": recomputed}


# ----------------------------------------------------------------------------- relecture des fichiers (flowmon load-config)
def sync_project_files(conn, folder: Path | None) -> list[tuple[str, str]]:
    """Recharge en base le fichier de chaque projet (hors projet par défaut) : un fichier modifié à la main est pris en compte,
    comme `load-config` le fait pour l'usine par défaut. Retourne (code, message) par projet ; une erreur n'arrête pas les autres."""
    from .config import ConfigError, read_config
    from .loader import LoaderError, apply_config
    results: list[tuple[str, str]] = []
    if folder is None:
        return results
    for project in _rows(conn, "SELECT code, schema_name, config_file FROM public.project WHERE NOT is_default ORDER BY code"):
        path = folder / (project["config_file"] or "")
        if not project["config_file"] or not path.is_file():
            results.append((project["code"], f"fichier introuvable ({path}) : projet laissé tel quel"))
            continue
        try:
            cfg = read_config(path)
            with conn.transaction():
                with use_schema(conn, project["schema_name"]):
                    summary = apply_config(conn, cfg)
            change = summary.get("timezone_change")
            if change:
                from . import audit
                audit.record(conn, None, "config.timezone_change", project=project["code"], source="cli", target=("site", project["code"], None),
                             details=timezone_audit_details(change))
            results.append((project["code"], "rechargé" + ("" if summary["config_changed"] else " (fichier identique)")
                            + (f" ; fuseau horaire {change['from']} -> {change['to']} appliqué" if change else "")))
        except (ConfigError, LoaderError) as exc:
            results.append((project["code"], f"NON rechargé : {exc}"))
    return results
