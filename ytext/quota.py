"""Fair use of the day's free AI allowance among a group of users with personal 6-digit codes.

The day (Google's: from midnight US Pacific, 1:30 PM India time in winter) is one 24-hour batch
(YTEXT_BATCHES can split it into more, e.g. 4 batches of 6 hours).

  D      requests the whole group may use per day (YTEXT_DAILY_REQUESTS, else learned from Google's
         limits as they are reached, else a cautious default), with a 10% margin kept spare
  N      active users who used YText in the last 7 days (people who signed up and stopped don't shrink the shares)
  base   D / batches / N: each user's own share of a batch
  carry  what the group left unused in the previous batch; it is shared equally in the next batch
  cap    nobody gets more than 3 x base in one batch
  last   in the last batch (with one batch: all day), whatever is left in the pool is first-come (still within the cap), because
         Google's daily allowance resets after it and unused requests would be lost

Carry-over only moves allowance between batches, so the day's total never goes above D.
1 hour of lecture in AI mode is about 7 requests.
"""
from __future__ import annotations

import math
import os
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")
BATCHES = max(1, min(24, int(os.environ.get("YTEXT_BATCHES", "1") or 1)))  # one 24-hour batch by default
BATCH_SECONDS = 24 * 3600 // BATCHES
CAP = 3
MARGIN = 0.9
DEFAULT_DAILY = 400            # Google's daily total assumed until it's set or learned
REQUESTS_PER_LECTURE_HOUR = 7
RECENT_DAYS = 7               # a user counts in the shares if they used YText in this many days


class LimitReached(Exception):
    def __init__(self, info: dict):
        self.info = info


