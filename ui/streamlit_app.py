"""Streamlit UI. Run: streamlit run ui/streamlit_app.py"""
import html
import json
import os
import re
import time

import requests
import streamlit as st
import streamlit.components.v1 as components

DEFAULT_API = os.getenv("API_URL", "http://localhost:8000")
VIDEO_BOX_H = 560  # px height of each video frame in the results gallery

st.set_page_config(page_title="Shorts Studio", page_icon="🎬", layout="wide")

st.session_state.setdefault("selected_url", "")
st.session_state.setdefault("selected_title", "")
st.session_state.setdefault("search_results", [])
st.session_state.setdefault("job", None)
st.session_state.setdefault("video_cache", {})

st.markdown(
    """
    <style>
      .block-container {padding-top: 2rem; max-width: 1400px;}
      .hero h1 {font-size: 2.1rem; margin-bottom: .2rem;}
      .hero p {color: #8b8fa3; margin-top: 0;}
      .step {font-size: .78rem; font-weight: 700; letter-spacing: .08em;
             text-transform: uppercase; color: #ff4b6e; margin: 1.2rem 0 .3rem;}
      .sel-card {border: 1px solid rgba(255,75,110,.45); background: rgba(255,75,110,.08);
                 border-radius: 12px; padding: .7rem 1rem; margin: .4rem 0 .8rem;}
      .sel-card b {display:block;}
      .sel-card span {color:#8b8fa3; font-size:.85rem; word-break: break-all;}
      div[data-testid="stVerticalBlockBorderWrapper"] img {border-radius: 8px;}
    </style>
    """,
    unsafe_allow_html=True,
)


def fmt_duration(sec):
    if not sec:
        return ""
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def api(method, path, **kw):
    r = requests.request(method, f"{api_url}{path}", timeout=kw.pop("timeout", 60), **kw)
    if not r.ok:
        try:
            detail = r.json().get("detail", r.text)
        except Exception:
            detail = r.text
        raise RuntimeError(detail)
    return r


def gallery_html(outputs, preset, base_url, cols):
    """All clips of one format in a grid. Playing one video pauses the others."""
    ratio = f"{preset['width']} / {preset['height']}"
    cards = []
    for o in outputs:
        src = html.escape(base_url + o["url"], quote=True)
        cards.append(f"""
        <div class="card">
          <div class="frame"><video src="{src}" controls playsinline preload="metadata"
               style="aspect-ratio:{ratio}"></video></div>
          <div class="meta">
            <div class="row"><span class="num">Clip {o['clip']}</span>
              <span class="score">★ {o['score']}</span>
              <span class="dur">{o['duration']}s · starts {fmt_duration(o['start']) or '0:00'}</span></div>
            <div class="title">{html.escape(o['title'])}</div>
            <div class="hook">“{html.escape(o['hook'])}”</div>
            <div class="reason">{html.escape(o['reason'])}</div>
          </div>
        </div>""")
    return f"""
    <meta charset="utf-8">
    <style>
      body {{margin:0; font-family: "Source Sans Pro", system-ui, sans-serif; color:#e6e7ee;}}
      .grid {{display:grid; grid-template-columns: repeat({cols}, minmax(0,1fr)); gap:20px;}}
      .card {{background:#16171f; border:1px solid #2a2c38; border-radius:16px; overflow:hidden;}}
      .card.playing {{border-color:#ff4b6e; box-shadow:0 0 0 2px rgba(255,75,110,.35);}}
      .frame {{height:{VIDEO_BOX_H}px; background:#000; display:flex; align-items:center;
               justify-content:center;}}
      video {{max-width:100%; max-height:100%; height:100%; background:#000; display:block;}}
      .meta {{padding:12px 14px 14px;}}
      .row {{display:flex; gap:8px; align-items:center; font-size:12px; color:#8b8fa3;}}
      .num {{font-weight:700; color:#e6e7ee;}}
      .score {{background:rgba(255,75,110,.15); color:#ff7a93; padding:1px 8px; border-radius:99px;
               font-weight:700;}}
      .dur {{margin-left:auto;}}
      .title {{font-size:17px; font-weight:700; margin:8px 0 4px; line-height:1.25;}}
      .hook {{font-size:13px; color:#c9cad4; font-style:italic;}}
      .reason {{font-size:12px; color:#8b8fa3; margin-top:4px;}}
    </style>
    <div class="grid">{''.join(cards)}</div>
    <script>
      const vids = Array.from(document.querySelectorAll("video"));
      vids.forEach(v => {{
        v.addEventListener("play", () => {{
          vids.forEach(o => {{ if (o !== v && !o.paused) o.pause(); }});
          document.querySelectorAll(".card").forEach(c => c.classList.remove("playing"));
          v.closest(".card").classList.add("playing");
        }});
        v.addEventListener("pause", () => v.closest(".card").classList.remove("playing"));
      }});
    </script>"""


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown("### ⚙️ Settings")
    api_url = st.text_input("Backend URL", DEFAULT_API)
    try:
        health = api("GET", "/api/health", timeout=5).json()
        presets = api("GET", "/api/presets", timeout=5).json()
        st.success(f"Backend OK · {health['llm_provider']} · {health['llm_model']}")
        if health["llm_provider"] == "groq" and not health["groq_key_set"]:
            st.warning("GROQ_API_KEY is missing in .env")
    except Exception:
        st.error("Backend not reachable. Start it with:\n\n`uvicorn app.main:app --reload`")
        st.stop()

    st.markdown("#### Output")
    chosen = st.multiselect(
        "Formats", list(presets), default=[k for k in ("reels", "shorts") if k in presets],
        format_func=lambda k: presets[k]["label"],
    )
    num_clips = st.slider("Number of clips", 1, 8, 3)
    framing = st.radio(
        "Framing", ["blur", "crop"], horizontal=True,
        format_func=lambda x: {"blur": "Fit + blur", "crop": "Center crop"}[x],
        help="Blur keeps the whole frame visible; crop fills the screen.",
    )
    captions = st.toggle("Burn-in captions", value=True)

