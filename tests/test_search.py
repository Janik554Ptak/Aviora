"""Celé hľadanie od zadania po výsledky."""
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta
from unittest import mock

from tests.common import AppTest, apart, flight, params
from database import db
from flights import kiwi
from places import places
from server import server


class Search(AppTest):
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
        self.assertEqual((data["status"], data["done"], data["total"]), ("done", 13 + 6, 13 + 6))
        self.assertEqual((data["check_total"], data["check_left"]), (6, 0))  # druhá kontrola: jedna na deň a miesto odletu, nie na dĺžku pobytu
        self.assertEqual(len(data["flights"]), 10)  # hrubé ceny nahradili presné
        self.assertEqual({f["origin"] for f in data["flights"]}, {"VIE", "BTS"})
        self.http.post("/api/searches/%d/refresh" % sid, headers=self.head)
        self.assertEqual(self.http.get("/api/searches/%d" % sid).get_json()["rough_left"], 0)  # pri obnove sa hrubý prechod nerobí
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_every_day_is_checked_for_something_cheaper(self):
        first = date.today() + timedelta(30)
        day = lambda i: (first + timedelta(i)).isoformat()
        sid = self.create(nights=5, nights_to=6, date_from=day(0), date_to=day(7)).get_json()["id"]
        asked, seen = [], []

        def exact(p, o, dep, ret, ret_to=None):
            asked.append("exact")
            return [flight(100, dep, ret), flight(120, dep, ret, out_dep=dep + "T18:00")]

        def lower(p, o, dep, ret, ret_to=None, price_to=None):  # Kiwi lacnejšie lety prizná, až keď cena dostane strop
            asked.append((dep, ret, ret_to, price_to))
            seen.append(min(f["price"] for f in db.exact_flights(sid, day(1), "VIE", day(7))))
            return [f for f in (flight(80, dep, day(7), out_dep=dep + "T20:00"), flight(70, dep, day(7), out_dep=dep + "T18:00")) if f["price"] <= price_to][:1] if dep == day(1) and day(7) in (ret, ret_to) else []
        prices = lambda data: sorted((f["price"], f["out_dep"][11:13]) for f in data["flights"] if (f["dep"], f["ret"]) == (day(1), day(7)))
        history = lambda data: [h["price"] for h in self.http.get("/api/flights/%d/history" % next(f["id"] for f in data["flights"] if (f["dep"], f["ret"]) == (day(1), day(7)))).get_json()]
        with mock.patch.object(kiwi, "AT_ONCE", 1):
            data = self.run_worker(sid, exact, lower=lower)
        checks = [(day(0), day(5), day(6), 99), (day(1), day(6), day(7), 99), (day(1), day(6), day(7), 79), (day(1), day(6), day(7), 69), (day(2), day(7), None, 99)]
        self.assertEqual(asked, ["exact"] * 8 + checks)  # až keď sú všetky ceny hotové
        self.assertEqual((data["status"], data["total"], data["done"], data["check_total"], data["check_left"], len(data["days"])), ("done", 11, 11, 3, 0, 3))
        self.assertEqual((prices(data), history(data)), ([(70, "18"), (80, "20"), (100, "10")], [70]))  # let nezlacnel, iba sa našiel neskôr

        self.http.post("/api/searches/%d/refresh" % sid, headers=self.head)
        with mock.patch.object(kiwi.gate, "left", return_value=0):
            waiting = self.http.get("/api/searches/%d" % sid).get_json()
        pace = kiwi.speed()["economy"]
        self.assertEqual((waiting["check_left"], waiting["left"]), (3, round((waiting["total"] - waiting["done"] - 3) * pace)))
        self.assertAlmostEqual(waiting["check_left_s"], 3 * kiwi.CHECK * pace, delta=1)  # kontrola má občas viac otázok, odhad s tým ráta
        asked.clear(), seen.clear()
        with mock.patch.object(kiwi, "AT_ONCE", 1):
            data = self.run_worker(sid, exact, lower=lower)
        self.assertEqual((set(seen), history(data)), ({70}, [70, 70]))  # pri obnove cena ani na chvíľu neposkočí na 100
        self.assertEqual(prices(data)[0][0], 70)
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_check_waits_for_dates_that_failed(self):
        sid, bad = self.create().get_json()["id"], (date.today() + timedelta(32)).isoformat()

        def answer(p, o, dep, ret, ret_to=None):
            if dep == bad:
                raise kiwi.KiwiError("kiwi_silent")
            return [flight(100, dep, ret)]
        data = self.run_worker(sid, answer)
        self.assertEqual((data["status"], data["failed"], data["check_left"], data["total"] - data["done"]), ("done", 1, 1, 1))
        self.http.post("/api/searches/%d/continue" % sid, headers=self.head)
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(100, dep, ret)])
        self.assertEqual((data["status"], data["failed"], data["check_left"], data["done"]), ("done", 0, 0, data["total"]))
        with db.connect(write=True) as con:
            con.execute("DELETE FROM jobs WHERE search_id = ? AND rough = 4", (sid,))  # hľadanie zo staršej verzie
        self.http.post("/api/searches/%d/refresh" % sid, headers=self.head)
        self.assertEqual(self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(100, dep, ret)])["check_total"], 6)
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_whole_flow(self):
        sid = self.create().get_json()["id"]
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(900, dep, ret), flight(800, dep, ret)])
        self.assertEqual((data["status"], len(data["days"]), len(data["flights"])), ("done", 6, 12))
        dep = data["days"][0]["dep"]
        fid = next(f["id"] for f in data["flights"] if f["dep"] == dep)  # termíny sa načítavajú naraz, prvý v zozname môže byť hociktorý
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
        self.assertEqual((data["status"], data["total"], len(data["flights"]), data["params"]["oneway"], data["params"]["days"]), ("done", 4 + 4, 8, True, [4, 5]))
        self.assertEqual([kiwi.is_direct(f) for f in data["flights"][::4]], [False, True])
        self.assertFalse(any(f["open_jaw"] for f in data["flights"]))
        fid = self.http.post("/api/favorites", json={"flight": data["flights"][0]["id"]}, headers=self.head).get_json()["id"]
        self.assertNotIn("ret_dtime_from", str(self.check_favorites([[one(50, data["flights"][0]["dep"])], []]).call_args) if self.http.post("/api/favorites/%d/check" % fid, headers=self.head) else "")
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
        self.assertEqual((data["places"]["BGY"]["label"], data["places"]["BGY"]["country"], data["places"]["KRK"]["type"]), ("Miláno", "Taliansko", "airport"))
        self.assertNotIn("AT", places.countries(europe, params()["origin"]))
        self.assertEqual(self.http.post("/api/flights/%d/verify" % data["flights"][0]["id"], headers=self.head).status_code, 400)
        fid = self.http.post("/api/favorites", json={"flight": data["flights"][0]["id"]}, headers=self.head).get_json()["id"]
        f = db.get_favorite(fid)
        self.assertEqual((f["params"]["dest"]["kiwi"], f["prices"][0]["lowest"]), ("Milan", 40))
        self.http.delete("/api/favorites/%d" % fid, headers=self.head)
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_exact_dates_show_all_flights_and_days_around(self):
        dep = date.today() + timedelta(60)
        day = lambda i: (dep + timedelta(i)).isoformat()
        jobs = server.plan_exact(dep, dep + timedelta(2), ["VIE", "BTS"], False)
        self.assertEqual([j[3:] for j in jobs[:2]], [("VIE", 0), ("BTS", 0)])
        self.assertEqual([(j[0], j[1], j[2]) for j in jobs[2:] if j[0] >= day(0)], [(day(0), day(1), day(5)), (day(1), day(2), day(5)), (day(2), day(3), day(5)), (day(3), day(4), day(5))])
        self.assertEqual(len(server.plan_exact(date.today() + timedelta(1), date.today() + timedelta(9), ["VIE"], False)), 1 + 4)  # minulé dni sa nežiadajú
        body = dict(params(nights=None, days=[0], flex=3), exact=True, date_from=day(0), date_to=day(4))
        sid = self.http.post("/api/searches", json=body, headers=self.head).get_json()["id"]
        row = lambda i, **k: flight(100 + i, day(0), day(4), out_dep="%sT%02d:%02d" % (day(0), 5 + i // 60, i % 60), **k)
        asked = []

        def answer(p, origin, first, ret, ret_to=None, price_from=0, **more):
            asked.append((first, price_from))
            if ret_to:
                return [flight(90, first, day(3))]
            return [row(i) for i in range(70) if 100 + i >= price_from][:15]
        data = self.run_worker(sid, answer)
        p = data["params"]
        self.assertEqual((data["status"], data["total"], p["nights"], p["nights_to"], p["days"], p["flex"], p["exact"]), ("done", 8, 4, 4, [], 0, True))
        fid = data["flights"][0]["id"]
        self.assertEqual(len(self.http.get("/api/flights/%d/history" % fid).get_json()), 1)  # tri odpovede, jeden zápis do vývoja ceny
        self.assertEqual((len(data["flights"]), len(data["days"]), data["more"]), (43, 1, True))  # tri odpovede po 15, na hranici sa jeden let opakuje
        self.assertEqual([a[1] for a in asked if a[0] == day(0)][:3], [0, 114, 128])
        around = {(a["dep"], a["ret"]): a["price"] for a in data["around"]}
        self.assertEqual((around[day(0), day(3)], around[day(0), day(1)]), (90, None))  # neúplná odpoveď znamená, že v ostatné dni nič neletí
        with mock.patch.object(kiwi, "search", side_effect=answer), mock.patch.object(kiwi.time, "sleep"):
            self.assertEqual(self.http.post("/api/searches/%d/more" % sid, headers=self.head).status_code, 200)
        data = self.http.get("/api/searches/%d" % sid).get_json()
        self.assertFalse(data["more"])
        self.assertEqual(len({f["out_dep"] for f in data["flights"]}), len(data["flights"]))
        self.assertEqual(len(data["flights"]), 70)
        self.http.delete("/api/searches/%d" % sid, headers=self.head)
        one = self.http.post("/api/searches", json=dict(body, oneway=True), headers=self.head).get_json()["id"]
        p = self.http.get("/api/searches/%d" % one).get_json()["params"]
        self.assertEqual((p["date_from"], p["date_to"], p["nights"]), (day(0), day(0), 0))
        self.http.delete("/api/searches/%d" % one, headers=self.head)
        for bad in ({"date_to": None}, {"date_to": day(0)}, {"date_to": day(-1)}, {"date_to": "x"}):
            self.assertEqual(self.http.post("/api/searches", json=dict(body, **bad), headers=self.head).status_code, 400, bad)

    def test_missing_days_around_are_asked_at_the_end(self):
        dep = date.today() + timedelta(60)
        day = lambda i: (dep + timedelta(i)).isoformat()
        sid = self.http.post("/api/searches", json=dict(params(), exact=True, date_from=day(0), date_to=day(4)), headers=self.head).get_json()["id"]
        asked = []

        def answer(p, origin, first, ret, ret_to=None, **more):
            if not (ret_to and first == day(0)):
                return [flight(100, first, ret)]
            asked.append((ret, ret_to))
            return [flight(90, first, day(1))] * 15 if len(asked) == 1 else [flight(80, first, day(2))]
        data = self.run_worker(sid, answer)
        self.assertEqual((data["status"], asked), ("done", [(day(1), day(7)), (day(2), day(7))]))
        self.assertEqual({a["ret"]: a["price"] for a in data["around"] if a["dep"] == day(0)}, dict({day(i): None for i in range(3, 8)}, **{day(1): 90, day(2): 80}))
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_exact_dates_survive_an_error_on_the_next_page(self):
        first = [flight(100 + i, out_dep="2027-05-01T%02d:00" % i) for i in range(15)]
        with mock.patch.object(kiwi, "search", side_effect=apart(mock.Mock(side_effect=[first] + [kiwi.KiwiError("kiwi_silent")] * 3))), mock.patch.object(kiwi.time, "sleep"):
            found, more = kiwi.fetch_all(params(kinds="direct"), "VIE", "2027-05-01", "2027-05-21")
        self.assertEqual((len(found), more), (15, 114))
        same = [flight(100, out_dep="2027-05-01T%02d:00" % i) for i in range(15)]  # pri rovnakých cenách sa posunie aspoň o euro
        search = mock.Mock(side_effect=[same, same, []])
        with mock.patch.object(kiwi, "search", side_effect=apart(search, lambda *_, price_to: [flight(70)] if price_to >= 70 else [])):
            found, _ = kiwi.fetch_all(params(kinds="direct"), "VIE", "2027-05-01", "2027-05-21")
        self.assertEqual((found[0]["price"], len(found)), (70, 15))  # druhá kontrola je aj pri presných dátumoch, ten istý let je v zozname raz
        self.assertEqual([c.kwargs.get("price_from") for c in search.call_args_list], [None, 100, 101])

    def test_a_few_nights_more_or_less(self):
        first = date.today() + timedelta(30)
        sid = self.create(nights=5, flex=1, date_from=first.isoformat(), date_to=(first + timedelta(9)).isoformat()).get_json()["id"]
        asked = []
        with mock.patch.object(kiwi, "AT_ONCE", 1):
            data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: asked.append((date.fromisoformat(ret) - date.fromisoformat(dep)).days) or [flight(100, dep, ret)])
        p = data["params"]
        self.assertEqual((p["stay"], p["flex"], p["nights"], p["nights_to"], data["total"], data["check_total"]), (5, 1, 4, 6, 6 + 5 + 4 + 6, 6))
        self.assertEqual((set(asked[:5]), len(asked), set(asked)), ({5}, 15, {4, 5, 6}))  # zvolený počet nocí ide prvý
        self.http.delete("/api/searches/%d" % sid, headers=self.head)
        short = self.http.get("/api/searches/%d" % self.create(nights=2, flex=3).get_json()["id"]).get_json()["params"]
        self.assertEqual((short["nights"], short["nights_to"]), (1, 5))
        for bad in ({"flex": 2}, {"flex": "1"}, {"flex": True}, {"bags": ["x"]}, {"bags": "cabin"}, {"bags": [[]]}):
            self.assertEqual(self.create(**bad).status_code, 400, bad)

    def test_baggage_is_in_the_price(self):
        args = kiwi._common(params(adults=2, children=1, bags=["cabin", "checked"]))
        self.assertEqual([args[k] for k in ("adults_hand_bags", "children_hand_bags", "adults_hold_bags", "children_hold_bags")], [[1, 1], [1], [1, 1], [1]])
        self.assertFalse(any("bags" in k for k in kiwi._common(params())))
        with mock.patch.object(server, "REUSE_HOURS", 24):
            plain = self.create().get_json()["id"]
            self.run_worker(plain, lambda p, o, dep, ret, ret_to=None: [flight(100, dep, ret)])
            sid = self.create(bags=["cabin"]).get_json()["id"]
            self.assertEqual(self.http.get("/api/searches/%d" % sid).get_json()["done"], 0)  # ceny bez batožiny sa neprevezmú
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(150, dep, ret)])
        self.assertEqual(self.http.post("/api/flights/%d/verify" % data["flights"][0]["id"], headers=self.head).get_json()["url"].split("&fare-attributes=")[1], "cabin-bag")
        for x in (plain, sid):
            self.http.delete("/api/searches/%d" % x, headers=self.head)

    def test_past_days_are_skipped(self):
        day = lambda i: (date.today() + timedelta(i)).isoformat()
        jobs = [(day(i), day(i + 5), None, "VIE", 0) for i in range(-3, 3)]
        sid = db.create_search("x", params(nights=5, date_from=day(-3), date_to=day(7)), jobs)
        db.set_job({"search_id": sid, "dep": day(-1), "ret": day(4), "origin": "VIE", "rough": 0}, "again")  # aj ten, ktorý sa mal ešte overiť
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(100, dep, ret)])
        self.assertEqual((data["status"], data["done"], sorted(f["dep"] for f in data["flights"])), ("done", 6 + 6, [day(1), day(2)]))
        self.http.post("/api/searches/%d/refresh" % sid, headers=self.head)
        self.assertEqual([(j["dep"], j["rough"]) for j in db.next_jobs(sid, 10)], [(day(1), 0), (day(2), 0)])
        old = db.create_search("x", params(nights=5, date_from=day(-9), date_to=day(2)), jobs[:1])
        self.assertEqual(self.http.post("/api/searches/%d/refresh" % old, headers=self.head).get_json()["error"], "all_past")
        self.assertTrue(self.http.get("/api/searches/%d" % old).get_json()["past"])
        for x in (sid, old):
            self.http.delete("/api/searches/%d" % x, headers=self.head)

    def test_first_estimate_sets_the_order(self):
        first = date.today() + timedelta(30)
        day = lambda i: (first + timedelta(i)).isoformat()
        sid = self.create(nights=5, date_from=day(0), date_to=day(19)).get_json()["id"]  # 15 dní odletu
        asked = []

        def answer(p, o, dep, ret, ret_to=None):
            asked.append(dep)
            if len(asked) == 1:  # odhad je vidno hneď
                self.assertEqual({(f["dep"], f["price"], f["rough"]) for f in db.get_flights(sid)}, {(day(9), 50, 1), (day(3), 70, 1)})
            return [flight(60, dep, ret)] if dep != day(5) else []
        with mock.patch.object(kiwi, "AT_ONCE", 1):  # po jednej, aby bolo poradie isté
            data = self.run_worker(sid, answer, [flight(70, day(3), day(8)), flight(50, day(9), day(14)), flight(40, day(18), day(23))])  # posledný sa už nezmestí
        self.assertEqual((asked[:2], asked[-1], asked.count(day(5))), ([day(9), day(3)], day(5), 2))  # od najlacnejších, prázdny deň sa overí na konci
        self.assertEqual((data["status"], data["done"], {f["price"] for f in data["flights"]}, {f["rough"] for f in data["flights"]}), ("done", 15 + 15, {60}, {0}))
        self.assertEqual([d["dep"] for d in data["days"] if d["status"] == "empty"], [day(5)])
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_route_without_flights_is_not_checked_day_by_day(self):
        sid = self.create().get_json()["id"]
        asked = []
        data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: asked.append(dep) or [])
        self.assertEqual((data["status"], data["flights"], {d["status"] for d in data["days"]}), ("done", [], {"empty"}))
        self.assertLessEqual(len(asked), 6 + kiwi.AT_ONCE)
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_recent_prices_are_reused(self):
        day = lambda i: (date.today() + timedelta(30 + i)).isoformat()
        old = self.create(date_from=day(0), date_to=day(25)).get_json()["id"]
        self.run_worker(old, lambda p, o, dep, ret, ret_to=None: [flight(100, dep, ret)])
        with mock.patch.object(server, "REUSE_HOURS", 24):
            asked = []
            sid = self.create(date_from=day(2), date_to=day(28)).get_json()["id"]
            data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: asked.append(dep) or [flight(90, dep, ret)])
            self.assertEqual((sorted(asked), data["status"], sorted(f["price"] for f in data["flights"])), ([day(6), day(7), day(8)], "done", [90] * 3 + [100] * 4))
            old_flight = next(f["id"] for f in data["flights"] if f["price"] == 100)
            self.assertEqual([h["price"] for h in self.http.get("/api/flights/%d/history" % old_flight).get_json()], [100])
            two = self.create(date_from=day(0), date_to=day(25), adults=2).get_json()["id"]  # iný počet ľudí má iné ceny
            self.assertEqual(self.http.get("/api/searches/%d" % two).get_json()["done"], 0)
            self.http.post("/api/searches/%d/refresh" % sid, headers=self.head)
            self.assertEqual(self.http.get("/api/searches/%d" % sid).get_json()["done"], 0)  # obnova načíta všetko
        for x in (old, sid, two):
            self.http.delete("/api/searches/%d" % x, headers=self.head)

    def test_older_prices_are_shown_and_loaded_again(self):
        start = lambda **more: self.create(adults=4, **more).get_json()["id"]  # iné zadanie než v ostatných testoch, tie si nechávajú čerstvé ceny
        look = lambda sid: self.http.get("/api/searches/%d" % sid).get_json()
        old, before = start(nights=20, nights_to=21), (datetime.now() - timedelta(hours=3)).replace(microsecond=0).isoformat()
        self.run_worker(old, lambda p, o, dep, ret, ret_to=None: [flight(100, dep, ret)])
        with db.connect(write=True) as con:
            for table, column in (("jobs", "fetched_at"), ("flights", "fetched_at"), ("price_history", "at")):
                con.execute("UPDATE %s SET %s = ? WHERE search_id = ?" % (table, column), (before, old))
        with mock.patch.object(server, "REUSE_HOURS", 24):
            sid = start(nights=20, nights_to=21)
            data = look(sid)
            self.assertEqual((data["total"] - data["done"] - data["check_left"], data["rough_left"], len(data["flights"])), (11, 0, 11))  # ceny sú hneď, rýchly prechod netreba
            self.assertEqual({(f["price"], f["rough"], f["fetched_at"]) for f in data["flights"]}, {(100, 1, before)})
            asked = []
            data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: asked.append(dep) or [flight(90, dep, ret)])
            self.assertEqual((len(asked), {(f["price"], f["rough"]) for f in data["flights"]}, len(data["flights"])), (11, {(90, 0)}, 11))
            self.assertEqual([h["price"] for h in self.http.get("/api/flights/%d/history" % data["flights"][0]["id"]).get_json()], [100, 90])
            again = start(nights=20, nights_to=21)
            data = look(again)
            self.assertEqual((data["total"] - data["done"], {f["price"] for f in data["flights"]}), (0, {90}))  # do hodiny platia aj s druhou kontrolou
            other = start(nights=20)
            data = look(other)
            self.assertEqual((data["check_left"], data["total"] - data["done"]), (5, 5))  # kontrola platila inej skupine dĺžok pobytu, iba posledný deň má v oboch hľadaniach jedinú
        for x in (old, sid, again, other):
            self.http.delete("/api/searches/%d" % x, headers=self.head)

    def test_quick_pass_keeps_exact_prices(self):
        first = date.today() + timedelta(30)
        day = lambda i: (first + timedelta(i)).isoformat()
        sid = self.create(nights=5, nights_to=6, date_from=day(0), date_to=day(7)).get_json()["id"]
        where = {"search_id": sid, "dep": day(0), "origin": "VIE"}
        kiwi.Worker.save({}, dict(where, ret=day(5), rough=0), [flight(100, day(0), day(5))])
        db.set_job(dict(where, ret=day(5), rough=0), "ok")
        kiwi.Worker.save({"origin": params()["origin"]}, dict(where, ret=day(5), rough=1), [flight(90, day(0), day(5)), flight(95, day(0), day(6))])
        self.assertEqual([(f["price"], f["rough"]) for f in db.get_flights(sid)], [(95, 1), (100, 0)])
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_interrupted_search_continues(self):
        sid = self.create().get_json()["id"]
        db.set_status(sid, "running")
        db.resume_interrupted()
        self.assertEqual(db.get_status(sid), "queued")
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_newest_search_goes_first_and_the_other_continues(self):
        long = self.create().get_json()["id"]
        new = []

        def answer(p, o, dep, ret, ret_to=None):
            if not new:  # počas prvého hľadania človek spustí ďalšie
                new.append(self.create(nights=6).get_json()["id"])
            return [flight(100, dep, ret)]
        with mock.patch.object(kiwi, "AT_ONCE", 1):
            data = self.run_worker(long, answer)
        self.assertEqual((data["status"], data["done"], db.next_queued()), ("queued", 1, new[0]))
        other = self.create(nights=4).get_json()["id"]
        self.assertEqual(db.next_queued(), other)
        self.http.post("/api/searches/%d/first" % long, headers=self.head)  # Hľadať toto hneď
        self.assertEqual(db.next_queued(), long)
        data = self.run_worker(long, answer)
        self.assertEqual((data["status"], data["done"]), ("done", data["total"]))
        self.assertEqual(db.next_queued(), other)
        self.http.post("/api/searches/%d/stop" % other, headers=self.head)
        self.http.post("/api/searches/%d/first" % other, headers=self.head)  # zastavené sa samo nerozbehne
        self.assertEqual((db.get_status(other), db.next_queued()), ("stopped", new[0]))
        self.http.post("/api/searches/%d/continue" % other, headers=self.head)
        self.assertEqual(db.next_queued(), other)
        for x in (long, new[0], other):
            self.http.delete("/api/searches/%d" % x, headers=self.head)

    def test_stopped_search_does_not_wait_for_a_stuck_answer(self):
        for week in (False, True):  # zasekne sa presný termín alebo prvý odhad
            first = date.today() + timedelta(30)
            sid = self.create(date_from=first.isoformat(), date_to=(first + timedelta(40)).isoformat()).get_json()["id"]
            stuck, asked = threading.Event(), threading.Event()

            def hang(*_, **__):
                asked.set()
                stuck.wait(20)
                return []

            def stop():
                asked.wait(10)
                self.http.post("/api/searches/%d/stop" % sid, headers=self.head)
            threading.Thread(target=stop).start()
            began = time.monotonic()
            with mock.patch.object(kiwi, "search", side_effect=hang), mock.patch.object(kiwi, "quick", side_effect=hang if week else lambda *_, **__: []), mock.patch.object(kiwi, "LEAVE", .3):
                kiwi.Worker().process(sid)
                took = time.monotonic() - began
                stuck.set()
            self.assertLess(took, 5)
            self.assertEqual(db.get_status(sid), "stopped")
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

    def test_strange_flight_does_not_end_the_search(self):
        leg = lambda day: {"from": "VIE", "to": "NRT", "departureTime": day + "T10:00:00", "arrivalTime": day + "T20:00:00", "durationSeconds": 36000, "stops": 0, "route": ["VIE", "NRT"], "segments": [{"carrier": "OS"}]}
        item = lambda price: {"price": price, "outbound": leg("2027-05-01"), "inbound": dict(leg("2027-05-21"), **{"from": "NRT", "to": "VIE"})}
        broken = [dict(item(90), outbound={k: v for k, v in leg("2027-05-01").items() if k != "durationSeconds"}), dict(item(80), inbound="x"), dict(item(70), outbound=dict(leg("2027-05-01"), departureTime=None)), "x"]
        with mock.patch.object(kiwi, "_call", return_value=broken + [item(100 + i) for i in range(11)]), self.assertLogs(level="WARNING"):
            found = kiwi.search(params(), "VIE", "2027-05-01", "2027-05-21")
        self.assertEqual((len(found), found[0]["price"], kiwi.full(found)), (11, 100, True))  # odpoveď bola plná, hoci sa z nej štyri lety nedajú použiť
        sid = self.create().get_json()["id"]
        third = self.http.get("/api/searches/%d" % sid).get_json()["days"][2]["dep"]
        with self.assertLogs(level="ERROR"):
            data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(100, dep, ret)] if dep != third else {}["durationSeconds"])
        self.assertEqual((data["status"], data["failed"], len(data["flights"])), ("done", 1, len(data["days"]) - 1))
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_failed_second_check_leaves_the_search_finished(self):
        for error in (kiwi.KiwiError("kiwi_refused"), kiwi.Unreachable("kiwi_blocked")):
            sid = self.create(nights=5).get_json()["id"]

            def lower(*_, **__):
                raise error
            data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: [flight(100, dep, ret)], lower=lower)
            self.assertEqual((data["status"], data["error"], {d["status"] for d in data["days"]}, data["failed"] == data["check_failed"] > 0), ("done", None, {"ok"}, True))
            self.http.post("/api/searches/%d/continue" % sid, headers=self.head)  # druhá kontrola sa dá dokončiť
            data = self.run_worker(sid, lambda p, o, dep, ret, ret_to=None: self.fail("presné ceny už sú"), lower=lambda p, o, dep, ret, ret_to=None, price_to=0: [flight(90, dep, ret)] if price_to >= 90 else [])
            self.assertEqual((data["status"], data["done"], data["failed"], {f["price"] for f in data["flights"]}), ("done", data["total"], 0, {90}))
            self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_short_outage_does_not_end_the_search(self):
        sid = self.create(nights=5).get_json()["id"]
        state = {"asked": 0, "away": 0}

        def answer(p, o, dep, ret, ret_to=None):
            state["asked"] += 1
            if state["asked"] > 4 and state["away"] < 20:  # po štvrtom termíne vypadne internet
                raise kiwi.Unreachable("kiwi_blocked")
            return [flight(100, dep, ret)]

        def back():
            state["away"] += 1
            return state["away"] >= 20
        with mock.patch.object(kiwi, "search", side_effect=apart(answer)), mock.patch.object(kiwi, "quick", return_value=[]), mock.patch.object(kiwi, "reachable", side_effect=back), mock.patch.object(kiwi.time, "sleep"):
            kiwi.Worker().process(sid)
        data = self.http.get("/api/searches/%d" % sid).get_json()
        self.assertEqual((data["status"], data["done"], data["failed"], len(data["flights"])), ("done", data["total"], 0, len(data["days"])))
        self.http.post("/api/searches/%d/refresh" % sid, headers=self.head)

        def stop():
            self.http.post("/api/searches/%d/stop" % sid, headers=self.head)
            return False
        with mock.patch.object(kiwi, "search", side_effect=kiwi.Unreachable("kiwi_blocked")), mock.patch.object(kiwi, "quick", return_value=[]), mock.patch.object(kiwi, "reachable", side_effect=stop), mock.patch.object(kiwi.time, "sleep"):
            kiwi.Worker().process(sid)  # zastaviť sa dá aj počas výpadku
        self.assertEqual(self.http.get("/api/searches/%d" % sid).get_json()["status"], "stopped")
        self.http.delete("/api/searches/%d" % sid, headers=self.head)

    def test_connection_probe(self):
        problem = lambda e: mock.patch.object(kiwi.urllib.request, "urlopen", side_effect=e)
        with problem(kiwi.urllib.error.HTTPError(kiwi.URL, 405, "", {}, None)):
            self.assertTrue(kiwi.reachable())  # odmietla, ale odpovedala
        for e in (kiwi.urllib.error.URLError("x"), TimeoutError(), kiwi.http.client.IncompleteRead(b"")):
            with problem(e):
                self.assertFalse(kiwi.reachable())

    def test_unreachable_kiwi_ends_after_a_while(self):
        sid = self.create().get_json()["id"]
        data = self.run_worker(sid, kiwi.Unreachable("kiwi_blocked"))
        self.assertEqual((data["status"], data["error"], data["failed"]), ("error", "kiwi_blocked", 3))
        few = self.create(nights=20, date_from=(date.today() + timedelta(40)).isoformat(), date_to=(date.today() + timedelta(61)).isoformat()).get_json()["id"]
        data = self.run_worker(few, kiwi.Unreachable("kiwi_blocked"))  # menej termínov, ako treba na štyri chyby
        self.assertEqual((data["status"], data["failed"], data["trouble"]), ("error", data["total"] - data["check_total"], None))
        for x in (sid, few):
            self.http.delete("/api/searches/%d" % x, headers=self.head)

    def test_next_search_starts_at_once(self):
        old, new = (self.create(nights=n).get_json()["id"] for n in (6, 7))
        self.assertEqual((db.start_next(), db.get_status(new), db.get_status(old)), (new, "running", "queued"))
        db.go_first(old)  # predbehne aj to, ktoré sa práve začalo
        self.assertEqual((db.get_status(new), db.start_next(), db.start_next()), ("queued", old, new))
        for x in (old, new):
            self.http.delete("/api/searches/%d" % x, headers=self.head)

    def test_worker_survives_a_locked_database(self):
        worker, seen = kiwi.Worker(), []

        def step():
            seen.append(1)
            if len(seen) == 1:
                raise sqlite3.OperationalError("database is locked")
            raise SystemExit  # koniec skúšky
        with mock.patch.object(worker, "wait_for_turn"), mock.patch.object(kiwi.db, "resume_interrupted"), mock.patch.object(worker, "watch_routes"), mock.patch.object(worker, "watch_favorites"), mock.patch.object(worker, "step", side_effect=step), mock.patch.object(kiwi.time, "sleep"), self.assertLogs(level="WARNING"), self.assertRaises(SystemExit):
            worker.run()
        self.assertEqual(len(seen), 2)

    def test_stop(self):
        sid = self.create().get_json()["id"]

        def one_then_stop(p, o, dep, ret, ret_to=None):
            self.http.post("/api/searches/%d/stop" % sid, headers=self.head)
            return [flight(1)]
        data = self.run_worker(sid, one_then_stop)
        self.assertEqual((data["status"], [d["status"] for d in data["days"]].count("ok")), ("stopped", kiwi.AT_ONCE))  # začatá trojica sa dokončí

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
