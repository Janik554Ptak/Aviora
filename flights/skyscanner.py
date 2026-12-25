"""Overenie ceny: v okne appky sa otvorí stránka Skyscannera a prečíta sa, čo na nej je.

Otvára sa vždy len termín, na ktorý používateľ klikol. Ak Skyscanner ukáže kontrolu
„nie som robot“, vyplní ju používateľ sám, appka iba čaká a ďalšie okná zatiaľ neotvára.
"""
import json
import re
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta

from flights import kiwi
from places import places

READ_PAGE = r"""
(function () {
  var main = document.querySelector('main');
  var text = main ? main.innerText : '';
  var cards = [];
  document.querySelectorAll('h3').forEach(function (h) {
    if (!/^Možnosť letu č\./.test(h.textContent)) return;
    var box = h.parentElement;
    for (var i = 0; i < 5 && box.parentElement; i++) {
      box = box.parentElement;
      if (/\n[A-Z]{3}\n/.test(box.innerText)) break;
    }
    cards.push({a11y: h.parentElement.innerText, card: box.innerText});
  });
  // Bez filtra píše „Výsledky (1349)“, pri obmedzených prestupoch „4 z 1031 výsledkov“.
  var filtered = text.match(/(?:^|\n)\s*([\d\s\u00a0]*\d) z [\d\s\u00a0]+ výsledk/);
  var loading = /Načítavajú sa výsledky/.test(text);
  // Koľko druhov batožiny je vo filtri zapnutých. Úzke okno má namiesto políčok tlačidlo „Batožina“, „1 batožina“ alebo „2 ks batožiny“.
  var boxes = [].slice.call(document.querySelectorAll('input[name="cabinBaggage"], input[name="checkedBaggage"]'));
  var chip = [].slice.call(document.querySelectorAll('button[title]')).filter(function (b) { return /batožin/i.test(b.title); })[0];
  return JSON.stringify({
    robot: /captcha/i.test(location.pathname),
    ready: /Výsledky \([\d\s\u00a0]+\)/.test(text) || (!!filtered && !loading),
    loading: loading,
    bags: boxes.length ? boxes.filter(function (b) { return b.checked; }).length : chip ? parseInt(chip.title, 10) || 0 : null,
    prices: (text.match(/\d[\s\u00a0]*€/g) || []).length,
    empty: /nenašli sme|Žiadne lety|0 výsledkov/i.test(text) || (!!filtered && !loading && +filtered[1].replace(/\D/g, '') === 0),
    cards: cards
  });
})()
"""
BAGS = {"cabin": "cabin-bag", "checked": "checked-bag"}  # náš názov -> názov vo filtri Skyscannera
AT_ONCE = 3          # najviac toľko okien Skyscannera naraz
LOADING_LIMIT = 75   # po toľkých sekundách sa zoberú aj neúplné výsledky (označia sa)
TOTAL_LIMIT = 240    # čas aj na prípadnú kontrolu „nie som robot“
CHANGED_AFTER = 12   # toľkokrát po sebe (asi 20 sekúnd) sú na stránke ceny, ale letom sa nedá rozumieť: Skyscanner ju zmenil


def build_url(params, dep, ret, origin_airport=None, dest_airport=None):
    origin = places.sky_code(params["origin"], origin_airport)
    dest = places.sky_code(params["dest"], dest_airport)
    if not origin or not dest:
        return None
    days = "/".join(d[2:].replace("-", "") for d in ([dep] if params.get("oneway") else [dep, ret]))
    return "https://www.skyscanner.sk/transport/flights/%s/%s/%s/?" % (origin, dest, days) + _filters(params)


def build_jaw_url(params, dep, ret, flight):
    """Hľadanie s viacerými mestami pre rozbitý let: tam z prvého do druhého, späť z tretieho do štvrtého."""
    homes, goals = [params["origin"]] + params.get("nearby", []), [params["dest"]] + params.get("back_from", [])
    code = lambda chosen, airport: places.sky_code(next((p for p in chosen if airport in places.codes_of(p["kiwi"])), {}), airport)
    out_from, out_to, in_from, in_to = code(homes, flight["out_from"]), code(goals, flight["out_to"]), code(goals, flight["in_from"]), code(homes, flight["in_to"])
    return "https://www.skyscanner.sk/transport/d/%s/%s/%s/%s/%s/%s?" % (out_from, dep, out_to, in_from, ret, in_to) + _filters(params)


