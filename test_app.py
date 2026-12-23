"""Testy bez internetu: python -m unittest test_app"""
import os
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

os.environ["LETENKY_DATA"] = tempfile.mkdtemp()
import db
import kiwi
import places
import server
import skyscanner

CARD_TWO = {"a11y": """Možnosť letu č. 3: 746 € za cestujúceho. Celková cena 1\u00a0492 €.
Odlet so spoločnosťou Scoot.
Odlet z mesta Viedeň o 12:10, prílet do mesta Tokio Narita o 11:15, o 2 dni neskôr.
Nepriamy let trvajúci 40 hod. 5 min. s/so 2 prestupmi v mestách Singapur Changi, Tchaj-pej Tchaj-wan Taoyuan.
Prílet so spoločnosťou Scoot.
Odlet z mesta Tokio Haneda o 2:15, prílet do mesta Viedeň o 8:55, o deň neskôr.
Nepriamy let trvajúci 37 hod. 40 min. s jedným prestupom v meste Singapur Changi.
Ceny zahŕňajú dane a poplatky.""",
            "card": "12:10\nVIE\n40 h 05 min\n2 medzipristátia\n \nSIN\n, \nTPE\n11:15\n+2\nNRT\n2:15\nHND\n37 h 40 min\n1 medzipristátie\n \nSIN\n8:55\n+1\nVIE\n+32 % CO₂e"}
CARD_DIRECT = {"a11y": """Možnosť letu č. 1: Celková cena 978 €.
Odlet so spoločnosťou ANA (All Nippon Airways).
Odlet z mesta Viedeň o 11:25, prílet do mesta Tokio Haneda o 6:55, o deň neskôr.
Priamy let trvajúci 12 hod. 30 min..
Prílet so spoločnosťou Wizz Air Malta, Malta Air.
Odlet z mesta Londýn Luton o 15:15, prílet do mesta Bratislava o 23:10.
Priamy let trvajúci 14 hod.
Ceny zahŕňajú dane a poplatky.""", "card": "VIE\nHND\nLTN\nBTS"}


def params(**over):
    base = {"origin": places.find("viedeň")[0], "dest": places.find("tokio")[0], "nights": 20, "adults": 1, "children": 0,
            "infants": 0, "cabin": "economy", "max_stops": None, "self_transfer": False,
            "date_from": (date.today() + timedelta(30)).isoformat(), "date_to": (date.today() + timedelta(55)).isoformat()}
    return dict(base, **over)


def flight(price, dep="2027-05-01", ret="2027-05-21", **over):
    return dict({"price": price, "airlines": "Scoot", "out_from": "VIE", "out_to": "NRT", "in_from": "HND", "in_to": "VIE", "out_dep": dep + "T10:00", "out_arr": dep + "T20:00",
                 "in_dep": ret + "T10:00", "in_arr": ret + "T20:00", "out_min": 100, "in_min": 100, "out_stops": 0, "in_stops": 0}, **over)


class Skyscanner(unittest.TestCase):
    def test_card_with_stops(self):
        f = skyscanner.parse_card(CARD_TWO, "2027-09-14", "2027-10-04", "u")
        self.assertEqual((f["price"], f["airlines"]), (1492, "Scoot"))
        self.assertEqual((f["out_dep"], f["out_arr"]), ("2027-09-14T12:10", "2027-09-16T11:15"))
        self.assertEqual((f["out_min"], f["out_stops"], f["out_via"], f["out_to"]), (2405, 2, "SIN, TPE", "NRT"))
        self.assertEqual((f["in_arr"], f["in_min"], f["in_stops"], f["in_from"]), ("2027-10-05T08:55", 2260, 1, "HND"))

    def test_direct_card(self):
        f = skyscanner.parse_card(CARD_DIRECT, "2027-09-14", "2027-10-04", "u")
        self.assertEqual((f["price"], f["out_stops"], f["out_min"], f["in_min"]), (978, 0, 750, 840))
        self.assertEqual(f["airlines"], "ANA (All Nippon Airways), Wizz Air Malta, Malta Air")
        self.assertEqual(f["in_arr"], "2027-10-04T23:10")

    def test_unknown_card_is_skipped(self):
        page = {"cards": [{"a11y": "Reklama", "card": ""}, CARD_DIRECT]}
        self.assertEqual(len(skyscanner.parse_page(page, "2027-09-14", "2027-10-04", "u")), 1)

    def test_url(self):
        url = skyscanner.build_url(params(adults=2, children=1, infants=1, max_stops=1), "2027-08-20", "2027-09-09")
        self.assertIn("/vie/tyoa/270820/270909/?adultsv2=2&cabinclass=economy", url)
        self.assertTrue(url.endswith("&childrenv2=8%7C1&stops=!twoPlusStops"))

    def test_country_uses_airport_of_flight(self):
        p = params(dest=places.find("japonsko")[0])
        self.assertIsNone(skyscanner.build_url(p, "2027-08-20", "2027-09-09"))
        self.assertIn("/vie/osaa/", skyscanner.build_url(p, "2027-08-20", "2027-09-09", "VIE", "KIX"))
        self.assertIn("/vie/cts/", skyscanner.build_url(p, "2027-08-20", "2027-09-09", "VIE", "CTS"))


