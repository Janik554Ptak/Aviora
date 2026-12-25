"""Cesta na letisko: čítanie odpovedí, výber spoja, súčet s letom a adresy servera. Bez internetu."""
from datetime import date, timedelta
from unittest import mock

from tests.common import AppTest, flight, params
from database import db
from places import places
from server import server
from transport import rides

HOME = {"label": "Košice", "lat": 48.72, "lon": 21.26}
POINT = {"label": "Košice", "at": [48.72, 21.26]}
DAY = date.today() + timedelta(30)


def offer(price, dep, arr, air=True, by="FlixBus"):
    return {"by": by, "price": price, "dep": dep, "arr": arr, "from": "A", "to": "B", "air": air, "changes": 0, "url": "https://example.com"}


class Services(AppTest):
    def test_flixbus(self):
        town = lambda i, name, lat, lon, real=True: {"id": i, "name": name, "country": "xx", "location": {"lat": lat, "lon": lon}, "is_flixbus_city": real}
        ride = lambda price, status="available": {"status": status, "price": {"total": price, "total_with_platform_fee": price + 1}, "legs": [{}], "departure": {"date": "%sT02:25:00+01:00" % DAY, "station_id": "s1"}, "arrival": {"date": "%sT05:35:00+01:00" % DAY, "station_id": "s2"}}

        def ask(url, *a, **k):
            if "autocomplete" in url:
                return [town("ke", "Košice", 48.721, 21.258), town("x", "Kosice stop", 48.72, 21.26, False)] if "Ko" in url else [town("far", "Sprague Airport", 47.3, -117.9), town("bud", "Budapest Airport", 47.433, 19.262), town("city", "Budapest", 47.5, 19.04)]
            self.assertIn("from_city_id=ke&to_city_id=bud", url)
            return {"stations": {"s1": {"name": "Košice"}, "s2": {"name": "Budapest Airport"}}, "trips": [{"results": {"1": ride(17), "2": ride(5, "sold_out")}}]}
        with mock.patch.object(rides, "_ask", side_effect=ask):
            found = rides.flixbus(POINT, places.airport("BUD"), DAY, True)
        self.assertEqual([(o["price"], o["dep"][11:], o["arr"][11:], o["to"], o["air"]) for o in found], [(18, "02:25", "05:35", "Budapest Airport", True)])

    def test_regiojet(self):
        station = lambda i, name, lat, lon: {"id": i, "fullname": name, "latitude": lat, "longitude": lon}
        lands = [{"code": "SK", "cities": [{"id": 1, "name": "Košice", "stations": [station(11, "Košice", 48.72, 21.26)]}]},
                 {"code": "AT", "cities": [{"id": 2, "name": "Vienna", "stations": [station(21, "Vienna - Hbf", 48.185, 16.38), station(22, "Vienna Airport", 48.12, 16.56)]}]}]
        route = lambda to, day, **over: dict({"bookable": True, "priceFrom": 30.5, "departureTime": "%sT03:50:00.000+01:00" % day, "arrivalTime": "%sT15:50:00.000+01:00" % day, "departureStationId": 11, "arrivalStationId": to, "transfersCount": 2}, **over)
        with mock.patch.object(rides, "_ask", side_effect=lambda url, *a, **k: lands if "consts" in url else {"routes": [route(21, DAY), route(22, DAY), route(22, DAY, bookable=False), route(22, DAY + timedelta(1))]}):
            found = rides.regiojet(POINT, places.airport("VIE"), DAY, True)
            self.assertEqual(rides.regiojet(dict(POINT, at=[10, 10]), places.airport("VIE"), DAY, True), [])
        self.assertEqual([(o["to"], o["air"], o["changes"]) for o in found], [("Vienna - Hbf", False, 2), ("Vienna Airport", True, 2)])


