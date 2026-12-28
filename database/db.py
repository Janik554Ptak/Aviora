"""SQLite databáza: hľadania, požiadavky na Kiwi, lety, vývoj cien, obľúbené a strážené trasy."""
import hashlib
import json
import logging
import os
import re
import sqlite3
import sys
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime, timedelta

# Nainštalovaná appka má údaje v profile používateľa, aby prežili aktualizáciu aj odinštalovanie.
DATA_DIR = os.environ.get("LETENKY_DATA") or (os.path.join(os.environ["LOCALAPPDATA"], "Aviora") if getattr(sys, "frozen", False)
                                              else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"))
_write_lock = threading.RLock()
_kept = []  # spojenie, ktoré ostáva otvorené, kým appka beží

# searches.turn: kedy človek hľadanie naposledy chcel. Kto ho má najvyššie, ide prvý.
# owner: účet, ku ktorému riadok patrí, prázdny je bez účtu. Ukazujú sa iba riadky toho, kto je prihlásený.
# jobs: jedna požiadavka na Kiwi. ret_to je vyplnené len pri rýchlom prechode (rough), ktorý berie viac návratov naraz.
# Pri hľadaní „Kamkoľvek“ (rough 2) je v origin krajina príletu a dep a ret sú hranice celého obdobia. Cesta iba tam má ret rovnaké ako dep.
# Pri presných dátumoch zisťuje rough 3 ceny okolitých dní, tie sú v tabuľke around. Prázdna cena znamená, že v tie dni nič neletí.
# splits: najlacnejšie rozdelenie skupiny v jednom termíne (flights/split.py). whole je cena pre všetkých spolu, total po rozdelení, parts sú časti aj s letmi. status: pending, ok (ušetrí sa), none (neušetrí sa) alebo error.
# rough 4 je druhá kontrola: či v ten deň odletu nie je niečo ešte lacnejšie. Ide nakoniec a jedna platí pre všetky dĺžky pobytu, ret a ret_to je najskorší a najneskorší návrat.
# rough 5 sú otázky na presné hodiny (flights/hours.py), keď si ich človek zapne. Idú až po druhej kontrole a tiež po dňoch odletu.
# rough 6 hľadá rozbité lety (flights/jaw.py), jedna požiadavka na deň odletu zo všetkých miest naraz. Ide úplne nakoniec.
# jaws: rozbité lety, z každého dňa odletu a dvojice miest (route) najlacnejší. flight je let z Kiwi, sky to, čo o tej istej trase povedal Skyscanner.
# flights.usual: let, ktorý Kiwi na bežnú otázku zamlčalo, a najnižšia cena, ktorú v tie dni ukázalo namiesto neho.
SCHEMA = """
CREATE TABLE IF NOT EXISTS searches (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, params TEXT NOT NULL,
  status TEXT NOT NULL, error TEXT, created_at TEXT NOT NULL, updated_at TEXT, turn REAL NOT NULL DEFAULT 0,
  owner TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS jobs (
  search_id INTEGER NOT NULL REFERENCES searches(id) ON DELETE CASCADE,
  dep TEXT NOT NULL, ret TEXT NOT NULL, ret_to TEXT, origin TEXT NOT NULL,
  rough INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'pending', fetched_at TEXT,
  PRIMARY KEY (search_id, dep, ret, origin, rough)
);
CREATE TABLE IF NOT EXISTS flights (
  id INTEGER PRIMARY KEY,
  search_id INTEGER NOT NULL REFERENCES searches(id) ON DELETE CASCADE,
  dep TEXT NOT NULL, ret TEXT NOT NULL, origin TEXT,
  source TEXT NOT NULL, manual INTEGER NOT NULL DEFAULT 0, partial INTEGER NOT NULL DEFAULT 0, rough INTEGER NOT NULL DEFAULT 0,
  fetched_at TEXT NOT NULL, price REAL NOT NULL, airlines TEXT,
  out_from TEXT, out_to TEXT, out_dep TEXT, out_arr TEXT, out_min INTEGER, out_stops INTEGER, out_via TEXT, out_airlines TEXT,
  in_from TEXT, in_to TEXT, in_dep TEXT, in_arr TEXT, in_min INTEGER, in_stops INTEGER, in_via TEXT, in_airlines TEXT,
  cabin_bags INTEGER, checked_bags INTEGER, url TEXT, usual REAL
);
CREATE INDEX IF NOT EXISTS flights_by_day ON flights (search_id, dep, source);
CREATE TABLE IF NOT EXISTS price_history (
  search_id INTEGER NOT NULL REFERENCES searches(id) ON DELETE CASCADE,
  dep TEXT NOT NULL, ret TEXT, origin TEXT, source TEXT NOT NULL, price REAL NOT NULL, at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS history_by_day ON price_history (search_id, dep);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS favorites (
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, params TEXT NOT NULL, dep TEXT NOT NULL, ret TEXT NOT NULL,
  flight TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', target REAL,
  status TEXT NOT NULL DEFAULT 'idle', error TEXT, checked_at TEXT, owner TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS favorite_prices (
  id INTEGER PRIMARY KEY, favorite_id INTEGER NOT NULL REFERENCES favorites(id) ON DELETE CASCADE,
  at TEXT NOT NULL, source TEXT NOT NULL, price REAL, lowest REAL, lowest_flight TEXT
);
CREATE TABLE IF NOT EXISTS routes (
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, params TEXT NOT NULL, target REAL NOT NULL,
  status TEXT NOT NULL DEFAULT 'idle', error TEXT, checked_at TEXT, sky TEXT, owner TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS route_prices (
  id INTEGER PRIMARY KEY, route_id INTEGER NOT NULL REFERENCES routes(id) ON DELETE CASCADE,
  at TEXT NOT NULL, price REAL, flight TEXT
);
CREATE TABLE IF NOT EXISTS day_prices (
  key TEXT NOT NULL, dep TEXT NOT NULL, price REAL, exact INTEGER NOT NULL, at TEXT NOT NULL, PRIMARY KEY (key, dep)
);
CREATE TABLE IF NOT EXISTS rides (key TEXT PRIMARY KEY, at TEXT NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cloud (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, local_id INTEGER NOT NULL, owner TEXT NOT NULL, born TEXT NOT NULL, mark TEXT NOT NULL, remote_at TEXT NOT NULL, UNIQUE (kind, local_id)
);
CREATE TABLE IF NOT EXISTS around (
  search_id INTEGER NOT NULL REFERENCES searches(id) ON DELETE CASCADE,
  dep TEXT NOT NULL, ret TEXT NOT NULL, price REAL, PRIMARY KEY (search_id, dep, ret)
);
CREATE TABLE IF NOT EXISTS splits (
  id INTEGER PRIMARY KEY, search_id INTEGER NOT NULL REFERENCES searches(id) ON DELETE CASCADE,
  dep TEXT NOT NULL, ret TEXT NOT NULL, origin TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending', at TEXT, whole REAL, total REAL, parts TEXT, UNIQUE (search_id, dep, ret, origin)
);
CREATE TABLE IF NOT EXISTS jaws (
  id INTEGER PRIMARY KEY, search_id INTEGER NOT NULL REFERENCES searches(id) ON DELETE CASCADE,
  dep TEXT NOT NULL, ret TEXT NOT NULL, origin TEXT NOT NULL, route TEXT NOT NULL,
  at TEXT NOT NULL, flight TEXT NOT NULL, sky TEXT, UNIQUE (search_id, dep, route)
);
"""

FLIGHT_COLS = ("airlines", "out_from", "out_to", "out_dep", "out_arr", "out_min", "out_stops", "out_via", "out_airlines",
               "in_from", "in_to", "in_dep", "in_arr", "in_min", "in_stops", "in_via", "in_airlines",
               "cabin_bags", "checked_bags", "url", "usual")


PATHS = ("out_path", "in_path")  # jednotlivé lety cesty s prestupom, ukladajú sa iba k obľúbenému letu
FLIGHT_KEY = ("out_dep", "out_arr", "in_dep", "in_arr", "out_from", "out_to", "in_from", "in_to")  # podľa čoho sa spozná ten istý let
ME = "COALESCE((SELECT json_extract(value, '$.id') FROM settings WHERE key = 'account'), '')"  # kto je prihlásený
MINE = "owner = " + ME
VIA = "(COALESCE(out_stops, 1) + COALESCE(in_stops, 0) > 0)"  # let s prestupom, alebo ručne zapísaná cena


def now():
    return datetime.now().replace(microsecond=0).isoformat()


def today():
    return now()[:10]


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


def keep_open():
    """Nechá jedno spojenie otvorené, kým appka beží. Po zatvorení posledného totiž SQLite uprace a zmaže pomocné súbory
    a ďalšia otázka ich zakladá znova, čím každý zápis trvá asi trikrát dlhšie (vlastné meranie)."""
    con = sqlite3.connect(os.path.join(DATA_DIR, "letenky.db"), timeout=15, check_same_thread=False)
    con.execute("SELECT 1 FROM settings LIMIT 1").fetchall()  # súbory otvorí až prvé čítanie
    _kept[:] = [con]


def shrink(least=5e6):
    """Po zmazaných hľadaniach ostáva v súbore prázdne miesto. Keď ho je aspoň štvrtina, súbor sa prepíše bez neho, údaje sa nemenia."""
    with connect(write=True) as con:
        page, pages, free = (con.execute("PRAGMA " + name).fetchone()[0] for name in ("page_size", "page_count", "freelist_count"))
        if free * page < least or free * 4 < pages:
            return False
        con.execute("VACUUM")
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return True


def searching():
    """Či niečo prihláseného človeka čaká na hľadanie alebo sa hľadá."""
    with connect() as con:
        return con.execute("SELECT 1 FROM searches WHERE status IN ('queued', 'running') AND " + MINE).fetchone() is not None


class Damaged(Exception):
    """Súbor databázy je poškodený."""


def init():
    try:
        _prepare()
    except (sqlite3.DatabaseError, Damaged) as e:
        if isinstance(e, sqlite3.Error) and getattr(e, "sqlite_errorcode", 0) & 0xFF not in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
            raise  # plný disk či zamknutý súbor nie je poškodenie
        logging.exception("Databáza je poškodená, zakladá sa nová")
        _repair()


def _prepare():
    with connect(write=True) as con:
        con.execute("PRAGMA journal_mode = WAL")
        con.executescript(SCHEMA)
        _upgrade(con)
        # do 2.5.0 ostávali pri hľadaní „iba s prestupom“ aj priame lety z rýchleho prechodu
        con.execute("DELETE FROM flights WHERE source = 'kiwi' AND out_stops = 0 AND COALESCE(in_stops, 0) = 0 AND search_id IN (SELECT id FROM searches WHERE params LIKE '%\"kinds\": \"via\"%')")
        if con.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
            raise Damaged


def _repair():
    """Poškodený súbor odloží bokom, založí nový a presunie doň všetko, čo sa ešte dá prečítať."""
    path, aside = os.path.join(DATA_DIR, "letenky.db"), os.path.join(DATA_DIR, "letenky-poskodena-%s.db" % datetime.now().strftime("%Y%m%d-%H%M%S"))
    for tail in ("", "-wal", "-shm"):
        if os.path.exists(path + tail):
            _move(path + tail, aside + tail)
    _prepare()
    with closing(sqlite3.connect(aside)) as old, connect(write=True) as con:
        con.execute("PRAGMA foreign_keys = OFF")
        for table in [r["name"] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]:
            try:
                _rescue(old, con, table)
            except sqlite3.DatabaseError as e:  # zvyšok tabuľky sa prečítať nedá
                logging.warning("Tabuľka %s je zachránená iba sčasti: %s", table, e)
        for table, row, *_ in con.execute("PRAGMA foreign_key_check").fetchall():  # lety bez hľadania, ku ktorému patrili
            con.execute("DELETE FROM %s WHERE rowid = ?" % table, (row,))
        try:
            if "owner" not in {r[1] for r in old.execute("PRAGMA table_info(searches)")}:
                _give_owners(con)
        except sqlite3.DatabaseError as e:
            logging.warning("Majitelia riadkov sa nedajú zistiť: %s", e)
    save_settings({"repaired": True})


def _move(path, target):
    """Appka pri hodinách, ktorá sa práve zatvára, môže súbor ešte chvíľu držať."""
    for left in range(20, -1, -1):
        try:
            return os.replace(path, target)
        except PermissionError:
            if not left:
                raise
            time.sleep(.25)


def _rescue(old, con, table):
    ours = {r["name"] for r in con.execute("PRAGMA table_info(%s)" % table)}
    columns = [r[1] for r in old.execute("PRAGMA table_info(%s)" % table) if r[1] in ours]
    if not columns:
        return
    for row in old.execute("SELECT %s FROM %s" % (", ".join(columns), table)):
        try:
            for name, value in zip(columns, row):
                if value is not None and name in ("params", "flight", "lowest_flight", "data", "value", "sky"):
                    json.loads(value)
            con.execute("INSERT OR IGNORE INTO %s (%s) VALUES (%s)" % (table, ", ".join(columns), ", ".join("?" * len(columns))), row)
        except (ValueError, TypeError):
            pass  # poškodený riadok


def _upgrade(con):
    """Stĺpce, ktoré v databáze zo staršej verzie chýbajú."""
    owner, added = "TEXT NOT NULL DEFAULT ''", set()
    for table, column, kind in (("flights", "rough", "INTEGER NOT NULL DEFAULT 0"), ("flights", "usual", "REAL"), ("searches", "turn", "REAL NOT NULL DEFAULT 0"), ("routes", "sky", "TEXT"),
                                ("searches", "owner", owner), ("favorites", "owner", owner), ("routes", "owner", owner)):
        if column not in {r["name"] for r in con.execute("PRAGMA table_info(%s)" % table)}:
            con.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, column, kind))
            added.add(column)
    if "owner" in added:
        _give_owners(con)


