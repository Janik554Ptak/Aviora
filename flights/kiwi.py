"""Orientačné ceny z verejného vyhľadávača Kiwi.com (https://mcp.kiwi.com)."""
import json
import msvcrt
import os
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from database import db
from places import places

URL = "https://mcp.kiwi.com"
PAUSE = 0.4
AT_ONCE = 3            # toľko požiadaviek naraz Kiwi v skúške zvládlo bez odmietnutia
CALM_DOWN = 60         # po odmietnutí idú toľko sekúnd iba po jednej
FULL = 15              # viac letov Kiwi v jednej odpovedi nepošle
EMPTY_WAITS = (3, 7)   # Kiwi občas na pár sekúnd vracia prázdne odpovede, preto sa „bez letu“ ešte dvakrát overí
RETRY_WAITS = (4, 12)  # sekundy pred ďalším pokusom po chybe
RECHECK_HOURS = 12     # ako často sa pri zapnutej appke samy skontrolujú obľúbené
SPEED = {"economy": 2.6, "premiumeconomy": 5, "business": 5, "first": 5}  # sekundy na požiadavku, spresní sa meraním
CABINS = {"economy": "M", "premiumeconomy": "W", "business": "C", "first": "F"}


class KiwiError(Exception):
    pass


class Gate:
    """Spoločná vstupenka pre hľadanie aj kalendár, aby spolu neposlali na Kiwi priveľa naraz."""
    def __init__(self):
        self.free, self.inside, self.calm_until = threading.Condition(), 0, 0

    def __enter__(self):
        with self.free:
            while self.inside >= (1 if time.time() < self.calm_until else AT_ONCE):
                self.free.wait(1)
            self.inside += 1

    def __exit__(self, kind, error, trace):
        with self.free:
            self.inside -= 1
            if kind is KiwiError:
                self.calm_until = time.time() + CALM_DOWN
            self.free.notify_all()


gate = Gate()


def _call(arguments):
    with gate:
        return _request(arguments)


def _request(arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "search-flight", "arguments": arguments}}
    req = urllib.request.Request(URL, json.dumps(body).encode("utf-8"), {
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "User-Agent": "generic-client/1.0", "MCP-Protocol-Version": "2025-06-18"})
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            raw = resp.read().decode("utf-8")
        events = [line[5:] for line in raw.splitlines() if line.startswith("data:")]
        msg = json.loads(events[-1] if events else raw)
    except urllib.error.HTTPError as e:
        raise KiwiError("kiwi_http|%d" % e.code)
    except (OSError, ValueError) as e:
        raise KiwiError("kiwi_silent")
    result = msg.get("result") or {}
    data = result.get("structuredContent") or {}
    if msg.get("error") or result.get("isError") or data.get("error") or "itineraries" not in data:
        raise KiwiError("kiwi_refused")
    return data["itineraries"] or []


def _airlines(segments):
    return list(dict.fromkeys(s.get("carrierName") or s.get("carrier") or "?" for s in segments))


def _codes(segments):
    return [s["carrier"] for s in segments if s.get("carrier")]


def _leg(prefix, leg):
    names = _airlines(leg["segments"])
    return names, {
        prefix + "from": leg["from"], prefix + "to": leg["to"],
        prefix + "dep": leg["departureTime"][:16], prefix + "arr": leg["arrivalTime"][:16],
        prefix + "min": round(leg["durationSeconds"] / 60), prefix + "stops": leg["stops"],
        prefix + "via": ", ".join(leg["route"][1:-1]), prefix + "airlines": ", ".join(names)}


def to_flight(item):
    out_names, out = _leg("out_", item["outbound"])
    in_names, back = _leg("in_", item["inbound"]) if item.get("inbound") else ([], {})  # cesta iba tam návrat nemá
    bags, url = item.get("baggage") or {}, item.get("bookingUrl")
    return dict(out, **back, price=item["price"], airlines=", ".join(dict.fromkeys(out_names + in_names)),
                cabin_bags=bags.get("cabinBag"), checked_bags=bags.get("checkedBag"), url=url if str(url).startswith("https://") else None,
                codes=_codes(item["outbound"]["segments"] + (item.get("inbound") or {}).get("segments", [])))


def usual(f):
    """Bežná spiatočná cesta: návrat z rovnakého mesta a na rovnaké miesto."""
    return places.same_city(f.get("out_to"), f.get("in_from")) and places.same_city(f.get("out_from"), f.get("in_to"))


def is_direct(f):
    return f.get("out_stops") == 0 and not f.get("in_stops")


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
    return args


def _flights(args):
    back = "returnDate" in args or "nights_in_dst_from" in args
    return [to_flight(i) for i in _call(args) if i.get("price") and i.get("outbound") and (i.get("inbound") or not back)]


_flies = {}  # trasa a druh letu -> či sa na nej už niečo našlo


