"""Orientačné ceny z verejného vyhľadávača Kiwi.com (https://mcp.kiwi.com)."""
import http.client
import json
import logging
import math
import msvcrt
import os
import queue
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import date, datetime, timedelta
from itertools import groupby

from database import db
from places import places

URL = "https://mcp.kiwi.com"
PAUSE = 0.4
AT_ONCE = 3            # toľko požiadaviek ide naraz
BURST = 22             # toľko požiadaviek Kiwi zvládne rýchlo za sebou
PACE = 2.0             # potom pustí ďalšiu asi každé dve sekundy (vlastné meranie)
RESERVE = 4            # toľko z rýchlej zásoby hľadanie nechá kalendáru, aby mal farby hneď
FAST = 0.8             # sekundy na požiadavku, kým zásoba trvá
WEEK = 7               # toľko dní odletu naraz berie prvý odhad
FULL = 15              # viac letov Kiwi v jednej odpovedi nepošle
PAGES = 3              # toľko odpovedí po sebe sa načíta pri presnom dátume
CHECK = 1.3            # toľko otázok má priemerne druhá kontrola jedného dňa
LOWER = 5              # toľkokrát po sebe sa najviac pýta, či je v ten deň niečo ešte lacnejšie
BAGS = {"cabin": "hand_bags", "checked": "hold_bags"}
PATH = {"from": "from", "to": "to", "from_city": "fromCity", "to_city": "toCity", "from_name": "fromName", "to_name": "toName", "airline": "carrierName", "number": "flightNumber"}  # čo sa o jednom lete cesty uloží -> názov na Kiwi
EMPTY_WAITS = (3, 7)   # Kiwi občas na pár sekúnd vracia prázdne odpovede, preto sa „bez letu“ ešte dvakrát overí
EMPTY_LATER = 8        # hľadanie prázdny termín overí až na konci, najskôr po toľkých sekundách
RETRY_WAITS = (4, 12)  # sekundy pred ďalším pokusom po chybe
AWAY_WAITS = (2,)      # keď sa s Kiwi nedá ani spojiť, dlhé čakanie nepomôže
AWAY_MOST = 180        # toľko sekúnd hľadanie počká, kým sa po výpadku internetu vráti spojenie
AWAY_PAUSE = 3         # ako často to vtedy skúša
TIMEOUT = 25           # bežná odpoveď príde do dvoch sekúnd
LEAVE = 2              # toľko sekúnd majú začaté požiadavky na dokončenie, keď hľadanie niekto zastaví alebo predbehne
FAVORITE_HOURS = 1     # ako často sa pri zapnutej appke samy skontrolujú obľúbené lety, na jeden stačia dve otázky
ROUTE_HOURS = 3        # strážená trasa potrebuje otázok okolo dvadsať
LOOK_EVERY = 300       # po koľkých sekundách sa pozrie, či je niečo na rade
ROUTE_PARTS = 8        # na toľko častí sa najviac rozdelí obdobie stráženej trasy
ROUTE_DATES = 5        # toľko jej najlacnejších termínov sa overí presne
SPEED = {"economy": 2.4, "premiumeconomy": 3, "business": 3, "first": 3}  # sekundy na termín po minutí zásoby, spresní sa meraním
CABINS = {"economy": "M", "premiumeconomy": "W", "business": "C", "first": "F"}


class KiwiError(Exception):
    pass


class Unreachable(KiwiError):
    """S Kiwi sa nedá spojiť alebo mlčí. Nie je to odmietnutie pre priveľa otázok."""


class Stopped(Exception):
    """Hľadanie niekto zastavil, kým čakalo v rade."""


class Gate:
    """Spoločná vstupenka pre hľadanie aj kalendár, aby spolu neposlali na Kiwi viac, než pustí.

    stock je zásoba požiadaviek, ktoré môžu ísť hneď, a dopĺňa sa jednou za pace sekúnd. Po odmietnutí sa tempo spomalí."""
    def __init__(self):
        self.free, self.inside = threading.Condition(), 0
        self.stock, self.pace, self.at, self.refused = BURST, PACE, time.time(), 0

    def left(self):
        now = time.time()
        self.stock, self.at = min(BURST, self.stock + (now - self.at) / self.pace), now
        return self.stock

    def spare(self):
        """Zásoba pre toho, kto sa podľa nej iba rozhoduje."""
        with self.free:
            return self.left()

    def __enter__(self):
        with self.free:
            while True:
                if getattr(how, "stopped", bool)():
                    raise Stopped
                if not getattr(how, "waits", bool)() and self.inside < getattr(how, "at_once", AT_ONCE) and self.left() >= 1 + getattr(how, "reserve", 0):
                    break
                self.free.wait(.2)
            self.inside += 1
            self.stock -= 1
            how.since = time.time()

    def __exit__(self, kind, error, trace):
        with self.free:
            self.inside -= 1
            if kind is KiwiError and how.since < self.refused:
                pass  # išla spolu s tou, za ktorú sa už spomalilo
            elif kind is KiwiError:
                self.refused = time.time()
                self.stock, self.pace = min(self.stock, 0) - 2, min(3 * PACE, self.pace * 1.25)
            else:
                self.pace = max(PACE, self.pace * .98)
            self.free.notify_all()


how = threading.local()  # ako sa má pýtať toto vlákno: at_once (koľko otázok smie ísť naraz), reserve (koľko zásoby má nechať iným), later (prázdnu odpoveď overí neskôr), stopped (či už netreba čakať), waits (či má počkať na dôležitejšie)
painting = bool  # či sa práve načítavajú farby kalendára, kontroly obľúbených letov a trás vtedy počkajú
gate = Gate()
_bad = [0, None]  # koľko pokusov za sebou zlyhalo a posledná chyba


def trouble():
    """Chyba, ktorú treba ukázať už počas hľadania. Jeden nevydarený pokus ešte nič neznamená."""
    return _bad[1] if _bad[0] >= 2 else None


