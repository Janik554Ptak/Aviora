"""Lokálny server appky. Počúva iba na tomto počítači (127.0.0.1)."""
import json
import logging
import mimetypes
import os
import re
import secrets
from datetime import date, datetime, timedelta

# Python si druhy súborov číta z registra Windows, čo štart appky zdržalo o tri sekundy a cudzí program ich vie pokaziť.
mimetypes.MimeTypes.read_windows_registry = lambda *a, **k: None
mimetypes.init([])
for _kind, _ending in (("text/javascript", ".js"), ("text/css", ".css"), ("image/svg+xml", ".svg"), ("application/json", ".json")):
    mimetypes.add_type(_kind, _ending)

from flask import Flask, abort, jsonify, make_response, redirect, request
from werkzeug.exceptions import HTTPException

from account import account
from account import sync
from currencies import rates
from database import db
from desktop import sounds, system
from flights import dayprices
from flights import hours
from flights import jaw
from flights import kiwi
from languages import texts
from places import location
from places import places
from flights import skyscanner
from flights import split
from server import accounts
from transport import rides
from updates import news
from updates import updates
from app import net
from app.version import VERSION

MAX_ID = 2147483647
MAX_JOBS = 1500   # požiadaviek na Kiwi v jednom hľadaní, vyše hodiny
REUSE_HOURS = 24  # také čerstvé ceny z predošlého hľadania sa hneď ukážu a potom načítajú znova
SURE_HOURS = 1    # také čerstvé platia aj bez načítania
MAX_DAYS = 400    # tak ďaleko dopredu sa letenky predávajú
MAX_ORIGINS = 3   # toľko miest odletu sa dá porovnať naraz
MAX_ROUTES = 10   # toľko trás sa dá naraz strážiť
MAX_SPREAD = 30   # najväčší rozdiel medzi najkratším a najdlhším pobytom
FLEX = (0, 1, 3)  # o koľko nocí môže byť pobyt kratší alebo dlhší
AROUND = 3        # pri presných dátumoch sa zistia aj ceny toľko dní predtým a potom
NIGHT = timedelta(hours=1), timedelta(hours=4)  # čakanie, do ktorého patrí celý tento čas, je cez noc
START_RECHECK = 30  # po spustení sa skontrolujú obľúbené staršie než toľko minút
VERIFY_CHANGE = .03  # keď sa cena na Kiwi od overenia zmení aspoň o toľko, let sa na Skyscanneri overí znova
DEFAULT_GAP, TYPICAL_GAP = 0.08, 0.13  # o koľko je Skyscanner lacnejší: pri 65 rovnakých letoch vždy aspoň o 8 %, zvyčajne o 13 %
CABINS = ("economy", "premiumeconomy", "business", "first")
SETTINGS = {  # možnosti nastavení, prvá je predvolená (okrem jazyka a meny)
    "theme": ("system", "light", "dark"),
    "window": ("window", "small", "borderless", "fullscreen"),
    "lang": texts.CODES,
    "currency": rates.CODES,
    "sound": tuple(sounds.NOTES) + ("none",),
    "volume": (70,) + tuple(range(101)),
    "background": ("off", "on"),
    "near": ("on", "off"),
    "tray": ("on", "off"),
}
DEFAULTS = {k: options[0] for k, options in SETTINGS.items()}
DEFAULTS.update(lang="en", currency=rates.windows())

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
app = Flask(__name__, static_folder=os.path.join(ROOT, "frontend"), static_url_path="/static")
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
KEY = secrets.token_urlsafe(24)  # pri každom štarte iný, pozná ho iba stránka appky
SAFE = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; connect-src 'self'; "
                               "img-src 'self' https://images.kiwi.com; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cross-Origin-Resource-Policy": "same-origin",
}
app.json.ensure_ascii = False
worker = kiwi.Worker()
calendar = dayprices.DayPrices()
kiwi.painting = calendar.busy
travel = rides.Rides()
verifier = frame = None  # nastaví sa len v okne na ploche
tried = {}  # obľúbený let -> cena na Kiwi, pri ktorej sa naposledy overoval na Skyscanneri
noticed = {}  # kedy sa sledované ceny naposledy kontrolovali pred spustením appky, od toho sa hlásia zmeny
fresh = []  # verzie, ktorých novinky človek ešte nevidel
on_background = lambda on: None  # čo sa má stať po zapnutí stráženia na pozadí


def _readable(kind, row_id):
    """Či sa riadok prijatý z účtu dá ukázať. Pokazený sa zahodí, aby nezhodil celý zoznam."""
    try:
        if kind == "search":
            _with_places(db.get_search(row_id))
            app.json.dumps(search_list([row_id]))
        elif kind == "favorite":
            app.json.dumps(favorite_view(db.get_favorite(row_id), {}))
        else:
            app.json.dumps(route_view(db.get_route(row_id)))
        return True
    except Exception:
        logging.exception("Riadok z účtu sa nedá ukázať")
        return False


def start(desktop=None):
    """desktop: okno appky (desktop.window.Frame), bez neho sa appka pozerá v prehliadači."""
    global verifier, frame, fresh
    net.setup()
    db.init()
    account.drop_unfinished()
    before = db.get_settings().get("version")
    if before != VERSION:
        if before or db.list_searches():  # pri úplne prvom spustení nie je čo oznamovať
            fresh = [n["version"] for n in (news.since(news.saved(), before) if before else news.saved()[:1])]
        db.save_settings({"version": VERSION})
    if before and "lang" not in db.get_settings():  # do verzie 2.0 sa jazyk riadil podľa Windows a kto ho nezmenil, tomu ostane
        db.save_settings({"lang": texts.windows()})
    places.use(settings()["lang"])
    noticed.update((w.get("key", w["id"]), w["checked_at"]) for w in watched())
    db.queue_favorites(START_RECHECK)
    worker.start()
    calendar.start()
    travel.start()
    if cloud.ident is None:
        cloud.start()
    if desktop:
        verifier = skyscanner.Verifier()
        verifier.start()
        frame = desktop
        updates.clean()


def quiet():
    """Nič sa nehľadá ani neoveruje."""
    return not db.searching() and not (verifier and verifier.busy())


@app.before_request
def only_local():
    # Cudzia webová stránka nesmie appku ovládať cez prehliadač.
    if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
        abort(403)
    # Tieto dve adresy iba presmerujú na Skyscanner a otvára ich prehliadač, ktorý kľúč nepozná.
    if request.path.startswith("/api/") and request.endpoint not in ("open_skyscanner", "open_favorite"):
        if not secrets.compare_digest(request.headers.get("X-Letenky", "").encode(), KEY.encode()):
            abort(403)


@app.after_request
def protect(response):
    response.headers.update(SAFE)
    return response


def body():
    """Údaje z požiadavky, vždy ako slovník."""
    data = request.get_json(silent=True)
    if data is None:
        return {}
    if not isinstance(data, dict):
        fail("bad_request")
    return data


def fail(code, *args, status=400):
    """Chyba ide do stránky ako kód, vetu z neho spraví podľa zvoleného jazyka."""
    abort(make_response(jsonify(error=code, args=args), status))


@app.errorhandler(Exception)
def error(e):
    if isinstance(e, HTTPException):
        return e if e.response else (jsonify(error="not_found" if e.code == 404 else "bad_request", args=[]), e.code)
    logging.exception("Chyba pri %s", request.path)
    return jsonify(error="unexpected", args=[type(e).__name__]), 500


def settings():
    saved = db.get_settings()
    return {k: saved[k] if saved.get(k) in options else DEFAULTS[k] for k, options in SETTINGS.items()}