class App(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init()
        cls.http = server.app.test_client()
        cls.head = {"X-Letenky": "1"}

    def create(self, **over):
        return self.http.post("/api/searches", json=params(**over), headers=self.head)

    def test_user_example_has_64_dates(self):
        jobs = server.plan_jobs(date(2027, 8, 20), date(2027, 11, 11), 20, 20, ["VIE"])
        self.assertEqual((len(jobs), jobs[0], jobs[-1]), (64, ("2027-08-20", "2027-09-09", None, "VIE", 0), ("2027-10-22", "2027-11-11", None, "VIE", 0)))

    def test_range_and_more_airports(self):
        jobs = server.plan_jobs(date(2027, 5, 1), date(2027, 5, 21), 16, 18, ["VIE", "BTS"])
        rough, exact = [j for j in jobs if j[4]], [j for j in jobs if not j[4]]
        self.assertEqual(len(rough), 5)                    # 1. až 5. mája sa zmestí aspoň 16 dní
        self.assertEqual(rough[0], ("2027-05-01", "2027-05-17", "2027-05-19", "VIE,BTS", 1))
        self.assertEqual(rough[-1][1:3], ("2027-05-21", "2027-05-21"))
        self.assertEqual(len(exact), 2 * (3 + 3 + 3 + 2 + 1))
        self.assertTrue(all(j[1] <= "2027-05-21" for j in exact))

    def test_range_search_goes_from_rough_to_exact(self):
        first = date.today() + timedelta(30)
        sid = self.create(nights=5, nights_to=6, nearby=[places.known({"type": "airport", "kiwi": "BTS"})], date_from=first.isoformat(), date_to=(first + timedelta(7)).isoformat()).get_json()["id"]
        calls = []

        def answer(p, origin, dep, ret, ret_to=None, **more):
            calls.append((origin, dep, ret, ret_to))
            if ret_to:  # druhý deň odletu vyzerá najlacnejšie, presné ceny majú začať ním
                return [flight(300 if dep != (first + timedelta(1)).isoformat() else 100, dep, ret, out_from="BTS", in_to="BTS")]
            return [flight(90 if origin == "VIE" else 95, dep, ret, out_from=origin, in_to=origin)]
        data = self.run_worker(sid, answer)
        self.assertEqual([c[3] is not None for c in calls], [True] * 3 + [False] * 10)
        self.assertEqual(calls[3][1], (first + timedelta(1)).isoformat())
        self.assertEqual((data["status"], data["done"], data["total"]), ("done", 13, 13))
        self.assertEqual(len(data["flights"]), 10)  # hrubé ceny nahradili presné
        self.assertEqual({f["origin"] for f in data["flights"]}, {"VIE", "BTS"})
        self.http.post("/api/searches/%d/refresh" % sid, headers=self.head)
        self.assertEqual(self.http.get("/api/searches/%d" % sid).get_json()["rough_left"], 0)  # pri obnove sa hrubý prechod nerobí
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_validation(self):
        for bad in ({"origin": None}, {"nights": 0}, {"nights": "20"}, {"date_from": "2020-01-01"}, {"date_to": ""}, {"nights": 60},
                    {"adults": 0}, {"infants": 2}, {"cabin": "x"}, {"dest": places.find("viedeň")[0]},
                    {"nights_to": 10}, {"nights_to": 90}, {"children": 1, "child_ages": [1]}, {"children": 1, "child_ages": [5, 6]}, {"nearby": [{"type": "airport", "kiwi": "XXX"}]},
                    {"origin": places.known({"type": "airport", "kiwi": "HND"})}, {"nearby": [places.known({"type": "airport", "kiwi": "NRT"})]}):
            res = self.create(**bad)
            self.assertEqual(res.status_code, 400, bad)
            self.assertTrue(res.get_json()["error"])

    def test_settings_are_saved_and_checked(self):
        post = lambda data: self.http.post("/api/settings", json=data, headers=self.head)
        self.assertIn('<html lang="sk" data-theme="system" data-window="browser">', self.http.get("/").get_data(as_text=True))
        self.assertEqual(post({"theme": "light", "lang": "en", "volume": 0}).get_json(), {"theme": "light", "lang": "en", "sound": "cabin", "volume": 0, "window": "window"})
        page = self.http.get("/").get_data(as_text=True)
        self.assertIn('<html lang="en" data-theme="light" data-window="browser">', page)
        self.assertIn('"sound": "cabin"', page)
        for bad in ({"theme": "x"}, {"volume": 101}, {"volume": True}, {"other": 1}):
            self.assertEqual(post(bad).status_code, 400, bad)
        post({"theme": "dark", "lang": "sk", "volume": 70})

    def test_places_in_both_languages(self):
        self.assertEqual(places.find("vienna")[0], places.find("viedeň")[0])
        first = lambda q, **k: places.find(q, **k)[0]["label"]
        for typed, expected in (("vi", "Viedeň (VIE)"), ("koš", "Košice (KSC)"), ("kos", "Košice (KSC)"), ("ko", "Košice (KSC)"), ("b", "Bratislava (BTS)"), ("bu", "Budapešť (BUD)")):
            self.assertEqual(first(typed, origin=True), expected, typed)
        for typed, expected in (("vi", "Viedeň (VIE)"), ("wien", "Viedeň (VIE)"), ("nyc", "New York"), ("usa", "Spojené štáty (USA)"), ("uk", "Spojené kráľovstvo"), ("england", "Anglicko"),
                                ("kret", "Kréta"), ("sicily", "Sicília"), ("kanar", "Kanárske ostrovy"), ("barcelna", "Barcelona (BCN)"), ("lon", "Londýn"), ("kos", "Kos (KGS)"), ("koš", "Košice (KSC)")):
            self.assertEqual(first(typed), expected, typed)
        self.assertTrue(places.find("ralph wien memorial")[0]["weak"])
        self.assertEqual([p["kiwi"] for p in places.nearby(places.known({"type": "airport", "kiwi": "VIE"}))][:2], ["BTS", "BRQ"])
        self.assertEqual((places.find("japan")[0]["label"], places.find("japan")[0]["label_en"]), ("Japonsko", "Japan"))
        sid = db.create_search("staré", params(origin={"type": "airport", "kiwi": "VIE", "label": "Viedeň (VIE)"}), [("2027-01-01", "2027-01-05", None, "VIE", 0)])
        self.assertEqual(self.http.get("/api/searches/%d" % sid).get_json()["params"]["origin"]["label_en"], "Vienna (VIE)")
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_foreign_requests_are_blocked(self):
        self.assertEqual(self.http.post("/api/searches", json=params()).status_code, 403)
        self.assertEqual(self.http.get("/api/searches", headers={"Host": "zla-stranka.sk"}).status_code, 403)

    def run_worker(self, search_id, side_effect):
        with mock.patch.object(kiwi, "search", side_effect=side_effect), mock.patch.object(kiwi.time, "sleep"):
            kiwi.Worker().process(search_id)
        return self.http.get("/api/searches/%d" % search_id).get_json()

    def test_whole_flow(self):
        sid = self.create().get_json()["id"]
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(900, dep, ret), flight(800, dep, ret)])
        self.assertEqual((data["status"], len(data["days"]), len(data["flights"])), ("done", 6, 12))
        dep = data["days"][0]["dep"]
        fid = data["flights"][0]["id"]
        self.assertEqual(data["flights"][0]["dep"], dep)
        self.assertEqual(self.http.post("/api/flights/%d/manual" % fid, json={"price": 700}, headers=self.head).status_code, 200)
        self.http.post("/api/searches/%d/refresh" % sid, headers=self.head)
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(850, dep, ret)])
        self.assertEqual(sorted(f["price"] for f in data["flights"] if f["dep"] == dep), [700, 850])  # overená cena ostala
        fid = next(f["id"] for f in data["flights"] if f["dep"] == dep)
        history = self.http.get("/api/flights/%d/history" % fid).get_json()
        self.assertEqual([h["price"] for h in history], [800, 700, 850])
        self.http.delete("/api/searches/%d" % sid, headers=self.head)
        self.assertEqual(self.http.get("/api/searches/%d" % sid).status_code, 404)
        self.assertEqual(db.get_flights(sid), [])

    def test_open_jaw_does_not_drive_verification(self):
        sid = self.create(dest=places.find("japonsko")[0]).get_json()["id"]
        jaw = dict(flight(500), out_to="HND", in_from="KIX")
        normal = dict(flight(600), out_to="KIX", in_from="KIX")
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [jaw, normal])
        self.assertEqual([f["open_jaw"] for f in data["flights"][:1]], [True])
        fid = data["flights"][-1]["id"]
        self.assertIn("/vie/osaa/", self.http.get("/api/flights/%d/skyscanner" % fid).headers["Location"])
        history = self.http.get("/api/flights/%d/history" % fid).get_json()
        self.assertEqual(history[0]["price"], 600)
        self.assertTrue(places.same_city("HND", "NRT"))

    def test_errors_stop_and_can_continue(self):
        sid = self.create().get_json()["id"]
        data = self.run_worker(sid, kiwi.KiwiError("Kiwi neodpovedá"))
        self.assertEqual((data["status"], [d["status"] for d in data["days"]].count("error")), ("error", 4))
        self.http.post("/api/searches/%d/continue" % sid, headers=self.head)
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(500, dep, ret)])
        self.assertEqual((data["status"], {d["status"] for d in data["days"]}), ("done", {"ok"}))

    def test_stop(self):
        sid = self.create().get_json()["id"]

        def one_then_stop(p, o, dep, ret, ret_to=None):
            self.http.post("/api/searches/%d/stop" % sid, headers=self.head)
            return [flight(1)]
        data = self.run_worker(sid, one_then_stop)
        self.assertEqual((data["status"], [d["status"] for d in data["days"]].count("ok")), ("stopped", kiwi.AT_ONCE))  # začatá trojica sa dokončí

    def test_direct_and_connecting_flights(self):
        direct, via = [flight(100 + i, out_dep="2027-05-01T%02d:00" % i, codes=["FR"]) for i in range(15)], [flight(50 + i, out_stops=1, out_dep="2027-05-01T%02d:30" % i) for i in range(15)]
        ask = lambda kinds, answers: self.fetched(params(kinds=kinds), answers)
        got, calls = ask("both", [via, direct[:1]])            # najlacnejšie sú len s prestupom, priamy sa dohľadá
        self.assertEqual((len(got), sum(map(kiwi.is_direct, got)), kiwi.kinds(calls[1].args[0])), (16, 1, "direct"))
        got, calls = ask("both", [direct, via[:1]])            # a naopak
        self.assertEqual((len(got), calls[1].kwargs["exclude_airlines"]), (16, "FR"))
        self.assertEqual(len(ask("both", [direct[:3]])[1]), 1)  # neúplná odpoveď znamená, že viac letov nie je
        got, _ = ask("via", [direct[:3] + via[:2]])
        self.assertEqual(len(got), 2)
        self.assertEqual(kiwi._common(params(kinds="direct"))["max_sector_stopovers"], 0)
        self.assertNotIn("max_sector_stopovers", kiwi._common(params(kinds="both")))
        self.assertTrue(skyscanner.build_url(params(kinds="via", max_stops=1), "2027-08-20", "2027-09-09").endswith("&stops=!direct,!twoPlusStops"))
        self.assertTrue(skyscanner.build_url(params(max_stops=0), "2027-08-20", "2027-09-09").endswith("&stops=!oneStop,!twoPlusStops"))

    def fetched(self, p, answers):
        with mock.patch.object(kiwi, "search", side_effect=answers) as search:
            return kiwi.fetch_kinds(p, "VIE", "2027-05-01", "2027-05-21"), search.call_args_list

    def test_verifying_direct_keeps_the_rest(self):
        sid = self.create().get_json()["id"]
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(500, dep, ret, out_stops=1, in_from="NRT"), flight(900, dep, ret, in_from="NRT")])
        k = data["flights"][0]
        where = (sid, k["dep"], k["ret"], k["origin"], "skyscanner")
        prices = lambda: sorted(f["price"] for f in db.get_flights(sid) if f["source"] == "skyscanner")
        db.save_flights(*where, [flight(450, out_stops=1)])
        db.save_flights(*where, [flight(800)], only="direct")
        self.assertEqual(prices(), [450, 800])
        self.assertEqual(sorted((r["sky"], r["kiwi"]) for r in db.price_pairs()), [(450, 500), (800, 900)])
        db.save_flights(*where, [flight(440, out_stops=1)], only="via")
        self.assertEqual(prices(), [440, 800])
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_calendar_prices(self):
        cal, first = server.dayprices.DayPrices(), date.today() + timedelta(40)
        day = lambda i: (first + timedelta(i)).isoformat()
        p = server._with_places({"params": params(nights=5, nights_to=5, nearby=[])})["params"]
        view = cal.view(p, first, first + timedelta(5))
        self.assertEqual((view["days"], view["left"]), ({}, 2 + 6))  # dve trojice rýchlo, potom šesť dní presne
        with mock.patch.object(kiwi, "quick", return_value=[flight(300, day(1), day(6)), flight(350, day(1), day(6))]):
            cal.load(cal.plan[0], p, "quick", first, first + timedelta(2))
        with mock.patch.object(kiwi, "search", side_effect=[[flight(280, day(1), day(6))], []]):
            cal.load(cal.plan[0], p, "exact", first + timedelta(1), first + timedelta(1))
            cal.load(cal.plan[0], p, "exact", first, first)
        with mock.patch.object(kiwi, "quick", return_value=[flight(300, day(1), day(6))]):
            cal.load(cal.plan[0], p, "quick", first, first + timedelta(2))  # rýchla cena presnú neprepíše
        self.assertEqual(cal.view(p, first, first + timedelta(5))["days"], {day(0): {"price": None, "exact": 1}, day(1): {"price": 280, "exact": 1}})
        sid = self.create(nights=5, date_from=day(3), date_to=day(8)).get_json()["id"]
        self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(210, dep, ret)])
        view = server.dayprices.DayPrices().view(p, first, first + timedelta(5))
        self.assertEqual((view["days"][day(3)]["price"], view["left"]), (210, 2 + 3))  # hotové hľadanie sa využije
        body = dict(params(nights=5), **{"from": day(0), "to": day(5)})
        self.assertEqual(self.http.post("/api/calendar", json=body, headers=self.head).status_code, 200)
        self.assertEqual(self.http.post("/api/calendar", json=dict(body, dest=None), headers=self.head).get_json()["error"], "pick_dest")
        self.http.delete("/api/searches/%d" % sid, headers=self.head)
        far = lambda c: places.arrives_later(places.known({"type": "airport", "kiwi": "VIE"}), places.known({"type": "country", "kiwi": c}))
        self.assertEqual([far(c) for c in ("JP", "TH", "GB", "US", "AE")], [1, 1, 0, 0, 0])


    def test_return_to_other_airport_is_not_usual(self):
        self.assertFalse(kiwi.usual(flight(1, out_from="BTS", in_to="KSC")))
        self.assertTrue(kiwi.usual(flight(1, out_to="HND", in_from="NRT")))

    def test_country_tries_one_city_when_all_returns_differ(self):
        jaw, normal = flight(50, out_to="MXP", in_from="FCO"), flight(60, out_to="MXP", in_from="MXP")
        with mock.patch.object(kiwi, "search", side_effect=[[jaw], [normal]]) as search, mock.patch.object(kiwi.time, "sleep"):
            self.assertEqual(kiwi.fetch(params(), "SK", "2027-05-01", "2027-05-05"), [jaw, normal])
        self.assertEqual((search.call_args.args[1], search.call_args.kwargs["dest"]), ("VIE", "MXP"))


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


