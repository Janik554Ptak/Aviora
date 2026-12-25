"""Rozbitý let: tam do jedného mesta a späť z iného."""
import json
import random
import unittest
from datetime import date, timedelta
from unittest import mock

from tests.common import AppTest, db, flight, kiwi, params, places, server
from account import sync
from flights import jaw, skyscanner

DEP, RET = "2027-05-01", "2027-05-21"
VIE, BUD, TOKYO, OSAKA = (places.find(q)[0] for q in ("viedeň", "budapešť", "tokio", "osaka"))


def offer(price, way, hidden=False, **over):
    """way: „VIE-KIX/NRT-BUD“, tam a späť. hidden: Kiwi ho prizná, až keď cena dostane strop."""
    there, back = (part.split("-") for part in way.split("/"))
    return dict(flight(price, DEP, RET, out_from=there[0], out_to=there[1], in_from=back[0], in_to=back[1], out_stops=1, in_stops=1, url="https://kiwi.com/" + way), hidden=hidden, **over)


def market(*offers):
    """Náhrada za kiwi.search, správa sa ako Kiwi: vezme všetky spojenia zadaných miest, aj tie bežné, a pošle 15 najlacnejších."""
    asked = []

    def search(p, origin, dep, ret, ret_to=None, dest=None, price_from=0, price_to=10 ** 9, **more):
        asked.append(dict(more, origin=origin, dest=dest, dep=dep, ret=ret, ret_to=ret_to, top=price_to))
        codes = lambda text: frozenset().union(*(places.codes_of(k) for k in text.split(",")))
        home, goal, out = codes(origin), codes(dest or p["dest"]["kiwi"]), []
        for f in offers:
            back = (date.fromisoformat(ret) + timedelta(f.get("later", 0))).isoformat()
            if f["out_from"] in home and f["in_to"] in home and f["out_to"] in goal and f["in_from"] in goal and price_from <= f["price"] <= price_to \
                    and back <= (ret_to or ret) and (not f["hidden"] or price_to < 10 ** 9) and (not f.get("only") or f["only"] == dep):
                out.append(dict({k: v for k, v in f.items() if k not in ("hidden", "later", "only")}, **{k: (dep if k[:3] == "out" else back) + f[k][10:] for k in ("out_dep", "out_arr", "in_dep", "in_arr")}))
        answer = kiwi.Answer(sorted(out, key=lambda f: f["price"])[:kiwi.FULL])
        answer.full = len(out) >= kiwi.FULL
        return answer
    search.asked = asked
    return search


BASE = params(origin=VIE, nearby=[BUD], dest=OSAKA, back_from=[TOKYO], jaw="save", kinds="both", nights=20, nights_to=20)


def trip(**over):
    return dict(BASE, **over)


def find(offers, whole, ret_to=None, **over):
    search = market(*offers)
    with mock.patch.object(kiwi, "search", side_effect=search):
        found, normal, blank = jaw.find(trip(**over), DEP, RET, ret_to, whole)
    return [(f["price"], f["url"][17:]) for f in found], [f["price"] for f in normal], search.asked


