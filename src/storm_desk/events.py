"""Run-scoped event bus. emit() is thread-safe; subscribers (SSE) get past events first, then live ones."""
from __future__ import annotations

import asyncio
import threading
import time
import uuid
from typing import Any


class Run:
    def __init__(self, mode: str, run_id: str | None = None) -> None:
        self.run_id = run_id or time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.mode = mode
        self.start = time.monotonic()
        self.events: list[dict[str, Any]] = []
        self.done = False
        self.error: str | None = None
        self.change_ids: dict[str, int] = {}       # variant_id -> change id (this run's own changes)
        self.pending: dict[str, dict] = {}         # variant_id -> plan summary for /api/plans
        self._lock = threading.Lock()
        self._subs: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []

    def emit(self, event: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            ev = dict(event)
            ev["seq"] = len(self.events)
            ev["t"] = round(time.monotonic() - self.start, 3)
            self.events.append(ev)
            if ev.get("type") in ("run.done", "run.error"):
                self.done = True
            for loop, q in self._subs:
                try:
                    loop.call_soon_threadsafe(q.put_nowait, ev)
                except RuntimeError:  # loop closed
                    pass
        return ev

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> asyncio.Queue:
        """Queue pre-filled with past events; live events follow (no gaps, no duplicates)."""
        q: asyncio.Queue = asyncio.Queue()
        with self._lock:
            for ev in self.events:
                q.put_nowait(ev)
            self._subs.append((loop, q))
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        with self._lock:
            self._subs = [s for s in self._subs if s[1] is not q]

    def find(self, type_: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e.get("type") == type_]


_runs: dict[str, Run] = {}
_latest: Run | None = None
_reg_lock = threading.Lock()


def new_run(mode: str) -> Run:
    global _latest
    r = Run(mode)
    with _reg_lock:
        _runs[r.run_id] = r
        _latest = r
    return r


def get_run(run_id: str | None = None) -> Run | None:
    with _reg_lock:
        return _runs.get(run_id) if run_id else _latest


def latest_run() -> Run | None:
    return _latest