# ------------------------------------------------------------------- main
st.markdown(
    '<div class="hero"><h1>🎬 Shorts Studio</h1>'
    "<p>Turn any YouTube video into Reels &amp; Shorts with AI-picked highlights and captions.</p></div>",
    unsafe_allow_html=True,
)

st.markdown('<div class="step">Step 1 · Choose a video</div>', unsafe_allow_html=True)
tab_search, tab_link = st.tabs(["🔎 Search YouTube", "🔗 Paste link"])

with tab_search:
    with st.form("search_form", clear_on_submit=False, border=False):
        c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
        q = c1.text_input("Search keywords", placeholder="e.g. startup founder interview")
        go = c2.form_submit_button("Search", type="primary", width="stretch")
    if go and q.strip():
        with st.spinner("Searching…"):
            try:
                st.session_state.search_results = api("GET", "/api/search", params={"q": q}).json()
            except Exception as e:
                st.error(str(e))
    results = st.session_state.search_results
    if results:
        cols = st.columns(4)
        for i, r in enumerate(results):
            is_sel = r["url"] == st.session_state.selected_url
            with cols[i % 4]:
                with st.container(border=True):
                    st.image(r["thumbnail"], width="stretch")
                    st.markdown(f"**{r['title'][:70]}{'…' if len(r['title']) > 70 else ''}**")
                    st.caption(f"{r['channel']} · {fmt_duration(r['duration'])}")
                    clicked = st.button(
                        "✅ Selected" if is_sel else "Select", key=f"sel_{r['id']}",
                        type="primary" if is_sel else "secondary", width="stretch")
                    if clicked and not is_sel:
                        st.session_state.selected_url = r["url"]
                        st.session_state.selected_title = r["title"]
                        st.rerun()

with tab_link:
    pasted = st.text_input("YouTube link", placeholder="https://www.youtube.com/watch?v=…")
    if pasted and pasted.strip() != st.session_state.selected_url:
        st.session_state.selected_url = pasted.strip()
        st.session_state.selected_title = ""

url = st.session_state.selected_url
valid = bool(url) and bool(re.match(r"^https?://", url))

