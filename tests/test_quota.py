"""The fair-use batches (ytext/quota.py): 4 batches of 6 hours, base share, shared carry-over, 3x cap,
first-come in the last batch, and never more than D a day."""
import types
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from ytext import quota as Q, server

IST = Q.ZoneInfo("Asia/Kolkata")
at = lambda s: datetime.fromisoformat(s).replace(tzinfo=IST).timestamp()  # India time -> timestamp


@pytest.fixture
def q(tmp_path, monkeypatch):
    monkeypatch.setenv("YTEXT_DAILY_REQUESTS", "2000")  # Google's total; D = 90% = 1800
    return Q.Quota(Q.Store(url="", path=str(tmp_path / "q.db")))


def users(q, n=20):
    return [q.store.add_user(f"User {i + 1}")["code"] for i in range(n)]


def use(q, code, n, now):
    for _ in range(n):
        q.reserve(code, now)


def test_batches_start_at_google_reset_india_time():
    # winter: Google's reset (midnight US Pacific) is 1:30 PM in India
    for t, batch in [("2026-12-17T13:30:00", 0), ("2026-12-17T19:29:00", 0), ("2026-12-17T19:30:00", 1),
                     ("2026-12-18T01:30:00", 2), ("2026-12-18T07:30:00", 3), ("2026-12-18T13:29:00", 3),
                     ("2026-12-18T13:30:00", 0)]:
        assert Q.day_info(at(t))["batch"] == batch, t
    # summer: 12:30 PM
    assert Q.day_info(at("2026-07-01T12:30:00"))["batch"] == 0 and Q.day_info(at("2026-07-01T12:29:00"))["batch"] == 3
    # a daylight-saving day has 23 hours: the last batch is 5 hours long
    d = Q.day_info(at("2026-03-09T09:00:00"))
    assert d["batch"] == 3 and round((d["batch_end"] - d["batch_start"]) / 3600) == 5


def test_base_share_and_lecture_hours(q):
    codes = users(q)
    a = q.allowance(codes[0], at("2026-12-17T14:00:00"))
    assert a["d"] == 1800 and a["base"] == 22 and a["left"] == 22 and a["cap"] == 67  # 1800/4/20 = 22.5
    assert a["lecture_hours_left"] == 3.1 and a["batch"] == 1


def test_shared_carry_over_example_from_the_plan(q):
    codes = users(q)
    b1 = at("2026-12-17T15:00:00")
    for c in codes[:5]:
        use(q, c, 22, b1)            # 5 users use all of theirs
    for c in codes[5:15]:
        use(q, c, 11, b1)            # 10 use half
    with pytest.raises(Q.LimitReached):
        q.reserve(codes[0], b1)      # their own share is used up in batch 1
    # batch 2: 450 - 220 = 230 unused -> shared equally: 22.5 + 11.5 = 34 each
    b2 = at("2026-12-17T20:00:00")
    a = q.allowance(codes[0], b2)
    assert a["carry_in"] == 230 and a["left"] == 34
    for c in codes:
        use(q, c, 34, b2)
    # batch 3: everything was used -> normal again
    b3 = at("2026-12-18T02:00:00")
    assert q.allowance(codes[0], b3)["carry_in"] == 0 and q.allowance(codes[0], b3)["left"] == 22


def test_cap_stops_one_user_taking_the_carry_over(q):
    codes = users(q, 2)              # 2 users: pool 450 per batch, base 225, cap 675
    use(q, codes[0], 10, at("2026-12-17T15:00:00"))   # batch 1: 440 unused
    a = q.allowance(codes[1], at("2026-12-17T20:00:00"))
    assert a["carry_in"] == 440 and a["left"] == 445   # 225 + 440/2
    # nobody uses batch 2 either: batch 3 would be 225 + 890/2 = 670, still under the cap ...
    assert q.allowance(codes[1], at("2026-12-18T02:00:00"))["left"] == 670
    # ... with 3 users (base 150, cap 450) the carry-over share would be 150 + 297 = 447: still capped at 450 max
    q.store.add_user("third")
    a = q.allowance(codes[1], at("2026-12-18T02:00:00"))
    assert a["cap"] == 450 and a["left"] <= 450


def test_cap_binds_after_idle_batches(tmp_path, monkeypatch):
    monkeypatch.setenv("YTEXT_DAILY_REQUESTS", "2000")
    q = Q.Quota(Q.Store(url="", path=str(tmp_path / "c.db")))
    codes = users(q, 1)               # 1 user: pool 450, base 450, cap 1350
    a = q.allowance(codes[0], at("2026-12-18T02:00:00"))  # batches 1-2 idle: 450 + 900 carried
    assert a["carry_in"] == 900 and a["left"] == 1350 == a["cap"]


