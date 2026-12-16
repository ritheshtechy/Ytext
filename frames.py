"""Grab still frames from the video at given timestamps."""
from __future__ import annotations

import os
import subprocess


def extract_frame(video_path: str, t: float, out_path: str) -> bool:
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    r = subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{max(t, 0):.2f}", "-i", video_path,
         "-frames:v", "1", "-vf", "scale='min(1280,iw)':-2", "-q:v", "3", out_path],
        capture_output=True,
    )
    return r.returncode == 0 and os.path.exists(out_path) and os.path.getsize(out_path) > 0


def _ahash(path: str, size: int = 8) -> int:
    from PIL import Image

    img = Image.open(path).convert("L").resize((size, size))
    px = list(img.tobytes())
    avg = sum(px) / len(px)
    bits = 0
    for p in px:
        bits = (bits << 1) | (1 if p > avg else 0)
    return bits


def is_duplicate(path: str, seen: list[int], max_dist: int = 4) -> bool:
    h = _ahash(path)
    for s in seen:
        if bin(h ^ s).count("1") <= max_dist:
            return True
    seen.append(h)
    return False
