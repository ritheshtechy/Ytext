"""YText server: fetches YouTube transcripts and passes AI requests to Claude.

Run:  python -m ytext            (then open http://127.0.0.1:8000)
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import threading
import time
import unicodedata
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from collections import OrderedDict, defaultdict, deque
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import langcheck
from .quota import LimitReached, Quota, Store, day_info
from .transcript import TranscriptError, get_transcript, video_id

STATIC = Path(__file__).parent / "static"
MODEL = os.environ.get("YTEXT_MODEL", "claude-opus-5-5")
ACCESS_CODE = os.environ.get("YTEXT_ACCESS_CODE", "")
AI_PER_HOUR = int(os.environ.get("YTEXT_AI_PER_HOUR", "150"))          # per visitor
TRANSCRIPTS_PER_HOUR = int(os.environ.get("YTEXT_TRANSCRIPTS_PER_HOUR", "40"))  # per visitor
AI_PER_DAY = int(os.environ.get("YTEXT_AI_PER_DAY", "3000"))           # whole site: caps your Claude bill
IP_HEADER = os.environ.get("YTEXT_IP_HEADER", "cf-connecting-ip").lower()  # Render is behind Cloudflare, which sets it
BAD_CODES_PER_HOUR = int(os.environ.get("YTEXT_BAD_CODES_PER_HOUR", "20"))  # wrong codes per connection: stops guessing
SIGNUPS_PER_HOUR_ALL = int(os.environ.get("YTEXT_SIGNUPS_PER_HOUR_ALL", "10"))  # new codes per hour, whole site

app = FastAPI(title="YText", docs_url=None, redoc_url=None, openapi_url=None)  # no public API docs

# Browser safety rules for every answer: no framing (clickjacking), no guessing file types, only this site's scripts.
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    res = await call_next(request)
    h = res.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "no-referrer")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    h.setdefault("Content-Security-Policy", CSP)
    if request.url.path.startswith("/api/"):
        h.setdefault("Cache-Control", "no-store")
    if request.headers.get("x-forwarded-proto", request.url.scheme) == "https":
        h.setdefault("Strict-Transport-Security", "max-age=31536000")
    return res
# The Android app's pages come from https://localhost inside the app; let them call this server.
app.add_middleware(CORSMiddleware, allow_origins=["https://localhost", "http://localhost", "capacitor://localhost"],
                   allow_methods=["POST", "GET", "DELETE"],
                   allow_headers=["Content-Type", "X-YText-Code", "X-YText-User", "X-YText-Admin"])


class TranscriptReq(BaseModel):
    url: str
    language: Optional[str] = None
    translate_to: Optional[str] = None  # a language name: YouTube's free auto-translate of the captions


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
        start = '. Begin with a "## " topic line' if r.part == 1 else ""
        return f"""You turn raw YouTube transcripts into complete, well-organised study notes.
Video title: {r.title}
This is part {r.part} of {r.parts} of the raw transcript. Captions may lack punctuation and contain recognition mistakes.

<transcript>
{r.text}
</transcript>

Write it as study notes:
- Start each main topic with a line "## Topic" and each subtopic with a line "### Subtopic"{start}.
- Under them, write bullet points ("- "), one idea per point, as clear full sentences. Put details, examples, steps, numbers and definitions in indented sub-points ("  - ").
- Use a short paragraph only where an explanation reads better as prose.
- Keep ALL the content, in the same order: every point, fact, example, number, name, step and explanation that is said. Do not summarise, shorten or leave anything out, and do not add facts that are not in the transcript.
- Fix punctuation, capital letters and obvious recognition mistakes. Leave out filler words (um, uh, like, you know), false starts and repetitions.
- No timestamps and no speaker names or labels.
- Write in the same language as the transcript.
Reply with only the notes."""
    if not lang_ok(r.to.strip()):
        raise HTTPException(400, "Please choose a language name, like Hindi or French.")
    to = r.to.strip()
    if r.task == "translate_text":
        marks = ("- The text contains highlight markers like ⟦3⟧ and ⟦/3⟧. Keep each pair, with the same number, around the "
                 "translated words that match the marked words.\n") if "⟦" in r.text else ""
        return f"""Translate these study notes into {to}. Write the whole translation in {to}; keep only names and technical terms as they are.