class OldDatabase(unittest.TestCase):
    def test_days_become_jobs(self):
        with mock.patch.object(db, "DATA_DIR", tempfile.mkdtemp()):
            con = sqlite3.connect(os.path.join(db.DATA_DIR, "letenky.db"))
            con.executescript("""
              CREATE TABLE searches (id INTEGER PRIMARY KEY, name TEXT NOT NULL, params TEXT NOT NULL, status TEXT NOT NULL, error TEXT, created_at TEXT NOT NULL, updated_at TEXT);
              CREATE TABLE days (search_id INTEGER, dep TEXT, ret TEXT, status TEXT, fetched_at TEXT, PRIMARY KEY (search_id, dep));
              CREATE TABLE price_history (search_id INTEGER, dep TEXT, source TEXT, price REAL, at TEXT);
              INSERT INTO searches VALUES (1, 'x', '{"origin": {"kiwi": "VIE"}}', 'done', NULL, '2026-01-01', NULL);
              INSERT INTO days VALUES (1, '2027-01-01', '2027-01-05', 'ok', '2026-12-01'), (1, '2027-01-02', '2027-01-06', 'empty', '2026-12-01');
              INSERT INTO price_history VALUES (1, '2027-01-01', 'kiwi', 99, '2026-12-01');""")
            con.close()
            db.init()
            db.init()  # druhé spustenie nesmie nič pokaziť
            row = db.get_search(1)
            self.assertEqual([(d["dep"], d["ret"], d["status"]) for d in row["days"]], [("2027-01-01", "2027-01-05", "ok"), ("2027-01-02", "2027-01-06", "empty")])
            self.assertEqual([h["price"] for h in db.get_history(1, "2027-01-01", "2027-01-05", "VIE")], [99])


if __name__ == "__main__":
    unittest.main()
