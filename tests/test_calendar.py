"""Ceny v kalendári."""
import sys
import threading
import time
from datetime import date, timedelta
from unittest import mock

from tests.common import AppTest, flight, params
from database import db
from flights import dayprices, kiwi
from places import places
from server import server


class Calendar(AppTest):
    def setUp(self):
        super().setUp()
        self.addCleanup(kiwi.how.__dict__.clear)  # práca vlákna tu beží v hlavnom vlákne, jej nastavenie nesmie ostať ďalším testom
        with db.connect(write=True) as con:
            con.execute("DELETE FROM day_prices")

    @staticmethod
    def trip(**more):
        return server._with_places({"params": params(nearby=[], **more)})["params"]

    @staticmethod
    def work(cal, answer):
        """Prejde všetky úlohy v jednom vlákne. answer(druh, dni) vráti ceny podľa dňa a či je odpoveď plná."""
        asked = []

        def load(key, p, kind, days, price=None):
            asked.append((kind, days))
            prices, full = answer(kind, days)
            db.save_day_prices(key, prices, exact={"quick": 0, "lower": 2}.get(kind, 1))
            missing = [d for d in days if d.isoformat() not in prices]
            return [("quick", missing)] if full and missing else []
        # na vyťaženom počítači by kalendár medzitým zabudol, že je otvorený
        with mock.patch.object(cal, "load", load), mock.patch.object(dayprices, "FORGET", 50 * dayprices.FORGET):
            while True:
                job = cal._next()
                if job is None:
                    return asked
                cal._do(*job)

    def test_calendar_prices(self):
        cal, first = dayprices.DayPrices(), date.today() + timedelta(40)
        day = lambda i: (first + timedelta(i)).isoformat()
        week = [first + timedelta(i) for i in range(7)]
        p = self.trip(nights=5, nights_to=5)
        view = cal.view(p, first, first + timedelta(9))
        self.assertEqual((view["days"], view["left"], view["better"]), ({}, 10, 0))
        self.assertEqual([len(d) for _, d in cal.tasks], [7, 3])  # každý týždeň jedna otázka
        key, asked = cal.plan[0], cal.params
        some = [flight(300 + i, day(1 + i % 2), day(6 + i % 2)) for i in range(kiwi.FULL)]
        with mock.patch.object(kiwi, "quick", return_value=some) as quick:
            more = cal.load(key, asked, "quick", week)
        self.assertEqual(quick.call_args.args[0]["days"], [])
        self.assertEqual(more, [("quick", [week[0]] + week[3:])])  # plná odpoveď, na zvyšné dni sa treba spýtať
        with mock.patch.object(kiwi, "quick", return_value=[flight(400, day(3), day(8)), flight(90, day(4), day(10)), flight(80, day(1), day(6))]) as quick:
            self.assertEqual(cal.load(key, asked, *more[0]), [])  # neplná odpoveď: v ostatné dni nič neletí
        self.assertEqual(quick.call_args.args[0]["days"], sorted(d.weekday() for d in more[0][1]))
        days = cal.view(p, first, first + timedelta(9))["days"]
        self.assertEqual([days[day(i)]["price"] for i in range(7)], [None, 300, 301, 400, None, None, None])  # iná dĺžka pobytu ani deň, na ktorý sa nepýtalo, sa neráta
        with mock.patch.object(kiwi, "search", return_value=[flight(280, day(1), day(6))]):
            cal.load(key, asked, "better", [week[1]])
        with mock.patch.object(kiwi, "quick", return_value=[flight(290, day(1), day(6))]):
            cal.load(key, asked, "quick", [week[1]])  # rýchla cena presnú neprepíše
        self.assertEqual(cal.view(p, first, first + timedelta(9))["days"][day(1)], {"price": 280, "exact": 1})
        useless = [flight(100 + i, day(0), day(9)) for i in range(kiwi.FULL)]  # samé cesty s inou dĺžkou
        with mock.patch.object(kiwi, "quick", return_value=useless):
            self.assertEqual(cal.load(key, asked, "quick", week[:2]), [("exact", [week[0]]), ("exact", [week[1]])])
        far = lambda c: places.arrives_later(places.known({"type": "airport", "kiwi": "VIE"}), places.known({"type": "country", "kiwi": c}))
        self.assertEqual([far(c) for c in ("JP", "TH", "GB", "US", "AE")], [1, 1, 0, 0, 0])

    def test_only_some_weekdays(self):
        cal, first = dayprices.DayPrices(), date.today() + timedelta(40)
        p = self.trip(nights=5, nights_to=5, days=[first.weekday()])
        self.assertEqual(cal.view(p, first, first + timedelta(27))["left"], 4)
        days = cal.tasks[0][1]
        day = lambda d, n=0: (d + timedelta(n)).isoformat()
        with mock.patch.object(kiwi, "quick", return_value=[flight(200 + i, day(days[1]), day(days[1], 5)) for i in range(kiwi.FULL)]) as quick:
            more = cal.load(cal.plan[0], cal.params, *cal.tasks[0])
        self.assertEqual((quick.call_args.args[0]["days"], quick.call_args.args[2:]), ([first.weekday()], (days[0], days[-1])))
        self.assertEqual(more, [("quick", [days[0], days[2]]), ("quick", [days[3]])])  # rovnaký deň v týždni, preto po častiach

    def test_all_days_first_then_exactly_and_the_cheapest_twice(self):
        cal, first = dayprices.DayPrices(), date.today() + timedelta(40)
        p, last = self.trip(nights=5, nights_to=5), first + timedelta(27)
        price = lambda d: 100 + (d - first).days
        cal.view(p, first, last)

        def answer(kind, days):  # každá prvá odpoveď prezradí iba tri dni
            return {d.isoformat(): {"quick": price(d), "better": 200 - price(d), "lower": 50}[kind] for d in (days[:3] if len(days) == 7 else days)}, len(days) == 7
        asked = self.work(cal, answer)
        self.assertEqual([(kind, len(days)) for kind, days in asked], [("quick", 7)] * 4 + [("quick", 4)] * 4)
        view = cal.view(p, first, last)
        self.assertEqual((len(view["days"]), view["left"], view["better"], {d["exact"] for d in view["days"].values()}), (28, 0, 28 + dayprices.LOWER, {0}))
        asked = self.work(cal, answer)
        self.assertEqual(asked, [("better", [first + timedelta(i)]) for i in range(28)])  # od najlacnejšieho
        view = cal.view(p, first, last)
        self.assertEqual((view["left"], view["better"], view["days"][last.isoformat()]), (0, dayprices.LOWER, {"price": 73, "exact": 1}))
        self.assertEqual(self.work(cal, answer), [("lower", [last - timedelta(i)]) for i in range(dayprices.LOWER)])  # najlacnejšie podľa presných cien, nie podľa odhadu
        view = cal.view(p, first, last)
        self.assertEqual((view["left"], view["better"], view["days"][last.isoformat()]), (0, 0, {"price": 50, "exact": 2}))
        self.assertEqual(self.work(cal, answer), [])

    def test_second_check_goes_under_the_known_price(self):
        first, asked = date.today() + timedelta(40), []
        day = lambda i: (first + timedelta(i)).isoformat()
        p = self.trip(nights=5, nights_to=6)

        def search(q, origins, dep, ret, ret_to=None, price_to=None):
            asked.append((dep, ret, ret_to, price_to))
            return [flight(80, dep, ret)] if price_to >= 80 else []
        with mock.patch.object(kiwi, "search", side_effect=search):
            dayprices.DayPrices.load("k", p, "lower", [first], 100)
            dayprices.DayPrices.load("b", dict(p, back=day(0)), "lower", [first + timedelta(3)], 70)
        self.assertEqual(asked, [(day(0), day(5), day(6), 99), (day(0), day(5), day(6), 79), (day(0), day(3), None, 69)])
        prices = lambda key: db.day_prices(key, day(0), day(3), "2000-01-01")
        self.assertEqual((prices("k"), prices("b")), ({day(0): {"price": 80, "exact": 2}}, {day(3): {"price": 70, "exact": 2}}))
        db.save_day_prices("k", {day(0): 95}, exact=1)  # menej istá cena ju neprepíše
        self.assertEqual(prices("k")[day(0)]["price"], 80)

    def test_first_month_is_finished_first(self):
        cal, first = dayprices.DayPrices(), (date.today() + timedelta(70)).replace(day=1)
        p, last = self.trip(nights=5, nights_to=5), first + timedelta(55)
        view = cal.view(p, first, last)
        near = cal.params["near"]
        self.assertEqual(((near + timedelta(1)).day, near.month, view["left"]), (1, first.month, 56))
        asked = self.work(cal, lambda kind, days: ({d.isoformat(): 100 for d in days[:2]}, True))
        self.assertEqual([len(days) for _, days in asked[:8]], [7] * 8)
        rest = [days[0] for _, days in asked[8:]]
        self.assertEqual(len(rest), 24)  # z každej odpovede dva dni, v každom týždni ich chýba päť
        self.assertEqual([d <= near for d in rest], sorted((d <= near for d in rest), reverse=True))
        self.assertEqual(rest[:3], [first + timedelta(i) for i in (2, 4, 6)])
        cal = dayprices.DayPrices()
        cal.view(p, first, last)
        cal.tasks.clear()
        soon, later = ("quick", [first, first + timedelta(1)]), ("quick", [near + timedelta(3)])
        cal._add([later, soon])
        with mock.patch.object(kiwi.gate, "spare", return_value=1):
            self.assertEqual(cal._next()[2], soon)
            self.assertIsNone(cal._next())  # zásoba nestačí na oba mesiace, ďalší počká na prvý
            cal.open, cal.left = True, 3
            with mock.patch.object(kiwi.gate, "spare", return_value=kiwi.BURST):
                cal.tasks.append(later)
                self.assertEqual(cal._next()[2], later)  # zásoby je dosť, idú naraz
            cal.doing.clear()
            self.assertEqual(cal._next()[2], later)

    def test_time_left(self):
        cal, first = dayprices.DayPrices(), (date.today() + timedelta(70)).replace(day=1)
        p = self.trip(nights=5, nights_to=5)
        seconds = lambda: cal.view(p, first, first + timedelta(20))["left_s"]
        with mock.patch.object(kiwi, "gate", kiwi.Gate()):
            with mock.patch.object(kiwi.gate, "spare", return_value=kiwi.BURST):
                self.assertEqual(seconds(), 2)  # všetko pôjde zo zásoby
            with mock.patch.object(kiwi.gate, "spare", return_value=0):
                before = seconds()
                self.assertEqual(before, round((3 + dayprices.GAPS * 21 * 2 / 3) * kiwi.PACE))
                self.assertEqual(cal.view(dict(p), first, first + timedelta(20), light=True)["left_s"], before + 2 * 2 * kiwi.RESERVE)
                seconds()
                cal.tasks.clear()
                cal._add([("quick", [first + timedelta(i) for i in range(4)])])
                slow = seconds()
                for _ in range(6):
                    cal._done("quick", [first, first + timedelta(1)], [("quick", [first])], None)  # každá otázka prinesie jeden deň
                cal.tasks.clear()
                cal._add([("quick", [first + timedelta(i) for i in range(4)])])
                self.assertGreater(seconds(), slow)
        self.assertEqual(cal.view(p, first, first + timedelta(20))["left"] > 0, cal.busy())

    def test_watching_waits_for_the_colours(self):
        cal, first, passed = dayprices.DayPrices(), date.today() + timedelta(40), []
        self.assertFalse(cal.busy())
        cal.view(self.trip(nights=5, nights_to=5), first, first + timedelta(6))
        self.assertTrue(cal.busy())
        self.assertEqual(kiwi.painting, server.calendar.busy)

        def check():  # ako kontrola stráženej trasy vo vlastnom vlákne
            kiwi.how.waits = lambda: kiwi.painting()
            with kiwi.gate:
                passed.append(1)
        with mock.patch.object(kiwi, "painting", cal.busy), mock.patch.object(kiwi, "gate", kiwi.Gate()):
            thread = threading.Thread(target=check, daemon=True)
            thread.start()
            with kiwi.gate:  # farby samy nečakajú
                passed.append(0)
            thread.join(.6)
            self.assertEqual(passed, [0])
            cal.stop()  # začalo sa hľadanie alebo je kalendár zavretý
            thread.join(5)
        self.assertEqual(passed, [0, 1])
        self.assertFalse(cal.busy())
        for work, inside in ((kiwi.Worker().check_favorites, "next_favorite"), (kiwi.Worker().watch_routes, "queue_routes")):
            seen = []
            with mock.patch.object(kiwi, "painting", return_value="farby"), mock.patch.object(kiwi.db, inside, side_effect=lambda *_: seen.append(kiwi.how.waits()) or sys.exit()):
                self.assertRaises(SystemExit, work)
            self.assertEqual(seen, ["farby"])

    def test_checking_waits_for_every_day(self):
        cal, first = dayprices.DayPrices(), date.today() + timedelta(40)
        p, last = self.trip(nights=5, nights_to=5), first + timedelta(13)
        cal.view(p, first, last)
        self.work(cal, lambda kind, days: ({d.isoformat(): 100 for d in days if d != last}, False))
        self.assertEqual((cal.view(p, first, last)["better"], len(cal.better)), (0, 0))  # jeden deň stále chýba
        db.save_day_prices(cal.plan[0], {last.isoformat(): 90}, exact=False)
        self.assertEqual(cal.view(p, first, last)["better"], 14 + dayprices.LOWER)
        busy = cal._next()
        cal.tasks.append(("quick", [first]))
        self.assertEqual((busy[2], cal._next()[2]), (("better", [last], 90), ("quick", [first])))  # farba má prednosť
        self.assertIsNone(cal._next())  # overovanie čaká, kým sa rýchla otázka dokončí
        cal.doing.clear()
        cal.open = False
        self.assertIsNone(cal._next())  # zavretý kalendár nič neoveruje
        cal.open = True
        with mock.patch.object(cal, "load", side_effect=kiwi.KiwiError("kiwi_http|429")):
            cal._do(*cal._next())
            self.assertGreater(cal.view(p, first, last)["better"], 0)  # jeden neúspech ešte nič neznamená
            for _ in range(dayprices.GIVE_UP - 1):
                cal._do(*cal._next())
        view = cal.view(p, first, last)
        self.assertEqual((view["better"], view["error"]), (0, None))  # farby sú, vzdá sa to potichu

    def test_prices_are_prepared_before_opening(self):
        cal, first = dayprices.DayPrices(), date.today() + timedelta(40)
        p, last = self.trip(nights=5, nights_to=5), first + timedelta(13)
        part = lambda kind, days: ({d.isoformat(): 100 for d in (days[:3] if len(days) == 7 else days)}, len(days) == 7)
        self.assertEqual(cal.view(p, first, last, open=False)["left"], 14)
        self.assertEqual([len(d) for _, d in self.work(cal, part)], [7, 7])  # iba celé týždne
        self.assertEqual(cal.view(p, first, last, open=False)["left"], 0)
        cal.built -= dayprices.RETRY + 1
        view = cal.view(p, first, last, open=False)
        self.assertEqual((len(view["days"]), view["left"], view["better"]), (6, 0, 0))
        self.assertEqual(cal.view(p, first, last)["left"], 8)  # po otvorení sa doplní zvyšok
        self.assertEqual([len(d) for _, d in self.work(cal, part)], [4, 4])
        self.assertEqual(len(cal.view(p, first, last)["days"]), 14)
        body = dict(params(nights=5), **{"from": first.isoformat(), "to": last.isoformat()})
        for more, wanted in (({}, True), ({"open": False}, False)):
            with mock.patch.object(server.calendar, "view", return_value={}) as asked:
                self.assertEqual(self.http.post("/api/calendar", json=dict(body, **more), headers=self.head).status_code, 200)
            self.assertIs(asked.call_args.kwargs["open"], wanted)
        self.assertEqual(self.http.post("/api/calendar", json=dict(body, dest=None), headers=self.head).get_json()["error"], "pick_dest")

    def test_older_prices_are_shown_until_new_ones_come(self):
        cal, first = dayprices.DayPrices(), date.today() + timedelta(40)
        p = self.trip(nights=5, nights_to=5)
        cal.view(p, first, first + timedelta(3))
        key, day = cal.plan[0], lambda i: (first + timedelta(i)).isoformat()
        db.save_day_prices(key, {day(0): 100, day(1): 110, day(2): None}, exact=True)
        db.save_day_prices(key, {day(3): 130}, exact=False)
        with db.connect(write=True) as con:
            con.execute("UPDATE day_prices SET at = ? WHERE dep <> ?", (dayprices._ago(hours=dayprices.FRESH_HOURS + 1), day(3)))
        view = dayprices.DayPrices().view(p, first, first + timedelta(3))
        self.assertEqual((view["left"], view["days"]), (3, {day(0): {"price": 100, "exact": 0, "old": 1}, day(1): {"price": 110, "exact": 0, "old": 1}, day(3): {"price": 130, "exact": 0}}))
        db.save_day_prices(key, {day(0): 95}, exact=False)  # čerstvý odhad nahradí aj starú presnú cenu
        self.assertEqual(cal.view(p, first, first + timedelta(3))["days"][day(0)], {"price": 95, "exact": 0})

    def test_prices_by_return_day(self):
        cal, dep = dayprices.DayPrices(), date.today() + timedelta(40)
        day = lambda i: (dep + timedelta(i)).isoformat()
        p = self.trip(nights=5, nights_to=5)
        self.assertEqual(cal.view(p, dep, dep + timedelta(7), light=True)["left"], 8)
        self.work(cal, lambda kind, days: ({d.isoformat(): 100 for d in days}, False))
        self.assertEqual(cal.view(p, dep, dep + timedelta(7), light=True)["better"], 8 + 8)  # aj tu sa každý deň overí
        view = cal.view(p, dep - timedelta(5), dep + timedelta(7), back=dep, light=True)
        week = [dep + timedelta(i) for i in range(1, 8)]
        self.assertEqual((view["left"], cal.tasks[0]), (7, ("quick", week)))
        answer = [flight(200, day(0), day(3)), flight(180, day(0), day(4))]
        with mock.patch.object(kiwi, "search", return_value=answer * 8) as search:
            more = cal.load(cal.plan[0], cal.params, *cal.tasks[0])
        self.assertEqual((search.call_args.args[2:], search.call_args.kwargs), ((day(0), day(1), day(7)), {}))
        self.assertEqual(more, [("quick", week[:2] + week[4:])])
        with mock.patch.object(kiwi, "search", return_value=[flight(150, day(0), day(2))]) as search:
            self.assertEqual(cal.load(cal.plan[0], cal.params, *more[0]), [])
        self.assertEqual(search.call_args.kwargs, {"ret_fly_days": kiwi.fly_days(sorted(d.weekday() for d in more[0][1]))})
        with mock.patch.object(kiwi, "search", return_value=[flight(170, day(0), day(5))]):
            cal.load(cal.plan[0], cal.params, "exact", [week[4]])
        view = cal.view(p, dep, dep + timedelta(7), back=dep, light=True)["days"]
        self.assertEqual({d: v["price"] for d, v in view.items() if v["price"]}, {day(2): 150, day(3): 200, day(4): 180, day(5): 170})
        need = lambda i, size: cal._reserve(cal.params, "quick", [dep + timedelta(i + n) for n in range(size)])
        self.assertEqual([need(1, 7), need(29, 7), need(43, 7), need(1, 2)], [0, 0, dayprices.BACK, dayprices.BACK])  # niečo zo zásoby ostane hľadaniu
        self.assertEqual([cal._reserve({"back": None, "light": True}, "quick", some) for some in (week, week[:2])], [0, 8])  # dni odletu nechajú viac, po výbere hneď treba návraty
        self.assertLess(dayprices.RESERVE, kiwi.BURST - 1)  # inak by sa overovanie nikdy nespustilo
        self.assertGreater(dayprices.RESERVE, kiwi.BURST - 5)  # overovanie zásobu nevyčerpá, berie iba to, čo sa priebežne dopĺňa
        self.assertEqual([cal._reserve({"back": None, "light": False}, kind, week) for kind in ("quick", "exact", "better", "lower")], [0, 4, dayprices.RESERVE, dayprices.RESERVE])
        self.assertFalse(cal._left(cal.plan))
        cal.stop()  # začalo sa hľadanie
        self.assertTrue(cal._left(cal.plan))

    def test_later_return_days_are_prepared(self):
        cal, month = dayprices.DayPrices(), (date.today() + timedelta(70)).replace(day=1)
        dep, last = month + timedelta(20), month + timedelta(40)  # odlet 21., vidno ešte pár dní ďalšieho mesiaca
        p = self.trip(nights=5, nights_to=5)
        look = lambda first=month, last=last, **more: cal.view(p, first, last, back=dep, light=True, **more)
        all_known = lambda kind, days: ({d.isoformat(): 100 for d in days}, False)
        self.assertEqual((look(open=False)["ahead"], look()["ahead"]), (0, 0))  # najprv zobrazené dni
        self.assertEqual({kind for kind, _ in self.work(cal, all_known)}, {"quick"})
        view = look()
        self.assertEqual((view["left"], view["ahead"], view["better"], cal.busy()), (0, dayprices.AHEAD - 20, 20 + dayprices.LOWER, False))
        first = cal._next()[2]
        self.assertEqual(first, ("ahead", [last + timedelta(i + 1) for i in range(7)]))
        after = cal.params["after"]
        self.assertEqual(((after + timedelta(1)).day, after >= last + timedelta(1), after < last + timedelta(32)), (1, True, True))
        self.assertEqual([cal._reserve(cal.params, "ahead", [d]) for d in (last, after, after + timedelta(1))], [8, 8, dayprices.RESERVE])  # vzdialenejší mesiac berie iba to, čo by zo zásoby pretieklo
        cal.ahead.clear()
        self.assertIsNone(cal._next())  # overovanie počká aj na rozrobenú otázku
        self.assertEqual(look()["ahead"], 7)
        cal.ahead.append(("ahead", [last + timedelta(8)]))
        cal._done(*first, [("quick", first[1][:2]), ("exact", [first[1][3]])], None)
        cal.doing.clear()
        self.assertEqual(list(cal.ahead), [("ahead", first[1][:2]), ("ahead", [last + timedelta(8)])])  # deň, na ktorý nepomohla spoločná otázka, počká, kým ho bude vidno
        cal.prepared = False
        asked = self.work(cal, all_known) if look() else None
        kinds = [kind for kind, _ in asked]
        self.assertEqual(kinds, ["ahead"] * 6 + ["better"] * 20)
        self.assertEqual(asked[5][1][-1], dep + timedelta(dayprices.AHEAD))
        view = look(first=last + timedelta(1), last=dep + timedelta(dayprices.AHEAD))  # ďalší mesiac je hotový hneď
        self.assertEqual((view["left"], view["ahead"], len(view["days"])), (0, 0, dayprices.AHEAD - 20))

        far = last + timedelta(60)
        self.assertEqual(look(first=far, last=far)["left"], 1)
        db.save_day_prices(cal.plan[0], {far.isoformat(): 100}, exact=False)
        with db.connect(write=True) as con:
            con.execute("DELETE FROM day_prices WHERE dep < ?", (far.isoformat(),))
        cal.tasks.clear()
        self.assertEqual(look(first=far, last=far)["ahead"], dayprices.AHEAD)
        self.assertEqual(cal.ahead[0][1][0], dep + timedelta(1))
        with mock.patch.object(cal, "load", side_effect=kiwi.KiwiError("kiwi_silent")):
            cal._do(*cal._next())
        view = look(first=far, last=far)
        self.assertEqual((view["ahead"], view["error"], view["left"]), (0, None, 0))  # dopredu to nevyšlo, nikoho to netrápi
        late = date.today() + timedelta(dayprices.SOLD - 2)
        self.assertEqual([len(days) for _, days in cal._further("k", late, late, late, "2000-01-01")], [2])
        with mock.patch.object(kiwi, "search", return_value=[flight(150, dep.isoformat(), (dep + timedelta(2)).isoformat())]) as search:
            cal.load("k", dict(cal.params, back=dep.isoformat()), "ahead", [dep + timedelta(i) for i in range(1, 8)])
        self.assertEqual(search.call_args.args[3:], ((dep + timedelta(1)).isoformat(), (dep + timedelta(7)).isoformat()))  # orientačná otázka na celý týždeň
        cal.view(p, month, last)
        self.assertEqual((len(cal.ahead), cal.prepared), (0, False))  # pred výberom odletu niet čo chystať

    def test_other_month_does_not_wait(self):
        cal, first = dayprices.DayPrices(), date.today() + timedelta(40)
        p = self.trip(nights=6, nights_to=6)
        cal.view(p, first, first + timedelta(20))
        plan, _, task = cal._next()  # jedna požiadavka prvého mesiaca ešte beží
        self.assertEqual(task, ("quick", [first + timedelta(i) for i in range(7)]))
        later = first + timedelta(100)
        self.assertFalse(cal._left(plan))
        self.assertEqual(cal.view(p, later, later + timedelta(20))["left"], 21)
        self.assertTrue(cal._left(plan))  # čakajúca požiadavka starého mesiaca uvoľní miesto
        with mock.patch.object(cal, "load", return_value=[("quick", [first])]):
            cal._do(plan, cal.params, task)
        self.assertEqual([task[1][0] for task in cal.tasks], [later + timedelta(i) for i in (0, 7, 14)])  # jej zvyšok sa už nežiada
        cal.asked -= dayprices.FORGET + 1
        self.assertIsNone(cal._next())  # zavretý kalendár
        self.assertEqual(cal.view(p, later, later + timedelta(20))["left"], 21)

    def test_calendar_tries_again_after_failure(self):
        cal, first = dayprices.DayPrices(), date.today() + timedelta(90)
        p = self.trip(nights=4, nights_to=4)
        self.assertEqual(cal.view(p, first, first)["left"], 1)
        with mock.patch.object(cal, "load", side_effect=kiwi.KiwiError("kiwi_silent")):
            cal._do(*cal._next())
        self.assertEqual([cal.view(p, first, first)[k] for k in ("left", "error")], [0, "kiwi_silent"])
        cal.built -= dayprices.RETRY + 1
        self.assertEqual((cal.view(p, first, first)["left"], cal.error), (1, None))

    def test_threads_fill_the_calendar(self):
        cal, first = dayprices.DayPrices(), date.today() + timedelta(40)
        p, last = self.trip(nights=5, nights_to=5), first + timedelta(27)

        def quick(params, origins, a, b, whole):
            every = [a + timedelta(i) for i in range((b - a).days + 1)]
            every = [d for d in every if not params["days"] or d.weekday() in params["days"]][:3]
            return [flight(100 + i, every[i % len(every)].isoformat(), (every[i % len(every)] + timedelta(5)).isoformat()) for i in range(kiwi.FULL)]
        with mock.patch.object(kiwi, "quick", quick), mock.patch.object(dayprices, "GIVE_UP", 0):
            cal.view(p, first, last)
            cal.start()
            until = time.time() + 20
            while cal.view(p, first, last)["left"] and time.time() < until:
                time.sleep(.02)
            view = cal.view(p, first, last)
        self.assertEqual((len(view["days"]), view["left"], view["error"], cal.doing), (28, 0, None, []))

    def test_finished_search_is_used(self):
        cal, first = dayprices.DayPrices(), date.today() + timedelta(40)
        day = lambda i: (first + timedelta(i)).isoformat()
        p = server._with_places({"params": params(nights=5, nights_to=5)})["params"]
        cal.view(p, first, first + timedelta(5))
        sid = self.create(nights=5, date_from=day(3), date_to=day(8)).get_json()["id"]
        self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(210, dep, ret)])
        with mock.patch.object(cal, "_from_searches", side_effect=AssertionError):
            cal.view(p, first, first + timedelta(5))  # hľadania sa neprechádzajú pri každej otázke
        cal.stop()
        view = cal.view(p, first, first + timedelta(5))
        self.assertEqual((view["days"][day(3)]["price"], len(view["days"])), (210, 1))
        self.assertEqual(dayprices.DayPrices().view(p, first, first + timedelta(5))["left"], 5)
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_quick_pass_of_a_search_is_not_exact(self):
        first = date.today() + timedelta(60)
        day = lambda i: (first + timedelta(i)).isoformat()
        sid = self.create(nights=6, nights_to=7, date_from=day(0), date_to=day(7)).get_json()["id"]
        for job in [j for j in db.next_jobs(sid, 5) if j["rough"]]:
            kiwi.Worker.save({"origin": params()["origin"]}, job, [flight(100, job["dep"], job["ret"])])
        p = server._with_places({"params": params(nights=6, nights_to=7)})["params"]
        limit = "2000-01-01"
        found = lambda: dayprices.DayPrices._from_searches(p, first, first + timedelta(3), limit)[day(0)]
        self.assertEqual(found(), {"price": 100, "exact": 0})
        for ret in (day(6), day(7)):
            kiwi.Worker.save({}, {"search_id": sid, "dep": day(0), "ret": ret, "origin": "VIE", "rough": 0}, [flight(110, day(0), ret)])
            db.set_job({"search_id": sid, "dep": day(0), "ret": ret, "origin": "VIE", "rough": 0}, "ok")
        self.assertEqual(found(), {"price": 110, "exact": 1})
        db.set_job({"search_id": sid, "dep": day(0), "ret": day(6), "origin": "VIE", "rough": 4}, "ok")
        self.assertEqual(found(), {"price": 110, "exact": 2})  # prešla aj druhou kontrolou
        self.http.delete("/api/searches/%d" % sid, headers=self.head)
