"""Petites requêtes partagées par les modules : lignes en dictionnaires, une ligne, exécution, heure pleine."""
import datetime as dt

from psycopg.rows import dict_row


def query(conn, sql, params=None) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall() if cur.description else []


def query_one(conn, sql, params=None) -> dict | None:
    rows = query(conn, sql, params)
    return rows[0] if rows else None


def execute(conn, sql, params=None) -> None:
    with conn.cursor() as cur:
        cur.execute(sql, params)


def floor_hour(ts: dt.datetime) -> dt.datetime:
    return ts.astimezone(dt.timezone.utc).replace(minute=0, second=0, microsecond=0)
