"""TuringDB access (DECISIONS.md D4).

- `read(cypher, params)` runs a read-only query on main through a shared client behind a lock.
- `Writer` owns a separate client for change-based write-back (writeback.py).

Use parameters ($name) rather than formatting values into queries.
"""
from __future__ import annotations

import re
import threading
import time
from typing import Any

import pandas as pd
from turingdb import TuringDB

from . import config

_WRITE_WORDS = re.compile(r"\b(CREATE|MERGE|SET|DELETE|REMOVE|DETACH|DROP|COMMIT|CHANGE)\b", re.I)

_lock = threading.RLock()
_stats_lock = threading.Lock()
_stats = {"queries": 0, "ms": 0.0}
_client: TuringDB | None = None


class ReadOnlyViolation(ValueError):
    pass


def _connect() -> TuringDB:
    c = TuringDB(host=config.TURING_HOST, port=config.TURING_PORT)
    c.set_graph(config.GRAPH)
    c.checkout("main")
    return c


def _get() -> TuringDB:
    global _client
    if _client is None:
        _client = _connect()
    return _client


def stats() -> dict[str, float]:
    """Process-wide read counter: {queries, ms}. Callers diff two snapshots."""
    with _stats_lock:
        return dict(_stats)


def read(cypher: str, params: dict[str, Any] | None = None) -> pd.DataFrame:
    """Run a read-only Cypher query against main. Raises ReadOnlyViolation on write keywords."""
    t0 = time.perf_counter()
    try:
        return _read(cypher, params)
    finally:
        with _stats_lock:
            _stats["queries"] += 1
            _stats["ms"] += (time.perf_counter() - t0) * 1000


def _read(cypher: str, params: dict[str, Any] | None = None) -> pd.DataFrame:
    if _WRITE_WORDS.search(_strip_strings(cypher)):
        raise ReadOnlyViolation("read() only accepts read-only Cypher")
    global _client
    with _lock:
        try:
            return _get().query(cypher, params or None)
        except Exception as e:  # reconnect once on a dropped connection
            if "Connection" in type(e).__name__ or "connect" in str(e).lower():
                _client = None
                return _get().query(cypher, params or None)
            raise


def records(cypher: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """read() as a list of plain dicts, with column names stripped of their `x.` prefix and NaN -> None."""
    df = read(cypher, params)
    df.columns = [c.split(".", 1)[1] if "." in c and not c.startswith("(") else c for c in df.columns]
    df = df.astype(object).where(pd.notna(df), None)
    return df.to_dict("records")


def timed(cypher: str, params: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], float]:
    t0 = time.perf_counter()
    rows = records(cypher, params)
    return rows, (time.perf_counter() - t0) * 1000


def _strip_strings(s: str) -> str:
    return re.sub(r'"[^"]*"|\'[^\']*\'', '""', s)


class Writer:
    """A dedicated client for write-back. One change open at a time per Writer; use a lock around sequences."""

    def __init__(self) -> None:
        self.c = _connect()
        self.lock = threading.RLock()

    def new_change(self) -> int:
        with self.lock:
            self.c.checkout("main")
            return int(self.c.new_change())

    def checkout(self, change: int | str) -> None:
        with self.lock:
            self.c.checkout(change)

    def q(self, cypher: str, params: dict[str, Any] | None = None) -> pd.DataFrame:
        with self.lock:
            return self.c.query(cypher, params or None)

    def commit(self) -> None:
        self.q("COMMIT")

    def submit(self, change: int) -> None:
        with self.lock:
            self.c.checkout(change)
            self.c.query("CHANGE SUBMIT")
            self.c.checkout("main")

    def delete(self, change: int) -> None:
        with self.lock:
            self.c.checkout(change)
            self.c.query("CHANGE DELETE")
            self.c.checkout("main")

    def head_commit(self) -> str:
        with self.lock:
            self.c.checkout("main")
            h = self.c.query("CALL db.history()")
            return str(h.iloc[0, 0]).replace("(HEAD)", "") if len(h) else ""

    def open_changes(self) -> list[int]:
        with self.lock:
            df = self.c.query("CHANGE LIST")
            return [int(x) for x in df.iloc[:, 0].tolist()]
