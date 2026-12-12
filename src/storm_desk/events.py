"""Run-scoped event bus. emit() is thread-safe; subscribers (SSE) get past events first, then live ones."""
from __future__ import annotations

import asyncio
import threading
import time
import uuid
from typing import Any


CAPTIONS = {
    "storm": "A storm is forecast to cross the network overnight.",
    "watch": "Watch agent: which overhead lines are in the storm's path, and when.",
    "risk": "Risk agent: follows each line through the graph to the customers behind it, and prices the exposure.",
    "risk_top": "Top risk, with the graph path that justifies it.",
    "mission": "Mission agent: drone sorties to the riskiest lines, within each aircraft's energy budget.",
    "findings": "Drones report damage, vegetation contact or all clear.",
    "restore": "Restore agent: back-feeds through normally-open points, checking headroom.",
    "dispatch": "Dispatch agent: crews, parts and generators for vulnerable customers.",
    "plans": "Two plans, each on its own TuringDB branch. Your call.",
    "approved": "Approved: merged into the graph with a full audit trail.",
}
PHASE_ORDER = ["storm", "watch", "risk", "risk_top", "mission", "findings", "restore", "dispatch", "plans"]


def phase_event(phase: str, **extra: Any) -> dict[str, Any]:
    return {"type": "story.phase", "phase": phase, "caption": CAPTIONS[phase], **extra}


def _raw_phase(ev: dict[str, Any]) -> str | None:
    t, a = ev.get("type", ""), ev.get("agent")
    if t in ("run.started", "storm.track"):
        return "storm"
    if t == "drone.finding":
        return "findings"
    if t in ("plan.written", "plan.variant", "run.done", "story.phase", "approval.done"):
        return None
    for name in ("watch", "risk", "mission", "restore", "dispatch"):
        if a == name or t.startswith(name + "."):
            return name
    return None


class PhaseTracker:
    """Derives story.phase markers from the event stream (same logic for live runs and replay)."""

    def __init__(self, n_variants: int = 2) -> None:
        self.cur = -1
        self.n_variants = n_variants
        self.variants_in = 0
        self.top_done = False

    def process(self, ev: dict[str, Any]) -> tuple[list[dict], list[dict]]:
        before: list[dict] = []
        after: list[dict] = []
        raw = _raw_phase(ev)
        if raw and raw != "storm" and PHASE_ORDER.index(raw) > self.cur:
            before.append(phase_event(raw))
            self.cur = PHASE_ORDER.index(raw)
        t = ev.get("type")
        if t == "run.started" and self.cur < 0:
            after.append(phase_event("storm"))
            self.cur = 0
        elif t == "risk.item" and not self.top_done and (ev.get("item") or {}).get("rank") == 1:
            self.top_done = True
            after.append(phase_event("risk_top", item_id=ev["item"].get("id")))
            self.cur = max(self.cur, PHASE_ORDER.index("risk_top"))
        elif t == "plan.variant":
            self.variants_in += 1
            if self.variants_in == self.n_variants:
                after.append(phase_event("plans"))
                self.cur = PHASE_ORDER.index("plans")
        return before, after


class Run:
    def __init__(self, mode: str, run_id: str | None = None, auto_phase: bool = False) -> None:
        self.run_id = run_id or time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.mode = mode
        self.start = time.monotonic()
        self.events: list[dict[str, Any]] = []
        self.done = False
        self.error: str | None = None
        self.change_ids: dict[str, int] = {}       # variant_id -> change id (this run's own changes)
        self.pending: dict[str, dict] = {}         # variant_id -> plan summary for /api/plans
        from . import db
        self.db_base = db.stats()                   # query counter at run start (db.stats events are diffs)
        self.offset = 0.0                           # story-clock shift (replay pauses)
        self.frozen: float | None = None            # story time while paused
        self.ctl: Any = None                        # replay controller (None for live runs)
        self._tracker = None
        if auto_phase:
            from . import config
            self._tracker = PhaseTracker(len(config.VARIANTS))
        self._lock = threading.Lock()
        self._subs: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []

    def now(self) -> float:
        """Story time in seconds: wall time since start minus time spent paused (frozen while paused)."""
        if self.frozen is not None:
            return self.frozen
        return time.monotonic() - self.start - self.offset

    def set_story_time(self, t: float) -> None:
        self.offset = time.monotonic() - self.start - t
        if self.frozen is not None:
            self.frozen = t

    def _append(self, event: dict[str, Any], t: float | None = None) -> dict[str, Any]:
        ev = dict(event)
        ev["seq"] = len(self.events)
        ev["t"] = round(self.now() if t is None else t, 3)
        self.events.append(ev)
        if ev.get("type") in ("run.done", "run.error"):
            self.done = True
        for loop, q in self._subs:
            try:
                loop.call_soon_threadsafe(q.put_nowait, ev)
            except RuntimeError:  # loop closed
                pass
        return ev

    def emit(self, event: dict[str, Any], t: float | None = None) -> dict[str, Any]:
        with self._lock:
            before, after = self._tracker.process(event) if self._tracker else ([], [])
            for m in before:
                self._append(m, t)
            ev = self._append(event, t)
            for m in after:
                self._append(m, t)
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
    r = Run(mode, auto_phase=(mode == "live"))
    with _reg_lock:
        _runs[r.run_id] = r
        _latest = r
    return r


def get_run(run_id: str | None = None) -> Run | None:
    with _reg_lock:
        return _runs.get(run_id) if run_id else _latest


def latest_run() -> Run | None:
    return _latest
