// Tests for the on-phone transcript fetcher (ytext/static/yt.js) with a fake YouTube.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const YT = createRequire(import.meta.url)("../../ytext/static/yt.js");

const ok = (body) => ({ ok: true, status: 200, text: async () => body, json: async () => JSON.parse(body) });
function fakeYouTube({ tracks, playability = { status: "OK" }, consent = false, captcha = false } = {}) {
  const calls = [];
  let consentDone = false;
  const f = async (url, opt = {}) => {
    calls.push({ url, opt });
    if (url.startsWith("https://www.youtube.com/watch")) {
      if (captcha) return ok('<div class="g-recaptcha"></div>');
      if (consent && !consentDone && !(opt.headers || {}).Cookie) return ok('<form action="https://consent.youtube.com/s"><input name="v" value="cb.123">');
      consentDone = true;
      return ok('<script>ytcfg.set({"INNERTUBE_API_KEY": "KEY_1"})</script>');
    }
    if (url.startsWith("https://www.youtube.com/youtubei/v1/player?key=KEY_1")) {
      assert.equal(JSON.parse(opt.body).context.client.clientName, "ANDROID");
      return ok(JSON.stringify({ playabilityStatus: playability, videoDetails: { title: "Neural networks" },
        captions: tracks ? { playerCaptionsTracklistRenderer: { captionTracks: tracks } } : undefined }));
    }
    const m = url.match(/lang=(\w+)/);
    return ok(`<?xml version="1.0"?><transcript><text start="0.5" dur="2">hello &amp;#39;${m[1]}&amp;#39; world</text>` +
      `<text start="3.25" dur="2">second &lt;i&gt;line&lt;/i&gt;</text><text start="9" dur="1"></text></transcript>`);
  };
  f.calls = calls;
  return f;
}
const track = (code, asr, name) => ({ languageCode: code, kind: asr ? "asr" : undefined, name: { simpleText: name || code },
  baseUrl: `https://www.youtube.com/api/timedtext?v=x&lang=${code}${asr ? "&kind=asr" : ""}&fmt=srv3` });

test("video ids from links and shared text", () => {
  for (const u of ["https://youtu.be/aircAruvnKk?si=1", "https://www.youtube.com/watch?v=aircAruvnKk&t=4", "https://m.youtube.com/shorts/aircAruvnKk",
    "Watch this! https://youtu.be/aircAruvnKk", "aircAruvnKk", "youtube.com/watch?v=aircAruvnKk"]) assert.equal(YT.videoId(u), "aircAruvnKk", u);
  for (const u of ["https://vimeo.com/1", "hello", ""]) assert.equal(YT.videoId(u), null);
});

test("takes the spoken language, not the first viewer translation", async () => {
  const f = fakeYouTube({ tracks: [track("ar", false, "Arabic"), track("de", false), track("en", false, "English"), track("en", true, "English (auto-generated)")] });
  const r = await YT.fetchTranscript("https://youtu.be/aircAruvnKk", { fetch: f });
  assert.equal(r.language, "en"); assert.equal(r.language_name, "English"); assert.equal(r.auto_generated, false);
  assert.equal(r.title, "Neural networks");
  assert.deepEqual(r.lines, [{ start: 0.5, text: "hello 'en' world" }, { start: 3.25, text: "second line" }]);
  assert.ok(!f.calls.at(-1).url.includes("fmt=srv3"));
});

test("Hindi lecture with only auto captions", async () => {
  const r = await YT.fetchTranscript("aircAruvnKk", { fetch: fakeYouTube({ tracks: [track("en", false), track("hi", true, "Hindi (auto-generated)")] }) });
  assert.equal(r.language, "hi"); assert.equal(r.language_name, "Hindi"); assert.equal(r.auto_generated, true);
});

test("EU consent page is accepted", async () => {
  const f = fakeYouTube({ tracks: [track("en", true)], consent: true });
  await YT.fetchTranscript("aircAruvnKk", { fetch: f });
  assert.equal(f.calls[1].opt.headers.Cookie, "CONSENT=YES+cb.123");
});

