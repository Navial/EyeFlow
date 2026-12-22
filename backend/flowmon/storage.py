"""Stocks avec capteur de niveau (citerne de mazout) : remplissages détectés, prix du plein, cohérence niveau / débit.

Ce module ne dépend ni de la simulation ni de l'API : il lit les relevés de niveau (`storage_reading`) et les mesures de
sortie (`measurement`), exactement comme il le fera avec de vrais capteurs.

1. DÉTECTION (`detect_refills`). Pour chaque heure : livré = (niveau fin - niveau début) + sortie mesurée pendant l'heure
   - autres entrées mesurées. Au-dessus du seuil (3 % de la capacité du stock, voir `refill_min`, au-delà du bruit
   du capteur), c'est un remplissage ; des heures consécutives forment un seul remplissage. Il est créé « à chiffrer »
   (`pending`) et la quantité livrée est écrite comme mesure du flux d'entrée du stock (celui dont `mode: computed`).
   CONFIRMATION : une sonde peut sauter de quelques points puis redescendre. Un plein n'est créé que si le niveau est resté haut (au moins la moitié
   de la hausse) pendant les `CONFIRM_HOURS` heures suivantes ; un saut n'est pas un plein, et un plein `pending` qui se révèle être un saut est supprimé.
   La détection n'a lieu que pour un stock qui a un tel flux d'entrée : c'est ce qui dit « ici, une hausse de niveau est
   une livraison ». Une livraison vient de L'EXTÉRIEUR de l'usine : le flux d'entrée part d'une entité d'une zone frontière
   `in` (fournisseur, camion). Un stock rempli par un autre équipement (le silo de pré-expansé alimenté par le prémousseur)
   n'a jamais de remplissage, quel que soit le mode de mesure de cette entrée. La ressource n'a pas d'importance : mazout,
   billes de polystyrène livrées par camion, eau de citerne... Si un stock reçoit AUSSI d'autres flux (production interne),
   leurs quantités sont retirées du calcul : seul l'excédent est une livraison.

2. PRIX (`price_refill`, `rebuild_fill_tariffs`). Le prix saisi (par litre) n'est stocké que dans `storage_refill`. Les
   coûts, eux, restent CALCULÉS par les vues existantes : on en dérive deux tarifs ordinaires, jamais édités à la main.
   * `plein_<id>`  portée entité (le stock) : prix MOYEN PONDÉRÉ du stock juste après ce plein, valable jusqu'au plein
     suivant. Il valorise ce que le stock fournit aux équipements (la chaudière) : méthode du coût moyen pondéré.
   * `achat_<id>`  portée flux (la livraison) : le prix payé, pour la facture du site (l'argent sort au moment du plein).
   Un plein non chiffré n'a pas de tarif (coût vide, comme toute heure sans tarif) ; il ne change pas le prix moyen.

3. COHÉRENCE (`consistency`). Sur les heures sans remplissage, la baisse du niveau doit être égale à la sortie mesurée.
   L'écart cumulé révèle un débitmètre qui dérive, une fuite ou un vol.

4. SANS CAPTEUR DE NIVEAU (NOTES_L.md §B). Un stock livré peut n'avoir aucun capteur de niveau :
   * les livraisons sont SAISIES (`storage_delivery` : `add_delivery`) ; chacune fixe la mesure (`computed`) du flux de livraison de son heure et, avec un prix,
     donne les mêmes tarifs dérivés qu'un plein détecté (`plein_d<id>`, `achat_d<id>`) ; sans prix elle est « à chiffrer » ;
   * le niveau est DÉDUIT (`deduced_levels`) : dernier relevé de jauge (`storage_gauge`) + livraisons - sorties mesurées ; il est toujours une estimation (≈).
     Sans relevé de jauge il n'y a PAS de niveau (jamais 0) ; une heure sans mesure de sortie interrompt la déduction jusqu'au relevé suivant ;
   * chaque nouveau relevé de jauge recale le niveau, et l'écart « déduit - relevé » alimente le recoupement (`gauge_consistency`, mêmes seuils que
     niveau / débitmètre).
   Un stock AVEC capteur peut aussi recevoir une livraison saisie (livraison non détectée, correction) : elle est refusée si un plein détecté couvre déjà
   cette heure, et la détection ignore les heures d'une livraison saisie (une seule comptabilisation).

Les fonctions travaillent avec n'importe quelle connexion psycopg (lignes-tuples ou dictionnaires) et n'ouvrent pas de
transaction : à l'appelant d'en ouvrir une quand plusieurs écritures doivent aller ensemble.
"""
from __future__ import annotations

import datetime as dt
import math
from zoneinfo import ZoneInfo

from psycopg.rows import dict_row

HOUR = dt.timedelta(hours=1)
UTC = dt.timezone.utc
DEFAULT_REFILL_MIN_FRACTION = 0.03        # hausse minimale d'une heure pour parler de remplissage : 3 % de la capacité
FALLBACK_REFILL_MIN = 1.0                 # sans capacité connue
CONSISTENCY_OK = 0.03                     # écart relatif toléré (3 %)
CONSISTENCY_WARNING = 0.08                # au-delà de 8 % : alerte
CONSISTENCY_MIN_FLOW = 50.0               # volume sorti sous lequel on ne juge pas (bruit)
CONFIRM_HOURS = 3                         # un plein n'est créé que si le niveau est resté haut pendant ces heures (sinon : saut de la sonde)
DISMISSED_SPIKE_HOURS = 48                # un plein écarté à la main : on cherche la fin du saut jusque-là
DETECT_LOOKBACK = dt.timedelta(hours=24)  # heures relues avant `since` : un plein se confirme après coup
DERIVED_PREFIXES = ("plein_", "achat_")   # codes des tarifs dérivés, entièrement gérés par ce module


class StorageError(Exception):
    """Opération refusée (remplissage inconnu, prix invalide, livraison déjà détectée...). Le message est un code stable."""


def floor_hour(ts: dt.datetime) -> dt.datetime:
    return ts.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def _q(conn, sql, params=None) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall() if cur.description else []


def _one(conn, sql, params=None) -> dict | None:
    rows = _q(conn, sql, params)
    return rows[0] if rows else None


def _x(conn, sql, params=None) -> None:
    with conn.cursor() as cur:
        cur.execute(sql, params)


# ============================================================================ configuration d'un stock
def refill_flow_id(conn, entity: str, resource: str) -> int | None:
    """Flux d'entrée « livraison » du stock : celui de mode `computed` qui y arrive avec cette ressource ET qui vient de
    l'extérieur de l'usine (entité d'une zone frontière `in`). Un flux déduit qui vient d'un équipement interne n'est jamais une livraison."""
    row = _one(conn, """SELECT f.flow_id FROM flow f
                        JOIN entity src ON src.code = f.from_entity JOIN zone z ON z.code = src.zone_code
                        WHERE f.to_entity = %s AND f.resource_code = %s AND f.active
                          AND f.measurement_mode = 'computed' AND z.boundary = 'in' ORDER BY f.flow_id LIMIT 1""", (entity, resource))
    return row["flow_id"] if row else None


def capacity_of(conn, entity: str, resource: str) -> float | None:
    """Capacité du stock : le `max_quantity` de son entrée d'usage « stockage » pour cette ressource (None = non donnée)."""
    row = _one(conn, """SELECT max(max_quantity) AS capacity FROM flow
                        WHERE to_entity = %s AND resource_code = %s AND usage = 'storage' AND active""", (entity, resource))
    return row["capacity"] if row else None


def refill_min(capacity: float | None) -> float:
    """Hausse minimale du niveau, en une heure, pour parler de plein : 3 % de la capacité (valeur fixe en code)."""
    return float(capacity) * DEFAULT_REFILL_MIN_FRACTION if capacity else FALLBACK_REFILL_MIN


