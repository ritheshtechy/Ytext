"""AI mode: classify the video, explain it section by section, and attach the
video frames the speaker is pointing at ("as you can see here…")."""
from __future__ import annotations

import base64
import json
import os
import re
from typing import Callable, Optional

from frames import extract_frame, is_duplicate
from models import Frame, Section, Segment, fmt_time

Progress = Callable[[float, str], None]
DEFAULT_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
CHUNK_CHARS = 60_000

# Phrases that usually mean "look at the screen" - passed to the AI as hints.
VISUAL_CUES = re.compile(
    r"\b(as you can see|you can see|look at|looking at|on (the|your) screen|this (diagram|chart|graph|slide|"
    r"picture|image|figure|table|code|screen|page|window|demo)|here (we|you) (have|see)|let me show|"
    r"i('| a)m showing|shown (here|above|below)|over here|right here|this part here|if you look|"
    r"as shown|the (diagram|chart|graph|slide|figure|screenshot)|whiteboard|draw(ing)?)\b",
    re.I,
)


# ---------------------------------------------------------------- helpers
def transcript_lines(segments: list[Segment], with_cues: bool = True) -> list[str]:
    lines = []
    for s in segments:
        cue = "  [VISUAL-CUE]" if with_cues and VISUAL_CUES.search(s.text) else ""
        lines.append(f"[{int(s.start)}s | {fmt_time(s.start)}] {s.speaker}: {s.text}{cue}")
    return lines


def chunk_lines(lines: list[str], limit: int = CHUNK_CHARS) -> list[list[str]]:
    chunks, cur, size = [], [], 0
    for ln in lines:
        if cur and size + len(ln) > limit:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(ln)
        size += len(ln) + 1
    if cur:
        chunks.append(cur)
    return chunks


def parse_json(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.M).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"(\{.*\}|\[.*\])", text, re.S)
        if m:
            return json.loads(m.group(1))
        raise


def _client(api_key: Optional[str]):
    import anthropic

    key = api_key or os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise ValueError("AI mode needs an Anthropic API key (ANTHROPIC_API_KEY).")
    return anthropic.Anthropic(api_key=key)


class RefusalError(RuntimeError):
    """Claude declined the request (stop_reason == "refusal")."""


def _ask(client, model: str, system: str, content, max_tokens: int = 6000) -> str:
    kw = dict(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": content}],
    )
    try:
        # Streaming avoids HTTP timeouts on long outputs; server-side fallback re-runs the
        # request on another model if the first one declines.
        with client.beta.messages.stream(
            betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw
        ) as stream:
            resp = stream.get_final_message()
    except TypeError:  # older SDK without `fallbacks` support
        with client.messages.stream(**kw) as stream:
            resp = stream.get_final_message()
    if resp.stop_reason == "refusal":
        raise RefusalError("Claude declined to process this part of the video.")
    return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")


# ---------------------------------------------------------------- steps
def overview(client, model: str, title: str, segments: list[Segment]) -> dict:
    lines = transcript_lines(segments, with_cues=False)
    text = "\n".join(lines)
    if len(text) > 40_000:  # beginning + end is enough to classify
        text = text[:25_000] + "\n...\n" + text[-15_000:]
    system = "You analyse YouTube video transcripts. Reply with JSON only."
    prompt = f"""Video title: {title}

Transcript (with speaker labels):
{text}

Return JSON:
{{
  "video_type": "conversation" | "explanation" | "mixed" | "other",
  "summary": "3-5 sentence summary in simple language",
  "speaker_names": {{"Speaker 1": "best guess of who they are, e.g. 'Host (Rahul)' or 'Interviewer' or 'Narrator'; keep the label if unknown"}},
  "shows_visuals": true if the speaker likely shows slides/diagrams/code/demos on screen
}}"""
    try:
        data = parse_json(_ask(client, model, system, prompt, 2000))
    except (ValueError, RefusalError):
        data = {}
    return data if isinstance(data, dict) else {}


