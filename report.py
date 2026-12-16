"""Turn a Result into a plain-text transcript and a self-contained HTML report."""
from __future__ import annotations

import base64
import html
import os
from typing import Optional

from models import Result, Segment, fmt_time


def _name(speaker: str, names: Optional[dict]) -> str:
    return (names or {}).get(speaker) or speaker


def merged_segments(res: Result, max_gap: float = 2.0) -> list[Segment]:
    """Join consecutive lines from the same speaker into one paragraph."""
    out: list[Segment] = []
    for s in res.segments:
        if out and out[-1].speaker == s.speaker and s.start - out[-1].end <= max_gap:
            out[-1] = Segment(out[-1].start, s.end, s.speaker, f"{out[-1].text} {s.text}".strip())
        else:
            out.append(Segment(s.start, s.end, s.speaker, s.text))
    return out


def transcript_text(res: Result, names: Optional[dict] = None, merge_same_speaker: bool = False) -> str:
    out = [f"{res.title}", res.url, ""]
    segs = merged_segments(res) if merge_same_speaker else res.segments
    for s in segs:
        out.append(f"[{fmt_time(s.start)}] {_name(s.speaker, names)}: {s.text}")
    return "\n".join(out)


def explanation_text(res: Result, names: Optional[dict] = None) -> str:
    out = [res.title, "", f"Type: {res.overview.get('video_type', '-')}", res.overview.get("summary", ""), ""]
    spk = {k: _name(k, names) for k in sorted({s.speaker for s in res.segments})}
    renamed = [f"{k} = {v}" for k, v in spk.items() if k != v]
    if renamed:
        out += ["Speakers: " + ", ".join(renamed), ""]
    for sec in res.sections:
        out.append(f"## [{fmt_time(sec.start)}-{fmt_time(sec.end)}] {sec.title}")
        out.append(sec.explanation)
        for k in sec.key_points:
            out.append(f"  - {k}")
        for f in sec.frames:
            out.append(f"  [image @ {fmt_time(f.time)}] {f.caption}")
        out.append("")
    return "\n".join(out)


def _img_tag(path: str) -> str:
    with open(path, "rb") as fh:
        b64 = base64.b64encode(fh.read()).decode()
    return f'<img src="data:image/jpeg;base64,{b64}" alt="video frame">'


def build_html(res: Result, names: Optional[dict] = None) -> str:
    e = html.escape
    yt = lambda t: f"{res.url}{'&' if '?' in res.url else '?'}t={int(t)}s"
    parts = [
        "<!doctype html><html><head><meta charset='utf-8'>",
        f"<title>{e(res.title)}</title>",
        """<style>
body{font-family:system-ui,Segoe UI,Arial,sans-serif;max-width:900px;margin:30px auto;padding:0 16px;color:#1f2933;line-height:1.55}
h1{font-size:1.6rem} h2{margin-top:2rem;border-bottom:1px solid #e4e7eb;padding-bottom:.3rem}
.tag{display:inline-block;background:#e6f0ff;color:#1b4fbf;border-radius:10px;padding:2px 10px;font-size:.8rem}
.sec{background:#fafbfc;border:1px solid #e4e7eb;border-radius:10px;padding:14px 18px;margin:16px 0}
.sec h3{margin:.1rem 0 .4rem} .time a{color:#1b4fbf;text-decoration:none;font-size:.85rem}
figure{margin:12px 0} img{max-width:100%;border-radius:8px;border:1px solid #d9dee3}
figcaption{font-size:.85rem;color:#52606d}
.line{margin:6px 0}.spk{font-weight:600}.t{color:#7b8794;font-size:.8rem;margin-right:6px}
</style></head><body>""",
        f"<h1>{e(res.title)}</h1>",
        f"<p><span class='tag'>{e(str(res.overview.get('video_type', 'transcript')))}</span> "
        f"<a href='{e(res.url)}'>{e(res.url)}</a></p>",
    ]
    if res.overview.get("summary"):
        parts.append(f"<h2>Summary</h2><p>{e(res.overview['summary'])}</p>")
    if res.sections:
        parts.append("<h2>Explanation</h2>")
        for sec in res.sections:
            parts.append("<div class='sec'>")
            parts.append(
                f"<h3>{e(sec.title)}</h3><div class='time'><a href='{e(yt(sec.start))}'>"
                f"{fmt_time(sec.start)} – {fmt_time(sec.end)}</a></div>"
            )
            parts.append(f"<p>{e(sec.explanation)}</p>")
            if sec.key_points:
                parts.append("<ul>" + "".join(f"<li>{e(k)}</li>" for k in sec.key_points) + "</ul>")
            for f in sec.frames:
                if f.path and os.path.exists(f.path):
                    cap = f.caption or sec.visual_reason
                    parts.append(
                        f"<figure>{_img_tag(f.path)}<figcaption>@ <a href='{e(yt(f.time))}'>"
                        f"{fmt_time(f.time)}</a> – {e(cap)}</figcaption></figure>"
                    )
            parts.append("</div>")
    parts.append("<h2>Transcript</h2>")
    for s in res.segments:
        parts.append(
            f"<div class='line'><span class='t'>[{fmt_time(s.start)}]</span>"
            f"<span class='spk'>{e(_name(s.speaker, names))}:</span> {e(s.text)}</div>"
        )
    parts.append("</body></html>")
    return "\n".join(parts)