def _give_owners(con):
    """Riadky z verzie, ktorá majiteľa nepoznala: poslané do účtu patria jemu, ostatné tomu, kto je prihlásený."""
    for kind, (table, _, _) in CLOUD.items():
        con.execute("UPDATE {0} SET owner = COALESCE((SELECT c.owner FROM cloud c WHERE c.kind = ? AND c.local_id = {0}.id AND c.born = {0}.created_at), {1})".format(table, ME), (kind,))


def wipe_owner(owner):
    """Odstráni z počítača všetko, čo patrí k účtu."""
    with connect(write=True) as con:
        for table, _, _ in CLOUD.values():
            con.execute("DELETE FROM %s WHERE owner = ?" % table, (owner,))
        con.execute("DELETE FROM cloud WHERE owner = ?", (owner,))


def pause_running():
    """Prihlásil sa niekto iný. Hľadanie, ktoré beží, počká, kým sa jeho majiteľ vráti."""
    with connect(write=True) as con:
        con.execute("UPDATE searches SET status = 'queued' WHERE status = 'running'")


def resume_interrupted():
    """Hľadanie, ktoré bežalo pri vypnutí appky, pokračuje samo. Kontrola obľúbeného sa zopakuje."""
    with connect(write=True) as con:
        con.execute("UPDATE searches SET status = 'queued' WHERE status = 'running'")
        con.execute("UPDATE favorites SET status = 'queued' WHERE status = 'running'")
        con.execute("UPDATE routes SET status = 'queued' WHERE status = 'running'")


# ---------- hľadania ----------
def create_search(name, params, jobs):
    """jobs: zoznam (dep, ret, ret_to, origin, rough)"""
    with connect(write=True) as con:
        cur = con.execute("INSERT INTO searches (name, params, status, created_at, owner) VALUES (?, ?, 'queued', ?, %s)" % ME,
                          (name, json.dumps(params, ensure_ascii=False), now()))
        con.executemany("INSERT INTO jobs (search_id, dep, ret, ret_to, origin, rough) VALUES (?, ?, ?, ?, ?, ?)",
                        [(cur.lastrowid,) + tuple(j) for j in jobs])
        return cur.lastrowid


