/* YText: take a YouTube transcript directly from the phone (Android app).
   Same steps as the server's youtube-transcript-api: read the watch page, ask YouTube's player API
   for the caption tracks, pick the track in the spoken language, download it.
   In the app, fetch() runs natively (CapacitorHttp), so it isn't limited like a web page, and the
   request comes from the user's own connection, which YouTube treats as a normal viewer. */
(function (root) {
  const WATCH = "https://www.youtube.com/watch?v=";
  const CONTEXT = { client: { clientName: "ANDROID", clientVersion: "20.10.38" } };

  class YTError extends Error {}

  function videoId(u) {
    u = (u || "").trim();
    if (/^[\w-]{11}$/.test(u)) return u;
    const m = u.match(/https?:\/\/\S+|(?:www\.|m\.)?youtu(?:\.be|be\.com)\/\S+/i); // also finds a link inside shared text
    if (!m) return null;
    try {
      const x = new URL(/^https?:/i.test(m[0]) ? m[0] : "https://" + m[0]);
      const h = x.hostname.replace(/^(www|m|music)\./, "");
      let id = null;
      if (h === "youtu.be") id = x.pathname.split("/")[1];
      else if (/^youtube(-nocookie)?\.com$/.test(h)) {
        id = x.searchParams.get("v");
        const p = x.pathname.split("/").filter(Boolean);
        if (!id && ["shorts", "embed", "live", "v", "e"].includes(p[0])) id = p[1];
      }
      return id && /^[\w-]{11}$/.test(id) ? id : null;
    } catch (e) {
      return null;
    }
  }

  const ENT = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " " };
  const decode = (s) =>
    s.replace(/&(#x[0-9a-f]+|#\d+|\w+);/gi, (m, e) =>
      e[0] === "#" ? String.fromCodePoint(e[1].toLowerCase() === "x" ? parseInt(e.slice(2), 16) : +e.slice(1)) : ENT[e.toLowerCase()] ?? m);
  const clean = (s) => decode(decode(s).replace(/<[^>]*>/g, "")).replace(/\s+/g, " ").trim();

  /** Caption XML -> [{start, text}]. Handles the classic format and the srv3 one. */
  function parseCaptions(xml) {
    const out = [];
    let m;
    const classic = /<text\b[^>]*\bstart="([\d.]+)"[^>]*>([\s\S]*?)<\/text>/g;
    while ((m = classic.exec(xml))) out.push({ start: Math.round(+m[1] * 100) / 100, text: clean(m[2]) });
    if (!out.length) {
      const srv3 = /<p\b[^>]*\bt="(\d+)"[^>]*>([\s\S]*?)<\/p>/g;
      while ((m = srv3.exec(xml))) out.push({ start: Math.round(+m[1] / 10) / 100, text: clean(m[2]) });
    }
    return out.filter((l) => l.text);
  }

  /** The track in the language spoken in the video (see choose_api_track in ytext/transcript.py). */
  function chooseTrack(items, lang) {
    const base = (c) => c.split("-")[0].toLowerCase();
    if (lang) {
      const hit = items.filter((t) => base(t.code) === base(lang));
      if (hit.length) return hit.find((t) => !t.gen) || hit[0];
    }
    const spoken = items.find((t) => t.gen);
    if (spoken) return items.find((t) => !t.gen && base(t.code) === base(spoken.code)) || spoken;
    return items.find((t) => base(t.code) === "en") || items[0];
  }

  const BLOCKED =
    "YouTube is asking this connection to prove it isn't a robot. Wait a few minutes and try again, or switch between Wi-Fi and mobile data.";

  /** Read the video's page and player data: {id, data, get} (get = text download with the same headers). */
  async function player(url, f) {
    const id = videoId(url);
    if (!id) throw new YTError("That doesn't look like a YouTube link.");
    const headers = { "Accept-Language": "en-US" };
    const get = async (u) => {
      let r;
      try {
        r = await f(u, { headers });
      } catch (e) {
        throw new YTError("Couldn't reach YouTube. Check your internet connection.");
      }
      if (r.status === 429) throw new YTError(BLOCKED);
      if (!r.ok) throw new YTError(`YouTube answered with an error (${r.status}). Try again in a moment.`);
      return r.text();
    };

    let html = await get(WATCH + id);
    if (html.includes('action="https://consent.youtube.com/s"')) {
      const v = (html.match(/name="v" value="(.*?)"/) || [])[1] || "";
      headers.Cookie = "CONSENT=YES+" + v;
      html = await get(WATCH + id);
    }
    const key = (html.match(/"INNERTUBE_API_KEY":\s*"([a-zA-Z0-9_-]+)"/) || [])[1];
    if (!key) throw new YTError(html.includes('class="g-recaptcha"') ? BLOCKED : "Couldn't read this video's page. Check the link.");

    let data;
    try {
      const r = await f(`https://www.youtube.com/youtubei/v1/player?key=${key}`, {
        method: "POST",
        headers: { ...headers, "Content-Type": "application/json" },
        body: JSON.stringify({ context: CONTEXT, videoId: id }),
      });
      data = await r.json();
    } catch (e) {
      throw new YTError("Couldn't reach YouTube. Check your internet connection.");
    }

    const ps = data.playabilityStatus || {};
    if (ps.status && ps.status !== "OK") {
      const reason = ps.reason || "";
      if (/not a bot/i.test(reason)) throw new YTError(BLOCKED);
      if (/age/i.test(reason)) throw new YTError("This video is age-restricted, so YText can't read it.");
      if (ps.status === "ERROR") throw new YTError("This video is unavailable (private, removed or the link is wrong).");
      throw new YTError("YouTube won't play this video here" + (reason ? ": " + reason : "."));
    }
    const caps = data.captions?.playerCaptionsTracklistRenderer;
    const tracks = caps?.captionTracks;
    if (!tracks || !tracks.length) throw new YTError("This video has no captions, so YText can't read it.");
    const items = tracks.map((t) => ({
      code: t.languageCode,
      gen: t.kind === "asr",
      name: t.name?.simpleText || (t.name?.runs || []).map((x) => x.text).join("") || t.languageCode,
      url: t.baseUrl.replace("&fmt=srv3", ""),
      translatable: !!t.isTranslatable,
    }));
    const langs = (caps.translationLanguages || []).map((l) => ({
      code: l.languageCode,
      name: l.languageName?.simpleText || (l.languageName?.runs || []).map((x) => x.text).join("") || l.languageCode,
    }));
    return { id, data, get, items, langs };
  }

  /** Find YouTube's code for a language name ("hindi" -> "hi"); see match_language in ytext/transcript.py. */
  function matchLanguage(name, langs) {
    const n = (name || "").trim().toLowerCase();
    if (!n) return null;
    const exact = langs.find((l) => l.name.toLowerCase() === n || l.code.toLowerCase() === n);
    if (exact) return exact.code;
    const near = langs.find((l) => l.name.toLowerCase().startsWith(n + " ") || n.startsWith(l.name.toLowerCase() + " "));
    return near ? near.code : null;
  }

  async function fetchTranscript(url, opts = {}) {
    const { id, data, get, items } = await player(url, opts.fetch || root.fetch.bind(root));
    const pick = chooseTrack(items, opts.lang);
    const lines = parseCaptions(await get(pick.url));
    if (!lines.length) throw new YTError("The captions for this video came back empty. Try again in a moment.");
    return {
      video_id: id,
      url: WATCH + id,
      title: data.videoDetails?.title || "YouTube video",
      language: pick.code,
      language_name: pick.name.replace(/\s*\(auto-generated\)/i, ""),
      auto_generated: pick.gen,
      track: { code: pick.code, gen: pick.gen },
      lines,
      source: "captions",
    };
  }

  /** YouTube's own free auto-translation of the same caption track into another language. */
  async function translateTranscript(url, track, toName, opts = {}) {
    const { get, items, langs } = await player(url, opts.fetch || root.fetch.bind(root));
    const src = (track && items.find((t) => t.code === track.code && t.gen === track.gen)) || chooseTrack(items);
    const code = matchLanguage(toName, langs);
    if (!src.translatable || !code) throw new YTError(`YouTube can't translate this video's captions into ${toName}.`);
    const lines = parseCaptions(await get(src.url + "&tlang=" + encodeURIComponent(code)));
    if (!lines.length) throw new YTError("YouTube's translation came back empty.");
    return { lines, language: code };
  }

  root.YT = { fetchTranscript, translateTranscript, matchLanguage, videoId, parseCaptions, chooseTrack, YTError };
  if (typeof module !== "undefined") module.exports = root.YT;
})(typeof window !== "undefined" ? window : globalThis);
