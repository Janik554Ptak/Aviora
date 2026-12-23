"""Lokálny server appky. Počúva iba na tomto počítači (127.0.0.1)."""
import os
from datetime import date, timedelta

from flask import Flask, abort, jsonify, make_response, request

import db
import kiwi
import places
import skyscanner

MAX_DAYS = 370
CABINS = ("economy", "premiumeconomy", "business", "first")
SETTINGS = {  # možnosti nastavení, prvá je predvolená
    "theme": ("dark", "light", "system"),
    "lang": ("sk", "en"),
    "sound": ("cabin", "airport", "drop", "bell", "marimba", "harp", "beep", "sonar", "fanfare", "crystal", "none"),
    "volume": (70,) + tuple(range(101)),
}

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
app.json.ensure_ascii = False
worker = kiwi.Worker()
verifier = None  # nastaví sa len v okne na ploche


def start(desktop):
    global verifier
    db.init()
    worker.start()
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
    page = page.replace('<html lang="sk" data-theme="dark">', '<html lang="%s" data-theme="%s">' % (now["lang"], now["theme"]))
    return page.replace("/*SETTINGS*/{}", app.json.dumps(dict(now, desktop=verifier is not None)))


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
    return jsonify(places.find(request.args.get("q", "")))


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


def day_pairs(first, last, nights):
    count = (last - first).days - nights + 1
    return [((first + timedelta(i)).isoformat(), (first + timedelta(i + nights)).isoformat()) for i in range(count)]


def _with_places(row):
    """Staršie hľadania nemajú uložené anglické názvy, preto sa doplnia pri čítaní."""
    for key in ("origin", "dest"):
        row["params"][key] = places.known(row["params"][key]) or row["params"][key]
    return row


@app.get("/api/searches")
def searches():
    best = {}
    for r in db.lowest_by_airports():
        if places.same_city(r["out_to"], r["in_from"]):
            best[r["search_id"]] = min(r["price"], best.get(r["search_id"], r["price"]))
    return jsonify([_with_places(dict(s, best=best.get(s["id"]))) for s in db.list_searches()])


@app.post("/api/searches")
def new_search():
    data = request.get_json(silent=True) or {}
    origin, dest = places.known(data.get("origin")), places.known(data.get("dest"))
    if not origin or not dest:
        fail("pick_dest" if origin else "pick_origin")
    if origin["kiwi"] == dest["kiwi"]:
        fail("same_place")
    nights = _number(data, "nights", 1, 180)
    first, last = _date(data, "date_from"), _date(data, "date_to")
    if first < date.today():
        fail("past")
    pairs = day_pairs(first, last, nights)
    if not pairs:
        fail("too_short", nights)
    if len(pairs) > MAX_DAYS:
        fail("too_long", MAX_DAYS)
    adults, children = _number(data, "adults", 1, 9), _number(data, "children", 0, 8)
    infants = _number(data, "infants", 0, 4)
    if adults + children > 9:
        fail("too_many")
    if infants > adults:
        fail("too_many_infants")
    cabin, stops = data.get("cabin"), data.get("max_stops")
    if cabin not in CABINS:
        fail("bad_request")
    if stops not in (None, 0, 1, 2):
        fail("bad_request")
    params = {"origin": origin, "dest": dest, "nights": nights, "date_from": first.isoformat(), "date_to": last.isoformat(),
              "adults": adults, "children": children, "infants": infants, "cabin": cabin, "max_stops": stops,
              "self_transfer": bool(data.get("self_transfer"))}
    search_id = db.create_search("%s – %s" % (origin["label"], dest["label"]), params, pairs)
    worker.wake.set()
    return jsonify(id=search_id), 201


def _search_or_404(search_id):
    row = db.get_search(search_id)
    if row is None:
        fail("not_found", status=404)
    return _with_places(row)


@app.get("/api/searches/<int:search_id>")
def one_search(search_id):
    row = _search_or_404(search_id)
    row["flights"] = db.get_flights(search_id)
    row["verify"] = verifier.states(search_id) if verifier else {}
    airports = {}
    for f in row["flights"]:
        f["open_jaw"] = not places.same_city(f["out_to"], f["in_from"])
        if f["source"] == "kiwi" and not f["open_jaw"]:
            airports.setdefault(f["dep"], (f["out_from"], f["out_to"]))
    for d in row["days"]:
        d["sky_url"] = skyscanner.build_url(row["params"], d["dep"], d["ret"], *airports.get(d["dep"], (None, None)))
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
        db.reset_days(search_id, ("error",))
        db.set_status(search_id, "queued")
        worker.wake.set()
    return jsonify(ok=True)


@app.post("/api/searches/<int:search_id>/refresh")
def refresh(search_id):
    """Načíta všetky orientačné ceny odznova. Overené ceny a vývoj ostávajú."""
    _search_or_404(search_id)
    if db.get_status(search_id) not in ("queued", "running"):
        db.reset_days(search_id, ("ok", "empty", "error"))
        db.set_status(search_id, "queued")
        worker.wake.set()
    return jsonify(ok=True)


def _day(row, dep):
    day = next((d for d in row["days"] if d["dep"] == dep), None)
    if day is None:
        fail("not_found", status=404)
    return day


@app.get("/api/searches/<int:search_id>/history/<dep>")
def history(search_id, dep):
    return jsonify(db.get_history(search_id, dep))


@app.post("/api/searches/<int:search_id>/verify/<dep>")
def verify(search_id, dep):
    row = _search_or_404(search_id)
    day = _day(row, dep)
    best = next((f for f in db.get_flights(search_id) if f["dep"] == dep and f["source"] == "kiwi"
                 and places.same_city(f["out_to"], f["in_from"])), None)
    url = skyscanner.build_url(row["params"], dep, day["ret"], best and best["out_from"], best and best["out_to"])
    if not url:
        fail("no_airport")
    if verifier is None:
        return jsonify(mode="manual", url=url)
    verifier.add(search_id, dep, day["ret"], url)
    return jsonify(mode="window")


@app.post("/api/searches/<int:search_id>/manual/<dep>")
def manual(search_id, dep):
    row = _search_or_404(search_id)
    day = _day(row, dep)
    price = (request.get_json(silent=True) or {}).get("price")
    if not isinstance(price, (int, float)) or isinstance(price, bool) or not 0 < price < 1000000:
        fail("price")
    db.save_flights(search_id, dep, day["ret"], "skyscanner", [{"price": float(price)}], manual=True)
    return jsonify(ok=True)
