"""Účet: registrácia, prihlásenie e-mailom alebo cez Google, zabudnuté heslo a profil.

Heslo sa nikde neukladá, pošle sa iba do Supabase. V počítači ostane zašifrovaný obnovovací kľúč, prístupový je len v pamäti.
Google a odkazy z e-mailu sa otvárajú v prehliadači a vrátia sa na adresu appky s jednorazovým kódom (PKCE), ktorý sám osebe nestačí."""
import base64
import hashlib
import json
import re
import secrets
import threading
import time
from datetime import datetime, timedelta
from urllib.parse import urlencode

from account import cloud, secret
from account.cloud import CloudError
from database import db
from places.country_names import COUNTRIES

SHORTEST = 10  # znakov hesla
FLOW_HOURS = 24  # tak dlho sa čaká na klik v e-maile
_lock = threading.RLock()
_access = {"token": None, "until": 0}
_state = {"recovery": False, "error": None, "out": False, "google": None}  # recovery: treba zvoliť nové heslo, error: čo sa nepodarilo v prehliadači


def user():
    """Kto je prihlásený: id, email a google (či sa prihlasuje cez Google). Inak None."""
    saved = db.get_settings().get("account")
    return {k: saved[k] for k in ("id", "email", "google")} if saved else None


def _accept(answer, recovery=False):
    """Uloží nové prihlásenie."""
    who = answer.get("user") or {}
    if not answer.get("access_token") or not answer.get("refresh_token") or not who.get("id"):
        raise CloudError("ac_other", "neúplná odpoveď")
    with _lock:
        same = (db.get_settings().get("account") or {}).get("id") == who["id"]
        providers = (who.get("app_metadata") or {}).get("providers") or []
        db.save_settings(dict({"account": {"id": who["id"], "email": who.get("email") or "", "google": "email" not in providers, "secret": secret.lock(answer["refresh_token"])}, "account_flow": None},
                              **({} if same else {"profile": None, "account_prefs": None})))
        if not same:
            db.pause_running()
        _access.update(token=answer["access_token"], until=time.monotonic() + int(answer.get("expires_in") or 3600) - 90)
        _state.update(recovery=recovery, error=None, out=False)


def token(fresh=False):
    """Platný prístupový kľúč. Keď prihlásenie prestalo platiť, človeka odhlási."""
    with _lock:
        saved = db.get_settings().get("account")
        if not saved:
            raise CloudError("ac_out", lost=True)
        if fresh or not _access["token"] or time.monotonic() >= _access["until"]:
            try:
                _accept(cloud.call("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": secret.unlock(saved["secret"])}), _state["recovery"])
            except (CloudError, ValueError) as e:
                if isinstance(e, CloudError) and not e.lost:
                    raise
                forget()
                _state["out"] = True
                raise CloudError("ac_out", lost=True) from e
        return _access["token"]


def ask(method, path, data=None, prefer=None):
    """Požiadavka v mene prihláseného človeka."""
    try:
        return cloud.call(method, path, data, token(), prefer)
    except CloudError as e:
        if not e.lost or e.code == "ac_out":
            raise
        return cloud.call(method, path, data, token(fresh=True), prefer)


def check():
    """Či účet ešte existuje a prihlásenie platí. Prístupový kľúč by bez toho platil aj hodinu po zmazaní účtu alebo odhlásení odinakiaľ."""
    try:
        cloud.call("GET", "/auth/v1/user", None, token())
    except CloudError as e:
        if not e.lost or e.code == "ac_out":
            raise
        if e.detail != "user_not_found":
            return token(fresh=True)
        with _lock:  # účet je zmazaný, s ním zmizne aj to, čo k nemu patrilo v počítači
            me = user()
            forget()
            _state["out"] = True
        if me:
            db.wipe_owner(me["id"])
        raise CloudError("ac_out", lost=True) from e


def forget():
    """Odhlási iba tento počítač."""
    with _lock:
        db.save_settings({"account": None, "account_flow": None, "account_prefs": None, "profile": None})
        db.pause_running()
        _access.update(token=None, until=0)
        _state.update(recovery=False, error=None, out=False)