def add_checks(search_id, kind=4):
    """Naplánuje druhú kontrolu každého dňa a miesta odletu, s kind 5 otázky na presné hodiny. Čo už naplánované je, ostane."""
    with connect(write=True) as con:
        con.execute("""INSERT OR IGNORE INTO jobs (search_id, dep, ret, ret_to, origin, rough)
                       SELECT search_id, dep, MIN(ret), NULLIF(MAX(ret), MIN(ret)), origin, ? FROM jobs WHERE search_id = ? AND NOT rough GROUP BY dep, origin""", (kind, search_id))


def add_jaw_jobs(search_id, origins):
    """Naplánuje hľadanie rozbitých letov: jedna požiadavka na deň odletu, platí pre všetky miesta odletu a dĺžky pobytu."""
    with connect(write=True) as con:
        con.execute("""INSERT OR IGNORE INTO jobs (search_id, dep, ret, ret_to, origin, rough)
                       SELECT search_id, dep, MIN(ret), NULLIF(MAX(ret), MIN(ret)), ?, 6 FROM jobs WHERE search_id = ? AND NOT rough GROUP BY dep""", (origins, search_id))


def _search_row(row):
    out = dict(row)
    out["params"] = json.loads(out["params"])
    return out


COUNTS = """(SELECT COUNT(*) FROM jobs j WHERE j.search_id = s.id) AS total,
            (SELECT COUNT(*) FROM jobs j WHERE j.search_id = s.id AND j.status NOT IN ('pending', 'again')) AS done,
            (SELECT COUNT(*) FROM jobs j WHERE j.search_id = s.id AND j.status = 'error') AS failed,
            (SELECT COUNT(*) FROM jobs j WHERE j.search_id = s.id AND j.rough IN (1, 2) AND j.status = 'pending') AS rough_left,
            (SELECT COUNT(*) FROM jobs j WHERE j.search_id = s.id AND j.rough IN (4, 5, 6)) AS check_total,
            (SELECT COUNT(*) FROM jobs j WHERE j.search_id = s.id AND j.rough IN (4, 5, 6) AND j.status IN ('pending', 'again')) AS check_left,
            (SELECT COUNT(*) FROM jobs j WHERE j.search_id = s.id AND j.rough IN (4, 5, 6) AND j.status = 'error') AS check_failed,
            (SELECT COUNT(*) FROM jobs j WHERE j.search_id = s.id AND j.rough = 5 AND j.status = 'pending') AS hours_left,
            (SELECT COUNT(*) FROM jobs j WHERE j.search_id = s.id AND j.rough = 6) AS jaw_total,
            (SELECT COUNT(*) FROM jobs j WHERE j.search_id = s.id AND j.rough = 6 AND j.status IN ('pending', 'again')) AS jaw_left,
            (SELECT MAX(fetched_at) FROM jobs j WHERE j.search_id = s.id) AS loaded_at"""


def list_searches():
    with connect() as con:
        rows = con.execute("SELECT s.*, %s FROM searches s WHERE %s ORDER BY s.id DESC" % (COUNTS, MINE)).fetchall()
    return [_search_row(r) for r in rows]


def lowest_by_airports(only=None):
    """Najnižšie ceny hľadaní podľa letísk. only: čísla hľadaní, o ktoré ide."""
    some = "" if only is None else " AND search_id IN (%s)" % ",".join("?" * len(only))
    with connect() as con:
        return con.execute("""SELECT search_id, out_from, out_to, in_from, in_to, MIN(price) AS price FROM flights WHERE dep >= ?%s
                              GROUP BY search_id, out_from, out_to, in_from, in_to""" % some, (today(), *(only or ()))).fetchall()


def get_search(search_id):
    with connect() as con:
        row = con.execute("SELECT s.*, %s FROM searches s WHERE s.id = ? AND %s" % (COUNTS, MINE), (search_id,)).fetchone()
        if row is None:
            return None
        out = _search_row(row)
        # Termín je chybný alebo prázdny, až keď je taká každá jeho požiadavka.
        out["days"] = [dict(r) for r in con.execute("""
            SELECT dep, MIN(ret) AS ret, MAX(fetched_at) AS fetched_at,
                   CASE WHEN SUM(status = 'ok') THEN 'ok' WHEN SUM(status IN ('pending', 'again')) THEN 'pending' WHEN SUM(status = 'empty') THEN 'empty' WHEN SUM(status = 'past') THEN 'past' ELSE 'error' END AS status
            FROM jobs WHERE search_id = ? AND rough NOT IN (3, 4, 5, 6) GROUP BY dep ORDER BY dep""", (search_id,))]
    return out


def get_flights(search_id):
    with connect() as con:
        return [dict(r) for r in con.execute(
            "SELECT * FROM flights WHERE search_id = ? ORDER BY price, out_min IS NULL, out_min + COALESCE(in_min, 0), id", (search_id,))]


def exact_flights(search_id, dep, origin, ret=None):
    """Lety Kiwi z presných otázok na jeden deň odletu."""
    with connect() as con:
        return [dict(r) for r in con.execute("SELECT * FROM flights WHERE search_id = ? AND dep = ? AND origin = ? AND source = 'kiwi' AND NOT rough AND ret = COALESCE(?, ret)", (search_id, dep, origin, ret))]


def get_flight(flight_id):
    with connect() as con:
        row = con.execute("SELECT * FROM flights WHERE id = ?", (flight_id,)).fetchone()
    return dict(row) if row else None


def get_history(search_id, dep, ret, origin):
    with connect() as con:
        return [dict(r) for r in con.execute(
            "SELECT source, price, at FROM price_history WHERE search_id = ? AND dep = ? AND ret = ? AND origin = ? ORDER BY at",
            (search_id, dep, ret, origin))]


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


def next_jobs(search_id, count, stay=None):
    """Najprv rýchly prechod, potom presné ceny od najsľubnejších termínov, okolité dni, overenie prázdnych (again), druhá kontrola, presné hodiny a nakoniec rozbité lety. Časti sa nemiešajú.
    Druhá kontrola čaká na presné ceny toho istého dňa, rozbité lety na ceny zo všetkých miest odletu. Keď sa nepodarili, ostane na dokončenie s nimi.

    stay: táto dĺžka pobytu má prednosť pred ostatnými."""
    with connect() as con:
        rows = con.execute("""
            SELECT j.* FROM jobs j
            LEFT JOIN (SELECT dep, MIN(price) AS low FROM flights WHERE search_id = :id AND source = 'kiwi' GROUP BY dep) f ON f.dep = j.dep
            WHERE j.search_id = :id AND j.status IN ('pending', 'again')
              AND NOT (j.rough IN (4, 5, 6) AND EXISTS (SELECT 1 FROM jobs e WHERE e.search_id = :id AND e.dep = j.dep AND (j.rough = 6 OR e.origin = j.origin) AND NOT e.rough AND e.status IN ('pending', 'again', 'error')))
            ORDER BY CASE WHEN j.rough IN (4, 5, 6) THEN j.rough ELSE 0 END, j.status = 'again', CASE j.rough WHEN 3 THEN -1 ELSE j.rough END DESC, j.rough = 0 AND :stay IS NOT NULL AND julianday(j.ret) - julianday(j.dep) != :stay, CASE WHEN j.rough IN (0, 4, 5, 6) THEN COALESCE(f.low, 1e9) END, j.dep, j.ret, j.rowid
            LIMIT :count""", {"id": search_id, "count": count, "stay": stay}).fetchall()
    part = lambda r: (r["rough"], r["status"] == "again")
    return [dict(r) for r in rows if part(r) == part(rows[0])]


