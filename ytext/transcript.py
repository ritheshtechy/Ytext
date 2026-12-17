"""Get the transcript of a YouTube video from its link.

Order of attempts:
  1. youtube-transcript-api  - reads the video's captions directly (fast, no download)
  2. yt-dlp                  - reads the same captions another way if (1) is blocked
  3. faster-whisper          - only if the video has no captions at all and it is installed
"""
from __future__ import annotations

import html
import json
import re
import urllib.parse
import urllib.request
from typing import Optional

_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


class TranscriptError(RuntimeError):
    """A message that can be shown to the user as-is."""


def video_id(url: str) -> str:
    """Accept any common YouTube link (watch, youtu.be, shorts, embed, live, music) or a bare id."""
    url = (url or "").strip()
    if _ID.match(url):
        return url
    if not re.match(r"^https?://", url):
        url = "https://" + url
    p = urllib.parse.urlparse(url)
    host = p.netloc.lower().split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    if host == "youtu.be":
        cand = p.path.strip("/").split("/")[0]
    elif host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
        qs = urllib.parse.parse_qs(p.query)
        if "v" in qs:
            cand = qs["v"][0]
        else:
            parts = [x for x in p.path.split("/") if x]
            cand = parts[1] if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v", "e") else ""
    else:
        raise TranscriptError("That doesn't look like a YouTube link.")
    if not _ID.match(cand or ""):
        raise TranscriptError("Couldn't find the video id in that link.")
    return cand


def clean(text: str) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", "", text)  # stray <i>, <font> tags in some captions
    return re.sub(r"\s+", " ", text).strip()


def video_title(vid: str) -> str:
    try:
        q = urllib.parse.urlencode({"url": f"https://www.youtube.com/watch?v={vid}", "format": "json"})
        with urllib.request.urlopen(f"https://www.youtube.com/oembed?{q}", timeout=10) as r:
            return json.load(r).get("title") or "YouTube video"
    except Exception:
        return "YouTube video"


# ------------------------------------------------------------------ proxies
# YouTube often blocks requests from hosting companies' servers. A proxy fixes that:
#   YTEXT_PROXY_URL=http://user:pass@host:port          any HTTP proxy
#   WEBSHARE_PROXY_USERNAME / WEBSHARE_PROXY_PASSWORD     Webshare "residential" proxies
def _proxy_config():
    import os

    from youtube_transcript_api.proxies import GenericProxyConfig, WebshareProxyConfig

    if os.environ.get("WEBSHARE_PROXY_USERNAME"):
        return WebshareProxyConfig(os.environ["WEBSHARE_PROXY_USERNAME"], os.environ.get("WEBSHARE_PROXY_PASSWORD", ""))
    url = os.environ.get("YTEXT_PROXY_URL")
    return GenericProxyConfig(http_url=url, https_url=url) if url else None


def _proxy_url():
    import os

    if os.environ.get("WEBSHARE_PROXY_USERNAME"):
        return (f"http://{os.environ['WEBSHARE_PROXY_USERNAME']}-rotate:{os.environ.get('WEBSHARE_PROXY_PASSWORD', '')}"
                "@p.webshare.io:80")
    return os.environ.get("YTEXT_PROXY_URL")


# ------------------------------------------------------------------ 1. youtube-transcript-api
def choose_api_track(items: list, lang: Optional[str] = None):
    """Pick the track in the language actually spoken in the video.

    Popular videos carry many human-made subtitle tracks (translations by viewers), so "the first
    human-made track" can be Arabic for an English video. YouTube's auto-generated track is made from
    the audio, so its language tells us what is spoken; prefer a human-made track in that language."""
    base = lambda c: c.split("-")[0].lower()
    if lang:
        hit = [t for t in items if base(t.language_code) == base(lang)]
        if hit:
            return next((t for t in hit if not t.is_generated), hit[0])
    spoken = next((t for t in items if t.is_generated), None)
    if spoken:
        return next((t for t in items if not t.is_generated and base(t.language_code) == base(spoken.language_code)), spoken)
    # no auto track: prefer English, else the first one
    return next((t for t in items if base(t.language_code) == "en"), items[0])



def match_language(name: str, langs: list[tuple[str, str]]) -> Optional[str]:
    """Find YouTube's code for a language name ("Hindi" -> "hi") among (name, code) pairs."""
    n = (name or "").strip().lower()
    if not n:
        return None
    for lname, code in langs:
        if lname.lower() == n or code.lower() == n:
            return code
    for lname, code in langs:  # "Chinese" -> "Chinese (Simplified)"
        if lname.lower().startswith(n + " ") or n.startswith(lname.lower() + " "):
            return code
    return None


def _via_api(vid: str, lang: Optional[str], translate_to: Optional[str] = None) -> dict:
    from youtube_transcript_api import YouTubeTranscriptApi

    api = YouTubeTranscriptApi(proxy_config=_proxy_config())
    tl = api.list(vid)
    items = list(tl)
    if not items:
        raise TranscriptError("This video has no captions.")
    pick = choose_api_track(items, lang)
    if translate_to:  # YouTube's own free auto-translate of the captions
        code = match_language(translate_to, [(t.language, t.language_code) for t in pick.translation_languages])
        if not pick.is_translatable or not code:
            raise TranscriptError(f"YouTube can't translate this video's captions into {translate_to}.")
        pick = pick.translate(code)
    fetched = pick.fetch()
    lines = [{"start": round(float(s.start), 2), "text": clean(s.text)} for s in fetched]
    return {
        "language": pick.language_code,
        "language_name": pick.language,
        "auto_generated": bool(pick.is_generated),
        "lines": [l for l in lines if l["text"]],
        "source": "captions",
    }


