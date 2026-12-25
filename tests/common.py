"""Spoločné veci pre testy: pripravené odpovede, zadanie hľadania a appka s vlastnou databázou."""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

os.environ["LETENKY_DATA"] = tempfile.mkdtemp()  # skutočnej databázy sa testy nedotknú
sys.modules.setdefault("_wmi", None)  # nemá ho ani hotová appka, dôvod je v installer/aviora.spec
from database import db  # noqa: E402
from flights import kiwi  # noqa: E402
from places import places  # noqa: E402
from server import server  # noqa: E402

server.DEFAULTS.update(lang="sk", currency="EUR")  # nech výsledok nezávisí od jazyka Windows
server.REUSE_HOURS = 0  # každý test si ceny načíta sám


def params(**over):
    base = {"origin": places.find("viedeň")[0], "dest": places.find("tokio")[0], "nights": 20, "adults": 1, "children": 0,
            "infants": 0, "cabin": "economy", "max_stops": None, "self_transfer": False,
            "date_from": (date.today() + timedelta(30)).isoformat(), "date_to": (date.today() + timedelta(55)).isoformat()}
    return dict(base, **over)


def flight(price, dep="2027-05-01", ret="2027-05-21", **over):
    return dict({"price": price, "airlines": "Scoot", "out_from": "VIE", "out_to": "NRT", "in_from": "HND", "in_to": "VIE", "out_dep": dep + "T10:00", "out_arr": dep + "T20:00",
                 "in_dep": ret + "T10:00", "in_arr": ret + "T20:00", "out_min": 100, "in_min": 100, "out_stops": 0, "in_stops": 0}, **over)


def apart(answer, lower=lambda *_, **__: []):
    """Náhrada za kiwi.search: otázky druhej kontroly (so stropom ceny) majú vlastné odpovede, bežne nič lacnejšie nie je."""
    def search(*args, price_to=None, **more):
        if price_to is not None:
            return lower(*args, price_to=price_to, **more)
        if isinstance(answer, Exception):
            raise answer
        return answer(*args, **more)
    return search


class AppTest(unittest.TestCase):
    """Základ testov, ktoré volajú server. Každá trieda má novú prázdnu databázu."""
    @classmethod
    def setUpClass(cls):
        db.DATA_DIR = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, db.DATA_DIR, ignore_errors=True)
        db.init()
        cls.http = server.app.test_client()
        cls.head = {"X-Letenky": server.KEY}
        cls.http.environ_base["HTTP_X_LETENKY"] = server.KEY  # stránka appky posiela kľúč vždy

    def create(self, **over):
        return self.http.post("/api/searches", json=params(**over), headers=self.head)

    def run_worker(self, search_id, answer, week=(), **lower):
        """week: čo vráti prvý odhad po týždňoch, lower: odpovede na druhú kontrolu"""
        with mock.patch.object(kiwi, "search", side_effect=apart(answer, **lower)), mock.patch.object(kiwi, "quick", return_value=list(week)), mock.patch.object(kiwi, "reachable", return_value=False), mock.patch.object(kiwi.time, "sleep"):
            kiwi.Worker().process(search_id)
        return self.http.get("/api/searches/%d" % search_id).get_json()

    def check_favorites(self, answers, **lower):
        search = mock.Mock(side_effect=answers)
        with mock.patch.object(kiwi, "search", side_effect=apart(search, **lower)), mock.patch.object(kiwi.time, "sleep"):
            kiwi.Worker().check_favorites()
        return search
