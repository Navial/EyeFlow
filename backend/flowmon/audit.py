"""Journal d'audit : qui a fait quoi, quand, sur quelle usine, avec l'ancienne et la nouvelle valeur (NOTES_N.md §7.2).

Une seule fonction d'écriture, `record`, appelée DANS la transaction du changement : une entrée existe si et seulement si le
changement est validé (une écriture refusée, 422 ou 403, ne laisse rien). La table `audit_log` (migration 019, communes à tous les
projets, en AJOUT SEUL : un déclencheur refuse UPDATE et DELETE) est lue par `GET /admin/audit` (`api/routes_audit.py`).

Règles :
* le catalogue des actions est `ACTIONS` (code -> catégorie) ; un code inconnu est une erreur de programmation (`ValueError`) ;
* `details` est construit CHAMP PAR CHAMP (liste blanche par action), jamais en copiant un corps de requête : aucun mot de passe,
  hachage, jeton, clé d'API ou identifiant SMTP. `record` refuse en plus toute clé de `details` qui y ressemble (garde-fou) ;
* `details.changes` = les champs MODIFIÉS seulement, `{"champ": [ancien, nouveau]}` (`diff`, `added`) ;
* sans authentification (`--no-auth`) l'auteur est None : on journalise quand même.
"""
from __future__ import annotations

import datetime as dt
import decimal
import json
from typing import Any, Iterable

from psycopg.types.json import Jsonb

# Code -> catégorie. La catégorie est aussi le préfixe du code. Le serveur n'envoie PAS de phrase : l'interface en construit une
# à partir de `action`, `target` et `details` (clés i18n `audit.action.<code>`).
ACTIONS: dict[str, str] = {code: code.split(".", 1)[0] for code in (
    # auth : connexions (la déconnexion n'est pas journalisée : bruit)
    "auth.login", "auth.login_failed", "auth.login_blocked", "auth.password_change",
    # account : gestion des comptes (projet NULL : les comptes sont communs à toutes les usines)
    "account.register", "account.approve", "account.reject", "account.create", "account.edit", "account.role_change",
    "account.disable", "account.enable", "account.reset_password", "account.delete", "account.session_revoke", "account.alert_settings",
    # config : configuration de l'usine (avec le code du projet)
    "config.resource_add", "config.resource_edit", "config.zone_add", "config.zone_edit", "config.entity_add", "config.entity_edit",
    "config.flow_add", "config.flow_edit", "config.resource_delete", "config.zone_delete", "config.entity_delete", "config.flow_delete", "config.order", "config.site_edit", "config.schedule_edit", "config.alert_rule_edit",
    "config.source_add", "config.source_edit", "config.source_delete", "config.source_reorder", "config.reading_add", "config.reading_delete",
    "config.source_day_set", "config.source_day_delete", "config.sensor_add", "config.sensor_edit", "config.sensor_delete",
    "config.price_version_add", "config.price_version_edit", "config.price_version_delete",
    "config.price_series_add", "config.price_series_edit", "config.price_series_delete", "config.price_values_edit",
    "config.delivery_add", "config.delivery_price", "config.delivery_delete", "config.gauge_add", "config.gauge_delete",
    "config.refill_price", "config.refill_dismiss", "config.project_create", "config.project_delete",
    "config.timezone_change",
    "config.ingest_token_create", "config.ingest_token_revoke",
    "config.alert_recipient_add", "config.alert_recipient_edit", "config.alert_recipient_remove",
    # data : corrections de valeurs horaires (avec le code du projet) ; purge des données simulées (ligne de commande : acteur NULL, source « cli »)
    "data.correct", "data.restore", "data.purge_simulated",
)}
CATEGORIES = ("auth", "account", "config", "data")
SOURCES = ("api", "cli")

# Une clé de `details` qui contient l'un de ces mots est refusée : jamais de secret dans le journal.
FORBIDDEN_KEY_WORDS = ("password", "passwd", "token", "hash", "secret", "api_key", "apikey", "smtp", "credential")
MAX_LABEL = 200
MAX_VALUE = 300                      # un texte plus long (description d'équipement...) est coupé dans `changes` : le journal n'est pas une copie du fichier


# ----------------------------------------------------------------------------- JSON
def _default(value: Any):
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (set, frozenset, tuple)):
        return list(value)
    return str(value)


def jsonable(value: Any) -> Any:
    """Valeur réduite à des types JSON (dates en ISO, décimaux en nombres) : pour comparer et pour afficher."""
    return json.loads(json.dumps(value, default=_default, ensure_ascii=False))


def _clip(value: Any) -> Any:
    return value[:MAX_VALUE] + "…" if isinstance(value, str) and len(value) > MAX_VALUE else value