# ------------------------------------------------------------------ 2. yt-dlp
def parse_json3(data: dict) -> list[dict]:
    lines = []
    for ev in data.get("events", []):
        segs = ev.get("segs")
        if not segs:
            continue
        text = clean("".join(s.get("utf8", "") for s in segs))
        if text:
            lines.append({"start": round(ev.get("tStartMs", 0) / 1000, 2), "text": text})
    return lines


def pick_track(codes: list[str], lang: Optional[str], orig: Optional[str], auto: bool) -> str:
    """Choose a caption track. Auto-captions list every machine-translated language, so for those
    prefer the video's own spoken language ("xx-orig" or the video language)."""
    base = lambda c: c.split("-")[0]
    if lang:
        hit = next((c for c in codes if base(c) == base(lang)), None)
        if hit:
            return hit
    if auto:
        hit = next((c for c in codes if c.endswith("-orig")), None) or next(
            (c for c in codes if orig and c == orig), None) or next(
            (c for c in codes if orig and base(c) == base(orig)), None)
        if hit:
            return hit
    return codes[0]


def _via_ytdlp(vid: str, lang: Optional[str], cookies: Optional[str] = None) -> dict:
    import yt_dlp

    opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    if cookies:
        opts["cookiefile"] = cookies
    if _proxy_url():
        opts["proxy"] = _proxy_url()
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
    for kind, auto in (("subtitles", False), ("automatic_captions", True)):
        tracks = info.get(kind) or {}
        if not tracks:
            continue
        code = pick_track(list(tracks), lang, info.get("language"), auto)
        fmt = next((f for f in tracks[code] if f.get("ext") == "json3"), None)
        if not fmt:
            continue
        px = _proxy_url()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": px, "https": px})) if px \
            else urllib.request.build_opener()
        with opener.open(fmt["url"], timeout=30) as r:
            lines = parse_json3(json.load(r))
        if lines:
            return {"language": code, "language_name": code, "auto_generated": auto, "lines": lines,
                    "source": "captions", "title": info.get("title")}
    raise TranscriptError("This video has no captions.")


# ------------------------------------------------------------------ 3. speech-to-text
def _via_whisper(vid: str, cookies: Optional[str], workdir: str) -> dict:
    import os

    if os.environ.get("YTEXT_NO_SPEECH_TO_TEXT"):
        raise TranscriptError("This video has no captions, so YText can't read it. Try another video.")
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        raise TranscriptError(
            "This video has no captions. Install faster-whisper (pip install faster-whisper) "
            "to let YText listen to the audio and write the transcript itself."
        )
    import os
    import sys

    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from downloader import download
    from transcribe import transcribe_local

    dl = download(f"https://www.youtube.com/watch?v={vid}", os.path.join(workdir, vid), want_video=False,
                  cookies_file=cookies)
    segs = transcribe_local(dl["audio_path"], "small")
    return {"language": "", "language_name": "detected", "auto_generated": True, "title": dl["title"],
            "lines": [{"start": round(s.start, 2), "text": s.text} for s in segs], "source": "speech-to-text"}


def get_transcript(url: str, lang: Optional[str] = None, cookies: Optional[str] = None,
                   workdir: str = "work", translate_to: Optional[str] = None) -> dict:
    vid = video_id(url)
    if translate_to:
        try:
            r = _via_api(vid, lang, translate_to)
        except TranscriptError:
            raise
        except Exception as e:
            raise TranscriptError(f"Couldn't get YouTube's translation right now ({type(e).__name__}).")
        r.update(video_id=vid, url=f"https://www.youtube.com/watch?v={vid}", title=r.get("title") or video_title(vid))
        return r
    errors = []
    result = None
    for fn in (lambda: _via_api(vid, lang), lambda: _via_ytdlp(vid, lang, cookies)):
        try:
            result = fn()
            break
        except TranscriptError as e:
            errors.append(str(e))
        except ImportError:
            continue
        except Exception as e:  # blocked, private, network... try the next way
            errors.append(f"{type(e).__name__}: {e}")
    if result is None:
        blocked = any(k in e for e in errors for k in ("/sorry/", "not a bot", "IpBlocked", "RequestBlocked", "429"))
        if blocked:
            raise TranscriptError(
                "YouTube is blocking requests from this server right now (it asks it to prove it isn't a robot). "
                "This happens to cloud servers: the person running YText can fix it by adding a proxy "
                "(see 'If Take transcript fails online' in the README). On a home computer it works normally."
            )
        if any("no captions" in e for e in errors) or not errors:
            result = _via_whisper(vid, cookies, workdir)
        else:
            raise TranscriptError(
                "Couldn't get the transcript. The video may be private, age-restricted or blocked in your "
                "region, or YouTube is limiting requests. Details: " + " | ".join(errors[-2:])
            )
    result["video_id"] = vid
    result["url"] = f"https://www.youtube.com/watch?v={vid}"
    result["title"] = result.get("title") or video_title(vid)
    return result