def drop_unfinished():
    """Kto po registrácii nevyplnil ani nepreskočil profil a appku zavrel, začne nabudúce prihlásením. Účet mu ostáva. Vráti, či niekoho odhlásil."""
    if not user() or profile():
        return False
    forget()
    return True


# ---------- cesta cez prehliadač ----------
def _flow(kind, port, email=""):
    """Pripraví návrat z prehliadača: vráti adresu, kam sa má vrátiť, a verejnú polovicu jednorazového kľúča."""
    verifier, path = secrets.token_urlsafe(48), secrets.token_urlsafe(24)
    db.save_settings({"account_flow": {"secret": secret.lock(verifier), "path": path, "kind": kind, "email": email, "at": db.now()}})
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return urlencode({"redirect_to": "http://127.0.0.1:%d/account/%s" % (port, path)}), {"code_challenge": challenge, "code_challenge_method": "s256"}


def waiting():
    """Na čo sa čaká: signup, recovery alebo google a e-mail. Inak None."""
    flow = db.get_settings().get("account_flow")
    if not flow or flow["at"] < (datetime.now() - timedelta(hours=FLOW_HOURS)).isoformat():
        return None
    return {"kind": flow["kind"], "email": flow["email"]}


def finish(path, code, problem="", text=""):
    """Prehliadač sa vrátil na adresu appky. Vráti, či je človek prihlásený."""
    flow = db.get_settings().get("account_flow")
    if not flow or not waiting() or not secrets.compare_digest(path.encode(), flow["path"].encode()):
        return False  # cudzia alebo stará adresa
    try:
        if problem or not code:
            raise cloud.reason(problem, text) if problem else CloudError("ac_code")  # starý alebo použitý odkaz
        _accept(cloud.call("POST", "/auth/v1/token?grant_type=pkce", {"auth_code": code, "code_verifier": secret.unlock(flow["secret"])}), flow["kind"] == "recovery")
        return True
    except (CloudError, ValueError) as e:
        _state["error"] = e.code if isinstance(e, CloudError) else "ac_code"
        return False


# ---------- prihlásenie ----------
def _email(value):
    value = value.strip() if isinstance(value, str) else ""
    if len(value) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]{2,}", value):
        raise CloudError("ac_email")
    return value


def _password(value, new=True):
    if not isinstance(value, str) or not value or new and not SHORTEST <= len(value) <= 72:  # viac znakov Supabase neberie
        raise CloudError("ac_weak" if new else "ac_bad")
    return value


def register(email, password, port):
    email, password = _email(email), _password(password)
    back, challenge = _flow("signup", port, email)
    answer = cloud.call("POST", "/auth/v1/signup?" + back, dict(challenge, email=email, password=password)) or {}
    if answer.get("access_token"):  # potvrdzovanie e-mailu je v Supabase vypnuté
        return _accept(answer)
    if (answer.get("user") or answer).get("identities") == []:
        db.save_settings({"account_flow": None})
        raise CloudError("ac_exists")


def login(email, password, port=None):
    """Kto e-mail ešte nepotvrdil, dostane nový kód."""
    try:
        _accept(cloud.call("POST", "/auth/v1/token?grant_type=password", {"email": _email(email), "password": _password(password, new=False)}))
    except CloudError as e:
        if e.code != "ac_unconfirmed" or not port:
            raise
        _flow("signup", port, _email(email))
        resend(port)


def google(port):
    """Adresa, ktorá sa má otvoriť v prehliadači. Google prihlásenie v okne appky nedovoľuje."""
    back, challenge = _flow("google", port)
    _state["error"] = None
    return "%s/auth/v1/authorize?provider=google&%s&%s" % (cloud.URL, back, urlencode(challenge))


def forgot(email, port):
    email = _email(email)
    back, challenge = _flow("recovery", port, email)
    cloud.call("POST", "/auth/v1/recover?" + back, dict(challenge, email=email))


def resend(port):
    now = waiting()
    if not now or now["kind"] == "google":
        raise CloudError("ac_code")
    if now["kind"] == "recovery":
        return forgot(now["email"], port)
    back, challenge = _flow("signup", port, now["email"])
    cloud.call("POST", "/auth/v1/resend?" + back, dict(challenge, email=now["email"], type="signup"))


