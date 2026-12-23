"""Cesta z domu na letisko a späť: autobusy FlixBus, autobusy a vlaky RegioJet a na porovnanie auto.

Hľadá sa, iba keď si to človek pri hľadaní zapne. Von ide len mesto, ktoré si vybral, letisko a deň. Všetky služby sú verejné a bez kľúča.
Presne sa zisťujú spoje pre najlacnejšie lety, pri ostatných sa cena cesty odhadne podľa nich.
"""
import json
import logging
import math
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from statistics import median

from database import db
from places import places

FRESH = timedelta(hours=48)     # tak dlho platia nájdené spoje
PARTLY = timedelta(minutes=30)  # keď niektorá služba neodpovedala, skúsi sa skôr
STOPS_FRESH = timedelta(days=30)
RETRY = 60          # po výpadku internetu sa skúsi znova po toľkých sekundách
ASKED = 15          # keď sa stránka toľko sekúnd neopýta, ďalšie spoje sa nehľadajú
NEAR_HOME = 15      # zastávka najviac toľko km od mesta
NOT_TOWNS = {"PPLX", "PPLH", "PPLQ", "PPLW"}  # časti miest a zaniknuté obce
SAME_TOWN = 5       # mestá s rôznymi názvami, ktoré sú k sebe bližšie, sú jedno mesto (Viedeň a Vienna)
NEAR_AIRPORT = 6    # zastávka priamo na letisku
CITY = 90           # mesto, ku ktorému letisko patrí (Beauvais a Paríž)
NO_RIDE = 20        # letisko tak blízko, že sa cesta neráta
BEFORE, AFTER = (2, 3), (1, 2)  # hodiny pred odletom a po prílete, keď je zastávka na letisku alebo v meste
LONGEST = 14        # najviac toľko hodín čakania
HOUR_PRICE, CITY_PRICE = 1.5, 6  # o koľko eur musí byť spoj lacnejší, aby sa oplatilo ísť o hodinu dlhšie alebo vystúpiť v meste
FUEL = .12          # eur na kilometer
FAR = 1500          # ďalej než toľko km vzdušnou čiarou autom na letisko nikto nejde
AIR_LINE = 1.25     # cesta býva o toľko dlhšia než vzdušnou čiarou
TOP = 12            # pre toľko najlacnejších letov sa spoje zistia presne
AT_ONCE = 2         # toľko dní sa hľadá naraz


def _ask(url, body=None, **headers):
    headers = dict({"User-Agent": "Mozilla/5.0", "Accept": "application/json"}, **headers)
    if body is not None:
        body, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers), timeout=15) as answer:
        return json.loads(answer.read(8000000))


def _query(**values):
    return urllib.parse.urlencode(values)


def _remember(key, load):
    """Zastávky sa menia zriedka, preto ostanú v databáze."""
    known = db.get_ride(key, STOPS_FRESH)
    if known is None:
        known = load()
        db.save_ride(key, known)
    return known


def _near(stops, point, km):
    return [s for s in stops if places.distance(point, s["at"]) <= km]


# ---------- FlixBus ----------
FLIX = "https://global.api.flixbus.com/search/"


def _flix_towns(text):
    found = _ask(FLIX + "autocomplete/cities?" + _query(q=text, lang="en", country="en", flixbus_cities_only="false"))
    return [{"id": c["id"], "name": c["name"], "country": (c.get("country") or "").upper(), "at": [c["location"]["lat"], c["location"]["lon"]]} for c in found if c.get("is_flixbus_city")]