st.markdown('<div class="step">Step 2 · Generate</div>', unsafe_allow_html=True)
if url and valid:
    st.markdown(
        f'<div class="sel-card"><b>🎯 {html.escape(st.session_state.selected_title or "Selected link")}</b>'
        f"<span>{html.escape(url)}</span></div>",
        unsafe_allow_html=True,
    )
elif url:
    st.warning("That doesn't look like a link.")
else:
    st.caption("Pick a search result or paste a link first.")

if not chosen:
    st.caption("Choose at least one output format in the sidebar.")

g1, g2 = st.columns([1, 3], vertical_alignment="center")
generate = g1.button("✨ Generate shorts", type="primary", disabled=not (valid and chosen),
                     width="stretch")
g2.caption(
    f"{num_clips} clip(s) × {len(chosen)} format(s) · "
    f"{'blurred background' if framing == 'blur' else 'center crop'} · "
    f"captions {'on' if captions else 'off'}"
)
if generate:
    try:
        job_id = api("POST", "/api/jobs", json={
            "url": url, "presets": chosen, "num_clips": num_clips,
            "framing": framing, "captions": captions,
        }).json()["id"]
        st.session_state.job = job_id
        st.session_state.video_cache = {}
    except Exception as e:
        st.error(str(e))

# ----------------------------------------------------------- progress/results
job_id = st.session_state.job
if job_id:
    st.divider()
    job = api("GET", f"/api/jobs/{job_id}").json()
    if job["status"] in ("queued", "running"):
        with st.container(border=True):
            h1, h2 = st.columns([5, 1], vertical_alignment="center")
            h1.markdown(f"**{job['title'] or 'Working…'}**")
            # Clicking re-runs the script, which also interrupts the polling loop below.
            if h2.button("⛔ Cancel", key="cancel_btn", width="stretch"):
                api("POST", f"/api/jobs/{job_id}/cancel")
            box = st.empty()
            while True:
                job = api("GET", f"/api/jobs/{job_id}").json()
                box.progress(min(1.0, job["progress"]), text=job["message"])
                if job["status"] in ("done", "error", "cancelled"):
                    break
                time.sleep(2)
            box.empty()

    if job["status"] == "cancelled":
        st.warning("Cancelled. Partial files were removed.")
    elif job["status"] == "error":
        st.error(f"Failed: {job['error']}")
    elif job["status"] == "done":
        outputs = job["outputs"]
        st.markdown('<div class="step">Results</div>', unsafe_allow_html=True)
        st.markdown(f"#### {job['title'] or ''}")
        formats = list(dict.fromkeys(o["preset"] for o in outputs))
        if not formats:
            st.info("No videos were produced.")
        else:
            fmt = st.segmented_control(
                "Format", formats, default=formats[0], key="result_fmt",
                format_func=lambda k: presets.get(k, {}).get("label", k),
                label_visibility="collapsed",
            ) or formats[0]
            p = presets[fmt]
            shown = [o for o in outputs if o["preset"] == fmt]
            landscape = p["width"] > p["height"]
            n_cols = min(len(shown), 2 if landscape else 3)
            rows = -(-len(shown) // n_cols)
            gallery = gallery_html(shown, p, api_url, n_cols)
            gallery_h = rows * (VIDEO_BOX_H + 170) + (rows - 1) * 20 + 10
            if hasattr(st, "iframe"):
                st.iframe(gallery, height=gallery_h)
            else:  # older Streamlit
                components.html(gallery, height=gallery_h)

            st.markdown("**⬇️ Downloads**")
            dcols = st.columns(n_cols)
            for i, o in enumerate(shown):
                key = f"{job_id}/{o['file']}"
                if key not in st.session_state.video_cache:
                    st.session_state.video_cache[key] = requests.get(
                        f"{api_url}{o['url']}", timeout=120).content
                dcols[i % n_cols].download_button(
                    f"Clip {o['clip']} · {o['title'][:28]}",
                    st.session_state.video_cache[key], file_name=o["file"], mime="video/mp4",
                    key=f"dl_{key}", width="stretch",
                )
            st.caption(f"Files are also saved in data/jobs/{job_id}/outputs/")