def tracked_stocks(conn) -> list[dict]:
    """Stocks qui ont des relevés de niveau ET un flux de livraison : [{entity, resource}]."""
    rows = _q(conn, """SELECT DISTINCT r.entity_code AS entity, r.resource_code AS resource
                       FROM storage_reading r JOIN entity e ON e.code = r.entity_code WHERE e.active ORDER BY 1, 2""")
    return [r for r in rows if refill_flow_id(conn, r["entity"], r["resource"]) is not None]


# ============================================================================ détection
def _outflows(conn, entity: str, resource: str, start, end, independent: bool = False) -> dict:
    """Sorties du stock par heure. `independent` : sans celles déduites du niveau lui-même (`stock_balance`), qui tourneraient en rond dans la détection."""
    rows = _q(conn, """SELECT m.ts, sum(m.quantity) AS q FROM measurement m JOIN flow f USING (flow_id)
                       WHERE f.from_entity = %s AND f.resource_code = %s AND m.ts >= %s AND m.ts < %s
                         AND NOT (%s AND EXISTS (SELECT 1 FROM flow_source s WHERE s.source_id = m.source_id AND s.method = 'stock_balance'))
                       GROUP BY m.ts""",
              (entity, resource, start, end, independent))
    return {r["ts"]: r["q"] for r in rows}


def _other_inflows(conn, entity: str, resource: str, delivery_flow_id: int, start, end) -> dict:
    """Autres entrées du stock (production interne...) : retirées du calcul, seul l'excédent est une livraison."""
    rows = _q(conn, """SELECT m.ts, sum(m.quantity) AS q FROM measurement m JOIN flow f USING (flow_id)
                       WHERE f.to_entity = %s AND f.resource_code = %s AND f.flow_id <> %s
                         AND m.ts >= %s AND m.ts < %s GROUP BY m.ts""", (entity, resource, delivery_flow_id, start, end))
    return {r["ts"]: r["q"] for r in rows}


def _rises(rows: list[dict], outs: dict, ins: dict, threshold: float) -> list[list[tuple]]:
    """Fortes hausses du niveau : [[(ts, quantité, niveau avant, niveau après), ...]] ; des heures consécutives forment une seule hausse."""
    runs: list[list[tuple]] = []
    for prev, cur in zip(rows, rows[1:]):
        if cur["ts"] - prev["ts"] != HOUR:
            continue
        delivered = (cur["level"] - prev["level"]) + outs.get(cur["ts"], 0.0) - ins.get(cur["ts"], 0.0)
        if delivered >= threshold:
            hour = (cur["ts"], delivered, prev["level"], cur["level"])
            if runs and cur["ts"] - runs[-1][-1][0] == HOUR:
                runs[-1].append(hour)
            else:
                runs.append([hour])
    return runs


def _spike_end(rows: list[dict], run: list[tuple], hours: int = CONFIRM_HOURS):
    """Une hausse a-t-elle tenu ? -> instant où le niveau est retombé (saut de la sonde), `None` s'il a tenu `hours` heures (plein), `False` si c'est trop
    tôt pour le dire. « Retombé » : la moitié de la hausse au moins est perdue."""
    last, before, peak = run[-1][0], run[0][2], run[-1][3]
    limit = last + hours * HOUR
    for r in rows:
        if last < r["ts"] <= limit and r["level"] < before + (peak - before) / 2.0:
            return r["ts"]
    return None if rows[-1]["ts"] >= limit else False


def detect_refills(conn, entity: str, resource: str, since: dt.datetime | None = None) -> list[int]:
    """Cherche les remplissages dans les relevés depuis `since` (None = tout) ; retourne les identifiants des NOUVEAUX (voir `sync_refills`)."""
    return sync_refills(conn, entity, resource, since)["created"]


def sync_refills(conn, entity: str, resource: str, since: dt.datetime | None = None) -> dict:
    """Met les pleins détectés d'accord avec les relevés : {"created": identifiants, "removed": identifiants, "first": première heure touchée ou None}.

    Un plein se confirme `CONFIRM_HOURS` heures après la hausse : les `DETECT_LOOKBACK` heures qui précèdent `since` sont donc relues. Idempotente : un
    remplissage déjà connu n'est jamais recréé ni modifié (son prix est conservé). Seul un plein encore `pending` est supprimé, quand la hausse
    était un saut de la sonde ; un plein chiffré par une personne ne l'est jamais.
    """
    result: dict = {"created": [], "removed": [], "first": None}
    flow_id = refill_flow_id(conn, entity, resource)
    if flow_id is None:
        return result
    threshold = refill_min(capacity_of(conn, entity, resource))
    lower = None if since is None else since - DETECT_LOOKBACK
    rows = _q(conn, """SELECT ts, level FROM storage_reading WHERE entity_code = %s AND resource_code = %s
                       AND (%s::timestamptz IS NULL OR ts >= %s) ORDER BY ts""", (entity, resource, lower, lower))
    if len(rows) < 2:
        return result
    start, end = rows[0]["ts"], rows[-1]["ts"] + HOUR
    outs = _outflows(conn, entity, resource, start, end, independent=True)
    ins = _other_inflows(conn, entity, resource, flow_id, start, end)
    manual = {floor_hour(r["ts"]) for r in _q(conn, """SELECT ts FROM storage_delivery WHERE entity_code = %s AND resource_code = %s
                                                       AND ts >= %s AND ts < %s""", (entity, resource, start, end))}
    known = _q(conn, """SELECT refill_id, ts, hours, status, origin FROM storage_refill WHERE entity_code = %s AND resource_code = %s
                        AND ts + hours * interval '1 hour' > %s ORDER BY ts""", (entity, resource, start))

    def touch(ts):
        result["first"] = ts if result["first"] is None else min(result["first"], ts)

    for run in _rises(rows, outs, ins, threshold):
        if any(floor_hour(h[0]) in manual for h in run):
            continue                             # livraison saisie à la main sur ces heures : une seule comptabilisation (la saisie l'emporte)
        ts, last, quantity = run[0][0], run[-1][0], sum(h[1] for h in run)
        existing = next((k for k in known if k["ts"] <= last and k["ts"] + k["hours"] * HOUR > ts), None)
        fell = _spike_end(rows, run)
        if fell is not None:                     # saut de la sonde, ou hausse trop récente pour en juger
            if fell and existing is not None and existing["status"] == "pending" and existing["origin"] == "detected":
                _x(conn, "DELETE FROM storage_refill WHERE refill_id = %s", (existing["refill_id"],))
                _x(conn, "DELETE FROM measurement WHERE flow_id = %s AND origin = 'computed' AND ts >= %s AND ts < %s",
                   (flow_id, existing["ts"], existing["ts"] + existing["hours"] * HOUR))
                result["removed"].append(existing["refill_id"])
                touch(existing["ts"])
            continue
        if existing is None:
            row = _one(conn, """INSERT INTO storage_refill (entity_code, resource_code, ts, quantity, hours, level_before, level_after)
                                VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING refill_id""",
                       (entity, resource, ts, quantity, len(run), run[0][2], run[-1][3]))
            result["created"].append(row["refill_id"])
            touch(ts)
        elif existing["status"] == "dismissed" or existing["ts"] != ts:
            continue                             # « ce n'est pas une livraison », ou plein déjà enregistré à partir d'une autre heure
        for h in run:                            # la livraison devient la mesure du flux d'entrée (jamais celle d'un vrai capteur)
            _x(conn, """INSERT INTO measurement (ts, flow_id, quantity, origin) VALUES (%s, %s, %s, 'computed')
                        ON CONFLICT (flow_id, ts) DO UPDATE SET quantity = EXCLUDED.quantity, quality = 0
                        WHERE measurement.origin = 'computed'""", (h[0], flow_id, h[1]))
    return result