def test_last_batch_is_first_come_within_cap(q):
    codes = users(q)
    b4 = at("2026-12-18T08:00:00")
    a = q.allowance(codes[0], b4)
    assert a["first_come"] and a["left"] == 67          # whole pool open, limited by the cap
    use(q, codes[0], 67, b4)
    with pytest.raises(Q.LimitReached):
        q.reserve(codes[0], b4)


def test_day_never_exceeds_d(q):
    codes = users(q, 3)
    total = 0
    for t in ["2026-12-17T15:00:00", "2026-12-17T21:00:00", "2026-12-18T03:00:00", "2026-12-18T09:00:00"]:
        for c in codes:
            while True:
                try:
                    q.reserve(c, at(t))
                    total += 1
                except Q.LimitReached:
                    break
    assert total <= 1800
    assert total >= 1790  # and almost nothing is wasted when everyone uses everything


def test_learned_google_limit(tmp_path, monkeypatch):
    monkeypatch.delenv("YTEXT_DAILY_REQUESTS", raising=False)
    q = Q.Quota(Q.Store(url="", path=str(tmp_path / "q.db")))
    assert q.google_daily() == (Q.DEFAULT_DAILY, "cautious default until Google's limit is known")
    for _ in range(250):
        q.store.model_ok("2026-12-17", "gemini-3.5-flash-lite")
    q.store.model_limited("2026-12-17", "gemini-3.5-flash-lite")
    q.store.model_limited("2026-12-17", "gemini-3.8-flash")        # never answered: no limit learned
    assert q.google_daily()[0] == 250 and "gemini-3.5-flash-lite 250" in q.google_daily()[1]


def test_server_codes_allowance_and_refund(monkeypatch):
    q = server.quota()
    monkeypatch.setenv("YTEXT_DAILY_REQUESTS", "80")    # D = 72, 1 user: base 18
    monkeypatch.setattr(server, "ADMIN_KEY", "owner-secret")
    c = TestClient(server.app)
    assert c.get("/api/health").json()["user_codes"] is False
    # owner creates users
    assert c.post("/api/admin/users", json={"names": ["Ravi"]}).status_code == 401
    r = c.post("/api/admin/users", json={"names": ["Ravi"]}, headers={"X-YText-Admin": "owner-secret"}).json()
    code = r["created"][0]["code"]
    assert len(code) == 6 and code.isdigit()
    assert c.get("/api/health").json()["user_codes"] is True
    # AI needs the code now
    body = {"task": "readable", "text": "um hello"}
    assert c.post("/api/task", json=body).json()["detail"] == "user_code"
    assert c.post("/api/task", json=body, headers={"X-YText-User": "000000"}).status_code == 401
    me = c.get("/api/me", headers={"X-YText-User": code}).json()
    assert me["name"] == "Ravi" and me["batches"] == 4
    start = me["left"]   # 18, plus carry-over from earlier batches when the test runs later in the day
    assert start >= 18 and start == (start if me["first_come"] else me["share"])
    # a successful AI answer uses 1 request; a failed one gives it back
    monkeypatch.setattr(server, "ask_ai", lambda p, accept=None: "clean")
    assert c.post("/api/task", json=body, headers={"X-YText-User": code}).json()["text"] == "clean"

    def busy(p, accept=None):
        raise server.HTTPException(503, "busy")
    monkeypatch.setattr(server, "ask_ai", busy)
    assert c.post("/api/task", json=body, headers={"X-YText-User": code}).status_code == 503
    assert c.get("/api/me", headers={"X-YText-User": code}).json()["left"] == start - 1
    # used up: 429 with when it refills
    monkeypatch.setattr(server, "ask_ai", lambda p, accept=None: "clean")
    for _ in range(start - 1):
        assert c.post("/api/task", json=body, headers={"X-YText-User": code}).status_code == 200
    r = c.post("/api/task", json=body, headers={"X-YText-User": code})
    assert r.status_code == 429 and r.json()["detail"]["code"] == "batch_limit" and r.json()["detail"]["next_batch_at"] > 0
    # owner view and switching a user off
    st = c.get("/api/admin/state", headers={"X-YText-Admin": "owner-secret"}).json()
    assert st["plan"]["d"] == 72 and st["users"][0]["now"]["left"] == 0 and sum(st["users"][0]["used"]) == start
    assert c.post(f"/api/admin/users/{code}", json={"active": False}, headers={"X-YText-Admin": "owner-secret"}).status_code == 200
    assert c.get("/api/health").json()["user_codes"] is False   # nobody active: codes off again


