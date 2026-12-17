"""YText server: fetches YouTube transcripts and passes AI requests to Claude.

Run:  python -m ytext            (then open http://127.0.0.1:8000)
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .transcript import TranscriptError, get_transcript

STATIC = Path(__file__).parent / "static"
MODEL = os.environ.get("YTEXT_MODEL", "claude-opus-5-5")

app = FastAPI(title="YText")


class TranscriptReq(BaseModel):
    url: str
    language: Optional[str] = None


class AIReq(BaseModel):
    prompt: str = Field(..., max_length=400_000)
    system: str = ""
    max_tokens: int = Field(32000, ge=256, le=64000)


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
    return {"ok": True, "app": "ytext", "model": MODEL}


@app.post("/api/transcript")
def transcript(req: TranscriptReq):
    try:
        return get_transcript(req.url, req.language, cookies=os.environ.get("YTEXT_COOKIES"))
    except TranscriptError as e:
        raise HTTPException(400, str(e))


@app.post("/api/ai")
def ai(req: AIReq):
    return {"text": ask_claude(req.prompt, req.system, req.max_tokens)}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/", StaticFiles(directory=STATIC), name="static")
