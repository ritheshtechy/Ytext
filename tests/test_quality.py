"""Flash only, one model at a time in a fixed order; each model's quality is measured and shown."""
from fastapi.testclient import TestClient

from ytext import server

TA = "கேரளா எப்போதும் சர்வதேச வர்த்தக பாதையில் மிக முக்கியமான பகுதியாக இருந்து வருகிறது."
ML = "കേരളം എല്ലായ്പ്പോഴും അന്താരാഷ്ട്ര വ്യാപാര പാതയിലെ വളരെ പ്രധാനപ്പെട്ട ഭാഗമായിരുന്നു."
EN = "Kerala has always been a very important component on the international trade route."
ok = lambda t: {"candidates": [{"content": {"parts": [{"text": t}]}, "finishReason": "STOP"}]}


def test_only_flash_models_in_order(monkeypatch):
    listed = ["gemini-3.5-flash-lite", "gemma-4-31b-it", "gemini-3.8-flash", "gemini-2.5-flash-lite", "gemini-3-flash-preview",
              "gemini-3.1-flash-lite", "gemini-3.6-flash", "gemini-3.7-flash", "gemini-flash-lite-latest", "gemma-4-26b-a4b-it"]
    monkeypatch.setattr(server, "_gemini_models", None)
    monkeypatch.delenv("YTEXT_GEMINI_MODEL", raising=False)
    monkeypatch.delenv("YTEXT_MODELS", raising=False)
    monkeypatch.setattr(server, "_gemini", lambda path, *a, **k: {"models": [
        {"name": "models/" + n, "supportedGenerationMethods": ["generateContent"]} for n in listed]})
    assert server.gemini_models() == ["gemini-3-flash-preview", "gemini-3.6-flash", "gemini-3.8-flash"]  # 3, 3.6, 3.8
    monkeypatch.setattr(server, "_gemini_models", None)
    monkeypatch.setenv("YTEXT_MODELS", "gemini-3.1-flash-lite, gemini-3.8-flash")   # the owner can choose
    assert server.gemini_models() == ["gemini-3.1-flash-lite", "gemini-3.8-flash"]


def test_quality_is_measured(fake_gemini):
    replies, sent = fake_gemini
    c = TestClient(server.app)
    tamil = {"task": "translate_text", "to": "Tamil", "text": "## " + ML}
    replies["gemini-3.0-flash"] = [ok("## " + EN), ok("## " + TA)]  # wrong language, then right: 2 answers, 1 good
    assert c.post("/api/task", json=tamil).status_code == 200
    assert server.model_quality()["gemini-3.0-flash"] == (2, 1)
    # an answer that needed its words repaired doesn't count as good
    server._cooldown.clear()
    replies["gemini-3.0-flash"] = [ok("## " + TA + " കൂടിയാണ്"), ok("കൂടിയാണ് = கூட")]
    assert c.post("/api/task", json=tamil).status_code == 200
    assert server.model_quality()["gemini-3.0-flash"] == (3, 1)


def test_low_quality_never_skips_a_model(fake_gemini):
    """One model at a time: a model below 95% is still used until it's used up; its quality is only shown."""
    replies, sent = fake_gemini
    store, day = server.quota().store, server.day_info()["day"]
    for i in range(20):                                     # 18 of 20 good = 90%
        store.add_quality(day, "gemini-3.0-flash", i < 18)
    replies["gemini-3.0-flash"] = [ok("from flash")]
    c = TestClient(server.app)
    assert c.post("/api/task", json={"task": "readable", "text": "um hello"}).json()["text"] == "from flash"
    assert sent == ["gemini-3.0-flash"]
    flash = [m for m in c.get("/api/usage").json()["models"] if m["name"] == "gemini-3.0-flash"][0]
    assert flash["quality"] == 90 and flash["quality_answers"] == 21 and flash["set_aside"] is False


def test_learned_daily_total_counts_only_the_models_in_use(monkeypatch):
    monkeypatch.delenv("YTEXT_DAILY_REQUESTS", raising=False)
    monkeypatch.setattr(server, "_gemini_models", ["gemini-3-flash", "gemini-3.6-flash"])
    q = server.quota()
    q.uses_model = lambda m: m in (server._gemini_models or server.QUALITY_MODELS)
    for m, n in (("gemini-3-flash", 20), ("gemini-3.6-flash", 20), ("gemini-3.5-flash-lite", 500)):
        q.store.put("limit:" + m, str(n))
    assert q.google_daily()[0] == 40  # old Flash-Lite limits no longer promise allowance YText can't give