@app.get("/")
def index():
    if frame and not secrets.compare_digest(request.args.get("k", "").encode(), KEY.encode()):
        abort(403)
    # Vzhľad a jazyk sú v stránke hneď, aby pri štarte neblikla v inom.
    with open(os.path.join(app.static_folder, "index.html"), encoding="utf-8") as f:
        page = f.read()
    now, repaired = settings(), bool(db.get_settings().get("repaired"))
    if repaired:  # povie sa to raz
        db.save_settings({"repaired": False})
    page = page.replace('<html lang="sk" data-theme="system">', '<html lang="%s" data-theme="%s" data-window="%s">' % (now["lang"], now["theme"], now["window"] if verifier else "browser"))
    values = dict(now, key=KEY, account=dict(account.view(), sync=cloud.view(), skipped=bool(db.get_settings().get("account_skip"))), desktop=verifier is not None, sounds=SETTINGS["sound"], speed=dict(kiwi.speed(), burst=kiwi.BURST, fast=kiwi.FAST, check=kiwi.CHECK), version=VERSION, fresh=fresh, repaired=repaired, updates=updates.able(), languages=texts.names(), currencies=rates.CODES, rates=rates.saved(), max_jobs=MAX_JOBS, max_origins=MAX_ORIGINS, split_most=split.MOST, split_days=split.TOP + split.MORE, split_each=split.EACH, hours_each=hours.EACH, jaw_each=jaw.EACH, jaw_most=jaw.MOST,
                  countries={kiwi_name: len(places.countries({"kiwi": kiwi_name}, {"type": "airport", "kiwi": "VIE"})) for _, kiwi_name, _ in places.ANYWHERE})
    for mark, data in (("/*SETTINGS*/{}", values), ("/*TEXT*/{}", texts.load(now["lang"]))):
        page = page.replace(mark, app.json.dumps(data).replace("<", "\\u003c"))
    return page


@app.post("/api/settings")
def change_settings():
    data = body()
    for key, value in data.items():
        if key not in SETTINGS or isinstance(value, bool) or value not in SETTINGS[key]:
            fail("bad_request")
    db.save_settings(data)
    if "lang" in data:
        places.use(data["lang"])
    if data.get("near") == "off":
        location.forget()
    if frame and ("tray" in data or "lang" in data):
        frame.tray(settings()["tray"] == "on", texts.load(settings()["lang"]))
    if "background" in data and frame:
        on_background(data["background"] == "on")
    return jsonify(settings())


@app.get("/api/texts")
def page_texts():
    return jsonify(texts.load(settings()["lang"]))


@app.get("/api/rates")
def page_rates():
    return jsonify(rates.current())


@app.get("/api/update")
def update():
    """Je vonku novšia verzia? now=1 sa opýta GitHubu hneď, za prihláseného sa pýta každých päť minút."""
    try:
        version = updates.check(now=request.args.get("now") == "1", often=account.user() is not None)
        return jsonify(version=version, news=news.view(updates.whats_new(), settings()["lang"]) if version else [], **updates.state())
    except (OSError, ValueError):
        fail("update_check", status=502)


@app.get("/api/news")
def whats_new():
    return jsonify(news.view(news.saved(), settings()["lang"]))


@app.get("/api/terms")
def terms():
    """Podmienky a ochrana súkromia. Slovensky a anglicky, v ostatných jazykoch anglicky."""
    with open(os.path.join(ROOT, "docs", "terms.%s.md" % ("sk" if settings()["lang"] == "sk" else "en")), encoding="utf-8") as f:
        lines = [line.strip() for line in f if line.strip()]
    kinds = (("## ", "h4"), ("# ", "h3"), ("- ", "li"))
    return jsonify([next(([tag, line[len(mark):]] for mark, tag in kinds if line.startswith(mark)), ["p", line]) for line in lines])


@app.get("/api/countries")
def countries():
    """Krajiny do profilu v jazyku appky."""
    return jsonify([[code, places.known({"type": "country", "kiwi": code})["label"]] for code in places.COUNTRIES])


@app.post("/api/update")
def start_update():
    if not updates.install(settings()["lang"]):
        fail("not_found", status=404)
    return jsonify(ok=True)


@app.post("/api/window/<action>")
def window_action(action):
    """Ovládanie okna. Stránka nemá k Pythonu iný prístup než cez tieto adresy."""
    if frame is None or action not in ("mode", "theme", "minimize", "maximize", "close", "grab", "drag", "forget"):
        fail("bad_request")
    data = body()
    if action in ("mode", "theme"):
        if data.get("value") not in SETTINGS["window" if action == "mode" else "theme"]:
            fail("bad_request")
        getattr(frame, action)(data["value"])
    elif action == "drag":
        edge, dx, dy = data.get("edge"), data.get("dx"), data.get("dy")
        if edge not in ("", "n", "s", "w", "e", "nw", "ne", "sw", "se") or any(type(v) is not int or abs(v) > 50000 for v in (dx, dy)):
            fail("bad_request")
        frame.drag(edge, dx, dy)
    else:
        getattr(frame, action)()
    return jsonify(ok=True)


@app.post("/api/sound")
def play_sound():
    """Ukážka zvuku v nastaveniach. news: zvuk k správe o cene, ktorú práve ukázala stránka. Keď je vpredu niečo iné, oznámi ju okienko so svojím zvukom."""
    data, now = body(), settings()
    name, volume = data.get("sound", now["sound"]), data.get("volume", now["volume"])
    if name not in SETTINGS["sound"] or type(volume) is not int or volume not in SETTINGS["volume"]:
        fail("bad_request")
    if not (data.get("news") and frame and system.aside()):
        sounds.play(name, volume)
    return jsonify(ok=True)


@app.get("/api/places")
def find_places():
    return jsonify(places.find(request.args.get("q", ""), origin=request.args.get("for") == "origin", you=_you()))


def _you():
    """Kde človek je: mesto z profilu, inak posledný odhad."""
    return account.town() or location.saved() if settings()["near"] == "on" else None


@app.get("/api/near")
def near_you():
    """Letiská v okolí človeka, ponúknu sa v prázdnom poli „Odkiaľ“. Mesto z profilu má prednosť pred odhadom podľa internetu."""
    you = (account.town() or location.current()) if settings()["near"] == "on" else None
    return jsonify(places.near_you(you) if you else [])


@app.get("/api/place")
def one_place():
    """Čerstvé údaje o mieste, ktoré si stránka pamätá z minula."""
    return jsonify(places.known({"type": request.args.get("type"), "kiwi": request.args.get("kiwi")}))


@app.get("/api/nearby")
def nearby_places():
    place = places.known({"type": request.args.get("type"), "kiwi": request.args.get("kiwi")})
    return jsonify(places.nearby(place, _you()) if place else [])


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


def plan_jobs(first, last, nights, nights_to, origins, days=None, rough=True):
    """Požiadavky na Kiwi. Pri viacerých dĺžkach alebo letiskách ide najprv rýchly prechod po dňoch odletu (rough)."""
    jobs, lengths = [], range(nights, nights_to + 1)
    everything = places.listed(origins)
    for i in range((last - first).days - nights + 1):
        dep = first + timedelta(i)
        if days and dep.weekday() not in days:
            continue
        fits = [(dep + timedelta(n)).isoformat() for n in lengths if dep + timedelta(n) <= last]
        if rough and len(lengths) * len(origins) > 1:
            jobs.append((dep.isoformat(), fits[0], fits[-1], everything, 1))
        jobs += [(dep.isoformat(), ret, None, origin, 0) for ret in fits for origin in origins]
    return jobs


def plan_exact(dep, ret, origins, oneway):
    """Presné dátumy: všetky lety v tie dni a potom najnižšie ceny okolitých dní, jedna požiadavka na každý deň odletu."""
    everything = places.listed(origins)
    jobs, near = [(dep.isoformat(), ret.isoformat(), None, o, 0) for o in origins], range(-AROUND, AROUND + 1)
    for out in (dep + timedelta(i) for i in near):
        back = [ret + timedelta(i) for i in near if ret + timedelta(i) > out] if not oneway else [out]
        if out > date.today() and back:
            jobs.append((out.isoformat(), back[0].isoformat(), back[-1].isoformat(), everything, 3))
    return jobs