def _call(arguments):
    with gate:
        try:
            found = _request(arguments)
        except KiwiError as e:
            _bad[:] = [_bad[0] + 1, str(e)]
            raise
        _bad[:] = [0, None]
        return found


def _request(arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "search-flight", "arguments": arguments}}
    req = urllib.request.Request(URL, json.dumps(body).encode("utf-8"), {
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "User-Agent": "generic-client/1.0", "MCP-Protocol-Version": "2025-06-18"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            raw = resp.read().decode("utf-8")
        events = [line[5:] for line in raw.splitlines() if line.startswith("data:")]
        msg = json.loads(events[-1] if events else raw)
    except urllib.error.HTTPError as e:
        logging.warning("Kiwi odpovedalo chybou %d", e.code)
        raise KiwiError("kiwi_http|%d" % e.code)
    except (OSError, http.client.HTTPException) as e:
        why = getattr(e, "reason", None) or e
        logging.warning("S Kiwi sa nedá spojiť: %r", why)
        raise Unreachable("kiwi_silent" if isinstance(why, TimeoutError) else "kiwi_blocked")
    except ValueError as e:
        logging.warning("Kiwi poslalo nečitateľnú odpoveď: %r", e)
        raise KiwiError("kiwi_silent")
    result = msg.get("result") or {}
    data = result.get("structuredContent") or {}
    if msg.get("error") or result.get("isError") or data.get("error") or "itineraries" not in data:
        raise KiwiError("kiwi_refused")
    return data["itineraries"] or []


def reachable():
    """Či sa s Kiwi dá spojiť. Stačí akákoľvek odpoveď, na lety sa nepýta."""
    try:
        urllib.request.urlopen(urllib.request.Request(URL, headers={"User-Agent": "generic-client/1.0"}), timeout=5).close()
    except urllib.error.HTTPError:
        return True
    except (OSError, http.client.HTTPException):
        return False
    return True


def _airlines(segments):
    return list(dict.fromkeys(s.get("carrierName") or s.get("carrier") or "?" for s in segments))


def _codes(segments):
    return [s["carrier"] for s in segments if s.get("carrier")]


def _path(segments):
    """Jednotlivé lety cesty s prestupom, aby sa dalo ukázať, kde a ako dlho sa stojí. Priamy let ich nemá."""
    if len(segments) < 2:
        return None
    seconds = lambda s: s["durationSeconds"] if type(s.get("durationSeconds")) in (int, float) else 0
    return [dict({k: s.get(name) for k, name in PATH.items()}, dep=str(s.get("departureTime"))[:16], arr=str(s.get("arrivalTime"))[:16], min=round(seconds(s) / 60) or None) for s in segments]


def _leg(prefix, leg):
    names = _airlines(leg["segments"])
    return names, {
        prefix + "from": leg["from"], prefix + "to": leg["to"],
        prefix + "dep": leg["departureTime"][:16], prefix + "arr": leg["arrivalTime"][:16],
        prefix + "min": round(leg["durationSeconds"] / 60), prefix + "stops": leg["stops"],
        prefix + "via": ", ".join(leg["route"][1:-1]), prefix + "airlines": ", ".join(names), prefix + "path": _path(leg["segments"])}


def to_flight(item):
    out_names, out = _leg("out_", item["outbound"])
    in_names, back = _leg("in_", item["inbound"]) if item.get("inbound") else ([], {})  # cesta iba tam návrat nemá
    bags, url, segments = item.get("baggage") or {}, item.get("bookingUrl"), item["outbound"]["segments"] + (item.get("inbound") or {}).get("segments", [])
    return dict(out, **back, price=item["price"], airlines=", ".join(dict.fromkeys(out_names + in_names)),
                cabin_bags=bags.get("cabinBag"), checked_bags=bags.get("checkedBag"), url=url if str(url).startswith("https://") else None,
                codes=_codes(segments), rides=["%s %s" % (s.get("flightNumber"), s.get("departureTime")) for s in segments])


def usual(f):
    """Bežná spiatočná cesta: návrat z rovnakého mesta a na rovnaké miesto."""
    return places.same_city(f.get("out_to"), f.get("in_from")) and places.same_city(f.get("out_from"), f.get("in_to"))


def is_direct(f):
    return f.get("out_stops") == 0 and not f.get("in_stops")


def counts(params, f):
    """Či sa let ráta do najnižšej ceny: bežná spiatočná cesta a hľadaný druh letu."""
    return usual(f) and not (kinds(params) == "via" and is_direct(f))


def lowest(params, flights):
    return min((f["price"] for f in flights if counts(params, f)), default=None)


def order(f):
    """Podľa čoho sa lety radia: cena, pri rovnakej cene kratšia cesta tam aj späť spolu."""
    return f["price"], math.inf if f.get("out_min") is None else f["out_min"] + (f.get("in_min") or 0)


def kinds(params):
    """Aké lety sa hľadajú: direct (iba priame), via (iba s prestupom) alebo both. Staršie hľadania to nemajú uložené."""
    return params.get("kinds") or ("direct" if params.get("max_stops") == 0 else "both")


def places_search(params):
    """Hľadanie „Kamkoľvek“."""
    return params["dest"]["type"] == "anywhere"


def _format(iso):
    return date.fromisoformat(iso).strftime("%d/%m/%Y")


def _common(params):
    args = {"adults": params["adults"], "children": params["children"], "infants": params["infants"],
            "cabinClass": CABINS[params["cabin"]], "currency": "EUR", "allow_self_transfer": params["self_transfer"]}
    if kinds(params) == "direct":
        args["max_sector_stopovers"] = 0
    elif params.get("max_stops") is not None:
        args["max_sector_stopovers"] = params["max_stops"]
    for bag in params.get("bags") or []:  # každý okrem detí do 2 rokov má jeden kus
        args["adults_" + BAGS[bag]] = [1] * params["adults"]
        if params["children"]:
            args["children_" + BAGS[bag]] = [1] * params["children"]
    return args


class Answer(list):
    """Lety jednej odpovede. full: Kiwi má na tieto dni aj ďalšie."""
    full = False


def full(flights):
    return len(flights) >= FULL or getattr(flights, "full", False)


def _flights(args):
    back, items, flights = "returnDate" in args or "nights_in_dst_from" in args, _call(args), Answer()
    flights.full = len(items) >= FULL
    for i in items:
        try:
            if i.get("price") and i.get("outbound") and (i.get("inbound") or not back):
                flights.append(to_flight(i))
        except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:  # jeden zle zapísaný let nesmie zahodiť ostatné
            logging.warning("Kiwi poslalo let, ktorý sa nedá prečítať: %r", e)
    return flights


_flies = {}  # trasa a druh letu -> či sa na nej už niečo našlo


def _surely(args):
    """Lety, pri prázdnej odpovedi po overení. Trasa, na ktorej sa nikdy nič nenašlo, sa znova neoveruje."""
    key = tuple(args.get(k) for k in ("flyFrom", "flyTo", "cabinClass", "max_sector_stopovers", "exclude_airlines", "dtime_from")) + ("returnDate" in args or "nights_in_dst_from" in args,)
    flights = _flights(args)
    if getattr(how, "later", False) or "price_to" in args:  # pod zadanou cenou nič nie je, to je platná odpoveď
        return flights
    for pause in EMPTY_WAITS:
        if flights or _flies.get(key) is False:
            break
        time.sleep(pause)
        flights = _flights(args)
    _flies[key] = bool(flights) or _flies.get(key, False)
    return flights


def fly_days(days):
    """Kiwi počíta dni od nedele, appka od pondelka."""
    return ",".join(str((d + 1) % 7) for d in days)


def stays(params, f):
    """Či má cesta zadanú dĺžku."""
    stay = (date.fromisoformat(f["in_dep"][:10]) - date.fromisoformat(f["out_dep"][:10])).days if f.get("in_dep") else 0
    return params["nights"] <= stay <= params["nights_to"]


def quick(params, origin, first, last, dest=None, whole=False, **more):
    """Najlacnejšie lety pre niekoľko dní odletu naraz. Drahší deň v odpovedi môže chýbať. whole vráti odpoveď bez výberu."""
    args = dict(_common(params), flyFrom=origin, flyTo=dest or params["dest"]["kiwi"], departureDate=first.strftime("%d/%m/%Y"), departureDateTo=last.strftime("%d/%m/%Y"), **more)
    if params.get("days"):
        args["fly_days"] = fly_days(params["days"])
    if not params.get("oneway"):
        later = places.arrives_later(params["origin"], params["dest"])  # Kiwi počíta noci od príletu, appka dni od odletu
        args.update(nights_in_dst_from=max(0, params["nights"] - later), nights_in_dst_to=max(0, params["nights_to"] - later))
    found = _surely(args)
    if whole:
        return found
    return [f for f in found if stays(params, f) and not (kinds(params) == "via" and is_direct(f))]


def search(params, origin, dep, ret, ret_to=None, dest=None, **more):
    """Lety pre deň odletu a návratu. S ret_to vráti výber z viacerých návratov, ten však najnižšiu cenu môže minúť."""
    args = dict(_common(params), flyFrom=origin, flyTo=dest or params["dest"]["kiwi"], departureDate=_format(dep), **more)
    if not params.get("oneway"):
        args["returnDate"] = _format(ret)
        if ret_to and ret_to != ret:
            args["returnDateTo"] = _format(ret_to)
    return _surely(args)


def _patiently(ask):
    """Po chybe to skúsi ešte dvakrát, s prestávkou. Keď sa nedá ani spojiť, iba raz."""
    tries = 0
    while True:
        try:
            return ask()
        except KiwiError as e:
            waits = AWAY_WAITS if isinstance(e, Unreachable) else RETRY_WAITS
            if tries >= len(waits):
                raise
            time.sleep(waits[tries])
            tries += 1


def fetch(params, origin, dep, ret, ret_to=None, **more):
    """Hľadanie s opakovaním po chybe. Ak sú pri krajine len návraty z iných miest, skúsi ešte najlacnejšie mesto."""
    flights = _patiently(lambda: search(params, origin, dep, ret, ret_to, **more))
    if flights and not any(usual(f) for f in flights):
        time.sleep(PAUSE)
        flights += _patiently(lambda: search(params, flights[0]["out_from"], dep, ret, ret_to, dest=flights[0]["out_to"], **more))
    return flights


def fetch_lower(params, origin, dep, ret, ret_to, price):
    """Druhá kontrola: lety lacnejšie než price.

    Kiwi pri bežnej otázke niekedy lacnejší let zamlčí, aj keď ide o jediný deň. Prizná ho, až keď cena dostane strop.
    Strop sa preto znižuje, kým pod ním niečo je. S ret_to platí jedna otázka pre všetky dĺžky pobytu."""
    found = []
    for _ in range(LOWER):
        top = math.ceil(price) - 1
        answer = [f for f in fetch(params, origin, dep, ret, ret_to, price_to=top) if counts(params, f) and f["price"] < price] if top > 0 else []
        if not answer:
            break
        found, price = merge(found, answer), lowest(params, answer)
    return found


def at_hours(f):
    """Otázka na presné hodiny odletu tohto letu, tam aj späť. Pri nej Kiwi cenu nezamlčí ani skupine."""
    more = {}
    for name, at in (("dtime", f["out_dep"]), ("ret_dtime", f.get("in_dep"))):
        if at:
            hour = int(at[11:13])
            more.update({name + "_from": hour}, **({name + "_to": hour + 1} if hour < 23 else {}))  # hodinu 24 Kiwi nepozná
    return more


def seats(params):
    """Koľko ľudí potrebuje sedadlo. Dieťa do 2 rokov letí na kolenách, ostatné deti stoja na Kiwi takmer toľko čo dospelý."""
    return params["adults"] + params["children"]


def merge(flights, more):
    """Pridá lety, ktoré v zozname nie sú. Ten istý let ostane s nižšou cenou."""
    for f in sorted(more, key=order):
        same = [x for x in flights if same_flight(x, f)]
        if not any(x["price"] <= f["price"] for x in same):
            flights = [x for x in flights if x not in same] + [f]
    return sorted(flights, key=order)


def with_lower(params, origin, dep, ret, flights):
    """Lety termínu aj s tými, ktoré nájde druhá kontrola. Keď zlyhá, ostanú tie, ktoré už sú."""
    price = lowest(params, flights)
    try:
        return merge(flights, fetch_lower(params, origin, dep, ret, None, price)) if price else flights
    except KiwiError:
        return flights


def with_known(params, origin, dep, ret, flights, known):
    """Pri obnove: lety termínu aj s tým, ktorý minule našla druhá kontrola alebo otázka na presné hodiny. Cena tak nemá dôvod na chvíľu poskočiť."""
    now = lowest(params, flights)
    if not known or not now or known["price"] >= now:
        return flights
    flights = with_lower(params, origin, dep, ret, flights)
    if seats(params) > 1 and known["price"] < lowest(params, flights):
        try:
            flights = merge(flights, [dict(f, usual=now) for f in fetch(params, origin, dep, ret, **at_hours(known)) if counts(params, f) and f["price"] < now])
        except KiwiError:
            pass
    return flights


def fetch_country(params, country, first, last):
    """Kamkoľvek: najlacnejšie lety do jednej krajiny za celé obdobie."""
    first = max(date.fromisoformat(first), date.today() + timedelta(1))
    last = date.fromisoformat(last)
    until = last - timedelta(params["nights"])
    if until < first:
        return []
    origins = ",".join(p["kiwi"] for p in [params["origin"]] + params.get("nearby", []))
    flights = _patiently(lambda: quick(params, origins, first, until, dest=country))
    return [f for f in flights if (f.get("in_dep") or f["out_dep"])[:10] <= last.isoformat()]


def fetch_kinds(params, origin, dep, ret, ret_to=None, both=True, direct=lambda: True):
    """Lety zvoleného druhu. Kiwi pošle len 15 najlacnejších, preto sa chýbajúci druh dohľadá zvlášť. direct povie, či v ten deň niečo priame letí."""
    flights = fetch(params, origin, dep, ret, ret_to)
    return _both_kinds(params, origin, dep, ret, ret_to, flights, full(flights), both, direct)


def _both_kinds(params, origin, dep, ret, ret_to, flights, others, both, direct):
    """others: Kiwi má na tieto dni aj ďalšie lety, takže niektorý druh môže chýbať."""
    wanted, normal, more = kinds(params), [f for f in flights if usual(f)], []
    if others and wanted != "direct":
        if wanted == "both" and both and not any(is_direct(f) for f in normal):  # len ak v ten deň niečo priame letí
            more = fetch(dict(params, kinds="direct"), origin, dep, ret, ret_to) if direct() else []
        elif (wanted == "via" or both) and all(is_direct(f) for f in normal):
            flying = sorted({c for f in normal for c in f.get("codes", [])})  # bez aeroliniek, ktoré tam letia priamo
            more = fetch(params, origin, dep, ret, ret_to, exclude_airlines=",".join(flying)) if flying else []
    flights = flights + [f for f in more if not any(same_flight(f, x) for x in flights)]
    return [f for f in flights if not (wanted == "via" and is_direct(f))]


def fetch_all(params, origin, dep, ret, start=None, pages=PAGES, direct=lambda: True, show=lambda flights: None):
    """Presný dátum: viac odpovedí po sebe, každá pokračuje cenou, ktorou predošlá skončila.

    Vráti lety a cenu, od ktorej sa dá pokračovať (None: viac letov nie je). start je táto cena z minula. show dostane po každej odpovedi všetko, čo sa už našlo."""
    found, price, others = [], start, False
    for _ in range(pages):
        try:
            answer = _patiently(lambda: search(params, origin, dep, ret, **({"price_from": price} if price else {})))
        except KiwiError:
            if not found:
                raise
            break  # čo sa už našlo, sa nezahodí
        found += [f for f in answer if not any(same_flight(f, x) for x in found)]
        others = full(answer)
        if not others or not answer:
            break
        top = int(max(f["price"] for f in answer))
        price = top if price is None or top > price else price + 1
        show(found)
    if start is None:
        if found and not any(usual(f) for f in found):  # ako vo fetch
            found += _patiently(lambda: search(params, found[0]["out_from"], dep, ret, dest=found[0]["out_to"]))
        found = _both_kinds(params, origin, dep, ret, None, found, others, True, direct)
        show(found)
        found = with_lower(params, origin, dep, ret, found)
    return [f for f in found if not (kinds(params) == "via" and is_direct(f))], price if others else None


def fetch_around(params, origins, dep, days):
    """Najnižšia cena pre jeden deň odletu a dni návratu. None: v tie dni nič neletí. Čo Kiwi neprezradilo, chýba."""
    prices, flights = {}, _patiently(lambda: search(params, origins, dep, days[0], days[-1]))
    for f in flights:
        day = (f.get("in_dep") or f["out_dep"])[:10]
        if counts(params, f):
            prices[day] = min(f["price"], prices.get(day, f["price"]))
    return prices if full(flights) else dict(dict.fromkeys(days), **prices)


def cheapest(params, known=None):
    """Najlacnejší let celého obdobia.

    Najprv odhad po častiach, potom presne niekoľko najlepších termínov a ten, ktorý bol najlepší minule (known). Nakoniec sa pri každom z nich skúsi, či Kiwi nezamlčalo niečo lacnejšie."""
    from flights import hours  # až tu, lebo hours potrebuje kiwi
    first, last = max(date.fromisoformat(params["date_from"]), date.today() + timedelta(1)), date.fromisoformat(params["date_to"])
    until = last - timedelta(params["nights"])
    if until < first:
        return None
    origins = places.listed(p["kiwi"] for p in [params["origin"]] + params.get("nearby", []))
    days_of = lambda f: (f["out_dep"][:10], (f.get("in_dep") or f["out_dep"])[:10])
    fits = lambda f: counts(params, f) and days_of(f)[1] <= last.isoformat()
    found, dates, count = [], set(), (until - first).days + 1
    if known and first.isoformat() <= known["out_dep"][:10]:
        dates.add(days_of(known))
    if count == 1:
        dates.add((first.isoformat(), (first + timedelta(params["nights"])).isoformat()))
    size = max(WEEK, -(-count // ROUTE_PARTS))
    for i in range(0, count if count > 1 else 0, size):
        a, b = first + timedelta(i), min(first + timedelta(i + size - 1), until)
        found += [f for f in _patiently(lambda: quick(params, origins, a, b)) if fits(f)]
    dates.update(list(dict.fromkeys(days_of(f) for f in sorted(found, key=order)))[:ROUTE_DATES])
    for dep, ret in sorted(dates):  # presná odpoveď nahradí odhad toho istého termínu
        found = [f for f in found if days_of(f) != (dep, ret)] + [f for f in _patiently(lambda: search(params, origins, dep, ret)) if fits(f)]
    best = min(found, key=order, default=None)
    try:
        for dep, ret in sorted(dates) if best else ():
            best = min(fetch_lower(params, origins, dep, ret, None, best["price"]), key=order, default=best)
            if hours.wanted(params):
                best = min(hours.lower(params, origins, dep, ret, None, best["price"]), key=order, default=best)
    except KiwiError:
        pass  # presné ceny už sú, druhá kontrola sa zopakuje nabudúce
    return best


def same_flight(a, b):
    return all(a.get(k) == b.get(k) for k in db.FLIGHT_KEY)


def same_stops(a, b):
    """Či sa prestupuje na tých istých letiskách. Kým to pri jednom z letov nie je známe, rozdiel sa nepredpokladá."""
    return all(not a.get(k) or not b.get(k) or a[k] == b[k] for k in ("out_via", "in_via"))


class DirectDays:
    """V ktoré dni sa na trase lieta priamo. Kiwi to povie jednou odpoveďou za celý týždeň, takže sa netreba pýtať pri každom termíne."""
    def __init__(self, params):
        self.params, self.lock, self.known = dict(params, kinds="direct"), threading.Lock(), {}

    def maybe(self, origin, dep):
        day = date.fromisoformat(dep)
        first = day - timedelta(day.toordinal() % WEEK)
        with self.lock:
            if (origin, first) not in self.known:
                before, how.later = getattr(how, "later", False), False  # prázdna odpoveď sa overí hneď, rozhoduje o celom týždni
                try:
                    flights = quick(self.params, origin, max(first, date.today() + timedelta(1)), first + timedelta(WEEK - 1), whole=True)
                except KiwiError:
                    return True
                finally:
                    how.later = before
                self.known[origin, first] = None if full(flights) else {f["out_dep"][:10] for f in flights}  # plná odpoveď nemusí mať všetky dni
            days = self.known[origin, first]
        return days is None or dep in days


def with_days(params, flights):
    """Doplní deň odletu, deň návratu a miesto odletu, ku ktorým let patrí."""
    origins = [p["kiwi"] for p in [params["origin"]] + params.get("nearby", [])]
    of = lambda f: next((o for o in origins if f["out_from"] in places.codes_of(o)), origins[0])
    return [dict(f, dep=f["out_dep"][:10], ret=(f.get("in_dep") or f["out_dep"])[:10], origin=of(f)) for f in flights]


class Worker(threading.Thread):
    """Vlákno, ktoré robí hľadania, z jedného načítava tri termíny naraz. Obľúbené lety a strážené trasy majú vlastné vlákna, spoločná je iba vstupenka na Kiwi."""

    def __init__(self):
        super().__init__(daemon=True, name="kiwi")
        self.wake, self.asked, self.liked = threading.Event(), threading.Event(), threading.Event()  # asked: niekto chce skontrolovať trasu, liked: obľúbený let
        self.ended = queue.SimpleQueue()  # čísla hľadaní, ktoré práve dobehli, čaká na ne znelka

    @staticmethod
    def wait_for_turn():
        """Ak appka beží dvakrát (okno aj prehliadač), hľadá len prvá z nich."""
        os.makedirs(db.DATA_DIR, exist_ok=True)
        lock = open(os.path.join(db.DATA_DIR, "worker.lock"), "a+")
        while True:
            try:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                return lock
            except OSError:
                time.sleep(2)

    def run(self):
        self.lock_file = self.wait_for_turn()
        db.resume_interrupted()
        threading.Thread(target=self.watch_routes, daemon=True, name="routes").start()
        threading.Thread(target=self.watch_favorites, daemon=True, name="favorites").start()
        while True:
            try:
                self.step()
            except Exception as e:  # napríklad zamknutá databáza: vlákno musí žiť ďalej, inak by už nič nehľadalo
                logging.warning("Hľadanie sa nepodarilo spustiť: %r", e)
                time.sleep(1)

    def step(self):
        search_id = db.start_next()
        if search_id is None:
            self.wake.wait(2)
            self.wake.clear()
            return
        try:
            self.process(search_id, started=True)
        except Exception as e:  # neočakávaná chyba nesmie zastaviť ďalšie hľadania
            logging.warning("Hľadanie %s sa prerušilo: %r", search_id, e)
            db.set_status(search_id, "error", "unexpected|%s" % e)
        if db.get_status(search_id) in ("done", "error"):  # zastavené a zmazané sa neoznamuje
            self.ended.put(search_id)

    def process(self, search_id, started=False):
        if not started and not db.set_status(search_id, "running", only_from=("queued",)):
            return
        from flights import hours, jaw, split  # až tu, lebo potrebujú kiwi
        _bad[:] = [0, None]  # chyba z minula sa tohto hľadania netýka
        found = db.get_search(search_id)
        if found is None:  # medzitým sa prihlásil niekto iný
            return db.set_status(search_id, "queued")
        params = found["params"]
        if not places_search(params) and not params.get("exact"):
            db.add_checks(search_id)  # hľadanie zo staršej verzie druhú kontrolu ešte nemá
        if hours.wanted(params):
            db.add_checks(search_id, 5)
        if jaw.wanted(params):
            db.add_jaw_jobs(search_id, places.listed(p["kiwi"] for p in jaw.homes(params)))
        db.skip_past(search_id)
        direct = DirectDays(params)
        gone = lambda: away or failed_in_row >= (3 if isinstance(last, Unreachable) else 4)
        away, second = False, set()  # away: spojenie sa nevrátilo, second: termíny, ktoré po výpadku dostali ešte jednu šancu
        failed_in_row, last, width, count, checks, started, took, running = 0, None, AT_ONCE, 0, 0, time.time(), None, {}
        key = lambda job: (job["dep"], job["ret"], job["origin"], job["rough"])
        pool, left = ThreadPoolExecutor(AT_ONCE), None  # left: kedy prestalo pribúdať
        try:
            if not places_search(params):
                self.preview(search_id, params, pool)
            while True:
                if not gone() and db.get_status(search_id) == "running":
                    jobs = [j for j in db.next_jobs(search_id, width + len(running), params["stay"] if params.get("flex") else None) if key(j) not in running.values()]
                    if took is None and jobs and jobs[0]["rough"] in (5, 6):  # koľko otázok bude mať táto časť, sa dopredu nevie, rýchlosť sa z nej preto nemeria
                        took, measured = time.time() - started, count + len(running)
                    for job in jobs[:max(0, width - len(running))]:
                        running[pool.submit(self.do, params, job, direct)] = key(job)
                elif left is None:
                    left = time.time()
                if not running or left is not None and time.time() - left > LEAVE:
                    break
                for done in wait(running, timeout=.5, return_when=FIRST_COMPLETED).done:
                    job, error = running.pop(done), done.result()
                    if isinstance(error, Unreachable) and not away and job not in second:
                        before = time.time()
                        away = not self.comes_back(search_id)
                        started += time.time() - before  # do rýchlosti sa čakanie nepočíta
                        if not away:
                            second.add(job)
                            db.set_job(dict(zip(("dep", "ret", "origin", "rough"), job), search_id=search_id), "pending")
                            continue
                    checks, count = checks + (job[3] == 4), count + 1
                    failed_in_row, last, width = (failed_in_row + 1, error, 1) if error else (0, last, AT_ONCE)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)  # na zaseknutú odpoveď ďalšie hľadanie nečaká, uloží sa, keď príde
        if took is None:
            took, measured = time.time() - started, count
        if not gone() and split.wanted(params) and db.get_status(search_id) == "running":
            split.after_search(search_id, params)
        if (gone() or count and failed_in_row == count) and not db.has_all_prices(search_id):  # bez druhej kontroly sú ceny úplné, dá sa dokončiť neskôr
            db.set_status(search_id, "error", str(last), only_from=("running",))
        else:
            db.set_status(search_id, "done", only_from=("running",))
        if measured >= 2 * BURST:
            self.remember_speed(params["cabin"], (took - BURST * FAST) / (measured + checks * (CHECK - 1) - BURST))

    @staticmethod
    def comes_back(search_id):
        """Výpadok internetu hľadanie neukončí: počká, kým sa s Kiwi dá znova spojiť. False: nepodarilo sa to ani za AWAY_MOST sekúnd."""
        spent = 0
        while db.get_status(search_id) == "running":
            began = time.time()
            if reachable():
                return True
            if spent >= AWAY_MOST:
                return False
            time.sleep(AWAY_PAUSE)
            spent += max(AWAY_PAUSE, time.time() - began)
        return True  # hľadanie niekto zastavil, termín ostáva na pokračovanie

    @staticmethod
    def preview(search_id, params, pool):
        """Kiwi vie dať ceny celého týždňa jednou odpoveďou. Prvé ceny sú tak hneď a presné sa začnú od najlacnejších dní."""
        days = [date.fromisoformat(d) for d in db.days_without_price(search_id)]
        if len(days) <= WEEK:
            return
        origins = places.listed(p["kiwi"] for p in [params["origin"]] + params.get("nearby", []))

        def load(first):
            how.reserve, how.later, how.stopped = RESERVE, True, lambda: db.get_status(search_id) != "running"
            try:
                flights = quick(params, origins, first, min(first + timedelta(WEEK - 1), days[-1]))
            except (KiwiError, Stopped):
                return  # odhad nie je nutný, presné ceny prídu aj tak
            db.save_preview(search_id, with_days(params, [f for f in flights if (f.get("in_dep") or f["out_dep"])[:10] <= params["date_to"]]))
        weeks = [days[0] + timedelta(i) for i in range(0, (days[-1] - days[0]).days + 1, WEEK)]
        loading = [pool.submit(load, w) for w in weeks if any(w <= d < w + timedelta(WEEK) for d in days)]
        while db.get_status(search_id) == "running" and wait(loading, timeout=.5).not_done:
            pass

    def do(self, params, job, direct):
        """Načíta a uloží jeden termín. Vráti chybu, ak sa to nepodarilo."""
        try:
            return self.load(params, job, direct)
        except Stopped:
            return None  # termín ostáva na pokračovanie
        except KiwiError as e:
            error = e
        except Exception as e:  # neočakávaná chyba v jednom termíne nesmie zahodiť celé hľadanie
            logging.exception("Termín %s sa nepodarilo spracovať", job["dep"])
            error = KiwiError("unexpected|%s" % e)
        db.set_job(job, "error")
        return error

    def load(self, params, job, direct):
        how.reserve, how.later, how.stopped = 0 if params.get("exact") else RESERVE, True, lambda: db.get_status(job["search_id"]) != "running"
        again = job["status"] == "again"
        if again and not (job["rough"] == 3 and db.has_around(job["search_id"], job["dep"])):
            time.sleep(max(0, EMPTY_LATER - (datetime.now() - datetime.fromisoformat(job["fetched_at"])).total_seconds()))
        if job["rough"] == 2:
            flights = fetch_country(params, job["origin"], job["dep"], job["ret"])
        elif job["rough"] == 3:
            return self.around(params, job, again)
        elif job["rough"] == 4:
            return self.look_lower(params, job)
        elif job["rough"] == 5:
            return self.look_hours(params, job)
        elif job["rough"] == 6:
            return self.look_jaws(params, job, again)
        elif job["rough"]:
            flights = fetch(params, job["origin"], job["dep"], job["ret"], job["ret_to"])
        elif params.get("exact"):
            flights, more = fetch_all(params, job["origin"], job["dep"], job["ret"], show=lambda some: self.save(params, job, some, first=True), direct=lambda: direct.maybe(job["origin"], job["dep"]))
            db.set_more(job["search_id"], job["origin"], more)
        else:
            flights = fetch_kinds(params, job["origin"], job["dep"], job["ret"], direct=lambda: direct.maybe(job["origin"], job["dep"]))
            known = [f for f in db.exact_flights(job["search_id"], job["dep"], job["origin"], job["ret"]) if counts(params, f)]
            flights = with_known(params, job["origin"], job["dep"], job["ret"], flights, min(known, key=lambda f: f["price"], default=None))
        if not flights and not again and job["rough"] != 1:
            db.set_job(job, "again")  # overí sa na konci, aby naň nečakali ostatné termíny
            return
        self.save(params, job, flights)
        db.set_job(job, "ok" if flights else "empty")
        if not flights and kinds(params) != "via":  # „iba s prestupom“ je prázdne aj tam, kde lietajú priame lety, o trase to nič nehovorí
            db.give_up(job["search_id"], job["origin"])

    @staticmethod
    def around(params, job, again):
        """Najprv jedna otázka na každý deň odletu. Dni, ktoré v odpovedi chýbajú, sa dopýtajú až na konci (again)."""
        first, count = date.fromisoformat(job["ret"]), (date.fromisoformat(job["ret_to"]) - date.fromisoformat(job["ret"])).days + 1
        days = [(first + timedelta(i)).isoformat() for i in range(count)]
        known = {a["ret"]: a["price"] for a in db.get_around(job["search_id"]) if a["dep"] == job["dep"]} if again else {}
        prices = dict(known, **fetch_around(params, job["origin"], job["dep"], [d for d in days if d not in known]))
        found = any(p is not None for p in prices.values())
        if found or again:
            db.save_around(job["search_id"], job["dep"], prices)
        db.set_job(job, "again" if not again and (not found or len(prices) < count) else "ok" if found else "empty")

    @staticmethod
    def look_lower(params, job):
        """Druhá kontrola dňa odletu, keď už sú známe presné ceny všetkých jeho dĺžok pobytu."""
        price = lowest(params, db.exact_flights(job["search_id"], job["dep"], job["origin"]))
        if price:
            found = with_days(params, fetch_lower(params, job["origin"], job["dep"], job["ret"], job["ret_to"], price))
            db.save_lower(job["search_id"], job["dep"], job["origin"], [f for f in found if f["dep"] == job["dep"] and job["ret"] <= f["ret"] <= (job["ret_to"] or job["ret"])])
        db.set_job(job, "ok" if price else "empty")

    @staticmethod
    def look_hours(params, job):
        """Otázky na presné hodiny pre jeden deň odletu. Pri nájdenom lete ostane aj cena, ktorú Kiwi v tie dni ukazuje bežne."""
        from flights import hours
        known = [f for f in db.exact_flights(job["search_id"], job["dep"], job["origin"]) if counts(params, f)]
        price, usually = lowest(params, known), lambda ret: lowest(params, [f for f in known if f["ret"] == ret and not f["usual"]])
        if price:
            found = with_days(params, hours.lower(params, job["origin"], job["dep"], job["ret"], job["ret_to"], price))
            db.save_lower(job["search_id"], job["dep"], job["origin"], [dict(f, usual=usually(f["ret"])) for f in found if f["dep"] == job["dep"] and job["ret"] <= f["ret"] <= (job["ret_to"] or job["ret"])])
        db.set_job(job, "ok" if price else "empty")

    @staticmethod
    def look_jaws(params, job, again):
        """Rozbité lety jedného dňa odletu zo všetkých miest naraz. Lacnejší bežný let, ktorý sa pri tom ukáže, sa pridá k bežným."""
        from flights import jaw
        price = lowest(params, [f for p in jaw.homes(params) for f in db.exact_flights(job["search_id"], job["dep"], p["kiwi"])])
        found, normal, blank = jaw.find(params, job["dep"], job["ret"], job["ret_to"], price)
        if blank and not again:
            return db.set_job(job, "again")
        ours = lambda flights: [f for f in with_days(params, flights) if f["dep"] == job["dep"] and job["ret"] <= f["ret"] <= (job["ret_to"] or job["ret"])]
        for origin, flights in groupby(sorted(ours(merge([], normal)), key=lambda f: f["origin"]), key=lambda f: f["origin"]):
            db.save_lower(job["search_id"], job["dep"], origin, list(flights))
        db.save_jaws(job["search_id"], job["dep"], [dict(f, route=jaw.route(f)) for f in ours(found)])
        db.set_job(job, "ok" if found or price else "empty")

    @staticmethod
    def save(params, job, flights, first=False):
        """first: ďalšie lety toho istého termínu ešte len prídu, do vývoja cien sa zapíše až celok."""
        if job["rough"]:
            flights = [f for f in with_days(params, flights) if not (kinds(params) == "via" and is_direct(f))]
            if job["rough"] == 2:
                db.save_places(job["search_id"], places.codes_of(job["origin"]), flights)
            else:
                db.save_rough(job["search_id"], job["dep"], flights)
            return
        lowest = min((f["price"] for f in flights if usual(f)), default=None)
        if params.get("jobs", 0) > 400:  # pri tisícoch letov stačia z každého termínu najlacnejšie, najrýchlejší, oba druhy a obľúbené
            flights = sorted(flights, key=order)
            normal, liked = [f for f in flights if usual(f)], db.liked_flights(job["dep"], job["ret"])
            keep = flights[:5] + [f for f in flights if any(same_flight(f, x) for x in liked)] + [min(normal, key=lambda f: f["out_min"] + (f.get("in_min") or 0), default=None)]
            keep += [min((f for f in normal if is_direct(f) == direct), key=order, default=None) for direct in (True, False)]
            flights = [f for i, f in enumerate(keep) if f and f not in keep[:i]]
        db.save_flights(job["search_id"], job["dep"], job["ret"], job["origin"], "kiwi", flights, lowest=None if first else lowest)

    @staticmethod
    def remember_speed(cabin, seconds):
        db.save_settings({"pace_" + cabin: round((speed()[cabin] + max(.5, min(10, seconds))) / 2, 2)})

    # ---------- obľúbené ----------
    def watch_favorites(self):
        """Vlastné vlákno: ani veľa obľúbených letov hľadanie nezastaví a klik na jeden z nich nečaká, kým sa dohľadá."""
        how.reserve = RESERVE
        while True:
            try:
                self.check_favorites()
            except Exception as e:  # zamknutá databáza: sledovanie musí žiť ďalej
                logging.warning("Obľúbené lety sa nepodarilo skontrolovať: %r", e)
                time.sleep(5)
            self.liked.wait(5)
            self.liked.clear()

    def check_favorites(self):
        how.waits = lambda: painting()
        try:
            self._check_favorites()
        finally:
            how.waits = bool

    def _check_favorites(self):
        while True:
            fav = db.next_favorite()
            if fav is None:
                return
            db.set_favorite(fav["id"], status="running")
            try:
                self.check_favorite(fav)
                db.set_favorite(fav["id"], status="idle", error=None, checked_at=db.now())
            except KiwiError as e:
                db.set_favorite(fav["id"], status="error", error=str(e))
            except Exception as e:
                db.set_favorite(fav["id"], status="error", error="unexpected|%s" % e)

    @staticmethod
    def check_favorite(fav):
        """Pozrie iba tie isté dni: cenu uloženého letu aj najlacnejší let, ktorý sa vtedy predáva. Rozbitý let sa porovnáva iba s letmi medzi tými istými mestami."""
        from flights import jaw
        saved, apart, narrow = fav["flight"], not usual(fav["flight"]), []
        origin = saved.get("origin") or fav["params"]["origin"]["kiwi"]
        if apart:
            flights = jaw.again(fav["params"], saved, fav["dep"], fav["ret"])
        else:
            flights = [f for f in fetch_kinds(fav["params"], origin, fav["dep"], fav["ret"], both=False) if counts(fav["params"], f)]
            flights = with_lower(fav["params"], origin, fav["dep"], fav["ret"], flights)
        same = next((f for f in flights if same_flight(f, saved)), None)
        if saved.get("out_dep") and (same is None or seats(fav["params"]) > 1 and same["price"] > saved["price"]):
            # Kiwi vracia len 15 letov, drahší sa medzi ne nemusel zmestiť. Skupine zas môže nižšiu cenu zamlčať. Hľadá sa teda ešte podľa hodiny odletu.
            time.sleep(PAUSE)
            both = lambda *keys: ",".join(sorted({saved[k] for k in keys}))
            narrow = _patiently(lambda: search(fav["params"], both("out_from", "in_to"), fav["dep"], fav["ret"], dest=both("out_to", "in_from"), **at_hours(saved))) if apart \
                else fetch(fav["params"], saved.get("out_from") or origin, fav["dep"], fav["ret"], **at_hours(saved))
            same = min([f for f in narrow if same_flight(f, saved)] + ([same] if same else []), key=lambda f: f["price"], default=None)
        lowest = min(flights + ([same] if same else []), key=order, default=None)
        db.add_favorite_price(fav["id"], "kiwi", same and same["price"], lowest and lowest["price"], lowest)
        if same:  # batožina patrí k cene, ktorú má Kiwi teraz
            way = next((f for f in [same] + flights + narrow if same_flight(f, saved) and same_stops(f, saved)), {})
            db.tell_favorite(fav["id"], **{k: same.get(k) for k in ("cabin_bags", "checked_bags")}, **{k: way.get(k) for k in db.PATHS})
        time.sleep(PAUSE)

    # ---------- strážené trasy ----------
    def watch_routes(self):
        """Vlastné vlákno: kontrola trasy má viac otázok a nesmie zdržať hľadanie. Kiwi stráži spoločná vstupenka.
        Zaraďuje aj obľúbené lety."""
        how.reserve, how.waits, self.looked = RESERVE, lambda: painting(), None
        while True:
            try:
                self.watch_step()
            except Exception as e:  # zamknutá databáza: sledovanie musí žiť ďalej
                logging.warning("Sledované ceny sa nepodarilo skontrolovať: %r", e)
                time.sleep(5)

    def watch_step(self):
        if self.looked is None or not 0 <= time.time() - self.looked <= LOOK_EVERY:
            self.looked = time.time()
            db.queue_routes(ROUTE_HOURS * 60)
            if db.queue_favorites(FAVORITE_HOURS * 60):
                self.liked.set()
        route = db.next_route()
        if route is None:
            self.asked.wait(5)
            self.asked.clear()
        else:
            self.check_route(route)

    @staticmethod
    def check_route(route):
        db.set_route(route["id"], status="running")
        try:
            last = next((p["flight"] for p in reversed(route["prices"]) if p["flight"]), None)
            db.add_route_price(route["id"], cheapest(route["params"], last))
            db.set_route(route["id"], status="idle", error=None, checked_at=db.now())
        except KiwiError as e:
            db.set_route(route["id"], status="error", error=str(e))
        except Exception as e:  # neočakávaná chyba nesmie zastaviť ostatné trasy
            db.set_route(route["id"], status="error", error="unexpected|%s" % e)


def speed():
    saved = db.get_settings()
    return {cabin: saved.get("pace_" + cabin, seconds) for cabin, seconds in SPEED.items()}


def time_left(count, cabin):
    """Odhad v sekundách: časť termínov pôjde rýchlo zo zásoby, zvyšok stálym tempom."""
    fast = min(count, max(0, gate.spare()))
    return round(fast * FAST + (count - fast) * speed()[cabin])
