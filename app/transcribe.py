"""Speech-to-text with word-level timestamps (Groq Whisper or local faster-whisper)."""
import subprocess
import time
from pathlib import Path

from . import config

CHUNK_SECONDS = 600  # keeps each upload far below Groq's 25MB limit


def _get(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def probe_duration(path: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", path],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return float(out)


def _extract_audio(src: str, dst: Path, start: float, length: float) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-ss", str(start), "-t", str(length),
         "-i", src, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k", str(dst)],
        check=True,
    )


def _groq_chunk(path: Path) -> dict:
    from groq import Groq

    if not config.GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is not set (see .env).")
    client = Groq(api_key=config.GROQ_API_KEY)
    last_err = None
    for attempt in range(3):
        try:
            with open(path, "rb") as f:
                return client.audio.transcriptions.create(
                    file=(path.name, f.read()),
                    model=config.GROQ_WHISPER_MODEL,
                    response_format="verbose_json",
                    timestamp_granularities=["word", "segment"],
                )
        except Exception as e:  # rate limits / transient errors
            last_err = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Groq transcription failed: {last_err}")


def _transcribe_groq(video_path: str, work_dir: Path, on_progress=None) -> dict:
    total = probe_duration(video_path)
    segments, words = [], []
    n_chunks = max(1, int(-(-total // CHUNK_SECONDS)))
    for i in range(n_chunks):
        offset = i * CHUNK_SECONDS
        audio = work_dir / f"audio_{i}.mp3"
        _extract_audio(video_path, audio, offset, CHUNK_SECONDS)
        resp = _groq_chunk(audio)
        for s in _get(resp, "segments", []) or []:
            segments.append({"start": _get(s, "start") + offset,
                             "end": _get(s, "end") + offset,
                             "text": (_get(s, "text") or "").strip()})
        for w in _get(resp, "words", []) or []:
            words.append({"word": (_get(w, "word") or "").strip(),
                          "start": _get(w, "start") + offset,
                          "end": _get(w, "end") + offset})
        audio.unlink(missing_ok=True)
        if on_progress:
            on_progress((i + 1) / n_chunks)
    return {"segments": segments, "words": words}


def _transcribe_local(video_path: str, work_dir: Path, on_progress=None) -> dict:
    try:
        from faster_whisper import WhisperModel
    except ImportError as e:
        raise RuntimeError("Install faster-whisper to use STT_PROVIDER=local.") from e
    model = WhisperModel(config.LOCAL_WHISPER_MODEL, compute_type="int8")
    seg_iter, info = model.transcribe(video_path, word_timestamps=True, vad_filter=True)
    segments, words = [], []
    for s in seg_iter:
        segments.append({"start": s.start, "end": s.end, "text": s.text.strip()})
        for w in s.words or []:
            words.append({"word": w.word.strip(), "start": w.start, "end": w.end})
        if on_progress and info.duration:
            on_progress(min(1.0, s.end / info.duration))
    return {"segments": segments, "words": words}


def transcribe(video_path: str, work_dir: Path, on_progress=None) -> dict:
    if config.STT_PROVIDER == "local":
        return _transcribe_local(video_path, work_dir, on_progress)
    return _transcribe_groq(video_path, work_dir, on_progress)