# ------------------------------------------------------------------ time
def day_info(now: Optional[float] = None) -> dict:
    now = time.time() if now is None else now
    d = datetime.fromtimestamp(now, PACIFIC)
    start = d.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)                       # 23 or 25 hours on daylight-saving days
    s, e = start.timestamp(), end.timestamp()
    batch = min(BATCHES - 1, int((now - s) // BATCH_SECONDS))
    b_start = s + batch * BATCH_SECONDS
    b_end = e if batch == BATCHES - 1 else b_start + BATCH_SECONDS
    return {"day": start.date().isoformat(), "batch": batch, "day_start": s, "reset_at": e,
            "batch_start": b_start, "batch_end": b_end}


# ------------------------------------------------------------------ storage (SQLite at home, Postgres online)
class Store:
    def __init__(self, url: Optional[str] = None, path: Optional[str] = None):
        url = url if url is not None else os.environ.get("DATABASE_URL", "")
        self.pg = url.startswith(("postgres://", "postgresql://"))
        self.url = url
        self.lock = threading.RLock()
        self._conn = None
        self.path = path or os.environ.get("YTEXT_DB", "ytext-data.db")
        self.persistent = self.pg or path is not None or "YTEXT_DB" in os.environ or not os.environ.get("RENDER")
        self._init()

    def _connect(self):
        if self.pg:
            import psycopg

            # prepare_threshold=None: no prepared statements, so poolers that share connections between
            # clients (Supabase "Transaction pooler", port 6543; PgBouncer) work as well as direct connections
            return psycopg.connect(self.url, connect_timeout=15, prepare_threshold=None)
        c = sqlite3.connect(self.path, check_same_thread=False)
        c.execute("PRAGMA journal_mode=WAL")
        return c

    def q(self, sql: str, args: tuple = ()) -> list:
        if self.pg:
            sql = sql.replace("?", "%s")
        with self.lock:
            for attempt in range(2):
                try:
                    if self._conn is None:
                        self._conn = self._connect()
                    cur = self._conn.cursor()
                    cur.execute(sql, args)
                    rows = cur.fetchall() if cur.description else []
                    self._conn.commit()
                    return rows
                except Exception:
                    try:
                        self._conn.close()
                    except Exception:
                        pass
                    self._conn = None
                    if attempt:  # online databases close idle connections: reconnect once
                        raise
        return []

    def _init(self) -> None:
        self.q("CREATE TABLE IF NOT EXISTS ytext_users (code TEXT PRIMARY KEY, name TEXT NOT NULL, "
               "active INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL)")
        self.q("CREATE TABLE IF NOT EXISTS ytext_usage (day TEXT NOT NULL, batch INTEGER NOT NULL, code TEXT NOT NULL, "
               "requests INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (day, batch, code))")
        self.q("CREATE TABLE IF NOT EXISTS ytext_models (day TEXT NOT NULL, model TEXT NOT NULL, "
               "requests INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (day, model))")
        self.q("CREATE TABLE IF NOT EXISTS ytext_meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
        self.q("CREATE TABLE IF NOT EXISTS ytext_quality (day TEXT NOT NULL, model TEXT NOT NULL, answers INTEGER NOT NULL "
               "DEFAULT 0, good INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (day, model))")
        try:  # added later: when each user last used YText
            self.q("ALTER TABLE ytext_users ADD COLUMN last_seen REAL")
        except Exception:
            pass

    # users
    def users(self, active_only: bool = False) -> list[dict]:
        rows = self.q("SELECT code, name, active, created, last_seen FROM ytext_users" +
                      (" WHERE active = 1" if active_only else "") + " ORDER BY created, name")
        return [{"code": r[0], "name": r[1], "active": bool(r[2]), "created": r[3], "last_seen": r[4]} for r in rows]

    def touch(self, code: str, now: Optional[float] = None) -> None:
        self.q("UPDATE ytext_users SET last_seen = ? WHERE code = ?", (time.time() if now is None else now, code))

    def recent_users(self, now: Optional[float] = None) -> int:
        since = (time.time() if now is None else now) - RECENT_DAYS * 86400
        return self.q("SELECT COUNT(*) FROM ytext_users WHERE active = 1 AND last_seen >= ?", (since,))[0][0]

    def active_count(self) -> int:
        return self.q("SELECT COUNT(*) FROM ytext_users WHERE active = 1")[0][0]

    def user(self, code: str) -> Optional[dict]:
        rows = self.q("SELECT code, name, active FROM ytext_users WHERE code = ?", (code,))
        return {"code": rows[0][0], "name": rows[0][1], "active": bool(rows[0][2])} if rows else None

    def add_user(self, name: str) -> dict:
        with self.lock:
            taken = {u["code"] for u in self.users()}
            if len(taken) >= 900000:
                raise ValueError("no codes left")
            while True:
                code = f"{secrets.randbelow(900000) + 100000}"
                if code not in taken:
                    break
            self.q("INSERT INTO ytext_users (code, name, active, created, last_seen) VALUES (?, ?, 1, ?, ?)",
                   (code, name, time.time(), time.time()))
            return {"code": code, "name": name, "active": True}

    def set_user(self, code: str, active: Optional[bool] = None, name: Optional[str] = None) -> None:
        if active is not None:
            self.q("UPDATE ytext_users SET active = ? WHERE code = ?", (1 if active else 0, code))
        if name:
            self.q("UPDATE ytext_users SET name = ? WHERE code = ?", (name, code))

    def delete_user(self, code: str) -> None:
        self.q("DELETE FROM ytext_users WHERE code = ?", (code,))

    # usage
    def batch_usage(self, day: str, batch: int) -> dict:
        return {r[0]: r[1] for r in self.q("SELECT code, requests FROM ytext_usage WHERE day = ? AND batch = ?", (day, batch))}

    def day_usage(self, day: str) -> list:
        return self.q("SELECT batch, code, requests FROM ytext_usage WHERE day = ?", (day,))

    def add_usage(self, day: str, batch: int, code: str, n: int) -> None:
        self.q("INSERT INTO ytext_usage (day, batch, code, requests) VALUES (?, ?, ?, ?) "
               "ON CONFLICT (day, batch, code) DO UPDATE SET requests = ytext_usage.requests + excluded.requests",
               (day, batch, code, n))

    # Google's limits, learned per model when one is reached
    def model_ok(self, day: str, model: str) -> None:
        self.q("INSERT INTO ytext_models (day, model, requests) VALUES (?, ?, 1) "
               "ON CONFLICT (day, model) DO UPDATE SET requests = ytext_models.requests + 1", (day, model))

    def model_limited(self, day: str, model: str) -> None:
        rows = self.q("SELECT requests FROM ytext_models WHERE day = ? AND model = ?", (day, model))
        n = rows[0][0] if rows else 0
        if n > 0:  # the count when Google said "used up for today" is that model's daily limit
            old = self.get("limit:" + model)
            if old is None or n > int(old):
                self.put("limit:" + model, str(n))

    # answer quality per model: good = passed YText's checks (right language, complete) with no repair needed
    def add_quality(self, day: str, model: str, good: bool) -> None:
        self.q("INSERT INTO ytext_quality (day, model, answers, good) VALUES (?, ?, 1, ?) ON CONFLICT (day, model) DO "
               "UPDATE SET answers = ytext_quality.answers + 1, good = ytext_quality.good + excluded.good",
               (day, model, 1 if good else 0))

    def quality(self, since_day: str) -> dict:
        rows = self.q("SELECT model, SUM(answers), SUM(good) FROM ytext_quality WHERE day >= ? GROUP BY model", (since_day,))
        return {r[0]: (int(r[1]), int(r[2])) for r in rows}

    def learned_limits(self) -> dict:
        return {r[0][6:]: int(r[1]) for r in self.q("SELECT k, v FROM ytext_meta WHERE k LIKE ?", ("limit:%",))}

    def get(self, k: str) -> Optional[str]:
        rows = self.q("SELECT v FROM ytext_meta WHERE k = ?", (k,))
        return rows[0][0] if rows else None

    def put(self, k: str, v: str) -> None:
        self.q("INSERT INTO ytext_meta (k, v) VALUES (?, ?) ON CONFLICT (k) DO UPDATE SET v = excluded.v", (k, v))


# ------------------------------------------------------------------ the batch engine
class Quota:
    def __init__(self, store: Store):
        self.store = store
        self.lock = threading.Lock()
        self.uses_model = lambda model: True  # the server limits this to the models it uses

    def enabled(self) -> bool:
        return bool(self.store.q("SELECT 1 FROM ytext_users WHERE active = 1 LIMIT 1"))

    def google_daily(self) -> tuple[int, str]:
        env = os.environ.get("YTEXT_DAILY_REQUESTS", "").strip()
        if env.isdigit() and int(env) > 0:
            return int(env), "set by you (YTEXT_DAILY_REQUESTS)"
        learned = {m: n for m, n in self.store.learned_limits().items() if self.uses_model(m)}
        if learned:
            return sum(learned.values()), "learned from Google's limits: " + ", ".join(f"{m} {n}" for m, n in learned.items())
        return DEFAULT_DAILY, "cautious default until Google's limit is known"

    def plan(self, now: Optional[float] = None) -> dict:
        """The whole group's picture for today: D, base, and each batch's pool, use and carry-over."""
        t = day_info(now)
        google, source = self.google_daily()
        d = math.floor(google * MARGIN)
        recent = self.store.recent_users(now)
        n = max(1, recent)  # at least 1, so the shares can always be worked out
        base = d / BATCHES / n
        per_batch = [0] * BATCHES
        per_user = {}
        for b, code, req in self.store.day_usage(t["day"]):
            if 0 <= b < BATCHES:
                per_batch[b] += req
                per_user.setdefault(code, [0] * BATCHES)[b] += req
        batches, carry = [], 0.0
        for b in range(BATCHES):
            pool = d / BATCHES + carry
            used = per_batch[b]
            batches.append({"batch": b, "pool": pool, "carry_in": carry, "used": used,
                            "start": t["day_start"] + b * BATCH_SECONDS,
                            "end": t["reset_at"] if b == BATCHES - 1 else t["day_start"] + (b + 1) * BATCH_SECONDS})
            carry = max(0.0, pool - used) if b < t["batch"] else 0.0
        return {**t, "google_daily": google, "d": d, "source": source, "users": n, "recent": recent,
                "base": base, "cap": CAP * base,
                "batches": batches, "per_user": per_user, "used_today": sum(per_batch)}

    def allowance(self, code: str, now: Optional[float] = None, plan: Optional[dict] = None) -> dict:
        p = plan or self.plan(now)
        b = p["batches"][p["batch"]]
        mine = p["per_user"].get(code, [0] * BATCHES)[p["batch"]]
        share = min(p["base"] + b["carry_in"] / p["users"], p["cap"])
        pool_left = max(0.0, b["pool"] - b["used"])
        if p["batch"] == BATCHES - 1:   # last batch: what's left is first-come, within the cap
            limit = mine + min(pool_left, max(0.0, p["cap"] - mine))
        else:
            limit = mine + min(pool_left, max(0.0, share - mine))
        left = max(0, math.floor(limit - mine + 1e-9))
        nxt = p["batch_end"]
        return {"batch": p["batch"] + 1, "batches": BATCHES, "batch_start": p["batch_start"], "batch_end": p["batch_end"],
                "next_batch_at": nxt, "reset_at": p["reset_at"], "used": mine, "left": left,
                "share": math.floor(share + 1e-9), "base": math.floor(p["base"] + 1e-9), "cap": math.floor(p["cap"] + 1e-9),
                "carry_in": math.floor(b["carry_in"] + 1e-9), "first_come": p["batch"] == BATCHES - 1,
                "lecture_hours_left": round(left / REQUESTS_PER_LECTURE_HOUR, 1),
                "requests_per_lecture_hour": REQUESTS_PER_LECTURE_HOUR, "users": p["users"], "d": p["d"]}

    def reserve(self, code: str, now: Optional[float] = None) -> tuple[str, int]:
        """Take one request from the user's allowance before asking the AI; give it back if the AI fails."""
        with self.lock:
            self.store.touch(code, now)
            a = self.allowance(code, now)
            if a["left"] < 1:
                raise LimitReached(a)
            t = day_info(now)
            self.store.add_usage(t["day"], t["batch"], code, 1)
            return t["day"], t["batch"]

    def refund(self, code: str, slot: tuple[str, int]) -> None:
        with self.lock:
            self.store.add_usage(slot[0], slot[1], code, -1)
