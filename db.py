"""SQLite databáza: hľadania, termíny, lety a vývoj cien."""
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime

DATA_DIR = os.environ.get("LETENKY_DATA") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
_write_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS searches (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, params TEXT NOT NULL,
  status TEXT NOT NULL, error TEXT, created_at TEXT NOT NULL, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS days (
  search_id INTEGER NOT NULL REFERENCES searches(id) ON DELETE CASCADE,
  dep TEXT NOT NULL, ret TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending', fetched_at TEXT,
  PRIMARY KEY (search_id, dep)
);
CREATE TABLE IF NOT EXISTS flights (
  id INTEGER PRIMARY KEY,
  search_id INTEGER NOT NULL REFERENCES searches(id) ON DELETE CASCADE,
  dep TEXT NOT NULL, ret TEXT NOT NULL,
  source TEXT NOT NULL, manual INTEGER NOT NULL DEFAULT 0, partial INTEGER NOT NULL DEFAULT 0,
  fetched_at TEXT NOT NULL, price REAL NOT NULL, airlines TEXT,
  out_from TEXT, out_to TEXT, out_dep TEXT, out_arr TEXT, out_min INTEGER, out_stops INTEGER, out_via TEXT, out_airlines TEXT,
  in_from TEXT, in_to TEXT, in_dep TEXT, in_arr TEXT, in_min INTEGER, in_stops INTEGER, in_via TEXT, in_airlines TEXT,
  cabin_bags INTEGER, checked_bags INTEGER, url TEXT
);
CREATE INDEX IF NOT EXISTS flights_by_day ON flights (search_id, dep, source);
CREATE TABLE IF NOT EXISTS price_history (
  search_id INTEGER NOT NULL REFERENCES searches(id) ON DELETE CASCADE,
  dep TEXT NOT NULL, source TEXT NOT NULL, price REAL NOT NULL, at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS history_by_day ON price_history (search_id, dep);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

FLIGHT_COLS = ("airlines", "out_from", "out_to", "out_dep", "out_arr", "out_min", "out_stops", "out_via", "out_airlines",
               "in_from", "in_to", "in_dep", "in_arr", "in_min", "in_stops", "in_via", "in_airlines",
               "cabin_bags", "checked_bags", "url")


def now():
    return datetime.now().replace(microsecond=0).isoformat()


@contextmanager
def connect(write=False):
    os.makedirs(DATA_DIR, exist_ok=True)
    if write:
        _write_lock.acquire()
    con = None
    try:
        con = sqlite3.connect(os.path.join(DATA_DIR, "letenky.db"), timeout=15)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        with con:
            yield con
    finally:
        if con is not None:
            con.close()
        if write:
            _write_lock.release()


def init():
    with connect(write=True) as con:
        con.execute("PRAGMA journal_mode = WAL")
        con.executescript(SCHEMA)


def stop_interrupted():
    """Hľadanie, ktoré bežalo pri vypnutí appky, sa dá dokončiť tlačidlom."""
    with connect(write=True) as con:
        con.execute("UPDATE searches SET status = 'stopped' WHERE status = 'running'")


def create_search(name, params, days):
    with connect(write=True) as con:
        cur = con.execute("INSERT INTO searches (name, params, status, created_at) VALUES (?, ?, 'queued', ?)",
                          (name, json.dumps(params, ensure_ascii=False), now()))
        con.executemany("INSERT INTO days (search_id, dep, ret) VALUES (?, ?, ?)",
                        [(cur.lastrowid, d, r) for d, r in days])
        return cur.lastrowid


def _search_row(row):
    out = dict(row)
    out["params"] = json.loads(out["params"])
    return out


def list_searches():
    with connect() as con:
        rows = con.execute("""
            SELECT s.*, (SELECT COUNT(*) FROM days d WHERE d.search_id = s.id) AS total,
                   (SELECT COUNT(*) FROM days d WHERE d.search_id = s.id AND d.status != 'pending') AS done
            FROM searches s ORDER BY s.id DESC""").fetchall()
    return [_search_row(r) for r in rows]


def lowest_by_airports():
    with connect() as con:
        return con.execute("SELECT search_id, out_to, in_from, MIN(price) AS price FROM flights GROUP BY search_id, out_to, in_from").fetchall()


def get_search(search_id):
    with connect() as con:
        row = con.execute("SELECT * FROM searches WHERE id = ?", (search_id,)).fetchone()
        if row is None:
            return None
        out = _search_row(row)
        out["days"] = [dict(r) for r in con.execute(
            "SELECT dep, ret, status, fetched_at FROM days WHERE search_id = ? ORDER BY dep", (search_id,))]
    return out


def get_flights(search_id):
    with connect() as con:
        return [dict(r) for r in con.execute(
            "SELECT * FROM flights WHERE search_id = ? ORDER BY price, id", (search_id,))]


def get_history(search_id, dep):
    with connect() as con:
        return [dict(r) for r in con.execute(
            "SELECT source, price, at FROM price_history WHERE search_id = ? AND dep = ? ORDER BY at", (search_id, dep))]


def set_status(search_id, status, error=None, only_from=None):
    """Zmení stav. only_from zabráni prepísať stav, ktorý medzitým zmenil používateľ."""
    sql, args = "UPDATE searches SET status = ?, error = ?, updated_at = ? WHERE id = ?", [status, error, now(), search_id]
    if only_from:
        sql += " AND status IN (%s)" % ",".join("?" * len(only_from))
        args += list(only_from)
    with connect(write=True) as con:
        return con.execute(sql, args).rowcount > 0


def get_status(search_id):
    with connect() as con:
        row = con.execute("SELECT status FROM searches WHERE id = ?", (search_id,)).fetchone()
    return row["status"] if row else None


def reset_days(search_id, statuses):
    with connect(write=True) as con:
        return con.execute("UPDATE days SET status = 'pending' WHERE search_id = ? AND status IN (%s)"
                           % ",".join("?" * len(statuses)), [search_id] + list(statuses)).rowcount


def set_day(search_id, dep, status):
    with connect(write=True) as con:
        con.execute("UPDATE days SET status = ?, fetched_at = ? WHERE search_id = ? AND dep = ?",
                    (status, now(), search_id, dep))


def next_queued():
    with connect() as con:
        row = con.execute("SELECT id FROM searches WHERE status = 'queued' ORDER BY COALESCE(updated_at, created_at), id LIMIT 1").fetchone()
    return row["id"] if row else None


def save_flights(search_id, dep, ret, source, flights, manual=False, partial=False, lowest=None):
    """Nahradí lety daného zdroja pre termín a najnižšiu cenu pripíše do vývoja."""
    at = now()
    with connect(write=True) as con:
        if con.execute("SELECT 1 FROM searches WHERE id = ?", (search_id,)).fetchone() is None:
            return
        con.execute("DELETE FROM flights WHERE search_id = ? AND dep = ? AND source = ?", (search_id, dep, source))
        cols = ("search_id", "dep", "ret", "source", "manual", "partial", "fetched_at", "price") + FLIGHT_COLS
        con.executemany(
            "INSERT INTO flights (%s) VALUES (%s)" % (", ".join(cols), ", ".join("?" * len(cols))),
            [(search_id, dep, ret, source, int(manual), int(partial), at, f["price"]) + tuple(f.get(c) for c in FLIGHT_COLS)
             for f in flights])
        if flights:
            con.execute("INSERT INTO price_history VALUES (?, ?, ?, ?, ?)",
                        (search_id, dep, source, lowest or min(f["price"] for f in flights), at))


def get_settings():
    with connect() as con:
        return {r["key"]: json.loads(r["value"]) for r in con.execute("SELECT key, value FROM settings")}


def save_settings(values):
    with connect(write=True) as con:
        con.executemany("INSERT OR REPLACE INTO settings VALUES (?, ?)", [(k, json.dumps(v)) for k, v in values.items()])


def delete_search(search_id):
    with connect(write=True) as con:
        con.execute("DELETE FROM searches WHERE id = ?", (search_id,))
