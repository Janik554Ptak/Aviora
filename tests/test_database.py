"""Staršia databáza po aktualizácii appky."""
import logging
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

import tests.common  # noqa: F401  vlastný priečinok s údajmi
from database import db
from tests.common import flight


class DamagedDatabase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.path = os.path.join(self.folder, "letenky.db")
        for change in (mock.patch.object(db, "DATA_DIR", self.folder), mock.patch.object(logging, "exception"), mock.patch.object(logging, "warning")):
            change.start()
            self.addCleanup(change.stop)

    def fill(self):
        db.init()
        db.save_settings({"lang": "sk"})
        for i in range(15):
            db.create_search("Hľadanie %d" % i, {"nights": i, "text": "x" * 8000}, [("2027-05-%02d" % d, "2027-06-01", None, "VIE", 0) for d in range(1, 29)])
        with db.connect(write=True) as con:
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def broken(self):
        return [n for n in os.listdir(self.folder) if n.startswith("letenky-poskodena-") and n.endswith(".db")]

    def test_nonsense_file(self):
        with open(self.path, "wb") as f:
            f.write(os.urandom(50000))
        db.init()
        self.assertEqual((db.list_searches(), db.get_settings(), len(self.broken())), ([], {"repaired": True}, 1))
        db.init()  # druhé spustenie už nič neodkladá
        self.assertEqual(len(self.broken()), 1)

    def test_readable_part_is_saved(self):
        self.fill()
        with open(self.path, "r+b") as f:  # zničí kus uprostred súboru
            f.seek(os.path.getsize(self.path) // 2)
            f.write(os.urandom(30000))
        db.init()
        found = db.list_searches()
        self.assertTrue(0 < len(found) <= 15)
        self.assertEqual((db.get_settings()["lang"], db.get_settings()["repaired"], len(self.broken())), ("sk", True, 1))
        with db.connect() as con:
            self.assertEqual(con.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_healthy_file_stays(self):
        self.fill()
        db.init()
        self.assertEqual((len(db.list_searches()), self.broken(), "repaired" in db.get_settings()), (15, [], False))

    def test_locked_file_is_not_damaged(self):
        self.fill()
        error = sqlite3.OperationalError("database is locked")
        error.sqlite_errorcode = sqlite3.SQLITE_BUSY
        with mock.patch.object(db, "_prepare", side_effect=error), self.assertRaises(sqlite3.OperationalError):
            db.init()
        self.assertEqual(self.broken(), [])

    def test_held_file_is_moved_later(self):
        self.fill()
        with mock.patch.object(db.os, "replace", side_effect=[PermissionError, PermissionError, None]) as move, mock.patch.object(db.time, "sleep"):
            db._move(self.path, self.path + ".x")
        self.assertEqual(move.call_count, 3)
        with mock.patch.object(db.os, "replace", side_effect=PermissionError), mock.patch.object(db.time, "sleep"), self.assertRaises(PermissionError):
            db._move(self.path, self.path + ".x")  # donekonečna sa nečaká


class KeptOpen(unittest.TestCase):
    def test_helper_files_stay_between_queries(self):
        folder = tempfile.mkdtemp()
        there = lambda: os.path.exists(os.path.join(folder, "letenky.db-wal"))
        with mock.patch.object(db, "DATA_DIR", folder), mock.patch.object(db, "_kept", []):
            db.init()
            self.assertFalse(there())  # bez otvoreného spojenia ich SQLite po každej otázke zmaže
            db.keep_open()
            self.addCleanup(db._kept[0].close)
            for i in range(300):
                db.save_settings({"x": str(i) * 2000})
            self.assertTrue(there())
            self.assertLess(os.path.getsize(os.path.join(folder, "letenky.db-wal")), 6e6)  # zmeny sa priebežne ukladajú do hlavného súboru
            self.assertEqual(db.get_settings()["x"], "299" * 2000)


class Shrink(unittest.TestCase):
    def test_empty_space_is_returned(self):
        folder = tempfile.mkdtemp()
        size = lambda: os.path.getsize(os.path.join(folder, "letenky.db"))

        def everything():
            with db.connect() as con:
                return [[tuple(r) for r in con.execute("SELECT rowid, * FROM %s ORDER BY rowid" % table)] for table in ("searches", "jobs", "flights", "price_history", "settings")]
        with mock.patch.object(db, "DATA_DIR", folder), mock.patch.object(db, "_kept", []):
            db.init()
            db.keep_open()  # tak beží aj appka
            self.addCleanup(db._kept[0].close)
            ids = []
            for i in range(8):
                ids.append(db.create_search("Hľadanie %d" % i, {"nights": 7}, [("2027-05-%02d" % d, "2027-06-01", None, "VIE", 0) for d in range(1, 29)]))
                for d in range(1, 29):
                    db.save_flights(ids[-1], "2027-05-%02d" % d, "2027-06-01", "VIE", "kiwi", [flight(100 + n, "2027-05-%02d" % d, "2027-06-01", url="https://www.kiwi.com/" + "x" * 200) for n in range(8)], lowest=100)
            self.assertFalse(db.shrink(1e5))  # nič prázdne
            for i in ids[:6]:
                db.delete_search(i)
            with db.connect(write=True) as con:
                con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            before, data = size(), everything()
            self.assertFalse(db.shrink(1e9))  # málo prázdneho miesta sa neoplatí
            self.assertTrue(db.shrink(1e5))
            self.assertLess(size(), before / 2)
            self.assertEqual(everything(), data)
            self.assertFalse(db.shrink(1e5))
            db.save_settings({"lang": "sk"})
            self.assertEqual(db.get_settings()["lang"], "sk")


class OldDatabase(unittest.TestCase):
    def test_direct_flights_leave_searches_with_stops(self):
        day, back = "2027-05-01", "2027-06-01"
        with mock.patch.object(db, "DATA_DIR", tempfile.mkdtemp()):
            db.init()
            for kinds in ("via", "both"):
                i = db.create_search(kinds, {"nights": 31, "kinds": kinds}, [(day, back, None, "VIE", 0)])
                db.save_flights(i, day, back, "VIE", "kiwi", [flight(100, day, back, out_stops=0, in_stops=0), flight(150, day, back, out_stops=0, in_stops=1), flight(200, day, back, out_stops=1, in_stops=0)])
                db.save_flights(i, day, back, "VIE", "skyscanner", [{"price": 90}], manual=True, lowest=90)
            db.init()
            self.assertEqual({s["name"]: sorted(f["price"] for f in db.get_flights(s["id"])) for s in db.list_searches()}, {"via": [90, 150, 200], "both": [90, 100, 150, 200]})

    def test_missing_column_is_added(self):
        with mock.patch.object(db, "DATA_DIR", tempfile.mkdtemp()):
            db.init()
            con = sqlite3.connect(os.path.join(db.DATA_DIR, "letenky.db"))
            con.execute("ALTER TABLE flights DROP COLUMN rough") if sqlite3.sqlite_version_info >= (3, 35) else con.executescript("DROP TABLE flights; CREATE TABLE flights (id INTEGER PRIMARY KEY, search_id INTEGER, dep TEXT, source TEXT);")
            con.close()
            db.init()
            db.init()  # druhé spustenie nesmie nič pokaziť
            with db.connect() as con:
                self.assertIn("rough", {r["name"] for r in con.execute("PRAGMA table_info(flights)")})