def flixbus(home, air, day, there):
    ours = _near(_remember("flixbus|" + home["label"], lambda: _flix_towns(home["label"])), home["at"], NEAR_HOME)[:1]
    theirs = _remember("flixbus|" + air["name"], lambda: _flix_towns(air["name"] + " airport") + _flix_towns(air["city"]))
    at_airport = [s for s in _near(theirs, air["at"], NEAR_AIRPORT * 1.5) if "airport" in s["name"].lower()][:1]
    out = []
    for stop in at_airport + [s for s in _near(theirs, air["at"], CITY) if "airport" not in s["name"].lower()][:1]:
        for mine in ours:
            a, b = (mine, stop) if there else (stop, mine)
            found = _ask(FLIX + "service/v4/search?" + _query(from_city_id=a["id"], to_city_id=b["id"], departure_date=day.strftime("%d.%m.%Y"), products='{"adult":1}', currency="EUR",
                                                              locale="en", search_by="cities", include_after_midnight_rides=0))
            names = {k: v["name"] for k, v in found.get("stations", {}).items()}
            for r in (r for trip in found.get("trips", []) for r in (trip.get("results") or {}).values()):
                if r.get("status") != "available":
                    continue
                start, end = names.get(r["departure"]["station_id"], a["name"]), names.get(r["arrival"]["station_id"], b["name"])
                out.append({"by": "FlixBus", "price": r["price"].get("total_with_platform_fee") or r["price"]["total"], "dep": r["departure"]["date"][:16], "arr": r["arrival"]["date"][:16], "from": start, "to": end,
                            "air": stop in at_airport or "airport" in (end if there else start).lower(), "changes": max(0, len(r.get("legs") or [0]) - 1),
                            "url": "https://shop.flixbus.com/search?" + _query(departureCity=a["id"], arrivalCity=b["id"], rideDate=day.strftime("%d.%m.%Y"), adult=1)})
        if out:
            break  # do mesta sa ide, iba keď na letisko nič nejde
    return out


# ---------- RegioJet ----------
REGIO = "https://brn-ybus-pubapi.sa.cz/restapi/"
REGIO_HEAD = {"X-Currency": "EUR", "X-Lang": "en"}


def _regio_stations():
    return [{"id": s["id"], "city": c["id"], "town": c["name"], "country": land["code"], "name": s["fullname"], "at": [s["latitude"], s["longitude"]]}
            for land in _ask(REGIO + "consts/locations", **REGIO_HEAD) for c in land["cities"] for s in c["stations"] if s.get("latitude") and s.get("longitude")]


def _nearest(stations, point, km):
    return min(_near(stations, point, km), key=lambda s: places.distance(point, s["at"]), default=None)


def regiojet(home, air, day, there):
    stations = _remember("regiojet", _regio_stations)
    mine, stop = _nearest(stations, home["at"], NEAR_HOME), _nearest(stations, air["at"], NEAR_AIRPORT) or _nearest(stations, air["at"], CITY)
    if not mine or not stop or mine["city"] == stop["city"]:
        return []
    a, b = (mine, stop) if there else (stop, mine)
    found = _ask(REGIO + "routes/search/simple?" + _query(tariffs="REGULAR", fromLocationType="CITY", fromLocationId=a["city"], toLocationType="CITY", toLocationId=b["city"], departureDate=day), **REGIO_HEAD)
    by_id, out = {s["id"]: s for s in stations}, []
    for r in found.get("routes") or []:
        start, end = by_id.get(r["departureStationId"], a), by_id.get(r["arrivalStationId"], b)
        if r.get("bookable", True) and r.get("priceFrom") and r["departureTime"][:10] == day.isoformat():
            out.append({"by": "RegioJet", "price": r["priceFrom"], "dep": r["departureTime"][:16], "arr": r["arrivalTime"][:16], "from": start["name"], "to": end["name"],
                        "air": places.distance(air["at"], (end if there else start)["at"]) <= NEAR_AIRPORT, "changes": r.get("transfersCount") or 0,
                        "url": "https://regiojet.com/?" + _query(departureDate=day, tariffs="REGULAR", fromLocationId=a["city"], fromLocationType="CITY", toLocationId=b["city"], toLocationType="CITY")})
    return out


SERVICES = (flixbus, regiojet)


def road(home, air):
    """Kilometre autom."""
    (lat, lon), (lat2, lon2) = home["at"], air["at"]
    return round(_ask("https://router.project-osrm.org/route/v1/driving/%.3f,%.3f;%.3f,%.3f?overview=false" % (lon, lat, lon2, lat2))["routes"][0]["distance"] / 1000)