test("clear messages for problems", async () => {
  const run = (o) => YT.fetchTranscript("aircAruvnKk", { fetch: fakeYouTube(o) });
  await assert.rejects(run({}), /no captions/);
  await assert.rejects(run({ captcha: true }), /isn't a robot/);
  await assert.rejects(run({ playability: { status: "LOGIN_REQUIRED", reason: "Sign in to confirm you’re not a bot" } }), /isn't a robot/);
  await assert.rejects(run({ playability: { status: "LOGIN_REQUIRED", reason: "Sign in to confirm your age" } }), /age-restricted/);
  await assert.rejects(run({ playability: { status: "ERROR", reason: "Video unavailable" } }), /unavailable/);
  await assert.rejects(YT.fetchTranscript("https://vimeo.com/1", { fetch: fakeYouTube() }), /doesn't look like a YouTube link/);
  await assert.rejects(YT.fetchTranscript("aircAruvnKk", { fetch: async () => { throw new TypeError("offline"); } }), /internet connection/);
});

test("srv3 caption format", () => {
  assert.deepEqual(YT.parseCaptions('<timedtext><body><p t="1500" d="2000">hi <s>there</s></p></body></timedtext>'), [{ start: 1.5, text: "hi there" }]);
});

test("free translation through YouTube", async () => {
  const tr = (code) => ({ ...track(code, false, "English"), isTranslatable: true });
  const base = fakeYouTube({ tracks: [tr("ar"), tr("en")] });
  const f = async (url, opt) => {
    const r = await base(url, opt);
    if (url.includes("youtubei")) {
      const d = JSON.parse(await r.text());
      d.captions.playerCaptionsTracklistRenderer.translationLanguages = [{ languageCode: "hi", languageName: { simpleText: "Hindi" } },
        { languageCode: "zh-Hans", languageName: { runs: [{ text: "Chinese (Simplified)" }] } }];
      return { ok: true, status: 200, json: async () => d, text: async () => JSON.stringify(d) };
    }
    return r;
  };
  f.calls = base.calls;
  const r = await YT.translateTranscript("aircAruvnKk", { code: "en", gen: false }, "hindi", { fetch: f });
  assert.equal(r.language, "hi");
  assert.ok(base.calls.at(-1).url.includes("lang=en") && base.calls.at(-1).url.endsWith("&tlang=hi"));
  assert.equal((await YT.translateTranscript("aircAruvnKk", null, "Chinese", { fetch: f })).language, "zh-Hans");
  await assert.rejects(YT.translateTranscript("aircAruvnKk", null, "Klingon", { fetch: f }), /can't translate/);
});

test("auto-dubbed video: takes the original audio language, not the first dubbed one", async () => {
  // YouTube lists auto-captions for each dubbed audio track; Arabic comes first
  const tracks = [track("ar", true, "Arabic (auto-generated)"), track("hi", true, "Hindi (auto-generated)"),
    track("en", true, "English (auto-generated)"), track("es", true, "Spanish (auto-generated)")];
  const withAudio = (audio) => {
    const base = fakeYouTube({ tracks });
    return async (url, opt) => {
      const r = await base(url, opt);
      if (!url.includes("youtubei")) return r;
      const d = JSON.parse(await r.text());
      d.streamingData = { adaptiveFormats: [{ itag: 1 }, ...audio.map((a) => ({ itag: 2, audioTrack: a }))] };
      return { ok: true, status: 200, json: async () => d, text: async () => JSON.stringify(d) };
    };
  };
  const ar = { displayName: "Arabic", id: "ar.3", audioIsDefault: true };  // default dub for the viewer's region
  const en = { displayName: "English (United States) original", id: "en-US.4", audioIsDefault: false };
  let r = await YT.fetchTranscript("aircAruvnKk", { fetch: withAudio([ar, en]) });
  assert.equal(r.language, "en");
  // no "original" label: the default audio track decides
  r = await YT.fetchTranscript("aircAruvnKk", { fetch: withAudio([{ displayName: "Hindi", id: "hi.4", audioIsDefault: true }]) });
  assert.equal(r.language, "hi");
  // a human-made track in the original language beats the auto one
  assert.equal(YT.chooseTrack([{ code: "en", gen: true }, { code: "en-GB", gen: false }, { code: "ar", gen: true }], null, "en").gen, false);
  // the caption-list audio info is used when there are no audio formats
  assert.equal(YT.originalLanguage({ captions: { playerCaptionsTracklistRenderer: { defaultAudioTrackIndex: 1,
    audioTracks: [{ defaultCaptionTrackIndex: 0 }, { defaultCaptionTrackIndex: 2 }],
    captionTracks: [{ languageCode: "ar" }, { languageCode: "hi" }, { languageCode: "ta" }] } } }), "ta");
});
