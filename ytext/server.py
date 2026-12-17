"""YText server: fetches YouTube transcripts and passes AI requests to Claude.

Run:  python -m ytext            (then open http://127.0.0.1:8000)
"""
from __future__ import annotations

import hmac
import os
import re
import threading
import time
import unicodedata
from collections import OrderedDict, defaultdict, deque
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .transcript import TranscriptError, get_transcript, video_id

STATIC = Path(__file__).parent / "static"
MODEL = os.environ.get("YTEXT_MODEL", "claude-opus-5-5")
ACCESS_CODE = os.environ.get("YTEXT_ACCESS_CODE", "")
AI_PER_HOUR = int(os.environ.get("YTEXT_AI_PER_HOUR", "150"))          # per visitor
TRANSCRIPTS_PER_HOUR = int(os.environ.get("YTEXT_TRANSCRIPTS_PER_HOUR", "40"))  # per visitor
AI_PER_DAY = int(os.environ.get("YTEXT_AI_PER_DAY", "3000"))           # whole site: caps your Claude bill
IP_HEADER = os.environ.get("YTEXT_IP_HEADER", "true-client-ip").lower()

app = FastAPI(title="YText")
# The Android app's pages come from https://localhost inside the app; let them call this server.
app.add_middleware(CORSMiddleware, allow_origins=["https://localhost", "http://localhost", "capacitor://localhost"],
                   allow_methods=["POST", "GET"], allow_headers=["Content-Type", "X-YText-Code"])


class TranscriptReq(BaseModel):
    url: str
    language: Optional[str] = None


def lang_ok(name: str) -> bool:
    """A plain language name: "Hindi", "हिन्दी", "Brazilian Portuguese", "Chinese (Simplified)"."""
    word = lambda w: bool(w) and all(unicodedata.category(c)[0] in "LM" for c in w)
    m = re.fullmatch(r"([^()]+?)(?: \(([^()]+)\))?", name)
    if not m or len(name) > 40:
        return False
    words = re.split(r"[ -]", m.group(1))
    return len(words) <= 4 and all(map(word, words)) and (m.group(2) is None or word(m.group(2)))


class TaskReq(BaseModel):
    task: Literal["readable", "translate_text", "translate_lines"]
    text: str = Field(..., min_length=1, max_length=30_000)
    title: str = Field("", max_length=300)
    part: int = Field(1, ge=1, le=1000)
    parts: int = Field(1, ge=1, le=1000)
    to: str = Field("", max_length=40)


# Instructions live on the server, so a public YText can only do these three jobs.
# Keep in step with PROMPTS in static/index.html (used by the online preview).
def build_prompt(r: TaskReq) -> str:
    if r.task == "readable":
        start = ", including one at the very start" if r.part == 1 else ""
        return f"""You turn raw YouTube transcripts into clean, readable study text.
Video title: {r.title}
This is part {r.part} of {r.parts} of the raw transcript. Captions may lack punctuation and contain recognition mistakes.

<transcript>
{r.text}
</transcript>

Rewrite it as clean, readable text:
- Keep everything that is said, with its meaning, in the same order. Do not summarise, shorten, or add facts.
- Fix punctuation, capital letters and obvious recognition mistakes. Remove filler words (um, uh, like, you know), false starts and repeated words.
- No timestamps, no speaker names or labels: write it as flowing text.
- Use paragraphs of 3 to 6 sentences, separated by a blank line.
- Put a short heading line starting with "## " wherever a new topic begins{start}.
- Write in the same language as the transcript.
Reply with only the rewritten text."""
    if not lang_ok(r.to.strip()):
        raise HTTPException(400, "Please choose a language name, like Hindi or French.")
    to = r.to.strip()
    if r.task == "translate_text":
        return f"""Translate this study text into {to}.
- Keep every line starting with "## " as a heading line (translate the heading words) and keep the blank lines between paragraphs.
- The text contains highlight markers like ⟦3⟧ and ⟦/3⟧. Keep each pair, with the same number, around the translated words that match the marked words.
- Translate everything; do not summarise. Use natural, simple {to}.
Reply with only the translation.

{r.text}"""
    return f"""Translate each transcript line into {to}. Keep the number and the "|" at the start of every line, one output line per input line, in the same order. Reply with only the lines.

{r.text}"""