# ============================================================================ niveau lu, maintenu ou en pente (capteur réel)
READ, SLOPE, HELD, TRAILING = "read", "slope", "held", "trailing"

# Une ligne de `storage_reading` a-t-elle une vraie lecture dans son heure ]H, H + 1 h] ? Sinon le niveau n'est que la dernière lecture, maintenue.
_READ_SQL = """(r.origin <> 'sensor' OR EXISTS (SELECT 1 FROM sensor s JOIN sensor_reading x ON x.sensor_id = s.sensor_id
                WHERE s.flow_id IS NULL AND s.entity_code = r.entity_code AND s.resource_code = r.resource_code
                  AND x.ts > r.ts AND x.ts <= r.ts + interval '1 hour'))"""


def level_track(conn, entity: str, resource: str, start: dt.datetime, end: dt.datetime, hold_until: dt.datetime | None = None) -> dict[dt.datetime, dict]:
    """Niveau en FIN de chaque heure de [start, end[ et façon dont on le connaît : {heure: {"level", "kind", "since", "span"}}.

    * `read`     : une lecture du capteur est arrivée pendant l'heure (ou relevé d'une autre origine) ;
    * `slope`    : silence entre deux lectures -> droite de l'une à l'autre (`span` = variation totale du silence) ;
    * `held`     : silence qui finit par une forte hausse d'un stock livré (un camion) -> le niveau d'avant, jusqu'au plein ;
    * `trailing` : silence en cours -> dernière lecture maintenue, tant qu'une ligne existe (`max_gap_minutes`), et jusqu'à `hold_until` s'il est donné.
    `since` = heure de la dernière lecture. Un stock dont le capteur n'a envoyé aucune lecture brute (simulé) : les relevés tels quels, tous `read`."""
    p = {"e": entity, "r": resource, "a": start, "b": end}
    rows = {r["ts"].astimezone(UTC): r["level"] for r in _q(conn, """SELECT ts, level FROM storage_reading
        WHERE entity_code = %(e)s AND resource_code = %(r)s AND ts >= %(a)s AND ts < %(b)s""", p)}
    plain = {ts: {"level": lv, "kind": READ, "since": None, "span": 0.0, "step": 0.0} for ts, lv in rows.items()}
    first = _one(conn, """SELECT min(x.ts) AS ts FROM sensor s JOIN sensor_reading x ON x.sensor_id = s.sensor_id
                          WHERE s.flow_id IS NULL AND s.entity_code = %(e)s AND s.resource_code = %(r)s""", p)["ts"]
    if first is None:
        return plain
    where = "r.entity_code = %(e)s AND r.resource_code = %(r)s"
    points = _q(conn, f"""(SELECT ts, level FROM storage_reading r WHERE {where} AND ts < %(a)s AND {_READ_SQL} ORDER BY ts DESC LIMIT 1)
                          UNION ALL (SELECT ts, level FROM storage_reading r WHERE {where} AND ts >= %(a)s AND ts < %(b)s AND {_READ_SQL})
                          UNION ALL (SELECT ts, level FROM storage_reading r WHERE {where} AND ts >= %(b)s AND {_READ_SQL} ORDER BY ts LIMIT 1)
                          ORDER BY ts""", p)
    if not points:
        return plain
    jump = refill_min(capacity_of(conn, entity, resource)) if refill_flow_id(conn, entity, resource) is not None else math.inf
    out: dict[dt.datetime, dict] = {}

    def put(ts, level, kind, since, span=0.0, step=0.0):
        if start <= ts < end:
            out[ts] = {"level": level, "kind": kind, "since": since, "span": span, "step": step}

    points = [(q["ts"].astimezone(UTC), q["level"]) for q in points]
    for (a, la), (b, lb) in zip(points, points[1:]):
        if a not in out:
            put(a, la, READ, None)
        n = int((b - a) / HOUR)
        rise = lb - la >= jump
        for i in range(max(1, int((start - a) / HOUR)), min(n, int((end - a) / HOUR) + 1)):
            put(a + i * HOUR, la if rise else la + (lb - la) * i / n, HELD if rise else SLOPE, a, *((0.0, 0.0) if rise else (lb - la, (lb - la) / n)))
        if n > 1 and not rise:
            put(b, lb, READ, None, lb - la, (lb - la) / n)                                # l'arrivée d'une pente en fait partie
    last, level = points[-1]
    if last not in out:
        put(last, level, READ, None)
    ts = max(last + HOUR, start)
    while ts < end:
        if ts in rows or (hold_until is not None and ts < hold_until):
            put(ts, level, TRAILING, last)
        ts += HOUR
    return out


def waiting_since(conn, entity: str, resource: str, now: dt.datetime | None = None) -> dt.datetime | None:
    """Première heure en attente d'une lecture du capteur de niveau (silence en cours, dans la durée acceptée) ; None : rien à attendre."""
    if sensor_level_state(conn, entity, resource, now) != "ok":
        return None
    row = _one(conn, """SELECT max(x.ts) AS ts FROM sensor s JOIN sensor_reading x ON x.sensor_id = s.sensor_id
                        WHERE s.flow_id IS NULL AND s.entity_code = %s AND s.resource_code = %s""", (entity, resource))
    return None if row["ts"] is None else floor_hour(row["ts"])


def balance_levels(conn, entity: str, resource: str, start: dt.datetime, end: dt.datetime) -> tuple[dict, dict]:
    """Niveaux utilisables par un bilan de stock (sources.py) : ({heure: niveau}, {heure d'une pente: (variation de l'heure, variation de tout le silence)}).

    Un silence entre deux lectures suit une droite ; un silence EN COURS ne donne pas de niveau (on ne sait pas encore : jamais « 0 consommé »). Pour un
    stock livré, un saut de la sonde (hausse qui retombe, ou plein écarté à la main) est remplacé par le niveau d'avant ; une forte hausse trop
    récente pour être confirmée ne donne pas de niveau."""
    margin = (DISMISSED_SPIKE_HOURS + CONFIRM_HOURS) * HOUR
    track = level_track(conn, entity, resource, start - margin, end + CONFIRM_HOURS * HOUR)
    usable = {ts: t for ts, t in track.items() if t["kind"] != TRAILING}
    levels = {ts: t["level"] for ts, t in usable.items()}
    slopes = {ts: (t["step"], t["span"]) for ts, t in usable.items() if t["span"]}
    flow_id = refill_flow_id(conn, entity, resource)
    if flow_id is not None and len(track) > 1:
        rows = [{"ts": ts, "level": track[ts]["level"]} for ts in sorted(track)]
        first, last = rows[0]["ts"], rows[-1]["ts"] + HOUR
        dismissed = {floor_hour(r["ts"]) for r in _q(conn, """SELECT ts FROM storage_refill WHERE entity_code = %s AND resource_code = %s
                                                             AND status = 'dismissed' AND ts >= %s AND ts < %s""", (entity, resource, first, last))}
        delivered = {r["ts"].astimezone(UTC) for r in _q(conn, "SELECT ts FROM measurement WHERE flow_id = %s AND ts >= %s AND ts < %s", (flow_id, first, last))}
        ins = _other_inflows(conn, entity, resource, flow_id, first, last)
        for run in _rises(rows, _outflows(conn, entity, resource, first, last, independent=True), ins, refill_min(capacity_of(conn, entity, resource))):
            if any(h[0] in delivered for h in run):
                continue                         # livraison déjà enregistrée (plein confirmé ou chiffré, saisie) : le bilan la compte
            fell = _spike_end(rows, run, DISMISSED_SPIKE_HOURS if any(h[0] in dismissed for h in run) else CONFIRM_HOURS)
            ts = run[0][0]
            while fell is not None and ts < (fell or last):
                if fell:
                    if ts in levels:
                        levels[ts] = run[0][2]
                else:
                    levels.pop(ts, None)
                slopes.pop(ts, None)
                ts += HOUR
    inside = lambda values: {ts: v for ts, v in values.items() if start <= ts < end}     # noqa: E731
    return inside(levels), inside(slopes)


