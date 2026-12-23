"""Lokálny server appky. Počúva iba na tomto počítači (127.0.0.1)."""
import os
from datetime import date, timedelta

from flask import Flask, abort, jsonify, make_response, redirect, request

import db
import dayprices
import kiwi
import places
import skyscanner

MAX_JOBS = 800    # požiadaviek na Kiwi v jednom hľadaní, asi pol hodiny
MAX_SPREAD = 30   # najväčší rozdiel medzi najkratším a najdlhším pobytom
START_RECHECK = 30  # po spustení sa skontrolujú obľúbené staršie než toľko minút
DEFAULT_GAP, TYPICAL_GAP = 0.08, 0.13  # o koľko je Skyscanner lacnejší: pri 65 rovnakých letoch vždy aspoň o 8 %, zvyčajne o 13 %
CABINS = ("economy", "premiumeconomy", "business", "first")
SETTINGS = {  # možnosti nastavení, prvá je predvolená
    "theme": ("system", "light", "dark"),
    "window": ("window", "small", "borderless", "fullscreen"),
    "lang": ("sk", "en"),
    "sound": ("cabin", "airport", "drop", "bell", "marimba", "harp", "beep", "sonar", "fanfare", "crystal", "none"),
    "volume": (70,) + tuple(range(101)),
}

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
app.json.ensure_ascii = False
worker = kiwi.Worker()
calendar = dayprices.DayPrices()
verifier = None  # nastaví sa len v okne na ploche


def start(desktop):
    global verifier
    db.init()
    db.queue_favorites(START_RECHECK)
    worker.start()
    calendar.start()
    if desktop:
        verifier = skyscanner.Verifier()
        verifier.start()


@app.before_request
def only_local():
    # Cudzia webová stránka nesmie appku ovládať cez prehliadač.
    if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
        abort(403)
    if request.method in ("POST", "DELETE") and request.headers.get("X-Letenky") != "1":
        abort(403)


def fail(code, *args, status=400):
    """Chyba ide do rozhrania ako kód, vetu z neho spraví podľa zvoleného jazyka."""
    abort(make_response(jsonify(error=code, args=args), status))


@app.errorhandler(400)
@app.errorhandler(404)
def error(e):
    return jsonify(error="not_found" if e.code == 404 else "bad_request", args=[]), e.code


def settings():
    saved = db.get_settings()
    return {k: saved[k] if saved.get(k) in options else options[0] for k, options in SETTINGS.items()}


@app.get("/")
def index():
    # Vzhľad a jazyk sú v stránke hneď, aby pri štarte neblikla v inom.
    with open(os.path.join(app.static_folder, "index.html"), encoding="utf-8") as f:
        page = f.read()
    now = settings()
    page = page.replace('<html lang="sk" data-theme="system">', '<html lang="%s" data-theme="%s" data-window="%s">' % (now["lang"], now["theme"], now["window"] if verifier else "browser"))
    return page.replace("/*SETTINGS*/{}", app.json.dumps(dict(now, desktop=verifier is not None, speed=kiwi.speed(), max_jobs=MAX_JOBS)))


@app.post("/api/settings")
def change_settings():
    data = request.get_json(silent=True) or {}
    for key, value in data.items():
        if key not in SETTINGS or isinstance(value, bool) or value not in SETTINGS[key]:
            fail("bad_request")
    db.save_settings(data)
    return jsonify(settings())


@app.get("/api/places")
def find_places():
    return jsonify(places.find(request.args.get("q", ""), origin=request.args.get("for") == "origin"))


@app.get("/api/nearby")
def nearby_places():
    place = places.known({"type": request.args.get("type"), "kiwi": request.args.get("kiwi")})
    return jsonify(places.nearby(place) if place else [])


def _number(data, key, low, high):
    value = data.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        fail("range", key, low, high)
    return value


def _date(data, key):
    try:
        return date.fromisoformat(data.get(key) or "")
    except (TypeError, ValueError):
        fail("need_dates")


