"""Testy bez internetu: python -m unittest test_app"""
import os
import re
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

os.environ["LETENKY_DATA"] = tempfile.mkdtemp()
from database import db
from desktop import system
from flights import kiwi
from places import places
from server import server
from flights import skyscanner

CARD_TWO = {"a11y": """Možnosť letu č. 3: 746 € za cestujúceho. Celková cena 1\u00a0492 €.
Odlet so spoločnosťou Scoot.
Odlet z mesta Viedeň o 12:10, prílet do mesta Tokio Narita o 11:15, o 2 dni neskôr.
Nepriamy let trvajúci 40 hod. 5 min. s/so 2 prestupmi v mestách Singapur Changi, Tchaj-pej Tchaj-wan Taoyuan.
Prílet so spoločnosťou Scoot.
Odlet z mesta Tokio Haneda o 2:15, prílet do mesta Viedeň o 8:55, o deň neskôr.
Nepriamy let trvajúci 37 hod. 40 min. s jedným prestupom v meste Singapur Changi.
Ceny zahŕňajú dane a poplatky.""",
            "card": "12:10\nVIE\n40 h 05 min\n2 medzipristátia\n \nSIN\n, \nTPE\n11:15\n+2\nNRT\n2:15\nHND\n37 h 40 min\n1 medzipristátie\n \nSIN\n8:55\n+1\nVIE\n+32 % CO₂e"}