def explain_chunk(client, model: str, title: str, video_type: str, lines: list[str]) -> list[dict]:
    system = (
        "You are a teacher who turns video transcripts into clear explanations. "
        "Reply with a JSON array only, no commentary."
    )
    prompt = f"""Video title: {title}
Video type: {video_type}

Transcript lines look like "[seconds | mm:ss] Speaker: text". Lines marked [VISUAL-CUE] often mean the
speaker is pointing at something on screen.

{chr(10).join(lines)}

Split this transcript into logical sections (one per topic / question-answer / step) and explain each one
in simple, friendly language, as if teaching someone who has not watched the video.

Return a JSON array. Each item:
{{
  "title": "short section title",
  "start": start second (number),
  "end": end second (number),
  "explanation": "clear explanation, 2-6 sentences. For conversations say who said/argued what.",
  "key_points": ["short bullet", "..."],
  "visual_needed": true only if the speaker refers to something SHOWN on screen (diagram, slide, chart, code, demo, UI, whiteboard) that a reader would need to see to understand,
  "visual_timestamps": [up to 3 second-marks, each 1-3 s AFTER the speaker starts pointing at the visual; [] if none],
  "visual_reason": "what the viewer is being shown (one short sentence), '' if none"
}}
Use only timestamps that exist in the transcript range. Do not invent content."""
    last_err: Exception | None = None
    for _ in range(2):  # one retry if the reply was not valid JSON
        try:
            data = parse_json(_ask(client, model, system, prompt, 16000))
            items = data if isinstance(data, list) else data.get("sections", [])
            return [d for d in items if isinstance(d, dict)]
        except ValueError as e:
            last_err = e
    raise ValueError(f"AI returned unreadable output: {last_err}")


def caption_frame(client, model: str, frame_path: str, spoken: str) -> str:
    with open(frame_path, "rb") as f:
        b64 = base64.standard_b64encode(f.read()).decode()
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}},
        {
            "type": "text",
            "text": (
                "This is a frame from a video. The speaker is saying around this moment:\n"
                f'"{spoken[:600]}"\n\n'
                "In 1-2 sentences, describe what is shown (include any key text/labels visible) and how it "
                "connects to what is being said. Plain text only."
            ),
        },
    ]
    return _ask(client, model, "You describe video frames concisely.", content, 300).strip()


def spoken_near(segments: list[Segment], t: float, window: float = 20.0) -> str:
    return " ".join(s.text for s in segments if s.end >= t - window / 2 and s.start <= t + window / 2)


# ---------------------------------------------------------------- main entry
def run_ai_mode(
    title: str,
    segments: list[Segment],
    video_path: Optional[str],
    frames_dir: str,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    max_frames: int = 30,
    caption_frames: bool = True,
    progress: Progress = lambda f, m: None,
    duration: float = 0.0,
) -> tuple[dict, list[Section]]:
    model = model or DEFAULT_MODEL
    client = _client(api_key)

    progress(0.0, "AI: understanding what kind of video this is…")
    ov = overview(client, model, title, segments)
    vtype = ov.get("video_type", "other")

    chunks = chunk_lines(transcript_lines(segments))
    raw: list[dict] = []
    for i, ch in enumerate(chunks):
        progress(0.1 + 0.5 * i / len(chunks), f"AI: explaining part {i + 1}/{len(chunks)}…")
        try:
            raw.extend(explain_chunk(client, model, title, vtype, ch))
        except (ValueError, RefusalError) as e:  # keep going with the other parts
            progress(0.1 + 0.5 * i / len(chunks), f"(part {i + 1} skipped: {e})")
    if not raw:
        raise RuntimeError("AI mode could not explain any part of this video.")

    sections: list[Section] = []
    for r in raw:
        try:
            sections.append(
                Section(
                    title=str(r.get("title", "Section")),
                    start=float(r.get("start", 0)),
                    end=float(r.get("end", 0)),
                    explanation=str(r.get("explanation", "")),
                    key_points=[str(k) for k in r.get("key_points", [])],
                    visual_reason=str(r.get("visual_reason", "")) if r.get("visual_needed") else "",
                    frames=[Frame(time=float(t), path="") for t in (r.get("visual_timestamps") or [])[:3]]
                    if r.get("visual_needed")
                    else [],
                )
            )
        except (TypeError, ValueError):
            continue
    sections.sort(key=lambda s: s.start)

    # ---- grab the frames the speaker is pointing at
    if video_path and os.path.exists(video_path):
        want = [(s, f) for s in sections for f in s.frames]
        seen: list[int] = []
        kept = 0
        for i, (sec, fr) in enumerate(want):
            progress(0.6 + 0.4 * i / max(len(want), 1), f"AI: capturing frame {i + 1}/{len(want)}…")
            if duration:
                fr.time = min(max(fr.time, 0.0), max(duration - 1.0, 0.0))
            out = os.path.join(frames_dir, f"frame_{int(fr.time * 1000):08d}.jpg")
            ok = kept < max_frames and extract_frame(video_path, fr.time, out)
            if ok and not is_duplicate(out, seen):
                fr.path = out
                kept += 1
                if caption_frames:
                    try:
                        fr.caption = caption_frame(client, model, out, spoken_near(segments, fr.time))
                    except Exception as e:  # captioning is optional
                        fr.caption = ""
                        progress(0.6, f"(caption skipped: {e})")
            elif ok:
                os.remove(out)
        for sec in sections:
            sec.frames = [f for f in sec.frames if f.path]
    else:
        for sec in sections:
            sec.frames = []
    progress(1.0, "AI explanation ready.")
    return ov, sections
