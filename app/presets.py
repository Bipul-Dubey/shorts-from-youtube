"""Output formats ("dimensions") the app can render."""

PRESETS = {
    "reels": {"label": "Instagram Reels (9:16)", "width": 1080, "height": 1920, "max_seconds": 90},
    "shorts": {"label": "YouTube Shorts (9:16)", "width": 1080, "height": 1920, "max_seconds": 60},
    "tiktok": {"label": "TikTok (9:16)", "width": 1080, "height": 1920, "max_seconds": 60},
    "portrait": {"label": "Feed portrait (4:5)", "width": 1080, "height": 1350, "max_seconds": 60},
    "square": {"label": "Square (1:1)", "width": 1080, "height": 1080, "max_seconds": 60},
    "landscape": {"label": "Landscape (16:9)", "width": 1920, "height": 1080, "max_seconds": 120},
}

DEFAULT_PRESETS = ["reels", "shorts"]
MIN_CLIP_SECONDS = 15
