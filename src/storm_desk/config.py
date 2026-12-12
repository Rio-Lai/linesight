"""Settings shared by every module. Loads .env (never print the key)."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
REPLAY_DIR = DATA_DIR / "replay"
WEB_DIR = ROOT / "web"
REALNET_DIR = Path(os.getenv("REALNET_DIR", str(Path.home() / "orchestra/inputs/j25-herefordshire")))
for _d in (CACHE_DIR, REPLAY_DIR):
    _d.mkdir(parents=True, exist_ok=True)

TURING_HOST = os.getenv("TURING_HOST", "localhost")
TURING_PORT = int(os.getenv("TURING_PORT", "6666"))
GRAPH = os.getenv("TURING_GRAPH", "energy_grid")

HAS_API_KEY = bool(os.getenv("ANTHROPIC_API_KEY"))

# Models (DECISIONS.md D5)
MODEL_FAST = "claude-haiku-5-5"     # Watch, Mission, Restore, Dispatch
MODEL_RISK = "claude-sonnet-5-5"    # Risk
EFFORT_FAST = "low"
EFFORT_RISK = "medium"
AGENT_MAX_TURNS = 6

# "Today" in the graph is 2 Dec 2026; the demo storm is a fictional preset.
STORM_NAME = "Storm Severn (demo preset)"
STORM_START_ISO = "2026-12-14T03:00:00"
STORM_END_ISO = "2026-12-14T15:00:00"
STORY_SECONDS = 90.0

# Generic placeholder aircraft. NOT the figures of any real aircraft.
AIRCRAFT = {
    "label": "Generic tailsitter VTOL (placeholder figures)",
    "placeholder": True,
    "hover_w": 767.0,
    "cruise_w": 175.0,
    "usable_wh": 216.0,
    "cruise_ms": 20.0,
    "hover_min_per_span": 2.0,
    "reserve_frac": 0.15,
}

# Illustrative regulatory amounts (from the dataset README; check current rates before quoting).
GS2_DOMESTIC_GBP = 95.0
GS2_NON_DOMESTIC_GBP = 150.0
GS2_FURTHER_12H_GBP = 45.0
SAMPLE_SCALE = 70  # customers in the graph are ~1 in 70 of real connections

CONTROLLER_NAME = os.getenv("CONTROLLER_NAME", "Duty control engineer")

# Plan variants the controller compares (PLAN.md step 6)
VARIANTS = [
    {
        "id": "psr_first",
        "name": "Protect vulnerable customers first",
        "objective": "Inspect, restore and send generators to spans and feeders with Priority Services Register "
                     "customers first, even if more customer minutes are lost overall.",
        "weights": {"psr": 3.0, "customers": 1.0, "gbp": 0.5},
    },
    {
        "id": "min_cml",
        "name": "Minimise customer minutes lost",
        "objective": "Inspect and restore in the order that brings the most customers back soonest, minimising "
                     "customer minutes lost and IIS exposure.",
        "weights": {"psr": 0.5, "customers": 3.0, "gbp": 1.0},
    },
]
