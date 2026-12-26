"""Synchronizácia prihláseného človeka: hľadania, obľúbené lety, strážené trasy a nastavenia sú na každom jeho počítači.

Tabuľka cloud v databáze appky vedie riadky každého účtu zvlášť a pamätá si, ktorý riadok je ktorý v Supabase a ako vyzeral pri poslednom prenose (mark). Podľa toho sa pozná, čo sa kde zmenilo.
Hľadanie je v Supabase týždeň. Keď tam vyprší, v počítači ostáva, zmazať ho vie iba človek."""
import base64
import gzip
import json
import logging
import threading
import time
import uuid
import zlib
from datetime import datetime, timedelta
from urllib.parse import urlencode

from account import account
from account.cloud import CloudError
from database import db

LOCAL, REMOTE, AFTER_ERROR = 15, 300, 60  # po koľkých sekundách sa pozrie na zmeny tu, v Supabase a po chybe
LIVE = 60  # ako často sa overí, že účet ešte existuje
SEARCHES, DAYS = 60, 7  # koľko najnovších hľadaní sa posiela a aké staré ceny ešte áno
BIGGEST = 30_000_000    # rozbalené údaje jedného hľadania
MOST = {"search": 1_000_000, "favorite": 300_000, "route": 300_000}  # viac znakov jeden riadok v Supabase nemá
KEEP = (8, 5, 3, 1)     # koľko najlacnejších letov z termínu ostane, keď sa celé hľadanie nezmestí
PREFS = ("lang", "currency", "theme", "sound", "volume")  # čo má zmysel aj na inom počítači
TABLES = {"favorite": "saved", "route": "saved", "search": "searches"}


def pack(data):
    return base64.b64encode(gzip.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0)).decode()


def unpack(text):
    unzip = zlib.decompressobj(31)
    raw = unzip.decompress(base64.b64decode(text, validate=True), BIGGEST)
    if not unzip.eof:
        raise ValueError("údaje sú príliš veľké alebo neúplné")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("neznáme údaje")
    return data


def slim(data, count):
    """Hľadanie bez drahších letov: z každého termínu ostane count najlacnejších a všetko zo Skyscannera, z každého dňa count rozbitých, z vývoja ceny posledné dve."""
    key, left, flights, history = lambda r: (r["dep"], r["ret"], r["origin"], r["source"]), {}, [], {}
    jaws = {}
    for f in sorted(data["flights"], key=lambda f: (f["price"], f.get("out_min") is None, (f.get("out_min") or 0) + (f.get("in_min") or 0))):  # pri rovnakej cene ostane kratší
        left[key(f)] = left.get(key(f), count) - 1
        if f["source"] != "kiwi" or left[key(f)] >= 0:
            flights.append(f)
    for p in data["price_history"]:
        history[key(p)] = history.get(key(p), [])[-1:] + [p]
    for j in data.get("jaws", []):
        jaws.setdefault(j["dep"], []).append(j)
    return dict(data, flights=flights, price_history=[p for rows in history.values() for p in rows], jaws=[j for rows in jaws.values() for j in rows[:count]])


def fit(kind, data):
    """Zabalený riadok. Priveľké hľadanie sa zmenší, None: nezmestí sa ani tak."""
    text = pack(data)
    for count in KEEP if kind == "search" else ():
        if len(text) <= MOST[kind]:
            break
        text = pack(slim(data, count))
    return text if len(text) <= MOST[kind] else None


def merge(mine, theirs):
    """Ten istý let alebo trasa zmenená na dvoch počítačoch: poznámka a cena ostanú odtiaľto, ceny sa spoja."""
    part = next(k for k in mine if k.endswith("_prices"))
    seen = {(p["at"], p.get("source")) for p in mine[part]}
    return dict(mine, **{part: sorted(mine[part] + [p for p in theirs.get(part, []) if isinstance(p, dict) and (p.get("at"), p.get("source")) not in seen], key=lambda p: p["at"])})


