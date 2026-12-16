"""Offline tests: no network, no API keys, no ML models."""
import os
import subprocess
import types

import pytest

import ai_mode
from frames import extract_frame, is_duplicate
from models import Result, Segment, fmt_time
from report import build_html, explanation_text, transcript_text
from transcribe import assign_speaker, merge_words, _rename_speakers


def test_fmt_time():
    assert fmt_time(0) == "00:00"
    assert fmt_time(75) == "01:15"
    assert fmt_time(3725) == "1:02:05"


def test_merge_words_and_rename():
    words = [(0, 1, "B", "hi"), (1, 2, "B", "there"), (3, 4, "A", "hello"), (10, 11, "A", "again")]
    segs = _rename_speakers(merge_words(words))
    assert [(s.speaker, s.text) for s in segs] == [
        ("Speaker 1", "hi there"), ("Speaker 2", "hello"), ("Speaker 2", "again")]


def test_assign_speaker():
    turns = [(0, 5, "A"), (5, 10, "B")]
    assert assign_speaker(4, 7, turns) == "B"
    assert assign_speaker(12, 13, turns) == "B"
    assert assign_speaker(1, 2, []) is None


def test_parse_json_variants():
    assert ai_mode.parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert ai_mode.parse_json('Sure! [1, 2]') == [1, 2]
    with pytest.raises(ValueError):
        ai_mode.parse_json("no json here")


def test_visual_cues_and_chunks():
    segs = [Segment(0, 2, "Speaker 1", "As you can see in this diagram"), Segment(2, 4, "Speaker 1", "ok")]
    lines = ai_mode.transcript_lines(segs)
    assert lines[0].endswith("[VISUAL-CUE]") and not lines[1].endswith("[VISUAL-CUE]")
    assert len(ai_mode.chunk_lines(["x" * 10] * 10, limit=25)) == 5


def _res():
    return Result(url="https://youtu.be/abc", title="Demo <video>", duration=10,
                  segments=[Segment(0, 2, "Speaker 1", "Hello"), Segment(2, 3, "Speaker 1", "world"),
                            Segment(4, 6, "Speaker 2", "Hi")])


def test_reports():
    r = _res()
    t = transcript_text(r, {"Speaker 1": "Host"})
    assert "[00:00] Host: Hello" in t and "Speaker 2: Hi" in t
    assert "Host: Hello world" in transcript_text(r, {"Speaker 1": "Host"}, merge_same_speaker=True)
    h = build_html(r)
    assert "Demo &lt;video&gt;" in h and "<script" not in h
    assert "Demo <video>" in explanation_text(r)


class _FakeStream:
    def __init__(self, text, stop="end_turn"):
        self.msg = types.SimpleNamespace(stop_reason=stop, content=[types.SimpleNamespace(type="text", text=text)])
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def get_final_message(self): return self.msg


class _FakeClient:
    """Answers overview, then section lists, then captions."""
    def __init__(self, replies):
        self.replies = list(replies)
        self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(stream=self._stream))
    def _stream(self, **kw):
        assert kw["fallbacks"] == "default"
        return _FakeStream(*self.replies.pop(0))


def _make_video(path):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=6:size=320x240:rate=5",
                    path], check=True)


@pytest.mark.skipif(not __import__("shutil").which("ffmpeg"), reason="ffmpeg missing")
def test_run_ai_mode_end_to_end(tmp_path, monkeypatch):
    video = str(tmp_path / "v.mp4")
    _make_video(video)
    replies = [
        ('{"video_type": "explanation", "summary": "S", "speaker_names": {"Speaker 1": "Teacher"}}',),
        ('[{"title": "Intro", "start": 0, "end": 3, "explanation": "E", "key_points": ["k"], '
         '"visual_needed": true, "visual_timestamps": [2, 99], "visual_reason": "a chart"}]',),
        ("A colourful test pattern.",),
        ("Another frame.",),
    ]
    client = _FakeClient(replies)
    monkeypatch.setattr(ai_mode, "_client", lambda key: client)
    segs = [Segment(0, 3, "Speaker 1", "As you can see here"), Segment(3, 6, "Speaker 1", "done")]
    ov, secs = ai_mode.run_ai_mode("t", segs, video, str(tmp_path / "frames"), duration=6)
    assert ov["video_type"] == "explanation"
    assert secs[0].title == "Intro" and secs[0].frames
    assert all(os.path.exists(f.path) for f in secs[0].frames)
    r = Result(url="u", title="t", duration=6, segments=segs, overview=ov, sections=secs)
    assert "data:image/jpeg;base64," in build_html(r)


def test_refusal_chunk_is_skipped(monkeypatch):
    client = _FakeClient([('{"video_type": "other", "summary": "S"}',), ("", "refusal")])
    monkeypatch.setattr(ai_mode, "_client", lambda key: client)
    with pytest.raises(RuntimeError, match="could not explain"):
        ai_mode.run_ai_mode("t", [Segment(0, 1, "Speaker 1", "x")], None, "/tmp/none")


@pytest.mark.skipif(not __import__("shutil").which("ffmpeg"), reason="ffmpeg missing")
def test_frames_and_dedupe(tmp_path):
    video = str(tmp_path / "v.mp4")
    _make_video(video)
    a, b = str(tmp_path / "a.jpg"), str(tmp_path / "b.jpg")
    assert extract_frame(video, 1, a) and extract_frame(video, 1, b)
    seen = []
    assert not is_duplicate(a, seen) and is_duplicate(b, seen)