def _check_keys(value: Any, path: str = "details") -> None:
    if isinstance(value, dict):
        for key, inner in value.items():
            low = str(key).lower()
            if any(word in low for word in FORBIDDEN_KEY_WORDS):
                raise ValueError(f"{path}.{key} : un secret ne va jamais dans le journal d'audit")
            _check_keys(inner, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for inner in value:
            _check_keys(inner, path)


# ----------------------------------------------------------------------------- construction de `details`
def diff(before: dict | None, after: dict | None, fields: Iterable[str]) -> dict:
    """`{"champ": [ancien, nouveau]}` pour les champs de la liste blanche qui ont changé (les autres sont ignorés)."""
    before, after = before or {}, after or {}
    out = {}
    for field in fields:
        old, new = before.get(field), after.get(field)
        if jsonable(old) != jsonable(new):
            out[field] = [_clip(jsonable(old)), _clip(jsonable(new))]
    return out


def added(values: dict | None, fields: Iterable[str]) -> dict:
    """Pour un ajout : `{"champ": [None, valeur]}` pour chaque champ de la liste blanche renseigné (même forme que `diff`)."""
    values = values or {}
    return {f: [None, _clip(jsonable(values[f]))] for f in fields if values.get(f) not in (None, "", [], {})}


def label_of(name: Any) -> str | None:
    """Libellé d'une cible : un texte, ou le premier nom d'un dictionnaire de langues (fr, en, it, puis le premier)."""
    if isinstance(name, dict):
        for lang in ("fr", "en", "it"):
            if name.get(lang):
                return str(name[lang])
        return str(next(iter(name.values()), "")) or None
    return None if name in (None, "") else str(name)


# ----------------------------------------------------------------------------- projet courant
def project_code(request, conn) -> str | None:
    """Code du projet de la requête : `request.state.project` (posé par `get_conn`), ou celui du projet par défaut (table `project`)."""
    project = getattr(getattr(request, "state", None), "project", None)
    if project:
        return project["code"]
    pick = lambda row: None if row is None else (row["code"] if isinstance(row, dict) else row[0])
    code = pick(conn.execute("SELECT code FROM public.project WHERE is_default").fetchone())
    if code is None:                                             # base d'avant les projets : on enregistre l'usine comme projet par défaut
        from . import projects
        projects.ensure_default_project(conn)
        code = pick(conn.execute("SELECT code FROM public.project WHERE is_default").fetchone())
    if code is None:                                             # toujours rien (base vide) : le code de l'usine, faute de mieux
        code = pick(conn.execute("SELECT code FROM public.site LIMIT 1").fetchone())
    return code


def _ip(request) -> str | None:
    client = getattr(request, "client", None)
    return client.host if client else None


# ----------------------------------------------------------------------------- écriture
def record(conn, actor: dict | None, action: str, *, project: str | None = None,
           target: tuple[str, str | None, str | None] | None = None, details: dict | None = None,
           request=None, source: str = "api") -> None:
    """Ajoute une entrée au journal, dans la transaction en cours de `conn`.

    actor   : dict de l'utilisateur (`require_permission`) ou None (CLI, API sans authentification) ; on copie son e-mail et son nom.
    action  : code du catalogue `ACTIONS` ; la catégorie en est déduite. Inconnu : `ValueError`.
    project : code de l'usine concernée ; None = action commune (comptes).
    target  : `(type, code, libellé)` de l'objet touché.
    details : `{"changes": {...}, ...}` : construit par liste blanche, jamais de secret (`ValueError` si une clé y ressemble).
    request : fournit l'adresse IP du visiteur (None : pas d'IP). source : `api` ou `cli`.
    """
    category = ACTIONS.get(action)
    if category is None:
        raise ValueError(f"action d'audit inconnue : {action!r} (voir ACTIONS dans flowmon/audit.py)")
    if source not in SOURCES:
        raise ValueError(f"source d'audit inconnue : {source!r}")
    payload = jsonable(details or {})
    _check_keys(payload)
    t_type, t_code, t_label = (tuple(target) + (None, None))[:3] if target else (None, None, None)
    conn.execute(
        """INSERT INTO public.audit_log (actor_id, actor_email, actor_name, source, category, action, project_code,
                                         target_type, target_code, target_label, details, ip)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (actor.get("id") if actor else None, actor.get("email") if actor else None, actor.get("display_name") if actor else None,
         source, category, action, project, t_type, None if t_code is None else str(t_code),
         None if t_label is None else str(t_label)[:MAX_LABEL], Jsonb(payload), None if source == "cli" else _ip(request)))
