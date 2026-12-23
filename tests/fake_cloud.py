"""Supabase naoko: účty, prihlásenia a tabuľky v pamäti. Testy tak nikomu nič neposielajú."""
import itertools
import json
from urllib.parse import parse_qs, urlsplit

from account.cloud import CloudError, reason

CODE = "12345678"


class FakeCloud:
    def __init__(self):
        self.users, self.access, self.refresh, self.tables = {}, {}, {}, {"profiles": {}, "settings": {}, "searches": {}, "saved": {}}
        self.count, self.asked, self.offline, self.invited, self.google = itertools.count(1), [], False, None, True

    def add(self, email, password=None, confirmed=True):
        number = next(self.count)
        self.users[email] = {"id": "00000000-0000-0000-0000-%012d" % number, "email": email, "password": password, "confirmed": confirmed, "challenge": None}
        return self.users[email]

    def remove(self, email):
        """Účet zmazal správca. Vydané prístupové kľúče ešte platia, tak ako v Supabase."""
        user = self.users.pop(email)
        self.refresh = {k: v for k, v in self.refresh.items() if v != email}
        for table in self.tables.values():
            for key in [k for k, r in table.items() if r["user_id"] == user["id"]]:
                del table[key]

    def session(self, user):
        number = next(self.count)
        self.access["access-%d" % number] = self.refresh["refresh-%d" % number] = user["email"]
        return {"access_token": "access-%d" % number, "refresh_token": "refresh-%d" % number, "expires_in": 3600,
                "user": {"id": user["id"], "email": user["email"], "app_metadata": {"providers": ["email" if user["password"] else "google"]}}}

    def call(self, method, path, data=None, token=None, prefer=None, timeout=20):
        data = json.loads(json.dumps(data))
        parts = urlsplit(path)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        self.asked.append((method, parts.path, data, query))
        if self.offline:
            raise CloudError("ac_offline")
        if parts.path.startswith("/rest/v1/"):
            if token not in self.access:
                raise reason("bad_jwt", "", 401)
            return self.rest(method, parts.path[9:], data, query, self.users.get(self.access[token]) or {"id": None}, prefer)
        return getattr(self, "auth_" + parts.path[9:])(data, query, token)

    def auth_settings(self, data, query, token):
        return {"external": {"google": self.google, "email": True}}

    def auth_signup(self, data, query, token):
        if data["email"] in self.users and self.users[data["email"]]["confirmed"]:
            return {"id": "x", "identities": []}
        if self.invited is not None and data["email"] not in self.invited:
            raise reason("unexpected_failure", "Database error saving new user", 500)
        user = self.add(data["email"], data["password"], confirmed=False)
        user["challenge"] = data["code_challenge"]
        return {"id": user["id"], "identities": [{}]}

    def auth_token(self, data, query, token):
        kind = query["grant_type"]
        if kind == "password":
            user = self.users.get(data["email"])
            if not user or user["password"] != data["password"]:
                raise reason("invalid_credentials", "")
            if not user["confirmed"]:
                raise reason("email_not_confirmed", "")
            return self.session(user)
        if kind == "refresh_token":
            if data["refresh_token"] not in self.refresh:
                raise reason("refresh_token_not_found", "")
            return self.session(self.users[self.refresh.pop(data["refresh_token"])])
        email = data["auth_code"][5:]  # auth_code je „code-“ a e-mail
        import base64
        import hashlib
        if email not in self.users or base64.urlsafe_b64encode(hashlib.sha256(data["code_verifier"].encode()).digest()).rstrip(b"=").decode() != self.users[email]["challenge"]:
            raise reason("flow_state_not_found", "")
        self.users[email]["confirmed"] = True
        return self.session(self.users[email])

    def auth_verify(self, data, query, token):
        if data["token"] != CODE or data["email"] not in self.users:
            raise reason("otp_expired", "", 403)
        self.users[data["email"]]["confirmed"] = True
        return self.session(self.users[data["email"]])

    def auth_recover(self, data, query, token):
        if data["email"] in self.users:
            self.users[data["email"]]["challenge"] = data["code_challenge"]
        return {}

    auth_resend = auth_recover

    def auth_user(self, data, query, token):
        if token not in self.access:
            raise reason("session_not_found", "", 403)
        user = self.users.get(self.access[token])
        if not user:
            raise reason("user_not_found", "", 403)
        if data is None:
            return {"id": user["id"], "email": user["email"]}
        if data["password"] == user["password"]:
            raise reason("same_password", "", 422)
        user["password"] = data["password"]
        return {}

    def auth_logout(self, data, query, token):
        email = self.access.get(token)
        for keys in (self.access, self.refresh):
            for k in [k for k, v in keys.items() if v == email and (query["scope"] == "global" or k == token or k == (token or "").replace("access", "refresh"))]:
                del keys[k]

    def rest(self, method, name, data, query, user, prefer):
        if name == "rpc/delete_account":
            for table in self.tables.values():
                for key in [k for k, r in table.items() if r["user_id"] == user["id"]]:
                    del table[key]
            del self.users[user["email"]]
            self.access = {k: v for k, v in self.access.items() if v != user["email"]}
            return None
        table = self.tables[name]
        if method == "POST":
            key = data[query["on_conflict"]]
            old = table.get(key, {})
            if user["id"] is None:
                raise reason("23503", "violates foreign key constraint", 409)
            if data["user_id"] != user["id"] or old and old["user_id"] != user["id"]:
                raise reason("42501", "new row violates row-level security policy", 403)
            table[key] = dict(old, **data, updated_at="2027-01-01T00:00:00.%06d+00:00" % next(self.count))
            return [{k: table[key][k] for k in query["select"].split(",")}] if "representation" in prefer else None
        rows = [r for r in table.values() if r["user_id"] == user["id"]]
        if "id" in query:
            rows = [r for r in rows if "eq." + r["id"] == query["id"]]
        if "deleted" in query:
            rows = [r for r in rows if not r["deleted"]]
        if "updated_at" in query:
            rows = [r for r in rows if r["updated_at"] > query["updated_at"][3:]]
        return [{k: r.get(k) for k in query["select"].split(",")} for r in sorted(rows, key=lambda r: r["updated_at"])]