- Keep the layout exactly: lines starting with "## " or "### " are headings (translate their words), lines starting with "- " or "  - " are bullet points (keep the dash and the indentation), and keep the blank lines.
{marks}- Translate everything; do not summarise. Use natural, simple {to}.
Reply with only the translation.

{r.text}"""
    return f"""Translate each transcript line into {to}, writing in {to} (keep only names and technical terms as they are). Keep the number and the "|" at the start of every line, one output line per input line, in the same order. Reply with only the lines.

{r.text}"""


# ------------------------------------------------------------------ limits
class Limiter:
    def __init__(self):
        self.hits: dict[tuple[str, str], deque] = defaultdict(deque)
        self.fails: dict[tuple[str, str], deque] = defaultdict(deque)  # (time, hash of the wrong code)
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

    def blocked(self, kind: str, who: str, per_hour: int) -> None:
        """Refuse while `who` has `per_hour` recorded failures in the last hour (failures are added by fail())."""
        now = time.time()
        with self.lock:
            q = self.fails.get((kind, who))
            while q and q[0][0] < now - 3600:
                q.popleft()
            if q and len({c for _, c in q}) >= per_hour:  # different wrong codes: an old code sent again isn't guessing
                wait = int(q[0][0] + 3600 - now) // 60 + 1
                raise HTTPException(429, f"Too many wrong tries. Try again in about {wait} minutes.")

    def fail(self, kind: str, who: str, tried: str = "") -> None:
        with self.lock:
            if len(self.fails) > 50_000:  # forget old wrong tries
                for k in [k for k, v in self.fails.items() if not v or v[-1][0] < time.time() - 3600]:
                    del self.fails[k]
            self.fails[(kind, who)].append((time.time(), hashlib.sha256(tried.encode()).hexdigest()[:16]))

    def check_day(self, limit: int) -> None:
        with self.lock:
            today = time.strftime("%Y-%m-%d")
            d, n = self.day if self.day[0] == today else (today, 0)
            if n >= limit:
                raise HTTPException(429, "YText has reached today's AI limit. Please try again tomorrow.")
            self.day = (d, n + 1)


limiter = Limiter()


def visitor(request: Request) -> str:
    ip = request.headers.get(IP_HEADER) or request.headers.get("true-client-ip") \
        or request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return ip or (request.client.host if request.client else "?")


def guard(request: Request) -> None:
    if ACCESS_CODE:
        limiter.blocked("bad_access", visitor(request), BAD_CODES_PER_HOUR)
        if not hmac.compare_digest(request.headers.get("x-ytext-code", "").encode(), ACCESS_CODE.encode()):
            limiter.fail("bad_access", visitor(request), request.headers.get("x-ytext-code", ""))
            raise HTTPException(401, "access_code")


_cache: OrderedDict = OrderedDict()
_state_lock = threading.RLock()

# ------------------------------------------------------------------ personal codes and fair-use batches (quota.py)
ADMIN_KEY = os.environ.get("YTEXT_ADMIN_KEY", "")
SIGNUP = os.environ.get("YTEXT_SIGNUP", "on").lower() not in ("off", "0", "no", "false")  # users create codes in the app
MAX_USERS = int(os.environ.get("YTEXT_MAX_USERS", "15"))  # 15 x 2 hours of lecture per batch fits the free models
SIGNUPS_PER_HOUR = int(os.environ.get("YTEXT_SIGNUPS_PER_HOUR", "3"))  # per internet connection
_quota: Optional[Quota] = None


def quota() -> Quota:
    global _quota
    with _state_lock:
        if _quota is None:
            _quota = Quota(Store())
            # Google's learned daily limits count only for the models YText uses now (Flash, not old Flash-Lite)
            _quota.uses_model = lambda m: m in (_gemini_models or QUALITY_MODELS)
        return _quota


def codes_required() -> bool:
    """Personal codes are needed for AI when sign-up in the app is on, or when the owner has created codes."""
    return SIGNUP or quota().enabled()


def user_of(request: Request) -> Optional[str]:
    """With personal codes switched on, every AI request needs a valid code."""
    q = quota()
    if not codes_required():
        return None
    code = (request.headers.get("x-ytext-user") or "").strip()
    who = visitor(request)
    limiter.blocked("bad_code", who, BAD_CODES_PER_HOUR)  # 6 digits: stop anyone trying codes one after another
    u = q.store.user(code) if code.isdigit() and len(code) == 6 else None
    if not u or not u["active"]:
        if code:
            limiter.fail("bad_code", who, code)
        raise HTTPException(401, "user_code")
    return code


def admin(request: Request) -> None:
    if not ADMIN_KEY:
        raise HTTPException(503, "Set YTEXT_ADMIN_KEY on the server to use the owner page.")
    who = visitor(request)
    limiter.blocked("bad_admin", who, 10)
    if not hmac.compare_digest(request.headers.get("x-ytext-admin", "").encode(), ADMIN_KEY.encode()):
        limiter.fail("bad_admin", who, request.headers.get("x-ytext-admin", ""))
        raise HTTPException(401, "admin_key")


def limit_detail(a: dict) -> dict:
    when = "today" if a["batches"] == 1 else "this batch"
    return {"code": "batch_limit", "next_batch_at": a["next_batch_at"], "batch": a["batch"], "batches": a["batches"],
            "message": f"You've used your AI allowance for {when}. It refills when the next batch starts."}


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
        raise HTTPException(503, "busy")  # the app waits and retries quietly
    except anthropic.APIStatusError as e:
        if e.status_code >= 500:  # 529 overloaded, 5xx: temporary
            raise HTTPException(503, "busy")
        raise HTTPException(502, f"Claude error {e.status_code}: {e.message}")
    except anthropic.APIConnectionError:
        raise HTTPException(503, "busy")
    except TypeError as e:  # no credentials at all
        raise HTTPException(401, f"No Claude credentials found. Set ANTHROPIC_API_KEY and restart YText. ({e})")
    if msg.stop_reason == "refusal":
        raise HTTPException(422, "Claude declined to process this part of the transcript.")
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    return text + ("\n[[TRUNCATED]]" if msg.stop_reason == "max_tokens" else "")


# ------------------------------------------------------------------ Gemini (free tier)
# Each Gemini model has its own free allowance (requests per minute and per day). When one model's
# allowance runs out, YText moves on to the next model instead of failing.
GEMINI_API = "https://generativelanguage.googleapis.com/v1beta"
_gemini_models: Optional[list] = None
_cooldown: dict = {}  # model -> time until which its free allowance is used up
_SKIP = ("image", "tts", "live", "audio", "embedding", "exp", "learnlm", "robotics", "computer", "native", "omni")


class GeminiQuota(Exception):
    def __init__(self, daily: bool):
        self.daily = daily


class GeminiBusy(Exception):
    """Google is overloaded right now (503/500/504) or didn't answer: another model may be free."""


