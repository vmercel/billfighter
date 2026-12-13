"""Step tracing. Every graph node writes a row to `steps` (agent, status, tokens, cost, reasoning, parents).
Parents are the leaves of the run so far, so the DAG is built from what actually happened: loops, retries and
parallel branches all appear without being declared in advance."""
import functools
import json
import time

from . import store


def clip(o, n: int = 600):
    if isinstance(o, str):
        return o if len(o) <= n else o[:n] + "..."
    if isinstance(o, dict):
        return {k: clip(v, n) for k, v in list(o.items())[:30]}
    if isinstance(o, (list, tuple)):
        return [clip(v, n) for v in o[:12]]
    return o


def _leaves(tid: str) -> list[int]:
    rows = store.query("SELECT id, parents FROM steps WHERE thread_id=? ORDER BY id", (tid,))
    kids = {p for _, ps in rows for p in json.loads(ps)}
    return [i for i, _ in rows if i not in kids]


def _finish(sid: int, status: str, t0: float, meter, before: tuple, meta: dict) -> None:
    tin0, tout0, cost0, hits0, m0 = before
    store.execute(
        "UPDATE steps SET status=?, t_end=?, dur_ms=?, tokens_in=?, tokens_out=?, cost_usd=?, models=?, cache_hits=?, "
        "reasoning=?, summary=?, detail=?, options=? WHERE id=?",
        (status, time.time(), int((time.time() - t0) * 1000), meter.tin - tin0, meter.tout - tout0, meter.cost_usd - cost0,
         ",".join(meter.models[m0:]), meter.cache_hits - hits0, meta.get("reasoning", ""), str(meta.get("summary", ""))[:300],
         json.dumps(clip(meta.get("detail", {})), default=str), json.dumps(clip(meta.get("options", []), 200), default=str), sid))


def traced(node, agent: str, kind: str, after=None):
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(state, config):
            from .llm import Meter
            name = node(state) if callable(node) else node
            cfg = config["configurable"]
            tid, meter = cfg["thread_id"], cfg.get("meter") or Meter()
            names = after(state) if callable(after) else after
            if names:  # parallel branches name their parent explicitly
                parents = [r[0] for n in names for r in store.query("SELECT MAX(id) FROM steps WHERE thread_id=? AND node=?", (tid, n)) if r[0]]
            else:
                parents = _leaves(tid)
            attempt = store.query("SELECT COUNT(*) FROM steps WHERE thread_id=? AND node=?", (tid, name))[0][0] + 1
            t0 = time.time()
            sid = store.execute("INSERT INTO steps (thread_id,node,agent,kind,status,t_start,parents,attempt) VALUES (?,?,?,?,?,?,?,?)",
                                (tid, name, agent, kind, "running", t0, json.dumps(parents), attempt)).lastrowid
            before = (meter.tin, meter.tout, meter.cost_usd, meter.cache_hits, len(meter.models))
            try:
                out = fn(state, config)
            except Exception as e:
                _finish(sid, "failed", t0, meter, before, {"reasoning": "step raised an exception", "summary": f"{type(e).__name__}: {e}"})
                raise
            meta = out.pop("_meta", {})
            _finish(sid, "success", t0, meter, before, meta)
            return out
        return wrapper
    return deco
