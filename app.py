"""Streamlit UI.  Run:  streamlit run app.py"""
import os

import streamlit as st

from pipeline import Options, run
from report import build_html, explanation_text, transcript_text

st.set_page_config(page_title="YouTube → Transcript + AI Explainer", layout="wide")
st.title("🎬 YouTube → Transcript with Speakers + AI Explainer")

with st.sidebar:
    st.header("Settings")
    backend = st.radio(
        "Transcription engine",
        ["local", "assemblyai"],
        format_func=lambda x: "Local (faster-whisper + pyannote, free)" if x == "local" else "AssemblyAI (cloud, easiest)",
    )
    hf_token = aai_key = None
    if backend == "local":
        whisper_model = st.selectbox("Whisper model", ["tiny", "base", "small", "medium", "large-v3"], index=2)
        hf_token = st.text_input("Hugging Face token (for speaker detection)", type="password",
                                 value=os.environ.get("HF_TOKEN", ""))
    else:
        whisper_model = "small"
        aai_key = st.text_input("AssemblyAI API key", type="password",
                                value=os.environ.get("ASSEMBLYAI_API_KEY", ""))
    language = st.text_input("Language code (blank = auto)", value="")
    n_spk = st.number_input("Number of speakers (0 = auto)", 0, 20, 0)
    st.divider()
    ai_mode = st.toggle("🧠 AI mode (explain + show images)", value=False)
    anth_key = claude_model = None
    max_frames, caption = 30, True
    if ai_mode:
        anth_key = st.text_input("Anthropic API key", type="password",
                                 value=os.environ.get("ANTHROPIC_API_KEY", ""))
        claude_model = st.text_input("Claude model", value=os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5"))
        max_frames = st.slider("Max images to capture", 5, 80, 30)
        caption = st.checkbox("Let AI describe each image", value=True)
    cookies = st.text_input("cookies.txt path (only if YouTube asks you to sign in)", value="")

url = st.text_input("YouTube link", placeholder="https://www.youtube.com/watch?v=…")
go = st.button("Start", type="primary", disabled=not url)

if go:
    bar = st.progress(0.0)
    status = st.empty()

    def progress(frac, msg):
        bar.progress(min(max(frac, 0.0), 1.0))
        status.info(msg)

    opt = Options(
        backend=backend, whisper_model=whisper_model, language=language.strip() or None,
        num_speakers=int(n_spk) or None, hf_token=hf_token or None, assemblyai_key=aai_key or None,
        ai_mode=ai_mode, anthropic_key=anth_key or None, claude_model=claude_model or None,
        max_frames=max_frames, caption_frames=caption, cookies_file=cookies.strip() or None,
    )
    try:
        st.session_state["res"] = run(url.strip(), opt, progress)
        st.session_state["names"] = {}
        status.success("Done!")
    except Exception as e:  # show a friendly error instead of a stack trace
        status.error(f"{type(e).__name__}: {e}")

res = st.session_state.get("res")
if res:
    st.subheader(res.title)
    if res.overview:
        st.caption(f"Detected type: **{res.overview.get('video_type', '?')}**")
        st.write(res.overview.get("summary", ""))

    speakers = sorted({s.speaker for s in res.segments})
    suggested = res.overview.get("speaker_names", {}) if res.overview else {}
    with st.expander("✏️ Rename speakers", expanded=len(speakers) > 1):
        names = {}
        cols = st.columns(max(len(speakers), 1))
        for col, spk in zip(cols, speakers):
            names[spk] = col.text_input(spk, value=st.session_state.get("names", {}).get(spk) or suggested.get(spk, spk),
                                        key=f"name_{spk}")
        st.session_state["names"] = names

    tabs = st.tabs(["📝 Transcript"] + (["🧠 AI explanation"] if res.sections else []))
    with tabs[0]:
        merge = st.checkbox("Merge consecutive lines from the same speaker", value=False)
        txt = transcript_text(res, st.session_state["names"], merge_same_speaker=merge)
        st.text_area("Transcript", txt, height=450)
        st.download_button("Download .txt", txt, file_name="transcript.txt")
    if res.sections:
        with tabs[1]:
            for sec in res.sections:
                with st.container(border=True):
                    st.markdown(f"### {sec.title}")
                    st.caption(f"{int(sec.start // 60):02d}:{int(sec.start % 60):02d} – "
                               f"{int(sec.end // 60):02d}:{int(sec.end % 60):02d}")
                    st.write(sec.explanation)
                    for k in sec.key_points:
                        st.markdown(f"- {k}")
                    for f in sec.frames:
                        st.image(f.path, caption=f.caption or sec.visual_reason)
            st.download_button("Download explanation .txt", explanation_text(res, st.session_state["names"]), file_name="explanation.txt")
    st.download_button("⬇️ Download full report (HTML with images)",
                       build_html(res, st.session_state["names"]), file_name="report.html", mime="text/html")
