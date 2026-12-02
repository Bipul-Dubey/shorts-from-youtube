from __future__ import annotations

"""Cut a clip, reframe it to a target size and burn in word-by-word captions.

Captions use ffmpeg's `subtitles` filter (libass) when the installed ffmpeg has it.
Many builds (e.g. Homebrew's default ffmpeg) don't, so there is a fallback that draws
caption images with Pillow and overlays them; that works with any ffmpeg build.
"""
import functools
import subprocess
import tempfile
import time
from pathlib import Path

from .jobs import Cancelled

PUNCT_END = (".", "?", "!", ",", ";", ":")
HIGHLIGHT = (255, 230, 0, 255)  # current word
TEXT = (255, 255, 255, 255)

FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",       # macOS
    "/System/Library/Fonts/Supplemental/Arial Black.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",     # Linux
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",                             # Windows
]


# --------------------------------------------------------------------- helpers
def _ts(seconds: float) -> str:
    seconds = max(0.0, seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _clean(word: str) -> str:
    return word.replace("{", "(").replace("}", ")").replace("\\", "").replace("\n", " ")


def _clip_words(words: list[dict], clip_start: float, clip_end: float) -> list[dict]:
    return [
        {"word": _clean(w["word"]), "start": w["start"] - clip_start, "end": w["end"] - clip_start}
        for w in words
        if w["start"] >= clip_start - 0.05 and w["end"] <= clip_end + 0.05 and w["word"].strip()
    ]


def _group_words(words: list[dict], max_words: int = 3) -> list[list[dict]]:
    groups, cur = [], []
    for w in words:
        if cur and (len(cur) >= max_words or w["start"] - cur[-1]["end"] > 0.6):
            groups.append(cur)
            cur = []
        cur.append(w)
        if w["word"].endswith(PUNCT_END):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups


def _font_size(width: int, height: int) -> int:
    return int(min(width, height) * 0.075)


def _margin_bottom(width: int, height: int) -> int:
    return int(height * (0.18 if height > width else 0.08))


@functools.lru_cache(maxsize=1)
def has_libass() -> bool:
    """True if this ffmpeg can burn ASS subtitles."""
    with tempfile.TemporaryDirectory() as d:
        ass = Path(d) / "t.ass"
        ass.write_text(
            "[Script Info]\nScriptType: v4.00+\n\n[V4+ Styles]\nFormat: Name,Fontsize\n"
            "Style: Default,20\n\n[Events]\nFormat: Layer,Start,End,Style,Text\n"
            "Dialogue: 0,0:00:00.00,0:00:01.00,Default,x\n"
        )
        r = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
             "-i", "color=s=32x32:d=0.2", "-vf", "subtitles=t.ass", "-f", "null", "-"],
            cwd=d, capture_output=True, text=True,
        )
    ok = r.returncode == 0
    print(f"[render] ffmpeg libass subtitles: {'yes' if ok else 'no, using Pillow captions'}",
          flush=True)
    return ok


# ------------------------------------------------------------ ASS (libass) path
def build_ass(words: list[dict], clip_start: float, clip_end: float,
              width: int, height: int, path: Path) -> bool:
    """Write an ASS subtitle file with a karaoke (word highlight) effect. False if no words."""
    in_clip = _clip_words(words, clip_start, clip_end)
    if not in_clip:
        return False
    size = _font_size(width, height)
    header = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {width}\nPlayResY: {height}\nWrapStyle: 2\n\n"
        "[V4+ Styles]\n"
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,"
        "Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,"
        "Alignment,MarginL,MarginR,MarginV,Encoding\n"
        f"Style: Default,Arial,{size},&H0000FFFF,&H00FFFFFF,&H00000000,&H64000000,"
        f"-1,0,0,0,100,100,0,0,1,{max(3, size // 18)},0,2,60,60,{_margin_bottom(width, height)},1\n\n"
        "[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n"
    )
    lines = [header]
    for group in _group_words(in_clip):
        parts = []
        for i, w in enumerate(group):
            nxt = group[i + 1]["start"] if i + 1 < len(group) else w["end"]
            cs = max(1, int(round((nxt - w["start"]) * 100)))
            parts.append(f"{{\\k{cs}}}{w['word'].upper()}")
        start, end = group[0]["start"], group[-1]["end"] + 0.15
        lines.append(f"Dialogue: 0,{_ts(start)},{_ts(end)},Default,,0,0,0,,{' '.join(parts)}\n")
    path.write_text("".join(lines), encoding="utf-8")
    return True


# ------------------------------------------------------- Pillow overlay fallback
def _load_font(size: int):
    from PIL import ImageFont

    for p in FONT_CANDIDATES:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size=size)