# ============================================================================ prix
def _baseline_price(conn, entity: str, resource: str, ts) -> float | None:
    """Prix en vigueur avant tout plein chiffré : tarif d'entité « normal » (écrit dans le fichier d'usine), moyenne de ses plages ;
    à défaut, le tarif de la ressource pour tout le site (prix de contrat)."""
    for scope, params in (("t.entity_code = %s AND", (entity,)),
                          ("t.entity_code IS NULL AND t.flow_id IS NULL AND NOT t.is_revenue AND", ())):
        row = _one(conn, f"""SELECT avg(p.unit_price)::float AS price FROM tariff t JOIN tariff_period p USING (tariff_id)
                            WHERE {scope} t.resource_code = %s
                              AND t.origin <> 'delivery' AND t.valid_from <= %s AND (t.valid_to IS NULL OR t.valid_to > %s)
                            GROUP BY t.tariff_id, t.valid_from ORDER BY t.valid_from DESC LIMIT 1""", (*params, resource, ts, ts))
        if row:
            return row["price"]
    return None


def _price_events(conn, entity: str, resource: str) -> list[dict]:
    """Pleins détectés et livraisons saisies d'un stock, du plus ancien au plus récent, sous une même forme (voir `rebuild_fill_tariffs`)."""
    events = [{"code": str(r["refill_id"]), "ts": r["ts"], "hours": r["hours"], "quantity": r["quantity"], "before": r["level_before"],
               "price": float(r["unit_price"]) if r["status"] == "priced" else None, "delivery": False}
              for r in _q(conn, "SELECT * FROM storage_refill WHERE entity_code = %s AND resource_code = %s AND status <> 'dismissed' ORDER BY ts",
                          (entity, resource))]
    events += [{"code": f"d{r['delivery_id']}", "ts": floor_hour(r["ts"]), "hours": 1, "quantity": r["quantity"], "delivery": True,
                "price": None if r["unit_price"] is None else float(r["unit_price"]), "instant": r["ts"]}
               for r in _q(conn, "SELECT * FROM storage_delivery WHERE entity_code = %s AND resource_code = %s ORDER BY ts", (entity, resource))]
    return sorted(events, key=lambda e: (e["ts"], e["delivery"]))


def rebuild_fill_tariffs(conn, entity: str, resource: str) -> int:
    """Recalcule tous les tarifs dérivés d'un stock à partir des prix saisis. Retourne le nombre de pleins et de livraisons valorisés.

    Coût moyen pondéré : après un plein de q unités à p, avec un stock avant plein de s valant m en moyenne,
    la nouvelle moyenne est (s x m + q x p) / (s + q). Sans prix de départ (m inconnu), c'est p.
    Les pleins détectés et les livraisons saisies à la main (`storage_delivery`, codes `plein_d<id>` / `achat_d<id>`) se suivent dans l'ordre du temps.
    Une livraison dont le niveau avant n'est pas connu (stock sans jauge) remplace la moyenne par son prix.
    """
    flow_id = refill_flow_id(conn, entity, resource)
    _x(conn, "DELETE FROM tariff WHERE entity_code = %s AND resource_code = %s AND code LIKE 'plein\\_%%'", (entity, resource))
    if flow_id is not None:
        _x(conn, "DELETE FROM tariff WHERE flow_id = %s AND code LIKE 'achat\\_%%'", (flow_id,))
    average, count, first = None, 0, True
    for ev in _price_events(conn, entity, resource):
        if first:
            average, first = _baseline_price(conn, entity, resource, ev["ts"]), False
        if ev["price"] is None:
            continue                             # sans prix : ne change pas la moyenne et n'a pas de tarif
        price = ev["price"]
        before = level_before_delivery(conn, entity, resource, ev["instant"]) if ev["delivery"] else ev["before"]
        before = None if before is None else max(0.0, before)
        average = price if average is None or before is None or before <= 0 else (before * average + ev["quantity"] * price) / (before + ev["quantity"])
        local = ev["ts"].isoformat(timespec="minutes")
        for code, entity_code, fid, unit, valid_to, text in (
            (f"plein_{ev['code']}", entity, None, average, None, f"Prix moyen du stock après le plein du {local}"),
            (f"achat_{ev['code']}", None, flow_id, price, ev["ts"] + HOUR * ev["hours"], f"Prix payé pour le plein du {local}"),
        ):
            if code.startswith("achat_") and flow_id is None:
                continue
            row = _one(conn, """INSERT INTO tariff (code, resource_code, entity_code, flow_id, valid_from, valid_to, description, rhythm, origin)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, 'delivery', 'delivery') RETURNING tariff_id""",
                       (code, resource, entity_code, fid, ev["ts"], valid_to, text))
            _x(conn, """INSERT INTO tariff_period (tariff_id, period_name, start_hour, end_hour, unit_price)
                        VALUES (%s, 'unique', 0, 24, %s)""", (row["tariff_id"], round(unit, 6)))
        count += 1
    return count


def _refill_or_error(conn, refill_id: int) -> dict:
    row = _one(conn, "SELECT * FROM storage_refill WHERE refill_id = %s", (refill_id,))
    if row is None:
        raise StorageError("unknown_refill")
    return row


def price_refill(conn, refill_id: int, unit_price: float, user_id: int | None = None, *, origin_note: str | None = None) -> dict:
    """Enregistre le prix par unité d'un plein (ou le corrige), puis recalcule les tarifs dérivés du stock."""
    if not isinstance(unit_price, (int, float)) or isinstance(unit_price, bool) or not math.isfinite(unit_price) or unit_price <= 0:
        raise StorageError("invalid_price")
    if unit_price > 1_000_000:
        raise StorageError("invalid_price")
    refill = _refill_or_error(conn, refill_id)
    # origin = 'detected' : un prix saisi par une personne n'est plus un prix fictif d'historique (l'étiquette « fictif » disparaît).
    _x(conn, """UPDATE storage_refill SET status = 'priced', unit_price = %s, priced_by = %s, priced_at = now(), origin = 'detected'
                WHERE refill_id = %s""", (round(float(unit_price), 6), user_id, refill_id))
    rebuild_fill_tariffs(conn, refill["entity_code"], refill["resource_code"])
    return _refill_or_error(conn, refill_id)


def dismiss_refill(conn, refill_id: int, user_id: int | None = None) -> dict:
    """« Ce n'est pas une livraison » (fausse alerte, transfert interne) : plus de question, plus de coût, et la quantité
    livrée détectée est retirée des mesures du flux d'entrée."""
    refill = _refill_or_error(conn, refill_id)
    _x(conn, """UPDATE storage_refill SET status = 'dismissed', unit_price = NULL, priced_by = %s, priced_at = now()
                WHERE refill_id = %s""", (user_id, refill_id))
    flow_id = refill_flow_id(conn, refill["entity_code"], refill["resource_code"])
    if flow_id is not None:
        _x(conn, """DELETE FROM measurement WHERE flow_id = %s AND origin = 'computed' AND ts >= %s AND ts < %s""",
           (flow_id, refill["ts"], refill["ts"] + HOUR * refill["hours"]))
    rebuild_fill_tariffs(conn, refill["entity_code"], refill["resource_code"])
    return _refill_or_error(conn, refill_id)