def _filters(params):
    """Cestujúci, trieda a filtre v adrese."""
    ages = [str(a) for a in params.get("child_ages") or [8] * params["children"]] + ["1"] * params["infants"]
    url = "adultsv2=%d&cabinclass=%s&currency=EUR&sortby=cheapest" % (params["adults"], params["cabin"])
    if params.get("oneway"):
        url += "&rtn=0"
    if ages:
        url += "&childrenv2=" + "%7C".join(ages)
    kind = kiwi.kinds(params)
    hidden = ["oneStop", "twoPlusStops"] if kind == "direct" else (["direct"] if kind == "via" else []) + (["twoPlusStops"] if params.get("max_stops") == 1 else [])
    if hidden:
        url += "&stops=" + ",".join("!" + h for h in hidden)
    if params.get("bags"):
        url += "&fare-attributes=" + ",".join(BAGS[b] for b in params["bags"])
    return url


def _minutes(text):
    h, m = re.search(r"(\d+) hod", text), re.search(r"(\d+) min", text)
    return (int(h.group(1)) * 60 if h else 0) + (int(m.group(1)) if m else 0) or None


def _leg(lines, day):
    """Tri riadky popisu: spoločnosť, časy, trvanie s prestupmi."""
    airline = re.search(r"so spoločnosť\w+ (.+?)\.?$", lines[0]).group(1)
    times = re.search(r" o (\d{1,2}):(\d\d), prílet do mesta .+? o (\d{1,2}):(\d\d)(.*)$", lines[1])
    h1, m1, h2, m2 = (int(times.group(i)) for i in range(1, 5))
    later = re.search(r"o (?:(\d+) )?d(?:eň|ni|ní) neskôr", times.group(5))
    plus = int(later.group(1) or 1) if later else 0
    start = datetime.combine(date.fromisoformat(day), datetime.min.time())
    stops = 0
    if lines[2].startswith("Nepriamy"):
        number = re.search(r"s/so (\d+) prestup", lines[2])
        stops = int(number.group(1)) if number else 1
    return {"airlines": airline, "dep": (start + timedelta(hours=h1, minutes=m1)).isoformat()[:16],
            "arr": (start + timedelta(days=plus, hours=h2, minutes=m2)).isoformat()[:16],
            "min": _minutes(lines[2].split("prestup")[0]), "stops": stops}


def parse_card(item, dep, ret, url):
    """ret = None: cesta iba tam."""
    lines = [l.strip() for l in item["a11y"].replace("\u00a0", " ").splitlines() if l.strip()]
    price = float(re.search(r"Celková cena ([\d ]+(?:,\d+)?) €", lines[0]).group(1).replace(" ", "").replace(",", "."))
    parts = [("out_", "Odlet so spol", dep), ("in_", "Prílet so spol", ret)] if ret else [("out_", "Let so spol", dep)]
    legs = []
    for prefix, start, day in parts:
        at = next(i for i, l in enumerate(lines) if l.startswith(start))
        legs.append((prefix, _leg(lines[at:at + 3], day)))
    flight = {"price": price, "url": url, "airlines": ", ".join(dict.fromkeys(", ".join(leg["airlines"] for _, leg in legs).split(", ")))}
    for prefix, leg in legs:
        flight.update({prefix + k: v for k, v in leg.items()})
    codes = re.findall(r"^[ ,]*([A-Z]{3})[ ,]*$", item["card"], re.M)
    if len(codes) == sum(leg["stops"] + 2 for _, leg in legs):
        for prefix, leg in legs:
            stops, codes = codes[:leg["stops"] + 2], codes[leg["stops"] + 2:]
            flight.update({prefix + "from": stops[0], prefix + "to": stops[-1], prefix + "via": ", ".join(stops[1:-1])})
    return flight


def parse_page(page, dep, ret, url):
    flights = []
    for item in page["cards"]:
        try:
            flights.append(parse_card(item, dep, ret, url))
        except (AttributeError, StopIteration, IndexError, ValueError):
            continue  # reklama alebo karta v inom tvare
    return flights