class Sync(threading.Thread):
    def __init__(self, settings, readable, applied):
        """settings: funkcia, ktorá vráti platné nastavenia. readable(kind, id): či appka prijatý riadok vie ukázať. applied: prišli nastavenia z iného počítača."""
        super().__init__(daemon=True, name="sync")
        self.settings, self.readable, self.applied = settings, readable, applied
        self.wake, self.busy = threading.Event(), threading.Lock()
        self.state, self.at, self.changes, self.prefs = "", None, 0, 0  # changes a prefs rastú, keď prišlo niečo z iného počítača
        self.cursor, self.next_remote, self.next_check, self.owner = {}, 0, 0, None
        self.asked = self.answered = 0  # koľkokrát si niekto synchronizáciu vyžiadal a koľkú z tých žiadostí už vybavila
        self.big = {}  # riadok, ktorý sa do účtu nezmestí -> jeho mark, kým sa nezmení, znova sa nebalí

    def view(self):
        return {"state": self.state, "at": self.at, "changes": self.changes, "prefs": self.prefs, "waiting": self.answered < self.asked}

    def run(self):
        while True:
            wait, asked = LOCAL, self.asked
            if account.user() and not account.view()["recovery"]:
                try:
                    self.once()
                except CloudError as e:
                    self.state, wait = "" if e.lost else "error", AFTER_ERROR
                except Exception:
                    logging.exception("Synchronizácia sa nepodarila")
                    self.state, wait = "error", AFTER_ERROR
            else:
                self.state = ""
            self.answered = asked
            self.wake.wait(wait)
            self.wake.clear()

    def now(self):
        self.asked += 1
        self.next_remote = 0
        self.wake.set()

    def once(self):
        """Najprv prijme zmeny z iných počítačov, potom pošle svoje."""
        with self.busy:
            if not account.user():  # odhlásil sa, kým sa čakalo
                return
            me = account.user()["id"]
            if me != self.owner:
                self.owner, self.cursor, self.next_remote, self.next_check = me, {}, 0, 0
            if time.monotonic() >= self.next_check:
                account.check()
                self.next_check = time.monotonic() + LIVE
                if self.state == "error":  # spojenie je späť, dobehne sa zameškané
                    self.next_remote = 0
            remote, ours = time.monotonic() >= self.next_remote, self._ours(me)
            if not remote and not ours and not self._prefs_changed():
                return
            self.state, asked = "busy", self.asked
            if remote:
                if not self.cursor:
                    account.load_profile()
                self._sync_prefs(pull=True)
                for table in ("saved", "searches"):
                    self._receive(me, table)
                if asked == self.asked:  # koho žiadosť prišla až počas prijímania, pre toho sa prijme ešte raz
                    self.next_remote = time.monotonic() + REMOTE
                ours = self._ours(me)
            else:
                self._sync_prefs()
            for item in ours:
                self._send(me, *item)
            self.state, self.at = "ok", db.now()

    # ---------- nastavenia ----------
    def _prefs(self):
        now = self.settings()
        return {k: now[k] for k in PREFS}

    def _prefs_changed(self):
        return self._prefs() != db.get_settings().get("account_prefs")

    def _sync_prefs(self, pull=False):
        """Čo sa zmenilo tu, má prednosť. Pri prvom prihlásení na počítači platí to, čo je v účte."""
        mine, last = self._prefs(), db.get_settings().get("account_prefs")
        if pull and (last is None or mine == last):
            found = account.ask("GET", "/rest/v1/settings?select=data")
            theirs = {k: v for k, v in (found[0]["data"] if found and isinstance(found[0].get("data"), dict) else {}).items() if k in PREFS}
            if theirs:
                db.save_settings(theirs)  # neznámu hodnotu pri čítaní nahradí predvolená
                now = self._prefs()
                db.save_settings({"account_prefs": now})
                if now != mine:
                    self.applied()
                    self.prefs += 1
                return
        if mine != last:
            account.ask("POST", "/rest/v1/settings?on_conflict=user_id", {"user_id": self.owner, "data": mine}, "resolution=merge-duplicates,return=minimal")
            db.save_settings({"account_prefs": mine})

    # ---------- čo sa zmenilo tu ----------
    def _ours(self, me):
        """Riadky, ktoré treba poslať: (druh, číslo tu, záznam o riadku alebo None, mark). Číslo None: tu je zmazaný."""
        links = {(r["kind"], r["local_id"]): r for r in db.cloud_links()}
        out, old = [], (datetime.now() - timedelta(days=DAYS)).isoformat()
        here = {}
        for kind in TABLES:
            for n, item in enumerate(db.cloud_marks(kind)):
                key = (kind, item["id"])
                link = links.get(key)
                if link and link["born"] != item["born"]:  # číslo po zmazanom dostal nový riadok
                    link = None
                else:
                    here[key] = True
                if link and link["owner"] != me or link and link["mark"] == item["mark"] or self.big.get(key + (item["born"],)) == item["mark"]:
                    continue
                if kind == "search" and (not item["ready"] or not link and (n >= SEARCHES or (item["fresh"] or "") < old)):
                    continue
                out.append((kind, item["id"], link, item["mark"]))
        gone = [(kind, None, r, None) for (kind, local), r in links.items() if (kind, local) not in here and r["owner"] == me]
        return gone + out  # najprv zmazané, aby sa uvoľnilo číslo

    def _send(self, me, kind, local, link, mark):
        table = TABLES[kind]
        row = {"id": link["id"] if link else str(uuid.uuid4()), "user_id": me, "deleted": local is None, "data": None}
        if kind != "search":
            row["kind"] = kind
        born = None
        if local is not None:
            data = db.cloud_export(kind, local)
            if data is None:
                return  # medzitým zmazané, pošle sa nabudúce
            born, row["data"] = data["created_at"], fit(kind, data)
            if row["data"] is None:
                logging.warning("Riadok je na synchronizáciu priveľký: %s %s", kind, local)
                self.big[kind, local, born] = mark
                return
            if kind == "search":
                row["name"] = data["name"][:300]
        answer = account.ask("POST", "/rest/v1/%s?on_conflict=id&select=id,updated_at" % table, row, "resolution=merge-duplicates,return=representation")
        if local is None:
            db.cloud_unlink(row["id"])
        else:
            db.cloud_link(row["id"], kind, local, me, born, mark, answer[0]["updated_at"])

    # ---------- čo sa zmenilo inde ----------
    def _receive(self, me, table):
        ask = {"select": "id,updated_at,deleted" + (",kind" if table == "saved" else ""), "order": "updated_at", "limit": 1000}
        if self.cursor.get(table):
            ask["updated_at"] = "gt." + self.cursor[table]
        for r in account.ask("GET", "/rest/v1/%s?%s" % (table, urlencode(ask))) or []:
            kind = r.get("kind", "search")
            if kind in TABLES:
                self._take(me, table, kind, r)
            self.cursor[table] = r["updated_at"]
        self.cursor.setdefault(table, "")

    def _take(self, me, table, kind, r):
        link = next((x for x in db.cloud_links() if x["id"] == r["id"]), None)
        if link and link["remote_at"] == r["updated_at"]:
            return  # poslal ho tento počítač
        here = {i["id"]: i for i in db.cloud_marks(kind)}.get(link["local_id"]) if link else None
        if link and (here is None or here["born"] != link["born"]):
            return  # tu je zmazaný, pošle sa to
        if r["deleted"]:
            if link:
                db.cloud_remove(kind, link["local_id"])
                db.cloud_unlink(r["id"])
                self.changes += 1
            return
        if kind == "search" and here and not here["ready"]:
            return  # práve sa tu hľadá odznova
        found = account.ask("GET", "/rest/v1/%s?%s" % (table, urlencode({"select": "data,updated_at", "id": "eq." + r["id"]})))
        try:
            data = unpack(found[0]["data"]) if found and found[0]["data"] else None
        except (ValueError, zlib.error) as e:
            logging.warning("Riadok %s sa nedá prečítať: %s", r["id"], e)
            return
        if data is None:
            return
        changed = here and here["mark"] != link["mark"]
        if changed and kind == "search":
            return  # novšie ceny sú tu
        if changed:
            data = merge(db.cloud_export(kind, here["id"]), data)
        try:
            local = db.cloud_import(kind, data, here and here["id"])
        except (ValueError, KeyError, TypeError) as e:
            logging.warning("Riadok %s nesedí: %s", r["id"], e)
            return
        if not self.readable(kind, local):
            db.cloud_remove(kind, local)
            if link:
                db.cloud_unlink(r["id"])
            return
        now = next(i for i in db.cloud_marks(kind) if i["id"] == local)
        db.cloud_link(r["id"], kind, local, me, now["born"], "" if changed else now["mark"], found[0]["updated_at"])  # spojený riadok sa ešte pošle
        self.changes += 1


def everything():
    """Všetko, čo má prihlásený človek v Supabase, na stiahnutie."""
    out = {"account": account.user(), "exported_at": db.now()}
    for table, columns in (("profiles", ",".join(account.FIELDS) + ",updated_at"), ("settings", "data,updated_at"), ("searches", "name,data,updated_at,expires_at"), ("saved", "kind,data,updated_at")):
        rows = account.ask("GET", "/rest/v1/%s?select=%s%s" % (table, columns, "&deleted=eq.false" if table in ("searches", "saved") else "")) or []
        for r in rows if table in ("searches", "saved") else ():
            try:
                r["data"] = unpack(r["data"]) if r["data"] else None
            except (ValueError, zlib.error):
                pass  # ostane tak, ako je uložený
        out[table] = rows
    return out