def test_in_app_signup(monkeypatch):
    monkeypatch.setattr(server, "SIGNUP", True)
    monkeypatch.setattr(server, "MAX_USERS", 3)
    monkeypatch.setattr(server, "limiter", server.Limiter())
    monkeypatch.setenv("YTEXT_DAILY_REQUESTS", "1000")
    monkeypatch.setattr(server, "ask_ai", lambda p, accept=None: "clean")
    c = TestClient(server.app)
    h = c.get("/api/health").json()
    assert h["user_codes"] is True and h["signup"] is True and h["seats_left"] == 3
    body = {"task": "readable", "text": "um hello"}
    assert c.post("/api/task", json=body).json()["detail"] == "user_code"   # sign-up on: AI needs a code from the start
    ip = lambda n: {"True-Client-IP": f"10.0.0.{n}"}
    r = c.post("/api/signup", json={"name": "  Priya  "}, headers=ip(1)).json()
    assert r["name"] == "Priya" and len(r["code"]) == 6 and r["code"].isdigit()
    assert c.post("/api/task", json=body, headers={"X-YText-User": r["code"]}).json()["text"] == "clean"
    assert c.post("/api/signup", json={}, headers=ip(2)).json()["name"] == "User 2"     # a name is optional
    # a few per connection per hour
    for _ in range(2):
        c.post("/api/signup", json={"name": "x"}, headers=ip(3))
    assert c.get("/api/health").json()["seats_left"] == 0
    r = c.post("/api/signup", json={"name": "late"}, headers=ip(4))
    assert r.status_code == 409 and "full" in r.json()["detail"]                       # seats full
    # the owner frees a seat by turning someone off
    q = server.quota()
    q.store.set_user(q.store.users()[-1]["code"], active=False)
    assert c.post("/api/signup", json={"name": "late"}, headers=ip(4)).status_code == 200
    # with free seats, one connection can still only create a few codes an hour
    monkeypatch.setattr(server, "MAX_USERS", 50)
    assert [c.post("/api/signup", json={"name": "spam"}, headers=ip(5)).status_code for _ in range(4)] == [200, 200, 200, 429]
    monkeypatch.setattr(server, "SIGNUP", False)
    assert c.post("/api/signup", json={"name": "x"}).status_code == 403


def test_shares_count_only_recent_users(q):
    codes = users(q, 20)
    now = at("2026-12-17T15:00:00")
    for c in codes[5:]:          # 15 people signed up weeks ago and never came back
        q.store.touch(c, now - 30 * 86400)
    a = q.allowance(codes[0], now)
    assert a["users"] == 5 and a["base"] == 90 and a["left"] == 90   # 1800 / 4 / 5
    q.reserve(codes[6], now)     # one of them comes back: counts again at once
    assert q.allowance(codes[0], now)["users"] == 6


def test_old_database_without_last_seen(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.db")
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE ytext_users (code TEXT PRIMARY KEY, name TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, "
                "created REAL NOT NULL)")
    con.execute("INSERT INTO ytext_users VALUES ('123456', 'Old user', 1, 0)")
    con.commit(); con.close()
    st = Q.Store(url="", path=path)        # the new column is added, old users are kept
    assert st.users()[0]["code"] == "123456" and st.users()[0]["last_seen"] is None
    st.touch("123456")
    assert st.recent_users() == 1


def test_usage_screen_shows_the_batch_plan_total(monkeypatch):
    monkeypatch.setattr(server, "SIGNUP", True)
    monkeypatch.setenv("YTEXT_DAILY_REQUESTS", "1000")
    u = TestClient(server.app).get("/api/usage").json()
    assert u["site_cap"] == 900 and u["google_daily"] == 1000 and u["site_today"] == 0


def test_one_24_hour_batch(tmp_path, monkeypatch):
    """The default: one batch from Google's reset (1:30 PM India time in winter) to the next."""
    monkeypatch.setattr(Q, "BATCHES", 1)
    monkeypatch.setattr(Q, "BATCH_SECONDS", 24 * 3600)
    for t in ("2026-01-15T00:00:00", "2026-01-15T09:00:00", "2026-01-15T23:59:00"):
        d = Q.day_info(at(t))
        assert d["batch"] == 0 and d["batch_start"] == d["day_start"] and d["batch_end"] == d["reset_at"], t
    monkeypatch.setenv("YTEXT_DAILY_REQUESTS", "60")
    q = Q.Quota(Q.Store(url="", path=str(tmp_path / "one.db")))
    a, b = q.store.add_user("A")["code"], q.store.add_user("B")["code"]
    now = at("2026-01-15T10:00:00")
    q.store.touch(a, now); q.store.touch(b, now)
    p = q.plan(now)
    assert p["d"] == 54 and len(p["batches"]) == 1 and p["base"] == 27   # 54 a day shared by 2 active users
    al = q.allowance(a, now)
    assert al["batches"] == 1 and al["first_come"] and al["left"] == 54 and al["next_batch_at"] == p["reset_at"]
    for _ in range(54):
        q.reserve(a, now)                                  # cap 3 x 27 = 81: A may use the whole unused day
    assert q.allowance(b, now)["left"] == 0                 # first come: the day's 54 are gone
    with pytest.raises(Q.LimitReached) as e:
        q.reserve(b, now)
    assert server.limit_detail(e.value.info)["message"].startswith("You've used your AI allowance for today")
