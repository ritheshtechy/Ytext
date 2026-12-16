"""Command-line version.

  python cli.py "https://youtu.be/XXXX"                       # transcript with speakers
  python cli.py "https://youtu.be/XXXX" --ai                  # + AI explanation with images
  python cli.py URL --backend assemblyai --ai --out result
"""
import argparse
import os
import sys

from pipeline import Options, run
from report import build_html, explanation_text, transcript_text


def main() -> None:
    p = argparse.ArgumentParser(description="YouTube -> speaker-labelled transcript + AI explanation")
    p.add_argument("url")
    p.add_argument("--backend", choices=["local", "assemblyai"], default="local")
    p.add_argument("--model", default="small", help="Whisper model for local backend")
    p.add_argument("--language", default=None)
    p.add_argument("--speakers", type=int, default=None, help="number of speakers if known")
    p.add_argument("--ai", action="store_true", help="AI mode: explain and capture images")
    p.add_argument("--claude-model", default=None, help="Claude model for AI mode (default: $CLAUDE_MODEL or claude-sonnet-5-5)")
    p.add_argument("--merge", action="store_true", help="merge consecutive lines from the same speaker")
    p.add_argument("--max-frames", type=int, default=30)
    p.add_argument("--no-captions", action="store_true", help="don't have AI describe each frame")
    p.add_argument("--cookies", default=None)
    p.add_argument("--out", default="output", help="output folder")
    a = p.parse_args()

    def progress(f, m):
        print(f"[{int(f * 100):3d}%] {m}", file=sys.stderr)

    opt = Options(
        backend=a.backend, whisper_model=a.model, language=a.language, num_speakers=a.speakers,
        hf_token=os.environ.get("HF_TOKEN"), assemblyai_key=os.environ.get("ASSEMBLYAI_API_KEY"),
        ai_mode=a.ai, anthropic_key=os.environ.get("ANTHROPIC_API_KEY"), claude_model=a.claude_model,
        max_frames=a.max_frames, caption_frames=not a.no_captions, cookies_file=a.cookies,
    )
    try:
        res = run(a.url, opt, progress)
    except Exception as e:
        sys.exit(f"Error: {type(e).__name__}: {e}")
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "transcript.txt"), "w", encoding="utf-8") as f:
        f.write(transcript_text(res, merge_same_speaker=a.merge))
    if res.sections:
        with open(os.path.join(a.out, "explanation.txt"), "w", encoding="utf-8") as f:
            f.write(explanation_text(res))
    with open(os.path.join(a.out, "report.html"), "w", encoding="utf-8") as f:
        f.write(build_html(res))
    print(f"Saved to {a.out}/ (transcript.txt, report.html" + (", explanation.txt)" if res.sections else ")"))


if __name__ == "__main__":
    main()
