"""Testy bez internetu: python -m unittest test_app"""
import os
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


def flight(price):
    return {"price": price, "airlines": "Scoot", "out_from": "VIE", "out_to": "NRT", "out_min": 100, "in_min": 100, "out_stops": 0, "in_stops": 0}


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
        pairs = server.day_pairs(date(2027, 8, 20), date(2027, 11, 11), 20)
        self.assertEqual((len(pairs), pairs[0], pairs[-1]), (64, ("2027-08-20", "2027-09-09"), ("2027-10-22", "2027-11-11")))

    def test_validation(self):
        for bad in ({"origin": None}, {"nights": 0}, {"nights": "20"}, {"date_from": "2020-01-01"}, {"date_to": ""}, {"nights": 60},
                    {"adults": 0}, {"infants": 2}, {"cabin": "x"}, {"dest": places.find("viedeň")[0]}):
            res = self.create(**bad)
            self.assertEqual(res.status_code, 400, bad)
            self.assertTrue(res.get_json()["error"])

    def test_settings_are_saved_and_checked(self):
        post = lambda data: self.http.post("/api/settings", json=data, headers=self.head)
        self.assertIn('<html lang="sk" data-theme="dark">', self.http.get("/").get_data(as_text=True))
        self.assertEqual(post({"theme": "light", "lang": "en", "volume": 0}).get_json(), {"theme": "light", "lang": "en", "sound": "cabin", "volume": 0})
        page = self.http.get("/").get_data(as_text=True)
        self.assertIn('<html lang="en" data-theme="light">', page)
        self.assertIn('"sound": "cabin"', page)
        for bad in ({"theme": "x"}, {"volume": 101}, {"volume": True}, {"other": 1}):
            self.assertEqual(post(bad).status_code, 400, bad)
        post({"theme": "dark", "lang": "sk", "volume": 70})

    def test_places_in_both_languages(self):
        self.assertEqual(places.find("vienna")[0], places.find("viedeň")[0])
        self.assertEqual((places.find("japan")[0]["label"], places.find("japan")[0]["label_en"]), ("Japonsko", "Japan"))
        sid = db.create_search("staré", params(origin={"type": "airport", "kiwi": "VIE", "label": "Viedeň (VIE)"}), [("2027-01-01", "2027-01-05")])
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
        data = self.run_worker(sid, lambda p, dep, ret: [flight(900), flight(800)])
        self.assertEqual((data["status"], len(data["days"]), len(data["flights"])), ("done", 6, 12))
        dep = data["days"][0]["dep"]
        self.assertEqual(self.http.post("/api/searches/%d/manual/%s" % (sid, dep), json={"price": 700}, headers=self.head).status_code, 200)
        self.http.post("/api/searches/%d/refresh" % sid, headers=self.head)
        data = self.run_worker(sid, lambda p, dep, ret: [flight(850)])
        self.assertEqual(sorted(f["price"] for f in data["flights"] if f["dep"] == dep), [700, 850])  # overená cena ostala
        history = self.http.get("/api/searches/%d/history/%s" % (sid, dep)).get_json()
        self.assertEqual([h["price"] for h in history], [800, 700, 850])
        self.http.delete("/api/searches/%d" % sid, headers=self.head)
        self.assertEqual(self.http.get("/api/searches/%d" % sid).status_code, 404)
        self.assertEqual(db.get_flights(sid), [])

    def test_open_jaw_does_not_drive_verification(self):
        sid = self.create(dest=places.find("japonsko")[0]).get_json()["id"]
        jaw = dict(flight(500), out_to="HND", in_from="KIX")
        normal = dict(flight(600), out_to="KIX", in_from="KIX")
        data = self.run_worker(sid, lambda p, dep, ret: [jaw, normal])
        self.assertEqual([f["open_jaw"] for f in data["flights"][:1]], [True])
        self.assertIn("/vie/osaa/", data["days"][0]["sky_url"])
        history = self.http.get("/api/searches/%d/history/%s" % (sid, data["days"][0]["dep"])).get_json()
        self.assertEqual(history[0]["price"], 600)
        self.assertTrue(places.same_city("HND", "NRT"))

    def test_errors_stop_and_can_continue(self):
        sid = self.create().get_json()["id"]
        data = self.run_worker(sid, kiwi.KiwiError("Kiwi neodpovedá"))
        self.assertEqual((data["status"], [d["status"] for d in data["days"]].count("error")), ("error", 4))
        self.http.post("/api/searches/%d/continue" % sid, headers=self.head)
        data = self.run_worker(sid, lambda p, dep, ret: [flight(500)])
        self.assertEqual((data["status"], {d["status"] for d in data["days"]}), ("done", {"ok"}))

    def test_stop(self):
        sid = self.create().get_json()["id"]

        def one_then_stop(p, dep, ret):
            self.http.post("/api/searches/%d/stop" % sid, headers=self.head)
            return [flight(1)]
        data = self.run_worker(sid, one_then_stop)
        self.assertEqual((data["status"], [d["status"] for d in data["days"]].count("ok")), ("stopped", 1))


if __name__ == "__main__":
    unittest.main()
