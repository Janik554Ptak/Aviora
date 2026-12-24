"""Otázky na presné hodiny: ceny, ktoré Kiwi skupine zamlčí."""
import random
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

from tests.common import AppTest, db, flight, kiwi, params, places, server
from flights import hours

DEP, RET = "2027-05-01", "2027-05-21"


def at(out, back, each, hidden=False, least=1):
    """Let s odletom o out a návratom o back za each na osobu. hidden: skupine nad dvoch ľudí ho Kiwi prizná iba na presné hodiny. least: menej ľuďom sa nepredá."""
    return dict(out=out, back=back, each=each, hidden=hidden, least=least)


def market(*offers):
    """Náhrada za kiwi.search. V asked ostane počet ľudí a či otázka bola na presné hodiny."""
    asked = []

    def search(p, origin, dep, ret, ret_to=None, dest=None, price_to=10 ** 9, dtime_from=None, dtime_to=24, ret_dtime_from=None, ret_dtime_to=24, **more):
        size, exact = p["adults"] + p["children"], dtime_from is not None
        asked.append((size, exact))
        found = [flight(o["each"] * size, dep, ret_to or ret, in_from="NRT", out_dep="%sT%02d:15" % (dep, o["out"]), in_dep="%sT%02d:40" % (ret_to or ret, o["back"]), url="https://kiwi.com/%d" % size) for o in offers
                 if size >= o["least"] and o["each"] * size <= price_to and (exact or not o["hidden"] or size <= 2)
                 and (not exact or dtime_from <= o["out"] < dtime_to and (p.get("oneway") or ret_dtime_from <= o["back"] < ret_dtime_to))]
        return sorted(found, key=lambda f: f["price"])[:kiwi.FULL]
    search.asked = asked
    return search


def lower(offers, price, people=5, **over):
    p, search = dict(params(adults=people, hours=True, nights_to=20), **over), market(*offers)
    with mock.patch.object(kiwi, "search", side_effect=search):
        return min((f["price"] for f in hours.lower(p, "city:VIE", DEP, RET, None, price)), default=None), search.asked


class Mechanism(unittest.TestCase):
    def test_hidden_price_is_found(self):
        usual = at(9, 10, 200)
        self.assertEqual(lower([usual, at(7, 19, 150, hidden=True)], 1000), (750, [(1, False), (5, True), (2, False)]))
        self.assertEqual(lower([usual, at(23, 23, 150, hidden=True)], 1000)[0], 750)  # poslednú hodinu dňa Kiwi pozná iba bez konca
        self.assertEqual(lower([usual, at(7, 19, 150, hidden=True, least=2)], 1000), (750, [(1, False), (2, False), (5, True)]))  # jednému sa nepredáva

    def test_nothing_hidden_is_cheap(self):
        self.assertEqual(lower([at(9, 10, 200)], 1000), (None, [(1, False), (2, False)]))
        self.assertEqual(lower([at(9, 10, 200)], 400, people=2), (None, [(1, False)]))  # dvojici radí iba jeden
        self.assertEqual(lower([at(9, 10, 200), at(7, 19, 199.5, hidden=True)], 1000), (None, [(1, False), (2, False)]))  # za pár centov sa nepýta

    def test_cheap_for_few_only(self):
        """Lacný let má miesta iba pre dvoch. Pýta sa naň raz a cena sa nemení."""
        search = market(at(9, 10, 200), at(7, 19, 150))
        few = lambda p, *a, **k: [f for f in search(p, *a, **k) if p["adults"] < 3 or f["price"] != 750]
        with mock.patch.object(kiwi, "search", side_effect=few):
            self.assertEqual(hours.lower(params(adults=5, hours=True), "city:VIE", DEP, RET, None, 1000), [])
        self.assertEqual(search.asked, [(1, False), (5, True), (2, False)])

    def test_same_as_looking_at_everything(self):
        chance = random.Random(5)
        for _ in range(200):
            offers = [at(chance.randrange(24), chance.randrange(24), chance.randrange(100, 300), chance.random() < .6, chance.choice((1, 1, 2))) for _ in range(chance.randrange(2, 7))]
            shown = [o["each"] * 5 for o in offers if not o["hidden"]]
            if shown:
                least, (found, asked) = min(o["each"] * 5 for o in offers), lower(offers, min(shown))
                self.assertEqual(found or min(shown), least if least < min(shown) * (1 - hours.FINER) else min(shown), offers)
                self.assertLessEqual(len(asked), 2 + 2 * hours.TRIES)

    def test_who_is_asked_for(self):
        on = lambda **over: hours.wanted(params(**dict({"adults": 2, "hours": True}, **over)))
        self.assertTrue(on() and on(adults=1, children=1))
        self.assertFalse(on(hours=False) or on(adults=1) or on(adults=1, infants=1) or on(dest=places.find("kamkoľvek")[0]))

    def test_oneway(self):
        self.assertEqual(lower([at(9, 0, 200), at(7, 0, 150, hidden=True)], 1000, oneway=True)[0], 750)


