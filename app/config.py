"""Central configuration, read from environment variables (.env supported)."""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # python-dotenv is optional
    pass

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))
JOBS_DIR = DATA_DIR / "jobs"
JOBS_DIR.mkdir(parents=True, exist_ok=True)

# --- LLM (clip selection) -------------------------------------------------
# "groq"   -> fast hosted Llama via Groq API (needs GROQ_API_KEY)
# "ollama" -> fully local model served by Ollama
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq").lower()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
# e.g. openai/gpt-oss-120b (best quality), openai/gpt-oss-20b (faster), llama-3.3-70b-versatile
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
# Only used by gpt-oss models: low | medium | high (low = fastest, fewer tokens)
GROQ_REASONING_EFFORT = os.getenv("GROQ_REASONING_EFFORT", "low")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:8b")

# --- Speech to text -------------------------------------------------------
# "groq"  -> Groq-hosted Whisper (fast, needs GROQ_API_KEY)
# "local" -> faster-whisper on your machine
STT_PROVIDER = os.getenv("STT_PROVIDER", "groq").lower()
GROQ_WHISPER_MODEL = os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo")
LOCAL_WHISPER_MODEL = os.getenv("LOCAL_WHISPER_MODEL", "small")

# --- Misc -----------------------------------------------------------------
MAX_SOURCE_HEIGHT = int(os.getenv("MAX_SOURCE_HEIGHT", "1080"))
# Optional: path to a cookies.txt if YouTube asks to confirm you're not a bot
YTDLP_COOKIES = os.getenv("YTDLP_COOKIES", "")