# ---------- mestá do našepkávača ----------
def _all_towns(text, lang):
    """Mestá a obce z celého sveta z Open-Meteo (údaje GeoNames), väčšie prvé. Pozná aj tie, kam nič nejazdí."""
    if len(text) < 3:  # na dve písmená vracia iba miesta, ktoré sa tak naozaj volajú
        return []
    found = _ask("https://geocoding-api.open-meteo.com/v1/search?" + _query(name=text, count=20, language=lang, format="json")).get("results") or []
    towns = [r for r in found if str(r.get("feature_code")).startswith("PPL") and r["feature_code"] not in NOT_TOWNS and r.get("country_code")]
    return [{"name": r["name"], "country": r["country_code"].upper(), "region": r.get("admin1") or "", "at": [r["latitude"], r["longitude"]]} for r in sorted(towns, key=lambda r: -(r.get("population") or 0))]


def towns(text, lang="en"):
    """Najprv mestá, z ktorých niektorá služba jazdí, potom ostatné. To isté mesto z dvoch služieb je v zozname raz."""
    text = " ".join(text.split())[:60]
    if len(text) < 2:
        return []

    def regio():
        q = places.plain(text)
        return [dict(s, name=s["town"]) for s in _remember("regiojet", _regio_stations) if places.plain(s["town"]).startswith(q)]
    with ThreadPoolExecutor(3) as pool:
        asked = [pool.submit(lambda: [t for t in _flix_towns(text) if "airport" not in t["name"].lower()]), pool.submit(regio), pool.submit(_all_towns, text, lang)]
    out, silent = [], 0
    for found in asked:
        try:
            for t in found.result():
                everywhere = found is asked[2]
                same = [o for o in out if places.distance(t["at"], o["at"]) <= (NEAR_HOME if not everywhere or places.plain(t["name"]) == places.plain(o["name"]) else SAME_TOWN)]
                if not same:
                    out.append(dict(t, fits=not out or everywhere or places.plain(t["name"]).startswith(places.plain(text))))  # prvé z FlixBusu sedí vždy, pozná mestá aj pod inými názvami (Wien)
                elif everywhere:
                    same[0]["fits"] = True  # to isté mesto pod iným názvom: Praha a Prague
        except (OSError, ValueError, KeyError, TypeError) as e:
            silent += 1
            logging.warning("Mestá sa nenašli: %s", e)
    if silent == len(asked):
        raise OSError("žiadna služba neodpovedala")
    out = sorted(out, key=lambda t: not t["fits"])[:8]  # čo iba znie podobne, je posledné
    names = [(t["name"], t.get("country")) for t in out]
    return [{"label": t["name"], "country": t.get("country", ""), "region": t.get("region", "") if names.count((t["name"], t.get("country"))) > 1 else "", "lat": round(t["at"][0], 2), "lon": round(t["at"][1], 2)} for t in out]


# ---------- výber spoja ----------
def _hours(a, b):
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 3600


def score(offer, at, there):
    """Koľko spoj „stojí“ aj s časom, alebo None, ak sa naň nedá stihnúť let. at je odlet, pri ceste domov prílet."""
    wait, spare = (_hours(offer["arr"], at), BEFORE) if there else (_hours(at, offer["dep"]), AFTER)
    if not spare[not offer["air"]] <= wait <= LONGEST:
        return None
    return offer["price"] + HOUR_PRICE * (_hours(offer["dep"], at) if there else _hours(at, offer["arr"])) + CITY_PRICE * (not offer["air"])


def fitting(offers, at, there):
    """Spoje, ktorými sa dá stihnúť let, od najvýhodnejšieho."""
    scored = [(score(o, at, there), i) for i, o in enumerate(offers)]
    return [offers[i] for s, i in sorted(x for x in scored if x[0] is not None)]


def days_of(at, there):
    """Dni, v ktorých môže spoj vyraziť."""
    t = datetime.fromisoformat(at)
    return sorted({(t + timedelta(hours=h)).date().isoformat() for h in ((-12, -2) if there else (1, 10))})