def _surely(args):
    """Lety, pri prázdnej odpovedi po overení. Trasa, na ktorej sa nikdy nič nenašlo, sa znova neoveruje."""
    key = tuple(args.get(k) for k in ("flyFrom", "flyTo", "cabinClass", "max_sector_stopovers", "exclude_airlines", "dtime_from")) + ("returnDate" in args or "nights_in_dst_from" in args,)
    flights = _flights(args)
    for wait in EMPTY_WAITS:
        if flights or _flies.get(key) is False:
            break
        time.sleep(wait)
        flights = _flights(args)
    _flies[key] = bool(flights) or _flies.get(key, False)
    return flights


def quick(params, origin, first, last, dest=None):
    """Najlacnejšie lety pre niekoľko dní odletu naraz. Drahší deň v odpovedi môže chýbať."""
    args = dict(_common(params), flyFrom=origin, flyTo=dest or params["dest"]["kiwi"], departureDate=first.strftime("%d/%m/%Y"), departureDateTo=last.strftime("%d/%m/%Y"))
    if params.get("days"):  # Kiwi počíta dni od nedele, appka od pondelka
        args["fly_days"] = ",".join(str((d + 1) % 7) for d in params["days"])
    if not params.get("oneway"):
        later = places.arrives_later(params["origin"], params["dest"])  # Kiwi počíta noci od príletu, appka dni od odletu
        args.update(nights_in_dst_from=max(0, params["nights"] - later), nights_in_dst_to=max(0, params["nights_to"] - later))
    stay = lambda f: (date.fromisoformat(f["in_dep"][:10]) - date.fromisoformat(f["out_dep"][:10])).days if f.get("in_dep") else 0
    return [f for f in _surely(args) if params["nights"] <= stay(f) <= params["nights_to"] and not (kinds(params) == "via" and is_direct(f))]


def search(params, origin, dep, ret, ret_to=None, dest=None, **more):
    """Lety pre deň odletu a návratu. S ret_to vráti výber z viacerých návratov, ten však najnižšiu cenu môže minúť."""
    args = dict(_common(params), flyFrom=origin, flyTo=dest or params["dest"]["kiwi"], departureDate=_format(dep), **more)
    if not params.get("oneway"):
        args["returnDate"] = _format(ret)
        if ret_to and ret_to != ret:
            args["returnDateTo"] = _format(ret_to)
    return _surely(args)


def _patiently(ask):
    """Po chybe to skúsi ešte dvakrát, s prestávkou."""
    for wait in RETRY_WAITS + (None,):
        try:
            return ask()
        except KiwiError:
            if wait is None:
                raise
            time.sleep(wait)


def fetch(params, origin, dep, ret, ret_to=None, **more):
    """Hľadanie s opakovaním po chybe. Ak sú pri krajine len návraty z iných miest, skúsi ešte najlacnejšie mesto."""
    flights = _patiently(lambda: search(params, origin, dep, ret, ret_to, **more))
    if flights and not any(usual(f) for f in flights):
        time.sleep(PAUSE)
        flights += _patiently(lambda: search(params, flights[0]["out_from"], dep, ret, ret_to, dest=flights[0]["out_to"], **more))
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


def fetch_kinds(params, origin, dep, ret, ret_to=None, both=True):
    """Lety zvoleného druhu. Kiwi pošle len 15 najlacnejších, preto sa chýbajúci druh dohľadá zvlášť."""
    wanted, flights = kinds(params), fetch(params, origin, dep, ret, ret_to)
    normal = [f for f in flights if usual(f)]
    more = []
    if len(flights) >= FULL and wanted != "direct":
        if wanted == "both" and both and not any(is_direct(f) for f in normal):
            more = fetch(dict(params, kinds="direct"), origin, dep, ret, ret_to)
        elif (wanted == "via" or both) and all(is_direct(f) for f in normal):
            flying = sorted({c for f in normal for c in f.get("codes", [])})  # bez aeroliniek, ktoré tam letia priamo
            more = fetch(params, origin, dep, ret, ret_to, exclude_airlines=",".join(flying)) if flying else []
    flights = flights + [f for f in more if not any(same_flight(f, x) for x in flights)]
    return [f for f in flights if not (wanted == "via" and is_direct(f))]


FLIGHT_KEY = ("out_dep", "out_arr", "in_dep", "in_arr", "out_from", "out_to", "in_from", "in_to")


def same_flight(a, b):
    return all(a.get(k) == b.get(k) for k in FLIGHT_KEY)