def confirm(code):
    """Kód prepísaný z e-mailu."""
    now, code = waiting(), re.sub(r"\s", "", code) if isinstance(code, str) else ""
    if not now or now["kind"] == "google" or not re.fullmatch(r"\d{6,10}", code):
        raise CloudError("ac_code")
    _accept(cloud.call("POST", "/auth/v1/verify", {"type": now["kind"], "email": now["email"], "token": code}), now["kind"] == "recovery")


def cancel():
    db.save_settings({"account_flow": None})
    _state["error"] = None


def new_password(password, current=None):
    """Nové heslo po obnovení, alebo zmena, pri ktorej treba poznať terajšie."""
    password = _password(password)
    if not _state["recovery"]:
        login(user()["email"] if user() else "", current)
    ask("PUT", "/auth/v1/user", {"password": password})
    _state["recovery"] = False


def logout(everywhere=False):
    try:
        ask("POST", "/auth/v1/logout?scope=" + ("global" if everywhere else "local"))
    except CloudError:
        if everywhere and user():
            raise  # iné počítače by ostali prihlásené a človek by o tom nevedel
    forget()


def delete():
    """Zmaže účet aj všetko, čo k nemu patrí v Supabase."""
    ask("POST", "/rest/v1/rpc/delete_account", {})
    forget()


# ---------- profil ----------
FIELDS = ("first_name", "last_name", "birth_year", "gender", "town", "postal_code", "country")  # stĺpce tabuľky profiles


def profile():
    """Profil prihláseného človeka tak, ako sa naposledy načítal."""
    return db.get_settings().get("profile") or None


def clean(row):
    """Profil bez všetkého, čo doň nepatrí."""
    town = row.get("town")
    if isinstance(town, str):
        town = json.loads(town)
    if not isinstance(town, dict) or not isinstance(town.get("label"), str) or any(isinstance(town.get(k), bool) or not isinstance(town.get(k), (int, float)) for k in ("lat", "lon")) or not (abs(town["lat"]) <= 90 and abs(town["lon"]) <= 180):
        town = None
    text = lambda key, longest: " ".join(row[key].split())[:longest] if isinstance(row.get(key), str) else ""
    one_of = lambda key, allowed: row[key] if isinstance(row.get(key), str) and row[key] in allowed else ""
    year = row.get("birth_year")
    return {"first_name": text("first_name", 60), "last_name": text("last_name", 60), "birth_year": year if type(year) is int and 1900 <= year <= datetime.now().year else None,
            "gender": one_of("gender", ("woman", "man", "other")),
            "town": town and {"label": town["label"].strip()[:80], "lat": round(town["lat"], 2), "lon": round(town["lon"], 2)},
            "postal_code": text("postal_code", 12), "country": one_of("country", COUNTRIES)}


def load_profile():
    found = ask("GET", "/rest/v1/profiles?select=" + ",".join(FIELDS))
    db.save_settings({"profile": clean(found[0]) if found else None})
    return profile()


def save_profile(row):
    row = clean(row)  # krajina pôvodu sa od verzie 2.1.2 neukladá, čo tam ostalo zo staršej, sa vymaže
    ask("POST", "/rest/v1/profiles?on_conflict=user_id", dict(row, user_id=user()["id"], origin=""), "resolution=merge-duplicates,return=minimal")
    db.save_settings({"profile": row})


def town():
    """Poloha mesta z profilu (šírka, dĺžka), podľa nej sa vyberajú letiská v okolí."""
    place = (profile() or {}).get("town")
    return [place["lat"], place["lon"]] if place else None


def view():
    """Všetko, čo o účte potrebuje stránka."""
    return {"user": user(), "profile": profile(), "waiting": waiting(), "recovery": _state["recovery"], "error": _state["error"], "out": _state["out"], "google": _state["google"], "shortest": SHORTEST}


def google_ready():
    """Či je prihlásenie cez Google v Supabase zapnuté. Bez internetu ostane posledná odpoveď."""
    try:
        _state["google"] = bool((cloud.call("GET", "/auth/v1/settings", timeout=8) or {}).get("external", {}).get("google"))
    except CloudError:
        pass
    return bool(_state["google"])
