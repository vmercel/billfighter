"""Evaluation scores. Two kinds, both computed on every run and (when Langfuse keys exist) attached to that run's Langfuse trace:

  rag.*      did retrieval and grounding work? (reference-free: measured from what the run retrieved, cited and verified)
  product.*  did the product do its job? (task success, verifier pass rate, cost, latency, user or human feedback)

Every score is also stored in SQLite (table eval_scores), so the Evals tab and the markdown report work without Langfuse.
In Langfuse open Tracing -> pick a trace -> Scores, or the Scores page, and filter by name (e.g. rag.faithfulness)."""
import os
import time

import pandas as pd

from . import store


def _ensure() -> None:
    store.execute("CREATE TABLE IF NOT EXISTS eval_scores (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, thread_id TEXT, kind TEXT, "
                  "name TEXT, value REAL, comment TEXT, pushed INTEGER DEFAULT 0)")
    store.execute("CREATE TABLE IF NOT EXISTS trace_ids (thread_id TEXT PRIMARY KEY, trace_id TEXT)")


_client = None


def lf():
    global _client
    if _client is None:
        _client = False
        if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
            try:
                from langfuse import Langfuse
                _client = Langfuse()
            except Exception:  # never break a run because of monitoring
                _client = False
    return _client or None


def trace_id_of(handler) -> str | None:
    v = getattr(handler, "last_trace_id", None)
    if v:
        return v
    try:
        return handler.get_trace_id()
    except Exception:
        return None


def push(trace_id: str | None, name: str, value: float, comment: str = "") -> bool:
    c = lf()
    if not (c and trace_id):
        return False
    try:
        if hasattr(c, "create_score"):
            c.create_score(trace_id=trace_id, name=name, value=float(value), comment=comment[:500], data_type="NUMERIC")
        else:
            c.score(trace_id=trace_id, name=name, value=float(value), comment=comment[:500])
        return True
    except Exception:
        return False


def record(thread_id: str, scores: list[tuple], trace_id: str | None = None) -> None:
    """scores: (kind, name, value, comment). None values are skipped."""
    _ensure()
    if trace_id:
        store.execute("INSERT OR REPLACE INTO trace_ids VALUES (?,?)", (thread_id, trace_id))
    else:
        r = store.query("SELECT trace_id FROM trace_ids WHERE thread_id=?", (thread_id,))
        trace_id = r[0][0] if r else None
    for kind, name, value, comment in scores:
        if value is None:
            continue
        pushed = push(trace_id, f"{kind}.{name}", value, comment)
        store.execute("INSERT INTO eval_scores (ts,thread_id,kind,name,value,comment,pushed) VALUES (?,?,?,?,?,?,?)",
                      (time.time(), thread_id, kind, name, float(value), comment[:300], int(pushed)))
    c = lf()
    if c:
        try:
            c.flush()
        except Exception:
            pass


def _ratio(a, b):
    return round(a / b, 4) if b else None


def run_scores(meter, outcome_ok: bool, comment: str = "") -> list[tuple]:
    """Product scores every app shares."""
    return [("product", "task_success", 1.0 if outcome_ok else 0.0, comment),
            ("product", "latency_s", round(time.time() - meter.started, 2), "wall time of the run"),
            ("product", "cost_usd", round(meter.cost_usd, 6), "LLM spend of the run"),
            ("product", "tokens", meter.tokens, "tokens used")]


def summary() -> pd.DataFrame:
    _ensure()
    rows = store.query("SELECT kind, name, COUNT(*), AVG(value), MIN(value), MAX(value), SUM(pushed) FROM eval_scores GROUP BY kind, name ORDER BY kind DESC, name")
    last = {(k, n): v for k, n, v in store.query("SELECT kind, name, value FROM eval_scores WHERE id IN (SELECT MAX(id) FROM eval_scores GROUP BY kind, name)")}
    return pd.DataFrame([{"Type": k, "Metric": f"{k}.{n}", "Runs": c, "Mean": round(a, 3), "Min": round(lo, 3), "Max": round(hi, 3), "Latest": round(last[(k, n)], 3),
                          "In Langfuse": f"{int(p or 0)}/{c}"} for k, n, c, a, lo, hi, p in rows])


def per_run(limit: int = 15) -> pd.DataFrame:
    _ensure()
    rows = store.query("SELECT thread_id, kind, name, value FROM eval_scores WHERE thread_id IN (SELECT thread_id FROM eval_scores GROUP BY thread_id ORDER BY MAX(ts) DESC LIMIT ?)", (limit,))
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=["run", "kind", "name", "value"])
    df["metric"] = df.kind + "." + df.name
    out = df.pivot_table(index="run", columns="metric", values="value", aggfunc="last").round(3)
    out.index = [i[:8] for i in out.index]
    return out