def days_without_price(search_id):
    """Dni odletu, ktoré ešte čakajú na presnú cenu a nemajú ani odhad."""
    with connect() as con:
        return [r["dep"] for r in con.execute("""SELECT DISTINCT dep FROM jobs WHERE search_id = :id AND NOT rough AND status = 'pending'
                                                 AND dep NOT IN (SELECT dep FROM flights WHERE search_id = :id AND source = 'kiwi') ORDER BY dep""", {"id": search_id})]


def give_up(search_id, origin):
    """Keď sa na trase nenašlo vôbec nič, ostatné prázdne termíny netreba overovať po jednom."""
    with connect(write=True) as con:
        con.execute("""UPDATE jobs SET status = 'empty' WHERE search_id = :id AND origin = :origin AND status = 'again'
                       AND NOT EXISTS (SELECT 1 FROM flights WHERE search_id = :id AND origin = :origin AND source = 'kiwi')""", {"id": search_id, "origin": origin})


def reuse(search_id, older, sure, newer_than):
    """Termíny, ktoré nedávno načítalo hľadanie s rovnakým zadaním, sa prevezmú aj s vývojom ceny. older: najnovšie prvé.

    Čo je novšie než sure, platí. Staršie ceny, najviac po newer_than, sa iba hneď ukážu ako odhad a načítajú sa znova."""
    cols, same = ("dep", "ret", "origin", "source", "manual", "partial", "rough", "fetched_at", "price") + FLIGHT_COLS, "WHERE search_id = ? AND dep = ? AND ret = ? AND origin = ?"
    ready = "WHERE n.search_id = ? AND o.search_id = ? AND n.status = 'pending' AND o.status IN ('ok', 'empty') AND o.fetched_at > ?"
    day = lambda j: (j["dep"], j["ret"], j["origin"])
    with connect(write=True) as con:
        def copy(old, days, rough=False):
            days = [(search_id, old) + d for d in days]
            con.executemany("INSERT INTO flights (search_id, %s) SELECT ?, %s FROM flights %s AND source = 'kiwi' AND NOT rough" % (", ".join(cols), ", ".join("1" if rough and c == "rough" else c for c in cols), same), days)
            con.executemany("INSERT INTO price_history (search_id, dep, ret, origin, source, price, at) SELECT ?, dep, ret, origin, source, price, at FROM price_history %s AND source = 'kiwi'" % same, days)

        def finish(jobs, kind):
            con.executemany("UPDATE jobs SET status = ?, fetched_at = ? %s AND rough = %d" % (same, kind), [(j["status"], j["fetched_at"], search_id) + day(j) for j in jobs])
        exact = "SELECT n.dep, n.ret, n.origin, o.status, o.fetched_at FROM jobs n JOIN jobs o USING (dep, ret, origin) %s AND NOT n.rough AND NOT o.rough" % ready
        for old in older:
            found = con.execute(exact, (search_id, old, sure)).fetchall()
            copy(old, map(day, found))
            finish(found, 0)
            taken = {day(j) for j in found}
            stays = lambda c: con.execute("SELECT dep, ret, origin FROM jobs WHERE search_id = ? AND dep = ? AND origin = ? AND NOT rough", (search_id, c["dep"], c["origin"]))
            for kind in (4, 5):
                checks = con.execute("SELECT n.dep, n.ret, n.origin, o.status, o.fetched_at FROM jobs n JOIN jobs o USING (dep, ret, origin, rough) %s AND n.rough = %d AND n.ret_to IS o.ret_to" % (ready, kind), (search_id, old, sure)).fetchall()
                finish([c for c in checks if all(day(j) in taken for j in stays(c))], kind)  # kontrola platí iba pre ceny, pri ktorých sa robila
        shown = set()
        for old in older:
            found = [d for d in map(day, con.execute(exact, (search_id, old, newer_than))) if d not in shown]
            copy(old, found, rough=True)
            shown.update(found)
        con.execute("""UPDATE jobs SET status = 'ok' WHERE search_id = :id AND rough = 1
                       AND dep NOT IN (SELECT dep FROM jobs j WHERE search_id = :id AND NOT rough AND status = 'pending'
                                       AND NOT EXISTS (SELECT 1 FROM flights f WHERE f.search_id = :id AND f.source = 'kiwi' AND f.dep = j.dep AND f.ret = j.ret AND f.origin = j.origin))""", {"id": search_id})


def skip_past(search_id):
    """Dni, ktoré už prešli, Kiwi odmieta. Pri hľadaní „Kamkoľvek“ je dep iba začiatok obdobia, to sa posunie pri načítaní."""
    with connect(write=True) as con:
        con.execute("UPDATE jobs SET status = 'past' WHERE search_id = ? AND status IN ('pending', 'again') AND dep <= ? AND rough != 2", (search_id, today()))


def reset_jobs(search_id, statuses, with_rough=True):
    with connect(write=True) as con:
        con.execute("UPDATE jobs SET status = 'pending' WHERE search_id = ? AND (dep > ? OR rough = 2) AND status IN (%s)%s"
                    % (",".join("?" * len(statuses)), "" if with_rough else " AND rough != 1"), [search_id, today()] + list(statuses))


def unfinished_days(search_id):
    """Dni odletu, pri ktorých ešte nie je presná cena každej dĺžky pobytu a letiska."""
    with connect() as con:
        return {r["dep"] for r in con.execute("SELECT DISTINCT dep FROM jobs WHERE search_id = ? AND NOT rough AND status NOT IN ('ok', 'empty')", (search_id,))}


def has_all_prices(search_id):
    """Či chýba najviac druhá kontrola, presné hodiny a rozbité lety. Ceny všetkých termínov už sú."""
    with connect() as con:
        return con.execute("SELECT 1 FROM jobs WHERE search_id = ? AND rough NOT IN (1, 4, 5, 6) AND status NOT IN ('ok', 'empty', 'past') LIMIT 1", (search_id,)).fetchone() is None


def checked_days(search_id):
    """Dni odletu, ktoré už prešli druhou kontrolou z každého miesta odletu."""
    with connect() as con:
        return {r["dep"] for r in con.execute("SELECT dep FROM jobs WHERE search_id = ? AND rough = 4 GROUP BY dep HAVING SUM(status != 'ok') = 0", (search_id,))}


def has_exact(search_id):
    """Či už niektorá presná požiadavka prebehla (potom rýchly prechod netreba)."""
    with connect() as con:
        return con.execute("SELECT 1 FROM jobs WHERE search_id = ? AND NOT rough AND status != 'pending' LIMIT 1", (search_id,)).fetchone() is not None


def set_job(job, status):
    with connect(write=True) as con:
        con.execute("UPDATE jobs SET status = ?, fetched_at = ? WHERE search_id = ? AND dep = ? AND ret = ? AND origin = ? AND rough = ?",
                    (status, now(), job["search_id"], job["dep"], job["ret"], job["origin"], job["rough"]))


def next_queued():
    with connect() as con:
        row = con.execute("SELECT id FROM searches WHERE status = 'queued' AND %s ORDER BY turn DESC, id DESC LIMIT 1" % MINE).fetchone()
    return row["id"] if row else None


def start_next():
    """Vyberie hľadanie, ktoré je na rade, a hneď ho označí ako bežiace. Naraz, aby ho medzitým nepredbehlo novšie."""
    with connect(write=True) as con:
        row = con.execute("SELECT id FROM searches WHERE status = 'queued' AND %s ORDER BY turn DESC, id DESC LIMIT 1" % MINE).fetchone()
        if row:
            con.execute("UPDATE searches SET status = 'running', error = NULL, updated_at = ? WHERE id = ?", (now(), row["id"]))
    return row["id"] if row else None


def go_first(search_id):
    """Hľadanie pôjde hneď. To, ktoré práve beží, sa vráti do radu a neskôr pokračuje tam, kde prestalo."""
    with connect(write=True) as con:
        con.execute("UPDATE searches SET turn = ? WHERE id = ?", (time.time(), search_id))
        con.execute("UPDATE searches SET status = 'queued' WHERE status = 'running' AND id != ?", (search_id,))