class ModelRefused(Exception):
    """This model can't take the request (for example a setting it doesn't support): try the next model."""


def _gemini(path: str, body: Optional[dict] = None, timeout: int = 90) -> dict:
    import json
    import urllib.error
    import urllib.request

    req = urllib.request.Request(f"{GEMINI_API}/{path}", method="POST" if body is not None else "GET",
                                 headers={"x-goog-api-key": os.environ.get("GEMINI_API_KEY", ""),
                                          "Content-Type": "application/json"},
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:2000]
        if e.code == 429:
            raise GeminiQuota(daily="PerDay" in detail)
        if e.code in (400, 401, 403) and "API key" in detail:
            raise HTTPException(401, "Google rejected the Gemini key. Check GEMINI_API_KEY on the server.")
        if e.code == 404:
            raise LookupError(detail[:200])  # model not available to this key: try the next one
        if e.code == 400:
            raise ModelRefused(detail[:300])
        if e.code in (500, 502, 503, 504):
            raise GeminiBusy()
        raise HTTPException(502, f"Gemini error {e.code}: {detail[:300]}")
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        raise GeminiBusy()


def _version(name: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", name.split("gemini-", 1)[-1])[:2]) or (0,)


def model_tier(name: str) -> int:
    """Quality first: Gemini Flash (3), then Flash-Lite (2), then Gemma (1) as the large free base. 0 = not used."""
    if "gemini" in name and "flash" in name:
        return 2 if "lite" in name else 3
    m = re.search(r"gemma-(\d+)\D.*?(\d+)b", name)
    if m and int(m.group(2)) >= 12:  # the big Gemma models; small ones write too poorly for study notes
        return 1
    return 0


def _rank(name: str) -> tuple:
    if model_tier(name) == 1:  # Gemma: newest generation, then the biggest
        m = re.search(r"gemma-(\d+)\D.*?(\d+)b", name)
        return (int(m.group(1)), int(m.group(2)))
    return _version(name)


def order_gemini_models(models: list[dict]) -> list[str]:
    """Text models in the order YText tries them: the best quality first (Gemini Flash, newest first), then
    Flash-Lite, then Gemma, whose free daily allowance is far larger. A model that is busy or used up is
    skipped, so the best available one always answers. Previews come last in their tier."""
    ok = [m["name"].split("/", 1)[-1] for m in models
          if "generateContent" in m.get("supportedGenerationMethods", [])
          and not any(k in m["name"] for k in _SKIP)]
    ok = [n for n in ok if model_tier(n)]
    key = lambda n: ("preview" not in n, model_tier(n), _rank(n), -len(n))
    return sorted(dict.fromkeys(ok), key=key, reverse=True)


def max_output(model: str) -> int:
    return 8192 if model_tier(model) == 1 else 32000  # Gemma answers are shorter; a lecture part fits easily


def pick_gemini_model(models: list[dict]) -> str:
    order = order_gemini_models(models)
    if not order:
        raise HTTPException(502, "No Gemini text model is available to this key.")
    return order[0]


# Flash only, one model at a time: Gemini 3 Flash is used until Google says it is used up for the day, then
# 3.6 Flash, then 3.8 Flash. A model that is only busy for a moment is waited for, not skipped. No Flash-Lite.
# (Free plan: about 20 requests a day per Flash model. YTEXT_MODELS can set another list.)
QUALITY_MODELS = ["gemini-3-flash", "gemini-3-flash-preview", "gemini-3.6-flash", "gemini-3.8-flash"]
MIN_QUALITY = 0.95     # a model whose answers pass YText's checks less often than this is set aside ...
MIN_ANSWERS = 20       # ... once it has given this many answers in the last QUALITY_DAYS days
QUALITY_DAYS = 7


def gemini_models() -> list[str]:
    """The models YText may use, in order: YTEXT_MODELS (comma separated) or QUALITY_MODELS, as far as the key has them."""
    global _gemini_models
    if os.environ.get("YTEXT_GEMINI_MODEL"):
        return [os.environ["YTEXT_GEMINI_MODEL"]]
    with _state_lock:
        if _gemini_models is not None:
            return _gemini_models
    wanted = [m.strip() for m in os.environ.get("YTEXT_MODELS", "").split(",") if m.strip()] or QUALITY_MODELS
    listed = {m["name"].split("/", 1)[-1] for m in _gemini("models?pageSize=200").get("models", [])
              if "generateContent" in m.get("supportedGenerationMethods", [])}
    order = [m for m in wanted if m in listed]
    if "gemini-3-flash" in order and "gemini-3-flash-preview" in order:
        order.remove("gemini-3-flash-preview")  # the same model under two names
    if not order:
        raise HTTPException(502, "None of YText's quality models is available to this Gemini key.")
    with _state_lock:
        if _gemini_models is None:
            _gemini_models = order
        return _gemini_models


def model_quality() -> dict:
    """model -> (answers, good) over the last QUALITY_DAYS days."""
    since = (datetime.now(PACIFIC).date() - timedelta(days=QUALITY_DAYS - 1)).isoformat()
    try:
        return quota().store.quality(since)
    except Exception:
        return {}


def below_quality(model: str, q: dict) -> bool:
    answers, good = q.get(model, (0, 0))
    return answers >= MIN_ANSWERS and good / answers < MIN_QUALITY


def record_quality(model: Optional[str], good: bool) -> None:
    if not model:
        return
    try:
        quota().store.add_quality(day_info()["day"], model, good)
    except Exception:
        pass


_last_model = threading.local()


# ------------------------------------------------------------------ usage (shown live in the app)
# Google doesn't tell apps how much free allowance is left, so YText counts its own requests and tokens per
# model and day. The day resets at midnight US Pacific time, like Google's daily limits. When a model hits its
# daily limit, the count at that moment is that model's limit. Counts start again when the server restarts
# (Render's free server restarts after sleeping); Google AI Studio shows the official totals.
PACIFIC = ZoneInfo("America/Los_Angeles")


def next_reset(now: Optional[float] = None) -> float:
    d = datetime.fromtimestamp(now if now is not None else time.time(), PACIFIC)
    return (d.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).timestamp()


class Usage:
    def __init__(self):
        self.started = time.time()
        self.day = datetime.now(PACIFIC).date()
        self.models: dict = {}
        self.lock = threading.Lock()

    def _row(self, model: str) -> dict:
        today = datetime.now(PACIFIC).date()
        if today != self.day:  # a new day: Google's daily counts start again
            self.day = today
            for r in self.models.values():
                r.update(requests=0, tokens_in=0, tokens_out=0, limited_at=None)
        return self.models.setdefault(model, {"requests": 0, "tokens_in": 0, "tokens_out": 0, "limited_at": None,
                                              "limit_seen": None})

    def ok(self, model: str, meta: dict) -> None:
        with self.lock:
            r = self._row(model)
            r["requests"] += 1
            r["tokens_in"] += int(meta.get("promptTokenCount") or 0)
            r["tokens_out"] += int(meta.get("candidatesTokenCount") or 0) + int(meta.get("thoughtsTokenCount") or 0)

    def limited(self, model: str, daily: bool) -> None:
        with self.lock:
            r = self._row(model)
            if daily and r["limited_at"] is None:
                r["limited_at"] = time.time()
                if r["requests"] and time.time() - self.started > 60:  # counted since the day began: a real limit
                    r["limit_seen"] = r["requests"]

    def report(self, names: list) -> dict:
        now = time.time()
        qual = model_quality()
        with _state_lock:
            cd = dict(_cooldown)
        with self.lock:
            rows = []
            for n in names:
                r = dict(self._row(n))
                until = cd.get(n, 0)
                r["name"] = n
                r["state"] = "ok" if until <= now else ("busy" if until - now <= 120 else "used_up")
                r["available_again"] = until if until > now else None
                answers, good = qual.get(n, (0, 0))
                r["quality"] = round(100 * good / answers) if answers else None
                r["quality_answers"] = answers
                r["set_aside"] = False  # one model at a time, in order: quality is shown, never skipped
                rows.append(r)
        return {"models": rows, "counting_since": self.started, "reset_at": next_reset(now), "now": now}


usage = Usage()


_out_today: dict = {"day": None, "models": set()}
TASK_SECONDS = 170  # longest one AI job may take on the server


def used_up_today() -> set:
    """Models whose free allowance is used up today. Saved in the database, so a server that wakes up from sleep
    doesn't try them all again (each try costs time)."""
    day = day_info()["day"]
    with _state_lock:
        if _out_today["day"] != day:
            try:
                rows = quota().store.q("SELECT k FROM ytext_meta WHERE k LIKE ?", (f"out:{day}:%",))
                _out_today.update(day=day, models={r[0].split(":", 2)[2] for r in rows})
            except Exception:
                _out_today.update(day=day, models=set())
        return set(_out_today["models"])


def mark_used_up(model: str) -> None:
    day = day_info()["day"]
    with _state_lock:
        used_up_today()
        _out_today["models"].add(model)
    try:
        quota().store.put(f"out:{day}:{model}", "1")
    except Exception:
        pass


class WrongAnswer(Exception):
    """Every model tried gave an answer in the wrong language or far too short."""


def _answer(data: dict) -> str:
    cand = (data.get("candidates") or [{}])[0]
    if not cand.get("content") and (cand.get("finishReason") in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST")
                                    or data.get("promptFeedback", {}).get("blockReason")):
        raise HTTPException(422, "Gemini declined to process this part of the transcript.")
    text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []) if not p.get("thought"))
    return text + ("\n[[TRUNCATED]]" if text.strip() and cand.get("finishReason") == "MAX_TOKENS" else "")