def _with_places(row):
    """Staršie hľadania nemajú uložené všetky údaje o miestach, preto sa doplnia pri čítaní."""
    p = row["params"]
    for key in ("origin", "dest"):
        p[key] = places.known(p[key]) or p[key]
    p.setdefault("nights_to", p["nights"])
    p.setdefault("oneway", False)
    p.setdefault("days", [])
    p.setdefault("exact", False)
    p.setdefault("flex", 0)
    p.setdefault("stay", p["nights"])
    p.setdefault("bags", [])
    p["nearby"] = [places.known(x) or x for x in p.get("nearby", [])]
    p.setdefault("child_ages", [8] * p["children"])
    p.setdefault("home", None)
    p.setdefault("split", 0)
    p.setdefault("hours", False)
    p.setdefault("jaw", "")
    p["back_from"] = [places.known(x) or x for x in p.get("back_from", [])]
    p["kinds"] = kiwi.kinds(p)
    return row


def price_gap():
    """O koľko býva Skyscanner lacnejší: opatrný odhad (na strop ceny), zvyčajný rozdiel a rozdiely pri jednotlivých aerolinkách."""
    pairs = db.price_pairs()
    gaps, airlines = sorted(1 - r["sky"] / r["kiwi"] for r in pairs), [[r["airlines"], 1 - r["sky"] / r["kiwi"]] for r in pairs if r["airlines"]]
    if len(gaps) < 5:
        return {"safe": DEFAULT_GAP, "typical": TYPICAL_GAP, "airlines": airlines}
    return {"airlines": airlines, "safe": max(0, min(.25, gaps[len(gaps) // 10])), "typical": max(0, min(.35, gaps[len(gaps) // 2]))}


def search_list(only=None):
    """Hľadania s najnižšou cenou. only: čísla hľadaní, o ktoré ide, aby sa zbytočne nerátali všetky."""
    best, today = {}, db.today()
    for r in db.lowest_by_airports(only):
        if kiwi.usual(dict(r)):
            best[r["search_id"]] = min(r["price"], best.get(r["search_id"], r["price"]))
    found = [_with_places(dict(s, best=best.get(s["id"]), past=_all_past(s))) for s in db.list_searches() if only is None or s["id"] in only]
    for s in found:
        if s["params"]["home"] and s["best"] is not None:  # rovnaká suma, akú ukážu výsledky
            flights = [f for f in db.get_flights(s["id"]) if f["dep"] >= today and kiwi.usual(f)]
            costs = ride_costs(s["params"], flights, look=False)["prices"]
            s["best"] = min((f["price"] + costs[f["id"]][0] for f in flights), default=s["best"])
    return found


@app.get("/api/searches")
def searches():
    return jsonify(search_list())


def _trip(data):
    """Skontrolované zadanie cesty bez dátumov, spoločné pre hľadanie aj kalendár."""
    origin, dest = places.known(data.get("origin")), places.known(data.get("dest"))
    if not origin or not dest or origin["type"] == "anywhere":
        fail("pick_origin" if not origin or origin["type"] == "anywhere" else "pick_dest")
    nearby = data.get("nearby") or []
    nearby = [places.known(x) for x in nearby] if isinstance(nearby, list) else [None]
    if None in nearby or any(x["type"] not in ("airport", "city") for x in nearby):
        fail("bad_request")
    if len(nearby) >= MAX_ORIGINS:
        fail("origins", MAX_ORIGINS)
    nearby = [x for i, x in enumerate(nearby) if not any(places.overlap(x, y) for y in [origin] + nearby[:i])]  # Stansted je už v Londýne
    if any(places.overlap(x, dest) for x in [origin] + nearby):
        fail("same_place")
    oneway, days = bool(data.get("oneway")), data.get("days") or []
    if not isinstance(days, list) or any(type(d) is not int or not 0 <= d <= 6 for d in days):
        fail("bad_request")
    nights = 0 if oneway else _number(data, "nights", 1, 180)
    nights_to = nights if oneway or data.get("nights_to") is None else _number(data, "nights_to", 1, 180)
    if nights_to < nights or nights_to - nights > MAX_SPREAD:
        fail("spread", MAX_SPREAD)
    stay, flex, bags = nights, 0 if oneway else data.get("flex") or 0, data.get("bags") or []
    if type(flex) is not int or flex not in FLEX or not isinstance(bags, list) or any(not isinstance(b, str) or b not in kiwi.BAGS for b in bags):
        fail("bad_request")
    if flex:
        nights, nights_to = max(1, stay - flex), min(180, stay + flex)
    adults, children = _number(data, "adults", 1, 9), _number(data, "children", 0, 8)
    infants = _number(data, "infants", 0, 4)
    if adults + children > 9:
        fail("too_many")
    if infants > adults:
        fail("too_many_infants")
    ages = data.get("child_ages") or [8] * children
    if not isinstance(ages, list) or len(ages) != children or any(type(a) is not int or not 2 <= a <= 11 for a in ages):
        fail("bad_request")
    apart = data.get("split") or 0
    if type(apart) is not int or apart not in split.HOURS:
        fail("bad_request")
    if apart and adults > 1 and dest["type"] != "anywhere" and adults + children + infants > split.MOST:
        fail("split_max", split.MOST)
    mode, back = _jaw(data, dest, [origin] + nearby, oneway)
    cabin, stops = data.get("cabin"), data.get("max_stops")
    if cabin not in CABINS:
        fail("bad_request")
    wanted = data.get("kinds") or kiwi.kinds(data)
    if stops not in (None, 0, 1, 2) or wanted not in ("direct", "via", "both"):
        fail("bad_request")
    return {"origin": origin, "dest": dest, "nearby": nearby, "oneway": oneway, "days": sorted(set(days)) if len(set(days)) < 7 else [], "nights": nights, "nights_to": nights_to, "stay": stay, "flex": flex, "bags": sorted(set(bags)),
            "adults": adults, "children": children, "infants": infants, "child_ages": ages, "cabin": cabin, "kinds": wanted,
            "max_stops": 0 if wanted == "direct" else stops or None, "self_transfer": bool(data.get("self_transfer")), "hours": bool(data.get("hours")), "split": apart, "jaw": mode, "back_from": back}


def _jaw(data, dest, homes, oneway):
    """Či a ako sa majú hľadať rozbité lety a z ktorých ďalších miest sa smie letieť späť."""
    mode, back = data.get("jaw") or "", data.get("back_from") or []
    if not isinstance(mode, str) or mode not in jaw.MODES or not isinstance(back, list) or len(back) > jaw.MOST:
        fail("bad_request")
    if not mode or oneway or dest["type"] == "anywhere":
        return "", []
    back = [places.known(x) for x in back]
    if None in back or any(x["type"] not in ("airport", "city") for x in back):
        fail("bad_request")
    codes = lambda x: places.codes_of(x["kiwi"])
    if any(codes(x) & codes(h) for x in back for h in homes):
        fail("same_place")
    back = [x for i, x in enumerate(back) if not any(codes(x) <= codes(y) for y in [dest] + back[:i])]  # Haneda je už v Tokiu
    params = {"origin": homes[0], "nearby": homes[1:], "dest": dest, "back_from": back}
    if not jaw.possible(params):
        fail("jaw_need")
    return mode if jaw.elsewhere(params) else "save", back  # bez ďalšieho mesta v cieli sa rozbitý let oplatí, iba keď ušetrí


def _home(value):
    """Mesto, z ktorého človek vyráža na letisko. None: cesta sa nepočíta."""
    if value is None:
        return None
    label, lat, lon = (value.get(k) for k in ("label", "lat", "lon")) if isinstance(value, dict) else (None, None, None)
    if not isinstance(label, str) or not 0 < len(label.strip()) <= 80 or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in (lat, lon)) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        fail("home")
    return {"label": label.strip(), "lat": round(lat, 2), "lon": round(lon, 2)}


def _origin_of(params):
    """Funkcia, ktorá k letu povie najväčšie letisko jeho miesta odletu."""
    biggest = {p["kiwi"]: places.main_airport(p["kiwi"]) for p in [params["origin"]] + params["nearby"]}
    return lambda f: biggest.get(f.get("origin")) or biggest[params["origin"]["kiwi"]]


def ride_costs(params, flights, look=True):
    """Cena cesty na letisko a späť ku každému letu."""
    group = (lambda f: f["id"]) if params["exact"] else (lambda f: f["out_to"]) if kiwi.places_search(params) else (lambda f: f["dep"])
    return travel.view(flights, params["home"], params["oneway"], params["adults"] + params["children"], _origin_of(params), group, look)


@app.get("/api/towns")
def towns():
    """Mestá do poľa „Odkiaľ vyrážaš“ a do profilu."""
    try:
        found = rides.towns(request.args.get("q", ""), settings()["lang"])
    except (OSError, ValueError):
        fail("offline", status=502)
    land = lambda code: (places.known({"type": "country", "kiwi": code}) or {"label": ""})["label"]
    return jsonify([{"label": t["label"], "country": ", ".join(filter(None, (land(t["country"]), t["region"]))), "code": t["country"], "lat": t["lat"], "lon": t["lon"]} for t in found])


@app.post("/api/searches/<int(max=2147483647):search_id>/home")
def search_home(search_id):
    """Zapne alebo vypne cestu na letisko pri hotovom hľadaní."""
    _search_or_404(search_id)
    db.set_home(search_id, _home(body().get("home")))
    return jsonify(ok=True)


@app.get("/api/flights/<int(max=2147483647):flight_id>/rides")
def flight_rides(flight_id):
    """Spoje na letisko a späť pre jeden let."""
    flight, row = _flight_or_404(flight_id)
    p = row["params"]
    if not p["home"]:
        fail("bad_request")
    return jsonify(travel.details(flight, p["home"], p["oneway"], p["adults"] + p["children"], _origin_of(p)(flight)))


@app.post("/api/searches")
def new_search():
    data = body()
    exact = bool(data.get("exact"))
    if exact:  # počet nocí určujú dátumy
        try:
            nights = (date.fromisoformat(data["date_to"]) - date.fromisoformat(data["date_from"])).days
        except (KeyError, TypeError, ValueError):
            nights = 1  # chýbajúce dátumy sa ohlásia nižšie
        data.update(nights=nights, nights_to=None, flex=0, days=[])
    params = _trip(data)
    first, last = _date(data, "date_from"), _date(data, "date_to")
    if exact and params["oneway"]:
        last = first
    if first < date.today():
        fail("past")
    if (last - date.today()).days > MAX_DAYS:
        fail("too_far")
    origins = [x["kiwi"] for x in [params["origin"]] + params["nearby"]]
    jobs = plan_exact(first, last, origins, params["oneway"]) if exact else plan_jobs(first, last, params["nights"], params["nights_to"], origins, params["days"], rough=not params["flex"])
    if jobs and kiwi.places_search(params):  # Kamkoľvek ide po krajinách, nie po dňoch
        jobs = [(first.isoformat(), last.isoformat(), None, country, 2) for country in places.countries(params["dest"], params["origin"])]
    if not jobs:
        fail("too_short", params["nights"])
    if len(jobs) > MAX_JOBS:
        fail("too_long", len(jobs), MAX_JOBS)
    params.update(date_from=first.isoformat(), date_to=last.isoformat(), jobs=len(jobs), exact=exact, home=_home(data.get("home")))
    search_id = db.create_search("%s – %s" % (params["origin"]["label"], params["dest"]["label"]), params, jobs)
    if jaw.wanted(params):
        db.add_jaw_jobs(search_id, places.listed(origins))
    if not kiwi.places_search(params) and not exact:  # presné dátumy chcú viac letov, než má bežné hľadanie
        db.add_checks(search_id)
        trip = lambda p: dayprices.trip_key(p)[1:]  # miesto odletu má každý termín svoje
        older = [s["id"] for s in map(_with_places, db.list_searches()) if s["id"] != search_id and trip(s["params"]) == trip(params)]
        if hours.wanted(params):
            db.add_checks(search_id, 5)
        db.reuse(search_id, older, *((datetime.now() - timedelta(hours=h)).isoformat() for h in (min(SURE_HOURS, REUSE_HOURS), REUSE_HOURS)))
    calendar.stop()
    db.go_first(search_id)
    worker.wake.set()
    return jsonify(id=search_id), 201


@app.post("/api/calendar")
def calendar_prices():
    """Ceny pre dva zobrazené mesiace. Kalendár sa pýta opakovane, kým niečo chýba. back je už zvolený deň odletu, vyberá sa návrat. open False: kalendár je ešte zavretý, ceny sa chystajú vopred."""
    data = body()
    first, last = _date(data, "from"), _date(data, "to")
    if not 0 <= (last - first).days <= 62:
        fail("bad_request")
    return jsonify(calendar.view(_trip(data), first, last, _date(data, "back") if data.get("back") else None, light=bool(data.get("exact")), open=data.get("open") is not False))


def _search_or_404(search_id):
    row = db.get_search(search_id)
    if row is None:
        fail("not_found", status=404)
    return _with_places(row)


@app.get("/api/searches/<int(max=2147483647):search_id>")
def one_search(search_id):
    row = _search_or_404(search_id)
    row["flights"] = [f for f in db.get_flights(search_id) if f["dep"] >= date.today().isoformat()]  # čo už odletelo, sa neukazuje
    row["past"] = _all_past(row)
    if kiwi.places_search(row["params"]):
        row["places"] = {code: places.of_airport(code) for code in {f["out_to"] for f in row["flights"]}}
    if row["params"]["home"] and not row["past"]:
        row["rides"] = ride_costs(row["params"], row["flights"])
    row["around"] = db.get_around(search_id) if row["params"]["exact"] else []
    row["more"] = any((row["params"].get("more") or {}).values())
    row["splits"] = split_view(row)
    row["jaws"] = jaw_view(row)
    row["verify"] = verifier.states("search", search_id) if verifier else {}
    row["watch"] = next((r["id"] for r in db.list_routes() if route_key(r["params"]) == route_key(row["params"])), None)
    row["gap"] = price_gap()
    first = row["total"] - row["done"] - row["check_left"]
    row["left"] = kiwi.time_left(first, row["params"]["cabin"])  # druhá kontrola má vlastný čas
    later = split.questions(len({d["dep"] for d in row["days"]})) if split.wanted(row["params"]) and not row["splits"] else 0  # po druhej kontrole sa ešte skúsi rozdeliť skupinu
    checks = (row["check_left"] - row["hours_left"] - row["jaw_left"]) * kiwi.CHECK + row["hours_left"] * hours.each(row["params"]) + row["jaw_left"] * jaw.each(row["params"])
    row["check_left_s"] = kiwi.time_left(first + checks + later, row["params"]["cabin"]) - row["left"]
    row["trouble"] = kiwi.trouble() if row["status"] == "running" else None
    row["rough_left_s"] = kiwi.time_left(row["rough_left"], row["params"]["cabin"])
    for f in row["flights"]:
        f["open_jaw"] = not kiwi.usual(f)
    return jsonify(row)


def split_view(row):
    """Rozdelenia skupiny. Čo čaká, sa ukáže, iba kým hľadanie beží alebo sa práve skúša."""
    p, out = row["params"], []
    if not split.wanted(p):
        return out
    states = verifier.states("split", row["id"]) if verifier else {}
    for s in db.get_splits(row["id"]):
        key = (s["dep"], s["ret"], s["origin"])
        busy = (row["id"], key) in split.active
        if s["dep"] < db.today() or s["status"] == "pending" and row["status"] not in ("queued", "running") and not busy:
            continue
        for i, part in enumerate(s["parts"]):
            part["verify"] = states.get("|".join(key + (str(i),)))
            part["sky_url"] = _part_url(p, s, part)
            if not str(part["flight"].get("url")).startswith("https://"):
                part["flight"]["url"] = None
        out.append(dict(s, status="pending" if busy else s["status"]))
    known = {(s["dep"], s["ret"], s["origin"]) for s in out}
    return out + [dict(zip(("dep", "ret", "origin"), key), status="pending", parts=[]) for number, key in list(split.active) if number == row["id"] and key not in known]


def _part_url(params, s, part):
    """Skyscanner pre jednu časť skupiny."""
    return _sky_url(dict(params, **{k: part[k] for k in ("adults", "children", "infants", "child_ages")}), dict(part["flight"], dep=s["dep"], ret=s["ret"], origin=s["origin"], search_id=None))


def _split_key():
    data = body()
    key = tuple(data.get(k) for k in ("dep", "ret", "origin"))
    if any(not isinstance(k, str) for k in key):
        fail("bad_request")
    return key


@app.post("/api/searches/<int(max=2147483647):search_id>/split")
def split_day(search_id):
    """Skúsi rozdeliť skupinu v dňoch, na ktoré človek klikol."""
    params = _search_or_404(search_id)["params"]
    if not split.wanted(params):
        fail("bad_request")
    split.now(search_id, params, _split_key())
    return jsonify(ok=True)


@app.post("/api/searches/<int(max=2147483647):search_id>/split/verify")
def verify_split(search_id):
    """Každú časť rozdelenej skupiny overí na Skyscanneri zvlášť."""
    row, key = _search_or_404(search_id), _split_key()
    found = next((s for s in split_view(row) if (s["dep"], s["ret"], s["origin"]) == key and s["parts"]), None)
    if found is None or verifier is None:
        fail("not_found", status=404)

    def save(number, part):
        def store(flights, partial):
            same = next((f for f in flights if kiwi.same_flight(f, part["flight"])), None)
            db.save_split_sky(search_id, key, number, {"price": same and same["price"], "at": db.now()})
        return store
    for i, part in enumerate(found["parts"]):
        if part["sky_url"]:
            verifier.add(("split", search_id) + key + (str(i),), key[0], _back(row["params"], key[1]), part["sky_url"], save(i, part))
    return jsonify(ok=True)


# ---------- rozbité lety ----------
def _city(code):
    """Meno mesta bez kódu letiska."""
    place = places.of_airport(code)
    return re.sub(r" \([A-Z]{3}\)$", "", place["label"]) if place else code


def jaw_view(row):
    """Rozbité lety aj s menami miest, stavom overenia a odkazom na Skyscanner. flight a sky sú z databázy alebo z účtu, preto sa odkazy kontrolujú."""
    p, out = row["params"], []
    if not jaw.wanted(p):
        return out
    states = verifier.states("jaw", row["id"]) if verifier else {}
    for j in db.get_jaws(row["id"]):
        if j["dep"] < db.today():
            continue
        for f in filter(None, (j["flight"], (j["sky"] or {}).get("flight"))):
            if not str(f.get("url")).startswith("https://"):
                f["url"] = None
        j.pop("search_id")
        out.append(dict(j, cities=[_city(j["flight"][k]) for k in ("out_from", "out_to", "in_from", "in_to")], sky_url=skyscanner.build_jaw_url(p, j["dep"], j["ret"], j["flight"]),
                        verify=states.get("|".join((j["dep"], j["ret"], j["route"])))))
    if p["home"] and out:
        costs = ride_costs(p, [dict(_shown(j), id=j["id"], dep=j["dep"], origin=j["origin"]) for j in out], look=False)["prices"]
        for j in out:
            j["ride"] = costs[j["id"]]
    return out


def _shown(j):
    """Let, ktorý vidno na karte: overený zo Skyscannera, inak ten z Kiwi."""
    flight = (j["sky"] or {}).get("flight") or {}
    return flight if flight.get("out_from") and flight.get("in_to") else j["flight"]


def _jaw_or_404(jaw_id):
    found = db.get_jaw(jaw_id)
    if found is None:
        fail("not_found", status=404)
    return found, _search_or_404(found["search_id"])


@app.post("/api/jaws/<int(max=2147483647):jaw_id>/verify")
def verify_jaw(jaw_id):
    """Overí rozbitý let na Skyscanneri. Najlacnejší bežný let toho dňa sa overí s ním, inak by sa porovnávala cena z Kiwi s cenou zo Skyscannera."""
    j, row = _jaw_or_404(jaw_id)
    if verifier is None:
        fail("not_found", status=404)
    p, where = row["params"], (j["dep"], j["ret"], j["route"])

    def save(flights, partial):
        flights = [f for f in flights if not f.get("in_from") or jaw.route(f) == j["route"]]
        if not flights:
            raise skyscanner.VerifyError("empty")
        best = dict(min(flights, key=kiwi.order), **_bags(p))
        db.save_jaw_sky(row["id"], *where, {"price": best["price"], "at": db.now(), "partial": bool(partial), "flight": {k: best.get(k) for k in ("price",) + db.FLIGHT_COLS}})
    verifier.add(("jaw", row["id"]) + where, j["dep"], j["ret"], skyscanner.build_jaw_url(p, j["dep"], j["ret"], j["flight"]), save)
    same_day = [f for f in db.get_flights(row["id"]) if f["dep"] == j["dep"]]
    normal = next((f for f in same_day if f["source"] == "kiwi" and kiwi.counts(p, f)), None)
    if normal:
        checked = [f for f in same_day if f["source"] == "skyscanner" and all(f[k] == normal[k] for k in ("ret", "origin"))]
        if not checked or p["kinds"] == "both" and all(kiwi.is_direct(f) for f in checked):  # overený iba priamy let nemusí byť najlacnejší
            _verify_flight(normal, p)
    return jsonify(ok=True)


def _all_past(row):
    """Či už prešiel posledný deň, v ktorom sa dalo odletieť."""
    p = row["params"]
    return (date.fromisoformat(p["date_to"]) - timedelta(p["nights"])).isoformat() <= db.today()


@app.delete("/api/searches/<int(max=2147483647):search_id>")
def remove_search(search_id):
    db.delete_search(search_id)
    return jsonify(ok=True)


@app.post("/api/searches/<int(max=2147483647):search_id>/stop")
def stop(search_id):
    db.set_status(search_id, "stopped", only_from=("queued", "running"))
    return jsonify(ok=True)


@app.post("/api/searches/<int(max=2147483647):search_id>/first")
def first(search_id):
    """Čakajúce hľadanie predbehne ostatné."""
    if db.get_status(search_id) == "queued":
        db.go_first(search_id)
        worker.wake.set()
    return jsonify(ok=True)


@app.post("/api/searches/<int(max=2147483647):search_id>/continue")
def resume(search_id):
    """Dokončí chýbajúce termíny."""
    if _all_past(_search_or_404(search_id)):
        fail("all_past")
    if db.get_status(search_id) not in ("queued", "running"):
        db.reset_jobs(search_id, ("error",))
        db.set_status(search_id, "queued")
        db.go_first(search_id)
        worker.wake.set()
    return jsonify(ok=True)


@app.post("/api/searches/<int(max=2147483647):search_id>/refresh")
def refresh(search_id):
    """Načíta všetky orientačné ceny odznova. Overené ceny a vývoj ostávajú."""
    if _all_past(_search_or_404(search_id)):
        fail("all_past")
    if db.get_status(search_id) not in ("queued", "running"):
        db.drop_splits(search_id)
        db.reset_jobs(search_id, ("ok", "empty", "error"), with_rough=not db.has_exact(search_id))
        db.set_status(search_id, "queued")
        db.go_first(search_id)
        worker.wake.set()
    return jsonify(ok=True)


@app.post("/api/searches/<int(max=2147483647):search_id>/more")
def more_flights(search_id):
    """Ďalšie, drahšie lety pre presné dátumy."""
    p = _search_or_404(search_id)["params"]
    if not p["exact"] or kiwi.places_search(p) or p["date_from"] <= db.today():
        fail("bad_request")
    before, kiwi.how.later = getattr(kiwi.how, "later", False), True  # prázdna odpoveď tu znamená koniec
    try:
        for origin, price in (p.get("more") or {}).items():
            if price:
                found, after = kiwi.fetch_all(p, origin, p["date_from"], p["date_to"], start=price, pages=2)
                known = [f for f in db.get_flights(search_id) if f["source"] == "kiwi" and f["origin"] == origin]
                db.add_flights(search_id, p["date_from"], p["date_to"], origin, [f for f in found if not any(kiwi.same_flight(f, x) for x in known)])
                db.set_more(search_id, origin, after)
    except kiwi.KiwiError as e:
        fail(str(e), status=502)
    finally:
        kiwi.how.later = before
    return jsonify(ok=True)


# ---------- jeden let ----------
def _flight_or_404(flight_id):
    flight = db.get_flight(flight_id)
    if flight is None:
        fail("not_found", status=404)
    return flight, _search_or_404(flight["search_id"])


def _back(params, ret):
    """Deň návratu pre Skyscanner. Pri ceste iba tam návrat nie je."""
    return None if params.get("oneway") else ret


def _sky_url(params, flight):
    """Skyscanner pre dni a letiská daného letu. Ručne zapísaná cena letiská nemá, berú sa z letu Kiwi."""
    origin = next((x for x in params.get("nearby", []) if x["kiwi"] == flight.get("origin")), params["origin"])
    if not flight.get("out_from") and flight.get("search_id"):
        flight = next((f for f in db.get_flights(flight["search_id"]) if f["source"] == "kiwi" and kiwi.usual(f)
                       and all(f[k] == flight[k] for k in ("dep", "ret", "origin"))), flight)
    return skyscanner.build_url(dict(params, origin=origin), flight["dep"], flight["ret"], flight.get("out_from"), flight.get("out_to"))


def _any_url(params, flight):
    """Ako _sky_url, rozbitý let dostane hľadanie s viacerými mestami."""
    return _sky_url(params, flight) if kiwi.usual(flight) else skyscanner.build_jaw_url(params, flight["dep"], flight["ret"], flight)


def _bags(params):
    """Koľko batožiny je v cene zo Skyscannera, keď sa overuje s jeho filtrom batožiny."""
    people = params["adults"] + params["children"]
    return {bag + "_bags": people for bag in params["bags"]}


@app.get("/api/flights/<int(max=2147483647):flight_id>/history")
def history(flight_id):
    f, _ = _flight_or_404(flight_id)
    return jsonify(db.get_history(f["search_id"], f["dep"], f["ret"], f["origin"]))


@app.get("/api/flights/<int(max=2147483647):flight_id>/skyscanner")
def open_skyscanner(flight_id):
    flight, row = _flight_or_404(flight_id)
    return redirect(_any_url(row["params"], flight) or "https://www.skyscanner.sk/")


@app.post("/api/flights/<int(max=2147483647):flight_id>/verify")
def verify(flight_id):
    flight, row = _flight_or_404(flight_id)
    if kiwi.places_search(row["params"]):
        fail("bad_request")
    direct = bool(body().get("direct"))  # overuje sa len najlacnejší priamy let
    url = _sky_url(dict(row["params"], kinds="direct") if direct else row["params"], flight)
    if not url:
        fail("no_airport")
    if verifier is None:
        return jsonify(mode="manual", url=url)
    _verify_flight(flight, row["params"], direct)
    return jsonify(mode="window")


def _verify_flight(flight, params, direct=False):
    """Zaradí na overenie termín, do ktorého let patrí. direct: iba priame lety."""
    where, url = [flight[k] for k in ("search_id", "dep", "ret", "origin")], _sky_url(dict(params, kinds="direct") if direct else params, flight)
    if not url:
        return

    def save(flights, partial):
        # Ak v prehľade priamy let nie je, skôr overený priamy ostane.
        only = "direct" if direct else None if any(kiwi.is_direct(f) for f in flights) else "via"
        flights = [dict(f, **_bags(params)) for f in flights]
        db.save_flights(*where, "skyscanner", flights, partial=partial, only=only,
                        lowest=None if direct else min((f["price"] for f in flights if kiwi.usual(f)), default=None))
    verifier.add(("search",) + tuple(where), flight["dep"], _back(params, flight["ret"]), url, save)


def _price(key="price"):
    price = body().get(key)
    if not isinstance(price, (int, float)) or isinstance(price, bool) or not 0 < price < 1000000:
        fail("price")
    return float(price)


@app.post("/api/flights/<int(max=2147483647):flight_id>/manual")
def manual(flight_id):
    flight, _ = _flight_or_404(flight_id)
    price = _price()
    db.save_flights(flight["search_id"], flight["dep"], flight["ret"], flight["origin"], "skyscanner", [{"price": price}], manual=True, lowest=price)
    return jsonify(ok=True)


# ---------- obľúbené ----------
def favorite_view(f, states):
    """Doplní, čo treba ukázať. Hlavná cena letu je overená zo Skyscannera (sky), bez overenia tá z Kiwi (current).
    Porovnáva sa vždy cena s minulou z toho istého miesta. kiwi_change: o koľko sa od overenia pohlo Kiwi."""
    _with_places(f)
    points = [dict(p, value=p["price"] if p["price"] is not None else p["lowest"]) for p in f["prices"]]
    kiwi_points = [p for p in points if p["source"] == "kiwi" and p["value"] is not None]
    sky_points = [p for p in points if p["source"] == "skyscanner" and p["value"] is not None]
    main = kiwi_points or sky_points
    f["bags"], f["place"], f["way"] = _bags_of(f), _city_of(f), {side: _way_of(f["flight"], side) for side in ("out", "in")}
    last_kiwi = next((p for p in reversed(points) if p["source"] == "kiwi"), None)
    then, change = None, 0
    if sky_points and kiwi_points:
        then = ([p for p in points[:points.index(sky_points[-1])] if p in kiwi_points] or kiwi_points[:1])[-1]["value"]
        change = round(kiwi_points[-1]["value"] - then)
    hit = bool(change and abs(change) >= VERIFY_CHANGE * then and f["dep"] > db.today() and tried.get(f["id"]) != round(main[-1]["value"]))
    return dict(f, open_jaw=not kiwi.usual(f["flight"]), prices=points, sky_previous=sky_points[-2] if len(sky_points) > 1 else None, kiwi_change=change, hit=hit, current=main[-1] if main else None, previous=main[-2] if len(main) > 1 else None, first=main[0] if main else None,
                sky=sky_points[-1] if sky_points else None, gone=bool(last_kiwi and last_kiwi["price"] is None),
                past=f["dep"] < date.today().isoformat(), verify=states.get(str(f["id"])))


def _bags_of(f):
    """Koľko kusov každej batožiny je v cene obľúbeného letu. Skyscanner to nepíše, preto to povie Kiwi alebo zadanie, s ktorým sa hľadalo. None: nevie sa."""
    p, asked = f["params"], _bags(f["params"])
    told = [f["flight"]] + [x["lowest_flight"] for x in reversed(f["prices"]) if x["source"] == "kiwi" and x["lowest_flight"] and kiwi.same_flight(x["lowest_flight"], f["flight"])]
    return dict({bag: asked.get(bag + "_bags", next((x[bag + "_bags"] for x in told if x.get(bag + "_bags") is not None), None)) for bag in kiwi.BAGS}, people=p["adults"] + p["children"])


SEGMENT = {"from": "[A-Z]{3}", "to": "[A-Z]{3}", "dep": r"\d{4}-\d\d-\d\dT\d\d:\d\d", "arr": r"\d{4}-\d\d-\d\dT\d\d:\d\d"}  # čo musí mať každý let cesty a v akom tvare


def _way_of(flight, side):
    """Kde a ako dlho sa cestou stojí (stops) a lety, z ktorých sa skladá (path). Kým ich Kiwi nepovie, path je None a pozná sa nanajvýš letisko prestupu. Priama cesta: None."""
    if not flight.get(side + "_stops"):
        return None

    def city(code, other=None):
        place = places.of_airport(code)
        return place["label"].removesuffix(" (%s)" % place["kiwi"]) if place else other or code
    path, text = flight.get(side + "_path"), lambda v: v if isinstance(v, str) else None
    if not isinstance(path, list) or len(path) < 2 or not all(isinstance(s, dict) and all(re.fullmatch(form, text(s.get(k)) or "") for k, form in SEGMENT.items()) for s in path):
        return {"path": None, "stops": [{"city": city(code), "wait": None} for code in (flight.get(side + "_via") or "").split(", ") if code]}
    end = lambda s, k: {"code": s[k], "city": city(s[k], text(s.get(k + "_city"))), "name": text(s.get(k + "_name"))}
    path = [{"from": end(s, "from"), "to": end(s, "to"), "dep": s["dep"], "arr": s["arr"], "min": s["min"] if type(s.get("min")) is int else None, "airline": text(s.get("airline")), "number": text(s.get("number"))} for s in path]
    stops = []
    for a, b in zip(path, path[1:]):
        lands, leaves = datetime.fromisoformat(a["arr"]), datetime.fromisoformat(b["dep"])
        nights = [lands.replace(hour=0, minute=0) + timedelta(n) for n in range((leaves - lands).days + 2)]
        stops.append({"city": a["to"]["city"], "wait": max(0, round((leaves - lands).total_seconds() / 60)), "night": any(lands <= n + NIGHT[0] and n + NIGHT[1] <= leaves for n in nights), "move": a["to"]["code"] != b["from"]["code"]})
    if len(stops) == 1 and flight.get(side + "_min") and all(s["min"] for s in path):  # v noci, keď sa posúvajú hodiny, je z miestnych časov o hodinu vedľa
        exact = flight[side + "_min"] - sum(s["min"] for s in path)
        stops[0]["wait"] = exact if abs(exact - stops[0]["wait"]) <= 60 and exact > 0 else stops[0]["wait"]
    return {"path": path, "stops": stops}


def _city_of(f):
    """Mesto, kam obľúbený let letí, a jeho krajina. Podľa letiska príletu, preto let uložený pod „Osaka“ aj pod „Osaka Kansai (KIX)“ patrí k tomu istému mestu."""
    dest = f["params"]["dest"]
    city = places.of_airport(f["flight"].get("out_to")) or places.of_airport(places.main_airport(dest["kiwi"])) or dict(dest, country="")
    return {"key": city["kiwi"], "label": city["label"].removesuffix(" (%s)" % city["kiwi"]), "country": city["country"]}


@app.get("/api/favorites")
def favorites():
    states = verifier.states("favorite", 0) if verifier else {}
    return jsonify([favorite_view(f, states) for f in db.list_favorites()])


@app.post("/api/favorites")
def add_favorite():
    data = body()
    wanted = data.get("jaw", data.get("flight"))
    if type(wanted) is not int or not 0 < wanted <= MAX_ID:
        fail("bad_request")
    if "jaw" in data:
        return _add_jaw(wanted)
    flight, row = _flight_or_404(wanted)
    if not flight["out_dep"]:
        fail("bad_request")
    if kiwi.places_search(row["params"]):  # sleduje sa let na konkrétne miesto
        row["params"]["dest"] = places.of_airport(flight["out_to"]) or fail("bad_request")
    saved = _saved(flight, row["params"])
    if saved:
        return jsonify(id=saved)
    # Rozbitý let sa porovnáva iba s letmi medzi tými istými mestami.
    alike = (lambda f: kiwi.counts(row["params"], f) and places.same_city(f["out_to"], flight["out_to"])) if kiwi.usual(flight) else (lambda f: not kiwi.usual(f) and jaw.route(f) == jaw.route(flight))
    same_days = [f for f in db.get_flights(flight["search_id"]) if f["source"] == "kiwi" and all(f[k] == flight[k] for k in ("dep", "ret", "origin")) and alike(f)]
    lowest = min(same_days, key=kiwi.order, default=None)
    twin = flight if flight["source"] == "kiwi" else next((f for f in same_days if kiwi.same_flight(f, flight)), None)
    if twin:  # overený let o batožine nič nevie, povie to ten istý let z Kiwi
        flight = dict(flight, **{k: twin[k] for k in ("cabin_bags", "checked_bags") if flight[k] is None})
    prices = []
    if twin or lowest:
        prices.append(((twin or lowest)["fetched_at"], "kiwi", twin and twin["price"], (lowest or twin)["price"], lowest or twin))
    if flight["source"] == "skyscanner":
        prices.append((flight["fetched_at"], "skyscanner", flight["price"], flight["price"], flight))
    return jsonify(id=db.add_favorite(row["params"], flight["dep"], flight["ret"], flight, prices)), 201


def _saved(flight, params):
    """Číslo obľúbeného letu, ak už ten istý let pre tých istých ľudí uložený je."""
    people = ("adults", "children", "infants", "cabin", "bags")
    return next((f["id"] for f in db.list_favorites() if kiwi.same_flight(f["flight"], flight) and all(_with_places(f)["params"][k] == params[k] for k in people)), None)


def _add_jaw(jaw_id):
    """Uloží rozbitý let, ktorý je práve na karte."""
    j, row = _jaw_or_404(jaw_id)
    flight = dict(_shown(j), dep=j["dep"], ret=j["ret"], origin=j["origin"])
    saved = _saved(flight, row["params"])
    if saved:
        return jsonify(id=saved)
    ours, sky = j["flight"], j["sky"]
    prices = [(j["at"], "kiwi", ours["price"] if kiwi.same_flight(ours, flight) else None, ours["price"], ours)]
    if sky:
        prices.append((sky["at"], "skyscanner", sky["price"], sky["price"], sky.get("flight")))
    return jsonify(id=db.add_favorite(row["params"], j["dep"], j["ret"], flight, prices)), 201


def _favorite_or_404(favorite_id):
    f = db.get_favorite(favorite_id)
    if f is None:
        fail("not_found", status=404)
    return _with_places(f)


@app.post("/api/favorites/<int(max=2147483647):favorite_id>")
def change_favorite(favorite_id):
    _favorite_or_404(favorite_id)
    data = body()
    note, target = data.get("note", ""), data.get("target")
    if not isinstance(note, str) or len(note) > 200:
        fail("bad_request")
    if target is not None and (not isinstance(target, (int, float)) or isinstance(target, bool) or not 0 < target < 1000000):
        fail("price")
    db.set_favorite(favorite_id, note=note.strip(), target=target)
    return jsonify(ok=True)


@app.delete("/api/favorites/<int(max=2147483647):favorite_id>")
def remove_favorite(favorite_id):
    db.delete_favorite(favorite_id)
    return jsonify(ok=True)


@app.post("/api/favorites/check")
def check_all_favorites():
    count = db.queue_favorites(0)
    db.queue_routes(0)
    worker.liked.set()
    worker.asked.set()
    return jsonify(count=count)


@app.post("/api/favorites/<int(max=2147483647):favorite_id>/check")
def check_favorite(favorite_id):
    f = _favorite_or_404(favorite_id)
    if f["dep"] <= date.today().isoformat():
        fail("departed")
    if f["status"] not in ("queued", "running"):
        db.set_favorite(favorite_id, status="queued")
        worker.liked.set()
    return jsonify(ok=True)


@app.get("/api/favorites/<int(max=2147483647):favorite_id>/skyscanner")
def open_favorite(favorite_id):
    f = _favorite_or_404(favorite_id)
    return redirect(_favorite_url(f) or "https://www.skyscanner.sk/")


def _favorite_url(f):
    return _any_url(f["params"], dict(f["flight"], dep=f["dep"], ret=f["ret"], search_id=None))


def _verify_favorite(f, url):
    apart = not kiwi.usual(f["flight"])

    def save(flights, partial):
        lowest = min((x for x in flights if apart or kiwi.usual(x)), key=kiwi.order, default=None)
        same = next((x for x in flights if kiwi.same_flight(x, f["flight"])), None)
        db.add_favorite_price(f["id"], "skyscanner", same and same["price"], lowest and lowest["price"], lowest)
    verifier.add(("favorite", 0, str(f["id"])), f["dep"], _back(f["params"], f["ret"]), url, save)


@app.post("/api/favorites/<int(max=2147483647):favorite_id>/verify")
def verify_favorite(favorite_id):
    f = _favorite_or_404(favorite_id)
    url = _favorite_url(f)
    if not url:
        fail("no_airport")
    if verifier is None:
        return jsonify(mode="manual", url=url)
    _verify_favorite(f, url)
    return jsonify(mode="window")


@app.post("/api/favorites/<int(max=2147483647):favorite_id>/manual")
def manual_favorite(favorite_id):
    _favorite_or_404(favorite_id)
    price = _price()
    db.add_favorite_price(favorite_id, "skyscanner", price, price, None)
    return jsonify(ok=True)


# ---------- strážené trasy ----------
ROUTE_KEYS = ("origin", "dest", "nearby", "oneway", "days", "nights", "nights_to", "stay", "flex", "bags", "adults", "children", "infants", "child_ages",
              "cabin", "kinds", "max_stops", "self_transfer", "hours", "date_from", "date_to", "exact")


def route_key(params):
    """Rovnaké zadanie vrátane dátumov."""
    return dayprices.trip_key(params) + [params.get("days") or []] + [params[k] for k in ("nights", "nights_to", "date_from", "date_to")]


def route_view(r):
    """Rovnaký tvar ako obľúbený let, aby zmenu ceny počítala stránka aj upozornenia rovnako."""
    _with_places(r)
    points = [dict(p, value=p["price"], source="kiwi") for p in r["prices"] if p["price"] is not None]
    now = points[-1] if points else None
    states = verifier.states("route", 0) if verifier else {}
    then = next((p["value"] for p in points if p["id"] == (r["sky"] or {}).get("tried")), now and now["value"])
    return dict(r, kiwi_change=round(now["value"] - then) if now else 0, key="route-%d" % r["id"], route=True, verify=states.get(str(r["id"])), hit=_new_hit(r, points), sky=_route_sky(r, now), prices=[dict(p, flight=None) for p in points[-120:]], current=now, previous=points[-2] if len(points) > 1 else None, first=points[0] if points else None,
                empty=bool(r["prices"]) and r["prices"][-1]["price"] is None, past=_all_past(r), dep=now["flight"]["out_dep"][:10] if now else r["params"]["date_from"])


def _route_sky(r, now):
    """Cena zo Skyscannera, ak je z tých istých dní ako terajší najlacnejší let trasy."""
    sky, f = r["sky"] or {}, now and now["flight"]
    same = f and sky.get("price") is not None and (sky["dep"], sky["ret"]) == (f["out_dep"][:10], (f.get("in_dep") or f["out_dep"])[:10])
    return dict(sky, value=sky["price"]) if same else None


def _new_hit(r, points):
    """Či trasa klesla na nastavenú cenu a na Skyscanneri sa odvtedy neoverovala."""
    tried = (r["sky"] or {}).get("tried", 0)
    return bool(points and points[-1]["value"] <= r["target"] and points[-1]["flight"]["out_dep"][:10] > db.today() and not _all_past(r)
                and any(p["id"] > tried and p["value"] <= r["target"] and p["value"] < before["value"] for before, p in zip(points, points[1:])))


def verify_hits():
    """Overí na Skyscanneri trasy, ktoré klesli na nastavenú cenu, a už overené obľúbené lety, ktorým sa medzitým pohla cena na Kiwi.
    Volá sa, iba keď je okno appky vidieť, lebo Skyscanner sa otvára v ďalšom okne."""
    if verifier is None:
        return
    for f in db.list_favorites():
        f = favorite_view(f, {})
        if f["hit"] and f["status"] == "idle":
            tried[f["id"]] = round(f["current"]["value"])  # keď sa to nepodarí, skúsi sa to až pri ďalšej zmene
            url = _favorite_url(f)
            if url:
                _verify_favorite(f, url)
    for r in db.list_routes():
        r = route_view(r)
        if r["hit"] and r["status"] == "idle":
            _verify_route(r)


def _verify_route(r):
    """Overí najlacnejší let trasy. Vráti False, ak sa adresa nedá zostaviť."""
    found, p = r["current"]["flight"], r["params"]
    dep, ret = found["out_dep"][:10], (found.get("in_dep") or found["out_dep"])[:10]
    origin = next((x["kiwi"] for x in [p["origin"]] + p["nearby"] if found.get("out_from") in places.codes_of(x["kiwi"])), None)
    url = _sky_url(p, dict(found, dep=dep, ret=ret, origin=origin, search_id=None))
    db.set_route(r["id"], sky=json.dumps(dict(r["sky"] or {}, tried=r["current"]["id"])))
    if not url:
        return False

    def save(flights, partial):
        lowest = min((f["price"] for f in flights if kiwi.usual(f)), default=None)
        if lowest is not None:
            db.set_route(r["id"], sky=json.dumps({"tried": r["current"]["id"], "price": lowest, "at": db.now(), "dep": dep, "ret": ret, "url": url}))
    verifier.add(("route", 0, str(r["id"])), dep, _back(p, ret), url, save)
    return True


def watched():
    """Všetko, čoho cenu appka sleduje: obľúbené lety aj trasy."""
    return [favorite_view(f, {}) for f in db.list_favorites()] + [route_view(r) for r in db.list_routes()]


def _route_or_404(route_id):
    route = db.get_route(route_id)
    if route is None:
        fail("not_found", status=404)
    return _with_places(route)


@app.get("/api/routes")
def routes():
    return jsonify([route_view(r) for r in db.list_routes()])


@app.post("/api/routes")
def add_route():
    """Začne strážiť trasu zo zadania hľadania. Prvá cena je najlacnejší let, ktorý hľadanie zatiaľ našlo."""
    wanted, target = body().get("search"), _price("target")
    if type(wanted) is not int or not 0 < wanted <= MAX_ID:
        fail("bad_request")
    row = _search_or_404(wanted)
    p = row["params"]
    if kiwi.places_search(p):
        fail("bad_request")
    if _all_past(row):
        fail("all_past")
    known = db.list_routes()
    same = next((r["id"] for r in known if route_key(r["params"]) == route_key(p)), None)
    if same:
        db.set_route(same, target=target)
        return jsonify(id=same)
    if len(known) >= MAX_ROUTES:
        fail("routes", MAX_ROUTES)
    route_id = db.add_route({k: p[k] for k in ROUTE_KEYS if k in p}, target)
    flights = [f for f in db.get_flights(wanted) if f["source"] == "kiwi" and f["out_dep"] and f["dep"] > db.today() and kiwi.counts(p, f)]
    if flights:
        db.add_route_price(route_id, flights[0], flights[0]["fetched_at"])
        db.set_route(route_id, checked_at=flights[0]["fetched_at"])
    else:
        db.set_route(route_id, status="queued")
        worker.asked.set()
    return jsonify(id=route_id), 201


@app.post("/api/routes/<int(max=2147483647):route_id>")
def change_route(route_id):
    _route_or_404(route_id)
    db.set_route(route_id, target=_price("target"))
    return jsonify(ok=True)


@app.delete("/api/routes/<int(max=2147483647):route_id>")
def remove_route(route_id):
    db.delete_route(route_id)
    return jsonify(ok=True)


@app.post("/api/routes/<int(max=2147483647):route_id>/check")
def check_route(route_id):
    r = _route_or_404(route_id)
    if _all_past(r):
        fail("all_past")
    if r["status"] not in ("queued", "running"):
        db.set_route(route_id, status="queued")
        worker.asked.set()
    return jsonify(ok=True)


@app.post("/api/routes/<int(max=2147483647):route_id>/verify")
def verify_route(route_id):
    r = route_view(_route_or_404(route_id))
    if verifier is None or not r["current"] or r["current"]["flight"]["out_dep"][:10] <= db.today():
        fail("bad_request")
    if not _verify_route(r):
        fail("no_airport")
    return jsonify(ok=True)


# ---------- účet ----------
cloud = sync.Sync(settings, _readable, lambda: places.use(settings()["lang"]))
accounts.add(app, body, fail, settings, cloud, lambda: frame)
