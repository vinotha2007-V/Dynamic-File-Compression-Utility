"""Background compression job manager.

Each job runs in a daemon thread; clients poll ``GET /api/jobs/<id>`` for
status and progress. Progress callbacks come from the real compression
pipeline (``compress_file(progress_cb=...)``) - never fabricated.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable, Optional


@dataclass
class Job:
    id: str
    kind: str                       # compress | decompress | verify | benchmark
    status: str = "queued"          # queued | running | done | error
    progress: float = 0.0           # 0..100
    progress_label: str = ""
    result: Optional[dict] = None
    error: Optional[str] = None
    created: float = field(default_factory=time.time)
    meta: dict = field(default_factory=dict)


class JobManager:
    def __init__(self, max_jobs: int = 200, error_filter=None) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._max_jobs = max_jobs
        self._error_filter = error_filter or (lambda t: t)

    def create(self, kind: str, meta: Optional[dict] = None) -> Job:
        job = Job(id=uuid.uuid4().hex[:12], kind=kind,
                  meta=meta or {})
        with self._lock:
            if len(self._jobs) >= self._max_jobs:
                self._evict_finished()
            self._jobs[job.id] = job
        return job

    def _evict_finished(self) -> None:
        done = [j for j in self._jobs.values()
                if j.status in ("done", "error")]
        done.sort(key=lambda j: j.created)
        for j in done[: len(done) // 2]:
            self._jobs.pop(j.id, None)

    def get(self, job_id: str) -> Optional[Job]:
        return self._jobs.get(job_id)

    def set(self, job_id: str, **kw) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job:
                for k, v in kw.items():
                    setattr(job, k, v)

    def progress_cb(self, job_id: str, total: int):
        """Return a (done,total)->None callback writing real progress."""
        def cb(done: int, total_: int) -> None:
            pct = min(100.0, done * 100.0 / total_) if total_ else 100.0
            self.set(job_id, progress=round(pct, 1),
                     progress_label=f"{done}/{total_} bytes")
        return cb

    def run(self, job_id: str, fn: Callable[[], dict]) -> None:
        """Execute ``fn`` in a daemon thread, storing result/error."""
        def _worker() -> None:
            self.set(job_id, status="running", progress=1.0)
            try:
                result = fn()
                self.set(job_id, status="done", progress=100.0,
                         result=result)
            except Exception as exc:  # noqa: BLE001 - report to client
                msg = f"{type(exc).__name__}: {exc}"
                self.set(job_id, status="error",
                         error=self._error_filter(msg))
        t = threading.Thread(target=_worker, daemon=True,
                             name=f"dfc-job-{job_id}")
        t.start()

    def to_dict(self, job: Job) -> dict:
        return {
            "id": job.id, "kind": job.kind, "status": job.status,
            "progress": job.progress, "progress_label": job.progress_label,
            "result": job.result, "error": job.error,
            "created": job.created, "meta": job.meta,
        }