def bags_on(page, url):
    """Či je zapnutý filter batožiny, ktorý žiada adresa. Bez neho by sa cena bez kufra uložila ako cena s kufrom."""
    wanted = re.search(r"fare-attributes=([\w,-]+)", url)
    return not wanted or page.get("bags") == len(wanted[1].split(","))


class Verifier:
    """Overuje kliknuté termíny vo viditeľných oknách, najviac AT_ONCE naraz."""

    def __init__(self):
        self.queue = deque()
        self.jobs = {}  # kľúč -> {"state", "message"}
        self.robots = set()  # okná, v ktorých Skyscanner čaká na potvrdenie „nie som robot“
        self.lock = threading.Condition()

    def start(self):
        for slot in range(AT_ONCE):
            threading.Thread(target=self.run, args=(slot,), daemon=True, name="skyscanner-%d" % slot).start()

    def add(self, key, dep, ret, url, save):
        """key: (skupina, číslo, ...). save(lety, neúplné) uloží prečítané lety."""
        with self.lock:
            if self.jobs.get(key, {}).get("state") in ("queued", "running"):
                return
            self.jobs[key] = {"state": "queued", "message": "queued"}
            self.queue.append((key, dep, ret, url, save))
            self.lock.notify()

    def busy(self):
        with self.lock:
            return any(job["state"] in ("queued", "running") for job in self.jobs.values())

    def states(self, group, number):
        """Stav overení, kľúčom je zvyšok kľúča spojený zvislou čiarou."""
        with self.lock:
            return {"|".join(key[2:]): dict(job) for key, job in self.jobs.items() if key[:2] == (group, number)}

    def _set(self, key, state, message):
        with self.lock:
            self.jobs[key] = {"state": state, "message": message}

    def _robot(self, slot, shown):
        """Kým niektoré okno čaká na človeka, ďalšie sa neotvárajú."""
        with self.lock:
            (self.robots.add if shown else self.robots.discard)(slot)
            self.lock.notify_all()

    def run(self, slot):
        while True:
            with self.lock:
                self.lock.wait_for(lambda: self.queue and not self.robots)
                key, dep, ret, url, save = self.queue.popleft()
                self.jobs[key] = {"state": "running", "message": "loading"}
            try:
                save(*self.read(url, dep, ret, slot, lambda shown: self._robot(slot, shown)))
                self._set(key, "done", "done")
            except VerifyError as e:
                self._set(key, "failed", str(e))
            except Exception:  # chyba okna nesmie zastaviť ďalšie overenia
                self._set(key, "failed", "unreadable")
            finally:
                self._robot(slot, False)

    @staticmethod
    def read(url, dep, ret, slot=0, robot=lambda shown: None):
        import webview
        # Okná sú posunuté, aby bolo vidieť každé.
        window = webview.create_window("Aviora – Skyscanner", url, width=1100, height=820, x=60 + 60 * slot, y=30 + 45 * slot)
        closed = threading.Event()
        window.events.closed += closed.set
        started, empty_reads, strange = time.time(), 0, 0
        try:
            while time.time() - started < TOTAL_LIMIT:
                if closed.wait(1.5):
                    raise VerifyError("closed")
                try:
                    page = json.loads(window.evaluate_js(READ_PAGE) or "{}")
                except Exception:
                    continue  # stránka sa práve načítava alebo presmerováva
                if not page:
                    continue
                robot(bool(page.get("robot")))
                late = time.time() - started > LOADING_LIMIT
                if page["ready"] or (late and page["loading"]):
                    flights = parse_page(page, dep, ret, url)
                    if flights and bags_on(page, url):
                        return flights, not page["ready"]
                    empty_reads += page["empty"]
                    if empty_reads >= 3:  # nula sa môže na chvíľu ukázať aj počas načítavania
                        raise VerifyError("empty")
                # Ceny na stránke sú, ale žiadny let sa nedá prečítať. Čakať ďalej nemá zmysel.
                strange = strange + 1 if not page["loading"] and not page["empty"] and page["prices"] >= 5 else 0
                if strange >= CHANGED_AFTER:
                    raise VerifyError("changed")
            raise VerifyError("timeout")
        finally:
            if not closed.is_set():
                window.destroy()


class VerifyError(Exception):
    pass
