"""FastAPI backend. Run: uvicorn app.main:app --reload"""
from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, jobs, youtube
from .graph import run_job
from .presets import DEFAULT_PRESETS, PRESETS

app = FastAPI(title="Shorts Studio API")
app.mount("/media", StaticFiles(directory=config.JOBS_DIR), name="media")


class JobRequest(BaseModel):
    url: str
    presets: list[str] = Field(default_factory=lambda: list(DEFAULT_PRESETS))
    num_clips: int = Field(3, ge=1, le=10)
    framing: str = Field("blur", pattern="^(crop|blur)$")
    captions: bool = True


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "llm_provider": config.LLM_PROVIDER,
        "llm_model": config.GROQ_MODEL if config.LLM_PROVIDER == "groq" else config.OLLAMA_MODEL,
        "stt_provider": config.STT_PROVIDER,
        "groq_key_set": bool(config.GROQ_API_KEY),
    }


@app.get("/api/presets")
def presets():
    return PRESETS


@app.get("/api/search")
def search(q: str = Query(..., min_length=2), limit: int = Query(9, ge=1, le=20)):
    try:
        return youtube.search(q, limit)
    except Exception as e:
        raise HTTPException(502, f"YouTube search failed: {e}")


@app.post("/api/jobs")
def create_job(req: JobRequest, background: BackgroundTasks):
    unknown = [p for p in req.presets if p not in PRESETS]
    if unknown or not req.presets:
        raise HTTPException(400, f"Pick at least one valid preset. Unknown: {unknown}")
    params = req.model_dump()
    job = jobs.create(params)
    background.add_task(run_job, job["id"], params)
    return {"id": job["id"]}


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    if jobs.get(job_id) is None:
        raise HTTPException(404, "Job not found")
    return {"cancelling": jobs.request_cancel(job_id)}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job