class Mechanism(unittest.TestCase):
    def test_cheaper_than_the_normal_flight(self):
        offers = [offer(1008, "VIE-KIX/KIX-VIE"), offer(884, "VIE-KIX/NRT-BUD"), offer(900, "BUD-HND/KIX-BUD"), offer(995, "VIE-KIX/KIX-BUD"), offer(700, "VIE-NRT/HND-VIE")]
        found, normal, asked = find(offers, 1008)
        self.assertEqual(found, [(884, "VIE-KIX/NRT-BUD"), (900, "BUD-HND/KIX-BUD")])  # 995 je iba o 13 eur menej
        self.assertEqual([(a["origin"], a["dest"], a["top"]) for a in asked], [("VIE,BUD", "ITM,KIX,UKB,HND,NRT", 987), ("VIE,BUD", "ITM,KIX,UKB,HND,NRT", 883)])
        self.assertEqual(normal, [])

    def test_what_counts(self):
        """Do cieľa musí viesť aspoň jedna z ciest, bežná spiatočná cesta to nie je a domov sa letí iba na zvolené letiská."""
        p, right = trip(), lambda way, **over: jaw.fits(trip(**over), offer(1, way))
        self.assertTrue(right("VIE-KIX/NRT-VIE") and right("VIE-NRT/ITM-VIE") and right("VIE-KIX/KIX-BUD") and right("BUD-HND/KIX-VIE"))
        for way in ("VIE-KIX/ITM-VIE", "VIE-NRT/HND-BUD", "VIE-NRT/NRT-VIE", "VIE-KIX/NRT-PRG", "PRG-KIX/KIX-VIE", "VIE-KIX/ICN-VIE"):
            self.assertFalse(right(way), way)
        self.assertFalse(right("VIE-KIX/KIX-BUD", jaw="any"))  # kto sa chce vrátiť z iného mesta, nechce ten istý cieľ
        self.assertTrue(right("VIE-KIX/NRT-BUD", jaw="any"))
        self.assertFalse(right("VIE-KIX/NRT-VIE", back_from=[]))
        self.assertFalse(jaw.fits(trip(kinds="via"), dict(offer(1, "VIE-KIX/NRT-VIE"), out_stops=0, in_stops=0)))
        self.assertFalse(jaw.fits(p, flight(1, in_from=None, in_to=None)))

    def test_small_savings_are_not_offered(self):
        for whole, price, there in ((300, 291, False), (300, 290, True), (2000, 1961, False), (2000, 1960, True)):  # aspoň 10 eur a 2 percentá
            self.assertEqual(bool(find([offer(price, "VIE-KIX/NRT-VIE")], whole)[0]), there, (whole, price))

    def test_hidden_flight(self):
        """Lacnejší let, ktorý Kiwi zamlčí, kým cena nemá strop."""
        offers = [offer(950, "VIE-KIX/NRT-VIE"), offer(820, "VIE-KIX/NRT-BUD", hidden=True)]
        self.assertEqual(find(offers, None)[0], [(820, "VIE-KIX/NRT-BUD"), (950, "VIE-KIX/NRT-VIE")])

    def test_behind_a_full_answer(self):
        """Prvé odpovede sú plné bežných letov do Tokia, rozbitý let je až za nimi."""
        offers = [offer(500 + i, "VIE-NRT/NRT-VIE") for i in range(40)] + [offer(700, "VIE-KIX/NRT-VIE")]
        found, _, asked = find(offers, 1000)
        self.assertEqual((found, len(asked) <= jaw.ASKS), ([(700, "VIE-KIX/NRT-VIE")], True))
        same = [offer(500, "VIE-NRT/NRT-VIE") for _ in range(60)] + [offer(700, "VIE-KIX/NRT-VIE")]  # všetky za rovnakú cenu
        self.assertEqual(find(same, 1000)[0], [(700, "VIE-KIX/NRT-VIE")])

    def test_questions_have_a_limit(self):
        offers = [offer(100 + i, "VIE-NRT/NRT-VIE") for i in range(300)] + [offer(390 - 30 * i, "VIE-KIX/NRT-VIE") for i in range(9)]
        self.assertLessEqual(len(find(offers, 1000)[2]), jaw.ASKS)
        self.assertLessEqual(len(find(offers, None, jaw="any")[2]), jaw.ASKS)

    def test_return_from_elsewhere_even_when_dearer(self):
        offers = [offer(800, "VIE-KIX/KIX-VIE"), offer(790, "VIE-KIX/KIX-BUD"), offer(850, "VIE-KIX/NRT-VIE"), offer(870, "VIE-HND/KIX-VIE")]
        self.assertEqual(find(offers, 800)[0], [])
        self.assertEqual(find(offers, 800, jaw="any")[0], [(850, "VIE-KIX/NRT-VIE"), (870, "VIE-HND/KIX-VIE")])

    def test_cheaper_normal_flight_is_not_lost(self):
        found, normal, _ = find([offer(930, "VIE-KIX/KIX-VIE", hidden=True), offer(600, "VIE-HND/HND-VIE")], 1000)
        self.assertEqual((found, normal), ([], [930]))  # let iba do Tokia človek nechcel

    def test_nothing_flies(self):
        with mock.patch.object(kiwi, "search", side_effect=market()):
            self.assertEqual(jaw.find(trip(), DEP, RET, None, None), ([], [], True))
            self.assertEqual(jaw.find(trip(), DEP, RET, None, 900), ([], [], False))  # pod zadanou cenou nič nie je, to je platná odpoveď

    def test_same_as_looking_at_everything(self):
        """Na náhodných letoch musí nájsť to isté, čo prezretie všetkých kombinácií."""
        dice, some = random.Random(26), 0
        for n in range(400):
            offers = []
            for _ in range(dice.randint(1, 45)):
                way = "%s-%s/%s-%s" % (dice.choice(("VIE", "BUD")), dice.choice(("KIX", "NRT", "HND")), dice.choice(("KIX", "NRT", "HND")), dice.choice(("VIE", "BUD")))
                offers.append(offer(dice.randint(400, 900), way, hidden=dice.random() < .2, later=dice.randint(0, 2)))
            mode, normal = dice.choice(("save", "any")), [f["price"] for f in offers if kiwi.usual(f) and f["out_to"] == "KIX" and not f["hidden"]]
            p, whole = trip(jaw=mode), min(normal, default=None)
            top = whole - max(jaw.LEAST, jaw.SHARE * whole) if mode == "save" and whole else 10 ** 9
            right = [f for f in offers if jaw.fits(p, f)]
            seen = top < 10 ** 9 or any(not f["hidden"] for f in right)  # bez stropu Kiwi zamlčaný let neprizná
            truth = min((f["price"] for f in right if f["price"] <= top and (seen or not f["hidden"])), default=None)
            found, _, asked = find(offers, whole, "2027-05-23", jaw=mode)
            self.assertEqual(found[0][0] if found else None, truth, n)
            some += bool(found)
        self.assertGreater(some, 150)  # aby test naozaj niečo skúšal

    def test_big_countries(self):
        """Dlhý zoznam letísk Kiwi odmietne, krajina preto ide pod svojím kódom."""
        self.assertEqual(places.listed(["US", "Tokyo", "VIE"]), "US,HND,NRT,VIE")
        jobs = server.plan_jobs(date(2027, 5, 1), date(2027, 5, 9), 3, 5, ["JP", "ICN"])
        self.assertEqual({j[3] for j in jobs if j[4] == 1}, {"JP,ICN"})


