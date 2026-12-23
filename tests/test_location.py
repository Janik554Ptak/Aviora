"""Letiská podľa približného miesta. Služba GeoJS sa v testoch nevolá, odpovede sú pripravené."""
from datetime import datetime
from unittest import mock

from places import location
from places import places
from tests.common import AppTest

KOSICE = '{"latitude": "48.7139", "longitude": "21.2581", "accuracy": 50}'


class Location(AppTest):
    def setUp(self):
        self.http.post("/api/settings", json={"near": "on"})
        location.forget()

    def near(self, **answer):
        with mock.patch.object(location, "_download", **answer) as asked:
            return [p["kiwi"] for p in self.http.get("/api/near").get_json()], asked

    def test_airports_near_you(self):
        found, _ = self.near(return_value=KOSICE)
        self.assertTrue({"KSC", "BUD", "KRK"} <= set(found))
        self.assertEqual(location.saved(), [48.7, 21.3])  # ukladá sa iba približne
        self.assertFalse(self.near(return_value=KOSICE)[1].called)  # odpoveď platí dvanásť hodín
        from_vienna = self.http.get("/api/nearby?type=airport&kiwi=VIE").get_json()
        self.assertTrue(all(p["you"] for p in from_vienna) and "KSC" in [p["kiwi"] for p in from_vienna])
        from_london = self.http.get("/api/nearby?type=city&kiwi=London").get_json()  # ďaleko od človeka platí okolie miesta odletu
        self.assertTrue(from_london and not any("you" in p or p["kiwi"] == "KSC" for p in from_london))

    def test_search_prefers_close_airports(self):
        self.assertEqual(places.find("b", origin=True, you=[41.4, 2.2])[0]["kiwi"], "BCN")  # človek je v Barcelone
        self.assertEqual(places.find("b", origin=True)[0]["kiwi"], "BTS")

    def test_turned_off_asks_nobody(self):
        self.near(return_value=KOSICE)
        self.http.post("/api/settings", json={"near": "off"})
        found, asked = self.near(return_value=KOSICE)
        self.assertEqual((found, asked.called, location.saved()), ([], False, None))
        self.assertIn("BTS", [p["kiwi"] for p in self.http.get("/api/nearby?type=airport&kiwi=VIE").get_json()])

    def test_without_internet(self):
        for answer in ({"side_effect": OSError("bez siete")}, {"return_value": "<html>"}, {"return_value": "{}"}, {"return_value": '{"latitude": "nil", "longitude": "nil"}'}, {"return_value": '{"latitude": "0", "longitude": "0"}'}):
            location._next = datetime.min
            with self.assertLogs(level="WARNING"):
                self.assertEqual(self.near(**answer)[0], [])

    def test_lonely_place_looks_further(self):
        self.assertGreaterEqual(len(places.near_you([64.1, -21.9])), 1)  # Island
        self.assertTrue(all(p["you"] for p in places.near_you([-17.7, 178.0])))  # Fidži