def report_md(title: str, descr: dict) -> str:
    s = summary()
    if s.empty:
        return f"# {title}: eval report\n\nNo runs scored yet."
    L = [f"# {title}: eval report", "", f"Generated {time.strftime('%Y-%m-%d %H:%M')} from {int(s.Runs.max())} scored run(s).", ""]
    for kind, head in (("rag", "Retrieval and grounding (RAG) evals"), ("product", "Product evals"), ("offline", "Offline golden-set evals")):
        d = s[s.Type == kind]
        if d.empty:
            continue
        L += [f"## {head}", "", "| Metric | What it measures | Runs | Mean | Min | Max |", "|---|---|---|---|---|---|"]
        L += [f"| {r.Metric} | {descr.get(r.Metric, '')} | {r.Runs} | {r.Mean} | {r.Min} | {r.Max} |" for r in d.itertuples()]
        L.append("")
    return "\n".join(L)


DESCR = {
    "rag.kb_citation_validity": "share of letter checks passed: every cited rule exists in the verified knowledge base, amounts and codes appear in the document",
    "rag.rule_citation_rate": "share of the rules the strategist selected (from retrieval) that the letters actually cite",
    "product.task_success": "1 if the run ended with letters that pass every verifier check, or correctly decided no letter was needed",
    "product.findings": "number of possible billing errors flagged", "product.questioned_usd": "dollars the audit asks you to question (possible errors, not guaranteed savings)",
    "product.letters": "letters drafted", "product.verifier_revisions": "revision loops the verifier forced (lower is better)",
    "product.user_feedback": "thumbs up = 1, down = 0 from the person who used the result",
    "product.latency_s": "wall time per run, seconds", "product.cost_usd": "LLM cost per run", "product.tokens": "tokens per run",
    "offline.finding_recall": "share of planted billing errors in the synthetic bill that the auditor found",
    "offline.false_positive": "findings or letters produced on a clean bill (should be 0)",
    "offline.denial_recall": "the synthetic denial code was explained", "offline.letters_verified": "all letters on the golden bill passed the verifier",
    "offline.no_pii_leak": "no name or member id from the synthetic bill appears in any output",
}


def online(vals: dict, meter) -> list[tuple]:
    r, out = vals.get("result") or {}, str(vals.get("outcome", ""))
    v = r.get("verdict") or {}
    letters = r.get("letters") or {}
    s = []
    if v.get("checks"):
        s.append(("rag", "kb_citation_validity", _ratio(v.get("passed", 0), v["checks"]), "; ".join(i for p in v.get("per_letter", {}).values() for i in p["issues"][:1])[:200]))
    jobs = vals.get("jobs") or {}
    sel = {k for j in jobs.values() for k in j["kb"]}
    if sel and letters:
        from .kb import BY_ID
        text = " ".join(x["text"] for x in letters.values())
        cited = sum(BY_ID[k]["cite"].split(" (")[0] in text or BY_ID[k]["cite"] in text for k in sel)
        s.append(("rag", "rule_citation_rate", _ratio(cited, len(sel)), f"{cited}/{len(sel)} selected rules cited"))
    ok = (out == "ready" and bool(v.get("ok"))) or out == "no_issues"
    s += run_scores(meter, ok, out)
    sm = r.get("summary") or {}
    s += [("product", "findings", sm.get("findings", 0), ""), ("product", "questioned_usd", sm.get("potential_errors", 0), ""),
          ("product", "letters", len(letters), ""), ("product", "verifier_revisions", vals.get("revisions", 0), "")]
    return s


def golden() -> dict:
    """Offline eval on two synthetic documents with known answers (runs the real graph in whatever LLM mode is active)."""
    import uuid

    from . import runner
    from .sample import SAMPLE
    clean = ("Provider: Main Clinic\nPayer: Acme Health\nDate of service: 02/02/2026\n99213  Office visit established patient  1  $120.00\n"
             "36415  Venipuncture  1  $20.00\nTotal charges: $140.00\nPatient responsibility: $25.00\n")
    planted = {"duplicate", "unbundling", "em_levels", "nsa", "high_level"}
    t1, t2 = "golden-" + uuid.uuid4().hex[:8], "golden-" + uuid.uuid4().hex[:8]
    a, b = runner.run(t1, SAMPLE, ["Sam Example"]), runner.run(t2, clean, [])
    ra, rb = a.get("result") or {}, b.get("result") or {}
    found = {f["type"] for f in ra.get("findings", [])}
    leak = any(x in str(ra) + str(rb) for x in ("Sam Example", "NHP-445210"))
    sc = [("offline", "finding_recall", _ratio(len(planted & found), len(planted)), f"found {sorted(found)}"),
          ("offline", "false_positive", float(len(rb.get("findings", [])) + len(rb.get("letters", {}))), "findings + letters on a clean bill"),
          ("offline", "denial_recall", 1.0 if any(d["code"] == "CO-50" for d in ra.get("denials", [])) else 0.0, "CO-50 explained"),
          ("offline", "letters_verified", 1.0 if set(ra.get("letters", {})) == {"appeal", "billing_dispute"} and (ra.get("verdict") or {}).get("ok") else 0.0, "both letters, all checks passed"),
          ("offline", "no_pii_leak", 0.0 if leak else 1.0, "identifiers absent from outputs")]
    record("golden-" + uuid.uuid4().hex[:6], sc)
    return {n: v for _, n, v, _c in sc}
