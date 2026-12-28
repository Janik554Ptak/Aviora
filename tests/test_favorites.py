"""Obľúbené lety a vývoj ich ceny."""
import json
import sqlite3
import threading
from datetime import datetime, timedelta
from unittest import mock

from tests.common import AppTest, flight, params
from currencies import rates
from database import db
from desktop import system
from flights import kiwi
from languages import texts
from places import places
from server import server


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

    def test_hidden_cheaper_price_is_found(self):
        sid = self.create().get_json()["id"]
        k = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(500, dep, ret)])["flights"][0]
        fid = self.post("", flight=k["id"]).get_json()["id"]
        self.post("/%d/check" % fid)
        self.check_favorites([[flight(500, k["dep"], k["ret"])]], lower=lambda *_, price_to: [flight(430, k["dep"], k["ret"])] if price_to >= 430 else [])
        f = self.one(fid)
        self.assertEqual((f["current"]["price"], f["current"]["lowest"], f["gone"]), (430, 430, False))
        self.http.delete("/api/favorites/%d" % fid, headers=self.head)

    def test_verified_price_is_the_main_one(self):
        sid = self.create().get_json()["id"]
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(500, dep, ret)])
        k = data["flights"][0]
        db.save_flights(sid, k["dep"], k["ret"], k["origin"], "skyscanner", [flight(430, k["dep"], k["ret"])], lowest=430)
        sky = next(f for f in db.get_flights(sid) if f["source"] == "skyscanner")
        f = self.one(self.post("", flight=sky["id"]).get_json()["id"])
        self.assertEqual((f["current"]["value"], f["sky"]["value"], f["sky_previous"], f["kiwi_change"], f["hit"]), (500, 430, None, 0, False))

        asked, seen, fid = [], {}, f["id"]
        say = lambda: system.news(server.watched(), seen, texts.load("sk"), lambda e: rates.money(e, "EUR"))

        class Window:
            states = staticmethod(lambda group, number: {})
            add = staticmethod(lambda key, dep, ret, url, save: asked.append(save))

        def check(price, at):
            self.post("/%d/check" % fid)
            self.check_favorites([[flight(price, k["dep"], k["ret"])]])
            db.set_favorite(fid, checked_at=at)
            server.verify_hits()
        say()
        with mock.patch.object(server, "verifier", Window), mock.patch.dict(server.tried, clear=True):
            check(495, "2099-01-01T10:00:00")  # drobná zmena okno neotvorí
            self.assertEqual((self.one(fid)["kiwi_change"], len(asked)), (-5, 0))
            self.assertIn("Kiwi 495 €, o 5 € menej", say()[1])
            check(450, "2099-01-01T11:00:00")
            self.assertEqual((self.one(fid)["kiwi_change"], len(asked)), (-50, 1))
            server.verify_hits()
            check(450, "2099-01-01T12:00:00")
            self.assertEqual(len(asked), 1)  # kým sa cena znova nepohne, okno sa už neotvorí
            asked[0]([flight(390, k["dep"], k["ret"], out_dep=k["dep"] + "T06:00")], False)  # presne tento let tam nie je
            f = self.one(fid)
            self.assertEqual((f["sky"]["value"], f["sky"]["price"], f["sky_previous"]["value"], f["kiwi_change"], f["hit"]), (390, None, 430, 0, False))
            self.assertIsNone(say())  # overenie nie je zlacnenie
        self.http.delete("/api/favorites/%d" % fid, headers=self.head)

    def test_same_price_does_not_fill_the_history(self):
        sid = self.create().get_json()["id"]
        k = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(500, dep, ret)])["flights"][0]
        fid = self.post("", flight=k["id"]).get_json()["id"]
        kiwi_prices = lambda: [p["value"] for p in self.one(fid)["prices"] if p["source"] == "kiwi"]
        for price in (500, 500, 500, 480, 480, 480, 500):
            self.post("/%d/check" % fid)
            self.check_favorites([[flight(price, k["dep"], k["ret"])]])
        self.assertEqual(kiwi_prices(), [500, 500, 480, 480, 500])
        self.http.delete("/api/favorites/%d" % fid, headers=self.head)

    def test_watching_goes_on_by_itself(self):
        sid = self.create().get_json()["id"]
        k = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(500, dep, ret)])["flights"][0]
        fid, worker = self.post("", flight=k["id"]).get_json()["id"], kiwi.Worker()
        ago = lambda minutes: db.set_favorite(fid, status="idle", checked_at=(datetime.now() - timedelta(minutes=minutes)).isoformat())
        worker.looked, worker.asked = None, mock.Mock()
        ago(50)
        worker.watch_step()
        self.assertEqual((self.one(fid)["status"], worker.liked.is_set()), ("idle", False))
        ago(61)
        worker.watch_step()
        self.assertEqual(self.one(fid)["status"], "idle")  # či je niečo na rade, sa pozerá raz za päť minút
        worker.looked -= kiwi.LOOK_EVERY + 1
        worker.watch_step()
        self.assertEqual((self.one(fid)["status"], worker.liked.is_set()), ("queued", True))
        with mock.patch.object(worker, "watch_step", side_effect=[sqlite3.OperationalError("database is locked"), SystemExit]) as step, mock.patch.object(kiwi.time, "sleep"), self.assertLogs(level="WARNING"):
            thread = threading.Thread(target=worker.watch_routes)  # ako v appke: vlastné vlákno má vlastnú rezervu otázok
            thread.start(), thread.join(10)  # zamknutá databáza sledovanie nezastaví
        self.assertFalse(thread.is_alive())
        self.assertEqual(step.call_count, 2)
        with mock.patch.object(worker, "check_favorites", side_effect=[sqlite3.OperationalError("database is locked"), SystemExit]) as check, mock.patch.object(kiwi.time, "sleep"), self.assertLogs(level="WARNING"):
            thread = threading.Thread(target=worker.watch_favorites)
            thread.start(), thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(check.call_count, 2)
        self.http.delete("/api/favorites/%d" % fid, headers=self.head)

    def test_search_does_not_wait_for_favorites(self):
        sid = self.create().get_json()["id"]
        k = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(500, dep, ret)])["flights"][0]
        fid, worker, other = self.post("", flight=k["id"]).get_json()["id"], kiwi.Worker(), self.create(nights=6).get_json()["id"]
        db.set_favorite(fid, status="queued")
        with mock.patch.object(worker, "process") as process:
            worker.step()
        self.assertEqual((process.call_args.args, self.one(fid)["status"]), ((other,), "queued"))
        self.run_worker(other, lambda p, o, dep, ret, ret_to=None: [flight(500, dep, ret)])
        self.assertEqual(self.one(fid)["status"], "queued")  # kontroluje ich vlastné vlákno
        for path in ("/check", "/%d/check" % fid):
            db.set_favorite(fid, status="idle", checked_at="2020-01-01T10:00:00")
            server.worker.liked.clear()
            self.post(path)
            self.assertEqual((self.one(fid)["status"], server.worker.liked.is_set()), ("queued", True), path)
        self.http.delete("/api/favorites/%d" % fid, headers=self.head)

    def test_baggage_in_the_price(self):
        def saved(answer, source="kiwi", **over):
            sid = self.create(**over).get_json()["id"]
            data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(500, dep, ret, **answer)])
            k = data["flights"][0]
            if source == "skyscanner":
                db.save_flights(sid, k["dep"], k["ret"], k["origin"], "skyscanner", [flight(430, k["dep"], k["ret"])], lowest=430)
                k = next(f for f in db.get_flights(sid) if f["source"] == "skyscanner")
            return self.post("", flight=k["id"]).get_json()["id"], k
        bags = lambda fid: tuple(self.one(fid)["bags"][k] for k in ("cabin", "checked", "people"))
        none, k = saved(dict(cabin_bags=0, checked_bags=0), adults=2)
        self.assertEqual(bags(none), (0, 0, 2))
        self.post("/%d/check" % none)  # aerolinka zmenila, čo je v cene
        self.check_favorites([[flight(500, k["dep"], k["ret"], cabin_bags=2, checked_bags=0)]])
        self.assertEqual(bags(none), (2, 0, 2))
        self.post("/%d/check" % none)  # Kiwi o batožine mlčí, platí, čo sa vie
        self.check_favorites([[flight(500, k["dep"], k["ret"])]])
        self.assertEqual(bags(none), (2, 0, 2))
        asked, _ = saved(dict(cabin_bags=3, checked_bags=1), adults=2, children=1, child_ages=[5], bags=["checked"])
        self.assertEqual(bags(asked), (3, 3, 3))  # pýtaná batožina je v cene pre každého
        sky, _ = saved(dict(cabin_bags=1, checked_bags=0), "skyscanner", nights=7)
        self.assertEqual(bags(sky), (1, 0, 1))  # Skyscanner ju nepíše, povie ju ten istý let z Kiwi
        blank, k = saved({}, nights=8)
        self.assertEqual(bags(blank), (None, None, 1))
        old = db.get_favorite(blank)  # uložené staršou verziou: údaj je iba pri cene
        db.set_favorite(blank, flight=json.dumps({x: v for x, v in old["flight"].items() if not x.endswith("_bags")}))
        db.add_favorite_price(blank, "kiwi", 500, 500, flight(500, k["dep"], k["ret"], cabin_bags=1, checked_bags=1))
        self.assertEqual(bags(blank), (1, 1, 1))
        for fid in (none, asked, sky, blank):
            self.http.delete("/api/favorites/%d" % fid, headers=self.head)

    def test_stops_on_the_way(self):
        sid = self.create(nights=11).get_json()["id"]
        via = dict(out_stops=1, in_stops=2, out_via="PEK", in_via="SIN, ATH", out_min=850, in_min=2000)
        k = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(500, dep, ret, **via)])["flights"][0]
        fid = self.post("", flight=k["id"]).get_json()["id"]
        way = self.one(fid)["way"]  # vo výsledkoch hľadania prestupy nie sú, zatiaľ sa vie iba kde
        self.assertEqual((way["out"], [s["city"] for s in way["in"]["stops"]]), ({"path": None, "stops": [{"city": places.of_airport("PEK")["label"], "wait": None}]}, ["Singapur", "Atény"]))

        one = lambda a, b, dep, arr, mins, **more: dict({"from": a, "to": b, "dep": dep, "arr": arr, "min": mins, "airline": "Air China", "number": "CA1", "from_city": "X", "to_city": "X", "from_name": "X", "to_name": "Capital"}, **more)
        there = [one("VIE", "PEK", k["dep"] + "T10:00", k["dep"] + "T12:00", 550), one("PEK", "NRT", k["dep"] + "T13:20", k["dep"] + "T20:00", 220)]
        back = [one("HND", "SIN", k["ret"] + "T10:00", k["ret"] + "T12:00", 435), one("SIN", "ATH", k["ret"] + "T14:00", k["ret"] + "T16:00", 720), one("ATH", "VIE", k["ret"] + "T17:00", k["ret"] + "T20:00", 130)]
        same = flight(500, k["dep"], k["ret"], **via, out_path=there, in_path=back)
        self.post("/%d/check" % fid)
        self.check_favorites([[dict(same, price=480, out_via="DOH", out_path=None), same]])  # rovnaké časy, ale prestup inde
        f = self.one(fid)
        self.assertEqual(f["current"]["price"], 480)
        self.assertEqual(f["way"]["out"]["stops"], [{"city": places.of_airport("PEK")["label"], "wait": 80, "night": False, "move": False}])
        self.assertEqual([(s["from"]["code"], s["to"]["code"], s["to"]["name"], s["number"], s["min"]) for s in f["way"]["out"]["path"]], [("VIE", "PEK", "Capital", "CA1", 550), ("PEK", "NRT", "Capital", "CA1", 220)])
        self.assertEqual([s["wait"] for s in f["way"]["in"]["stops"]], [120, 60])
        self.assertFalse(any(key in (p["lowest_flight"] or {}) for p in f["prices"] for key in db.PATHS))  # pri cenách by iba zaberali miesto
        self.post("/%d/check" % fid)
        self.check_favorites([[flight(500, k["dep"], k["ret"], **via)]])
        self.assertEqual(self.one(fid)["way"], f["way"])  # čo Kiwi nepovie, ostane, ako bolo
        self.http.delete("/api/favorites/%d" % fid, headers=self.head)

    def test_waiting_between_flights(self):
        def way(*flights, **over):
            path = [{"from": a, "to": b, "dep": dep, "arr": arr, "min": mins} for a, b, dep, arr, mins in flights]
            return server._way_of(dict({"out_stops": len(path) - 1, "out_path": path}, **over), "out")
        stop = lambda *a, **k: [(s["wait"], s["night"], s["move"]) for s in way(*a, **k)["stops"]]
        first = ("BUD", "PEK", "2027-09-12T20:20", "2027-09-13T11:30", 550)
        self.assertEqual(stop(first, ("PEK", "HND", "2027-09-13T12:50", "2027-09-13T17:30", 220), out_min=850), [(80, False, False)])
        self.assertEqual(stop(first, ("PEK", "HND", "2027-09-14T09:50", "2027-09-14T14:30", 220)), [(1340, True, False)])
        self.assertEqual(stop(("VIE", "NRT", "2027-09-12T10:00", "2027-09-13T00:30", 700), ("HND", "KIX", "2027-09-13T04:00", "2027-09-13T05:10", 70)), [(210, True, True)])
        self.assertEqual(stop(("VIE", "FRA", "2027-10-30T21:00", "2027-10-30T22:30", 90), ("FRA", "NRT", "2027-10-31T06:00", "2027-11-01T01:00", 700), out_min=1300), [(510, True, False)])  # v noci sa hodiny posunuli o hodinu
        self.assertEqual(stop(first, ("PEK", "HND", "2027-09-13T12:50", "2027-09-13T17:30", 220), out_min=99), [(80, False, False)])  # celkový čas nesedí, platia hodiny odletu a príletu
        self.assertIsNone(server._way_of({"out_stops": 0}, "out"))
        self.assertIsNone(server._way_of({"out_stops": None}, "out"))
        for broken in ("x", [], [{}], [{"from": "VIE"}, 5], [{"from": "VIE", "to": "<b>", "dep": "2027-09-12T10:00", "arr": "2027-09-12T10:00"}] * 2):  # riadok z účtu môže byť hocijaký
            self.assertEqual(server._way_of({"out_stops": 1, "out_via": None, "out_path": broken}, "out"), {"path": None, "stops": []})
        odd = way(("BUD", "XXX", "2027-09-12T10:00", "2027-09-12T12:00", "550"), ("XXX", "HND", "2027-09-12T13:00", "2027-09-12T17:30", 220))
        self.assertEqual((odd["stops"][0]["city"], odd["path"][0]["min"], odd["path"][0]["airline"]), ("XXX", None, None))

    def test_city_of_the_flight(self):
        sid = self.create().get_json()["id"]
        k = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(500, dep, ret)])["flights"][0]
        fid = self.post("", flight=k["id"]).get_json()["id"]
        saved = db.get_favorite(fid)

        def city(kind, code, lands, lang="en"):
            places.use(lang)
            db.set_favorite(fid, flight=json.dumps(dict(saved["flight"], out_to=lands)), params=json.dumps(dict(saved["params"], dest=places.known({"type": kind, "kiwi": code}))))
            return tuple(self.one(fid)["place"][x] for x in ("key", "label", "country"))
        try:
            osaka = ("Osaka", "Osaka", "Japan")
            self.assertEqual([city("city", "Osaka", "KIX"), city("airport", "KIX", "KIX"), city("country", "JP", "ITM")], [osaka] * 3)  # jedno mesto, akokoľvek sa hľadalo
            self.assertEqual(city("country", "JP", "NRT"), ("Tokyo", "Tokyo", "Japan"))
            self.assertEqual(city("airport", "NQZ", "NQZ"), ("NQZ", "Astana", "Kazakhstan"))
            self.assertEqual(city("city", "Tokyo", "HND", "sk"), ("Tokyo", "Tokio", "Japonsko"))
            self.assertEqual(city("city", "Osaka", None), osaka)      # staré uloženie bez letiska príletu
            self.assertEqual(city("airport", "KIX", "XXX"), osaka)    # letisko, ktoré appka nepozná
        finally:
            places.use("sk")
            self.http.delete("/api/favorites/%d" % fid, headers=self.head)

    def test_big_search_keeps_the_favourite(self):
        sid = self.create(nights=9).get_json()["id"]
        k = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(900, dep, ret, out_dep=dep + "T21:00", out_min=700)])["flights"][0]
        many = [flight(500, k["dep"], k["ret"], out_dep="%sT%02d:00" % (k["dep"], 6 + n), out_min=400 - n) for n in range(9)] + [flight(900, k["dep"], k["ret"], out_dep=k["dep"] + "T21:00", out_min=700)]
        job = dict(search_id=sid, dep=k["dep"], ret=k["ret"], origin=k["origin"], rough=0)
        kept = lambda: [f["out_dep"][11:13] for f in db.get_flights(sid) if (f["dep"], f["ret"]) == (k["dep"], k["ret"])]
        kiwi.Worker.save(params(jobs=500), job, many)
        self.assertEqual(kept(), ["14", "13", "12", "11", "10"])  # z rovnako drahých ostanú najkratšie
        fid = self.post("", flight=next(f["id"] for f in db.get_flights(sid))).get_json()["id"]
        flight_21 = {x: v for x, v in many[-1].items()}
        db.set_favorite(fid, flight=json.dumps(flight_21))
        kiwi.Worker.save(params(jobs=500), job, many)
        self.assertEqual(kept(), ["14", "13", "12", "11", "10", "21"])
        self.http.delete("/api/favorites/%d" % fid, headers=self.head)

    def test_with_a_stop_only_ignores_direct_flights(self):
        sid = self.create(kinds="via").get_json()["id"]
        via = dict(out_stops=1, in_stops=1, out_dep="2027-05-01T07:00")
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(200, dep, ret), flight(400, dep, ret, **via)])
        self.assertEqual({f["price"] for f in data["flights"]}, {400})
        k = data["flights"][0]
        fid = self.post("", flight=k["id"]).get_json()["id"]
        self.assertEqual((self.one(fid)["current"]["value"], self.one(fid)["current"]["lowest"]), (400, 400))
        self.post("/%d/check" % fid)
        self.check_favorites([[flight(150, k["dep"], k["ret"]), flight(390, k["dep"], k["ret"], **via)]])
        self.assertEqual((self.one(fid)["current"]["price"], self.one(fid)["current"]["lowest"]), (390, 390))
        self.http.delete("/api/favorites/%d" % fid, headers=self.head)
