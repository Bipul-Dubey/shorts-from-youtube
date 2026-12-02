"""LangGraph pipeline: audio -> transcribe -> highlights -> fetch only those clips -> render."""
import traceback
from typing import TypedDict

from langgraph.graph import END, StateGraph

from . import jobs, youtube
from .config import JOBS_DIR
from .highlights import find_highlights
from .presets import MIN_CLIP_SECONDS, PRESETS
from .render import render_clip
from .transcribe import transcribe

SECTION_PAD = 1.0  # seconds of extra video before/after each clip


class State(TypedDict, total=False):
    job_id: str
    url: str
    presets: list[str]
    num_clips: int
    framing: str
    captions: bool
    audio_path: str
    title: str
    transcript: dict
    clips: list[dict]


def _work(state: State):
    return JOBS_DIR / state["job_id"]


def audio_node(state: State) -> State:
    jid = state["job_id"]
    jobs.update(jid, status="running", stage="download", progress=0.02,
                message="Downloading audio (not the full video)…")
    info = youtube.download_audio(
        state["url"], _work(state),
        on_progress=lambda p: jobs.update(
            jid, progress=0.02 + 0.13 * p, message=f"Downloading audio… {int(p * 100)}%"),
        should_cancel=lambda: jobs.is_cancelled(jid),
    )
    jobs.update(jid, title=info["title"], progress=0.15)
    return {"audio_path": info["path"], "title": info["title"]}


def transcribe_node(state: State) -> State:
    jid = state["job_id"]
    jobs.update(jid, stage="transcribe", message="Transcribing audio…")
    jobs.check_cancel(jid)

    def progress(p):
        jobs.check_cancel(jid)
        jobs.update(jid, progress=0.15 + 0.30 * p)

    transcript = transcribe(state["audio_path"], _work(state), on_progress=progress)
    jobs.check_cancel(jid)
    return {"transcript": transcript}


def fail_node(state: State) -> State:
    raise RuntimeError("No speech was detected in this video, so highlights can't be chosen.")


def highlights_node(state: State) -> State:
    jid = state["job_id"]
    jobs.update(jid, stage="highlights", progress=0.45, message="AI is picking the best moments…")
    max_len = min(PRESETS[p]["max_seconds"] for p in state["presets"])
    clips = find_highlights(
        state["title"], state["transcript"]["segments"],
        state["num_clips"], MIN_CLIP_SECONDS, max_len,
        check_cancel=lambda: jobs.check_cancel(jid),
    )
    jobs.check_cancel(jid)
    jobs.update(jid, progress=0.5)
    return {"clips": clips}


def fetch_clips_node(state: State) -> State:
    """Download only the chosen time ranges. Falls back to the full video if that fails."""
    jid = state["job_id"]
    clips = [dict(c) for c in state["clips"]]
    work = _work(state)
    full_path = None
    n = len(clips)
    for i, clip in enumerate(clips):
        jobs.check_cancel(jid)
        sec_start = max(0.0, clip["start"] - SECTION_PAD)
        sec_end = clip["end"] + SECTION_PAD

        def on_p(p, i=i):
            jobs.update(jid, progress=0.5 + 0.2 * (i + p) / n,
                        message=f"Downloading clip {i + 1}/{n}… {int(p * 100)}%")

        jobs.update(jid, stage="clips", message=f"Downloading clip {i + 1}/{n}…")
        if full_path is None:
            try:
                clip["src"] = youtube.download_section(
                    state["url"], work, f"sec{i + 1:02d}", sec_start, sec_end,
                    on_progress=on_p, should_cancel=lambda: jobs.is_cancelled(jid))
                clip["src_offset"] = sec_start
                continue
            except jobs.Cancelled:
                raise
            except Exception as e:
                print(f"[clips] section download failed ({e}); falling back to full video", flush=True)
                jobs.update(jid, message="Section download failed, downloading full video…")
                full_path = youtube.download_full(
                    state["url"], work, on_progress=on_p,
                    should_cancel=lambda: jobs.is_cancelled(jid))
        clip["src"] = full_path
        clip["src_offset"] = 0.0
    jobs.update(jid, progress=0.7)
    return {"clips": clips}


def render_node(state: State) -> State:
    jid = state["job_id"]
    total = len(state["clips"]) * len(state["presets"])
    done = 0
    words = state["transcript"]["words"] if state.get("captions") else None
    for ci, clip in enumerate(state["clips"], start=1):
        for key in state["presets"]:
            jobs.check_cancel(jid)
            p = PRESETS[key]
            jobs.update(jid, stage="render",
                        message=f"Rendering clip {ci}/{len(state['clips'])} · {p['label']}")
            duration = min(clip["end"] - clip["start"], p["max_seconds"])
            fname = f"clip{ci}_{key}.mp4"
            render_clip(
                clip["src"], _work(state) / "outputs" / fname,
                clip["start"], duration, p["width"], p["height"], state["framing"], words,
                should_cancel=lambda: jobs.is_cancelled(jid),
                source_offset=clip["src_offset"],
            )
            done += 1
            jobs.update(jid, progress=0.7 + 0.3 * done / total)
            jobs.add_output(jid, {
                "clip": ci, "preset": key, "preset_label": p["label"],
                "title": clip["title"], "hook": clip["hook"], "reason": clip["reason"],
                "score": clip["score"], "start": clip["start"], "duration": round(duration, 1),
                "file": fname, "url": f"/media/{jid}/outputs/{fname}",
            })
    return {}


def _after_transcribe(state: State) -> str:
    return "highlights" if state["transcript"]["segments"] else "fail"


def build_graph():
    g = StateGraph(State)
    g.add_node("audio", audio_node)
    g.add_node("transcribe", transcribe_node)
    g.add_node("highlights", highlights_node)
    g.add_node("clips", fetch_clips_node)
    g.add_node("render", render_node)
    g.add_node("fail", fail_node)
    g.set_entry_point("audio")
    g.add_edge("audio", "transcribe")
    g.add_conditional_edges("transcribe", _after_transcribe,
                            {"highlights": "highlights", "fail": "fail"})
    g.add_edge("highlights", "clips")
    g.add_edge("clips", "render")
    g.add_edge("render", END)
    g.add_edge("fail", END)
    return g.compile()


def run_job(job_id: str, params: dict) -> None:
    try:
        build_graph().invoke({"job_id": job_id, **params})
        jobs.update(job_id, status="done", stage="done", progress=1.0, message="Finished")
    except jobs.Cancelled:
        jobs.update(job_id, status="cancelled", stage="cancelled", message="Cancelled")
    except Exception as e:
        traceback.print_exc()
        jobs.update(job_id, status="error", stage="error", error=str(e), message="Failed")
