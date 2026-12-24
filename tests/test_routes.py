"""Strážené trasy: uloženie, kontrola celého obdobia a upozornenia."""
from datetime import date, timedelta
from unittest import mock

from tests.common import AppTest, flight, params
from currencies import rates
from database import db
from desktop import system
from flights import kiwi
from languages import texts
from places import places
from server import server


class Routes(AppTest):
    def post(self, path="", **data):
        return self.http.post("/api/routes" + path, json=data)

    def one(self):
        return self.http.get("/api/routes").get_json()[0]

    def test_route_from_search_to_alert(self):
        sid = self.create().get_json()["id"]
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(500, dep, ret), flight(300, dep, ret, in_from="BKK")])  # návrat z iného mesta sa nestráži
        self.assertIsNone(data["watch"])
        for bad in ({}, {"target": 0}, {"target": "5"}, {"target": True}):
            self.assertEqual(self.post(search=sid, **bad).status_code, 400, bad)
        rid = self.post(search=sid, target=450).get_json()["id"]
        self.assertEqual(self.post(search=sid, target=400).get_json()["id"], rid)  # druhýkrát sa iba zmení hranica
        self.assertEqual(self.http.get("/api/searches/%d" % sid).get_json()["watch"], rid)
        other = self.create(nights=19).get_json()["id"]
        self.assertIsNone(self.http.get("/api/searches/%d" % other).get_json()["watch"])
        r = self.one()
        self.assertEqual((r["target"], r["current"]["value"], r["previous"], r["status"]), (400, 500, None, "idle"))
        self.http.delete("/api/searches/%d" % sid)  # trasa prežije vymazanie hľadania

        seen, say = {}, lambda: system.news(server.watched(), seen, texts.load("sk"), lambda e: rates.money(e, "EUR"), only_targets=True)
        self.assertIsNone(say())
        check = lambda price, at: (self.post("/%d/check" % rid), self.check(price), db.set_route(rid, checked_at=at))
        check(450, "2027-01-01T10:00:00")
        self.assertEqual((self.one()["current"]["value"], self.one()["previous"]["value"]), (450, 500))
        self.assertIsNone(say())  # zlacnelo, ale nie na hranicu
        check(390, "2027-01-01T22:00:00")
        self.assertIn("390 €, pod tvojou cenou", say()[1])
        self.assertIsNone(say())
        check(380, "2027-01-02T10:00:00")
        self.assertIn("380 €", say()[1])
        check(385, "2027-01-02T22:00:00")
        self.assertIsNone(say())
        check(None, "2027-01-03T10:00:00")  # nič sa nepredáva, posledná cena ostáva
        self.assertEqual((self.one()["empty"], self.one()["current"]["value"]), (True, 385))
        self.post("/%d/check" % rid)
        with mock.patch.object(kiwi, "cheapest", side_effect=kiwi.KiwiError("kiwi_silent")):
            kiwi.Worker.check_route(db.next_route())
        self.assertEqual((self.one()["status"], self.one()["error"], db.next_route()), ("error", "kiwi_silent", None))
        db.queue_routes(60)
        self.assertEqual(self.one()["status"], "error")  # čas kontroly je v budúcnosti, ešte nie je na rade
        db.set_route(rid, checked_at="2020-01-01T10:00:00", status="idle")
        with mock.patch.object(db, "today", return_value="2099-01-01"):
            db.queue_routes(0)
        self.assertEqual(self.one()["status"], "idle")  # po termíne sa už nekontroluje
        self.http.post("/api/favorites/check")
        self.assertEqual(self.one()["status"], "queued")
        self.assertEqual(self.post("/%d" % rid, target=350).status_code, 200)
        self.assertEqual(self.one()["target"], 350)
        self.http.delete("/api/routes/%d" % rid)
        self.assertEqual((self.http.get("/api/routes").get_json(), self.post("/%d/check" % rid).status_code), ([], 404))

    @staticmethod
    def check(price):
        with mock.patch.object(kiwi, "cheapest", return_value=price and flight(price)):
            kiwi.Worker.check_route(db.next_route())

    def test_hit_is_verified_once(self):
        sid = self.create().get_json()["id"]
        self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(500, dep, ret)])
        rid, asked = self.post(search=sid, target=400).get_json()["id"], []

        class Window:
            states = staticmethod(lambda group, number: {})
            add = staticmethod(lambda key, dep, ret, url, save: asked.append((key, dep, url, save)))

        def check(price, dep="2027-05-01"):
            self.post("/%d/check" % rid)
            with mock.patch.object(kiwi, "cheapest", return_value=flight(price, dep, "2027-05-21")):
                kiwi.Worker.check_route(db.next_route())
            server.verify_hits()
        with mock.patch.object(server, "verifier", Window):
            check(450)
            self.assertEqual(asked, [])  # ešte nie je na hranici
            check(390)
            self.assertEqual((asked[0][:2], "/270501/270521/" in asked[0][2]), ((("route", 0, str(rid)), "2027-05-01"), True))
            asked[0][3]([flight(350), flight(300, in_from="BKK")], False)
            self.assertEqual((self.one()["sky"]["value"], self.one()["hit"], self.one()["kiwi_change"]), (350, False, 0))
            server.verify_hits()
            check(395)
            self.assertEqual(self.one()["kiwi_change"], 5)
            self.assertEqual(len(asked), 1)  # nezlacnelo, druhýkrát sa okno neotvorí
            check(380)
            self.assertEqual(len(asked), 2)
            self.assertEqual(self.post("/%d/verify" % rid).status_code, 200)
            check(370, "2027-05-02")
            self.assertIsNone(self.one()["sky"])  # cena z iných dní sa k novému termínu neukáže
        self.assertEqual(self.post("/%d/verify" % rid).status_code, 400)  # bez okna appky sa overiť nedá
        self.http.delete("/api/routes/%d" % rid)

    def test_limits(self):
        anywhere = self.create(dest=next(p for p in places.find("") if p["kiwi"] == "Europe"), nights=5).get_json()["id"]
        self.assertEqual(self.post(search=anywhere, target=50).status_code, 400)
        ids = [self.create(nights=n).get_json()["id"] for n in (18, 19)]
        with mock.patch.object(server, "MAX_ROUTES", 1):
            self.assertEqual(self.post(search=ids[0], target=50).status_code, 201)
            self.assertEqual(self.one()["status"], "queued")  # hľadanie ešte nič nenašlo, cena sa zistí hneď
            self.assertEqual(self.post(search=ids[1], target=50).get_json()["error"], "routes")
        self.http.delete("/api/routes/%d" % self.one()["id"])

    def test_whole_period_is_checked(self):
        first = date.today() + timedelta(30)
        day = lambda i: (first + timedelta(i)).isoformat()
        p = server._with_places({"params": params(nights=5, nights_to=6, kinds="both", nearby=[], date_from=day(0), date_to=day(105))})["params"]
        asked, exact, lower, hidden = [], [], [], {}

        def quick(q, origin, a, b):
            asked.append((a, b))
            return [flight(200, a.isoformat(), (a + timedelta(5)).isoformat()), flight(90, day(100), day(106)), flight(80, a.isoformat(), day(105), in_from="BKK")]

        def search(q, origin, dep, ret, ret_to=None, price_to=None):
            if price_to is not None:
                lower.append(price_to)
                return [flight(hidden[dep], dep, ret)] if hidden.get(dep, 1e9) <= price_to else []
            exact.append((dep, ret))
            return [flight(150 if dep == day(40) else 210, dep, ret)]
        with mock.patch.object(kiwi, "quick", side_effect=quick), mock.patch.object(kiwi, "search", side_effect=search):
            best = kiwi.cheapest(p, flight(100, day(40), day(45)))
            self.assertEqual((best["price"], best["out_dep"][:10]), (150, day(40)))  # minulý najlepší termín sa overí vždy
            self.assertEqual((len(asked), asked[0][0], asked[-1][1]), (8, first, first + timedelta(100)))
            self.assertTrue(all(b[0] == a[1] + timedelta(1) for a, b in zip(asked, asked[1:])))  # žiadny deň sa nevynechá
            self.assertEqual(sorted(exact), [(day(i), day(i + 5)) for i in (0, 13, 26, 39, 40, 52)])  # päť najlepších termínov a ten minulý
            self.assertEqual(lower, [149] * 6)
            lower.clear()
            hidden[day(26)] = 120  # Kiwi túto cenu prizná až na otázku so stropom
            best = kiwi.cheapest(p)
            self.assertEqual((best["price"], best["out_dep"][:10], lower), (120, day(26), [199, 199, 199, 119, 119, 119]))
            asked.clear(), exact.clear(), hidden.clear()
            kiwi.cheapest(dict(p, date_to=day(5)))  # presné dátumy: stačí jedna presná otázka
            self.assertEqual((asked, exact), ([], [(day(0), day(5))]))
            self.assertIsNone(kiwi.cheapest(dict(p, date_from="2020-01-01", date_to="2020-02-01")))
