"""List (and optionally delete) unsubmitted TuringDB changes created by Linesight.

A change counts as Linesight's only if it contains nodes Linesight writes: an Agent node with one of our agent codes,
or a DroneHub/Sortie/AgentAction node carrying a `run_id`. Any other change (for example someone else's work) is never
touched. Main is never modified.

    uv run python scripts/cleanup_changes.py            # dry run: list what would be deleted
    uv run python scripts/cleanup_changes.py --delete   # delete them
"""
from __future__ import annotations

import sys

from storm_desk.db import Writer

OUR_AGENT_CODES = ["watch", "risk", "mission", "restore", "dispatch"]


def ours(w: Writer, change: int) -> bool:
    w.checkout(change)
    try:
        n = w.q("MATCH (x) WHERE (x:DroneHub OR x:Sortie OR x:AgentAction) AND x.run_id IS NOT NULL "
                "RETURN count(x) AS n").iloc[0, 0]
        if int(n) > 0:
            return True
        a = w.q("MATCH (g:Agent) WHERE g.code IN $codes AND g.sid STARTS WITH 'agent:' RETURN count(g) AS n",
                {"codes": OUR_AGENT_CODES}).iloc[0, 0]
        # Agent nodes only count if main has none of them (i.e. they were created inside this change)
        w.checkout("main")
        on_main = w.q("MATCH (g:Agent) WHERE g.code IN $codes RETURN count(g) AS n",
                      {"codes": OUR_AGENT_CODES}).iloc[0, 0]
        return int(a) > int(on_main)
    finally:
        w.checkout("main")


def main() -> None:
    delete = "--delete" in sys.argv
    w = Writer()
    mine, other = [], []
    for ch in sorted(w.open_changes()):
        (mine if ours(w, ch) else other).append(ch)
    print(f"Linesight changes: {mine}")
    print(f"Other changes (left alone): {other}")
    if delete:
        for ch in mine:
            w.delete(ch)
        print(f"Deleted {len(mine)} changes. Open now: {sorted(w.open_changes())}")
    else:
        print("Dry run. Add --delete to delete the Linesight changes above.")


if __name__ == "__main__":
    main()
