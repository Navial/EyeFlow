"""Notifications par e-mail des alertes (NOTES_M.md §5.5).

* Configuration SMTP UNIQUEMENT par variables d'environnement (jamais dans le dépôt, les exemples ni les compose : seul `.env`, ignoré par git) :
  `FLOWMON_SMTP_HOST`, `FLOWMON_SMTP_PORT` (défaut 587), `FLOWMON_SMTP_USER`, `FLOWMON_SMTP_PASSWORD`, `FLOWMON_SMTP_FROM`,
  `FLOWMON_SMTP_STARTTLS` (défaut oui ; `off` pour couper), et `FLOWMON_PUBLIC_URL` (adresse de l'application, pour le lien « voir les alertes »).
  Sans `FLOWMON_SMTP_HOST` : aucune erreur, chaque envoi est journalisé (« notification non envoyée : SMTP non configuré ») et marqué `skipped`.
* Destinataires : la liste de l'usine (`alert_recipient`, tenue dans Administration > Notifications) : des comptes actifs et des adresses libres, chacun à partir de sa
  gravité minimale (`min_severity`).
* UN e-mail par évaluation et par destinataire, qui regroupe les NOUVELLES alertes (jamais notifiées) de gravité suffisante : sujet « [flowmon] N nouvelle(s)
  alerte(s) — <site> », corps en texte simple dans la langue du destinataire (`app_user.language`, sinon anglais), alertes groupées par équipement.
* Pas de renvoi : une alerte n'est traitée qu'une fois (`alert.notified_at`) ; une alerte acquittée ou résolue entre-temps n'est pas envoyée ; un envoi `failed`
  est retenté à l'évaluation suivante. Pas de notification pour une alerte plus ancienne que 24 h (rejeu d'historique) : lignes `skipped`.
* Le mot de passe SMTP n'est jamais écrit dans les journaux ni dans la table `alert_notification`.
Le texte des messages est ici (en / fr / it) ; les clés sont celles de `alerts.message_of`, que l'interface traduit de son côté.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from zoneinfo import ZoneInfo

from psycopg.rows import dict_row

from . import alerts

log = logging.getLogger("flowmon.notify")

UTC = dt.timezone.utc
NEW_ALERT_MAX_AGE = dt.timedelta(hours=24)       # au-delà : alerte « historique », jamais envoyée
FALSE_WORDS = {"off", "0", "false", "no", "non", "disabled", "desactive"}
SMTP_TIMEOUT = 20
LANGS = ("en", "fr", "it")


# ============================================================================ configuration
@dataclass(frozen=True)
class SmtpSettings:
    host: str
    port: int = 587
    user: str | None = None
    password: str | None = None
    sender: str = "flowmon@localhost"
    starttls: bool = True

    def __repr__(self) -> str:                    # jamais le mot de passe, même dans un journal ou une trace
        return f"SmtpSettings(host={self.host!r}, port={self.port}, user={self.user!r}, password={'***' if self.password else None}, sender={self.sender!r})"


def smtp_settings(env=None) -> SmtpSettings | None:
    """Réglages SMTP d'après l'environnement ; None si `FLOWMON_SMTP_HOST` est vide (notifications non envoyées, mais journalisées)."""
    env = os.environ if env is None else env
    host = (env.get("FLOWMON_SMTP_HOST") or "").strip()
    if not host:
        return None
    try:
        port = int(env.get("FLOWMON_SMTP_PORT") or 587)
    except ValueError:
        port = 587
    user = (env.get("FLOWMON_SMTP_USER") or "").strip() or None
    sender = (env.get("FLOWMON_SMTP_FROM") or "").strip() or (user if user and "@" in user else "flowmon@localhost")
    return SmtpSettings(host, port, user, env.get("FLOWMON_SMTP_PASSWORD") or None, sender,
                        str(env.get("FLOWMON_SMTP_STARTTLS", "")).strip().lower() not in FALSE_WORDS)


def public_url(env=None) -> str | None:
    env = os.environ if env is None else env
    url = (env.get("FLOWMON_PUBLIC_URL") or "").strip().rstrip("/")
    return url or None


def _scrub(text: str, settings: SmtpSettings | None) -> str:
    """Message d'erreur sans mot de passe (certains serveurs répètent la commande qu'ils refusent)."""
    text = " ".join(str(text).split())[:300]
    if settings is not None and settings.password:
        text = text.replace(settings.password, "***")
    return text


def send_mail(settings: SmtpSettings, message: EmailMessage) -> None:
    """Envoie un message (SMTP, STARTTLS si demandé ; port 465 sans STARTTLS = SSL direct). Lève une exception en cas d'échec."""
    if settings.port == 465 and not settings.starttls:
        server = smtplib.SMTP_SSL(settings.host, settings.port, timeout=SMTP_TIMEOUT, context=ssl.create_default_context())
    else:
        server = smtplib.SMTP(settings.host, settings.port, timeout=SMTP_TIMEOUT)
    with server:
        if settings.starttls and settings.port != 465:
            server.starttls(context=ssl.create_default_context())
        if settings.user:
            server.login(settings.user, settings.password or "")
        server.send_message(message)