def _insert_flights(con, search_id, source, flights, manual=False, partial=False, rough=False, at=None):
    cols = ("search_id", "dep", "ret", "origin", "source", "manual", "partial", "rough", "fetched_at", "price") + FLIGHT_COLS
    con.executemany(
        "INSERT INTO flights (%s) VALUES (%s)" % (", ".join(cols), ", ".join("?" * len(cols))),
        [(search_id, f["dep"], f["ret"], f["origin"], source, int(manual), int(partial), int(rough), at or now(), f["price"]) + tuple(f.get(c) for c in FLIGHT_COLS)
         for f in flights])


def save_flights(search_id, dep, ret, origin, source, flights, manual=False, partial=False, lowest=None, only=None):
    """Nahradí lety zdroja pre presný termín a miesto odletu, najnižšiu cenu pripíše do vývoja. only = direct alebo via nahradí len taký druh."""
    at = now()
    with connect(write=True) as con:
        if con.execute("SELECT 1 FROM searches WHERE id = ?", (search_id,)).fetchone() is None:
            return
        con.execute("DELETE FROM flights WHERE search_id = ? AND dep = ? AND ret = ? AND origin = ? AND source = ?" + {None: "", "direct": " AND NOT " + VIA, "via": " AND " + VIA}[only],
                    (search_id, dep, ret, origin, source))
        _insert_flights(con, search_id, source, [dict(f, dep=dep, ret=ret, origin=origin) for f in flights], manual, partial, at=at)
        if lowest is not None:
            con.execute("INSERT INTO price_history (search_id, dep, ret, origin, source, price, at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (search_id, dep, ret, origin, source, lowest, at))


def save_rough(search_id, dep, flights):
    """Lety z rýchleho prechodu. Nahradia sa, keď príde presná cena toho istého termínu. Kde presná už je, tam odhad netreba."""
    with connect(write=True) as con:
        if con.execute("SELECT 1 FROM searches WHERE id = ?", (search_id,)).fetchone():
            exact = {(r["ret"], r["origin"]) for r in con.execute("SELECT ret, origin FROM jobs WHERE search_id = ? AND dep = ? AND NOT rough AND status IN ('ok', 'empty')", (search_id, dep))}
            con.execute("DELETE FROM flights WHERE search_id = ? AND dep = ? AND source = 'kiwi' AND rough", (search_id, dep))
            _insert_flights(con, search_id, "kiwi", [dict(f, dep=dep) for f in flights if (f["ret"], f["origin"]) not in exact], rough=True)


def save_preview(search_id, flights):
    """Prvý odhad iba pre dni, ktoré ešte žiadnu cenu nemajú."""
    days = set(days_without_price(search_id))
    with connect(write=True) as con:
        _insert_flights(con, search_id, "kiwi", [f for f in flights if f["dep"] in days], rough=True)


def add_flights(search_id, dep, ret, origin, flights):
    """Ďalšie lety k termínu, ktorý už lety má."""
    with connect(write=True) as con:
        if con.execute("SELECT 1 FROM searches WHERE id = ?", (search_id,)).fetchone():
            _insert_flights(con, search_id, "kiwi", [dict(f, dep=dep, ret=ret, origin=origin) for f in flights])


def save_lower(search_id, dep, origin, flights):
    """Lacnejšie lety z druhej kontroly pridá k tým, ktoré už sú. Vývoj ceny sa iba opraví, let totiž nezlacnel, len sa našiel neskôr."""
    where, args = "search_id = ? AND dep = ? AND ret = ? AND origin = ? AND source = 'kiwi'", lambda ret: (search_id, dep, ret, origin)
    with connect(write=True) as con:
        if con.execute("SELECT 1 FROM searches WHERE id = ?", (search_id,)).fetchone() is None:
            return
        for f in flights:
            cheaper = con.execute("UPDATE flights SET price = ?, url = ?, usual = COALESCE(?, usual), fetched_at = ? WHERE %s AND NOT rough AND %s" % (where, " AND ".join(k + " IS ?" for k in FLIGHT_KEY)),
                                  (f["price"], f.get("url"), f.get("usual"), now()) + args(f["ret"]) + tuple(f.get(k) for k in FLIGHT_KEY)).rowcount
            if not cheaper:
                _insert_flights(con, search_id, "kiwi", [dict(f, dep=dep, origin=origin)])
        for ret in {f["ret"] for f in flights}:
            low = min(f["price"] for f in flights if f["ret"] == ret)
            last = con.execute("SELECT rowid, price FROM price_history WHERE %s ORDER BY at DESC, rowid DESC LIMIT 1" % where, args(ret)).fetchone()
            if last is None:
                con.execute("INSERT INTO price_history (search_id, dep, ret, origin, source, price, at) VALUES (?, ?, ?, ?, 'kiwi', ?, ?)", args(ret) + (low, now()))
            elif low < last["price"]:
                con.execute("UPDATE price_history SET price = ? WHERE rowid = ?", (low, last["rowid"]))


def set_more(search_id, origin, price):
    """Od akej ceny pokračuje načítanie ďalších letov z miesta odletu. None: ďalšie už nie sú."""
    with connect(write=True) as con:
        row = con.execute("SELECT params FROM searches WHERE id = ?", (search_id,)).fetchone()
        if row:
            params = json.loads(row["params"])
            params["more"] = dict(params.get("more") or {}, **{origin: price})
            con.execute("UPDATE searches SET params = ? WHERE id = ?", (json.dumps(params, ensure_ascii=False), search_id))


def save_around(search_id, dep, prices):
    """prices: deň návratu -> najnižšia cena"""
    with connect(write=True) as con:
        if con.execute("SELECT 1 FROM searches WHERE id = ?", (search_id,)).fetchone():
            con.execute("DELETE FROM around WHERE search_id = ? AND dep = ?", (search_id, dep))
            con.executemany("INSERT INTO around VALUES (?, ?, ?, ?)", [(search_id, dep, ret, price) for ret, price in prices.items()])


def has_around(search_id, dep):
    with connect() as con:
        return con.execute("SELECT 1 FROM around WHERE search_id = ? AND dep = ? LIMIT 1", (search_id, dep)).fetchone() is not None


def get_around(search_id):
    with connect() as con:
        return [dict(r) for r in con.execute("SELECT dep, ret, price FROM around WHERE search_id = ? ORDER BY dep, ret", (search_id,))]


# ---------- rozdelenie skupiny ----------
def add_splits(search_id, keys):
    """Termíny, v ktorých sa skúsi rozdeliť skupinu. Čo už je vyskúšané, ostane, čo sa nepodarilo, sa skúsi znova."""
    with connect(write=True) as con:
        if con.execute("SELECT 1 FROM searches WHERE id = ?", (search_id,)).fetchone():
            con.execute("UPDATE splits SET status = 'pending' WHERE search_id = ? AND status = 'error'", (search_id,))
            con.executemany("INSERT OR IGNORE INTO splits (search_id, dep, ret, origin) VALUES (?, ?, ?, ?)", [(search_id,) + tuple(k) for k in keys])


def waiting_splits(search_id):
    with connect() as con:
        return [(r["dep"], r["ret"], r["origin"]) for r in con.execute("SELECT * FROM splits WHERE search_id = ? AND status = 'pending' ORDER BY id", (search_id,))]


def save_split(search_id, key, status, whole=None, total=None, parts=None):
    with connect(write=True) as con:
        if con.execute("SELECT 1 FROM searches WHERE id = ?", (search_id,)).fetchone():
            con.execute("""INSERT INTO splits (search_id, dep, ret, origin, status, at, whole, total, parts) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (search_id, dep, ret, origin) DO UPDATE
                           SET status = excluded.status, at = excluded.at, whole = excluded.whole, total = excluded.total, parts = excluded.parts""",
                        (search_id,) + tuple(key) + (status, now(), whole, total, json.dumps(parts, ensure_ascii=False) if parts else None))


def get_splits(search_id):
    with connect() as con:
        return [dict(r, parts=json.loads(r["parts"]) if r["parts"] else []) for r in con.execute("SELECT dep, ret, origin, status, at, whole, total, parts FROM splits WHERE search_id = ? ORDER BY id", (search_id,))]


def save_split_sky(search_id, key, number, sky):
    """Čo o jednej časti povedal Skyscanner."""
    with connect(write=True) as con:
        row = con.execute("SELECT id, parts FROM splits WHERE search_id = ? AND dep = ? AND ret = ? AND origin = ?", (search_id,) + tuple(key)).fetchone()
        parts = json.loads(row["parts"]) if row and row["parts"] else []
        if number < len(parts):
            parts[number]["sky"] = sky
            con.execute("UPDATE splits SET parts = ?, at = ? WHERE id = ?", (json.dumps(parts, ensure_ascii=False), now(), row["id"]))


def drop_splits(search_id, status=None):
    with connect(write=True) as con:
        con.execute("DELETE FROM splits WHERE search_id = ? AND status = COALESCE(?, status)", (search_id, status))


# ---------- rozbité lety ----------
def save_jaws(search_id, dep, flights):
    """Nahradí rozbité lety jedného dňa odletu. Cena zo Skyscannera ostane, kým má tá istá trasa aj ten istý návrat."""
    with connect(write=True) as con:
        if con.execute("SELECT 1 FROM searches WHERE id = ?", (search_id,)).fetchone():
            sky = {(r["ret"], r["route"]): r["sky"] for r in con.execute("SELECT ret, route, sky FROM jaws WHERE search_id = ? AND dep = ?", (search_id, dep))}
            con.execute("DELETE FROM jaws WHERE search_id = ? AND dep = ?", (search_id, dep))
            con.executemany("INSERT OR IGNORE INTO jaws (search_id, dep, ret, origin, route, at, flight, sky) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            [(search_id, dep, f["ret"], f["origin"], f["route"], now(), json.dumps({k: f.get(k) for k in ("price",) + FLIGHT_COLS}, ensure_ascii=False), sky.get((f["ret"], f["route"]))) for f in flights])


def _jaw(row):
    return dict(row, flight=json.loads(row["flight"]), sky=json.loads(row["sky"]) if row["sky"] else None)


def get_jaws(search_id):
    with connect() as con:
        return [_jaw(r) for r in con.execute("SELECT * FROM jaws WHERE search_id = ? ORDER BY dep, id", (search_id,))]


def get_jaw(jaw_id):
    with connect() as con:
        row = con.execute("SELECT * FROM jaws WHERE id = ?", (jaw_id,)).fetchone()
    return _jaw(row) if row else None


def save_jaw_sky(search_id, dep, ret, route, sky):
    """Čo o trase povedal Skyscanner. Číslo riadku sa pri obnove mení, preto sa hľadá podľa dní a trasy."""
    with connect(write=True) as con:
        con.execute("UPDATE jaws SET sky = ? WHERE search_id = ? AND dep = ? AND ret = ? AND route = ?", (json.dumps(sky, ensure_ascii=False), search_id, dep, ret, route))


def save_places(search_id, airports, flights):
    """Lety z hľadania „Kamkoľvek“: nahradia skoršie lety na tie isté letiská."""
    airports = sorted(set(airports) | {f["out_to"] for f in flights})
    with connect(write=True) as con:
        if con.execute("SELECT 1 FROM searches WHERE id = ?", (search_id,)).fetchone():
            con.execute("DELETE FROM flights WHERE search_id = ? AND source = 'kiwi' AND out_to IN (%s)" % ",".join("?" * len(airports)), [search_id] + airports)
            _insert_flights(con, search_id, "kiwi", flights, rough=True)


def delete_search(search_id):
    with connect(write=True) as con:
        con.execute("DELETE FROM searches WHERE id = ?", (search_id,))


def price_pairs():
    """Najnižšia cena Kiwi a Skyscannera pre tie isté dni a rovnaký druh letu, z nich sa počíta zvyčajný rozdiel. Hľadania s batožinou majú rozdiel iný."""
    with connect() as con:
        return con.execute("""
            SELECT s.low AS sky, k.low AS kiwi, s.airlines FROM
              (SELECT search_id, dep, ret, origin, {via} AS via, MIN(price) AS low, airlines FROM flights WHERE source = 'skyscanner' AND NOT manual GROUP BY 1, 2, 3, 4, 5) s JOIN
              (SELECT search_id, dep, ret, origin, {via} AS via, MIN(price) AS low FROM flights WHERE source = 'kiwi'
                 AND (out_to = in_from OR out_to IS NULL) GROUP BY 1, 2, 3, 4, 5) k USING (search_id, dep, ret, origin, via)
              WHERE search_id NOT IN (SELECT id FROM searches WHERE json_array_length(params, '$.bags') > 0)""".replace("{via}", VIA)).fetchall()


# ---------- ceny v kalendári ----------
def day_prices(key, first, last, newer_than):
    with connect() as con:
        return {r["dep"]: {"price": r["price"], "exact": r["exact"]} for r in con.execute(
            "SELECT * FROM day_prices WHERE key = ? AND dep BETWEEN ? AND ? AND at > ?", (key, first, last, newer_than))}


def save_day_prices(key, prices, exact):
    """exact: 0 odhad, 1 presná cena, 2 presná aj po druhej kontrole. Menej istá cena neprepíše čerstvú istejšiu."""
    fresh = (datetime.now() - timedelta(hours=48)).isoformat()
    with connect(write=True) as con:
        con.execute("DELETE FROM day_prices WHERE at < ?", ((datetime.now() - timedelta(days=14)).isoformat(),))
        con.executemany("""INSERT INTO day_prices VALUES (?, ?, ?, ?, ?) ON CONFLICT (key, dep) DO UPDATE
                           SET price = excluded.price, exact = excluded.exact, at = excluded.at WHERE excluded.exact >= day_prices.exact OR day_prices.at < ?""",
                        [(key, dep, price, int(exact), now(), fresh) for dep, price in prices.items()])


# ---------- nastavenia ----------
def get_settings():
    with connect() as con:
        return {r["key"]: json.loads(r["value"]) for r in con.execute("SELECT key, value FROM settings")}


def save_settings(values):
    with connect(write=True) as con:
        con.executemany("INSERT OR REPLACE INTO settings VALUES (?, ?)", [(k, json.dumps(v)) for k, v in values.items()])


# ---------- obľúbené ----------
def _favorite(row, prices):
    out = dict(row, params=json.loads(row["params"]), flight=json.loads(row["flight"]))
    out["prices"] = [dict(p, lowest_flight=json.loads(p["lowest_flight"]) if p["lowest_flight"] else None) for p in prices]
    return out


def list_favorites():
    with connect() as con:
        prices = {}
        for p in con.execute("SELECT * FROM favorite_prices ORDER BY at, id"):
            prices.setdefault(p["favorite_id"], []).append(p)
        return [_favorite(r, prices.get(r["id"], [])) for r in con.execute("SELECT * FROM favorites WHERE %s ORDER BY dep, id" % MINE)]


def get_favorite(favorite_id):
    return next((f for f in list_favorites() if f["id"] == favorite_id), None)


def add_favorite(params, dep, ret, flight, prices):
    """prices: zoznam (at, source, price, lowest, lowest_flight)"""
    with connect(write=True) as con:
        cur = con.execute("INSERT INTO favorites (created_at, params, dep, ret, flight, checked_at, owner) VALUES (?, ?, ?, ?, ?, ?, %s)" % ME,
                          (now(), json.dumps(params, ensure_ascii=False), dep, ret, json.dumps(flight, ensure_ascii=False), prices[0][0]))
        for p in prices:
            _add_price(con, cur.lastrowid, *p)
        return cur.lastrowid


def _text(flight):
    """Let zapísaný pri cene. Úseky cesty sa pri cenách nikde neukazujú, iba by zaberali miesto."""
    return json.dumps({k: v for k, v in flight.items() if k not in PATHS}, ensure_ascii=False) if flight else None


def _add_price(con, favorite_id, at, source, price, lowest, lowest_flight):
    con.execute("INSERT INTO favorite_prices (favorite_id, at, source, price, lowest, lowest_flight) VALUES (?, ?, ?, ?, ?, ?)",
                (favorite_id, at, source, price, lowest, _text(lowest_flight)))


def add_favorite_price(favorite_id, source, price, lowest, lowest_flight):
    with connect(write=True) as con:
        if con.execute("SELECT 1 FROM favorites WHERE id = ?", (favorite_id,)).fetchone():
            last = con.execute("SELECT id, price, lowest FROM favorite_prices WHERE favorite_id = ? AND source = ? ORDER BY at DESC, id DESC LIMIT 2", (favorite_id, source)).fetchall()
            if _unchanged(last, price, lowest):
                con.execute("UPDATE favorite_prices SET at = ? WHERE id = ?", (now(), last[0]["id"]))
            else:
                _add_price(con, favorite_id, now(), source, price, lowest, lowest_flight)


def _unchanged(last, *values):
    """Či posledné dve kontroly dopadli rovnako ako táto. Vtedy stačí posunúť čas tej poslednej, inak by kontroly každú hodinu záznam zaplnili."""
    return len(last) == 2 and all(tuple(row)[1:] == values for row in last)


def set_favorite(favorite_id, **values):
    """Názvy stĺpcov dáva iba server, nikdy nie používateľ."""
    with connect(write=True) as con:
        return con.execute("UPDATE favorites SET %s WHERE id = ?" % ", ".join(k + " = ?" for k in values),
                           list(values.values()) + [favorite_id]).rowcount > 0


def tell_favorite(favorite_id, **told):
    """Čo Kiwi povedalo o obľúbenom lete: batožina v cene a prestupy. Čo nepovie, ostane, ako bolo."""
    with connect(write=True) as con:
        row = con.execute("SELECT flight FROM favorites WHERE id = ?", (favorite_id,)).fetchone()
        flight = json.loads(row["flight"]) if row else None
        told = {k: v for k, v in told.items() if v is not None}
        if flight and any(flight.get(k) != v for k, v in told.items()):
            con.execute("UPDATE favorites SET flight = ? WHERE id = ?", (json.dumps(dict(flight, **told), ensure_ascii=False), favorite_id))


def liked_flights(dep, ret):
    """Obľúbené lety v tieto dni."""
    with connect() as con:
        return [json.loads(r["flight"]) for r in con.execute("SELECT flight FROM favorites WHERE dep = ? AND ret = ? AND %s" % MINE, (dep, ret))]


def delete_favorite(favorite_id):
    with connect(write=True) as con:
        con.execute("DELETE FROM favorites WHERE id = ?", (favorite_id,))


def queue_favorites(older_than_minutes):
    """Zaradí na kontrolu budúce lety, ktoré sa dlhšie nekontrolovali."""
    limit = (datetime.now() - timedelta(minutes=older_than_minutes)).isoformat()
    with connect(write=True) as con:
        return con.execute("UPDATE favorites SET status = 'queued' WHERE status IN ('idle', 'error') AND dep > ? AND COALESCE(checked_at, '') < ? AND " + MINE,
                           (now()[:10], limit)).rowcount


def next_favorite():
    with connect() as con:
        row = con.execute("SELECT id FROM favorites WHERE status = 'queued' AND %s ORDER BY COALESCE(checked_at, '') DESC, id LIMIT 1" % MINE).fetchone()
    return get_favorite(row["id"]) if row else None


# ---------- strážené trasy ----------
def list_routes():
    with connect() as con:
        prices = {}
        for p in con.execute("SELECT * FROM route_prices ORDER BY at, id"):
            prices.setdefault(p["route_id"], []).append(dict(p, flight=json.loads(p["flight"]) if p["flight"] else None))
        return [dict(r, params=json.loads(r["params"]), sky=json.loads(r["sky"]) if r["sky"] else None, prices=prices.get(r["id"], [])) for r in con.execute("SELECT * FROM routes WHERE %s ORDER BY id" % MINE)]


def get_route(route_id):
    return next((r for r in list_routes() if r["id"] == route_id), None)


def add_route(params, target):
    with connect(write=True) as con:
        return con.execute("INSERT INTO routes (created_at, params, target, owner) VALUES (?, ?, ?, %s)" % ME, (now(), json.dumps(params, ensure_ascii=False), target)).lastrowid


def add_route_price(route_id, flight, at=None):
    """flight: najlacnejší let celej trasy. None: nič sa nepredáva."""
    with connect(write=True) as con:
        if con.execute("SELECT 1 FROM routes WHERE id = ?", (route_id,)).fetchone():
            last = con.execute("SELECT id, price FROM route_prices WHERE route_id = ? ORDER BY at DESC, id DESC LIMIT 2", (route_id,)).fetchall()
            if _unchanged(last, flight and flight["price"]):
                con.execute("UPDATE route_prices SET at = ?, flight = ? WHERE id = ?", (at or now(), _text(flight), last[0]["id"]))
                return
            con.execute("INSERT INTO route_prices (route_id, at, price, flight) VALUES (?, ?, ?, ?)",
                        (route_id, at or now(), flight and flight["price"], _text(flight)))


def set_route(route_id, **values):
    """Názvy stĺpcov dáva iba server, nikdy nie používateľ."""
    with connect(write=True) as con:
        con.execute("UPDATE routes SET %s WHERE id = ?" % ", ".join(k + " = ?" for k in values), list(values.values()) + [route_id])


def delete_route(route_id):
    with connect(write=True) as con:
        con.execute("DELETE FROM routes WHERE id = ?", (route_id,))


def queue_routes(older_than_minutes):
    """Zaradí na kontrolu trasy, na ktorých sa ešte dá odletieť."""
    limit = (datetime.now() - timedelta(minutes=older_than_minutes)).isoformat()
    with connect(write=True) as con:
        con.execute("""UPDATE routes SET status = 'queued' WHERE status IN ('idle', 'error') AND COALESCE(checked_at, '') < ?
                       AND date(json_extract(params, '$.date_to'), '-' || json_extract(params, '$.nights') || ' days') > ? AND """ + MINE, (limit, today()))


def next_route():
    with connect() as con:
        row = con.execute("SELECT id FROM routes WHERE status = 'queued' AND %s ORDER BY COALESCE(checked_at, ''), id LIMIT 1" % MINE).fetchone()
    return get_route(row["id"]) if row else None


# ---------- cesta na letisko ----------
def get_ride(key, fresh):
    """Zapamätané spoje alebo zastávky, ak nie sú staršie než fresh. Inak None."""
    with connect() as con:
        row = con.execute("SELECT data FROM rides WHERE key = ? AND at >= ?", (key, (datetime.now() - fresh).isoformat())).fetchone()
    return json.loads(row["data"]) if row else None


def get_rides(start, fresh):
    """Všetky záznamy, ktorých kľúč sa začína na start: kľúč -> (kedy, údaje)."""
    with connect() as con:
        rows = con.execute("SELECT * FROM rides WHERE substr(key, 1, ?) = ? AND at >= ?", (len(start), start, (datetime.now() - fresh).isoformat())).fetchall()
    return {r["key"]: (r["at"], json.loads(r["data"])) for r in rows}


def save_ride(key, data, at=None):
    with connect(write=True) as con:
        con.execute("DELETE FROM rides WHERE at < ?", ((datetime.now() - timedelta(days=30)).isoformat(),))
        con.execute("INSERT OR REPLACE INTO rides VALUES (?, ?, ?)", (key, at or datetime.now().isoformat(), json.dumps(data, ensure_ascii=False)))


def set_home(search_id, home):
    """Mesto, z ktorého sa ráta cesta na letisko. None ju vypne."""
    with connect(write=True) as con:
        con.execute("UPDATE searches SET params = json_set(params, '$.home', json(?)) WHERE id = ?", (json.dumps(home, ensure_ascii=False), search_id))


# ---------- synchronizácia s účtom ----------
CLOUD = {  # druh -> tabuľka, stĺpec s jej číslom v ďalších tabuľkách a tieto tabuľky
    "search": ("searches", "search_id", ("jobs", "flights", "price_history", "around", "splits", "jaws")),
    "favorite": ("favorites", "favorite_id", ("favorite_prices",)),
    "route": ("routes", "route_id", ("route_prices",)),
}
CLOUD_JSON = ("params", "flight", "lowest_flight", "sky")
CLOUD_ROWS = 60000  # viac riadkov jedno hľadanie nemá


def cloud_links():
    with connect() as con:
        return [dict(r) for r in con.execute("SELECT * FROM cloud")]


def cloud_link(cloud_id, kind, local_id, owner, born, mark, remote_at):
    with connect(write=True) as con:
        con.execute("DELETE FROM cloud WHERE kind = ? AND local_id = ?", (kind, local_id))
        con.execute("INSERT OR REPLACE INTO cloud (id, kind, local_id, owner, born, mark, remote_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (cloud_id, kind, local_id, owner, born, mark, remote_at))


def cloud_unlink(cloud_id):
    with connect(write=True) as con:
        con.execute("DELETE FROM cloud WHERE id = ?", (cloud_id,))


def cloud_marks(kind):
    """Riadky prihláseného človeka od najnovšieho: id, born (kedy vznikol), mark (zmení sa s obsahom), pri hľadaní aj ready (nehľadá sa) a fresh (čas najnovšej ceny)."""
    if kind == "search":
        with connect() as con:
            return [dict(r) for r in con.execute("""
                SELECT s.id, s.created_at AS born, s.status NOT IN ('queued', 'running') AS ready, f.fresh,
                       s.status || '|' || COALESCE(s.updated_at, '') || '|' || COALESCE(f.n, 0) || '|' || COALESCE(f.fresh, '') || '|' || length(s.params) || '|' || COALESCE(json_extract(s.params, '$.home.label'), '')
                         || COALESCE((SELECT '|' || COUNT(*) || MAX(at) FROM splits WHERE search_id = s.id), '')
                         || COALESCE((SELECT '|' || COUNT(*) || MAX(at) || COALESCE(MAX(json_extract(sky, '$.at')), '') FROM jaws WHERE search_id = s.id), '') AS mark
                FROM searches s LEFT JOIN (SELECT search_id, COUNT(*) AS n, MAX(fetched_at) AS fresh FROM flights GROUP BY search_id) f ON f.search_id = s.id WHERE """ + MINE + " ORDER BY s.id DESC")]
    with connect() as con:
        ids = [r["id"] for r in con.execute("SELECT id FROM %s WHERE %s ORDER BY id DESC" % (CLOUD[kind][0], MINE))]
    out = []
    for i in ids:
        data = cloud_export(kind, i)
        if data:
            out.append({"id": i, "born": data["created_at"], "mark": hashlib.sha1(json.dumps(data, sort_keys=True).encode()).hexdigest()})
    return out


def cloud_export(kind, local_id):
    """Riadok aj s tým, čo k nemu patrí, bez čísel platných iba v tomto počítači. Zmazaný: None."""
    table, key, parts = CLOUD[kind]
    skip = {"id", "turn", "error", "search_id", "owner"} | (set() if kind == "search" else {"status"})

    def plain(row):
        return {k: json.loads(v) if v and k in CLOUD_JSON else v for k, v in dict(row).items() if k not in skip and k != key}
    with connect() as con:
        row = con.execute("SELECT * FROM %s WHERE id = ?" % table, (local_id,)).fetchone()
        if row is None:
            return None
        return dict(plain(row), **{p: [plain(r) for r in con.execute("SELECT * FROM %s WHERE %s = ? ORDER BY rowid" % (p, key), (local_id,))] for p in parts})


def _parts(text):
    """Či sa z textu dajú prečítať časti rozdelenej skupiny."""
    parts = json.loads(text) if isinstance(text, str) else None
    return isinstance(parts, list) and all(isinstance(p, dict) and isinstance(p.get("flight"), dict) and all(type(p.get(k)) is int for k in ("adults", "children", "infants"))
                                           and isinstance(p.get("child_ages"), list) and isinstance(p.get("price"), (int, float)) for p in parts)


def _whole(flight, missing=False):
    """Či má rozbitý let všetko, čo z neho stránka a ďalšie otázky potrebujú. missing: letiská a dĺžka smú chýbať, Skyscanner ich niekedy neukáže."""
    if not isinstance(flight, dict) or not all(v is None or isinstance(v, (str, int, float)) for v in flight.values()):
        return False
    text = lambda k, form, free=False: free and flight.get(k) is None or isinstance(flight.get(k), str) and bool(re.fullmatch(form, flight[k]))
    number = lambda k, free=False: free and flight.get(k) is None or type(flight.get(k)) in (int, float)
    return all(text(k, "[A-Z]{3}", missing) for k in ("out_from", "out_to", "in_from", "in_to")) and all(text(k, r"\d{4}-\d\d-\d\dT\d\d:\d\d") for k in ("out_dep", "out_arr", "in_dep", "in_arr")) \
        and all(number(k) for k in ("price", "out_stops", "in_stops")) and all(number(k, missing) for k in ("out_min", "in_min"))


def _sky(sky):
    return type(sky.get("price")) in (int, float) and isinstance(sky.get("at"), str) and _whole(sky.get("flight"), missing=True)


def cloud_import(kind, data, local_id=None):
    """Uloží prijatý riadok, local_id ho nahradí. Berie len známe stĺpce s jednoduchými hodnotami, inak ValueError. Vráti číslo riadku."""
    table, key, parts = CLOUD[kind]

    def values(con, name, row):
        if not isinstance(row, dict):
            raise ValueError("neznámy riadok")
        out = {}
        for c in (r["name"] for r in con.execute("PRAGMA table_info(%s)" % name)):
            if c in row and c not in ("id", "turn", "owner", key):
                v = row[c]
                if c in CLOUD_JSON and v is not None:
                    if not isinstance(v, dict) or name == "jaws" and not (_whole(v) if c == "flight" else _sky(v)):
                        raise ValueError(c)
                    v = json.dumps(v, ensure_ascii=False)
                if c == "parts" and v is not None and not _parts(v):
                    raise ValueError(c)
                if c == "url" and not str(v or "").startswith("https://"):
                    v = None
                if v is not None and not isinstance(v, (str, int, float)):
                    raise ValueError(c)
                out[c] = v
        return out

    def insert(con, name, row):
        return con.execute("INSERT INTO %s (%s) VALUES (%s)" % (name, ", ".join(row), ", ".join("?" * len(row))), list(row.values())).lastrowid
    try:
        with connect(write=True) as con:
            main = values(con, table, data)
            main["status"] = "idle" if kind != "search" else main.get("status") if main.get("status") in ("done", "stopped", "error") else "stopped"
            if local_id is not None and con.execute("SELECT 1 FROM %s WHERE id = ?" % table, (local_id,)).fetchone():
                con.execute("UPDATE %s SET %s WHERE id = ?" % (table, ", ".join(c + " = ?" for c in main)), list(main.values()) + [local_id])
                for p in parts:
                    con.execute("DELETE FROM %s WHERE %s = ?" % (p, key), (local_id,))
            else:
                local_id = insert(con, table, dict(main, owner=con.execute("SELECT " + ME).fetchone()[0]))
            for p in parts:
                rows = data.get(p) or []
                if not isinstance(rows, list) or len(rows) > CLOUD_ROWS:
                    raise ValueError(p)
                for r in rows:
                    insert(con, p, dict(values(con, p, r), **{key: local_id}))
            return local_id
    except sqlite3.IntegrityError as e:
        raise ValueError("chýba údaj: %s" % e) from e


def cloud_remove(kind, local_id):
    with connect(write=True) as con:
        con.execute("DELETE FROM %s WHERE id = ?" % CLOUD[kind][0], (local_id,))