class Search(AppTest):
    def new(self, days=5, **over):
        first = date.today() + timedelta(40)
        r = self.create(**dict(dict(origin=VIE, nearby=[BUD], dest=OSAKA, back_from=[TOKYO], jaw="save", nights=5, date_from=first.isoformat(), date_to=(first + timedelta(4 + days)).isoformat()), **over))
        self.assertEqual(r.status_code, 201, r.get_json())
        return r.get_json()["id"]

    def work(self, sid, search):
        with mock.patch.object(kiwi, "search", side_effect=search), mock.patch.object(kiwi, "quick", return_value=[]), mock.patch.object(kiwi.time, "sleep"), mock.patch.object(kiwi, "reachable", return_value=False), mock.patch.object(kiwi, "gate"):
            kiwi.Worker().process(sid)
        return self.http.get("/api/searches/%d" % sid).get_json()

    NORMAL, SPLIT, OTHER = offer(1000, "VIE-KIX/KIX-VIE"), offer(880, "VIE-KIX/NRT-BUD"), offer(990, "BUD-KIX/KIX-BUD")

    def test_after_search(self):
        sid, search = self.new(), market(self.NORMAL, self.SPLIT, self.OTHER)
        before = self.http.get("/api/searches/%d" % sid).get_json()
        self.assertEqual((before["jaw_total"], before["jaw_left"], len(before["days"]), before["jaws"]), (5, 5, 5, []))
        self.assertGreater(before["check_left_s"], 0)
        d = self.work(sid, search)
        self.assertEqual((d["status"], d["jaw_left"], d["check_left"], len(d["days"]), len(d["jaws"])), ("done", 0, 0, 5, 5))
        j = d["jaws"][0]
        self.assertEqual((j["flight"]["price"], j["route"], j["cities"], j["origin"], j["sky"]), (880, "VIE|Osaka|Tokio|BUD", ["Viedeň", "Osaka", "Tokio", "Budapešť"], "VIE", None))
        self.assertEqual(j["sky_url"], "https://www.skyscanner.sk/transport/d/vie/%s/osaa/tyoa/%s/bud?adultsv2=1&cabinclass=economy&currency=EUR&sortby=cheapest" % (j["dep"], j["ret"]))
        self.assertTrue(d["flights"] and not any(f["open_jaw"] for f in d["flights"]))  # medzi bežnými letmi nie sú, tie ostávajú bez zmeny
        several = [i for i, a in enumerate(search.asked) if a["dest"]]
        self.assertGreater(min(several), max(i for i, a in enumerate(search.asked) if not a["dest"]))  # rozbité lety idú až po všetkom ostatnom

    def test_without_the_tick_nothing_changes(self):
        for over in ({"jaw": ""}, {"jaw": "save", "oneway": True}, {"jaw": "save", "dest": places.find("kamkoľvek")[0]}):
            sid, search = self.new(**over), market(self.NORMAL, self.SPLIT, self.OTHER)
            p = db.get_search(sid)["params"]
            self.assertEqual((p["jaw"], p["back_from"], db.get_search(sid)["jaw_total"]), ("", [], 0))
            if over["jaw"] == "":
                d = self.work(sid, search)
                self.assertEqual((d["jaws"], [a for a in search.asked if a["dest"]]), ([], []))

    def test_exact_dates_and_several_stays(self):
        first = date.today() + timedelta(40)
        sid = self.new(exact=True, date_from=first.isoformat(), date_to=(first + timedelta(9)).isoformat())
        d = self.work(sid, market(self.NORMAL, self.SPLIT))
        self.assertEqual((d["status"], [(j["dep"], j["ret"], j["flight"]["price"]) for j in d["jaws"]]), ("done", [(first.isoformat(), (first + timedelta(9)).isoformat(), 880)]))
        sid = self.new(nights=5, nights_to=7)
        d = self.work(sid, market(self.NORMAL, dict(self.SPLIT, later=2)))
        self.assertEqual((d["jaws"][0]["dep"], d["jaws"][0]["ret"]), (first.isoformat(), (first + timedelta(7)).isoformat()))
        self.assertEqual(len(d["jaws"]), 3)  # posledné dva dni odletu sa sedem nocí do obdobia nezmestí
        self.assertTrue(all(j["ret"] <= d["params"]["date_to"] for j in d["jaws"]))

    def test_wrong_input(self):
        code = lambda **over: (lambda r: (r.status_code, r.get_json().get("error")))(self.create(**dict(dict(origin=VIE, dest=OSAKA, jaw="save"), **over)))
        self.assertEqual(code(), (400, "jaw_need"))
        self.assertEqual(code(back_from=[places.find("ITM")[0]]), (400, "jaw_need"))  # Itami je v Osake
        self.assertEqual(code(back_from=[VIE]), (400, "same_place"))
        for bad in ({"jaw": "x"}, {"jaw": 1}, {"jaw": ["save"]}, {"back_from": "Tokyo"}, {"back_from": [None]}, {"back_from": [{"type": "country", "kiwi": "KR"}]}, {"back_from": [TOKYO, BUD, VIE]}):
            self.assertEqual(code(**dict({"nearby": [BUD]}, **bad)), (400, "bad_request"), bad)
        self.assertEqual(code(back_from=[TOKYO])[0], 201)
        self.assertEqual(code(nearby=[BUD])[0], 201)
        for dest in ("japonsko", "sicília"):
            self.assertEqual(code(dest=places.find(dest)[0])[0], 201, dest)
        saved = lambda **over: (lambda p: (p["jaw"], [x["kiwi"] for x in p["back_from"]]))(db.get_search(self.new(**over))["params"])
        self.assertEqual(saved(back_from=[TOKYO, places.find("HND")[0]], jaw="any"), ("any", ["Tokyo"]))  # Haneda je už v Tokiu
        self.assertEqual(saved(back_from=[], jaw="any"), ("save", []))  # bez iného mesta v cieli dáva zmysel iba úspora

    def test_kiwi_fails_at_the_end(self):
        """Keď Kiwi zlyhá až pri rozbitých letoch, hľadanie je hotové a zvyšok sa dá dokončiť."""
        sid, good = self.new(days=2), market(self.NORMAL, self.SPLIT)

        def bad(*a, **k):
            if k.get("dest"):
                raise kiwi.KiwiError("kiwi_silent")
            return good(*a, **k)
        d = self.work(sid, bad)
        self.assertEqual((d["status"], d["failed"], d["check_failed"], d["jaws"]), ("done", 2, 2, []))
        self.http.post("/api/searches/%d/continue" % sid)
        d = self.work(sid, good)
        self.assertEqual((d["status"], d["failed"], len(d["jaws"])), ("done", 0, 2))

    def test_day_without_normal_price_waits(self):
        """Kým nie je známa bežná cena, nemá sa s čím porovnať."""
        sid, good = self.new(days=1), market(self.NORMAL, self.SPLIT)

        def bad(p, origin, *a, **k):
            if origin == "BUD":
                raise kiwi.KiwiError("kiwi_silent")
            return good(p, origin, *a, **k)
        d = self.work(sid, bad)
        self.assertEqual((d["jaws"], d["jaw_left"]), ([], 1))
        self.http.post("/api/searches/%d/continue" % sid)
        self.assertEqual(len(self.work(sid, good)["jaws"]), 1)

    def test_nothing_flies_that_day(self):
        sid = self.new(days=1)
        d = self.work(sid, market())
        self.assertEqual((d["status"], d["jaws"], d["jaw_left"], d["days"][0]["status"]), ("done", [], 0, "empty"))

    def test_cheaper_normal_flight_is_added(self):
        sid = self.new(days=1, nearby=[])
        search = market(self.NORMAL, offer(940, "VIE-KIX/KIX-VIE", hidden=True, out_min=333))
        only_later = lambda *a, **k: [] if "price_to" in k and not k.get("dest") else search(*a, **k)  # druhá kontrola ho nenašla
        d = self.work(sid, only_later)
        self.assertEqual((min(f["price"] for f in d["flights"]), d["jaws"]), (940, []))
        self.assertEqual([h["price"] for h in db.get_history(sid, d["days"][0]["dep"], d["days"][0]["ret"], "VIE")], [940])

    def test_refresh(self):
        """Obnova ceny nahradí, overenie na Skyscanneri ostane pri tej istej trase."""
        sid = self.new(days=2)
        d = self.work(sid, market(self.NORMAL, self.SPLIT))
        j = d["jaws"][0]
        db.save_jaw_sky(sid, j["dep"], j["ret"], j["route"], {"price": 800, "at": db.now(), "partial": False, "flight": j["flight"]})
        self.http.post("/api/searches/%d/refresh" % sid)
        d = self.work(sid, market(self.NORMAL, dict(self.SPLIT, price=870)))
        self.assertEqual([(x["flight"]["price"], x["sky"] and x["sky"]["price"]) for x in d["jaws"]], [(870, 800), (870, None)])
        self.http.post("/api/searches/%d/refresh" % sid)
        self.assertEqual(self.work(sid, market(self.NORMAL))["jaws"], [])  # už nič neušetrí

    def test_prices_are_reused(self):
        """Kto políčko zaškrtne až dodatočne, bežné ceny už nečaká."""
        with mock.patch.object(server, "REUSE_HOURS", 48):
            first = self.new(jaw="", back_from=[])
            self.work(first, market(self.NORMAL, self.SPLIT))
            sid, search = self.new(), market(self.NORMAL, self.SPLIT)
            d = self.work(sid, search)
        self.assertEqual((len(d["jaws"]), [a for a in search.asked if not a["dest"]]), (5, []))

    def test_verify_on_skyscanner(self):
        sid = self.new(days=1)
        d = self.work(sid, market(self.NORMAL, self.SPLIT, self.OTHER))
        j, asked = d["jaws"][0], []
        watcher = mock.Mock(states=lambda group, number: {}, add=lambda key, dep, ret, url, save: asked.append((key, url, save)))
        with mock.patch.object(server, "verifier", watcher):
            self.assertEqual(self.http.post("/api/jaws/%d/verify" % j["id"]).status_code, 200)
            self.assertEqual([key for key, _, _ in asked], [("jaw", sid, j["dep"], j["ret"], j["route"]), ("search", sid, j["dep"], j["ret"], "BUD")])  # aj najlacnejší bežný let, aby sa porovnávalo rovnaké s rovnakým
            self.assertIn("/transport/d/vie/", asked[0][1])
            with self.assertRaises(skyscanner.VerifyError):
                asked[0][2]([dict(j["flight"], price=1, in_to="PRG")], False)  # iná trasa
            asked[0][2]([dict(j["flight"], price=850, out_dep=j["dep"] + "T05:00"), dict(j["flight"], price=860)], True)
            asked[1][2]([dict(self.OTHER, price=900)], False)
            j = self.http.get("/api/searches/%d" % sid).get_json()["jaws"][0]
            self.assertEqual((j["sky"]["price"], j["sky"]["partial"], j["sky"]["flight"]["out_dep"][11:]), (850, True, "05:00"))
            asked.clear()
            self.http.post("/api/jaws/%d/verify" % j["id"])
            self.assertEqual([key[0] for key, _, _ in asked], ["jaw"])  # bežný let je už overený
        self.assertEqual(self.http.post("/api/jaws/%d/verify" % j["id"]).status_code, 404)
        self.assertEqual(self.http.post("/api/jaws/999999/verify").status_code, 404)

    def test_skyscanner_address(self):
        """Mestá, viac cestujúcich, batožina a prestupy v adrese s viacerými mestami."""
        london, crete = places.find("londýn")[0], places.find("kréta")[0]
        p = trip(origin=london, nearby=[BUD], dest=crete, back_from=[places.find("istanbul")[0]], children=1, child_ages=[4], infants=1, bags=["cabin"], kinds="via", adults=2)
        url = skyscanner.build_jaw_url(p, DEP, RET, offer(1, "STN-HER/SAW-BUD"))
        self.assertEqual(url, "https://www.skyscanner.sk/transport/d/lond/2027-05-01/her/saw/2027-05-21/bud?adultsv2=2&cabinclass=economy&currency=EUR&sortby=cheapest&childrenv2=4%7C1&stops=!direct&fare-attributes=cabin-bag")

    def test_travel_to_the_airport(self):
        home = {"label": "Košice", "lat": 48.72, "lon": 21.26}
        sid = self.new(days=1, home=home)
        j = self.work(sid, market(self.NORMAL, self.SPLIT))["jaws"][0]
        self.assertTrue(j["ride"][0] > 0 and j["ride"][1] == 0)

    def test_favourite(self):
        """Obľúbený rozbitý let: cena sa sleduje iba medzi tými istými mestami."""
        sid = self.new(days=1)
        d = self.work(sid, market(self.NORMAL, self.SPLIT))
        j = d["jaws"][0]
        made = self.http.post("/api/favorites", json={"jaw": j["id"]})
        self.assertEqual(made.status_code, 201)
        number = made.get_json()["id"]
        self.assertEqual(self.http.post("/api/favorites", json={"jaw": j["id"]}).get_json()["id"], number)  # druhý raz sa neuloží
        for bad in ({"jaw": "1"}, {"jaw": None}, {"jaw": -1}, {}):
            self.assertEqual(self.http.post("/api/favorites", json=bad).status_code, 400)
        view = lambda: next(f for f in self.http.get("/api/favorites").get_json() if f["id"] == number)
        self.assertEqual((view()["open_jaw"], view()["current"]["value"], view()["flight"]["in_from"]), (True, 880, "NRT"))
        self.assertIn("/transport/d/vie/", self.http.get("/api/favorites/%d/skyscanner" % number).headers["Location"])

        def check(*offers):
            search = market(*offers)
            db.set_favorite(number, status="queued")
            with mock.patch.object(kiwi, "search", side_effect=search), mock.patch.object(kiwi.time, "sleep"):
                kiwi.Worker().check_favorites()
            self.assertEqual(view()["status"], "idle", view()["error"])
            return view()["prices"][-1], search.asked
        now, asked = check(self.NORMAL, dict(self.SPLIT, price=861), offer(500, "VIE-HND/HND-BUD"), offer(600, "VIE-KIX/NRT-VIE"))
        self.assertEqual((now["price"], now["lowest"], asked[0]["origin"], set(asked[0]["dest"].split(","))), (861, 861, "BUD,VIE", {"HND", "ITM", "KIX", "NRT", "UKB"}))
        now, _ = check(dict(self.SPLIT, price=861, out_dep=DEP + "T06:00"))  # ten istý deň, iný let
        self.assertEqual((now["price"], now["lowest"]), (None, 861))
        saved, asked = db.get_favorite(number), []
        with mock.patch.object(server, "verifier", mock.Mock(states=lambda *a: {}, add=lambda key, dep, ret, url, save: asked.append((url, save)))):
            self.assertEqual(self.http.post("/api/favorites/%d/verify" % number).status_code, 200)
        self.assertIn("/transport/d/vie/", asked[0][0])
        asked[0][1]([dict(saved["flight"], price=790)], False)
        self.assertEqual((view()["sky"]["price"], view()["sky"]["lowest"]), (790, 790))

    def test_favourite_from_the_table(self):
        """Rozbitý let z bežnej odpovede Kiwi: najnižšia cena je z rovnakých miest, nie z bežných letov."""
        sid = self.new(days=1, jaw="", back_from=[])
        d = self.work(sid, market(self.NORMAL, offer(1100, "VIE-KIX/NRT-VIE"), offer(1050, "VIE-KIX/HND-VIE", out_min=200)))
        first = d["flights"][0]
        db.save_flights(sid, first["dep"], first["ret"], "VIE", "kiwi", [dict(offer(p, w), out_dep=first["dep"] + "T1%d:00" % i) for i, (p, w) in enumerate(((1000, "VIE-KIX/KIX-VIE"), (1100, "VIE-KIX/NRT-VIE"), (1050, "VIE-KIX/HND-VIE")))])
        dear = next(f for f in db.get_flights(sid) if f["price"] == 1100)
        number = self.http.post("/api/favorites", json={"flight": dear["id"]}).get_json()["id"]
        self.assertEqual([(p["price"], p["lowest"]) for p in db.get_favorite(number)["prices"]], [(1100, 1050)])
        self.assertIn("/transport/d/vie/%s/osaa/tyoa/" % first["dep"], self.http.get("/api/flights/%d/skyscanner" % dear["id"]).headers["Location"])

    def test_favourite_from_skyscanner(self):
        sid = self.new(days=1)
        j = self.work(sid, market(self.NORMAL, self.SPLIT))["jaws"][0]
        db.save_jaw_sky(sid, j["dep"], j["ret"], j["route"], {"price": 820, "at": db.now(), "partial": False, "flight": dict(j["flight"], price=820, out_dep=j["dep"] + "T05:00", url="javascript:1")})
        self.assertIsNone(self.http.get("/api/searches/%d" % sid).get_json()["jaws"][0]["sky"]["flight"]["url"])
        number = self.http.post("/api/favorites", json={"jaw": j["id"]}).get_json()["id"]
        f = db.get_favorite(number)
        self.assertEqual((f["flight"]["out_dep"][11:], [(p["source"], p["price"], p["lowest"]) for p in f["prices"]]), ("05:00", [("kiwi", None, 880), ("skyscanner", 820, 820)]))

    def test_account(self):
        """Rozbité lety idú do účtu s hľadaním a pokazené sa neprijmú."""
        sid = self.new(days=2)
        self.work(sid, market(self.NORMAL, self.SPLIT))
        j = db.get_jaws(sid)[0]
        before = next(m["mark"] for m in db.cloud_marks("search") if m["id"] == sid)
        db.save_jaw_sky(sid, j["dep"], j["ret"], j["route"], {"price": 800, "at": db.now(), "partial": False, "flight": dict(j["flight"], out_from=None, out_min=None)})
        self.assertNotEqual(before, next(m["mark"] for m in db.cloud_marks("search") if m["id"] == sid))  # overenie sa má tiež odoslať
        data = json.loads(json.dumps(db.cloud_export("search", sid)))
        copy = db.cloud_import("search", data)
        plain = lambda number: [{k: v for k, v in x.items() if k not in ("id", "search_id")} for x in db.get_jaws(number)]
        self.assertEqual(plain(copy), plain(sid))
        self.assertEqual(len(self.http.get("/api/searches/%d" % copy).get_json()["jaws"]), 2)
        row = data["jaws"][0]
        for bad in ({"flight": 1}, {"flight": {}}, {"flight": dict(row["flight"], out_from="viedeň")}, {"flight": dict(row["flight"], price="1")}, {"flight": dict(row["flight"], out_dep="zajtra")}, {"flight": dict(row["flight"], airlines=["x"])},
                    {"sky": []}, {"sky": {"price": 1}}, {"sky": {"price": 1, "at": "x", "flight": "y"}}, {"route": None}):
            with self.assertRaises(ValueError, msg=bad):
                db.cloud_import("search", dict(data, jaws=[dict(row, **bad)]))
        without = {k: v for k, v in data.items() if k != "jaws"}  # hľadanie zo staršej verzie
        self.assertEqual(db.get_jaws(db.cloud_import("search", without)), [])
        big = sync.slim(dict(data, jaws=data["jaws"] * 4), 2)
        self.assertEqual(len(big["jaws"]), 4)  # z každého dňa dva

    def test_old_search_without_the_new_values(self):
        sid = self.new(jaw="", back_from=[], days=1)
        with db.connect(write=True) as con:
            con.execute("UPDATE searches SET params = json_remove(params, '$.jaw', '$.back_from') WHERE id = ?", (sid,))
        d = self.work(sid, market(self.NORMAL))
        self.assertEqual((d["params"]["jaw"], d["params"]["back_from"], d["jaws"]), ("", [], []))


if __name__ == "__main__":
    unittest.main()
