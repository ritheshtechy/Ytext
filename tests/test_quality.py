"""Quality first: only the strongest free Gemini models, each measured; below 95% a model is set aside."""
from fastapi.testclient import TestClient

from ytext import server

TA = "கேரளா எப்போதும் சர்வதேச வர்த்தக பாதையில் மிக முக்கியமான பகுதியாக இருந்து வருகிறது."
ML = "കേരളം എല്ലായ്പ്പോഴും അന്താരാഷ്ട്ര വ്യാപാര പാതയിലെ വളരെ പ്രധാനപ്പെട്ട ഭാഗമായിരുന്നു."
EN = "Kerala has always been a very important component on the international trade route."
ok = lambda t: {"candidates": [{"content": {"parts": [{"text": t}]}, "finishReason": "STOP"}]}


def test_only_quality_models_in_order(monkeypatch):
    listed = ["gemini-3.5-flash-lite", "gemma-4-31b-it", "gemini-3.8-flash", "gemini-2.5-flash-lite", "gemini-3-flash-preview",
              "gemini-3.1-flash-lite", "gemini-3.6-flash", "gemini-3.7-flash", "gemini-flash-lite-latest", "gemma-4-26b-a4b-it"]
    monkeypatch.setattr(server, "_gemini_models", None)
    monkeypatch.delenv("YTEXT_GEMINI_MODEL", raising=False)
    monkeypatch.delenv("YTEXT_MODELS", raising=False)
    monkeypatch.setattr(server, "_gemini", lambda path, *a, **k: {"models": [
        {"name": "models/" + n, "supportedGenerationMethods": ["generateContent"]} for n in listed]})
    assert server.gemini_models() == ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3-flash-preview",
                                      "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
    monkeypatch.setattr(server, "_gemini_models", None)
    monkeypatch.setenv("YTEXT_MODELS", "gemini-3.1-flash-lite, gemini-3.8-flash")   # the owner can choose
    assert server.gemini_models() == ["gemini-3.1-flash-lite", "gemini-3.8-flash"]


def test_quality_is_measured(fake_gemini):
    replies, sent = fake_gemini
    c = TestClient(server.app)
    tamil = {"task": "translate_text", "to": "Tamil", "text": "## " + ML}
    replies["gemini-3.0-flash"] = [ok("## " + EN)]          # wrong language: a bad answer for this model
    replies["gemini-3.0-flash-lite"] = [ok("## " + TA)]     # right first time: a good answer
    assert c.post("/api/task", json=tamil).status_code == 200
    q = server.model_quality()
    assert q["gemini-3.0-flash"] == (1, 0) and q["gemini-3.0-flash-lite"] == (1, 1)
    # an answer that needed its words repaired doesn't count as good
    server._cooldown.clear()
    replies["gemini-3.0-flash"] = [ok("## " + TA + " കൂടിയാണ്"), ok("കൂടിയാണ് = கூட")]
    assert c.post("/api/task", json=tamil).status_code == 200
    assert server.model_quality()["gemini-3.0-flash"] == (2, 0)


def test_models_below_95_percent_are_set_aside(fake_gemini):
    replies, sent = fake_gemini
    store, day = server.quota().store, server.day_info()["day"]
    for i in range(20):                                     # 18 of 20 good = 90%
        store.add_quality(day, "gemini-3.0-flash", i < 18)
    for i in range(40):                                     # 39 of 40 = 97.5%
        store.add_quality(day, "gemini-3.0-flash-lite", i < 39)
    replies["gemini-3.0-flash-lite"] = [ok("from lite")]
    c = TestClient(server.app)
    assert c.post("/api/task", json={"task": "readable", "text": "um hello"}).json()["text"] == "from lite"
    assert sent == ["gemini-3.0-flash-lite"]                # Flash, below 95%, wasn't asked
    # when every model is below 95%, YText still answers with the best one rather than not at all
    for i in range(40):
        store.add_quality(day, "gemini-3.0-flash-lite", False)
    sent.clear()
    replies["gemini-3.0-flash"] = [ok("from flash")]
    assert c.post("/api/task", json={"task": "readable", "text": "um hello"}).json()["text"] == "from flash"
    u = c.get("/api/usage").json()
    flash = [m for m in u["models"] if m["name"] == "gemini-3.0-flash"][0]
    assert flash["quality"] == 90 and flash["quality_answers"] == 21 and flash["set_aside"] is True
