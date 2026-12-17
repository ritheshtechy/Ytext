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
    monkeypatch.setattr(server, "SIGNUP", False)  # tests switch in-app sign-up on where they need it
    monkeypatch.delenv("YTEXT_DAILY_REQUESTS", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
