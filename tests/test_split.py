"""Rozdelenie skupiny na viac letov."""
import random
import unittest
from datetime import date, timedelta
from unittest import mock

from tests.common import AppTest, db, flight, kiwi, params, places, server
from flights import split

DEP, RET = "2027-05-01", "2027-05-21"


def offer(out, back, *classes, hidden=False, number=None, **over):
    """Let s odletom o out a návratom o back. classes: (počet miest, cena na osobu) od najlacnejšej. hidden: Kiwi ho prizná iba na otázku na presné hodiny."""
    f = flight(0, **dict(dict(out_dep="%sT%s" % (DEP, out), out_arr="%sT%s" % (DEP, "23" + out[2:]), in_dep="%sT%s" % (RET, back), in_arr="%sT%s" % (RET, "23" + back[2:]), in_from="NRT"), **over))
    number = number or (out, back)
    return dict(f, classes=classes, hidden=hidden, rides=["A" + str(number[0]), "B" + str(number[1])])


def market(*offers):
    """Náhrada za kiwi.search, správa sa ako Kiwi: skupina platí za triedu, v ktorej je dosť miest pre všetkých, a odpoveď má najviac 15 letov."""
    asked = []

    def search(p, origin, dep, ret, ret_to=None, dest=None, price_from=0, price_to=10 ** 9, dtime_from=0, dtime_to=24, ret_dtime_from=0, ret_dtime_to=24, **more):
        size, exact, found = p["adults"] + p["children"], dtime_from > 0, []
        asked.append((size, exact))
        for f in offers:
            each = next((price for seats, price in f["classes"] if seats >= size), None)
            hours = dtime_from <= int(f["out_dep"][11:13]) < dtime_to and ret_dtime_from <= int(f["in_dep"][11:13]) < ret_dtime_to
            if each and hours and price_from <= each * size <= price_to and (exact or not f["hidden"]) and f.get("least", 1) <= size:
                found.append(dict({k: v for k, v in f.items() if k not in ("classes", "hidden", "least")}, price=each * size, url="https://kiwi.com/%s/%s" % ("-".join(str(p[k]) for k in ("adults", "children", "infants")), f["rides"][0]), dep=dep, ret=ret))
        return sorted(found, key=lambda f: f["price"])[:kiwi.FULL]
    search.asked = asked
    return search


def solve(offers, people=5, hours=3, **over):
    p = dict(params(adults=people, split=hours, nights=20, nights_to=20), **over)
    size, search = split.people(p), market(*offers)
    prices = [each * size for f in offers if not f["hidden"] for each in [next((e for seats, e in f["classes"] if seats >= size), None)] if each]
    day = split.Day(p, DEP, RET, "city:VIE", min(prices))
    with mock.patch.object(kiwi, "search", side_effect=search):
        return day, day.solve(), search.asked


def every_way(offers, people, hours, step, whole):
    """Úplné prezretie: každé rozdelenie skupiny na každú kombináciu letov. Najnižšia cena spolu s prirážkou za každú ďalšiu časť."""
    price = lambda f, n: next((e for seats, e in f["classes"] if seats >= n), None)
    clock = lambda f, k: int(f[k][11:13]) + int(f[k][14:16]) / 60
    best = whole

    def go(left, top, parts, cost):
        nonlocal best
        if not left:
            best = min(best, cost + step * (len(parts) - 1))
            return
        for size in range(min(left, top), 0, -1):
            for f in offers:
                each = price(f, size)
                if each and all(f["out_dep"] != g["out_dep"] and f["in_dep"] != g["in_dep"] and all(abs(clock(f, k) - clock(g, k)) <= hours for k in ("out_dep", "in_dep")) for g in parts):
                    go(left - size, size, parts + [f], cost + size * each)
    go(people, people, [], 0)
    return best