# ------------------------------------------------------------------ limits
class Limiter:
    def __init__(self):
        self.hits: dict[tuple[str, str], deque] = defaultdict(deque)
        self.day = (time.strftime("%Y-%m-%d"), 0)
        self.lock = threading.Lock()

    def check(self, kind: str, who: str, per_hour: int) -> None:
        now = time.time()
        with self.lock:
            q = self.hits[(kind, who)]
            while q and q[0] < now - 3600:
                q.popleft()
            if len(q) >= per_hour:
                wait = int(q[0] + 3600 - now) // 60 + 1
                raise HTTPException(429, f"You've reached this hour's limit. Try again in about {wait} minutes.")
            q.append(now)
            if len(self.hits) > 50_000:  # forget idle visitors
                for k in [k for k, v in self.hits.items() if not v or v[-1] < now - 3600]:
                    del self.hits[k]

    def check_day(self, limit: int) -> None:
        with self.lock:
            today = time.strftime("%Y-%m-%d")
            d, n = self.day if self.day[0] == today else (today, 0)
            if n >= limit:
                raise HTTPException(429, "YText has reached today's AI limit. Please try again tomorrow.")
            self.day = (d, n + 1)


limiter = Limiter()


def visitor(request: Request) -> str:
    ip = request.headers.get(IP_HEADER) or request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return ip or (request.client.host if request.client else "?")


def guard(request: Request) -> None:
    if ACCESS_CODE and not hmac.compare_digest(request.headers.get("x-ytext-code", ""), ACCESS_CODE):
        raise HTTPException(401, "access_code")


_cache: OrderedDict = OrderedDict()


_client = None


def client():
    global _client
    if _client is None:
        import anthropic

        _client = anthropic.Anthropic()  # ANTHROPIC_API_KEY, or a profile from `ant auth login`
    return _client


def ask_claude(prompt: str, system: str = "", max_tokens: int = 32000) -> str:
    import anthropic

    kw = dict(model=MODEL, max_tokens=max_tokens, messages=[{"role": "user", "content": prompt}])
    if system:
        kw["system"] = system
    try:
        try:
            # streaming avoids HTTP timeouts on long transcripts; if the model declines, the
            # server-side fallback re-runs the request on another model in the same call
            with client().beta.messages.stream(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw
            ) as s:
                msg = s.get_final_message()
        except TypeError:  # older SDK without `fallbacks`
            with client().messages.stream(**kw) as s:
                msg = s.get_final_message()
    except anthropic.AuthenticationError:
        raise HTTPException(401, "Claude rejected the API key. Set ANTHROPIC_API_KEY and restart YText.")
    except anthropic.RateLimitError:
        raise HTTPException(429, "Claude is busy (rate limit). Wait a minute and try again.")
    except anthropic.APIStatusError as e:
        raise HTTPException(502, f"Claude error {e.status_code}: {e.message}")
    except anthropic.APIConnectionError:
        raise HTTPException(502, "Couldn't reach Claude. Check your internet connection.")
    except TypeError as e:  # no credentials at all
        raise HTTPException(401, f"No Claude credentials found. Set ANTHROPIC_API_KEY and restart YText. ({e})")
    if msg.stop_reason == "refusal":
        raise HTTPException(422, "Claude declined to process this part of the transcript.")
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    return text + ("\n[[TRUNCATED]]" if msg.stop_reason == "max_tokens" else "")


@app.get("/api/health")
def health():
    return {"ok": True, "app": "ytext", "access_code": bool(ACCESS_CODE)}


@app.post("/api/transcript")
def transcript(req: TranscriptReq, request: Request):
    guard(request)
    try:
        key = (video_id(req.url), req.language or "")
    except TranscriptError as e:
        raise HTTPException(400, str(e))
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    limiter.check("transcript", visitor(request), TRANSCRIPTS_PER_HOUR)
    try:
        res = get_transcript(req.url, req.language, cookies=os.environ.get("YTEXT_COOKIES"))
    except TranscriptError as e:
        raise HTTPException(400, str(e))
    _cache[key] = res
    while len(_cache) > 300:
        _cache.popitem(last=False)
    return res


@app.post("/api/task")
def task(req: TaskReq, request: Request):
    guard(request)
    prompt = build_prompt(req)
    limiter.check("ai", visitor(request), AI_PER_HOUR)
    limiter.check_day(AI_PER_DAY)
    return {"text": ask_claude(prompt, max_tokens=32000)}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/", StaticFiles(directory=STATIC), name="static")
