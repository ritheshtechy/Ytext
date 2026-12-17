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

## Put YText online
The repository is ready for **Render** (free to start; `render.yaml` holds the settings). The included `Dockerfile`
also works on any other host that runs containers (Railway, Fly.io, Google Cloud Run…).

1. Sign up at https://render.com with your GitHub account.
2. In Render: **New → Blueprint**, pick the `Ytext` repository and the branch that holds YText.
3. Render asks for the settings below. Fill them in, then press **Apply**.
4. After a few minutes your site is live at an address like `https://ytext-xxxx.onrender.com`.

| Setting | What to put |
|---|---|
| `ANTHROPIC_API_KEY` | Your Claude API key (required). It stays in Render, never in the code. |
| `YTEXT_ACCESS_CODE` | Optional. Set a code to let only people you give it to use the site; leave empty for public. |
| `YTEXT_MODEL` | `claude-opus-5-5` (default, best quality) or `claude-sonnet-5-5` (about half the price). |
| `YTEXT_AI_PER_DAY` | Whole-site cap on AI requests per day, so your Claude bill can't run away (default 3000). |
| `WEBSHARE_PROXY_USERNAME` / `_PASSWORD` | Only if "Take transcript" fails online (see below). |

**Protections built in:** the server only performs YText's own jobs (rewrite a transcript, translate text,
translate lines), so it can't be used as a free general chatbot on your key. Each visitor is limited per hour
(`YTEXT_AI_PER_HOUR`, default 150 AI requests; `YTEXT_TRANSCRIPTS_PER_HOUR`, default 40), and the whole site per day.

**If "Take transcript" fails online:** YouTube often blocks requests coming from hosting companies' servers
(it works fine on your own computer). The fix is a "residential" proxy: create a Webshare account
(https://www.webshare.io, choose a *Residential* plan), and add its proxy username and password as
`WEBSHARE_PROXY_USERNAME` / `WEBSHARE_PROXY_PASSWORD` in Render. Any other proxy works too: set `YTEXT_PROXY_URL`
to `http://user:password@host:port`.

**Costs to expect:** Render's free plan costs nothing but sleeps when unused (the first visit then takes about a
minute); its paid plan stays awake. Claude is billed per use on your key: AI mode on a one-hour lecture (about
9,000 spoken words) costs roughly $0.30 with `claude-opus-5-5` or $0.15 with `claude-sonnet-5-5`, and each
translation about the same again (more for languages like Hindi or Tamil, which take more tokens). Opening a
video again costs nothing: results are saved on the reader's device. A residential proxy, if needed, is a few dollars a month.

**Videos without captions** can't be read by the online version (listening to audio needs a much bigger server);
visitors see a clear message. The version on your own computer can do it with `faster-whisper` installed.

## Android app
`app/` holds YText as an Android app. It takes transcripts on the phone itself (no YouTube blocking, no proxy),
adds **Share → YText** from the YouTube app, and saves PDFs through Android's share menu. AI mode and translation
use your YText server. Build steps and Play Store release: [app/README.md](app/README.md).

## Online preview
`ytext/static/index.html` also runs as a hosted page with no server. Browsers don't let such a page contact
YouTube, so there it only offers a sample lecture to try the reading, AI mode, notes, translation and PDF features.
Taking transcripts from links needs the YText app (on your computer or online).

## Tests
```
pip install pytest httpx -r ytext/requirements.txt
python -m pytest tests
```
The tests run offline: YouTube and Claude are replaced with stand-ins.

## Project layout
- `ytext/`: the YText app (`server.py` API, `transcript.py` caption fetching, `static/index.html` the app itself,
  `static/yt.js` the transcript fetcher used by the Android app).
- `app/`: the Android app (Capacitor project).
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
