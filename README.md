# YText

**Learn from YouTube as text.** Paste a video link, take the transcript, and read it anywhere: on a bus, a train,
or anywhere watching a video isn't practical.

- **Take transcript.** Paste a YouTube link. YText reads the video's captions in seconds; if a video has none it can
  listen to the audio instead (optional, see below).
- **Readable.** The original transcript with its timings, exactly as spoken. Read only: no marking or editing.
  Each time links to that moment in the video.
- **AI mode.** Claude rewrites the transcript as clean, readable text with no timings and no speaker labels:
  punctuation fixed, filler words removed, paragraphs and headings added, and nothing summarised away.
  Select words to **highlight** them in three colours and **add notes**; press **Edit text** to correct anything.
- **Download PDF.** Your AI-mode text with highlights, plus a "My notes" page.
- **Language.** Translate either view into any language: pick from the list or type one. Highlights and notes
  stay attached to the translated words.
- **Library.** Every video you open is saved on your device with your notes, so you can keep reading offline.

## Start it
1. Install Python 3.10 or newer.
2. Set your Claude key (for AI mode and translation): create one at https://console.anthropic.com and set
   `ANTHROPIC_API_KEY` (or sign in once with `ant auth login`).
3. Double-click **`run.bat`** (Windows) or run **`./run.sh`** (macOS/Linux). It installs what's needed and opens
   YText at http://127.0.0.1:8000.

Or by hand:
```
pip install -r ytext/requirements.txt
python -m ytext
```

**On your phone:** start it with `python -m ytext --host 0.0.0.0`, then open `http://<your computer's IP>:8000`
on a phone on the same Wi-Fi. Videos you open stay saved in that phone's browser for offline reading.

### Options
| Setting | How |
|---|---|
| Claude model | `YTEXT_MODEL` environment variable (default `claude-opus-5-5`; `claude-sonnet-5-5` is cheaper) |
| Port | `python -m ytext --port 9000` |
| "Sign in to confirm you're not a bot" | export `cookies.txt` from your browser and set `YTEXT_COOKIES=/path/to/cookies.txt` |
| Videos without captions | `pip install faster-whisper` and YText transcribes the audio itself (needs ffmpeg; slower) |

## Online preview
`ytext/static/index.html` also runs as a hosted page with no server. There it can't fetch from YouTube (browsers
block that), so you paste the transcript instead; everything else works the same.

## Tests
```
pip install pytest httpx -r ytext/requirements.txt
python -m pytest tests
```
The tests run offline: YouTube and Claude are replaced with stand-ins.

## Project layout
- `ytext/`: the YText app (`server.py` API, `transcript.py` caption fetching, `static/index.html` the app itself).
- `app.py`, `cli.py` and the other top-level modules: the earlier speaker-transcript and video-frame tool
  (`streamlit run app.py`), described below.

---

# Older tool: speaker transcript + AI explainer with video frames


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
