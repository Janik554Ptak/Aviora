"""Spojenie so Supabase, kde sú účty a uložené údaje prihlásených ľudí.

Kľúč nižšie je verejný a môže ho poznať ktokoľvek. K údajom pustí až prihlásenie a pravidlá v databáze (docs/database.sql)."""
import json
import logging
import urllib.error
import urllib.request

URL = "https://gkbgdtakggbftvqykcax.supabase.co"
KEY = "sb_publishable_oc5bOYm6ivh4_YHcVaXDEQ_Rm_SM5FI"
BIGGEST = 20_000_000
REASONS = {  # čo odpovie Supabase -> kód vety v appke
    "invalid_credentials": "ac_bad", "email_not_confirmed": "ac_unconfirmed", "user_already_exists": "ac_exists", "email_exists": "ac_exists", "weak_password": "ac_weak",
    "over_email_send_rate_limit": "ac_wait", "over_request_rate_limit": "ac_wait", "otp_expired": "ac_code", "flow_state_expired": "ac_code", "flow_state_not_found": "ac_code",
    "email_address_not_authorized": "ac_mail", "email_address_invalid": "ac_email", "same_password": "ac_same", "signup_disabled": "ac_invite", "email_provider_disabled": "ac_invite",
}
LOST = {"refresh_token_not_found", "refresh_token_already_used", "session_not_found", "session_expired", "user_not_found", "user_banned", "bad_jwt"}  # prihlásenie už neplatí


class CloudError(Exception):
    """code je kód vety v appke, lost znamená, že sa treba prihlásiť znova."""
    def __init__(self, code, detail="", lost=False):
        super().__init__(code)
        self.code, self.detail, self.lost = code, detail, lost


def reason(code, text, status=400):
    """Chyba zo Supabase ako CloudError."""
    if "Database error saving new user" in text:  # registráciu odmietlo pravidlo v databáze
        return CloudError("ac_invite", text)
    if "Error sending" in text:
        return CloudError("ac_mail", text)
    known = "ac_wait" if status == 429 else REASONS.get(code, "ac_other")
    return CloudError(known, code or text or str(status), code in LOST or status == 401)


def call(method, path, data=None, token=None, prefer=None, timeout=20):
    """Jedna požiadavka. Vráti rozbalený JSON alebo None pri prázdnej odpovedi."""
    headers = {"apikey": KEY, "User-Agent": "Mozilla/5.0", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if prefer:
        headers["Prefer"] = prefer
    request = urllib.request.Request(URL + path, method=method, headers=headers, data=None if data is None else json.dumps(data, ensure_ascii=False).encode())
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            raw = answer.read(BIGGEST)
        return json.loads(raw) if raw.strip() else None
    except urllib.error.HTTPError as e:
        try:
            said = json.loads(e.read(100_000))
        except ValueError:
            said = {}
        said = said if isinstance(said, dict) else {}
        code, text = said.get("error_code") or said.get("code"), said.get("msg") or said.get("message") or said.get("error_description") or ""
        logging.warning("Supabase odmietlo %s: %s %s", path.split("?")[0], e.code, code)
        if e.code >= 500 and not text:
            raise CloudError("ac_offline") from e
        raise reason(str(code or ""), str(text), e.code) from e
    except (OSError, ValueError) as e:
        raise CloudError("ac_offline", type(e).__name__) from e
