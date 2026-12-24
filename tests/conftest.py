import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


import pytest


@pytest.fixture(autouse=True)
def fresh_quota(tmp_path, monkeypatch):
    """Every test gets its own empty database (no personal codes unless a test adds them)."""
    from ytext import quota as Q, server
    monkeypatch.setattr(server, "_quota", Q.Quota(Q.Store(url="", path=str(tmp_path / "q.db"))))
    monkeypatch.setattr(server, "_out_today", {"day": None, "models": set()})
    monkeypatch.setattr(server, "_cooldown", {})
    monkeypatch.setattr(server, "limiter", server.Limiter())  # wrong-code counts start at zero
    monkeypatch.setattr(Q, "BATCHES", 4)  # the batch maths is tested with 4 batches; one 24-hour batch has its own test
    monkeypatch.setattr(Q, "BATCH_SECONDS", 6 * 3600)
    monkeypatch.setattr(server, "SIGNUP", False)  # tests switch in-app sign-up on where they need it
    monkeypatch.delenv("YTEXT_DAILY_REQUESTS", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)


@pytest.fixture
def fake_gemini(monkeypatch):
    from ytext import server as srv
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("YTEXT_AI_PROVIDER", raising=False)
    monkeypatch.delenv("YTEXT_GEMINI_MODEL", raising=False)
    monkeypatch.setattr(srv, "_gemini_models", ["gemini-3.0-flash", "gemini-3.0-flash-lite"])
    monkeypatch.setattr(srv, "_cooldown", {})
    monkeypatch.setattr(srv, "limiter", srv.Limiter())
    replies, sent = {}, []

    def fake(path, body=None, timeout=300):
        model = path.split("/")[1].split(":")[0]
        sent.append(model)
        r = replies[model].pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(srv, "_gemini", fake)
    return replies, sent
