"""Obľúbené lety a vývoj ich ceny."""
from tests.common import AppTest, flight
from database import db
from flights import kiwi


class Favorites(AppTest):
    def post(self, path, **data):
        return self.http.post("/api/favorites" + path, json=data, headers=self.head)

    def one(self, fid):
        return next(f for f in self.http.get("/api/favorites").get_json() if f["id"] == fid)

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
        self.check_favorites([[now(480), now(590, **mine)]])
        f = self.one(fid)
        self.assertEqual((f["status"], f["current"]["value"], f["previous"]["value"], f["current"]["lowest"], f["gone"]), ("idle", 590, 620, 480, False))

        self.post("/%d/check" % fid)     # medzi najlacnejšími nie je, nájde sa podľa hodiny odletu
        search = self.check_favorites([[now(480)], [now(640, **mine)]])
        self.assertEqual(search.call_args.kwargs["dtime_from"], 18)
        self.assertEqual(self.one(fid)["current"]["value"], 640)

        self.post("/%d/check" % fid)     # let sa už nepredáva
        self.check_favorites([[now(470)], []])
        f = self.one(fid)
        self.assertEqual((f["gone"], f["current"]["value"], len(f["prices"])), (True, 470, 4))

        self.post("/%d/check" % fid)
        self.check_favorites(kiwi.KiwiError("kiwi_silent"))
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