class Worker(threading.Thread):
    """Vlákno, ktoré robí hľadania a kontroly obľúbených. Termíny jedného hľadania načíta po troch naraz."""

    def __init__(self):
        super().__init__(daemon=True, name="kiwi")
        self.wake = threading.Event()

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
        rechecked = time.time()
        while True:
            self.check_favorites()
            search_id = db.next_queued()
            if search_id is None:
                if time.time() - rechecked > 1800:
                    rechecked = time.time()
                    db.queue_favorites(RECHECK_HOURS * 60)
                self.wake.wait(2)
                self.wake.clear()
                continue
            try:
                self.process(search_id)
            except Exception as e:  # neočakávaná chyba nesmie zastaviť ďalšie hľadania
                db.set_status(search_id, "error", "unexpected|%s" % e)

    def process(self, search_id):
        if not db.set_status(search_id, "running", only_from=("queued",)):
            return
        params = db.get_search(search_id)["params"]
        db.skip_past(search_id)
        failed_in_row, times, width = 0, [], AT_ONCE
        with ThreadPoolExecutor(AT_ONCE) as pool:
            while db.get_status(search_id) == "running":
                self.check_favorites()  # jeden kliknutý termín nemá čakať na celé hľadanie
                jobs = db.next_jobs(search_id, width)
                if not jobs:
                    db.set_status(search_id, "done", only_from=("running",))
                    break
                started = time.time()
                errors = [e for e in pool.map(lambda job: self.do(params, job), jobs) if e]
                failed_in_row = failed_in_row + len(errors) if errors else 0
                if failed_in_row >= 4:
                    db.set_status(search_id, "error", str(errors[-1]), only_from=("running",))
                    break
                width = 1 if errors else AT_ONCE
                times.append((time.time() - started) / len(jobs))
                time.sleep(PAUSE)
        if len(times) >= 3:
            self.remember_speed(params["cabin"], sum(times) / len(times))

    def do(self, params, job):
        """Načíta a uloží jeden termín. Vráti chybu, ak sa to nepodarilo."""
        try:
            if job["rough"] == 2:
                flights = fetch_country(params, job["origin"], job["dep"], job["ret"])
            elif job["rough"]:
                flights = fetch(params, job["origin"], job["dep"], job["ret"], job["ret_to"])
            else:
                flights = fetch_kinds(params, job["origin"], job["dep"], job["ret"])
        except KiwiError as e:
            db.set_job(job, "error")
            return e
        self.save(params, job, flights)
        db.set_job(job, "ok" if flights else "empty")

    @staticmethod
    def save(params, job, flights):
        if job["rough"]:
            origins = [p["kiwi"] for p in [params["origin"]] + params.get("nearby", [])]
            of = lambda f: next((o for o in origins if f["out_from"] in places.codes_of(o)), origins[0])
            flights = [dict(f, dep=f["out_dep"][:10], ret=(f.get("in_dep") or f["out_dep"])[:10], origin=of(f)) for f in flights]
            if job["rough"] == 2:
                db.save_places(job["search_id"], places.codes_of(job["origin"]), flights)
            else:
                db.save_rough(job["search_id"], job["dep"], flights)
            return
        lowest = min((f["price"] for f in flights if usual(f)), default=None)
        if params.get("jobs", 0) > 400:  # pri tisícoch letov stačia z každého termínu najlacnejšie, najrýchlejší a oba druhy
            normal = [f for f in flights if usual(f)]
            keep = flights[:5] + [min(normal, key=lambda f: f["out_min"] + (f.get("in_min") or 0), default=None)]
            keep += [min((f for f in normal if is_direct(f) == direct), key=lambda f: f["price"], default=None) for direct in (True, False)]
            flights = [f for i, f in enumerate(keep) if f and f not in keep[:i]]
        db.save_flights(job["search_id"], job["dep"], job["ret"], job["origin"], "kiwi", flights, lowest=lowest)

    @staticmethod
    def remember_speed(cabin, seconds):
        old = speed()[cabin]
        db.save_settings({"speed_" + cabin: round((old + seconds) / 2, 2)})

    # ---------- obľúbené ----------
    def check_favorites(self):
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
        """Pozrie iba tie isté dni: cenu uloženého letu aj najlacnejší let, ktorý sa vtedy predáva."""
        saved = fav["flight"]
        origin = saved.get("origin") or fav["params"]["origin"]["kiwi"]
        flights = [f for f in fetch(fav["params"], origin, fav["dep"], fav["ret"]) if usual(f)]
        same = next((f for f in flights if same_flight(f, saved)), None)
        if same is None and saved.get("out_dep"):
            # Kiwi vracia len 15 letov, drahší sa medzi ne nemusel zmestiť. Hľadá sa teda ešte podľa hodiny odletu.
            time.sleep(PAUSE)
            out = int(saved["out_dep"][11:13])
            when = dict(dtime_from=out, dtime_to=min(out + 1, 23))
            if saved.get("in_dep"):
                back = int(saved["in_dep"][11:13])
                when.update(ret_dtime_from=back, ret_dtime_to=min(back + 1, 23))
            narrow = fetch(fav["params"], saved.get("out_from") or origin, fav["dep"], fav["ret"], **when)
            same = next((f for f in narrow if same_flight(f, saved)), None)
        lowest = min(flights + ([same] if same else []), key=lambda f: f["price"], default=None)
        db.add_favorite_price(fav["id"], "kiwi", same and same["price"], lowest and lowest["price"], lowest)
        time.sleep(PAUSE)


def speed():
    saved = db.get_settings()
    return {cabin: saved.get("speed_" + cabin, seconds) for cabin, seconds in SPEED.items()}