def build_caption_track(words: list[dict], clip_start: float, clip_end: float,
                        width: int, height: int, folder: Path) -> tuple[Path, int] | None:
    """Render caption PNGs + an ffconcat list. Returns (list file, strip y position)."""
    from PIL import Image, ImageDraw

    in_clip = _clip_words(words, clip_start, clip_end)
    if not in_clip:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    base_size = _font_size(width, height)
    strip_h = int(base_size * 1.8)
    y_pos = height - _margin_bottom(width, height) - strip_h
    max_w = width - 120
    fonts: dict[int, object] = {}

    def font(sz):
        if sz not in fonts:
            fonts[sz] = _load_font(sz)
        return fonts[sz]

    blank = folder / "blank.png"
    Image.new("RGBA", (width, strip_h), (0, 0, 0, 0)).save(blank)

    def frame(group, active, idx):
        texts = [w["word"].upper() for w in group]
        size = base_size
        while size > 20:
            f = font(size)
            space = f.getlength(" ")
            total = sum(f.getlength(t) for t in texts) + space * (len(texts) - 1)
            if total <= max_w:
                break
            size = int(size * 0.9)
        f = font(size)
        stroke = max(3, size // 14)
        img = Image.new("RGBA", (width, strip_h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        x = (width - total) / 2
        y = (strip_h - size) / 2
        for i, t in enumerate(texts):
            d.text((x, y), t, font=f, fill=HIGHLIGHT if i == active else TEXT,
                   stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
            x += f.getlength(t) + space
        p = folder / f"c{idx:05d}.png"
        img.save(p)
        return p

    entries: list[tuple[Path, float]] = []
    t = 0.0
    idx = 0
    for group in _group_words(in_clip):
        g_start = max(t, group[0]["start"])
        if g_start - t > 0.01:
            entries.append((blank, g_start - t))
        t = g_start
        g_end = group[-1]["end"] + 0.15
        for i, w in enumerate(group):
            nxt = group[i + 1]["start"] if i + 1 < len(group) else g_end
            dur = max(0.04, nxt - t)
            entries.append((frame(group, i, idx), dur))
            idx += 1
            t += dur
    entries.append((blank, 1.0))

    lst = folder / "list.ffconcat"
    lines = ["ffconcat version 1.0"]
    for p, dur in entries:
        lines += [f"file '{p.name}'", f"duration {dur:.3f}"]
    lines.append(f"file '{entries[-1][0].name}'")  # concat demuxer needs the last file twice
    lst.write_text("\n".join(lines) + "\n")
    return lst, y_pos


# ---------------------------------------------------------------------- render
def _base_filter(width: int, height: int, framing: str) -> str:
    if framing == "blur":
        return (
            f"[0:v]split[a][b];"
            f"[a]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},boxblur=25:5[bg];"
            f"[b]scale={width}:{height}:force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30[v]"
        )
    return (
        f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,fps=30[v]"
    )


def render_clip(source: str, out_file: Path, start: float, duration: float,
                width: int, height: int, framing: str, words: list[dict] | None,
                should_cancel=None, source_offset: float = 0.0) -> None:
    out_file.parent.mkdir(parents=True, exist_ok=True)
    ass_path = out_file.with_suffix(".ass")
    cap_dir = out_file.parent / f".{out_file.stem}_caps"
    inputs = ["-ss", f"{max(0.0, start - source_offset):.2f}", "-t", f"{duration:.2f}",
              "-i", str(Path(source).resolve())]
    graph = _base_filter(width, height, framing)

    if words and has_libass() and build_ass(words, start, start + duration, width, height, ass_path):
        graph += f";[v]subtitles={ass_path.name}[out]"
    elif words and (track := build_caption_track(words, start, start + duration,
                                                 width, height, cap_dir)):
        lst, y = track
        inputs += ["-f", "concat", "-safe", "0", "-i", str(lst.resolve())]
        graph += f";[1:v]format=rgba[cap];[v][cap]overlay=0:{y}:format=auto:eof_action=pass[out]"
    else:
        graph += ";[v]null[out]"

    cmd = [
        "ffmpeg", "-y", "-loglevel", "error", *inputs,
        "-filter_complex", graph, "-map", "[out]", "-map", "0:a?",
        "-t", f"{duration:.2f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_file.name,
    ]

    def cleanup():
        ass_path.unlink(missing_ok=True)
        if cap_dir.exists():
            for p in cap_dir.iterdir():
                p.unlink(missing_ok=True)
            cap_dir.rmdir()

    # run inside the output dir so the subtitles filter gets a plain relative filename
    proc = subprocess.Popen(cmd, cwd=out_file.parent, stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE, text=True)
    try:
        while proc.poll() is None:
            if should_cancel and should_cancel():
                proc.kill()
                proc.wait()
                out_file.unlink(missing_ok=True)
                raise Cancelled()
            time.sleep(0.3)
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg failed: {(proc.stderr.read() or '').strip()[-600:]}")
    finally:
        cleanup()
