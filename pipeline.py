"""End-to-end pipeline: URL -> transcript (+ AI explanation)."""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from typing import Callable, Optional

from models import Result

Progress = Callable[[float, str], None]


@dataclass
class Options:
    backend: str = "local"            # "local" | "assemblyai"
    whisper_model: str = "small"      # tiny/base/small/medium/large-v3
    language: Optional[str] = None    # None = auto-detect
    num_speakers: Optional[int] = None
    hf_token: Optional[str] = None
    assemblyai_key: Optional[str] = None
    ai_mode: bool = False
    anthropic_key: Optional[str] = None
    claude_model: Optional[str] = None
    max_frames: int = 30
    caption_frames: bool = True
    workdir: str = "work"
    cookies_file: Optional[str] = None


def run(url: str, opt: Options, progress: Progress = lambda f, m: None) -> Result:
    from ai_mode import run_ai_mode
    from downloader import download
    from transcribe import transcribe

    folder = os.path.join(opt.workdir, hashlib.md5(url.encode()).hexdigest()[:10])

    # each stage gets a slice of the 0-1 progress bar
    def stage(lo: float, hi: float) -> Progress:
        return lambda f, m: progress(lo + (hi - lo) * f, m)

    progress(0.0, "Downloading video…")
    dl = download(url, folder, want_video=opt.ai_mode, cookies_file=opt.cookies_file)

    segs = transcribe(
        dl["audio_path"],
        opt.backend,
        whisper_model=opt.whisper_model,
        language=opt.language,
        hf_token=opt.hf_token,
        assemblyai_key=opt.assemblyai_key,
        num_speakers=opt.num_speakers,
        progress=stage(0.1, 0.6 if opt.ai_mode else 1.0),
    )
    res = Result(url=url, title=dl["title"], duration=dl["duration"], segments=segs, video_path=dl["video_path"])

    if opt.ai_mode:
        res.overview, res.sections = run_ai_mode(
            res.title,
            segs,
            res.video_path,
            os.path.join(folder, "frames"),
            api_key=opt.anthropic_key,
            model=opt.claude_model,
            max_frames=opt.max_frames,
            caption_frames=opt.caption_frames,
            progress=stage(0.6, 1.0),
            duration=res.duration,
        )
    return res
