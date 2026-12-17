"""YText server tests: offline, YouTube and Claude are replaced with fakes."""
import types

import pytest
from fastapi.testclient import TestClient

from ytext import server, transcript as T


@pytest.mark.parametrize("url", [
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ?si=abc",
    "youtube.com/shorts/dQw4w9WgXcQ", "https://m.youtube.com/watch?v=dQw4w9WgXcQ&t=30s",
    "https://www.youtube.com/embed/dQw4w9WgXcQ", "https://www.youtube.com/live/dQw4w9WgXcQ", "dQw4w9WgXcQ",
])
def test_video_id(url):
    assert T.video_id(url) == "dQw4w9WgXcQ"


@pytest.mark.parametrize("url", ["https://vimeo.com/123", "https://youtube.com/watch?v=short", ""])
def test_video_id_bad(url):
    with pytest.raises(T.TranscriptError):
        T.video_id(url)


def test_clean_and_json3():
    assert T.clean("it&#39;s <i>fine</i>\n ok") == "it's fine ok"
    data = {"events": [{"tStartMs": 1500, "segs": [{"utf8": "hello "}, {"utf8": "there"}]},
                       {"tStartMs": 3000, "segs": [{"utf8": "\n"}]}, {"tStartMs": 4000}]}
    assert T.parse_json3(data) == [{"start": 1.5, "text": "hello there"}]


def test_pick_track():
    assert T.pick_track(["en", "hi", "ta"], "ta", None, False) == "ta"
    assert T.pick_track(["af", "hi-orig", "en"], None, "hi", True) == "hi-orig"
    assert T.pick_track(["af", "hi", "en"], None, "hi", True) == "hi"
    assert T.pick_track(["en", "fr"], None, None, False) == "en"


def test_falls_back_to_ytdlp(monkeypatch):
    def api(vid, lang):
        raise RuntimeError("blocked")
    monkeypatch.setattr(T, "_via_api", api)
    monkeypatch.setattr(T, "_via_ytdlp", lambda vid, lang, c=None: {"language": "en", "lines": [{"start": 0, "text": "hi"}],
                                                                    "title": "From yt-dlp"})
    r = T.get_transcript("https://youtu.be/dQw4w9WgXcQ")
    assert r["title"] == "From yt-dlp" and r["video_id"] == "dQw4w9WgXcQ"


def test_api_endpoints(monkeypatch):
    c = TestClient(server.app)
    assert c.get("/api/health").json()["app"] == "ytext"
    assert "YText" in c.get("/").text
    assert c.post("/api/transcript", json={"url": "https://vimeo.com/1"}).status_code == 400
    monkeypatch.setattr(server, "get_transcript", lambda u, l, cookies=None: {"video_id": "x", "lines": []})
    assert c.post("/api/transcript", json={"url": "https://youtu.be/dQw4w9WgXcQ"}).json()["video_id"] == "x"

    seen = {}

    class Stream:
        def __init__(self, stop): self.stop = stop
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get_final_message(self):
            return types.SimpleNamespace(stop_reason=self.stop, content=[types.SimpleNamespace(type="text", text="clean text")])

    def stream(**kw):
        seen.update(kw)
        return Stream(seen.get("_stop", "end_turn"))
    fake = types.SimpleNamespace(beta=types.SimpleNamespace(messages=types.SimpleNamespace(stream=stream)))
    monkeypatch.setattr(server, "client", lambda: fake)
    r = c.post("/api/ai", json={"prompt": "rewrite this"})
    assert r.json()["text"] == "clean text"
    assert seen["fallbacks"] == "default" and seen["model"] == server.MODEL

    def refuse(**kw):
        return Stream("refusal")
    fake.beta.messages.stream = refuse
    assert c.post("/api/ai", json={"prompt": "x"}).status_code == 422