def plan_jobs(first, last, nights, nights_to, origins):
    """Požiadavky na Kiwi. Pri viacerých dĺžkach alebo letiskách ide najprv rýchly prechod po dňoch odletu."""
    jobs, lengths = [], range(nights, nights_to + 1)
    everything = ",".join(",".join(sorted(places.codes_of(o))) for o in origins)
    for i in range((last - first).days - nights + 1):
        dep = first + timedelta(i)
        fits = [(dep + timedelta(n)).isoformat() for n in lengths if dep + timedelta(n) <= last]
        if len(lengths) * len(origins) > 1:
            jobs.append((dep.isoformat(), fits[0], fits[-1], everything, 1))
        jobs += [(dep.isoformat(), ret, None, origin, 0) for ret in fits for origin in origins]
    return jobs


def _with_places(row):
    """Staršie hľadania nemajú uložené všetky údaje o miestach, preto sa doplnia pri čítaní."""
    p = row["params"]
    for key in ("origin", "dest"):
        p[key] = places.known(p[key]) or p[key]
    p.setdefault("nights_to", p["nights"])
    p["nearby"] = [places.known(x) or x for x in p.get("nearby", [])]
    p.setdefault("child_ages", [8] * p["children"])
    p["kinds"] = kiwi.kinds(p)
    return row