def ask_gemini(prompt: str, max_tokens: int = 32000, accept=None) -> str:
    """One model at a time, in order: the first one not used up today answers. With `accept`, an answer that fails
    the check (wrong language, far too short) is thrown away and the same model tries again, up to 3 answers."""
    now = time.time()
    deadline = now + TASK_SECONDS  # a stalled model must not keep the user waiting: give up and let the app retry
    out = used_up_today()
    with _state_lock:
        for model in out:  # saved from before a restart
            _cooldown[model] = max(_cooldown.get(model, 0), next_reset(now))
    models = gemini_models()
    _last_model.name = None
    rejected = empty = 0
    refused = False
    i = 0
    while i < len(models):  # one model at a time: the next one only when this one is used up for today
        model = models[i]
        with _state_lock:
            until = _cooldown.get(model, 0)
        if until > now:
            if until >= next_reset(now) - 60:
                i += 1  # used up for today (or not offered): the next model takes over
                continue
            raise HTTPException(503, "busy")  # only resting a moment: the app waits for it quietly
        if time.time() > deadline:
            raise HTTPException(503, "busy")
        try:
            data = _gemini(f"models/{model}:generateContent", {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"maxOutputTokens": min(max_tokens, max_output(model))},
            })
            usage.ok(model, data.get("usageMetadata") or {})
            try:
                quota().store.model_ok(day_info()["day"], model)
            except Exception:
                pass
            text = _answer(data)
            if not text.strip():
                empty += 1
                if empty >= 3:
                    raise HTTPException(503, "busy")
                continue  # ask the same model again
            if accept is not None and not accept(text):
                record_quality(model, False)
                rejected += 1
                if rejected >= 3:
                    raise WrongAnswer()
                continue  # ask the same model again
            _last_model.name = model  # its quality is recorded once any repair is known
            return text
        except GeminiQuota as q:
            with _state_lock:
                _cooldown[model] = next_reset(now) if q.daily else now + 60
            usage.limited(model, q.daily)
            if not q.daily:
                raise HTTPException(503, "busy")  # per-minute limit: wait for this model
            mark_used_up(model)
            try:
                quota().store.model_limited(day_info()["day"], model)  # remember Google's real daily limit
            except Exception:
                pass
            i += 1
        except LookupError:
            with _state_lock:
                _cooldown[model] = now + 24 * 3600
            i += 1
        except GeminiBusy:
            with _state_lock:
                _cooldown[model] = now + 20  # overloaded: wait for it, don't switch
            raise HTTPException(503, "busy")
        except ModelRefused:
            refused = True  # this model can't take this one request: the next model answers it
            i += 1
    if refused:
        raise HTTPException(503, "busy")
    raise HTTPException(429, "Today's free AI allowance is used up. Your progress is saved: "
                             "try again tomorrow (it resets every day).")


