"""Hľadanie miest."""
from tests.common import AppTest, params
from database import db
from places import places


class Places(AppTest):
    def test_places_in_both_languages(self):
        self.assertEqual(places.find("vienna")[0], places.find("viedeň")[0])
        first = lambda q, **k: places.find(q, **k)[0]["label"]
        for typed, expected in (("vi", "Viedeň (VIE)"), ("koš", "Košice (KSC)"), ("kos", "Košice (KSC)"), ("ko", "Košice (KSC)"), ("b", "Bratislava (BTS)"), ("bu", "Budapešť (BUD)")):
            self.assertEqual(first(typed, origin=True), expected, typed)
        for typed, expected in (("vi", "Viedeň (VIE)"), ("wien", "Viedeň (VIE)"), ("nyc", "New York"), ("usa", "Spojené štáty (USA)"), ("uk", "Spojené kráľovstvo"), ("england", "Anglicko"),
                                ("kret", "Kréta"), ("sicily", "Sicília"), ("kanar", "Kanárske ostrovy"), ("barcelna", "Barcelona (BCN)"), ("lon", "Londýn"), ("kos", "Kos (KGS)"), ("koš", "Košice (KSC)")):
            self.assertEqual(first(typed), expected, typed)
        self.assertTrue(places.find("ralph wien memorial")[0]["weak"])
        self.assertEqual([p["kiwi"] for p in places.nearby(places.known({"type": "airport", "kiwi": "VIE"}))][:2], ["BTS", "BRQ"])
        self.assertEqual((places.find("japan")[0]["label"], places.find("japan")[0]["label_en"]), ("Japonsko", "Japan"))
        sid = db.create_search("staré", params(origin={"type": "airport", "kiwi": "VIE", "label": "Viedeň (VIE)"}), [("2027-01-01", "2027-01-05", None, "VIE", 0)])
        self.assertEqual(self.http.get("/api/searches/%d" % sid).get_json()["params"]["origin"]["label_en"], "Vienna (VIE)")
        self.http.delete("/api/searches/%d" % sid, headers=self.head)
