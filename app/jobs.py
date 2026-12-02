from __future__ import annotations
"""Tiny in-memory job store. Fine for a single-user local app."""
import threading
import time
import uuid

from .config import JOBS_DIR

_JOBS: dict[str, dict] = {}
_CANCEL: dict[str, threading.Event] = {}
_LOCK = threading.Lock()


class Cancelled(Exception):
    """Raised inside the pipeline when the user cancels a job."""


def request_cancel(job_id: str) -> bool:
    with _LOCK:
        job = _JOBS.get(job_id)
        ev = _CANCEL.get(job_id)
        if job is None or ev is None or job["status"] not in ("queued", "running"):
            return False
        ev.set()
        job["message"] = "Cancelling…"
        return True


def is_cancelled(job_id: str) -> bool:
    ev = _CANCEL.get(job_id)
    return bool(ev and ev.is_set())


def check_cancel(job_id: str) -> None:
    if is_cancelled(job_id):
        raise Cancelled()


def create(params: dict) -> dict:
    job_id = uuid.uuid4().hex[:10]
    job = {
        "id": job_id,
        "status": "queued",  # queued | running | done | error | cancelled
        "stage": "queued",
        "progress": 0.0,
        "message": "Queued",
        "title": None,
        "params": params,
        "outputs": [],
        "error": None,
        "created": time.time(),
    }
    with _LOCK:
        _JOBS[job_id] = job
        _CANCEL[job_id] = threading.Event()
    (JOBS_DIR / job_id).mkdir(parents=True, exist_ok=True)
    return job


def update(job_id: str, **fields) -> None:
    with _LOCK:
        _JOBS[job_id].update(fields)


def add_output(job_id: str, output: dict) -> None:
    with _LOCK:
        _JOBS[job_id]["outputs"].append(output)


def get(job_id: str) -> dict | None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return None
        return {**job, "outputs": list(job["outputs"])}
