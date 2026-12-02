from __future__ import annotations

"""YouTube search and (partial) download via yt-dlp. No API key needed."""
from pathlib import Path

import yt_dlp
from yt_dlp.utils import DownloadCancelled, download_range_func

from . import config
from .jobs import Cancelled


def _base_opts() -> dict:
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True}
    if config.YTDLP_COOKIES:
        opts["cookiefile"] = config.YTDLP_COOKIES
    return opts


def search(query: str, limit: int = 9) -> list[dict]:
    opts = {**_base_opts(), "extract_flat": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
    results = []
    for e in info.get("entries", []) or []:
        vid = e.get("id")
        if not vid:
            continue
        results.append(
            {
                "id": vid,
                "title": e.get("title") or "Untitled",
                "channel": e.get("channel") or e.get("uploader") or "",
                "duration": e.get("duration"),
                "url": f"https://www.youtube.com/watch?v={vid}",
                "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
            }
        )
    return results


def _hook(on_progress, should_cancel):
    def hook(d):
        if should_cancel and should_cancel():
            raise DownloadCancelled("cancelled by user")
        if on_progress and d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                on_progress(min(1.0, d.get("downloaded_bytes", 0) / total))

    return hook


def _run(url: str, opts: dict, out_dir: Path, prefix: str) -> dict:
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=True)
    except DownloadCancelled:
        for p in out_dir.glob(f"{prefix}*"):  # remove partial files
            p.unlink(missing_ok=True)
        raise Cancelled()


def _find(out_dir: Path, prefix: str) -> str:
    files = [p for p in out_dir.glob(f"{prefix}*") if not p.name.endswith((".part", ".ytdl"))]
    if not files:
        raise RuntimeError(f"Download finished but no '{prefix}' file was found.")
    return str(max(files, key=lambda p: p.stat().st_mtime))


def _video_format() -> str:
    h = config.MAX_SOURCE_HEIGHT
    return f"bv*[height<={h}]+ba/b[height<={h}]/b"


def download_audio(url: str, out_dir: Path, on_progress=None, should_cancel=None) -> dict:
    """Audio only (~1MB/min). Used for transcription, so the video isn't downloaded yet."""
    out_dir.mkdir(parents=True, exist_ok=True)
    opts = {
        **_base_opts(),
        "format": "bestaudio/best",
        "outtmpl": str(out_dir / "audio.%(ext)s"),
        "progress_hooks": [_hook(on_progress, should_cancel)],
    }
    info = _run(url, opts, out_dir, "audio")
    return {
        "path": _find(out_dir, "audio"),
        "title": info.get("title") or "video",
        "duration": float(info.get("duration") or 0),
    }


def download_section(url: str, out_dir: Path, name: str, start: float, end: float,
                     on_progress=None, should_cancel=None) -> str:
    """Download only [start, end] seconds of the video."""
    out_dir.mkdir(parents=True, exist_ok=True)
    opts = {
        **_base_opts(),
        "format": _video_format(),
        "merge_output_format": "mp4",
        "outtmpl": str(out_dir / f"{name}.%(ext)s"),
        "download_ranges": download_range_func(None, [(start, end)]),
        "force_keyframes_at_cuts": True,  # frame-accurate cut points
        "progress_hooks": [_hook(on_progress, should_cancel)],
    }
    _run(url, opts, out_dir, name)
    return _find(out_dir, name)


def download_full(url: str, out_dir: Path, on_progress=None, should_cancel=None) -> str:
    """Fallback: whole video, used only if downloading sections fails."""
    out_dir.mkdir(parents=True, exist_ok=True)
    opts = {
        **_base_opts(),
        "format": _video_format(),
        "merge_output_format": "mp4",
        "outtmpl": str(out_dir / "source.%(ext)s"),
        "progress_hooks": [_hook(on_progress, should_cancel)],
    }
    _run(url, opts, out_dir, "source")
    return _find(out_dir, "source")
