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
2. For AI mode: a free Gemini key (https://aistudio.google.com/apikey) as `GEMINI_API_KEY`, or a paid Claude key
   (https://console.anthropic.com) as `ANTHROPIC_API_KEY`.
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
| AI | `GEMINI_API_KEY` (free) or `ANTHROPIC_API_KEY`; see Settings below |
| Port | `python -m ytext --port 9000` |
| "Sign in to confirm you're not a bot" | export `cookies.txt` from your browser and set `YTEXT_COOKIES=/path/to/cookies.txt` |
| Videos without captions | `pip install faster-whisper` and YText transcribes the audio itself (needs ffmpeg; slower) |

## Put YText online (free)
YText can run entirely on free services:

| Part | Free option |
|---|---|
| Taking transcripts | The Android app takes them on the phone: free, no key. |
| Translating the transcript (Readable view) | YouTube's own auto-translate: free, no key. |
| AI mode and translating AI-mode text | Google **Gemini** free tier (free key from Google AI Studio). |
| Server | Render's free plan. |

**1. Get a free Gemini key.** Go to https://aistudio.google.com/apikey, sign in with a Google account, click
**Create API key**, and copy it. No payment card needed. Free-tier limits: a few requests per minute and a daily
cap; when they are reached YText tells users to try again later. On the free tier Google may use what is sent
to improve its products, so the transcripts you process may be seen by Google.

**2. Put the server on Render.**
1. Sign up at https://render.com with **Sign up with GitHub**, and let Render see the **Ytext** repository.
2. **New + → Blueprint**, pick **Ytext**, branch **`claude/beautiful-ride-cx0jz0`**.
3. Paste the Gemini key into **GEMINI_API_KEY**. Leave the other boxes empty. Click **Apply**.
4. When the service shows **Live**, open `https://<your-service>.onrender.com/api/health`. It should say
   `"ai":"gemini"`.
5. In the YText app: **Settings → server address → Save** (or ask for an APK with the address built in).

**Free-plan notes:** Render's free server sleeps after ~15 minutes unused; the first AI request then waits about a
minute. Paid alternatives, if you outgrow the free ones: Claude (`ANTHROPIC_API_KEY`; `YTEXT_MODEL=claude-haiku-5-5`
is about 1 cent per hour-long lecture) and Render's Starter plan.

### Settings
| Setting | What it does |
|---|---|
| `GEMINI_API_KEY` | Free AI through Google Gemini (used when no Claude key is set). |
| `ANTHROPIC_API_KEY` | Paid AI through Claude instead. `YTEXT_MODEL` picks the model (default `claude-opus-5-5`). |
| `YTEXT_AI_PROVIDER` | `gemini` or `claude`, to choose when both keys are set. |
| `YTEXT_GEMINI_MODEL` | A specific Gemini model; by default YText picks the newest stable "flash" model. |
| `YTEXT_ACCESS_CODE` | Optional: only people with the code can use the server. |
| `YTEXT_AI_PER_DAY` | Whole-site cap on AI requests per day (default 3000). |

**Protections built in:** the server only performs YText's own jobs (rewrite a transcript, translate text,
translate lines), so it can't be used as a general chatbot on your key. Each visitor is limited per hour
(`YTEXT_AI_PER_HOUR`, default 150 AI requests; `YTEXT_TRANSCRIPTS_PER_HOUR`, default 40), and the whole site per day.

**If the website's "Take transcript" fails online:** YouTube often blocks requests from hosting companies'
servers. This doesn't affect the Android app, which takes transcripts on the phone. For the website, a
"residential" proxy fixes it (paid, e.g. Webshare): set `WEBSHARE_PROXY_USERNAME` / `WEBSHARE_PROXY_PASSWORD`, or
`YTEXT_PROXY_URL=http://user:password@host:port`.

**Videos without captions** can't be read by the online version; visitors see a clear message. The version on
your own computer can do it with `faster-whisper` installed.

## Personal codes and fair-use batches
For a group of up to 15 people (`YTEXT_MAX_USERS`), each person has a **personal 6-digit code**. The first time
someone opens YText they tap **Get my code** (YText creates it in the app; a few per internet connection per hour)
or **I already have a code**. When all seats are taken, new people are told YText is full; the owner frees a seat by
turning someone off on the owner page. `YTEXT_SIGNUP=off` switches in-app sign-up off (then only the owner makes
codes). The day's free AI allowance is shared fairly:

- The day starts at Google's reset (midnight US Pacific: 1:30 PM India time in winter, 12:30 PM in summer) and is
  is **one 24-hour batch** (`YTEXT_BATCHES` = 4 splits it into 4 batches of 6 hours).
- **D** = 90% of Google's free requests per day (`YTEXT_DAILY_REQUESTS`). If it isn't set, YText learns it when a
  model reaches its limit.
- **Which AI answers: Flash only, one model at a time.** Gemini **3 Flash** answers every request until Google says
  it is used up for the day, then **3.6 Flash**, then **3.8 Flash**. A model that is only busy for a moment is waited
  for (the app shows its progress and retries quietly), never skipped, and a wrong-language answer is asked for again
  from the same model. Flash-Lite and Gemma are not used (`YTEXT_MODELS` can set your own list). On the free plan each
  Flash model gives about 20 requests a day, so `YTEXT_DAILY_REQUESTS` = 60. YText still measures each model's
  **quality** (answers right first time over 7 days) and shows it in Settings.
- Each user's **share per batch** = D ÷ 4 ÷ users who used YText in the last 7 days. What the group leaves unused **carries over** to the next batch,
  shared equally. Nobody gets more than **3×** the share in one batch. In the last batch, what's left is
  first-come (within that cap), since Google resets afterwards. The day never goes above D.
- About **7 requests = 1 hour of lecture** in AI mode. Taking transcripts, YouTube translation, notes and PDFs use none.
- With 15 users and `YTEXT_DAILY_REQUESTS` = 60 (D = 54): about 1 request (≈ 8 minutes of lecture) per person per batch; the free Flash plan suits a few users. (Before, with Flash-Lite and `YTEXT_DAILY_REQUESTS` = 1000, D = 900: 15 requests (≈ 2.1 hours of lecture) per person
  per batch.) Carry-over and fewer active users give each person more.

**Set up (once):**
1. **Free database** so codes and counts survive the free server's sleep: create a free Postgres database (for
   example at https://neon.tech), copy its connection string (`postgresql://…`), and add it on Render as
   `DATABASE_URL`.
2. On Render add `YTEXT_ADMIN_KEY` (any password you choose) and `YTEXT_DAILY_REQUESTS` = `1000`.
3. Open `https://<your-server>/admin.html` with the owner password to see seats, each batch and everyone's use,
   and to turn users off. You can also create codes there yourself.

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
  `static/yt.js` the transcript fetcher used by the Android app, `static/vendor/jspdf` for PDFs).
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

