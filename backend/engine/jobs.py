# Background jobs for long-running profile changes, with progress and cancellation over RPC.
from __future__ import annotations

import itertools
import logging
import threading
import time
from dataclasses import dataclass, field

from .net import Cancelled
from .profile import Progress

KEEP_FINISHED = 20
log = logging.getLogger("alternator")


@dataclass
class Job:
    id: int
    kind: str
    slug: str
    profile: str
    label: str
    progress: Progress = field(default_factory=Progress)
    cancel: threading.Event = field(default_factory=threading.Event)
    state: str = "running"
    error: str = ""
    result: object = None
    started: float = field(default_factory=time.time)
    finished: float = 0

    def to_json(self) -> dict:
        return dict(id=self.id, kind=self.kind, slug=self.slug, profile=self.profile, label=self.label,
                    state=self.state, error=self.error, result=self.result, started=self.started,
                    finished=self.finished, progress=self.progress.snapshot())


class Jobs:
    """At most one job per profile. Work runs on its own thread, so RPC calls return at once."""

    def __init__(self):
        self.lock = threading.Lock()
        self.jobs: dict[int, Job] = {}
        self.ids = itertools.count(1)

    def busy(self, slug: str, profile: str) -> Job | None:
        with self.lock:
            return next((job for job in self.jobs.values() if job.state == "running" and job.slug == slug
                         and job.profile.lower() == profile.lower()), None)

    def start(self, kind: str, slug: str, profile: str, label: str, work, on_done=None) -> dict:
        """`work(progress, cancel)` runs on a thread. Its return value becomes the job result."""
        with self.lock:
            if any(job.state == "running" and job.slug == slug and job.profile.lower() == profile.lower()
                   for job in self.jobs.values()):
                raise ValueError(f"{profile} is busy. Wait for the current task to finish.")
            job = Job(next(self.ids), kind, slug, profile, label)
            self.jobs[job.id] = job
            self.prune()

        def run():
            try:
                job.result = work(job.progress, job.cancel)
                job.state = "done"
            except Cancelled:
                job.state = "cancelled"
            except Exception as error:  # noqa: BLE001 - reported to the UI
                log.exception("Job %s failed", job.label)
                job.state, job.error = "failed", str(error) or type(error).__name__
            finally:
                job.finished = time.time()
                if on_done:
                    try:
                        on_done(job)
                    except Exception:  # noqa: BLE001
                        log.exception("Job callback failed")

        threading.Thread(target=run, name=f"alternator-job-{job.id}", daemon=True).start()
        return job.to_json()

    def prune(self):
        finished = sorted((job for job in self.jobs.values() if job.state != "running"), key=lambda job: job.id)
        for job in finished[:-KEEP_FINISHED]:
            del self.jobs[job.id]

    def get(self, ident: int) -> dict:
        with self.lock:
            job = self.jobs.get(int(ident))
        if job is None:
            raise ValueError("Unknown task.")
        return job.to_json()

    def list(self) -> list[dict]:
        with self.lock:
            return [job.to_json() for job in sorted(self.jobs.values(), key=lambda job: job.id)]

    def cancel(self, ident: int) -> None:
        with self.lock:
            job = self.jobs.get(int(ident))
        if job is not None:
            job.cancel.set()

    def wait(self, ident: int, timeout: float = 10) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            job = self.get(ident)
            if job["state"] != "running":
                return job
            time.sleep(0.01)
        return self.get(ident)