CARD_ONEWAY = {"a11y": """Možnosť letu č. 4: Celková cena 93 €.
Let so spoločnosťou Norwegian.
Odlet z mesta Viedeň o 15:35, prílet do mesta Londýn Gatwick o 20:10.
Nepriamy let trvajúci 5 hod. 35 min. s jedným prestupom v meste Oslo Gardermoen.
Ceny zahŕňajú dane a poplatky.""", "card": "15:35\nVIE\n5 h 35 min\n1 medzipristátie\n \nOSL\n20:10\nLGW\n+79 % CO₂e"}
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

    def test_one_way(self):
        f = skyscanner.parse_card(CARD_ONEWAY, "2027-05-12", None, "u")
        self.assertEqual((f["price"], f["airlines"], f["out_dep"], f["out_min"], f["out_from"], f["out_via"], f["out_to"]), (93, "Norwegian", "2027-05-12T15:35", 335, "VIE", "OSL", "LGW"))
        self.assertNotIn("in_dep", f)
        self.assertIn("/vie/tyoa/270820/?", skyscanner.build_url(params(oneway=True, nights=0), "2027-08-20", "2027-08-20"))

    def test_changed_page_does_not_wait_for_long(self):
        reads = []

        class Window:
            events = mock.MagicMock()

            def evaluate_js(self, code):
                reads.append(1)
                return '{"ready": false, "loading": false, "prices": 30, "empty": false, "cards": []}'

            def destroy(self):
                pass
        with mock.patch.dict("sys.modules", webview=mock.Mock(create_window=lambda *a, **k: Window())), mock.patch.object(skyscanner.threading, "Event", lambda: mock.Mock(wait=lambda s: False, is_set=lambda: False)):
            with self.assertRaisesRegex(skyscanner.VerifyError, "changed"):
                skyscanner.Verifier.read("u", "2027-05-12", None)
        self.assertEqual(len(reads), skyscanner.CHANGED_AFTER)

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
        cls.head = {"X-Letenky": server.KEY}
        cls.http.environ_base["HTTP_X_LETENKY"] = server.KEY  # stránka appky posiela kľúč vždy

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
        self.assertEqual(post({"theme": "light", "lang": "en", "volume": 0}).get_json(), {"theme": "light", "lang": "en", "sound": "cabin", "volume": 0, "window": "window", "background": "off"})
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
        stranger = server.app.test_client()  # nepozná kľúč
        self.assertEqual(stranger.post("/api/searches", json=params()).status_code, 403)
        self.assertEqual(stranger.get("/api/searches").status_code, 403)
        self.assertEqual(stranger.get("/api/searches", headers={"X-Letenky": "ý"}).status_code, 403)
        self.assertEqual(self.http.get("/api/searches", headers={"Host": "zla-stranka.sk"}).status_code, 403)
        page = stranger.get("/")
        self.assertIn("frame-ancestors 'none'", page.headers["Content-Security-Policy"])
        self.assertIn("script-src 'self';", page.headers["Content-Security-Policy"])
        self.assertIsNone(re.search(r"<script>|<style>| on\w+=", page.get_data(as_text=True)))  # inak by ich pravidlá zablokovali
        with mock.patch.object(server, "frame", mock.Mock()) as frame:  # v okne na ploche sa bez kľúča neotvorí ani stránka
            self.assertEqual((stranger.get("/").status_code, stranger.get("/?k=" + server.KEY).status_code), (403, 200))
            window = lambda action, **data: self.http.post("/api/window/" + action, json=data, headers=self.head).status_code
            self.assertEqual((window("mode", value="small"), window("drag", edge="se", dx=5, dy=-3), window("minimize")), (200, 200, 200))
            self.assertEqual([window("mode", value="x"), window("drag", edge="se", dx="5", dy=1), window("_window"), window("__class__"), window("front")], [400] * 5)
            frame.drag.assert_called_once_with("se", 5, -3)

    def test_broken_requests_never_crash(self):
        big = 2 ** 70
        for path, data in (("searches", [1]), ("searches", "x"), ("searches", 5), ("calendar", []), ("calendar", dict(params(), **{"from": 5, "to": []})), ("settings", [1]), ("settings", {"volume": [1]}), ("settings", {"theme": {}}),
                           ("searches", params(origin={"type": [], "kiwi": {}})), ("searches", params(days=["1"])), ("searches", params(days=5)), ("searches", params(kinds=["x"])), ("searches", params(cabin={})),
                           ("searches", params(date_to="9999-12-31")), ("searches", params(origin=places.find("")[0])), ("favorites", {"flight": "a"}), ("favorites", {"flight": [1]}), ("favorites", {"flight": big}), ("favorites", {"flight": True})):
            res = self.http.post("/api/" + path, json=data, headers=self.head)
            self.assertIn(res.status_code, (400, 404), (path, data))
            self.assertTrue(res.get_json()["error"])
        for path in ("/api/searches/%d" % big, "/api/flights/%d/history" % big, "/../database/db.py", "/static/../database/db.py"):
            self.assertEqual(self.http.get(path).status_code, 404, path)
        self.assertEqual(self.http.post("/api/searches", data=b"x" * 70000, headers=dict(self.head, **{"Content-Type": "application/json"})).status_code, 413)
        self.assertEqual(self.http.get("/static/app.js").headers["Content-Type"].split(";")[0], "text/javascript")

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

    def test_three_departure_places(self):
        """Príklad používateľa: 3 miesta odletu, 12 nocí, 20. 7. až 15. 8."""
        jobs = server.plan_jobs(date(2027, 7, 20), date(2027, 8, 15), 12, 12, ["VIE", "BUD", "London"])
        exact = [j for j in jobs if not j[4]]
        self.assertEqual((len(exact), {j[3] for j in exact}, exact[-1][:2]), (45, {"VIE", "BUD", "London"}, ("2027-08-03", "2027-08-15")))
        place = lambda kind, code: places.known({"type": kind, "kiwi": code})
        more = [place("airport", "BUD"), place("city", "London")]
        sid = self.create(nearby=more).get_json()["id"]
        cost = {"VIE": 100, "BUD": 90, "London": 80}
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [] if ret_to else [flight(cost[o], dep, ret, out_from={"London": "STN"}.get(o, o), in_to={"London": "STN"}.get(o, o), out_to="NRT", in_from="NRT")])
        links = {f["origin"]: self.http.get("/api/flights/%d/skyscanner" % f["id"]).headers["Location"].split("/")[5] for f in data["flights"]}
        self.assertEqual(links, {"VIE": "vie", "BUD": "bud", "London": "lond"})  # odkaz ide z miesta odletu daného letu
        self.http.delete("/api/searches/%d" % sid, headers=self.head)
        self.assertEqual(self.create(nearby=more + [place("airport", "PRG")]).get_json()["error"], "origins")
        p = self.http.get("/api/searches/%d" % self.create(nearby=[place("city", "London"), place("airport", "STN")]).get_json()["id"]).get_json()["params"]
        self.assertEqual([x["kiwi"] for x in p["nearby"]], ["London"])

    def test_one_way_and_chosen_days(self):
        first = date.today() + timedelta(30)
        jobs = server.plan_jobs(first, first + timedelta(13), 0, 0, ["VIE"], [4, 5])
        self.assertEqual((len(jobs), {date.fromisoformat(j[0]).weekday() for j in jobs}, all(j[0] == j[1] for j in jobs)), (4, {4, 5}, True))
        one = lambda price, dep, **k: {key: v for key, v in flight(price, dep, dep, **k).items() if not key.startswith("in_")}
        sid = self.create(oneway=True, nights=None, date_from=first.isoformat(), date_to=(first + timedelta(13)).isoformat(), days=[4, 5]).get_json()["id"]
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [one(60, dep, out_stops=1, out_via="FRA"), one(80, dep)])
        self.assertEqual((data["status"], data["total"], len(data["flights"]), data["params"]["oneway"], data["params"]["days"]), ("done", 4, 8, True, [4, 5]))
        self.assertEqual([kiwi.is_direct(f) for f in data["flights"][::4]], [False, True])
        self.assertFalse(any(f["open_jaw"] for f in data["flights"]))
        fid = self.http.post("/api/favorites", json={"flight": data["flights"][0]["id"]}, headers=self.head).get_json()["id"]
        self.assertNotIn("ret_dtime_from", str(Favorites.check(self, [[one(50, data["flights"][0]["dep"])], []]).call_args) if self.http.post("/api/favorites/%d/check" % fid, headers=self.head) else "")
        self.http.delete("/api/favorites/%d" % fid, headers=self.head)
        self.http.delete("/api/searches/%d" % sid, headers=self.head)
        with mock.patch.object(kiwi, "_call", return_value=[]) as call, mock.patch.object(kiwi.time, "sleep"):
            p = server._with_places({"params": params(oneway=True, days=[0, 6], nights=0, nights_to=0)})["params"]
            kiwi.quick(p, "VIE", first, first + timedelta(2))
            kiwi.search(p, "VIE", first.isoformat(), first.isoformat())
        self.assertEqual(call.call_args_list[0].args[0]["fly_days"], "1,0")  # Kiwi: 0 = nedeľa
        self.assertTrue(all("returnDate" not in c.args[0] and "nights_in_dst_from" not in c.args[0] for c in call.call_args_list))

    def test_anywhere(self):
        europe = next(p for p in places.find("") if p["kiwi"] == "Europe")
        self.assertEqual((places.find("kamkoľvek")[0]["kiwi"], places.find("anywhere")[0]["kiwi"], places.find("hocikam")[0]["kiwi"]), ("anywhere",) * 3)
        self.assertEqual([p for p in places.find("kamkoľvek", origin=True) if p["type"] == "anywhere"], [])
        res = self.create(dest=europe, nights=5)
        self.assertEqual(res.status_code, 201)
        sid, dep = res.get_json()["id"], (date.today() + timedelta(33)).isoformat()
        ret = (date.today() + timedelta(38)).isoformat()

        def quick(p, origins, first, last, dest=None):
            self.assertEqual((origins, first, last), ("VIE", date.today() + timedelta(30), date.today() + timedelta(50)))
            return {"IT": [flight(40, dep, ret, out_to="BGY", in_from="BGY"), flight(45, dep, ret, out_to="NAP", in_from="NAP")], "PL": [flight(55, dep, ret, out_to="KRK", in_from="KRK")]}.get(dest, [])
        with mock.patch.object(kiwi, "quick", side_effect=quick), mock.patch.object(kiwi.time, "sleep"):
            kiwi.Worker().process(sid)
            self.http.post("/api/searches/%d/refresh" % sid, headers=self.head)
            kiwi.Worker().process(sid)  # obnova lety nezdvojí
        data = self.http.get("/api/searches/%d" % sid).get_json()
        self.assertEqual((data["status"], data["total"], [f["price"] for f in data["flights"]]), ("done", len(places.countries(europe, params()["origin"])), [40, 45, 55]))
        self.assertEqual((data["places"]["BGY"]["label"], data["places"]["BGY"]["country_en"], data["places"]["KRK"]["type"]), ("Miláno", "Italy", "airport"))
        self.assertNotIn("AT", places.countries(europe, params()["origin"]))
        self.assertEqual(self.http.post("/api/flights/%d/verify" % data["flights"][0]["id"], headers=self.head).status_code, 400)
        fid = self.http.post("/api/favorites", json={"flight": data["flights"][0]["id"]}, headers=self.head).get_json()["id"]
        f = db.get_favorite(fid)
        self.assertEqual((f["params"]["dest"]["kiwi"], f["prices"][0]["lowest"]), ("Milan", 40))
        self.http.delete("/api/favorites/%d" % fid, headers=self.head)
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_past_days_are_skipped(self):
        day = lambda i: (date.today() + timedelta(i)).isoformat()
        jobs = [(day(i), day(i + 5), None, "VIE", 0) for i in range(-3, 3)]
        sid = db.create_search("x", params(nights=5, date_from=day(-3), date_to=day(7)), jobs)
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(100, dep, ret)])
        self.assertEqual((data["status"], data["done"], [f["dep"] for f in data["flights"]]), ("done", 6, [day(1), day(2)]))
        self.http.post("/api/searches/%d/refresh" % sid, headers=self.head)
        self.assertEqual([j["dep"] for j in db.next_jobs(sid, 10)], [day(1), day(2)])
        old = db.create_search("x", params(nights=5, date_from=day(-9), date_to=day(2)), jobs[:1])
        self.assertEqual(self.http.post("/api/searches/%d/refresh" % old, headers=self.head).get_json()["error"], "all_past")
        self.assertTrue(self.http.get("/api/searches/%d" % old).get_json()["past"])
        for x in (sid, old):
            self.http.delete("/api/searches/%d" % x, headers=self.head)

    def test_interrupted_search_continues(self):
        sid = self.create().get_json()["id"]
        db.set_status(sid, "running")
        db.resume_interrupted()
        self.assertEqual(db.get_status(sid), "queued")
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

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
        self.assertEqual(server.dayprices.DayPrices().view(dict(p, days=[first.weekday()]), first, first + timedelta(5))["left"], 1 + 1)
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


    def test_calendar_tries_again_after_failure(self):
        cal, first = server.dayprices.DayPrices(), date.today() + timedelta(90)
        p = server._with_places({"params": params(nights=4, nights_to=4)})["params"]
        self.assertEqual(cal.view(p, first, first)["left"], 2)
        cal.tasks.clear()  # všetko zlyhalo
        cal.error = "kiwi_silent"
        self.assertEqual((cal.view(p, first, first)["left"], cal.view(p, first, first)["error"]), (0, "kiwi_silent"))
        cal.built -= server.dayprices.RETRY + 1
        self.assertEqual((cal.view(p, first, first)["left"], cal.error), (2, None))

    def test_quick_pass_of_a_search_is_not_exact(self):
        first = date.today() + timedelta(60)
        day = lambda i: (first + timedelta(i)).isoformat()
        sid = self.create(nights=6, nights_to=7, date_from=day(0), date_to=day(7)).get_json()["id"]
        for job in [j for j in db.next_jobs(sid, 5) if j["rough"]]:
            kiwi.Worker.save({"origin": params()["origin"]}, job, [flight(100, job["dep"], job["ret"])])
        p = server._with_places({"params": params(nights=6, nights_to=7)})["params"]
        limit = "2000-01-01"
        found = lambda: server.dayprices.DayPrices._from_searches(p, first, first + timedelta(3), limit)[day(0)]
        self.assertEqual(found(), {"price": 100, "exact": 0})
        for ret in (day(6), day(7)):
            kiwi.Worker.save({}, {"search_id": sid, "dep": day(0), "ret": ret, "origin": "VIE", "rough": 0}, [flight(110, day(0), ret)])
            db.set_job({"search_id": sid, "dep": day(0), "ret": ret, "origin": "VIE", "rough": 0}, "ok")
        self.assertEqual(found(), {"price": 110, "exact": 1})
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_empty_answer_is_checked_again(self):
        seg = lambda a, b: {"from": a, "to": b, "departureTime": "2027-05-01T10:00:00", "arrivalTime": "2027-05-01T12:00:00", "durationSeconds": 7200, "stops": 0, "route": [a, b], "segments": [{"carrier": "FR"}]}
        item, p = {"price": 50, "outbound": seg("VIE", "NAP"), "inbound": seg("NAP", "VIE"), "bookingUrl": "javascript:alert(1)"}, params(dest=places.find("neapol")[0])
        ask = lambda answers: (mock.patch.object(kiwi, "_call", side_effect=answers), mock.patch.object(kiwi.time, "sleep"))
        for answers, found in (([[], [item]], 1), ([[], [], []], 0)):  # výpadok sa prekoná, naozaj prázdny deň ostane prázdny
            call, sleep = ask(answers)
            with call as c, sleep:
                got = kiwi.search(p, "VIE", "2027-05-01", "2027-05-05")
            self.assertEqual((len(got), c.call_count), (found, len(answers)))
        never = params(dest=places.find("tokio")[0], kinds="direct")
        for answers in ([[], [], []], [[]]):  # kde nič nelieta, tam sa druhýkrát nečaká
            call, sleep = ask(answers)
            with call as c, sleep:
                self.assertEqual((kiwi.search(never, "KSC", "2027-05-01", "2027-05-05"), c.call_count), ([], len(answers)))
        self.assertIsNone(kiwi.to_flight(item)["url"])  # odkaz smie viesť iba na https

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

    def test_background_news(self):
        fav = lambda now, old, at="2", **k: dict({"id": 1, "past": False, "status": "idle", "checked_at": at, "target": None, "dep": "2027-05-12", "params": {"dest": {"label": "Neapol", "label_en": "Naples"}},
                                                  "current": {"value": now}, "previous": {"value": old}}, **k)
        say = lambda f, seen, lang="sk": system.news([f], seen, lang)
        self.assertIsNone(say(fav(40, 50), {}))  # stav pri spustení sa nehlási
        self.assertEqual(say(fav(40, 50), {1: "1"}), ("Let zlacnel", "Neapol, 12. 5.: 40 €, o 10 € menej"))
        self.assertEqual(say(fav(40, 50, target=45), {1: "1"}, "en"), ("A flight is cheaper", "Naples, 12/5: €40, under your price"))
        self.assertIsNone(say(fav(40, 50), {1: "2"}))  # to isté dvakrát nie
        self.assertIsNone(say(fav(50, 40), {1: "1"}))
        self.assertIsNone(say(fav(40, 40, target=45), {1: "1"}))
        self.assertIsNone(say(fav(40, 50, status="running"), {1: "1"}))
        title, text = system.news([fav(40, 50, id=i) for i in range(5)], {i: "1" for i in range(5)}, "sk")
        self.assertEqual((title, text.count("\n"), text.endswith("a ďalšie: 2")), ("Lety zlacneli", 3, True))

    def test_verified_flight_compares_kiwi_with_kiwi(self):
        sid = self.create().get_json()["id"]
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(500, dep, ret)])
        k = data["flights"][0]
        db.save_flights(sid, k["dep"], k["ret"], k["origin"], "skyscanner", [flight(430, k["dep"], k["ret"])], lowest=430)
        sky = next(f for f in db.get_flights(sid) if f["source"] == "skyscanner")
        f = self.one(self.post("", flight=sky["id"]).get_json()["id"])
        self.assertEqual((f["current"]["value"], f["sky"]["value"]), (500, 430))
        self.http.delete("/api/favorites/%d" % f["id"], headers=self.head)


class Texts(unittest.TestCase):
    def test_both_languages_have_the_same_keys(self):
        with open(os.path.join(server.app.static_folder, "i18n.js"), encoding="utf-8") as f:
            text = f.read()
        keys = [set(re.findall(r"(?:^\s*|, )([a-z]\w*): (?=['`\[(]|\w+ => )", part, re.M)) for part in text[text.index("  sk: {"):].split("  en: {")]
        self.assertGreater(len(keys[0]), 250)
        self.assertEqual(keys[0] ^ keys[1], set())
        used = set()
        for name in ("index.html", "app.js", "core.js", "form.js", "results.js", "charts.js", "favorites.js"):
            with open(os.path.join(server.app.static_folder, name), encoding="utf-8") as f:
                used |= set(re.findall(r"data-t(?:-\w+)?=\"(\w+)\"|\bt\('(\w+)'(?! ?\+)", f.read()))
        self.assertEqual({a or b for a, b in used} - keys[0], set())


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


if __name__ == "__main__":
    unittest.main()