class Choice(AppTest):
    def test_ride_must_fit_the_flight(self):
        early, late, city = offer(10, "2027-05-01T01:00", "2027-05-01T05:00"), offer(5, "2027-05-01T05:00", "2027-05-01T08:30"), offer(9, "2027-05-01T02:00", "2027-05-01T06:30", air=False)
        self.assertEqual(rides.fitting([late, city, early], "2027-05-01T10:00", True), [early, city])  # na letisko dve hodiny vopred, do mesta tri
        self.assertEqual(rides.fitting([city], "2027-05-01T09:00", True), [])
        self.assertEqual(rides.fitting([offer(9, "2027-05-01T20:30", "2027-05-01T23:00"), offer(9, "2027-05-01T21:30", "2027-05-02T01:00", air=False), offer(9, "2027-05-02T11:00", "2027-05-02T15:00")], "2027-05-01T20:00", False), [])
        quick, cheap = offer(20, "2027-05-01T21:00", "2027-05-02T00:00"), offer(18, "2027-05-02T06:00", "2027-05-02T09:00")
        self.assertEqual(rides.fitting([cheap, quick], "2027-05-01T20:00", False)[0], quick)  # dve eurá nestoja za noc na letisku
        self.assertEqual(rides.days_of("2027-05-01T10:00", True), ["2027-04-30", "2027-05-01"])
        self.assertEqual(rides.days_of("2027-05-01T10:00", False), ["2027-05-01"])