class Mechanism(unittest.TestCase):
    def test_who_flies_where(self):
        who = lambda sizes, **over: [(p["adults"], p["children"], p["infants"], p["child_ages"]) for p in split.compose(params(**over), sizes)]
        self.assertEqual(who([3, 2], adults=5), [(3, 0, 0, []), (2, 0, 0, [])])
        self.assertEqual(who([2, 2], adults=2, children=2, child_ages=[4, 9]), [(1, 1, 0, [4]), (1, 1, 0, [9])])
        self.assertEqual(who([3, 1], adults=2, children=2, infants=2, child_ages=[4, 9]), [(1, 2, 1, [4, 9]), (1, 0, 1, [])])  # každé malé dieťa má svojho dospelého
        self.assertIsNone(split.compose(params(adults=1, children=2), [2, 1]))  # deti samy neletia
        base = params()
        for adults in range(2, 9):
            for children in range(0, 9 - adults):
                for infants in range(0, min(adults, 4) + 1):
                    for first in range(1, adults + children):
                        parts = split.compose(dict(base, adults=adults, children=children, infants=infants), [first, adults + children - first])
                        self.assertEqual([p["adults"] + p["children"] for p in parts], [first, adults + children - first])
                        self.assertEqual([sum(p[k] for p in parts) for k in ("adults", "children", "infants")], [adults, children, infants])
                        self.assertTrue(all(p["adults"] >= max(1, p["infants"]) and p["children"] >= 0 and len(p["child_ages"]) == p["children"] for p in parts))

    def test_cheap_seats_for_some(self):
        day, (total, parts), asked = solve([offer("08:00", "10:00", (3, 100), (9, 200)), offer("09:30", "11:00", (9, 150))])
        self.assertEqual((day.whole, total, [(p["adults"], p["price"]) for p in parts]), (750, 600, [(3, 300), (2, 300)]))
        self.assertEqual([p["flight"]["url"] for p in parts], ["https://kiwi.com/3-0-0/A08:00", "https://kiwi.com/2-0-0/A09:30"])  # odkaz je pre správny počet ľudí
        self.assertIsNone(day.better)

    def test_three_parts(self):
        day, (total, parts), _ = solve([offer("08:00", "10:00", (2, 100), (9, 300)), offer("09:00", "11:00", (2, 110), (9, 300)), offer("10:00", "12:00", (9, 200))])
        self.assertEqual((total, sorted(p["adults"] for p in parts)), (620, [1, 2, 2]))

    def test_rules(self):
        cheap, other = (3, 100), (9, 150)
        far = [offer("08:00", "10:00", cheap), offer("13:30", "11:00", other)]
        self.assertIsNone(solve(far)[1])  # odlety ďalej než tri hodiny
        self.assertEqual(solve(far, hours=24)[1][0], 600)
        self.assertIsNone(solve([offer("08:00", "10:00", cheap), offer("09:00", "14:00", other)])[1])  # platí to aj pre cestu späť
        self.assertIsNone(solve([offer("08:00", "10:00", cheap), offer("08:00", "11:00", other)])[1])  # tam letia spolu, po kúpe prvej časti by druhá mohla zdražieť
        self.assertIsNone(solve([offer("08:00", "10:00", cheap), offer("09:00", "11:00", other, number=("08:00", "x"))])[1])  # spoločný prvý úsek
        self.assertIsNone(solve([offer("08:00", "10:00", cheap, out_to="HND"), offer("09:00", "11:00", other)])[1])  # iné letisko
        self.assertIsNone(solve([offer("08:00", "10:00", (1, 142), (9, 200)), offer("09:00", "11:00", other)])[1])  # osem eur za dva nákupy nestojí
        self.assertIsNone(solve([offer("08:00", "10:00", (3, 1480), (9, 1600)), offer("09:00", "11:00", (9, 1500))])[1])  # menej než dve percentá

    def test_hidden_price_for_everybody(self):
        """Lacný let pre všetkých Kiwi zamlčí. Rozdelenie by bolo drahšie než on, preto sa nesmie ponúknuť."""
        hidden = dict(offer("07:00", "19:00", (9, 100), hidden=True), least=2)
        for_two = dict(offer("07:00", "19:00", (2, 100)), least=2)  # dvojici ho prizná, jednému sa nepredáva
        rest = offer("08:00", "20:00", (9, 150))
        day, best, _ = solve([hidden, for_two, rest])
        self.assertEqual((best, day.whole, day.better["price"]), (None, 500, 500))

    def test_nothing_cheap_costs_two_questions(self):
        day, best, asked = solve([offer("08:00", "10:00", (9, 150)), offer("09:30", "11:00", (9, 160))])
        self.assertEqual((best, asked), (None, [(1, False), (2, False)]))

    def test_children(self):
        offers = [offer("08:00", "10:00", (2, 100), (9, 300)), offer("09:30", "11:00", (9, 200))]
        _, (total, parts), _ = solve(offers, people=2, children=2, infants=1, child_ages=[3, 11])
        self.assertEqual((total, [(p["adults"], p["children"], p["infants"], p["child_ages"]) for p in parts]), (600, [(1, 1, 1, [3]), (1, 1, 0, [11])]))
        self.assertEqual({p["flight"]["url"][17:22] for p in parts}, {"1-1-1", "1-1-0"})

    def test_oneway(self):
        offers = [offer(out, "10:00", *classes, in_dep=None, in_arr=None, in_from=None, in_to=None) for out, classes in (("08:00", ((3, 100),)), ("23:10", ((9, 150),)))]
        search = market(*[dict(f, in_dep=RET + "T10:00") for f in offers])
        day = split.Day(params(adults=5, split=24, oneway=True), DEP, DEP, "city:VIE", 750)
        with mock.patch.object(kiwi, "usual", return_value=True), mock.patch.object(kiwi, "search", side_effect=lambda *a, **k: [dict(f, in_dep=None, in_arr=None, in_from=None, in_to=None, rides=f["rides"][:1]) for f in search(*a, **k)]):
            self.assertEqual(day.solve()[0], 600)

    def test_same_as_looking_at_everything(self):
        """Na náhodných letoch musí nájsť to isté, čo prezretie všetkých kombinácií."""
        dice, better = random.Random(24), 0
        with mock.patch.object(split, "TRIES", 200), mock.patch.object(split, "FINER", 0):
            for n in range(250):
                people, hours, offers = dice.randint(2, 6), dice.choice((2, 3, 24)), []
                for i in range(dice.randint(2, 7)):
                    low, seats = dice.randint(80, 200), dice.randint(1, 6)
                    offers.append(offer("%02d:%02d" % (6 + dice.randint(0, 9), i), "%02d:%02d" % (6 + dice.randint(0, 9), i), (seats, low), *([(9, low + dice.randint(5, 120))] if dice.random() < .8 else [])))
                offers.append(offer("12:30", "12:30", (9, 210)))
                price = lambda f: next(e for seats, e in f["classes"] + ((99, 10 ** 6),) if seats >= people)
                whole = people * min(map(price, offers))
                day, best, _ = solve(offers, people, hours)
                truth = every_way(offers, people, hours, day.step, whole)
                got = best[0] + day.step * (len(best[1]) - 1) if best else day.whole
                self.assertAlmostEqual(got, truth, msg="%d: %d ľudí, %d h" % (n, people, hours))
                better += bool(best)
        self.assertGreater(better, 50)  # aby test naozaj niečo skúšal

    def test_big_group_is_fast(self):
        """Osem ľudí a veľa podobných letov: počítanie nesmie appku zdržať."""
        import time
        dice = random.Random(5)
        offers = [offer("%02d:%02d" % (6 + i % 12, i), "%02d:%02d" % (6 + i % 11, i), (dice.randint(1, 5), dice.randint(400, 460)), (9, dice.randint(480, 560))) for i in range(40)]
        started = time.time()
        solve(offers, 8, 24)
        self.assertLess(time.time() - started, 10)


