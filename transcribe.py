"""Speech-to-text with speaker labels.

Two backends:
  * "local"      - faster-whisper (transcription) + pyannote.audio (who is speaking).
                   Free, runs on your machine. Needs a free Hugging Face token for pyannote.
  * "assemblyai" - one cloud API call does transcription + speaker labels. Needs an API key.
"""
from __future__ import annotations

from typing import Callable, Optional

from models import Segment

Progress = Callable[[float, str], None]
MAX_SEG_SECONDS = 25.0  # split very long monologue blocks so the transcript stays readable


def _noop(frac: float, msg: str) -> None:
    pass


# ---------------------------------------------------------------- helpers
def merge_words(words: list[tuple[float, float, str, str]]) -> list[Segment]:
    """words = [(start, end, speaker, word)] -> segments grouped by speaker."""
    segs: list[Segment] = []
    for start, end, spk, w in words:
        if (
            segs
            and segs[-1].speaker == spk
            and start - segs[-1].end < 2.0
            and end - segs[-1].start < MAX_SEG_SECONDS
        ):
            segs[-1].end = end
            segs[-1].text += " " + w
        else:
            segs.append(Segment(start, end, spk, w))
    for s in segs:
        s.text = s.text.strip()
    return segs


def assign_speaker(start: float, end: float, turns: list[tuple[float, float, str]]) -> Optional[str]:
    """Speaker with the largest time overlap, else the nearest turn."""
    best, best_ov = None, 0.0
    for ts, te, spk in turns:
        ov = min(end, te) - max(start, ts)
        if ov > best_ov:
            best, best_ov = spk, ov
    if best:
        return best
    mid = (start + end) / 2
    nearest = min(turns, key=lambda t: min(abs(mid - t[0]), abs(mid - t[1])), default=None)
    return nearest[2] if nearest else None


def _rename_speakers(segs: list[Segment]) -> list[Segment]:
    order: dict[str, str] = {}
    for s in segs:
        if s.speaker not in order:
            order[s.speaker] = f"Speaker {len(order) + 1}"
        s.speaker = order[s.speaker]
    return segs


# ---------------------------------------------------------------- local
def _diarize(audio_path: str, hf_token: str, num_speakers: Optional[int]) -> list[tuple[float, float, str]]:
    from pyannote.audio import Pipeline

    try:
        pipe = Pipeline.from_pretrained("pyannote/speaker-diarization-3.1", use_auth_token=hf_token)
    except TypeError:  # newer pyannote versions renamed the argument
        pipe = Pipeline.from_pretrained("pyannote/speaker-diarization-3.1", token=hf_token)
    if pipe is None:
        raise RuntimeError(
            "Could not load the pyannote model. Accept the terms at "
            "https://hf.co/pyannote/speaker-diarization-3.1 and "
            "https://hf.co/pyannote/segmentation-3.0 with the same account as your token."
        )
    try:
        import torch

        if torch.cuda.is_available():
            pipe.to(torch.device("cuda"))
    except Exception:
        pass
    kwargs = {"num_speakers": num_speakers} if num_speakers else {}
    out = pipe(audio_path, **kwargs)
    ann = getattr(out, "speaker_diarization", out)
    return [(t.start, t.end, spk) for t, _, spk in ann.itertracks(yield_label=True)]


def transcribe_local(
    audio_path: str,
    whisper_model: str = "small",
    language: Optional[str] = None,
    hf_token: Optional[str] = None,
    num_speakers: Optional[int] = None,
    progress: Progress = _noop,
) -> list[Segment]:
    from faster_whisper import WhisperModel

    progress(0.0, f"Loading Whisper '{whisper_model}' model…")
    model = WhisperModel(whisper_model, device="auto", compute_type="auto")
    seg_iter, info = model.transcribe(
        audio_path, language=language, vad_filter=True, word_timestamps=True, beam_size=5
    )
    total = max(info.duration, 1.0)
    words: list[tuple[float, float, str]] = []
    for seg in seg_iter:
        for w in seg.words or []:
            words.append((w.start, w.end, w.word.strip()))
        progress(min(seg.end / total, 1.0) * 0.8, f"Transcribing… {int(seg.end)}s / {int(total)}s")

    turns: list[tuple[float, float, str]] = []
    if hf_token:
        progress(0.82, "Detecting who is speaking (diarization)…")
        turns = _diarize(audio_path, hf_token, num_speakers)
    else:
        progress(0.82, "No Hugging Face token -> skipping speaker detection (single speaker).")

    tagged = []
    for s, e, w in words:
        spk = assign_speaker(s, e, turns) if turns else "SPEAKER_00"
        tagged.append((s, e, spk or "SPEAKER_00", w))
    segs = _rename_speakers(merge_words(tagged))
    progress(1.0, "Transcript ready.")
    return segs


# ---------------------------------------------------------------- AssemblyAI
def transcribe_assemblyai(
    audio_path: str,
    api_key: str,
    language: Optional[str] = None,
    num_speakers: Optional[int] = None,
    progress: Progress = _noop,
) -> list[Segment]:
    import assemblyai as aai

    aai.settings.api_key = api_key
    kw = dict(speaker_labels=True)
    if num_speakers:
        kw["speakers_expected"] = num_speakers
    if language:
        kw["language_code"] = language
    else:
        kw["language_detection"] = True
    progress(0.1, "Uploading audio to AssemblyAI and transcribing (this can take a few minutes)…")
    tr = aai.Transcriber().transcribe(audio_path, aai.TranscriptionConfig(**kw))
    if tr.status == aai.TranscriptStatus.error:
        raise RuntimeError(f"AssemblyAI error: {tr.error}")
    segs = [
        Segment(u.start / 1000.0, u.end / 1000.0, f"Speaker {u.speaker}", u.text.strip())
        for u in (tr.utterances or [])
    ]
    if not segs and tr.text:
        segs = [Segment(0.0, 0.0, "Speaker 1", tr.text)]
    progress(1.0, "Transcript ready.")
    return segs


def transcribe(audio_path: str, backend: str = "local", **kw) -> list[Segment]:
    if backend == "assemblyai":
        key = kw.get("assemblyai_key")
        if not key:
            raise ValueError("AssemblyAI backend selected but no API key was given.")
        return transcribe_assemblyai(
            audio_path, key, kw.get("language"), kw.get("num_speakers"), kw.get("progress", _noop)
        )
    return transcribe_local(
        audio_path,
        kw.get("whisper_model", "small"),
        kw.get("language"),
        kw.get("hf_token"),
        kw.get("num_speakers"),
        kw.get("progress", _noop),
    )