def ai_provider() -> str:
    """gemini (free) when only GEMINI_API_KEY is set, Claude when ANTHROPIC_API_KEY is set; YTEXT_AI_PROVIDER decides."""
    p = os.environ.get("YTEXT_AI_PROVIDER", "").lower()
    if p in ("gemini", "claude"):
        return p
    return "gemini" if os.environ.get("GEMINI_API_KEY") and not os.environ.get("ANTHROPIC_API_KEY") else "claude"


def ask_ai(prompt: str, accept=None) -> str:
    if ai_provider() == "gemini":
        if not os.environ.get("GEMINI_API_KEY"):
            raise HTTPException(401, "AI isn't set up on this server: add GEMINI_API_KEY (free from Google AI Studio).")
        return ask_gemini(prompt, accept=accept)
    for _ in range(2):
        text = ask_claude(prompt, max_tokens=32000)
        if accept is None or accept(text):
            return text
    raise WrongAnswer()


def answer_check(req: "TaskReq"):
    """What a correct answer must look like for this job."""
    if req.task == "readable":
        return lambda out: langcheck.check_notes(req.text, out)
    to = req.to.strip()
    return lambda out: langcheck.check_translation(to, out, req.text)


def repair_leftovers(req: "TaskReq", text: str, started: float) -> str:
    """Free models sometimes leave a word or two in the original (or another) language, especially between close
    languages like Malayalam and Tamil. Ask for just those words and swap them in; whatever is still left is
    written in the target's alphabet, so nothing foreign shows."""
    to = req.to.strip()
    left = langcheck.leftover_words(text, req.text, to)
    if not left:
        return text
    if time.time() - started < 110:  # time for one small request
        ask = (f"Translate each of these words into {to}, written in {to}. Give one translation per word, no alternatives "
               f"and no explanations. Reply with one line per word, exactly as: word = translation\n\n"
               + "\n".join(left[:120]))
        try:
            answer = ask_ai(ask)
            for line in answer.splitlines():
                if "=" not in line:
                    continue
                src, dst = (x.strip(" -*•\t") for x in line.split("=", 1))
                dst = re.split(r"\s*[/;,(]|\s+or\s+", dst)[0].strip()  # one translation, not a list of alternatives
                target = langcheck.language_script(to)
                in_target = target is None or langcheck.in_script(dst * 20, target, 0.6)  # *20: judge short words too
                if src in left and dst and in_target and not langcheck.leftover_words(dst, req.text, to):
                    text = re.sub(rf"(?<![\w\u0900-\u0DFF]){re.escape(src)}(?![\w\u0900-\u0DFF])", dst, text)
        except Exception:
            pass
    for w in langcheck.leftover_words(text, req.text, to):  # still there: at least in the right alphabet
        text = re.sub(rf"(?<![\w\u0900-\u0DFF]){re.escape(w)}(?![\w\u0900-\u0DFF])",
                      langcheck.transliterate(w, to), text)
    return text


