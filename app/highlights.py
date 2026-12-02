from __future__ import annotations

"""Ask the LLM for the most engaging moments, then snap them to sentence boundaries."""
import math
import re
import time

from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, field_validator

from .llm import get_llm

WINDOW_CHARS = 8000
MAX_ATTEMPTS = 3

FORMAT_INSTRUCTIONS = (
    "Respond with JSON only, in exactly this shape (times are plain numbers of seconds):\n"
    '{"clips": [{"start": 123, "end": 171, "title": "Catchy title", '
    '"hook": "Opening line of the clip", "reason": "Why it works", "score": 85}]}'
)

PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are an expert short-form video editor (YouTube Shorts, Instagram Reels). "
            "You receive a timestamped transcript of a long video. Find moments that work as "
            "standalone short clips: a strong hook in the first seconds, a complete thought or "
            "story, surprising/valuable/emotional content, and a clean ending. "
            "Avoid intros, sponsor reads, filler and moments that need earlier context.\n"
            "Each transcript line looks like [start-end] text, in seconds.\n"
            "Rules: each clip must be between {min_len} and {max_len} seconds long; clips must "
            "not overlap; start/end must be taken from the transcript timestamps.\n"
            "{format_instructions}",
        ),
        (
            "human",
            "Video title: {title}\n\nReturn up to {k} best clips from this transcript:\n\n{transcript}",
        ),
    ]
)


def _to_seconds(v):
    """Accept 123, '123', '123.5', '2:03' or '1:02:03'."""
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().lower().rstrip("s")
    if ":" in s:
        total = 0.0
        for part in s.split(":"):
            total = total * 60 + float(part)
        return total
    return float(re.sub(r"[^0-9.]", "", s))


class Clip(BaseModel):
    start: float
    end: float
    title: str = "Highlight"
    hook: str = ""
    reason: str = ""
    score: int = 50

    @field_validator("start", "end", mode="before")
    @classmethod
    def _times(cls, v):
        return _to_seconds(v)

    @field_validator("score", mode="before")
    @classmethod
    def _score(cls, v):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return 50


def _windows(segments: list[dict]) -> list[str]:
    windows, cur, size = [], [], 0
    for s in segments:
        line = f"[{int(s['start'])}-{int(s['end'])}] {s['text']}"
        if size + len(line) > WINDOW_CHARS and cur:
            windows.append("\n".join(cur))
            cur, size = [], 0
        cur.append(line)
        size += len(line) + 1
    if cur:
        windows.append("\n".join(cur))
    return windows


def _extract_items(raw) -> list:
    """Models sometimes return a bare list or use another key than 'clips'."""
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        if isinstance(raw.get("clips"), list):
            return raw["clips"]
        for v in raw.values():
            if isinstance(v, list):
                return v
    return []


def _snap(clip: Clip, segments: list[dict], min_len: float, max_len: float) -> dict | None:
    """Align to segment edges and enforce the length window."""
    if clip.end <= clip.start:
        return None
    starts = [s["start"] for s in segments]
    i = min(range(len(segments)), key=lambda j: abs(starts[j] - clip.start))
    start = segments[i]["start"]
    end = start
    j = i
    # extend sentence by sentence until we reach clip.end (or the max length)
    while j < len(segments) and segments[j]["end"] - start <= max_len:
        end = segments[j]["end"]
        if end >= clip.end and end - start >= min_len:
            break
        j += 1
    if end - start < min_len:
        return None
    return {
        "start": round(start, 2),
        "end": round(end, 2),
        "title": clip.title.strip() or "Highlight",
        "hook": clip.hook.strip(),
        "reason": clip.reason.strip(),
        "score": max(1, min(100, clip.score)),
    }


def _ask(chain, payload: dict, errors: list[str]):
    """Call the LLM with retries; back off on rate limits. Returns parsed JSON or None."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return chain.invoke(payload)
        except Exception as e:
            msg = f"{type(e).__name__}: {str(e)[:300]}"
            print(f"[highlights] attempt {attempt} failed: {msg}", flush=True)
            errors.append(msg)
            if attempt < MAX_ATTEMPTS:
                rate_limited = "429" in msg or "rate" in msg.lower()
                time.sleep(12 * attempt if rate_limited else 2)
    return None


def find_highlights(title: str, segments: list[dict], num_clips: int,
                    min_len: float, max_len: float, check_cancel=None) -> list[dict]:
    chain = PROMPT | get_llm() | JsonOutputParser()
    windows = _windows(segments)
    k = max(2, math.ceil(num_clips * 2 / len(windows)))

    errors: list[str] = []
    candidates: list[dict] = []
    raw_count = 0
    for idx, text in enumerate(windows):
        if check_cancel:
            check_cancel()
        raw = _ask(
            chain,
            {
                "title": title, "transcript": text, "k": k,
                "min_len": int(min_len), "max_len": int(max_len),
                "format_instructions": FORMAT_INSTRUCTIONS,
            },
            errors,
        )
        if raw is None:
            continue
        for item in _extract_items(raw):
            raw_count += 1
            try:
                snapped = _snap(Clip(**item), segments, min_len, max_len)
            except Exception as e:
                errors.append(f"bad clip {item!r}: {e}")
                continue
            if snapped:
                candidates.append(snapped)
        if idx < len(windows) - 1:
            time.sleep(1)  # be gentle with per-minute token limits

    # best score first, drop overlaps
    chosen: list[dict] = []
    for c in sorted(candidates, key=lambda c: c["score"], reverse=True):
        if all(c["end"] <= o["start"] or c["start"] >= o["end"] for o in chosen):
            chosen.append(c)
        if len(chosen) == num_clips:
            break
    if not chosen:
        detail = errors[-1] if errors else "the model returned no clips that fit the length rules"
        raise RuntimeError(
            f"No usable highlights ({len(windows)} transcript parts, {raw_count} clips returned). "
            f"Last problem: {detail}"
        )
    return sorted(chosen, key=lambda c: c["start"])