class Search(AppTest):
    HIDDEN, USUAL = at(7, 19, 150, hidden=True), at(9, 10, 200)

    def new(self, days=3, **over):
        first = date.today() + timedelta(40)
        r = self.create(**dict(dict(adults=5, hours=True, nights=5, date_from=first.isoformat(), date_to=(first + timedelta(4 + days)).isoformat()), **over))
        self.assertEqual(r.status_code, 201, r.get_json())
        return r.get_json()["id"]

    def go(self, sid, *offers, wrap=lambda search: search):
        search = market(*offers)
        with mock.patch.object(kiwi, "search", side_effect=wrap(search)), mock.patch.object(kiwi, "quick", return_value=[]), mock.patch.object(kiwi.time, "sleep"):
            kiwi.Worker().process(sid)
        return self.http.get("/api/searches/%d" % sid).get_json(), search.asked

    def test_whole_search(self):
        sid = self.new()
        with mock.patch.object(kiwi.gate, "left", return_value=0):
            waiting = self.http.get("/api/searches/%d" % sid).get_json()
        self.assertEqual((waiting["check_total"], waiting["check_left"], waiting["hours_left"], len(waiting["days"])), (6, 6, 3, 3))
        self.assertAlmostEqual(waiting["check_left_s"], 3 * (kiwi.CHECK + hours.EACH[1]) * kiwi.speed()["economy"], delta=1)
        d, asked = self.go(sid, self.HIDDEN, self.USUAL)
        self.assertEqual((d["status"], d["check_left"], d["hours_left"], d["failed"], d["done"]), ("done", 0, 0, 0, d["total"]))
        self.assertEqual(sorted((f["price"], f["usual"]) for f in d["flights"]), [(750, 1000)] * 3 + [(1000, None)] * 3)
        self.assertEqual({n for n, _ in asked[:6]}, {5})  # až keď sú všetky bežné ceny hotové
        prices = lambda d: [h["price"] for h in self.http.get("/api/flights/%d/history" % d["flights"][0]["id"]).get_json()]
        self.assertEqual(prices(d), [750])  # let nezlacnel, iba sa našiel neskôr
        self.http.post("/api/searches/%d/refresh" % sid)
        seen, real = [], db.save_flights
        with mock.patch.object(db, "save_flights", side_effect=lambda *a, **k: seen.append(k["lowest"]) or real(*a, **k)):
            d, _ = self.go(sid, self.HIDDEN, self.USUAL)
        self.assertEqual((seen, prices(d)), ([750] * 3, [750, 750]))  # pri obnove cena ani na chvíľu neposkočí na 1000
        self.assertEqual(sorted((f["price"], f["usual"]) for f in d["flights"]), [(750, 1000)] * 3 + [(1000, None)] * 3)

    def test_without_the_tick_nothing_changes(self):
        for over in ({"hours": False}, {"adults": 1}):
            d, asked = self.go(self.new(**over), self.HIDDEN, self.USUAL)
            self.assertEqual((d["check_total"], d["hours_left"], {exact for _, exact in asked}), (3, 0, {False}))

    def test_exact_dates(self):
        day = lambda i: (date.today() + timedelta(40 + i)).isoformat()
        d, _ = self.go(self.new(exact=True, date_from=day(0), date_to=day(5)), self.HIDDEN, self.USUAL)
        self.assertEqual((d["status"], d["check_total"], sorted((f["price"], f["usual"]) for f in d["flights"])), ("done", 1, [(750, 1000), (1000, None)]))

    def test_more_lengths_of_stay(self):
        """Na jeden deň odletu stačí jedna nápoveda pre všetky dĺžky pobytu."""
        d, asked = self.go(self.new(days=2, nights_to=6), self.HIDDEN, self.USUAL)
        self.assertEqual(len([1 for n, exact in asked if n < 5]), 4)
        self.assertEqual(sorted({(f["dep"], f["price"], f["usual"]) for f in d["flights"] if f["usual"]}), [(x["dep"], 750, 1000) for x in d["days"]])

    def test_kiwi_does_not_answer(self):
        sid = self.new()

        def broken(search):
            def ask(p, *a, **k):
                if p["adults"] < 5:
                    raise kiwi.KiwiError("kiwi_silent")
                return search(p, *a, **k)
            return ask
        d, _ = self.go(sid, self.HIDDEN, self.USUAL, wrap=broken)
        self.assertEqual((d["status"], d["failed"], {f["price"] for f in d["flights"]}), ("done", 3, {1000}))  # bežné ceny ostanú
        self.http.post("/api/searches/%d/continue" % sid)
        d, asked = self.go(sid, self.HIDDEN, self.USUAL)
        self.assertEqual((d["status"], d["failed"], min(f["price"] for f in d["flights"]), {n for n, exact in asked if not exact}), ("done", 0, 750, {1, 2}))  # dokončí sa iba to, čo chýba

    def test_recent_answers_are_reused(self):
        with mock.patch.object(server, "REUSE_HOURS", 12):
            self.go(self.new(), self.HIDDEN, self.USUAL)
            for on in (True, False):  # nájdená cena platí aj pre hľadanie bez políčka
                d, asked = self.go(self.new(hours=on), self.HIDDEN, self.USUAL)
                self.assertEqual((asked, min(f["price"] for f in d["flights"]), d["check_left"]), ([], 750, 0))

    def test_favorite_does_not_look_dearer(self):
        d, _ = self.go(self.new(days=1), self.HIDDEN, self.USUAL)
        best = next(f for f in d["flights"] if f["usual"])
        fid = self.http.post("/api/favorites", json={"flight": best["id"]}).get_json()["id"]
        search = market(self.HIDDEN, at(7, 19, 200), self.USUAL)  # na bežnú otázku ukáže ten istý let drahšie
        db.set_favorite(fid, status="queued")
        with mock.patch.object(kiwi, "search", side_effect=search), mock.patch.object(kiwi.time, "sleep"):
            kiwi.Worker().check_favorites()
        self.assertEqual([p["price"] for p in next(f for f in self.http.get("/api/favorites").get_json() if f["id"] == fid)["prices"] if p["source"] == "kiwi"][-1], 750)

    def test_watched_route(self):
        p = self.http.get("/api/searches/%d" % self.new()).get_json()["params"]
        for on, price in ((True, 750), (False, 1000)):
            with mock.patch.object(kiwi, "search", side_effect=market(self.HIDDEN, self.USUAL)), mock.patch.object(kiwi, "quick", return_value=[flight(1000, p["date_from"], (date.fromisoformat(p["date_from"]) + timedelta(5)).isoformat(), in_from="NRT")]):
                self.assertEqual(kiwi.cheapest(dict(p, hours=on))["price"], price)

    def test_with_splitting(self):
        """Obe políčka naraz: skupina sa delí až podľa ceny, ktorú našli presné hodiny."""
        d, _ = self.go(self.new(days=2, split=3), self.HIDDEN, self.USUAL)
        self.assertEqual((d["status"], min(f["price"] for f in d["flights"]), [(s["status"], s["whole"]) for s in d["splits"]]), ("done", 750, [("none", 750)] * 2))

    def test_older_database(self):
        with db.connect(write=True) as con:
            con.execute("ALTER TABLE flights DROP COLUMN usual")
        db.init()
        d, _ = self.go(self.new(days=1), self.HIDDEN, self.USUAL)
        self.assertEqual(min(f["price"] for f in d["flights"]), 750)


if __name__ == "__main__":
    unittest.main()