def run_task(req: "TaskReq", prompt: str) -> dict:
    try:
        started = time.time()
        text = ask_ai(prompt, accept=answer_check(req))
        model = getattr(_last_model, "name", None)
        repaired = False
        if req.task != "readable":
            tidy = langcheck.tidy(text)
            fixed = repair_leftovers(req, tidy, started)
            repaired = fixed != text
            text = fixed
        record_quality(model, not repaired)
        return {"text": text}
    except WrongAnswer:
        raise HTTPException(503, "busy")  # the app waits quietly and asks again; other models go first then


@app.get("/api/usage")
def usage_report(request: Request):
    guard(request)
    prov = ai_provider()
    out = {"ai": prov, "site_today": limiter.day[1] if limiter.day[0] == time.strftime("%Y-%m-%d") else 0,
           "site_cap": AI_PER_DAY}
    try:
        if codes_required():  # with personal codes the day's total is the batch plan's D (YTEXT_DAILY_REQUESTS x 90%)
            p = quota().plan()
            out.update(site_today=p["used_today"], site_cap=p["d"], google_daily=p["google_daily"])
    except Exception:
        pass
    if prov == "gemini" and os.environ.get("GEMINI_API_KEY"):
        try:
            names = gemini_models()
        except HTTPException:
            names = sorted(usage.models)
        out.update(usage.report(names))
    return out