class Search(AppTest):
    def run_split(self, sid, *offers, week=()):
        search, hidden = market(*offers), []

        def quick(p, origins, first, last, dest=None, whole=False, **more):
            hidden.append((p["adults"], more.get("price_to")))
            return [f for f in week(p, first, last) if "price_to" not in more or f["price"] <= more["price_to"]] if week else []
        moved = lambda p, origin, dep, ret, *a, **k: [dict(f, **{key: (dep if key[:3] == "out" else ret) + f[key][10:] for key in ("out_dep", "out_arr", "in_dep", "in_arr")}) for f in search(p, origin, dep, ret, *a, **k)]
        with mock.patch.object(kiwi, "search", side_effect=moved), mock.patch.object(kiwi, "quick", side_effect=quick), mock.patch.object(kiwi.time, "sleep"), mock.patch.object(kiwi, "gate"):
            kiwi.Worker().process(sid)
        return self.http.get("/api/searches/%d" % sid).get_json(), hidden

    def new(self, days=7, **over):
        first = date.today() + timedelta(40)
        r = self.create(**dict(dict(adults=5, split=3, nights=5, date_from=first.isoformat(), date_to=(first + timedelta(4 + days)).isoformat()), **over))
        self.assertEqual(r.status_code, 201, r.get_json())
        return r.get_json()["id"]

    CHEAP, OTHER = offer("08:00", "10:00", (3, 100), (9, 200)), offer("09:30", "11:00", (9, 150))

    def test_after_search(self):
        sid = self.new()
        d, week = self.run_split(sid, self.CHEAP, self.OTHER)
        self.assertEqual((d["status"], len(d["days"]), len(d["splits"])), ("done", 7, 5))  # päť najlacnejších dní
        s = d["splits"][0]
        self.assertEqual((s["status"], s["whole"], s["total"], [p["adults"] for p in s["parts"]]), ("ok", 750, 600, [3, 2]))
        self.assertTrue(all("adultsv2=%d" % p["adults"] in p["sky_url"] and p["flight"]["url"].startswith("https://kiwi.com/%d-" % p["adults"]) for p in s["parts"]))
        self.assertEqual(sorted(a for a, top in week if top), [1, 2])  # ďalšie dni sa hľadajú otázkou na jedného a na dvoch
        self.http.post("/api/searches/%d/refresh" % sid)
        self.assertEqual(self.http.get("/api/searches/%d" % sid).get_json()["splits"], [])  # po obnove cien sa skúša odznova

    def test_dearer_day_with_cheap_seats(self):
        """Deň, ktorý medzi najlacnejšie nepatrí, no rozdelená skupina v ňom letí najlacnejšie."""
        sid, first = self.new(days=9), date.today() + timedelta(40)
        far = (first + timedelta(8)).isoformat()
        week = lambda p, a, b: [flight(p["adults"] * 90, far, (first + timedelta(13)).isoformat(), in_from="NRT")] if a.isoformat() <= far <= b.isoformat() else []
        normal = market(offer("09:30", "11:00", (9, 150)))
        with mock.patch.object(split, "TOP", 5):
            search = market(offer("08:00", "10:00", (3, 90)), offer("09:30", "11:00", (9, 170)))
            pick = lambda p, origin, dep, ret, *a, **k: (search if dep == far else normal)(p, origin, dep, ret, *a, **k)
            moved = lambda p, origin, dep, ret, *a, **k: [dict(f, **{key: (dep if key[:3] == "out" else ret) + f[key][10:] for key in ("out_dep", "out_arr", "in_dep", "in_arr")}) for f in pick(p, origin, dep, ret, *a, **k)]
            with mock.patch.object(kiwi, "search", side_effect=moved), mock.patch.object(kiwi, "quick", side_effect=lambda p, o, a, b, **k: week(p, a, b)), mock.patch.object(kiwi.time, "sleep"), mock.patch.object(kiwi, "gate"):
                kiwi.Worker().process(sid)
        d = self.http.get("/api/searches/%d" % sid).get_json()
        self.assertEqual([(s["dep"], s["total"]) for s in d["splits"] if s["status"] == "ok"], [(far, 610)])

    def test_lower_price_for_everybody_is_saved(self):
        hidden, for_two = offer("07:00", "19:00", (9, 100), hidden=True), offer("07:00", "19:00", (2, 100))
        sid = self.new(days=1)
        d, _ = self.run_split(sid, hidden, for_two, self.OTHER)
        self.assertEqual((min(f["price"] for f in d["flights"]), [s["status"] for s in d["splits"]]), (500, ["none"]))

    def test_without_the_tick_nothing_changes(self):
        for over in ({"split": 0}, {"adults": 1}):
            d, week = self.run_split(self.new(**over), self.CHEAP, self.OTHER)
            self.assertEqual((d["splits"], [w for w in week if w[1]]), ([], []))

    def test_limits(self):
        r = self.create(adults=7, children=2, split=3)
        self.assertEqual((r.status_code, r.get_json()), (400, {"error": "split_max", "args": [8]}))
        self.assertEqual(self.create(adults=6, infants=3, split=3).status_code, 400)  # rátajú sa všetci cestujúci
        self.assertEqual(self.create(adults=7, children=2).status_code, 201)
        self.assertEqual(self.create(adults=7, children=1, split=3).status_code, 201)
        for bad in (1, "3", True, [3], -3):
            self.assertEqual(self.create(adults=3, split=bad).status_code, 400, bad)
        anywhere = places.find("kamkoľvek")[0]
        self.assertEqual(self.create(dest=anywhere, adults=9, split=3).status_code, 201)  # hľadanie po krajinách skupinu nedelí

    def test_stopped_search_continues(self):
        sid = self.new()
        with mock.patch.object(split, "try_day", side_effect=lambda *a: db.set_status(sid, "stopped") and None):
            d, _ = self.run_split(sid, self.CHEAP, self.OTHER)
        self.assertEqual((d["status"], d["splits"]), ("stopped", []))  # čo ešte čaká, sa neukazuje ako skúšané
        db.set_status(sid, "queued")
        d, _ = self.run_split(sid, self.CHEAP, self.OTHER)
        self.assertEqual((d["status"], [s["status"] for s in d["splits"]]), ("done", ["ok"] * 5))

    def test_kiwi_does_not_answer(self):
        sid = self.new()
        with mock.patch.object(split.Day, "solve", side_effect=kiwi.KiwiError("kiwi_silent")):
            d, _ = self.run_split(sid, self.CHEAP, self.OTHER)
        self.assertEqual((d["status"], {s["status"] for s in d["splits"]}), ("done", {"error"}))  # ceny ostávajú, delenie sa dá skúsiť tlačidlom
        self.assertTrue(d["flights"])

    def test_button(self):
        sid = self.new()
        d, _ = self.run_split(sid, self.CHEAP, self.OTHER)
        db.drop_splits(sid)
        f, target = d["flights"][0], []
        key = {k: f[k] for k in ("dep", "ret", "origin")}
        with mock.patch.object(split.threading, "Thread", side_effect=lambda target, **k: mock.Mock(start=lambda: self.answer.append(target))):
            self.answer = target
            self.assertEqual(self.http.post("/api/searches/%d/split" % sid, json=key).status_code, 200)
            self.http.post("/api/searches/%d/split" % sid, json=key)  # druhé kliknutie nič nepridá
            self.http.post("/api/searches/%d/split" % sid, json=dict(key, dep="2020-01-01"))
        self.assertEqual((len(target), [s["status"] for s in self.http.get("/api/searches/%d" % sid).get_json()["splits"]]), (1, ["pending"]))
        search = market(self.CHEAP, self.OTHER)
        with mock.patch.object(kiwi, "search", side_effect=search):
            target[0]()
        self.assertEqual([(s["status"], s["total"]) for s in self.http.get("/api/searches/%d" % sid).get_json()["splits"]], [("ok", 600)])
        self.assertEqual(split.active, set())
        for bad in ({}, {"dep": 1, "ret": 2, "origin": 3}):
            self.assertEqual(self.http.post("/api/searches/%d/split" % sid, json=bad).status_code, 400)

    def test_verify_on_skyscanner(self):
        sid = self.new(days=1)
        d, _ = self.run_split(sid, self.CHEAP, self.OTHER)
        s, asked = d["splits"][0], []
        watcher = mock.Mock(states=lambda group, number: {}, add=lambda key, dep, ret, url, save: asked.append((key, url, save)))
        with mock.patch.object(server, "verifier", watcher):
            self.assertEqual(self.http.post("/api/searches/%d/split/verify" % sid, json={k: s[k] for k in ("dep", "ret", "origin")}).status_code, 200)
        self.assertEqual([(key[-1], url.split("adultsv2=")[1][0]) for key, url, _ in asked], [("0", "3"), ("1", "2")])
        asked[0][2]([dict(s["parts"][0]["flight"], price=280)], False)
        asked[1][2]([dict(s["parts"][1]["flight"], price=290, out_dep=s["dep"] + "T05:00")], False)  # taký let v prehľade nie je
        self.assertEqual([p["sky"]["price"] for p in self.http.get("/api/searches/%d" % sid).get_json()["splits"][0]["parts"]], [280, None])

    def test_account(self):
        """Rozdelenia idú do účtu s hľadaním a pokazené sa neprijmú."""
        sid = self.new(days=1)
        self.run_split(sid, self.CHEAP, self.OTHER)
        data = db.cloud_export("search", sid)
        copy = db.cloud_import("search", data)
        self.assertEqual(db.get_splits(copy)[0]["parts"], db.get_splits(sid)[0]["parts"])
        for bad in ("{}", "[1]", "[{\"flight\": 1}]", "nie"):
            with self.assertRaises(ValueError):
                db.cloud_import("search", dict(data, splits=[dict(data["splits"][0], parts=bad)]))
        without = {k: v for k, v in data.items() if k != "splits"}  # hľadanie zo staršej verzie
        self.assertEqual(db.get_splits(db.cloud_import("search", without)), [])


if __name__ == "__main__":
    unittest.main()