# ============================================================================ textes
SEVERITY_WORD = {
    "en": {"info": "info", "warning": "warning", "critical": "critical"},
    "fr": {"info": "info", "warning": "avertissement", "critical": "critique"},
    "it": {"info": "info", "warning": "avviso", "critical": "critico"},
}
TEXTS = {
    "en": {
        "subject": "[flowmon] {n} new alert(s) — {site}",
        "hello": "Hello,",
        "intro": "{n} new alert(s) at {site}:",
        "see": "See the alerts: {url}",
        "footer": "You receive this message because e-mail alerts are turned on for your account (minimum severity: {severity}).",
        "no_equipment": "Other",
        "alerts.msg.no_data": "No value for {hours} h (since {since})",
        "alerts.msg.off_hours_consumption": "Consumption outside opening hours: {value} {unit} (above {expected} {unit}; usual opening level {baseline} {unit})",
        "alerts.msg.abnormal_high": "Abnormally high consumption: {value} {unit} (usual {median} {unit})",
        "alerts.msg.max_exceeded": "Maximum exceeded: {value} {unit} for a maximum of {max} {unit} per hour",
        "alerts.msg.stock_low": "Low stock: {level} {unit} (threshold {threshold} {unit}, {pct}% of capacity)",
        "alerts.msg.source_fallback": "\"{source}\" no longer provides a value since {since}; \"{other}\" replaces it",
        "alerts.msg.source_none": "\"{source}\" no longer provides a value since {since}; no other source replaces it",
        "alerts.msg.source_drift": "Gap of {gap_pct}% between \"{source}\" and \"{other}\" (tolerance {tolerance_pct}%)",
    },
    "fr": {
        "subject": "[flowmon] {n} nouvelle(s) alerte(s) — {site}",
        "hello": "Bonjour,",
        "intro": "{n} nouvelle(s) alerte(s) sur {site} :",
        "see": "Voir les alertes : {url}",
        "footer": "Vous recevez ce message car les alertes par e-mail sont activées sur votre compte (gravité minimale : {severity}).",
        "no_equipment": "Autre",
        "alerts.msg.no_data": "Aucune valeur depuis {hours} h (depuis le {since})",
        "alerts.msg.off_hours_consumption": "Consommation hors ouverture : {value} {unit} (au-delà de {expected} {unit} ; niveau habituel d'ouverture {baseline} {unit})",
        "alerts.msg.abnormal_high": "Consommation anormalement haute : {value} {unit} (habituel {median} {unit})",
        "alerts.msg.max_exceeded": "Maximum dépassé : {value} {unit} pour un maximum de {max} {unit} par heure",
        "alerts.msg.stock_low": "Stock bas : {level} {unit} (seuil {threshold} {unit}, {pct} % de la capacité)",
        "alerts.msg.source_fallback": "« {source} » ne fournit plus de valeur depuis le {since} ; « {other} » la remplace",
        "alerts.msg.source_none": "« {source} » ne fournit plus de valeur depuis le {since} ; aucune autre source ne la remplace",
        "alerts.msg.source_drift": "Écart de {gap_pct} % entre « {source} » et « {other} » (tolérance {tolerance_pct} %)",
    },
    "it": {
        "subject": "[flowmon] {n} nuovo/i avviso/i — {site}",
        "hello": "Buongiorno,",
        "intro": "{n} nuovo/i avviso/i presso {site}:",
        "see": "Vedi gli avvisi: {url}",
        "footer": "Ricevi questo messaggio perché gli avvisi via e-mail sono attivi sul tuo account (gravità minima: {severity}).",
        "no_equipment": "Altro",
        "alerts.msg.no_data": "Nessun valore da {hours} h (dal {since})",
        "alerts.msg.off_hours_consumption": "Consumo fuori orario di apertura: {value} {unit} (oltre {expected} {unit}; livello abituale in apertura {baseline} {unit})",
        "alerts.msg.abnormal_high": "Consumo anormalmente alto: {value} {unit} (abituale {median} {unit})",
        "alerts.msg.max_exceeded": "Massimo superato: {value} {unit} per un massimo di {max} {unit} all'ora",
        "alerts.msg.stock_low": "Scorta bassa: {level} {unit} (soglia {threshold} {unit}, {pct}% della capacità)",
        "alerts.msg.source_fallback": "«{source}» non fornisce più un valore dal {since}; «{other}» la sostituisce",
        "alerts.msg.source_none": "«{source}» non fornisce più un valore dal {since}; nessun'altra fonte la sostituisce",
        "alerts.msg.source_drift": "Scarto del {gap_pct}% tra «{source}» e «{other}» (tolleranza {tolerance_pct}%)",
    },
}


