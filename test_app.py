"""Testy bez internetu: python -m unittest test_app"""
import os
import re
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

os.environ["LETENKY_DATA"] = tempfile.mkdtemp()
from database import db
from desktop import system
from flights import kiwi
from places import places
from server import server
from flights import skyscanner

def params(**over):
    base = {"origin": places.find("viedeň")[0], "dest": places.find("tokio")[0], "nights": 20, "adults": 1, "children": 0,
            "infants": 0, "cabin": "economy", "max_stops": None, "self_transfer": False,
            "date_from": (date.today() + timedelta(30)).isoformat(), "date_to": (date.today() + timedelta(55)).isoformat()}
    return dict(base, **over)


def flight(price, dep="2027-05-01", ret="2027-05-21", **over):
    return dict({"price": price, "airlines": "Scoot", "out_from": "VIE", "out_to": "NRT", "in_from": "HND", "in_to": "VIE", "out_dep": dep + "T10:00", "out_arr": dep + "T20:00",
                 "in_dep": ret + "T10:00", "in_arr": ret + "T20:00", "out_min": 100, "in_min": 100, "out_stops": 0, "in_stops": 0}, **over)


class App(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init()
        cls.http = server.app.test_client()
        cls.head = {"X-Letenky": server.KEY}
        cls.http.environ_base["HTTP_X_LETENKY"] = server.KEY  # stránka appky posiela kľúč vždy

    def create(self, **over):
        return self.http.post("/api/searches", json=params(**over), headers=self.head)


    def run_worker(self, search_id, side_effect):
        with mock.patch.object(kiwi, "search", side_effect=side_effect), mock.patch.object(kiwi.time, "sleep"):
            kiwi.Worker().process(search_id)
        return self.http.get("/api/searches/%d" % search_id).get_json()


class Favorites(unittest.TestCase):
    setUpClass = classmethod(App.setUpClass.__func__)
    create, run_worker = App.create, App.run_worker

    def post(self, path, **data):
        return self.http.post("/api/favorites" + path, json=data, headers=self.head)

    def one(self, fid):
        return next(f for f in self.http.get("/api/favorites").get_json() if f["id"] == fid)

    def check(self, answers):
        with mock.patch.object(kiwi, "search", side_effect=answers) as search, mock.patch.object(kiwi.time, "sleep"):
            kiwi.Worker().check_favorites()
        return search

    def test_saving_checking_and_past_prices(self):
        sid = self.create().get_json()["id"]
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(500, dep, ret), flight(620, dep, ret, out_dep=dep + "T18:00")])
        saved = next(f for f in data["flights"] if f["price"] == 620)
        fid = self.post("", flight=saved["id"]).get_json()["id"]
        self.assertEqual(self.post("", flight=saved["id"]).get_json()["id"], fid)  # druhýkrát sa neuloží
        self.http.delete("/api/searches/%d" % sid, headers=self.head)               # obľúbené prežije vymazanie hľadania
        f = self.one(fid)
        self.assertEqual((f["current"]["value"], f["current"]["lowest"], f["previous"]), (620, 500, None))

        now = lambda price, **k: flight(price, saved["dep"], saved["ret"], **k)
        mine = dict(out_dep=saved["dep"] + "T18:00")
        self.post("/%d/check" % fid)
        self.check([[now(480), now(590, **mine)]])
        f = self.one(fid)
        self.assertEqual((f["status"], f["current"]["value"], f["previous"]["value"], f["current"]["lowest"], f["gone"]), ("idle", 590, 620, 480, False))

        self.post("/%d/check" % fid)     # medzi najlacnejšími nie je, nájde sa podľa hodiny odletu
        search = self.check([[now(480)], [now(640, **mine)]])
        self.assertEqual(search.call_args.kwargs["dtime_from"], 18)
        self.assertEqual(self.one(fid)["current"]["value"], 640)

        self.post("/%d/check" % fid)     # let sa už nepredáva
        self.check([[now(470)], []])
        f = self.one(fid)
        self.assertEqual((f["gone"], f["current"]["value"], len(f["prices"])), (True, 470, 4))

        self.post("/%d/check" % fid)
        self.check(kiwi.KiwiError("kiwi_silent"))
        self.assertEqual((self.one(fid)["status"], self.one(fid)["error"]), ("error", "kiwi_silent"))
        self.assertEqual(db.queue_favorites(60), 0)  # práve kontrolované sa po spustení nekontroluje znova
        self.assertEqual(self.post("/%d" % fid, note=" s babkou ", target=450).status_code, 200)
        self.assertEqual((self.one(fid)["note"], self.one(fid)["target"]), ("s babkou", 450))
        for bad in ({"note": "x" * 201}, {"target": -1}, {"target": "5"}):
            self.assertEqual(self.post("/%d" % fid, **bad).status_code, 400, bad)
        self.http.delete("/api/favorites/%d" % fid, headers=self.head)
        self.assertEqual(self.http.get("/api/favorites").get_json(), [])


    def test_verified_flight_compares_kiwi_with_kiwi(self):
        sid = self.create().get_json()["id"]
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(500, dep, ret)])
        k = data["flights"][0]
        db.save_flights(sid, k["dep"], k["ret"], k["origin"], "skyscanner", [flight(430, k["dep"], k["ret"])], lowest=430)
        sky = next(f for f in db.get_flights(sid) if f["source"] == "skyscanner")
        f = self.one(self.post("", flight=sky["id"]).get_json()["id"])
        self.assertEqual((f["current"]["value"], f["sky"]["value"]), (500, 430))
        self.http.delete("/api/favorites/%d" % f["id"], headers=self.head)


if __name__ == "__main__":
    unittest.main()