@app.get("/api/health")
def health():
    try:
        codes = codes_required()
        seats_left = max(0, MAX_USERS - quota().store.active_count()) if SIGNUP else 0
    except Exception:
        codes, seats_left = False, 0
    return {"ok": True, "app": "ytext", "access_code": bool(ACCESS_CODE), "ai": ai_provider(), "user_codes": codes,
            "signup": SIGNUP and codes, "seats_left": seats_left}


class SignUp(BaseModel):
    name: str = Field("", max_length=60)


@app.post("/api/signup")
def signup(body: SignUp, request: Request):
    """A new user gets their personal 6-digit code from the app itself, while seats are free."""
    guard(request)
    if not SIGNUP:
        raise HTTPException(403, "Sign-up is closed. Ask the owner of this YText for a code.")
    q = quota()
    with q.lock:
        active = q.store.active_count()
        if active >= MAX_USERS:
            raise HTTPException(409, f"YText is full right now ({MAX_USERS} people). Ask the owner, or try again later.")
        limiter.check("signup", visitor(request), SIGNUPS_PER_HOUR)
        limiter.check("signup", "whole site", SIGNUPS_PER_HOUR_ALL)  # a script can't take every seat at once
        name = " ".join(body.name.split())[:60] or f"User {active + 1}"
        u = q.store.add_user(name)
        return {"code": u["code"], "name": u["name"]}


