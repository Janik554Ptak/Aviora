"""Otázky na Kiwi a výber letov z odpovedí."""
import time
import threading
import http.client
import ssl
import urllib.error
import urllib.request
import unittest
from unittest import mock

from tests.common import flight, params
import truststore

from app import net
from flights import kiwi, skyscanner
from places import places


class Kiwi(unittest.TestCase):
    def test_direct_and_connecting_flights(self):
        direct, via = [flight(100 + i, out_dep="2027-05-01T%02d:00" % i, codes=["FR"]) for i in range(15)], [flight(50 + i, out_stops=1, out_dep="2027-05-01T%02d:30" % i) for i in range(15)]
        ask = lambda kinds, answers: self.fetched(params(kinds=kinds), answers)
        got, calls = ask("both", [via, direct[:1]])            # najlacnejšie sú len s prestupom, priamy sa dohľadá
        self.assertEqual((len(got), sum(map(kiwi.is_direct, got)), kiwi.kinds(calls[1].args[0])), (16, 1, "direct"))
        got, calls = ask("both", [direct, via[:1]])            # a naopak
        self.assertEqual((len(got), calls[1].kwargs["exclude_airlines"]), (16, "FR"))
        self.assertEqual(len(ask("both", [direct[:3]])[1]), 1)  # neúplná odpoveď znamená, že viac letov nie je
        got, _ = ask("via", [direct[:3] + via[:2]])
        self.assertEqual(len(got), 2)
        self.assertEqual(kiwi._common(params(kinds="direct"))["max_sector_stopovers"], 0)
        self.assertNotIn("max_sector_stopovers", kiwi._common(params(kinds="both")))
        self.assertTrue(skyscanner.build_url(params(kinds="via", max_stops=1), "2027-08-20", "2027-09-09").endswith("&stops=!direct,!twoPlusStops"))
        self.assertTrue(skyscanner.build_url(params(max_stops=0), "2027-08-20", "2027-09-09").endswith("&stops=!oneStop,!twoPlusStops"))

    def fetched(self, p, answers):
        with mock.patch.object(kiwi, "search", side_effect=answers) as search:
            return kiwi.fetch_kinds(p, "VIE", "2027-05-01", "2027-05-21"), search.call_args_list

    def test_empty_answer_is_checked_again(self):
        seg = lambda a, b: {"from": a, "to": b, "departureTime": "2027-05-01T10:00:00", "arrivalTime": "2027-05-01T12:00:00", "durationSeconds": 7200, "stops": 0, "route": [a, b], "segments": [{"carrier": "FR"}]}
        part = lambda a, b, **more: dict({"from": a, "to": b, "toCity": "City " + b, "toName": "Airport " + b, "departureTime": "2027-05-01T10:00:00", "arrivalTime": "2027-05-01T12:00:00", "durationSeconds": 6600, "carrier": "CA", "carrierName": "Air China", "flightNumber": "CA720"}, **more)
        way = kiwi.to_flight({"price": 1, "outbound": dict(seg("BUD", "HND"), stops=1, route=["BUD", "PEK", "HND"], segments=[part("BUD", "PEK"), part("PEK", "HND", durationSeconds="?")]), "inbound": seg("HND", "BUD")})
        self.assertEqual(way["out_path"][0], {"from": "BUD", "to": "PEK", "from_city": None, "to_city": "City PEK", "from_name": None, "to_name": "Airport PEK", "airline": "Air China", "number": "CA720", "dep": "2027-05-01T10:00", "arr": "2027-05-01T12:00", "min": 110})
        self.assertEqual((way["out_via"], way["out_path"][1]["min"], way["in_path"]), ("PEK", None, None))  # priamy let prestupy nemá
        item, p = {"price": 50, "outbound": seg("VIE", "NAP"), "inbound": seg("NAP", "VIE"), "bookingUrl": "javascript:alert(1)"}, params(dest=places.find("neapol")[0])
        ask = lambda answers: (mock.patch.object(kiwi, "_call", side_effect=answers), mock.patch.object(kiwi.time, "sleep"))
        for answers, found in (([[], [item]], 1), ([[], [], []], 0)):  # výpadok sa prekoná, naozaj prázdny deň ostane prázdny
            call, sleep = ask(answers)
            with call as c, sleep:
                got = kiwi.search(p, "VIE", "2027-05-01", "2027-05-05")
            self.assertEqual((len(got), c.call_count), (found, len(answers)))
        never = params(dest=places.find("tokio")[0], kinds="direct")
        for answers in ([[], [], []], [[]]):  # kde nič nelieta, tam sa druhýkrát nečaká
            call, sleep = ask(answers)
            with call as c, sleep:
                self.assertEqual((kiwi.search(never, "KSC", "2027-05-01", "2027-05-05"), c.call_count), ([], len(answers)))
        self.assertIsNone(kiwi.to_flight(item)["url"])  # odkaz smie viesť iba na https

    def test_lower_ceiling_reveals_hidden_flights(self):
        hidden, asked = [flight(633.4, out_dep="2027-05-01T06:00"), flight(610, out_dep="2027-05-01T07:00")], []

        def search(p, origin, dep, ret, ret_to=None, price_to=None):
            asked.append((ret_to, price_to))
            return [f for f in hidden if f["price"] <= price_to][:1]
        ask = lambda p, price: [f["price"] for f in kiwi.fetch_lower(p, "VIE", "2027-05-01", "2027-05-20", "2027-05-22", price)]
        with mock.patch.object(kiwi, "search", side_effect=search):
            self.assertEqual(ask(params(), 716.5), [610, 633.4])  # pýta sa, kým pod nájdenou cenou niečo je
            self.assertEqual(asked, [("2027-05-22", 716), ("2027-05-22", 633), ("2027-05-22", 609)])
            self.assertEqual((ask(params(kinds="via"), 716), ask(params(), 1)), ([], []))  # priamy let sa pri hľadaní prestupov neráta
        known = [flight(700, out_dep="2027-05-01T06:00"), flight(650, out_dep="2027-05-01T09:00")]
        with mock.patch.object(kiwi, "search", side_effect=search):
            self.assertEqual([f["price"] for f in kiwi.with_lower(params(), "VIE", "2027-05-01", "2027-05-21", known)], [610, 633.4, 650])  # ten istý let je v zozname raz, s nižšou cenou
        with mock.patch.object(kiwi, "search", side_effect=kiwi.KiwiError("kiwi_silent")), mock.patch.object(kiwi.time, "sleep"):
            self.assertEqual(kiwi.with_lower(params(), "VIE", "2027-05-01", "2027-05-21", known), known)
        with mock.patch.object(kiwi, "_call", return_value=[]) as call, mock.patch.object(kiwi.time, "sleep") as sleep:
            kiwi.search(params(), "VIE", "2027-05-01", "2027-05-21", price_to=100)  # nič lacnejšie nie je, na to netreba čakať
        self.assertEqual((call.call_count, sleep.call_count, call.call_args.args[0]["price_to"]), (1, 0, 100))

    def test_same_price_puts_the_shorter_flight_first(self):
        long, short, unknown = flight(500, out_min=900, out_dep="2027-05-01T06:00"), flight(500, out_min=700, in_min=250, out_dep="2027-05-01T07:00"), flight(500, out_min=None, in_min=None)
        cheap, oneway = flight(499.5, out_min=2000), flight(500, out_min=940, in_min=None, out_dep="2027-05-01T08:00")
        self.assertEqual(sorted([unknown, long, oneway, short, cheap], key=kiwi.order), [cheap, oneway, short, long, unknown])  # cena rozhoduje prvá
        self.assertEqual(kiwi.merge([long], [short, cheap]), [cheap, short, long])

    def test_direct_flights_are_asked_only_on_their_days(self):
        via = [flight(50 + i, out_stops=1, out_dep="2027-05-03T%02d:30" % i) for i in range(15)]
        with mock.patch.object(kiwi, "search", side_effect=[via]) as search:
            self.assertEqual((len(kiwi.fetch_kinds(params(kinds="both"), "VIE", "2027-05-03", "2027-05-21", direct=lambda: False)), search.call_count), (15, 1))
        monday, tuesday = flight(90, "2027-05-03"), flight(95, "2027-05-04")
        days = kiwi.DirectDays(params(kinds="both"))
        with mock.patch.object(kiwi, "quick", return_value=[monday, tuesday]) as quick:
            self.assertEqual([days.maybe("VIE", "2027-05-0%d" % d) for d in (3, 4, 5, 6)], [True, True, False, False])
            self.assertEqual((quick.call_count, quick.call_args.args[0]["kinds"]), (1, "direct"))  # celý týždeň jednou otázkou
            self.assertTrue(days.maybe("BUD", "2027-05-03") and quick.call_count == 2)
        for answer in ({"return_value": [monday] * kiwi.FULL}, {"side_effect": kiwi.KiwiError("kiwi_refused")}):  # keď to isté nie je, radšej sa opýta
            with mock.patch.object(kiwi, "quick", **answer):
                self.assertTrue(kiwi.DirectDays(params()).maybe("VIE", "2027-05-05"))

    def test_refusals_of_questions_sent_together_count_once(self):
        gate, inside, go = kiwi.Gate(), threading.Barrier(5), threading.Event()

        def ask():
            kiwi.how.at_once = 4
            try:
                with gate:
                    inside.wait(5)
                    go.wait(5)
                    raise kiwi.KiwiError("kiwi_refused")
            except kiwi.KiwiError:
                pass
        crowd = [threading.Thread(target=ask) for _ in range(4)]
        for one in crowd:
            one.start()
        inside.wait(5)  # štyri otázky sú vnútri naraz, viac než AT_ONCE
        time.sleep(.05)
        go.set()
        for one in crowd:
            one.join(5)
        self.assertEqual((gate.inside, round(gate.pace, 2)), (0, round(kiwi.PACE * 1.25, 2)))
        self.assertGreater(gate.left(), -3)

    def test_gate_keeps_the_pace(self):
        clock = [1000.0]
        with mock.patch.object(kiwi.time, "time", side_effect=lambda: clock[0]):
            gate = kiwi.Gate()
            for _ in range(kiwi.BURST):
                with gate:
                    pass
            self.assertLess(gate.left(), 1)
            clock[0] += 10
            self.assertEqual(round(gate.left() * kiwi.PACE), 10)  # zásoba sa dopĺňa stálym tempom
            with self.assertRaises(kiwi.KiwiError), gate:
                raise kiwi.KiwiError("kiwi_refused")
            self.assertLess(gate.left(), 0)          # po odmietnutí chvíľu počká a spomalí
            self.assertGreater(gate.pace, kiwi.PACE)
            with mock.patch.object(kiwi.how, "stopped", lambda: True, create=True), self.assertRaises(kiwi.Stopped), gate:
                pass  # zastavené hľadanie nečaká v rade

    def test_return_to_other_airport_is_not_usual(self):
        self.assertFalse(kiwi.usual(flight(1, out_from="BTS", in_to="KSC")))
        self.assertTrue(kiwi.usual(flight(1, out_to="HND", in_from="NRT")))

    def test_country_tries_one_city_when_all_returns_differ(self):
        jaw, normal = flight(50, out_to="MXP", in_from="FCO"), flight(60, out_to="MXP", in_from="MXP")
        with mock.patch.object(kiwi, "search", side_effect=[[jaw], [normal]]) as search, mock.patch.object(kiwi.time, "sleep"):
            self.assertEqual(kiwi.fetch(params(), "SK", "2027-05-01", "2027-05-05"), [jaw, normal])
        self.assertEqual((search.call_args.args[1], search.call_args.kwargs["dest"]), ("VIE", "MXP"))

    def test_no_connection_is_told_fast(self):
        args = {"flyFrom": "BTS"}
        for problem, code in ((urllib.error.URLError(ssl.SSLCertVerificationError(1, "chýba koreň")), "kiwi_blocked"), (TimeoutError(), "kiwi_silent"),
                              (urllib.error.URLError(TimeoutError()), "kiwi_silent"), (http.client.IncompleteRead(b""), "kiwi_blocked")):
            with mock.patch.object(kiwi, "gate", kiwi.Gate()), mock.patch("urllib.request.urlopen", side_effect=problem) as call, mock.patch.object(kiwi.time, "sleep") as sleep, self.assertLogs(level="WARNING"):
                with self.assertRaises(kiwi.Unreachable) as e:
                    kiwi._patiently(lambda: kiwi._call(args))
                self.assertEqual((str(e.exception), call.call_count, sleep.call_count, kiwi.trouble()), (code, 2, 1, code))  # jeden pokus navyše
                self.assertGreater(kiwi.gate.left(), kiwi.BURST - 3)  # nie je to trest za priveľa otázok
        with mock.patch.object(kiwi, "_request", return_value=[]):
            kiwi._call(args)
        self.assertIsNone(kiwi.trouble())

    def test_windows_checks_certificates(self):
        before = urllib.request._opener
        try:
            net.setup()
            context = next(h for h in urllib.request._opener.handlers if isinstance(h, urllib.request.HTTPSHandler))._context
        finally:
            urllib.request.install_opener(before)
        self.assertIsInstance(context, truststore.SSLContext)
        self.assertEqual((context.verify_mode, context.check_hostname), (ssl.CERT_REQUIRED, True))
        self.assertTrue(any(b"Starfield Root Certificate Authority - G2" in c for c in context._ctx.get_ca_certs(binary_form=True)))  # koreň, ktorý má Kiwi
