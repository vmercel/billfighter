"""Run orchestration: budgets, kill switch, graceful failure, run metrics. Nothing user-supplied is persisted."""
import time
from functools import lru_cache

from . import llm, store
from .config import kill_switch, settings


@lru_cache(maxsize=1)
def get_graph():
    from .graph import build
    return build()


def run(thread_id: str, text: str, names: list[str] | None = None) -> dict:
    if kill_switch():
        return {"outcome": "kill_switch"}
    meter = llm.Meter()
    try:
        llm.check_daily_budget()
        vals = get_graph().invoke({"text": text, "names": names or [], "findings": [], "denials": [], "letters": {}},
                                  {"configurable": {"thread_id": thread_id, "meter": meter}, "recursion_limit": settings().recursion_limit})
    except llm.BudgetExceeded as e:
        vals = {"outcome": f"budget_exceeded: {e}"}
    except Exception as e:  # never crash the UI; always log
        vals = {"outcome": f"error: {type(e).__name__}: {e}"[:300]}
    store.execute("INSERT INTO runs (ts,thread_id,question,outcome,model_calls,tokens,cost_usd,latency_s,cache_hits) VALUES (?,?,?,?,?,?,?,?,?)",
                  (time.time(), thread_id, "", str(vals.get("outcome", "unknown"))[:120], meter.calls, meter.tokens, meter.cost_usd, time.time() - meter.started, meter.cache_hits))
    return vals
