"""FastAPI app: REST + SSE, serves web/ at /."""
from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse
from starlette.staticfiles import StaticFiles

from . import config
from .events import get_run, latest_run

app = FastAPI(title="Storm Desk")


class RunReq(BaseModel):
    mode: str = "replay"
    storm: dict | None = None   # custom storm (live only): {waypoints:[[lat,lon],..], radius_km, peak_ms, name}


def _validate_storm(s: dict) -> dict:
    """Return kwargs for storm.make_storm or raise 422 with a friendly message."""
    from fastapi import HTTPException
    try:
        wps = [(float(p[0]), float(p[1])) for p in s.get("waypoints", [])]
        radius = float(s.get("radius_km", 15))
        peak = float(s.get("peak_ms", 38))
    except (TypeError, ValueError, IndexError):
        raise HTTPException(422, "The storm track is not valid: send waypoints as [lat, lon] pairs.")
    if not 2 <= len(wps) <= 5:
        raise HTTPException(422, "Draw 2 to 5 points along the storm's track.")
    if any(not (51.4 <= la <= 52.6 and -3.3 <= lo <= -1.5) for la, lo in wps):
        raise HTTPException(422, "Keep the track inside the network area (Herefordshire, Worcestershire, Gloucestershire).")
    if not 5 <= radius <= 40 or not 15 <= peak <= 60:
        raise HTTPException(422, "Radius must be 5 to 40 km and peak gust 15 to 60 m/s.")
    return {"waypoints": wps, "radius_km": radius, "peak_ms": peak, "name": str(s.get("name") or "Custom storm")[:60]}


class ApproveReq(BaseModel):
    approved_by: str | None = None
    rationale: str | None = None


@app.get("/api/health")
def health() -> dict:
    from . import replay
    try:
        from . import db
        db.read("MATCH (d:Depot) RETURN d.sid LIMIT 1")
        turing = True
    except Exception:
        turing = False
    return {"turingdb": turing, "api_key": config.HAS_API_KEY, "replay_present": replay.available(),
            "graph": config.GRAPH}


@app.get("/api/network")
def network() -> Any:
    try:
        from . import network as net
    except Exception as e:
        raise HTTPException(503, f"network module unavailable: {e!r}")
    return JSONResponse(net.build_network())


@app.get("/api/storm/preset")
def storm_preset() -> Any:
    try:
        from . import storm
    except Exception as e:
        raise HTTPException(503, f"storm module unavailable: {e!r}")
    return storm.preset()


@app.get("/api/realnet")
def realnet_endpoint() -> Any:
    from . import realnet
    return JSONResponse(realnet.get())


@app.post("/api/run")
def post_run(req: RunReq) -> dict:
    from . import orchestrator, replay
    mode = req.mode if req.mode in ("live", "replay") else "replay"
    note = None
    if mode == "replay":
        if replay.available():
            run = replay.start_replay()
        else:
            note = "demo_run.json missing: started a live run instead"
            run = orchestrator.start_run("live")
            mode = "live"
    else:
        kw = _validate_storm(req.storm) if req.storm else None
        run = orchestrator.start_run("live", kw)
    out = {"run_id": run.run_id, "mode": mode}
    if note:
        out["note"] = note
    return out


@app.post("/api/replay/save")
def replay_save() -> dict:
    from . import orchestrator
    return orchestrator.save_demo()


def _ctl(action: str) -> dict:
    run = latest_run()
    ctl = getattr(run, "ctl", None) if run else None
    if ctl is None:
        return JSONResponse({"detail": "pause/resume/step only apply to a replay run; live runs cannot be paused"},
                            status_code=409)
    if ctl.finished:
        return JSONResponse({"detail": "the replay has finished"}, status_code=409)
    getattr(ctl, action)()
    return {"run_id": run.run_id, "paused": ctl.paused, "t": round(run.now(), 2)}


@app.post("/api/replay/pause")
def replay_pause():
    return _ctl("pause")


@app.post("/api/replay/resume")
def replay_resume():
    return _ctl("resume")


@app.post("/api/replay/step")
def replay_step():
    return _ctl("step")


@app.get("/api/stream")
async def stream(request: Request, run_id: str | None = Query(None)):
    run = get_run(run_id)
    if run is None:
        raise HTTPException(404, "no such run")
    q = run.subscribe(asyncio.get_running_loop())

    async def gen():
        try:
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        break
                    yield {"comment": "keep-alive"}
                    continue
                yield {"data": json.dumps(ev)}
                if ev.get("type") in ("run.done", "run.error") and q.empty():
                    # keep the stream open: approval.done can still follow; client closes when finished
                    pass
        finally:
            run.unsubscribe(q)

    return EventSourceResponse(gen(), ping=15)


@app.get("/api/plans")
def plans(run_id: str | None = None) -> dict:
    from . import writeback
    run = get_run(run_id)
    if run is None:
        return {"run_id": None, "plans": []}
    status = {p["variant"]: p.get("status") or "proposed" for p in writeback._plans.values() if p["run_id"] == run.run_id}
    out = []
    for vid, v in run.pending.items():
        out.append({**v, "status": status.get(vid, v.get("status", "proposed"))})
    return {"run_id": run.run_id, "plans": out}


@app.post("/api/plans/{variant_id}/approve")
def approve(variant_id: str, req: ApproveReq | None = None) -> dict:
    from . import writeback
    req = req or ApproveReq()
    run = latest_run()
    if run is None:
        raise HTTPException(404, "no run")
    try:
        return writeback.approve(variant_id, req.approved_by or config.CONTROLLER_NAME, req.rationale or "",
                                 run_id=run.run_id)
    except writeback.Conflict as e:
        return JSONResponse({"detail": str(e), "result": e.result}, status_code=409)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/audit")
def audit(run_id: str | None = None) -> dict:
    from . import writeback
    return writeback.audit(run_id or (latest_run().run_id if latest_run() else None))


class EvalReq(BaseModel):
    mode: str | None = None


@app.post("/api/eval")
def eval_endpoint(req: EvalReq | None = None) -> dict:
    from . import eval as ev
    try:
        return ev.run_eval(req.mode if req else None)
    except ValueError as e:
        raise HTTPException(400, str(e))


class _NoCacheStatic(StaticFiles):
    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        if path.endswith((".js", ".css", ".html", "")):
            resp.headers["Cache-Control"] = "no-store"
        return resp


if config.WEB_DIR.exists():
    app.mount("/", _NoCacheStatic(directory=str(config.WEB_DIR), html=True), name="web")