class Rides(threading.Thread):
    """Vlákno, ktoré hľadá spoje pre to, na čo sa človek práve pozerá."""

    def __init__(self):
        super().__init__(daemon=True, name="rides")
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.known, self.homes, self.failed = {}, set(), {}  # známe spoje: „mesto|letisko|smer|deň“ -> (kedy, spoje); smer „car“ má kilometre
        self.wanted = {}  # kto sa pýta (otvorený let alebo celé hľadanie) -> (kedy, čo chce)

    def run(self):
        with ThreadPoolExecutor(AT_ONCE) as pool:
            while True:
                self.wake.wait(5)
                self.wake.clear()
                while True:
                    items = self.next_items()
                    if not items:
                        break
                    list(pool.map(lambda item: self.load_safely(*item), items))

    def next_items(self):
        with self.lock:
            asked = [i for who in ("flight", "search") for at, items in [self.wanted.get(who, (0, []))] if time.time() - at < ASKED for i in items]
        return [i for n, i in enumerate(asked) if i not in asked[:n] and self.missing(i)][:AT_ONCE]

    def load_safely(self, *item):
        try:
            self.load(*item)
        except Exception as e:  # výpadok internetu nesmie zastaviť vlákno
            logging.warning("Spoje sa nenašli: %r", e)
            self.failed[self.key(*item)] = time.time()

    @staticmethod
    def key(home, code, way, day):
        return "%s|%s|%s|%s" % (Rides.spot(home), code, way, day)

    @staticmethod
    def spot(home):
        return "%.2f,%.2f" % (home["lat"], home["lon"])

    def missing(self, item):
        return self.get(*item) is None and time.time() - self.failed.get(self.key(*item), 0) > RETRY

    def get(self, home, code, way, day=""):
        """Známe spoje jedného dňa, alebo None."""
        spot = self.spot(home)
        if spot not in self.homes:  # spoje z minula sa načítajú naraz
            self.known.update(db.get_rides(spot + "|", FRESH))
            self.homes.add(spot)
        at, found = self.known.get(self.key(home, code, way, day), ("", None))
        return found if at >= (datetime.now() - FRESH).isoformat() else None

    def load(self, home, code, way, day):
        point, air = {"label": home["label"], "at": [home["lat"], home["lon"]]}, places.airport(code)
        if way == "car":
            found, whole = road(point, air), True
        else:
            found, whole = self.offers(point, air, date.fromisoformat(day), way == "there")
            month = date.today() + timedelta(35)
            if not found and whole and date.fromisoformat(day) > month:  # ešte sa nepredáva: rovnaký deň v týždni o mesiac
                other = month - timedelta((month.weekday() - date.fromisoformat(day).weekday()) % 7)
                shift, (found, whole) = date.fromisoformat(day) - other, self.offers(point, air, other, way == "there")
                move = lambda t: (datetime.fromisoformat(t) + shift).isoformat()[:16]
                found = [dict(o, dep=move(o["dep"]), arr=move(o["arr"]), of=other.isoformat()) for o in found]
        at = (datetime.now() - (timedelta() if whole else FRESH - PARTLY)).isoformat()
        self.known[self.key(home, code, way, day)] = (at, found)
        db.save_ride(self.key(home, code, way, day), found, at)

    @staticmethod
    def offers(home, air, day, there):
        """Spoje zo všetkých služieb a či odpovedali všetky."""
        with ThreadPoolExecutor(len(SERVICES)) as pool:
            asked = [pool.submit(service, home, air, day, there) for service in SERVICES]
        out, errors = [], []
        for found in asked:
            try:
                out += found.result()
            except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
                errors.append(e)
                logging.warning("Služba so spojmi neodpovedala: %r", e)
        if len(errors) == len(SERVICES):
            raise errors[0]
        return out, not errors

    # ---------- cena cesty pre lety ----------
    def car(self, home, code):
        """Kilometre autom, alebo None, keď sa tam autom ísť nedá. Cestu cez more mapa skráti na najbližší breh, preto vyjde kratšia než vzdušnou čiarou."""
        km, air = self.get(home, code, "car"), places.distance([home["lat"], home["lon"]], places.airport(code)["at"])
        if air > FAR or km is not None and km < .9 * air:
            return None
        return km if km is not None else round(air * AIR_LINE)

    @staticmethod
    def legs(flight, oneway, fallback):
        """Obe cesty letu: (letisko, smer, čas odletu alebo príletu). Ručne zapísaná cena letisko a časy nemá, neznáme letisko nemá polohu."""
        real = lambda *codes: next((c for c in codes if c and places.airport(c)), fallback)
        out = [(real(flight.get("out_from")), "there", (flight.get("out_dep") or "")[:16])]
        return out if oneway else out + [(real(flight.get("in_to"), flight.get("out_from")), "back", (flight.get("in_arr") or "")[:16])]

    def leg(self, home, code, way, at):
        """[najvýhodnejší spoj] alebo [], keď žiadny nie je. None: ešte sa nevie."""
        if not at:
            return None
        days = [self.get(home, code, way, d) for d in days_of(at, way == "there")]
        return None if None in days else fitting([o for d in days for o in d], at, way == "there")[:1]

    def view(self, flights, home, oneway, people, origin_of, group, look=True):
        """Cena cesty ku každému letu: {id: [suma pre všetkých, 1 ak je presná]}, koľko dní sa ešte hľadá a či sa nejaký spoj našiel.

        origin_of(let) je hlavné letisko miesta odletu, group(let) povie, z ktorých letov stránka ukáže iba najlacnejší. look=False iba počíta."""
        here, legs, cars, found = [home["lat"], home["lon"]], {}, {}, {}
        mine = {f["id"]: self.legs(f, oneway, origin_of(f)) for f in flights}
        for leg in {leg for pair in mine.values() for leg in pair}:
            code = leg[0]
            if code not in cars:
                cars[code] = None if places.distance(here, places.airport(code)["at"]) <= NO_RIDE else (self.car(home, code) or 0) * FUEL
            legs[leg] = [{"price": 0}] if cars[code] is None else self.leg(home, *leg)
            if legs[leg]:
                found.setdefault(leg[:2], []).append(legs[leg][0]["price"])
        usual, prices = {k: median(v) for k, v in found.items()}, {}
        for number, pair in mine.items():
            if any(legs[leg] == [] for leg in pair):  # spoj nejde: autom, a to oboma smermi
                prices[number] = [round(sum(cars[leg[0]] or 0 for leg in pair), 2), 0]
            else:
                exact = all(legs[leg] and not legs[leg][0].get("of") for leg in pair)
                prices[number] = [round(people * sum(legs[leg][0]["price"] if legs[leg] else usual.get(leg[:2], cars[leg[0]]) for leg in pair), 2), int(exact)]
        left = 0
        if look:
            ranked = {}
            for f in sorted(flights, key=lambda f: f["price"] + prices[f["id"]][0]):
                ranked.setdefault(origin_of(f), {}).setdefault(group(f), f)
            each = -(-TOP // max(1, len(ranked)))
            lists = [list(r.values())[:each] for r in ranked.values()]
            top = [r[i] for i in range(each) for r in lists if i < len(r)]  # striedavo z každého miesta odletu
            left = self.want("search", home, [leg for f in top for leg in mine[f["id"]] if cars[leg[0]] is not None])
        return {"left": left, "prices": prices, "found": any(o.get("dep") for leg in legs.values() for o in leg or [])}

    def want(self, who, home, legs):
        """Čo treba dohľadať, v tomto poradí. Vráti, koľko toho ešte chýba."""
        today = date.today().isoformat()
        items = [(home, code, "car", "") for code in dict.fromkeys(leg[0] for leg in legs)]
        items += [(home, code, way, d) for code, way, at in legs if at for d in days_of(at, way == "there") if d >= today]
        items = [i for n, i in enumerate(items) if i not in items[:n] and self.missing(i)]
        with self.lock:
            self.wanted[who] = (time.time(), items)
        self.wake.set()
        return len(items)

    def details(self, flight, home, oneway, people, fallback):
        """Spoje pre jeden let: najlepší z každej služby, tam aj späť."""
        far = [leg for leg in self.legs(flight, oneway, fallback) if places.distance([home["lat"], home["lon"]], places.airport(leg[0])["at"]) > NO_RIDE]
        left, out = self.want("flight", home, far), {}
        for code, way, at in far:
            offers, best = [o for d in days_of(at, way == "there") for o in self.get(home, code, way, d) or []] if at else [], {}
            for o in fitting(offers, at, way == "there"):
                best.setdefault(o["by"], dict(o, price=round(o["price"] * people, 2)))
            km = self.car(home, code)
            out[way] = {"offers": list(best.values()), "km": km, "fuel": km and round(km * FUEL)}
        return dict(out, left=left)
