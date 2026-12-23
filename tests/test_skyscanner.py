"""Čítanie stránky Skyscanner a odkazy na ňu."""
import json
import threading
import time
import unittest
from unittest import mock

from tests.common import AppTest, flight, params
from database import db
from server import server
from flights import skyscanner
from places import places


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

    def test_baggage_filter(self):
        link = lambda bags: skyscanner.build_url(params(bags=bags), "2027-08-20", "2027-09-09")
        self.assertNotIn("fare-attributes", link([]))
        self.assertTrue(link(["cabin", "checked"]).endswith("&fare-attributes=cabin-bag,checked-bag"))
        self.assertTrue(link(["checked"]).endswith("&fare-attributes=checked-bag"))
        self.assertTrue(skyscanner.bags_on({}, link([])))
        for shown, wanted, right in ((2, ["cabin", "checked"], True), (1, ["cabin"], True), (1, ["cabin", "checked"], False), (0, ["cabin"], False), (None, ["cabin"], False)):
            with self.subTest(shown=shown, wanted=wanted):
                self.assertEqual(skyscanner.bags_on({"bags": shown}, link(wanted)), right)

    def test_price_without_baggage_is_not_saved(self):
        """Skyscanner filter nezapol: radšej žiadna cena než cena bez kufra."""
        for shown in (0, 2):
            page = {"ready": True, "loading": False, "prices": 30, "empty": False, "bags": shown, "cards": [CARD_TWO]}
            window = mock.Mock(evaluate_js=lambda code: json.dumps(page), events=mock.MagicMock())
            with self.subTest(shown), mock.patch.dict("sys.modules", webview=mock.Mock(create_window=lambda *a, **k: window)), mock.patch.object(skyscanner.threading, "Event", lambda: mock.Mock(wait=lambda s: False, is_set=lambda: False)):
                read = lambda: skyscanner.Verifier.read("https://x/?a=1&fare-attributes=cabin-bag,checked-bag", "2027-09-14", "2027-10-04")
                if shown:
                    self.assertEqual(read()[0][0]["price"], 1492)
                else:
                    with self.assertRaisesRegex(skyscanner.VerifyError, "changed"):
                        read()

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

    def test_three_at_once(self):
        opened, go, saved, robot = [], threading.Event(), [], {}

        def read(url, dep, ret, slot, seen):
            opened.append(url)
            robot[url] = seen
            go.wait(5)
            if url == "u1":
                raise skyscanner.VerifyError("closed")
            return [url], False

        def until(test):
            end = time.time() + 5
            while not test() and time.time() < end:
                time.sleep(.01)
            self.assertTrue(test())
        v = skyscanner.Verifier()
        with mock.patch.object(skyscanner.Verifier, "read", staticmethod(read)):
            v.start()
            for i in range(5):
                v.add(("search", 1, str(i)), "d", None, "u%d" % i, lambda flights, partial: saved.append(flights[0]))
            v.add(("search", 1, "0"), "d", None, "u0", None)  # druhý klik na to isté sa ignoruje
            until(lambda: len(opened) == 3)
            time.sleep(.1)
            self.assertEqual(sorted(opened), ["u0", "u1", "u2"])
            self.assertEqual([v.states("search", 1)[str(i)]["state"] for i in range(5)], ["running"] * 3 + ["queued"] * 2)
            go.set()
            until(lambda: len(saved) == 4)
            until(lambda: v.states("search", 1)["1"] == {"state": "failed", "message": "closed"})
            # Okno s kontrolou „nie som robot“ zadrží ďalšie, kým sa nevybaví.
            v._robot(9, True)
            v.add(("search", 1, "9"), "d", None, "u9", lambda flights, partial: saved.append(flights[0]))
            time.sleep(.1)
            self.assertNotIn("u9", opened)
            v._robot(9, False)
            until(lambda: "u9" in saved)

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


class WithBaggage(AppTest):
    def test_verify_with_baggage(self):
        """Hľadanie, obľúbený let aj trasa s batožinou sa overujú s rovnakou batožinou."""
        search_id = self.create(bags=["cabin", "checked"], adults=2).get_json()["id"]
        dep, ret = params()["date_from"], params()["date_to"]
        db.save_flights(search_id, dep, ret, "VIE", "kiwi", [flight(801.0, dep, ret, cabin_bags=1, checked_bags=1)], lowest=801.0)
        db.set_status(search_id, "done")
        kiwi_flight = db.get_flights(search_id)[0]["id"]
        favorite = self.http.post("/api/favorites", json={"flight": kiwi_flight}).get_json()["id"]
        route = self.http.post("/api/routes", json={"search": search_id, "target": 700}).get_json()["id"]
        asked = []
        with mock.patch.object(server, "verifier", mock.Mock(add=lambda *a: asked.append(a), states=lambda *a: {})):
            for address in ("flights/%d" % kiwi_flight, "favorites/%d" % favorite, "routes/%d" % route):
                self.assertEqual(self.http.post("/api/%s/verify" % address, json={}).status_code, 200, address)
            self.assertEqual([a[3].split("&fare-attributes=")[1] for a in asked], ["cabin-bag,checked-bag"] * 3)
            for *_, save in asked:
                save([flight(714.0, dep, ret)], False)
            found = [(f["price"], f["cabin_bags"], f["checked_bags"]) for f in db.get_flights(search_id) if f["source"] == "skyscanner"]
            self.assertEqual(found, [(714.0, 2, 2)])  # dvaja ľudia, každý po jednom kuse
            self.assertEqual((self.http.get("/api/favorites").get_json()[0]["sky"]["value"], self.http.get("/api/routes").get_json()[0]["sky"]["value"]), (714.0, 714.0))
        self.assertEqual(db.price_pairs(), [])  # zvyčajný rozdiel sa počíta iba z cien bez batožiny