def _number(value, lang: str) -> str:
    """Nombre lisible : au plus 2 décimales, virgule en français et en italien, rien d'inventé pour une valeur absente."""
    if value is None:
        return "?"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    text = f"{value:.2f}".rstrip("0").rstrip(".") if abs(value) < 100 else f"{value:.0f}"
    return text.replace(".", ",") if lang in ("fr", "it") else text


def _when(iso, tz: ZoneInfo, lang: str) -> str:
    if not iso:
        return "?"
    try:
        local = dt.datetime.fromisoformat(iso).astimezone(tz)
    except ValueError:
        return str(iso)
    return local.strftime("%Y-%m-%d %H:%M") if lang == "en" else local.strftime("%d/%m %H:%M")


def _pick(names, text, lang: str) -> str:
    """Nom d'une source dans la langue demandée (`{en, fr, it}`), sinon son texte par défaut."""
    if isinstance(names, dict) and names.get(lang):
        return names[lang]
    return text if text is not None else "?"


def render_message(lang: str, rule: str, detail: dict, tz: ZoneInfo) -> str:
    """Texte d'une alerte dans la langue `lang` (en, fr, it ; sinon anglais), d'après `alerts.message_of`."""
    lang = lang if lang in LANGS else "en"
    message = alerts.message_of(rule, detail)
    params = dict(message["params"])
    fmt: dict = {}
    for key, value in params.items():
        if key == "since":
            fmt[key] = _when(value, tz, lang)
        elif key.endswith("_names"):
            continue
        else:
            fmt[key] = _number(value, lang) if not isinstance(value, str) else value
    for key in ("source", "other"):
        if key in params:
            fmt[key] = _pick(params.get(f"{key}_names"), params.get(key), lang)
    fmt["unit"] = params.get("unit") or ""
    template = TEXTS[lang].get(message["key"], TEXTS["en"].get(message["key"]))
    if template is None:
        return message["key"]
    try:
        return template.format_map(_Safe(fmt)).replace(" )", ")").strip()
    except (ValueError, IndexError):
        return message["key"]


class _Safe(dict):
    def __missing__(self, key):
        return "?"


def render_email(lang: str, site: str, items: list[dict], url: str | None, min_severity: str, tz: ZoneInfo) -> tuple[str, str]:
    """(sujet, corps) de l'e-mail d'un destinataire. `items` : alertes avec `severity`, `rule`, `detail`, `entity_name`, `flow`, `started_at`."""
    lang = lang if lang in LANGS else "en"
    t = TEXTS[lang]
    subject = t["subject"].format(n=len(items), site=site)
    groups: dict[str, list[dict]] = {}
    for item in items:
        groups.setdefault(item["entity_name"] or t["no_equipment"], []).append(item)
    lines = [t["hello"], "", t["intro"].format(n=len(items), site=site), ""]
    for entity in sorted(groups):
        lines.append(entity)
        for item in sorted(groups[entity], key=lambda i: (-alerts.SEVERITY_RANK[i["severity"]], i["started_at"])):
            lines.append(f"  - [{SEVERITY_WORD[lang][item['severity']]}] {render_message(lang, item['rule'], item['detail'], tz)}")
        lines.append("")
    if url:
        lines += [t["see"].format(url=f"{url}/#/alerts"), ""]
    lines += ["--", t["footer"].format(severity=SEVERITY_WORD[lang][min_severity])]
    return subject, "\n".join(lines) + "\n"


# ============================================================================ envoi
def _q(conn, sql, params=None) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(sql, params).fetchall()


def _upsert_row(conn, alert_id: int, recipient_id: int, status: str, error: str | None) -> None:
    conn.execute("""INSERT INTO alert_notification (alert_id, recipient_id, sent_at, status, error) VALUES (%s, %s, now(), %s, %s)
                    ON CONFLICT (alert_id, recipient_id) DO UPDATE SET sent_at = now(), status = EXCLUDED.status, error = EXCLUDED.error""",
                 (alert_id, recipient_id, status, error))


def recipients(conn) -> list[dict]:
    """Destinataires de l'usine de `conn` (schéma courant) : `id` (= `recipient_id`), `email`, `language` (None : anglais), `alert_min_severity`.
    Un compte désactivé ou en attente ne reçoit rien ; une adresse libre reçoit toujours."""
    return _q(conn, """SELECT r.recipient_id AS id, COALESCE(u.email, r.email) AS email, COALESCE(u.language, r.language) AS language,
                              r.min_severity AS alert_min_severity
                       FROM public.alert_recipient r LEFT JOIN public.app_user u ON u.id = r.user_id
                       WHERE r.project = (SELECT code FROM public.project WHERE schema_name = current_schema())
                         AND (r.user_id IS NULL OR u.status = 'active')
                       ORDER BY r.recipient_id""")