def list_refills(conn, status: str | None = None, entity: str | None = None, limit: int = 200,
                 refill_id: int | None = None) -> list[dict]:
    return _q(conn, """SELECT r.refill_id, r.entity_code, e.name AS entity_name, r.resource_code, r.ts, r.quantity, r.hours,
                              r.level_before, r.level_after, r.status, r.unit_price::float AS unit_price, r.priced_at,
                              u.display_name AS priced_by, r.origin
                       FROM storage_refill r JOIN entity e ON e.code = r.entity_code LEFT JOIN app_user u ON u.id = r.priced_by
                       WHERE (%(s)s::text IS NULL OR r.status = %(s)s) AND (%(e)s::text IS NULL OR r.entity_code = %(e)s)
                         AND (%(i)s::int IS NULL OR r.refill_id = %(i)s)
                       ORDER BY r.ts DESC LIMIT %(n)s""", {"s": status, "e": entity, "n": limit, "i": refill_id})


# ============================================================================ cohérence niveau / débit
def consistency(conn, entity: str, resource: str, start: dt.datetime, end: dt.datetime, tz: ZoneInfo) -> dict:
    """Compare, sur [start, end[, la baisse du niveau relevé à la sortie mesurée (heures sans remplissage seulement).

    `difference` = baisse du niveau - sortie mesurée : positif = le stock a perdu plus que ce que le débitmètre a vu.
    """
    readings = _q(conn, """SELECT ts, level FROM storage_reading WHERE entity_code = %s AND resource_code = %s
                           AND ts >= %s AND ts < %s ORDER BY ts""", (entity, resource, start - HOUR, end))
    outs = _outflows(conn, entity, resource, start, end)
    spans = [(r["ts"], r["ts"] + HOUR * r["hours"]) for r in _q(
        conn, """SELECT ts, hours FROM storage_refill WHERE entity_code = %s AND resource_code = %s
                 AND ts < %s AND ts + hours * interval '1 hour' > %s""", (entity, resource, end, start))]
    spans += [(floor_hour(r["ts"]), floor_hour(r["ts"]) + HOUR) for r in _q(                # livraison saisie à la main : le niveau monte aussi
        conn, "SELECT ts FROM storage_delivery WHERE entity_code = %s AND resource_code = %s AND ts < %s AND ts >= %s",
        (entity, resource, end, start - HOUR))]
    days: dict[dt.date, list[float]] = {}
    hours = 0
    for prev, cur in zip(readings, readings[1:]):
        ts = cur["ts"]
        if ts < start or ts - prev["ts"] != HOUR or ts not in outs or any(a <= ts < b for a, b in spans):
            continue
        d = days.setdefault(ts.astimezone(tz).date(), [0.0, 0.0])
        d[0] += prev["level"] - cur["level"]
        d[1] += outs[ts]
        hours += 1
    drop, out = sum(d[0] for d in days.values()), sum(d[1] for d in days.values())
    diff = drop - out
    pct = diff / out if out > 0 else None
    if out < CONSISTENCY_MIN_FLOW or pct is None:
        status = "unknown"
    elif abs(pct) <= CONSISTENCY_OK:
        status = "ok"
    elif abs(pct) <= CONSISTENCY_WARNING:
        status = "warning"
    else:
        status = "alert"
    return {"mode": "sensor", "hours": hours, "level_drop": drop, "flow_out": out, "difference": diff,
            "difference_pct": None if pct is None else pct * 100.0, "status": status,
            "tolerance_pct": CONSISTENCY_OK * 100.0, "alert_pct": CONSISTENCY_WARNING * 100.0,
            "days": [{"date": day.isoformat(), "level_drop": v[0], "flow_out": v[1], "difference": v[0] - v[1]}
                     for day, v in sorted(days.items())]}


# ============================================================================ capteur de niveau déclaré ou non : quel mode pour un stock ?
LEVEL_SENSOR_ACTIVE = ("installed", "simulated", "faulty")     # matériel posé (même en défaut : le stock n'est pas « sans capteur »)
MAX_QUANTITY = 1e9
FUTURE_TOLERANCE = dt.timedelta(minutes=5)
GAUGE_CAPACITY_TOLERANCE = 1.05                                # une jauge peut lire jusqu'à 105 % de la capacité (arrondi, mousse...)


def stock_resources(conn, entity: str) -> list[str]:
    """Ressources stockées par un équipement (entrées d'usage « stockage »)."""
    return [r["resource_code"] for r in _q(conn, "SELECT DISTINCT resource_code FROM flow WHERE to_entity = %s AND usage = 'storage' AND active ORDER BY 1", (entity,))]


def level_sensor(conn, entity: str, resource: str) -> dict | None:
    """Capteur de niveau DÉCLARÉ du stock (table `sensor`, rattaché à l'équipement), sauf s'il est retiré."""
    return _one(conn, """SELECT sensor_id, code, model, protocol, status FROM sensor
                         WHERE entity_code = %s AND resource_code = %s AND status <> 'removed' ORDER BY sensor_id LIMIT 1""", (entity, resource))


def has_level_sensor(conn, entity: str, resource: str) -> bool:
    """Le stock a un capteur de niveau : matériel déclaré et posé, ou (base d'avant la déclaration) des relevés de niveau."""
    sensor = level_sensor(conn, entity, resource)
    if sensor is not None and sensor["status"] in LEVEL_SENSOR_ACTIVE:
        return True
    return _one(conn, "SELECT 1 AS x FROM storage_reading WHERE entity_code = %s AND resource_code = %s LIMIT 1", (entity, resource)) is not None


def level_mode(conn, entity: str, resource: str) -> str | None:
    """Origine du niveau d'un stock : `sensor` (capteur de niveau), `deduced` (stock livré sans capteur : jauge + livraisons - sorties), None
    (stock interne, rempli par un équipement : le niveau calculé de `v_storage_level` s'applique)."""
    if has_level_sensor(conn, entity, resource):
        return "sensor"
    return "deduced" if refill_flow_id(conn, entity, resource) is not None else None


