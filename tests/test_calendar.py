"""Ceny v kalendári."""
from datetime import date, timedelta
from unittest import mock

from tests.common import AppTest, flight, params
from database import db
from flights import kiwi
from places import places
from server import server


class Calendar(AppTest):
    def test_calendar_prices(self):
        cal, first = server.dayprices.DayPrices(), date.today() + timedelta(40)
        day = lambda i: (first + timedelta(i)).isoformat()
        p = server._with_places({"params": params(nights=5, nights_to=5, nearby=[])})["params"]
        view = cal.view(p, first, first + timedelta(5))
        self.assertEqual((view["days"], view["left"]), ({}, 1 + 2 + 6))  # týždeň a dve trojice rýchlo, potom šesť dní presne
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
        self.assertEqual((view["days"][day(3)]["price"], view["left"]), (210, 1 + 2 + 3))  # hotové hľadanie sa využije
        body = dict(params(nights=5), **{"from": day(0), "to": day(5)})
        self.assertEqual(self.http.post("/api/calendar", json=body, headers=self.head).status_code, 200)
        self.assertEqual(self.http.post("/api/calendar", json=dict(body, dest=None), headers=self.head).get_json()["error"], "pick_dest")
        self.http.delete("/api/searches/%d" % sid, headers=self.head)
        far = lambda c: places.arrives_later(places.known({"type": "airport", "kiwi": "VIE"}), places.known({"type": "country", "kiwi": c}))
        self.assertEqual([far(c) for c in ("JP", "TH", "GB", "US", "AE")], [1, 1, 0, 0, 0])

    def test_prices_by_return_day(self):
        cal, dep = server.dayprices.DayPrices(), date.today() + timedelta(40)
        day = lambda i: (dep + timedelta(i)).isoformat()
        p = server._with_places({"params": params(nights=5, nights_to=5)})["params"]
        self.assertEqual(cal.view(p, dep, dep + timedelta(7), light=True)["left"], 1 + 3)  # stačí odhad, presné ceny príjdu po výbere
        view = cal.view(p, dep - timedelta(5), dep + timedelta(7), back=dep, light=True)
        self.assertEqual((view["left"], cal.tasks[0]), (1 + 7, ("quick", dep + timedelta(1), dep + timedelta(7))))
        with mock.patch.object(kiwi, "search", return_value=[flight(200, day(0), day(3)), flight(180, day(0), day(4))]) as search:
            cal.load(cal.plan[0], cal.params, *cal.tasks[0])
        self.assertEqual(search.call_args.args[2:], (day(0), day(1), day(7)))
        self.assertEqual({d: v["price"] for d, v in cal.view(p, dep, dep + timedelta(7), back=dep, light=True)["days"].items()}, {day(3): 200, day(4): 180})
        need = lambda i, size: cal._reserve(cal.params, "quick", dep + timedelta(i), dep + timedelta(i + size - 1))
        self.assertEqual([need(1, 7), need(29, 7), need(43, 7), need(1, 1)], [0, 0, kiwi.BURST - 2, kiwi.BURST - 2])  # zásoba ostane hľadaniu
        self.assertTrue(cal._known(cal.plan, "exact", dep + timedelta(3), dep + timedelta(3), back=day(0)))
        self.assertFalse(cal._left(cal.plan))
        cal.stop()  # začalo sa hľadanie
        self.assertTrue(cal._left(cal.plan))

    def test_other_month_does_not_wait(self):
        cal, first = server.dayprices.DayPrices(), date.today() + timedelta(40)
        p = server._with_places({"params": params(nights=6, nights_to=6)})["params"]
        cal.view(p, first, first + timedelta(20))
        plan, _, task = cal._next()  # jedna požiadavka prvého mesiaca ešte beží
        self.assertEqual(task, ("quick", first, first + timedelta(6)))
        later = first + timedelta(100)
        self.assertFalse(cal._left(plan))
        cal.view(p, later, later + timedelta(20))
        self.assertTrue(cal._left(plan))  # čakajúca požiadavka starého mesiaca uvoľní miesto
        self.assertEqual(cal._next()[2], ("quick", later, later + timedelta(6)))
        three = ("quick", later, later + timedelta(2))
        self.assertFalse(cal._known(cal.plan, *three))
        db.save_day_prices(cal.plan[0], {(later + timedelta(i)).isoformat(): 100 for i in range(3)}, exact=False)
        self.assertTrue(cal._known(cal.plan, *three))
        self.assertFalse(cal._known(cal.plan, "exact", later, later))
        while cal.tasks[0][0] == "quick":
            cal.tasks.popleft()
        self.assertEqual(cal._next()[2][0], "exact")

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
