# YouTube → Speaker Transcript + AI Explainer

Paste a YouTube link and get:
1. **Full transcript with who is speaking** (`[02:15] Speaker 1: …`), downloadable as text.
2. **AI mode** – detects if the video is a conversation or an explanation, explains it section by
   section, and **captures the video frames where the speaker points at something on screen**
   ("as you can see in this diagram…"), with an AI description of each image. Exports a single HTML report.

## Setup
1. Install Python 3.10+ and **ffmpeg** (`winget install ffmpeg` on Windows).
2. `pip install -r requirements.txt`
3. Keys (set as environment variables, or type in the sidebar):
   - `ANTHROPIC_API_KEY` – for AI mode (https://console.anthropic.com)
   - Speaker detection, pick ONE:
     - **Local/free:** `HF_TOKEN` (Hugging Face token). Accept the terms on
       https://hf.co/pyannote/speaker-diarization-3.1 and https://hf.co/pyannote/segmentation-3.0
     - **Cloud/easy:** `ASSEMBLYAI_API_KEY`, then choose the AssemblyAI engine.

## Run
Easiest: double-click **`run.bat`** (Windows) or run **`./run.sh`** (macOS/Linux). It creates a virtualenv,
installs everything and opens the web UI in your browser.

Manually:
```
streamlit run app.py                     # web UI
python cli.py "URL" --ai --out result    # command line
```

CLI options: `--backend local|assemblyai`, `--model tiny|base|small|medium|large-v3` (Whisper),
`--language en`, `--speakers 2`, `--ai`, `--claude-model claude-opus-5-5`, `--max-frames 30`,
`--no-captions`, `--merge` (join consecutive lines of the same speaker), `--cookies cookies.txt`, `--out DIR`.

The Claude model defaults to `claude-sonnet-5-5`; change it in the sidebar, with `--claude-model`, or with
the `CLAUDE_MODEL` environment variable. If Claude declines a part of the video, the request is retried on a
fallback model automatically; if a part still fails it is skipped and the rest is explained.
Outputs: `transcript.txt`, `explanation.txt`, `report.html` (images embedded).

## Tests
```
pip install pytest pillow
python -m pytest tests
```
The tests run offline (no API keys, no model downloads); they need ffmpeg for the frame tests.

## Notes
- Without an HF token the local engine still transcribes, but labels everyone "Speaker 1".
- CPU is slow for long videos: use Whisper `base`/`small`, or AssemblyAI.
- If YouTube says "sign in to confirm you're not a bot", export `cookies.txt` from your browser and pass it
  in the sidebar / `--cookies`.
- Only process videos you have the right to use.
