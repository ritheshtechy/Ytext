"""Protections for running YText on the open internet."""
from fastapi.testclient import TestClient

from ytext import server


def test_security_headers_and_no_api_docs():
    c = TestClient(server.app)
    r = c.get("/")
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert c.get("/api/health").headers["cache-control"] == "no-store"
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert c.get(path).status_code == 404


def test_guessing_personal_codes_is_stopped(monkeypatch):
    monkeypatch.setattr(server, "SIGNUP", True)
    real = server.quota().store.add_user("Asha")["code"]
    c = TestClient(server.app)
    me = lambda code, ip="1.2.3.4": c.get("/api/me", headers={"X-YText-User": code, "CF-Connecting-IP": ip})
    wrong = [f"{n:06d}" for n in range(server.BAD_CODES_PER_HOUR + 1) if f"{n:06d}" != real]
    for code in wrong[:server.BAD_CODES_PER_HOUR]:
        assert me(code).status_code == 401
    assert me(wrong[-1]).status_code == 429      # this connection is blocked now ...
    assert me(real).status_code == 429           # ... even with a right guess
    assert me(real, "5.6.7.8").status_code == 200  # other people are not affected


def test_guessing_the_owner_key_is_stopped(monkeypatch):
    monkeypatch.setattr(server, "ADMIN_KEY", "a-long-owner-key-123")
    c = TestClient(server.app)
    get = lambda key: c.get("/api/admin/state", headers={"X-YText-Admin": key, "CF-Connecting-IP": "9.9.9.9"})
    for i in range(10):
        assert get(f"guess{i}").status_code == 401
    assert get("a-long-owner-key-123").status_code == 429


def test_signups_are_limited_for_the_whole_site(monkeypatch):
    monkeypatch.setattr(server, "SIGNUP", True)
    monkeypatch.setattr(server, "MAX_USERS", 100)
    c = TestClient(server.app)
    codes = [c.post("/api/signup", json={}, headers={"CF-Connecting-IP": f"10.0.0.{i}"}).status_code
             for i in range(server.SIGNUPS_PER_HOUR_ALL + 1)]
    assert codes[:-1] == [200] * server.SIGNUPS_PER_HOUR_ALL and codes[-1] == 429


def test_cloudflare_address_is_used_over_spoofable_headers():
    class R:
        headers = {"cf-connecting-ip": "1.1.1.1", "x-forwarded-for": "6.6.6.6", "true-client-ip": "7.7.7.7"}
        client = None
    assert server.visitor(R()) == "1.1.1.1"


def test_an_old_code_sent_again_does_not_block_a_shared_wifi(monkeypatch):
    """A deleted user's app keeps sending its old code; others on the same connection must keep working."""
    monkeypatch.setattr(server, "SIGNUP", True)
    real = server.quota().store.add_user("Asha")["code"]
    c = TestClient(server.app)
    old = "000000" if real != "000000" else "000001"
    for _ in range(server.BAD_CODES_PER_HOUR * 3):
        assert c.get("/api/me", headers={"X-YText-User": old, "CF-Connecting-IP": "1.2.3.4"}).status_code == 401
    assert c.get("/api/me", headers={"X-YText-User": real, "CF-Connecting-IP": "1.2.3.4"}).status_code == 200
