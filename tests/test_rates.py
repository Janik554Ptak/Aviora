"""Meny a kurzy. Banka sa v testoch nevolá, odpovede sú pripravené."""
from datetime import datetime
from unittest import mock

from currencies import rates
from tests.common import AppTest

ANSWER = "<Cube time='2027-01-04'>" + "".join("<Cube currency='%s' rate='%s'/>" % (c, r * 2) for c, r in rates.START["rates"].items() if c != "ISK") + "</Cube>"


class Rates(AppTest):
    def setUp(self):
        rates._next = datetime.min

    def test_new_rates_are_saved_and_not_asked_again(self):
        with mock.patch.object(rates, "_download", return_value=ANSWER) as download:
            got = self.http.get("/api/rates").get_json()
            self.http.get("/api/rates")
        self.assertEqual((got["day"], got["rates"]["CZK"], download.call_count), ("2027-01-04", 48.87, 1))
        self.assertEqual(got["rates"]["ISK"], 136.0)  # mena, ktorú banka vynechala, má posledný známy kurz
        self.assertEqual(rates.money(100, "CZK"), "4\u00a0887 CZK")

    def test_without_internet_the_last_rates_stay(self):
        with mock.patch.object(rates, "_download", return_value=ANSWER):
            rates.current()
        for problem in ({"side_effect": OSError("bez siete")}, {"return_value": "<html>údržba</html>"}, {"return_value": ANSWER[:200]}):
            rates._next = datetime.min
            with mock.patch.object(rates, "_download", **problem), self.assertLogs(level="WARNING"):
                self.assertEqual(rates.current()["day"], "2027-01-04")

    def test_currency_is_a_setting(self):
        self.assertEqual(self.http.post("/api/settings", json={"currency": "CZK"}).get_json()["currency"], "CZK")
        self.assertEqual(self.http.post("/api/settings", json={"currency": "XXX"}).status_code, 400)
        self.assertEqual((len(rates.CODES), rates.money(1234.4, "EUR")), (30, "1\u00a0234 €"))
        self.assertIn(rates.windows(), rates.CODES)