# ============================================================================ niveau DÉDUIT (stock livré sans capteur)
def _walk(conn, entity: str, resource: str, start: dt.datetime, end: dt.datetime, lookback: bool = False, sensor: bool = False,
          bases: dict | None = None):
    """Déduit le niveau heure par heure à partir des relevés de jauge. Retourne (niveaux, depuis, contrôles).

    * niveaux : {début d'heure: niveau en FIN d'heure, ou None si inconnu} pour les heures de [start, end[ à partir du premier relevé ;
    * depuis  : {début d'heure: instant du relevé de jauge qui sert de départ} ;
    * contrôles : à chaque nouveau relevé (sauf le premier), ce que la déduction annonçait juste avant et l'écart.

    Un relevé vaut à l'INSTANT saisi : dans l'heure du relevé, seule la part restante de la sortie mesurée est retranchée et seules les
    livraisons postérieures au relevé sont ajoutées. Une heure sans toutes les mesures des flux du stock (sorties, autres entrées) interrompt la
    déduction (niveau inconnu, jamais 0) jusqu'au relevé suivant. `lookback` : commencer au relevé précédant celui qui gouverne `start`
    (pour contrôler un relevé situé à l'intérieur de la période).

    `sensor` : un stock AVEC capteur de niveau. Les niveaux relevés par le capteur servent aussi de point de départ (le niveau de fin d'heure H
    vaut à l'instant H + 1 h) : quand le capteur se tait, ou n'a jamais parlé, le niveau se déduit du DERNIER niveau connu, capteur ou relevé de jauge,
    le plus récent. `bases` (sortie) : {début d'heure: « sensor » ou « gauge »} = l'origine du point de départ.
    """
    start, end = floor_hour(start), floor_hour(end)
    anchors: dict[dt.datetime, dict] = {}
    for g in _q(conn, "SELECT gauge_id, ts, level FROM storage_gauge WHERE entity_code = %s AND resource_code = %s AND ts < %s ORDER BY ts",
                (entity, resource, end)):
        anchors[floor_hour(g["ts"])] = {**g, "base": "gauge"}   # un seul relevé par heure : le dernier
    if sensor:
        # le dernier niveau du capteur avant la période, puis ceux de la période ; un relevé de jauge plus récent dans la même heure l'emporte
        for r in _q(conn, """SELECT ts, level FROM storage_reading WHERE entity_code = %(e)s AND resource_code = %(r)s AND ts < %(b)s
                              AND ts >= COALESCE((SELECT max(ts) FROM storage_reading WHERE entity_code = %(e)s AND resource_code = %(r)s AND ts < %(a)s), %(a)s)
                              ORDER BY ts""", {"e": entity, "r": resource, "a": start - HOUR, "b": end - HOUR}):
            at = r["ts"] + HOUR
            key = floor_hour(at)
            if key not in anchors or anchors[key]["ts"] < at:
                anchors[key] = {"gauge_id": None, "ts": at, "level": r["level"], "base": "sensor"}
    ordered = sorted(anchors)
    if not ordered:
        return {}, {}, []
    governing = [h for h in ordered if h <= start]
    if governing:
        i = ordered.index(governing[-1])
        w0 = ordered[max(0, i - 1)] if lookback else ordered[i]
    else:
        w0 = ordered[0]
    delivery_flow = refill_flow_id(conn, entity, resource)
    needed = _one(conn, """SELECT count(*) AS n FROM flow WHERE active AND resource_code = %s AND (to_entity = %s OR from_entity = %s)
                           AND flow_id IS DISTINCT FROM %s""", (resource, entity, entity, delivery_flow))["n"]
    flows = {r["ts"].astimezone(UTC): r for r in _q(conn, """
        SELECT m.ts, count(*) AS n, COALESCE(sum(m.quantity) FILTER (WHERE f.to_entity = %(e)s), 0) AS inflow,
               COALESCE(sum(m.quantity) FILTER (WHERE f.from_entity = %(e)s), 0) AS outflow
        FROM measurement m JOIN flow f USING (flow_id)
        WHERE f.active AND f.resource_code = %(r)s AND (f.to_entity = %(e)s OR f.from_entity = %(e)s)
          AND f.flow_id IS DISTINCT FROM %(d)s AND m.ts >= %(a)s AND m.ts < %(b)s GROUP BY m.ts""",
                                     {"e": entity, "r": resource, "d": delivery_flow, "a": w0, "b": end})}
    deliveries: dict[dt.datetime, list[dict]] = {}
    for d in _q(conn, "SELECT ts, quantity FROM storage_delivery WHERE entity_code = %s AND resource_code = %s AND ts >= %s AND ts < %s",
                (entity, resource, w0, end)):
        deliveries.setdefault(floor_hour(d["ts"]), []).append(d)

    levels: dict[dt.datetime, float | None] = {}
    since: dict[dt.datetime, dt.datetime] = {}
    checks: list[dict] = []
    level: float | None = None
    last = None
    acc = {"delivered": 0.0, "inflow": 0.0, "outflow": 0.0, "hours": 0}
    h = w0
    while h < end:
        row = flows.get(h)
        known = needed == 0 or (row is not None and row["n"] >= needed)
        inflow, outflow = (row["inflow"], row["outflow"]) if known and row is not None else (0.0, 0.0)
        todays = deliveries.get(h, [])
        g = anchors.get(h)
        if g is not None:
            elapsed = (g["ts"] - h) / HOUR                      # part de l'heure écoulée au moment du relevé (0 = relevé à l'heure pile)
            if last is not None:
                before = sum(d["quantity"] for d in todays if d["ts"] <= g["ts"])
                deduced = level + before + (inflow - outflow) * elapsed if level is not None and known else None
                checks.append({"gauge_id": g["gauge_id"], "ts": g["ts"], "level": g["level"], "previous_ts": last["ts"], "deduced": deduced,
                               "delivered": acc["delivered"] + before, "inflow": acc["inflow"] + inflow * elapsed,
                               "outflow": acc["outflow"] + outflow * elapsed, "hours": acc["hours"] + (1 if elapsed > 0 else 0),
                               "difference": None if deduced is None else deduced - g["level"]})
            last = g
            after = sum(d["quantity"] for d in todays if d["ts"] > g["ts"])
            share = 1.0 - elapsed
            level = g["level"] + after + (inflow - outflow) * share if known else None
            acc = {"delivered": after, "inflow": inflow * share, "outflow": outflow * share, "hours": 1 if share > 0 else 0}
        elif level is not None:
            if known:
                delivered = sum(d["quantity"] for d in todays)
                level += delivered + inflow - outflow
                acc = {"delivered": acc["delivered"] + delivered, "inflow": acc["inflow"] + inflow, "outflow": acc["outflow"] + outflow,
                       "hours": acc["hours"] + 1}
            else:
                level = None
        if h >= start:
            levels[h] = None if level is None else max(0.0, level)
            since[h] = last["ts"]
            if bases is not None:
                bases[h] = last["base"]
        h += HOUR
    return levels, since, checks


def deduced_levels(conn, entity: str, resource: str, start: dt.datetime, end: dt.datetime) -> dict[dt.datetime, dict]:
    """Niveau déduit en FIN de chaque heure de [start, end[ : {heure: {"level": niveau ou None, "since": instant du relevé de jauge de départ}}.
    Une heure sans relevé de jauge antérieur n'est pas dans le résultat (pas de niveau)."""
    levels, since, _ = _walk(conn, entity, resource, start, end)
    return {h: {"level": lv, "since": since[h]} for h, lv in levels.items()}


def effective_levels(conn, entity: str, resource: str, start: dt.datetime, end: dt.datetime, hold_until: dt.datetime | None = None) -> dict[dt.datetime, dict]:
    """Niveau en FIN de chaque heure de [start, end[, quelle qu'en soit l'origine : {heure: {"level", "estimated", "since", "base"}}.

    Règle unique : le niveau est celui du capteur quand il a relevé l'heure ; sinon (capteur muet, jamais reçu, ou stock sans capteur) c'est le DERNIER
    niveau connu, capteur ou relevé de jauge, plus les livraisons saisies, moins les sorties mesurées : `estimated` vaut alors True, `since` est l'instant de ce
    niveau et `base` son origine (`sensor` ou `gauge`). Heure sans niveau connu (aucun point de départ, ou sortie non mesurée) : `level` None, jamais 0.
    Une heure SANS lecture du capteur, même si son niveau est maintenu, est estimée aussi (droite entre deux lectures, voir `level_track`) ; `hold_until`
    (affichage) prolonge la dernière lecture jusqu'à cet instant. Stock rempli par un équipement (ni capteur ni livraison) : rien."""
    start, end = floor_hour(start), floor_hour(end)
    mode = level_mode(conn, entity, resource)
    if mode is None:
        return {}
    bases: dict = {}
    levels, since, _ = _walk(conn, entity, resource, start, end, sensor=mode == "sensor", bases=bases)
    out = {h: {"level": lv, "estimated": True, "since": since[h], "base": bases[h]} for h, lv in levels.items()}
    if mode == "sensor":
        relayed = {h for h, v in out.items() if v["level"] is not None}
        kept = {r["ts"].astimezone(UTC) for r in _q(conn, "SELECT ts FROM storage_reading WHERE entity_code = %s AND resource_code = %s AND ts >= %s AND ts < %s",
                                                    (entity, resource, start, end))}
        for h, t in level_track(conn, entity, resource, start, end, hold_until).items():
            if t["kind"] == TRAILING and h not in kept and h in relayed:
                continue                         # au-delà de `max_gap_minutes` : le niveau déduit des sorties mesurées vaut mieux que la dernière lecture
            out[h] = {"level": t["level"], "estimated": t["kind"] != READ, "since": None if t["since"] is None else t["since"] + HOUR, "base": "sensor"}
    return out