def notify_new_alerts(conn, as_of: dt.datetime, *, mode: str = "send", env=None) -> dict:
    """Traite les alertes jamais notifiées (`alert.notified_at` vide) ; retourne {"sent": e-mails envoyés, "skipped": lignes ignorées, "failed": échecs, "processed": alertes traitées}.

    `mode` : `send` (envoi réel si SMTP configuré, sinon `skipped`) ou `skip` (rejeu d'historique : rien n'est envoyé). Seules les alertes OUVERTES et récentes (moins de 24 h
    avant `as_of`) sont envoyées ; une alerte acquittée ou résolue entre-temps est marquée traitée sans envoi."""
    result = {"sent": 0, "skipped": 0, "failed": 0, "processed": 0}
    pending = _q(conn, """SELECT a.alert_id, a.rule, a.severity, a.status, a.started_at, a.entity_code, a.detail, f.code AS flow
                          FROM alert a LEFT JOIN flow f ON f.flow_id = a.flow_id WHERE a.notified_at IS NULL ORDER BY a.started_at, a.alert_id""")
    if not pending:
        return result
    users = recipients(conn)
    settings = smtp_settings(env) if mode == "send" else None
    site = _q(conn, "SELECT name, timezone FROM site")
    site_name, tz = (site[0]["name"], ZoneInfo(site[0]["timezone"])) if site else ("flowmon", UTC)
    names = {r["code"]: r["name"] for r in _q(conn, "SELECT code, name FROM entity")}
    i18n = {r["code"]: r["name_i18n"] for r in _q(conn, "SELECT code, name_i18n FROM entity")}
    url = public_url(env)
    recent_limit = as_of - NEW_ALERT_MAX_AGE
    done = {r["alert_id"]: {x["recipient_id"]: x["status"] for x in _q(conn, "SELECT recipient_id, status FROM alert_notification WHERE alert_id = %s", (r["alert_id"],))}
            for r in pending}
    retry: set[int] = set()
    batches: dict[int, list[dict]] = {u["id"]: [] for u in users}
    with conn.transaction():
        for a in pending:
            eligible = [u for u in users if alerts.SEVERITY_RANK[a["severity"]] >= alerts.SEVERITY_RANK[u["alert_min_severity"]]]
            if a["status"] != "open":
                continue                                             # acquittée ou résolue avant d'être notifiée : traitée sans envoi
            historical = mode != "send" or a["started_at"].astimezone(UTC) < recent_limit
            for u in eligible:
                if done[a["alert_id"]].get(u["id"]) in ("sent", "skipped"):
                    continue
                if historical:
                    _upsert_row(conn, a["alert_id"], u["id"], "skipped", "history replay" if mode != "send" else "older than 24 h")
                    result["skipped"] += 1
                else:
                    batches[u["id"]].append(a)
    sent_ok: dict[int, set[int]] = {}
    for u in users:
        items = batches[u["id"]]
        if not items:
            continue
        entity_names = lambda a: _pick(i18n.get(a["entity_code"]), names.get(a["entity_code"]), u["language"] or "en") if a["entity_code"] else None  # noqa: E731
        subject, body = render_email(u["language"] or "en", _site_label(site, u["language"]), [
            {**a, "entity_name": entity_names(a)} for a in items], url, u["alert_min_severity"], tz)
        if settings is None:
            log.info("notification non envoyée : SMTP non configuré (%d alerte(s) pour %s)", len(items), u["email"])
            status, error = "skipped", "SMTP not configured"
        else:
            message = EmailMessage()
            message["Subject"], message["From"], message["To"] = subject, settings.sender, u["email"]
            message.set_content(body)
            try:
                send_mail(settings, message)
                status, error = "sent", None
                result["sent"] += 1
            except Exception as exc:                                  # SMTP, réseau, TLS : jamais bloquant, retenté à l'évaluation suivante
                status, error = "failed", _scrub(f"{type(exc).__name__}: {exc}", settings)
                log.warning("notification non envoyée à %s : %s", u["email"], error)
                result["failed"] += 1
        with conn.transaction():
            for a in items:
                _upsert_row(conn, a["alert_id"], u["id"], status, error)
                if status == "failed":
                    retry.add(a["alert_id"])
        if status == "skipped":
            result["skipped"] += len(items)
    treated = [a["alert_id"] for a in pending if a["alert_id"] not in retry]
    if treated:
        conn.execute("UPDATE alert SET notified_at = now() WHERE alert_id = ANY(%s)", (treated,))
    result["processed"] = len(treated)
    return result


def _site_label(site, lang) -> str:
    if not site:
        return "flowmon"
    return site[0]["name"] or "flowmon"
