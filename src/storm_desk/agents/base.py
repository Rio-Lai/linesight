"""Claude tool loop with event emission (PLAN.md "Agent interface").

Manual Messages API loop: tool_choice auto, the agent finishes by calling its strict `submit` tool. Any API failure,
missing key or turn-limit overrun falls back to the deterministic `fallback()` and says so in the feed.
"""
from __future__ import annotations

import copy
import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import anthropic

from .. import config, db

MAX_RESULT_CHARS = 6000
BUDGET_S = {"risk": 45.0}   # wall-clock budget per agent; others default to 25 s


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict
    fn: Callable[..., Any]


@dataclass
class AgentResult:
    final: dict | None
    text: str
    tool_calls: list[dict]
    used_fallback: bool
    turns: int = 0
    duration_s: float = 0.0
    error: str | None = None


def _strictify(schema: Any) -> Any:
    """Strict-mode schema: every object has additionalProperties false and lists all its properties as required."""
    s = copy.deepcopy(schema)

    def walk(n):
        if isinstance(n, dict):
            if n.get("type") == "object" or "properties" in n:
                props = n.setdefault("properties", {})
                n["additionalProperties"] = False
                n["required"] = list(props.keys())
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)

    walk(s)
    return s


REASON_DESC = "One short sentence: why you are calling this, shown to the control room."


def _api_tool(t: Tool, strict: bool = False) -> dict:
    if strict:
        schema = _strictify(t.input_schema)
    else:
        schema = copy.deepcopy(t.input_schema)
        schema.setdefault("type", "object")
        schema.setdefault("properties", {})["reason"] = {"type": "string", "description": REASON_DESC}
    d = {"name": t.name, "description": t.description, "input_schema": schema}
    if strict:
        d["strict"] = True
    return d


def _short(obj: Any, n: int = 140) -> str:
    try:
        s = json.dumps(obj, default=str, separators=(",", ":"))
    except Exception:
        s = str(obj)
    return s if len(s) <= n else s[: n - 1] + "…"


def _compact(result: Any) -> str:
    s = json.dumps(result, default=str, separators=(",", ":"))
    if len(s) > MAX_RESULT_CHARS:
        s = s[:MAX_RESULT_CHARS] + '…[truncated; ask for less or a narrower query]'
    return s


def _text_of(content) -> str:
    return " ".join(b.text for b in content if getattr(b, "type", "") == "text" and b.text).strip()


def run_agent(*, agent: str, model: str, effort: str, system: str, user: str, tools: list[Tool], submit: Tool,
              emit: Callable[[dict], None], fallback: Callable[[], dict] | None = None,
              max_turns: int = config.AGENT_MAX_TURNS) -> AgentResult:
    t0 = time.perf_counter()
    calls: list[dict] = []
    last_text = ""
    turns = 0

    def status(state: str, text: str) -> None:
        emit({"type": "agent.status", "agent": agent, "state": state, "text": text})

    def log(kind: str, text: str, **kw) -> None:
        emit({"type": "agent.log", "agent": agent, "kind": kind, "text": text, **{k: v for k, v in kw.items() if v}})

    def use_fallback(why: str, err: str | None = None) -> AgentResult:
        log("fallback", f"{why} Using the deterministic result instead.")
        final = fallback() if fallback else None
        status("done", "Done (deterministic fallback).")
        return AgentResult(final, last_text, calls, True, turns, time.perf_counter() - t0, err or why)

    status("thinking", "Starting.")
    if not config.HAS_API_KEY:
        return use_fallback("No API key is set.")

    by_name = {t.name: t for t in tools}
    api_tools = [_api_tool(t) for t in tools] + [_api_tool(submit, strict=True)]
    messages: list[dict] = [{"role": "user", "content": user}]
    client = anthropic.Anthropic(max_retries=1, timeout=30.0)
    budget = BUDGET_S.get(agent, 25.0)

    try:
        for turn in range(max_turns):
            turns = turn + 1
            if time.perf_counter() - t0 > budget:
                return use_fallback(f"The agent exceeded its {budget:.0f} s time budget.")
            status("thinking", f"Thinking (step {turns}).")
            resp = client.messages.create(model=model, max_tokens=8000, system=system, messages=messages,
                                          tools=api_tools, tool_choice={"type": "auto"},
                                          output_config={"effort": effort})
            messages.append({"role": "assistant", "content": resp.content})
            txt = _text_of(resp.content)
            if txt:
                last_text = txt
                log("thought", txt if len(txt) <= 400 else txt[:399] + "…")
            uses = [b for b in resp.content if getattr(b, "type", "") == "tool_use"]

            sub = next((b for b in uses if b.name == submit.name), None)
            if sub is not None:
                final = dict(sub.input)
                calls.append({"tool": submit.name, "input": final, "ms": 0})
                note = next((str(final[k]) for k in ("narrative", "summary", "headline", "decision", "text") if final.get(k)), "")
                log("decision", note[:400] if note else "Submitted the answer.", why=final.get("why"))
                status("done", "Done.")
                return AgentResult(final, last_text, calls, False, turns, time.perf_counter() - t0)

            if not uses:
                if resp.stop_reason in ("refusal",):
                    return use_fallback("The model declined to answer.")
                messages.append({"role": "user", "content": f"Call {submit.name} now with your answer."})
                continue

            results = []
            for b in uses:
                tool = by_name.get(b.name)
                t1 = time.perf_counter()
                q0 = db.stats()["queries"]
                status("tool", f"Using {b.name}.")
                args = dict(b.input or {})
                why_call = args.pop("reason", None)
                # one feed line per call: the call itself, with the model's stated reason as its "why"
                log("tool_call", f"{b.name} {_short(args)}" if args else b.name,
                    why=str(why_call)[:300] if why_call else None, tool=b.name)
                cypher = None
                try:
                    if tool is None:
                        raise ValueError(f"unknown tool {b.name}")
                    out = tool.fn(**args)
                    if isinstance(out, dict) and "_cypher" in out:
                        out = dict(out)
                        cypher = out.pop("_cypher")
                    note = out.pop("_note", None) if isinstance(out, dict) else None
                    body, is_err = _compact(out), False
                except Exception as e:  # tool errors go back to the model
                    body, is_err, note = f"{type(e).__name__}: {e}", True, None
                ms = (time.perf_counter() - t1) * 1000
                calls.append({"tool": b.name, "input": b.input, "ms": ms})
                log("tool_result", (note or ("Tool error: " + body[:160] if is_err else f"{b.name} returned {len(body):,} characters")) + (" (<1 ms)" if ms < 1 else f" ({ms:.0f} ms)"),
                    tool=b.name, cypher=cypher)
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": body, "is_error": is_err})
            if turn >= max_turns - 2:
                results.append({"type": "text", "text": f"Turn limit reached: call {submit.name} now."})
            messages.append({"role": "user", "content": results})
    except (anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.APIStatusError) as e:
        return use_fallback(f"The model call failed ({type(e).__name__}).", f"{type(e).__name__}: {str(e)[:200]}")
    except Exception as e:  # never let the demo die
        return use_fallback(f"The agent loop failed ({type(e).__name__}).", f"{type(e).__name__}: {str(e)[:200]}")

    return use_fallback("The agent hit its turn limit without submitting.")