def level_at(conn, entity: str, resource: str, hour: dt.datetime) -> float | None:
    """Niveau du stock en FIN de l'heure `hour`, quelle qu'en soit l'origine (capteur ou déduction) ; None = inconnu."""
    hour = floor_hour(hour)
    mode = level_mode(conn, entity, resource)
    if mode == "sensor":
        row = _one(conn, "SELECT level FROM storage_reading WHERE entity_code = %s AND resource_code = %s AND ts = %s", (entity, resource, hour))
        return None if row is None else row["level"]
    if mode == "deduced":
        got = deduced_levels(conn, entity, resource, hour, hour + HOUR).get(hour)
        return None if got is None else got["level"]
    return None


def level_before_delivery(conn, entity: str, resource: str, instant: dt.datetime) -> float | None:
    """Niveau juste avant une livraison (fin de l'heure précédente), pour le coût moyen pondéré ; None = inconnu."""
    return level_at(conn, entity, resource, floor_hour(instant) - HOUR)


def gauge_consistency(conn, entity: str, resource: str, start: dt.datetime, end: dt.datetime) -> dict:
    """Recoupement d'un stock sans capteur : à chaque relevé de jauge de [start, end[, le niveau que la déduction annonçait (relevé précédent +
    livraisons - sorties mesurées) contre le niveau lu. Positif = le stock est plus bas que prévu (le débitmètre de sortie lit trop peu, ou une
    livraison saisie est trop forte). Mêmes seuils que niveau / débitmètre ; l'écart en % est rapporté aux sorties mesurées entre les deux relevés."""
    _, _, checks = _walk(conn, entity, resource, start, end, lookback=True)
    lo, hi = floor_hour(start), floor_hour(end)
    inside = [c for c in checks if lo <= floor_hour(c["ts"]) < hi]
    usable = [c for c in inside if c["deduced"] is not None]
    out = sum(c["outflow"] for c in usable)
    diff = sum(c["difference"] for c in usable)
    pct = diff / out if out > 0 else None
    if out < CONSISTENCY_MIN_FLOW or pct is None:
        status = "unknown"
    elif abs(pct) <= CONSISTENCY_OK:
        status = "ok"
    elif abs(pct) <= CONSISTENCY_WARNING:
        status = "warning"
    else:
        status = "alert"
    rows = [{"ts": c["ts"], "level": c["level"], "deduced": c["deduced"], "difference": c["difference"], "flow_out": c["outflow"],
             "delivered": c["delivered"], "difference_pct": None if c["difference"] is None or c["outflow"] <= 0 else c["difference"] / c["outflow"] * 100.0}
            for c in inside]
    return {"mode": "gauge", "hours": sum(c["hours"] for c in usable), "level_drop": out + diff, "flow_out": out, "difference": diff,
            "difference_pct": None if pct is None else pct * 100.0, "status": status,
            "tolerance_pct": CONSISTENCY_OK * 100.0, "alert_pct": CONSISTENCY_WARNING * 100.0, "days": [], "gauges": rows}


# ============================================================================ livraisons saisies à la main
def _write_delivery_measurement(conn, entity: str, resource: str, hour: dt.datetime) -> None:
    """La quantité livrée pendant l'heure `hour` (somme des livraisons saisies) devient la mesure (`computed`) du flux de livraison ; plus de livraison = plus de mesure."""
    flow_id = refill_flow_id(conn, entity, resource)
    if flow_id is None:
        return
    total = _one(conn, "SELECT sum(quantity) AS q FROM storage_delivery WHERE entity_code = %s AND resource_code = %s AND ts >= %s AND ts < %s",
                 (entity, resource, hour, hour + HOUR))["q"]
    if total is None:
        _x(conn, "DELETE FROM measurement WHERE flow_id = %s AND ts = %s AND origin = 'computed'", (flow_id, hour))
    else:
        _x(conn, """INSERT INTO measurement (ts, flow_id, quantity, origin) VALUES (%s, %s, %s, 'computed')
                    ON CONFLICT (flow_id, ts) DO UPDATE SET quantity = EXCLUDED.quantity, quality = 0
                    WHERE measurement.origin = 'computed'""", (hour, flow_id, total))


def _check_price(unit_price) -> float:
    if not isinstance(unit_price, (int, float)) or isinstance(unit_price, bool) or not math.isfinite(unit_price) or unit_price <= 0 or unit_price > 1_000_000:
        raise StorageError("invalid_price")
    return round(float(unit_price), 6)


def _delivery_or_error(conn, delivery_id: int) -> dict:
    row = _one(conn, "SELECT * FROM storage_delivery WHERE delivery_id = %s", (delivery_id,))
    if row is None:
        raise StorageError("unknown_delivery")
    return row


def add_delivery(conn, entity: str, resource: str, ts: dt.datetime, quantity: float, unit_price: float | None = None,
                 user_id: int | None = None, *, origin: str = "manual", now: dt.datetime | None = None) -> dict:
    """Enregistre une livraison saisie à la main, fixe la mesure du flux de livraison de son heure et recalcule les tarifs dérivés.

    Refus (StorageError, message = code stable) : `not_a_delivered_stock` (pas de flux de livraison), `invalid_quantity`, `invalid_price`,
    `future_instant`, `delivery_exists` (déjà une livraison à cet instant), `refill_exists` (un plein détecté couvre déjà cette heure :
    le chiffrer au lieu d'ajouter une livraison, ce serait compter deux fois).
    """
    if refill_flow_id(conn, entity, resource) is None:
        raise StorageError("not_a_delivered_stock")
    if not isinstance(quantity, (int, float)) or isinstance(quantity, bool) or not math.isfinite(quantity) or quantity <= 0 or quantity > MAX_QUANTITY:
        raise StorageError("invalid_quantity")
    price = None if unit_price is None else _check_price(unit_price)
    ts = ts.astimezone(UTC).replace(second=0, microsecond=0)
    if ts > (now or dt.datetime.now(UTC)) + FUTURE_TOLERANCE:
        raise StorageError("future_instant")
    hour = floor_hour(ts)
    if _one(conn, """SELECT 1 AS x FROM storage_refill WHERE entity_code = %s AND resource_code = %s AND status <> 'dismissed'
                     AND ts <= %s AND ts + hours * interval '1 hour' > %s""", (entity, resource, hour, hour)):
        raise StorageError("refill_exists")
    if _one(conn, "SELECT 1 AS x FROM storage_delivery WHERE entity_code = %s AND resource_code = %s AND ts = %s", (entity, resource, ts)):
        raise StorageError("delivery_exists")
    row = _one(conn, """INSERT INTO storage_delivery (entity_code, resource_code, ts, quantity, unit_price, priced_by, priced_at, origin, created_by)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING delivery_id""",
               (entity, resource, ts, float(quantity), price, None if price is None else user_id,
                None if price is None else dt.datetime.now(UTC), origin, user_id))
    _write_delivery_measurement(conn, entity, resource, hour)
    rebuild_fill_tariffs(conn, entity, resource)
    return _delivery_or_error(conn, row["delivery_id"])


def price_delivery(conn, delivery_id: int, unit_price: float, user_id: int | None = None) -> dict:
    """Prix par unité d'une livraison saisie (à chiffrer ou à corriger) ; recalcule les tarifs dérivés."""
    price = _check_price(unit_price)
    delivery = _delivery_or_error(conn, delivery_id)
    _x(conn, "UPDATE storage_delivery SET unit_price = %s, priced_by = %s, priced_at = now(), origin = 'manual' WHERE delivery_id = %s",
       (price, user_id, delivery_id))
    rebuild_fill_tariffs(conn, delivery["entity_code"], delivery["resource_code"])
    return _delivery_or_error(conn, delivery_id)