def price_gap():
    """O koľko býva Skyscanner lacnejší: opatrný odhad (na strop ceny) a zvyčajný rozdiel."""
    gaps = sorted(1 - r["sky"] / r["kiwi"] for r in db.price_pairs())
    if len(gaps) < 5:
        return {"safe": DEFAULT_GAP, "typical": TYPICAL_GAP}
    return {"safe": max(0, min(.25, gaps[len(gaps) // 10])), "typical": max(0, min(.35, gaps[len(gaps) // 2]))}


@app.get("/api/searches")
def searches():
    best = {}
    for r in db.lowest_by_airports():
        if kiwi.usual(dict(r)):
            best[r["search_id"]] = min(r["price"], best.get(r["search_id"], r["price"]))
    return jsonify([_with_places(dict(s, best=best.get(s["id"]))) for s in db.list_searches()])


def _trip(data):
    """Skontrolované zadanie cesty bez dátumov, spoločné pre hľadanie aj kalendár."""
    origin, dest = places.known(data.get("origin")), places.known(data.get("dest"))
    if not origin or not dest:
        fail("pick_dest" if origin else "pick_origin")
    nearby = data.get("nearby") or []
    nearby = [places.known(x) for x in nearby] if isinstance(nearby, list) and len(nearby) <= 4 else [None]
    if None in nearby or any(x["type"] != "airport" for x in nearby):
        fail("bad_request")
    nearby = [x for i, x in enumerate(nearby) if x not in nearby[:i] and not places.overlap(x, origin)]
    if any(places.overlap(x, dest) for x in [origin] + nearby):
        fail("same_place")
    nights = _number(data, "nights", 1, 180)
    nights_to = nights if data.get("nights_to") is None else _number(data, "nights_to", 1, 180)
    if nights_to < nights or nights_to - nights > MAX_SPREAD:
        fail("spread", MAX_SPREAD)
    adults, children = _number(data, "adults", 1, 9), _number(data, "children", 0, 8)
    infants = _number(data, "infants", 0, 4)
    if adults + children > 9:
        fail("too_many")
    if infants > adults:
        fail("too_many_infants")
    ages = data.get("child_ages") or [8] * children
    if not isinstance(ages, list) or len(ages) != children or any(type(a) is not int or not 2 <= a <= 11 for a in ages):
        fail("bad_request")
    cabin, stops = data.get("cabin"), data.get("max_stops")
    if cabin not in CABINS:
        fail("bad_request")
    wanted = data.get("kinds") or kiwi.kinds(data)
    if stops not in (None, 0, 1, 2) or wanted not in ("direct", "via", "both"):
        fail("bad_request")
    return {"origin": origin, "dest": dest, "nearby": nearby, "nights": nights, "nights_to": nights_to,
            "adults": adults, "children": children, "infants": infants, "child_ages": ages, "cabin": cabin, "kinds": wanted,
            "max_stops": 0 if wanted == "direct" else stops or None, "self_transfer": bool(data.get("self_transfer"))}


@app.post("/api/searches")
def new_search():
    data = request.get_json(silent=True) or {}
    params = _trip(data)
    first, last = _date(data, "date_from"), _date(data, "date_to")
    if first < date.today():
        fail("past")
    jobs = plan_jobs(first, last, params["nights"], params["nights_to"], [x["kiwi"] for x in [params["origin"]] + params["nearby"]])
    if not jobs:
        fail("too_short", params["nights"])
    if len(jobs) > MAX_JOBS:
        fail("too_long", len(jobs), MAX_JOBS)
    params.update(date_from=first.isoformat(), date_to=last.isoformat(), jobs=len(jobs))
    search_id = db.create_search("%s – %s" % (params["origin"]["label"], params["dest"]["label"]), params, jobs)
    worker.wake.set()
    return jsonify(id=search_id), 201


@app.post("/api/calendar")
def calendar_prices():
    """Ceny pre dva zobrazené mesiace. Kalendár sa pýta opakovane, kým niečo chýba."""
    data = request.get_json(silent=True) or {}
    first, last = _date(data, "from"), _date(data, "to")
    if not 0 <= (last - first).days <= 62:
        fail("bad_request")
    return jsonify(calendar.view(_trip(data), first, last))


def _search_or_404(search_id):
    row = db.get_search(search_id)
    if row is None:
        fail("not_found", status=404)
    return _with_places(row)


@app.get("/api/searches/<int:search_id>")
def one_search(search_id):
    row = _search_or_404(search_id)
    row["flights"] = db.get_flights(search_id)
    row["verify"] = verifier.states("search", search_id) if verifier else {}
    row["gap"] = price_gap()
    row["left"] = round((row["total"] - row["done"]) * kiwi.speed()[row["params"]["cabin"]])
    row["rough_left_s"] = round(row["rough_left"] * kiwi.speed()[row["params"]["cabin"]])
    for f in row["flights"]:
        f["open_jaw"] = not kiwi.usual(f)
    return jsonify(row)


@app.delete("/api/searches/<int:search_id>")
def remove_search(search_id):
    db.delete_search(search_id)
    return jsonify(ok=True)


@app.post("/api/searches/<int:search_id>/stop")
def stop(search_id):
    db.set_status(search_id, "stopped", only_from=("queued", "running"))
    return jsonify(ok=True)


@app.post("/api/searches/<int:search_id>/continue")
def resume(search_id):
    """Dokončí chýbajúce termíny."""
    _search_or_404(search_id)
    if db.get_status(search_id) not in ("queued", "running"):
        db.reset_jobs(search_id, ("error",))
        db.set_status(search_id, "queued")
        worker.wake.set()
    return jsonify(ok=True)


@app.post("/api/searches/<int:search_id>/refresh")
def refresh(search_id):
    """Načíta všetky orientačné ceny odznova. Overené ceny a vývoj ostávajú."""
    _search_or_404(search_id)
    if db.get_status(search_id) not in ("queued", "running"):
        db.reset_jobs(search_id, ("ok", "empty", "error"), with_rough=not db.has_exact(search_id))
        db.set_status(search_id, "queued")
        worker.wake.set()
    return jsonify(ok=True)


# ---------- jeden let ----------
def _flight_or_404(flight_id):
    flight = db.get_flight(flight_id)
    if flight is None:
        fail("not_found", status=404)
    return flight, _search_or_404(flight["search_id"])


def _sky_url(params, flight):
    """Skyscanner pre dni a letiská daného letu. Ručne zapísaná cena letiská nemá, berú sa z letu Kiwi."""
    origin = next((x for x in params.get("nearby", []) if x["kiwi"] == flight.get("origin")), params["origin"])
    if not flight.get("out_from") and flight.get("search_id"):
        flight = next((f for f in db.get_flights(flight["search_id"]) if f["source"] == "kiwi" and kiwi.usual(f)
                       and all(f[k] == flight[k] for k in ("dep", "ret", "origin"))), flight)
    return skyscanner.build_url(dict(params, origin=origin), flight["dep"], flight["ret"], flight.get("out_from"), flight.get("out_to"))


@app.get("/api/flights/<int:flight_id>/history")
def history(flight_id):
    f, _ = _flight_or_404(flight_id)
    return jsonify(db.get_history(f["search_id"], f["dep"], f["ret"], f["origin"]))


@app.get("/api/flights/<int:flight_id>/skyscanner")
def open_skyscanner(flight_id):
    flight, row = _flight_or_404(flight_id)
    return redirect(_sky_url(row["params"], flight) or "https://www.skyscanner.sk/")


@app.post("/api/flights/<int:flight_id>/verify")
def verify(flight_id):
    flight, row = _flight_or_404(flight_id)
    direct = bool((request.get_json(silent=True) or {}).get("direct"))  # overuje sa len najlacnejší priamy let
    url = _sky_url(dict(row["params"], kinds="direct") if direct else row["params"], flight)
    if not url:
        fail("no_airport")
    if verifier is None:
        return jsonify(mode="manual", url=url)
    where = [flight[k] for k in ("search_id", "dep", "ret", "origin")]

    def save(flights, partial):
        # Ak v prehľade priamy let nie je, skôr overený priamy ostane.
        only = "direct" if direct else None if any(kiwi.is_direct(f) for f in flights) else "via"
        db.save_flights(*where, "skyscanner", flights, partial=partial, only=only,
                        lowest=None if direct else min((f["price"] for f in flights if kiwi.usual(f)), default=None))
    verifier.add(("search",) + tuple(where), flight["dep"], flight["ret"], url, save)
    return jsonify(mode="window")


def _price():
    price = (request.get_json(silent=True) or {}).get("price")
    if not isinstance(price, (int, float)) or isinstance(price, bool) or not 0 < price < 1000000:
        fail("price")
    return float(price)


@app.post("/api/flights/<int:flight_id>/manual")
def manual(flight_id):
    flight, _ = _flight_or_404(flight_id)
    price = _price()
    db.save_flights(flight["search_id"], flight["dep"], flight["ret"], flight["origin"], "skyscanner", [{"price": price}], manual=True, lowest=price)
    return jsonify(ok=True)


# ---------- obľúbené ----------
def favorite_view(f, states):
    """Doplní, čo treba ukázať: cenu teraz, minule a pri uložení. Porovnáva sa vždy Kiwi s Kiwi."""
    _with_places(f)
    points = [dict(p, value=p["price"] if p["price"] is not None else p["lowest"]) for p in f["prices"]]
    kiwi_points = [p for p in points if p["source"] == "kiwi" and p["value"] is not None]
    sky_points = [p for p in points if p["source"] == "skyscanner" and p["value"] is not None]
    main = kiwi_points or sky_points
    last_kiwi = next((p for p in reversed(points) if p["source"] == "kiwi"), None)
    return dict(f, prices=points, current=main[-1] if main else None, previous=main[-2] if len(main) > 1 else None, first=main[0] if main else None,
                sky=sky_points[-1] if sky_points else None, gone=bool(last_kiwi and last_kiwi["price"] is None),
                past=f["dep"] < date.today().isoformat(), verify=states.get(str(f["id"])))


@app.get("/api/favorites")
def favorites():
    states = verifier.states("favorite", 0) if verifier else {}
    return jsonify([favorite_view(f, states) for f in db.list_favorites()])


@app.post("/api/favorites")
def add_favorite():
    flight, row = _flight_or_404((request.get_json(silent=True) or {}).get("flight") or 0)
    if not flight["out_dep"]:
        fail("bad_request")
    people = ("adults", "children", "infants", "cabin")
    for f in db.list_favorites():
        if kiwi.same_flight(f["flight"], flight) and all(f["params"][k] == row["params"][k] for k in people):
            return jsonify(id=f["id"])
    same_days = [f for f in db.get_flights(flight["search_id"]) if f["source"] == "kiwi" and kiwi.usual(f)
                 and all(f[k] == flight[k] for k in ("dep", "ret", "origin"))]
    lowest = min(same_days, key=lambda f: f["price"], default=None)
    twin = flight if flight["source"] == "kiwi" else next((f for f in same_days if kiwi.same_flight(f, flight)), None)
    prices = []
    if twin or lowest:
        prices.append(((twin or lowest)["fetched_at"], "kiwi", twin and twin["price"], (lowest or twin)["price"], lowest or twin))
    if flight["source"] == "skyscanner":
        prices.append((flight["fetched_at"], "skyscanner", flight["price"], flight["price"], flight))
    return jsonify(id=db.add_favorite(row["params"], flight["dep"], flight["ret"], flight, prices)), 201


def _favorite_or_404(favorite_id):
    f = db.get_favorite(favorite_id)
    if f is None:
        fail("not_found", status=404)
    return _with_places(f)


@app.post("/api/favorites/<int:favorite_id>")
def change_favorite(favorite_id):
    _favorite_or_404(favorite_id)
    data = request.get_json(silent=True) or {}
    note, target = data.get("note", ""), data.get("target")
    if not isinstance(note, str) or len(note) > 200:
        fail("bad_request")
    if target is not None and (not isinstance(target, (int, float)) or isinstance(target, bool) or not 0 < target < 1000000):
        fail("price")
    db.set_favorite(favorite_id, note=note.strip(), target=target)
    return jsonify(ok=True)


@app.delete("/api/favorites/<int:favorite_id>")
def remove_favorite(favorite_id):
    db.delete_favorite(favorite_id)
    return jsonify(ok=True)


@app.post("/api/favorites/check")
def check_all_favorites():
    count = db.queue_favorites(0)
    worker.wake.set()
    return jsonify(count=count)


@app.post("/api/favorites/<int:favorite_id>/check")
def check_favorite(favorite_id):
    f = _favorite_or_404(favorite_id)
    if f["dep"] <= date.today().isoformat():
        fail("departed")
    if f["status"] not in ("queued", "running"):
        db.set_favorite(favorite_id, status="queued")
        worker.wake.set()
    return jsonify(ok=True)


@app.get("/api/favorites/<int:favorite_id>/skyscanner")
def open_favorite(favorite_id):
    f = _favorite_or_404(favorite_id)
    return redirect(_sky_url(f["params"], dict(f["flight"], search_id=None)) or "https://www.skyscanner.sk/")


@app.post("/api/favorites/<int:favorite_id>/verify")
def verify_favorite(favorite_id):
    f = _favorite_or_404(favorite_id)
    url = _sky_url(f["params"], dict(f["flight"], search_id=None))
    if verifier is None:
        return jsonify(mode="manual", url=url)

    def save(flights, partial):
        lowest = min((x for x in flights if kiwi.usual(x)), key=lambda x: x["price"], default=None)
        same = next((x for x in flights if kiwi.same_flight(x, f["flight"])), None)
        db.add_favorite_price(favorite_id, "skyscanner", same and same["price"], lowest and lowest["price"], lowest)
    verifier.add(("favorite", 0, str(favorite_id)), f["dep"], f["ret"], url, save)
    return jsonify(mode="window")


@app.post("/api/favorites/<int:favorite_id>/manual")
def manual_favorite(favorite_id):
    _favorite_or_404(favorite_id)
    price = _price()
    db.add_favorite_price(favorite_id, "skyscanner", price, price, None)
    return jsonify(ok=True)