## Windows app (desktop/)

An Electron wrapper around the same app. It fetches transcripts on the PC (like the phone app) and saves PDFs to Downloads\YText.

```
cd desktop
npm install
YTEXT_SERVER=https://ytext.onrender.com npm run web
npx electron-builder --win portable zip --x64
```

The output is in `desktop/dist/`: `YText-Portable-*.exe` (one file, no install) and a zip. The build is not code-signed, so Windows SmartScreen asks "More info → Run anyway" the first time.

## Security (running YText on the internet)

- Secrets (Gemini key, database URL, owner key) live only in Render's environment settings, never in this repository.
- Personal codes: each connection may try at most 20 different wrong codes an hour (`YTEXT_BAD_CODES_PER_HOUR`), then waits; the owner page allows 10 wrong keys an hour. A deleted code that an old app keeps sending counts once.
- Sign-up: 3 new codes an hour per connection and 10 an hour for the whole site (`YTEXT_SIGNUPS_PER_HOUR_ALL`), so a script can't take every seat.
- The visitor's address comes from Cloudflare's `CF-Connecting-IP` (Render is behind Cloudflare), which visitors can't fake.
- Every page has browser safety headers (no framing, only YText's own scripts, HTTPS only) and the API docs pages are off.
- The Windows app connects only to YouTube and the YText server, saves only `.pdf` files, and opens only the PDFs it saved.
- Use a long owner key (`YTEXT_ADMIN_KEY`, 20+ characters) and never share it.
