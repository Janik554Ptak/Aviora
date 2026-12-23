"""Hľadanie miest."""
from tests.common import AppTest, params
from database import db
from places import places


class Places(AppTest):
    def test_places_in_every_language(self):
        self.assertEqual(places.find("vienna")[0], places.find("viedeň")[0])
        first = lambda q, **k: places.find(q, **k)[0]["label"]
        for typed, expected in (("vi", "Viedeň (VIE)"), ("koš", "Košice (KSC)"), ("kos", "Košice (KSC)"), ("ko", "Košice (KSC)"), ("b", "Bratislava (BTS)"), ("bu", "Budapešť (BUD)")):
            self.assertEqual(first(typed, origin=True), expected, typed)
        for typed, expected in (("vi", "Viedeň (VIE)"), ("wien", "Viedeň (VIE)"), ("nyc", "New York"), ("usa", "Spojené štáty (USA)"), ("uk", "Spojené kráľovstvo"), ("england", "Anglicko"),
                                ("kret", "Kréta"), ("sicily", "Sicília"), ("kanar", "Kanárske ostrovy"), ("barcelna", "Barcelona (BCN)"), ("lon", "Londýn"), ("kos", "Kos (KGS)"), ("koš", "Košice (KSC)")):
            self.assertEqual(first(typed), expected, typed)
        self.assertTrue(places.find("ralph wien memorial")[0]["weak"])
        self.assertEqual([p["kiwi"] for p in places.nearby(places.known({"type": "airport", "kiwi": "VIE"}))][:2], ["BTS", "BUD"])
        self.assertEqual(places.find("japan")[0]["label"], "Japonsko")
        self.addCleanup(places.use, "sk")
        sid = db.create_search("staré", params(origin={"type": "airport", "kiwi": "VIE", "label": "Viedeň (VIE)"}), [("2027-01-01", "2027-01-05", None, "VIE", 0)])
        for lang, city, typed in (("en", "Vienna (VIE)", "vienn"), ("cs", "Vídeň (VIE)", "vídeň"), ("de", "Wien (VIE)", "wien"), ("ru", "Вена (VIE)", "вена")):
            self.http.post("/api/settings", json={"lang": lang})
            self.assertEqual(self.http.get("/api/searches/%d" % sid).get_json()["params"]["origin"]["label"], city)
            self.assertEqual([places.find(q)[0]["kiwi"] for q in (typed, "viedeň", "vienna")], ["VIE"] * 3)  # po slovensky a po anglicky sa dá hľadať vždy
        self.http.delete("/api/searches/%d" % sid, headers=self.head)