@app.get("/api/me")
def me(request: Request):
    """The user's name and AI allowance in the current batch."""
    guard(request)
    q = quota()
    code = user_of(request)
    if code is None:
        return {"user_codes": False}
    q.store.touch(code)
    return {"user_codes": True, "code": code, "name": q.store.user(code)["name"], **q.allowance(code)}


# ------------------------------------------------------------------ owner page (/admin.html)
class NewUsers(BaseModel):
    names: list[str] = Field(..., min_length=1, max_length=200)


class EditUser(BaseModel):
    active: Optional[bool] = None
    name: Optional[str] = Field(None, max_length=60)


@app.get("/api/admin/state")
def admin_state(request: Request):
    admin(request)
    q = quota()
    p = q.plan()
    users = []
    for u in q.store.users():
        row = {**u, "used": p["per_user"].get(u["code"], [0] * 4)}
        if u["active"]:
            row["now"] = q.allowance(u["code"], plan=p)
        users.append(row)
    return {"plan": {k: v for k, v in p.items() if k != "per_user"}, "users": users,
            "storage": "online database" if q.store.pg else ("local file" if q.store.persistent else
                       "temporary (add DATABASE_URL so codes and counts survive restarts)"),
            "learned": q.store.learned_limits(),
            "signup": SIGNUP, "max_users": MAX_USERS, "active": q.store.active_count()}


@app.post("/api/admin/users")
def admin_add(body: NewUsers, request: Request):
    admin(request)
    names = [n.strip()[:60] for n in body.names if n.strip()]
    if not names:
        raise HTTPException(400, "Give at least one name.")
    return {"created": [quota().store.add_user(n) for n in names]}


@app.post("/api/admin/users/{code}")
def admin_edit(code: str, body: EditUser, request: Request):
    admin(request)
    if not quota().store.user(code):
        raise HTTPException(404, "No such code.")
    quota().store.set_user(code, body.active, (body.name or "").strip() or None)
    return {"ok": True}


@app.delete("/api/admin/users/{code}")
def admin_delete(code: str, request: Request):
    admin(request)
    quota().store.delete_user(code)
    return {"ok": True}


@app.post("/api/transcript")
def transcript(req: TranscriptReq, request: Request):
    guard(request)
    try:
        key = (video_id(req.url), req.language or "", req.translate_to or "")
        if req.translate_to and not lang_ok(req.translate_to.strip()):
            raise TranscriptError("Please choose a language name, like Hindi or French.")
    except TranscriptError as e:
        raise HTTPException(400, str(e))
    with _state_lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    limiter.check("transcript", visitor(request), TRANSCRIPTS_PER_HOUR)
    try:
        res = get_transcript(req.url, req.language, cookies=os.environ.get("YTEXT_COOKIES"),
                             translate_to=(req.translate_to or "").strip() or None)
    except TranscriptError as e:
        raise HTTPException(400, str(e))
    with _state_lock:
        _cache[key] = res
        while len(_cache) > 300:
            _cache.popitem(last=False)
    return res


@app.post("/api/task")
def task(req: TaskReq, request: Request):
    guard(request)
    code = user_of(request)
    prompt = build_prompt(req)
    if code is None:  # no personal codes: the simple per-visitor limits apply
        limiter.check("ai", visitor(request), AI_PER_HOUR)
        limiter.check_day(AI_PER_DAY)
        return run_task(req, prompt)
    q = quota()
    try:
        slot = q.reserve(code)
    except LimitReached as e:
        raise HTTPException(429, limit_detail(e.info))
    try:
        return run_task(req, prompt)
    except BaseException:
        q.refund(code, slot)  # the AI didn't answer: the request isn't counted
        raise


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/", StaticFiles(directory=STATIC), name="static")
