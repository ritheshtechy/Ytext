"""Download a YouTube video (or just its audio) with yt-dlp + ffmpeg."""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
from typing import Optional


def _need_ffmpeg() -> None:
    if not shutil.which("ffmpeg"):
        raise RuntimeError(
            "ffmpeg is not installed or not on PATH. Install it first "
            "(Windows: `winget install ffmpeg`, macOS: `brew install ffmpeg`, "
            "Linux: `sudo apt install ffmpeg`)."
        )


def download(url: str, outdir: str, want_video: bool, cookies_file: Optional[str] = None) -> dict:
    """Return dict(title, duration, audio_path, video_path|None)."""
    import yt_dlp

    _need_ffmpeg()
    # keep audio-only and video downloads apart so a cached file of the wrong kind is never reused
    outdir = os.path.join(outdir, "video" if want_video else "audio")
    os.makedirs(outdir, exist_ok=True)

    opts = {
        "outtmpl": os.path.join(outdir, "video.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "merge_output_format": "mp4",
    }
    if want_video:
        # 720p is enough to read slides/diagrams and keeps the download small.
        opts["format"] = "bv*[height<=720]+ba/b[height<=720]/b"
    else:
        opts["format"] = "bestaudio/best"
    if cookies_file:
        opts["cookiefile"] = cookies_file

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)

    files = [f for f in glob.glob(os.path.join(outdir, "video.*")) if not f.endswith(".part")]
    if not files:
        raise RuntimeError("Download finished but no media file was found.")
    media = max(files, key=os.path.getsize)

    audio_path = os.path.join(outdir, "audio.wav")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", media, "-vn", "-ac", "1", "-ar", "16000", audio_path],
        check=True,
    )
    return {
        "title": info.get("title", "YouTube video"),
        "duration": float(info.get("duration") or 0),
        "audio_path": audio_path,
        "video_path": media if want_video else None,
    }
