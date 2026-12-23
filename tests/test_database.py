"""Staršia databáza po aktualizácii appky."""
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

import tests.common  # noqa: F401  vlastný priečinok s údajmi
from database import db


class OldDatabase(unittest.TestCase):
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