class Whole(AppTest):
    def setUp(self):
        server.travel = rides.Rides()  # bez vlákna, hľadá sa ručne
        with db.connect(write=True) as con:
            con.execute("DELETE FROM rides")

    def work(self, found):
        with mock.patch.object(rides, "SERVICES", (lambda home, air, day, there: found(air["code"], day.isoformat(), there),)), mock.patch.object(rides, "road", return_value=500):
            for _ in range(200):
                items = server.travel.next_items()
                if not items:
                    return
                for i in items:
                    server.travel.load_safely(*i)

    def test_from_tick_to_whole_price(self):
        for bad in ({}, "Košice", {"label": "", "lat": 1, "lon": 1}, {"label": "X", "lat": "1", "lon": 1}, {"label": "X", "lat": 91, "lon": 1}, {"label": "X", "lat": True, "lon": 1}):
            r = self.create(home=bad)
            self.assertEqual((r.status_code, r.get_json()["error"]), (400, "home"), bad)
        bud = places.known({"type": "airport", "kiwi": "BUD"})
        sid = self.create(nearby=[bud], adults=2, children=1, infants=1).get_json()["id"]
        make = lambda p, o, dep, ret, ret_to=None: [flight(100, dep, ret, out_from="BUD", in_to="BUD")] if o == "BUD" else [flight(90, dep, ret)]
        data = self.run_worker(sid, make)
        self.assertNotIn("rides", data)  # bez zaškrtnutia sa nič nehľadá
        self.assertEqual(server.travel.wanted, {})
        look = lambda: self.http.get("/api/searches/%d" % sid).get_json()
        self.assertEqual(self.http.post("/api/searches/%d/home" % sid, json={"home": HOME}).status_code, 200)
        first = look()
        self.assertGreater(first["rides"]["left"], 0)
        self.assertTrue(all(not exact for _, exact in first["rides"]["prices"].values()))

        def found(code, day, there):
            price = 10 if code == "BUD" else 30
            return [offer(price, day + "T03:00", day + "T06:00")] if there else [offer(price + 1, day + "T22:00", day + "T23:30")]
        for _ in range(5):
            self.work(found)
            data = look()
        self.assertEqual(data["rides"]["left"], 0)
        whole = lambda f: f["price"] + data["rides"]["prices"][str(f["id"])][0]
        best = min(data["flights"], key=whole)
        self.assertEqual((best["origin"], whole(best), data["rides"]["prices"][str(best["id"])]), ("BUD", 163, [63, 1]))  # traja platiaci, dojča nie
        self.assertEqual({p for p, _ in data["rides"]["prices"].values()}, {63, 183})  # ostatné sa odhadnú podľa známych
        self.assertEqual([s["best"] for s in self.http.get("/api/searches").get_json() if s["id"] == sid], [163])
        self.assertEqual(([(s["id"], s["best"]) for s in server.search_list([sid])], server.search_list([0]), server.search_list([])), ([(sid, 163)], [], []))  # iba vybrané hľadania
        one = self.http.get("/api/flights/%d/rides" % best["id"]).get_json()
        self.assertEqual((one["left"], one["there"]["offers"][0]["price"], one["back"]["offers"][0]["price"], one["there"]["km"], one["there"]["fuel"]), (0, 30, 33, 500, 60))
        self.http.post("/api/searches/%d/home" % sid, json={"home": None})
        self.assertNotIn("rides", look())
        self.assertEqual(self.http.get("/api/flights/%d/rides" % best["id"]).status_code, 400)

    def test_no_ride_means_car_and_near_airport_is_free(self):
        travel, f = server.travel, dict(flight(50, "2027-05-01", "2027-05-05"), id=1, origin="VIE")
        see = lambda home, **over: travel.view([dict(f, **over)], home, False, 2, lambda f: "VIE", lambda f: f["id"])
        self.assertEqual(see({"label": "Schwechat", "lat": 48.14, "lon": 16.48}), {"left": 0, "prices": {1: [0, 1]}, "found": False})
        see(HOME)
        self.work(lambda code, day, there: [])
        got = see(HOME)
        self.assertEqual((got["prices"][1], got["left"], got["found"]), ([120, 0], 0, False))  # palivo za auto, nie za osobu
        see(HOME, out_from="QQQ", in_to=None, out_dep=None, in_arr=None)  # ručná cena ani neznáme letisko nič nepokazia

    def test_no_car_across_the_sea(self):
        travel, york = server.travel, {"label": "New York", "lat": 40.71, "lon": -74.0}
        self.assertIsNone(travel.car(york, "VIE"))
        dublin = {"label": "Dublin", "lat": 53.35, "lon": -6.26}
        self.assertGreater(travel.car(dublin, "LHR"), 450)
        travel.known[travel.key(dublin, "LHR", "car", "")] = ("9999", 210)  # mapa skrátila cestu po breh
        self.assertIsNone(travel.car(dublin, "LHR"))
        f = dict(flight(50, "2027-05-01", "2027-05-05"), id=1, origin="VIE")
        self.assertEqual(travel.view([f], york, False, 1, lambda f: "VIE", lambda f: f["id"])["prices"], {1: [0, 0]})
        self.assertEqual([travel.details(f, york, False, 1, "VIE")["there"][k] for k in ("km", "fuel")], [None, None])

    def test_unsold_day_and_outage(self):
        far = date.today() + timedelta(200)
        asked = []

        def found(code, day, there):
            asked.append(day)
            return [] if day == far.isoformat() else [offer(10, day + "T22:00", (date.fromisoformat(day) + timedelta(1)).isoformat() + "T02:00")]
        with mock.patch.object(rides, "SERVICES", (lambda home, air, day, there: found(air["code"], day.isoformat(), there),)):
            server.travel.load(HOME, "VIE", "there", far.isoformat())
        got = server.travel.get(HOME, "VIE", "there", far.isoformat())[0]
        self.assertEqual((got["dep"], got["arr"][:10], got["of"]), (far.isoformat() + "T22:00", (far + timedelta(1)).isoformat(), asked[1]))
        self.assertEqual(date.fromisoformat(asked[1]).weekday(), far.weekday())
        self.assertLessEqual(date.fromisoformat(asked[1]), date.today() + timedelta(35))

        def silent(*a):
            raise OSError("bez internetu")
        item = (HOME, "BUD", "there", DAY.isoformat())
        with mock.patch.object(rides, "SERVICES", (silent, silent)):
            server.travel.load_safely(*item)
        self.assertIsNone(server.travel.get(*item))
        self.assertFalse(server.travel.missing(item))  # skúsi sa znova až po chvíli
        with mock.patch.object(rides, "SERVICES", (silent, lambda *a: [offer(10, "2027-05-01T01:00", "2027-05-01T05:00")])):
            server.travel.load(*item)
        self.assertEqual(len(server.travel.get(*item)), 1)
        again = rides.Rides()  # po reštarte appky sa nájdené spoje nestratia
        self.assertEqual(len(again.get(*item)), 1)

    def test_every_town(self):
        """Aj obec, kam nejde autobus ani vlak. Čo nie je obec, sa nepočíta a to isté mesto je v zozname raz."""
        place = lambda name, country, lat, lon, kind="PPL", people=None: {"name": name, "country_code": country, "latitude": lat, "longitude": lon, "feature_code": kind, "population": people}
        answer = {"results": [place("Kosice", "BA", 44.27, 18.52, "MT"), place("Košice", "CZ", 49.33, 14.75, people=690), place("Košice", "SK", 48.8, 21.2, "PPLA", 225044), place("Košická Belá", "SK", 48.73, 21.27), place("Košičany", "SK", 48.4, 21.9)]}
        flix = [{"id": "ke", "name": "Košice", "country": "SK", "at": [48.721, 21.258]}]
        with mock.patch.object(rides, "_flix_towns", return_value=flix), mock.patch.object(rides, "_regio_stations", return_value=[]), mock.patch.object(rides, "_ask", return_value=answer) as asked:
            self.assertEqual([(t["label"], t["code"], t["lat"]) for t in self.http.get("/api/towns?q=Košic").get_json()], [("Košice", "SK", 48.72), ("Košice", "CZ", 49.33), ("Košičany", "SK", 48.4)])
            self.assertIn("name=Ko%C5%A1ic&", asked.call_args[0][0])
        answer = {"results": [dict(place("Wien", "US", 44.9, -90.3), admin1="Wisconsin"), dict(place("Wien", "US", 39.8, -92.9), admin1="Missouri"), place("Wien", "AT", 48.3, 16.5, "PPLX")]}
        flix = [{"id": "v", "name": "Vienna", "country": "AT", "at": [48.2, 16.37]}, {"id": "x", "name": "Wittenberg", "country": "DE", "at": [51.87, 12.64]}]
        with mock.patch.object(rides, "_flix_towns", return_value=flix), mock.patch.object(rides, "_regio_stations", return_value=[]), mock.patch.object(rides, "_ask", return_value=answer):
            found = self.http.get("/api/towns?q=wien").get_json()  # mesto pod iným názvom je prvé, rovnomenné obce rozlíši kraj
            self.assertEqual([(t["label"], t["code"]) for t in found], [("Vienna", "AT"), ("Wien", "US"), ("Wien", "US"), ("Wittenberg", "DE")])
            self.assertEqual([t["country"].split(", ")[1:] for t in found], [[], ["Wisconsin"], ["Missouri"], []])
        with mock.patch.object(rides, "_flix_towns", side_effect=OSError), mock.patch.object(rides, "_regio_stations", side_effect=OSError), mock.patch.object(rides, "_ask", return_value={"generationtime_ms": 1}):
            self.assertEqual(self.http.get("/api/towns?q=nikde").get_json(), [])

    def test_towns(self):
        found = [{"id": "ke", "name": "Košice", "country": "SK", "at": [48.721, 21.258]}, {"id": "a", "name": "Košice Airport", "country": "SK", "at": [48.66, 21.24]}]
        with mock.patch.object(rides, "_flix_towns", return_value=found), mock.patch.object(rides, "_regio_stations", return_value=[{"town": "Košice", "country": "SK", "at": [48.72, 21.26]}, {"town": "Kolín", "country": "CZ", "at": [50, 15.2]}]):
            self.assertEqual(self.http.get("/api/towns?q=ko").get_json(), [{"label": "Košice", "country": "Slovensko", "code": "SK", "lat": 48.72, "lon": 21.26}, {"label": "Kolín", "country": "Česko", "code": "CZ", "lat": 50, "lon": 15.2}])
            self.assertEqual(self.http.get("/api/towns?q=k").get_json(), [])
        with mock.patch.object(rides, "_ask", side_effect=OSError), mock.patch.object(rides, "_remember", side_effect=OSError):
            self.assertEqual(self.http.get("/api/towns?q=kos").status_code, 502)