def delete_delivery(conn, delivery_id: int) -> dict:
    """Supprime une livraison saisie par erreur : sa mesure et ses tarifs disparaissent. Retourne la ligne supprimée."""
    delivery = _delivery_or_error(conn, delivery_id)
    _x(conn, "DELETE FROM storage_delivery WHERE delivery_id = %s", (delivery_id,))
    _write_delivery_measurement(conn, delivery["entity_code"], delivery["resource_code"], floor_hour(delivery["ts"]))
    rebuild_fill_tariffs(conn, delivery["entity_code"], delivery["resource_code"])
    return delivery


def list_deliveries(conn, status: str | None = None, entity: str | None = None, limit: int = 200, delivery_id: int | None = None) -> list[dict]:
    """Livraisons saisies (la plus récente d'abord). `status` : pending (sans prix) | priced."""
    return _q(conn, """SELECT d.delivery_id, d.entity_code, e.name AS entity_name, d.resource_code, d.ts, d.quantity, d.unit_price::float AS unit_price,
                              d.priced_at, u.display_name AS priced_by, d.origin, d.created_at, c.display_name AS created_by
                       FROM storage_delivery d JOIN entity e ON e.code = d.entity_code
                            LEFT JOIN app_user u ON u.id = d.priced_by LEFT JOIN app_user c ON c.id = d.created_by
                       WHERE (%(s)s::text IS NULL OR (%(s)s = 'pending') = (d.unit_price IS NULL)) AND (%(e)s::text IS NULL OR d.entity_code = %(e)s)
                         AND (%(i)s::int IS NULL OR d.delivery_id = %(i)s)
                       ORDER BY d.ts DESC LIMIT %(n)s""", {"s": status, "e": entity, "n": limit, "i": delivery_id})


# ============================================================================ relevés de jauge
def add_gauge(conn, entity: str, resource: str, ts: dt.datetime, level: float, user_id: int | None = None, *,
              origin: str = "manual", now: dt.datetime | None = None) -> dict:
    """Enregistre un relevé de jauge (niveau lu à la main) d'un stock livré : il recale le niveau déduit. Sur un stock AVEC capteur il sert quand le
    capteur est muet ou n'a jamais parlé (les heures relevées par le capteur gardent le niveau du capteur).

    Refus : `not_a_delivered_stock`, `invalid_level`, `level_above_capacity`, `future_instant`, `gauge_exists`.
    """
    mode = level_mode(conn, entity, resource)
    if mode is None or refill_flow_id(conn, entity, resource) is None:
        raise StorageError("not_a_delivered_stock")
    if not isinstance(level, (int, float)) or isinstance(level, bool) or not math.isfinite(level) or level < 0 or level > MAX_QUANTITY:
        raise StorageError("invalid_level")
    capacity = capacity_of(conn, entity, resource)
    if capacity and level > float(capacity) * GAUGE_CAPACITY_TOLERANCE:
        raise StorageError("level_above_capacity")
    ts = ts.astimezone(UTC).replace(second=0, microsecond=0)
    if ts > (now or dt.datetime.now(UTC)) + FUTURE_TOLERANCE:
        raise StorageError("future_instant")
    if _one(conn, "SELECT 1 AS x FROM storage_gauge WHERE entity_code = %s AND resource_code = %s AND ts = %s", (entity, resource, ts)):
        raise StorageError("gauge_exists")
    row = _one(conn, """INSERT INTO storage_gauge (entity_code, resource_code, ts, level, origin, created_by) VALUES (%s, %s, %s, %s, %s, %s)
                        RETURNING gauge_id""", (entity, resource, ts, float(level), origin, user_id))
    # le niveau déduit change : les prix moyens pondérés (niveau avant livraison) aussi
    rebuild_fill_tariffs(conn, entity, resource)
    return _one(conn, "SELECT * FROM storage_gauge WHERE gauge_id = %s", (row["gauge_id"],))


def delete_gauge(conn, gauge_id: int) -> dict:
    row = _one(conn, "SELECT * FROM storage_gauge WHERE gauge_id = %s", (gauge_id,))
    if row is None:
        raise StorageError("unknown_gauge")
    _x(conn, "DELETE FROM storage_gauge WHERE gauge_id = %s", (gauge_id,))
    rebuild_fill_tariffs(conn, row["entity_code"], row["resource_code"])
    return row


def list_gauges(conn, entity: str | None = None, limit: int = 200, gauge_id: int | None = None) -> list[dict]:
    return _q(conn, """SELECT g.gauge_id, g.entity_code, e.name AS entity_name, g.resource_code, g.ts, g.level, g.origin, g.created_at, c.display_name AS created_by
                       FROM storage_gauge g JOIN entity e ON e.code = g.entity_code LEFT JOIN app_user c ON c.id = g.created_by
                       WHERE (%(e)s::text IS NULL OR g.entity_code = %(e)s) AND (%(i)s::int IS NULL OR g.gauge_id = %(i)s)
                       ORDER BY g.ts DESC LIMIT %(n)s""", {"e": entity, "n": limit, "i": gauge_id})


# ============================================================================ état d'un stock (panneau de détail)
def stock_state(conn, entity: str, resource: str) -> dict:
    """Ce qu'il faut pour décrire la façon dont le niveau d'un stock est connu : mode, capteur déclaré, dernier relevé de jauge, dernière livraison."""
    mode = level_mode(conn, entity, resource)
    sensor = level_sensor(conn, entity, resource)
    last_gauge = _one(conn, "SELECT ts, level FROM storage_gauge WHERE entity_code = %s AND resource_code = %s ORDER BY ts DESC LIMIT 1", (entity, resource))
    last_delivery = _one(conn, """SELECT ts, quantity, 'delivery' AS kind FROM storage_delivery WHERE entity_code = %s AND resource_code = %s
                                  UNION ALL SELECT ts, quantity, 'refill' FROM storage_refill WHERE entity_code = %s AND resource_code = %s AND status <> 'dismissed'
                                  ORDER BY ts DESC LIMIT 1""", (entity, resource, entity, resource))
    return {"mode": mode, "capacity": capacity_of(conn, entity, resource), "sensor": sensor, "last_gauge": last_gauge,
            "last_delivery": last_delivery, "delivered": refill_flow_id(conn, entity, resource) is not None,
            "sensor_state": sensor_level_state(conn, entity, resource) if mode == "sensor" else None}


SENSOR_SILENT_AFTER = dt.timedelta(hours=3)               # niveau muet : aucun relevé depuis 3 h (même délai que l'état des capteurs de niveau)


def sensor_level_state(conn, entity: str, resource: str, now: dt.datetime | None = None) -> str:
    """État du capteur de niveau d'un stock : `never` (aucun relevé reçu), `silent`, sinon `ok`. Même règle que la liste des capteurs (`ingest.sensor_state`) :
    muet quand la dernière LECTURE dépasse la durée de silence acceptée du capteur (`max_gap_minutes`, 3 h au moins)."""
    raw = _one(conn, """SELECT max(x.ts) AS ts, max(s.max_gap_minutes) AS gap FROM sensor s JOIN sensor_reading x ON x.sensor_id = s.sensor_id
                        WHERE s.flow_id IS NULL AND s.entity_code = %s AND s.resource_code = %s AND s.status <> 'removed'""", (entity, resource))
    if raw["ts"] is not None:
        limit = max(SENSOR_SILENT_AFTER, dt.timedelta(minutes=raw["gap"] or 0))
        return "silent" if (now or dt.datetime.now(UTC)) - raw["ts"] > limit else "ok"
    row = _one(conn, "SELECT max(ts) AS ts, count(*) AS n FROM storage_reading WHERE entity_code = %s AND resource_code = %s", (entity, resource))
    if not row["n"] or row["ts"] is None:
        return "never"
    return "silent" if (now or dt.datetime.now(UTC)) - (row["ts"] + HOUR) > SENSOR_SILENT_AFTER else "ok"

