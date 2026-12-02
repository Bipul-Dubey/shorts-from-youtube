# Shorts Studio

Search YouTube (or paste a link) → AI picks the best moments → get vertical Reels/Shorts with captions.

**Pipeline (LangGraph):** audio-only download (~1MB/min) → Whisper transcript (word timestamps) → LLM highlight picking (Groq or Ollama) → download *only the chosen clip ranges* of the video → ffmpeg reframe/captions. The full video is never downloaded (it only falls back to that if range download fails). A running job can be cancelled from the UI.

## Setup
Pinned to **Python 3.12** (see `.python-version`) and needs **ffmpeg**.

```bash
brew install python@3.12 ffmpeg

deactivate 2>/dev/null          # leave any active venv
rm -rf .venv                    # remove an old venv built with another Python
python3.12 -m venv .venv
source .venv/bin/activate
python --version                # must print Python 3.12.x
pip install -r requirements.txt
cp -n .env.example .env         # then paste your GROQ_API_KEY into .env
```

## Run
```bash
./run.sh
```
or in two terminals:
```bash
uvicorn app.main:app --reload          # API  → http://localhost:8000/docs
streamlit run ui/streamlit_app.py      # UI   → http://localhost:8501
```

## Notes
- Formats: Reels, Shorts, TikTok (1080x1920), 4:5, 1:1, 16:9. Pick several at once.
- Framing: *blur* keeps the full frame over a blurred background; *crop* fills the screen.
- Fully local: set `LLM_PROVIDER=ollama` (with `ollama pull llama3.1:8b`) and `STT_PROVIDER=local` (uncomment faster-whisper in requirements.txt).
- If YouTube blocks downloads ("confirm you're not a bot"), export a cookies.txt and set `YTDLP_COOKIES`.
- Output files live in `data/jobs/<job-id>/outputs/`.
- Only use videos you own or have permission to repurpose.
