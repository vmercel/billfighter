"""Data + rendering helpers for the Flow / Agents / Memory tabs (no streamlit import, so they are unit-testable)."""
import html
import json
import time

import pandas as pd

from . import store

COLORS = {"success": ("#e6f4ea", "#1e8e3e"), "running": ("#e8f0fe", "#1a73e8"), "failed": ("#fce8e6", "#d93025"),
          "pending": ("#fef7e0", "#f9ab00")}
ICON = {"success": "&#10004;", "running": "&#9203;", "failed": "&#10006;", "pending": "&#9208;"}
EMOJI = {"success": "✅", "running": "⏳", "failed": "❌", "pending": "⏸️"}
SHAPE = {"memory": "cylinder", "rag": "cylinder", "control": "hexagon", "check": "box", "guardrail": "box", "llm": "box", "action": "box"}
COLS = "id,thread_id,node,agent,kind,status,t_start,t_end,dur_ms,tokens_in,tokens_out,cost_usd,models,cache_hits,parents,reasoning,summary,detail,attempt,options"


def load_steps(tid: str) -> list[dict]:
    out = []
    for r in store.query(f"SELECT {COLS} FROM steps WHERE thread_id=? ORDER BY id", (tid,)):
        d = dict(zip(COLS.split(","), r, strict=True))
        d["parents"], d["detail"] = json.loads(d["parents"] or "[]"), json.loads(d["detail"] or "{}")
        d["options"] = json.loads(d["options"] or "[]")
        out.append(d)
    return out


def recent_threads(n: int = 25) -> list[dict]:
    return [{"tid": t, "ts": ts, "steps": c} for t, ts, c in
            store.query("SELECT thread_id, MIN(t_start), COUNT(*) FROM steps GROUP BY thread_id ORDER BY MIN(t_start) DESC LIMIT ?", (n,))]


def _e(s) -> str:
    return html.escape(str(s))


def build_dot(steps: list[dict], pending: str | None = None) -> str:
    """Graphviz DOT for the executed DAG. Green check = success, blue = running, red = failed, amber = waiting for a human."""
    L = ['digraph G {', 'rankdir=TB; bgcolor="transparent"; nodesep=0.35; ranksep=0.5;',
         'node [fontname="Helvetica", fontsize=11, margin="0.14,0.08"]; edge [color="#9aa0a6", arrowsize=0.7];']
    ids = {s["id"] for s in steps}
    for s in steps:
        fill, border = COLORS[s["status"]]
        title = s["node"] + (f" #{s['attempt']}" if s["attempt"] > 1 else "")
        bits = [s["agent"]]
        if s["status"] != "running":
            bits.append(f"{s['dur_ms'] / 1000:.1f}s")
        if s["tokens_in"] + s["tokens_out"]:
            bits.append(f"{s['tokens_in'] + s['tokens_out']} tok")
        elif s["cache_hits"]:
            bits.append("cache hit")
        shape = SHAPE.get(s["kind"], "box")
        style = "filled" if shape == "cylinder" else "rounded,filled"
        sub = _e(s["summary"][:48] + ("..." if len(s["summary"]) > 48 else "")) if s["summary"] else ""
        label = (f'<<font color="{border}"><b>{ICON[s["status"]]}</b></font> <b>{_e(title)}</b><br/>'
                 f'<font point-size="9" color="#5f6368">{_e(" · ".join(bits))}</font>' + (f'<br/><font point-size="9">{sub}</font>' if sub else "") + ">")
        L.append(f'n{s["id"]} [label={label}, shape={shape}, style="{style}", fillcolor="{fill}", color="{border}", '
                 f'penwidth={2.4 if s["status"] == "running" else 1.4}];')
    for s in steps:
        for p in s["parents"]:
            if p in ids:
                L.append(f'n{p} -> n{s["id"]};')
    for s in steps:  # options that were on the table: chosen bold green, rejected faded (the UI panel blurs them)
        if not s.get("options"):
            continue
        rows = []
        for o in s["options"]:
            if o["chosen"]:
                rows.append(f'<tr><td align="left"><font color="#1e8e3e"><b>&#10004; {_e(o["option"])}</b></font></td></tr>')
            else:
                rows.append(f'<tr><td align="left"><font color="#c4c7c5"><i>&#10007; {_e(o["option"])}</i></font></td></tr>')
        L.append(f'o{s["id"]} [shape=plain, label=<<table border="1" cellborder="0" cellspacing="0" cellpadding="3" color="#dadce0" bgcolor="#fafafa">'
                 f'<tr><td><font point-size="8" color="#80868b">options considered</font></td></tr>{"".join(rows)}</table>>];')
        L.append(f'n{s["id"]} -> o{s["id"]} [style=dotted, arrowhead=none, color="#bdc1c6", constraint=false];')
        L.append(f'{{rank=same; n{s["id"]}; o{s["id"]};}}')
    if pending:
        fill, border = COLORS["pending"]
        L.append(f'pending [label=<<font color="{border}"><b>{ICON["pending"]}</b></font> <b>{_e(pending)}</b><br/>'
                 f'<font point-size="9">pending</font>>, shape=box, style="rounded,filled,dashed", fillcolor="{fill}", '
                 f'color="{border}", penwidth=1.8];')
        kids = {p for s in steps for p in s["parents"]}
        for s in steps:
            if s["id"] not in kids:
                L.append(f'n{s["id"]} -> pending [style=dashed, color="{border}"];')
    L.append("}")
    return "\n".join(L)


def steps_df(steps: list[dict]) -> pd.DataFrame:
    t0 = min((s["t_start"] for s in steps), default=0)
    rows = []
    for i, s in enumerate(steps, 1):
        rows.append({"#": i, "Status": EMOJI[s["status"]], "Step": s["node"] + (f" #{s['attempt']}" if s["attempt"] > 1 else ""),
                     "Agent": s["agent"], "Kind": s["kind"], "Model": s["models"] or ("cache" if s["cache_hits"] else "-"),
                     "Tokens in": s["tokens_in"], "Tokens out": s["tokens_out"], "Cost $": round(s["cost_usd"], 6),
                     "Latency ms": s["dur_ms"], "Start ms": int((s["t_start"] - t0) * 1000), "Decision / output": s["summary"],
                     "Reasoning": s["reasoning"]})
    return pd.DataFrame(rows)


def timeline_df(steps: list[dict]) -> pd.DataFrame:
    t0 = min((s["t_start"] for s in steps), default=0)
    now = time.time()
    return pd.DataFrame([{"step": f"{i:02d} {s['node']}" + (f" #{s['attempt']}" if s["attempt"] > 1 else ""), "agent": s["agent"],
                          "status": s["status"], "start": (s["t_start"] - t0) * 1000, "end": ((s["t_end"] or now) - t0) * 1000}
                         for i, s in enumerate(steps, 1)])


def scorecard(hours: int = 24) -> pd.DataFrame:
    rows = store.query(
        "SELECT agent, COUNT(*), SUM(status='success'), SUM(status='failed'), AVG(dur_ms), SUM(tokens_in+tokens_out), SUM(cost_usd), "
        "SUM(cache_hits) FROM steps WHERE t_start>? GROUP BY agent ORDER BY COUNT(*) DESC", (time.time() - hours * 3600,))
    return pd.DataFrame([{"Agent": a, "Steps": n, "Success %": round(100 * (ok or 0) / n), "Failures": f or 0, "Avg latency ms": round(lat or 0),
                          "Tokens": tok or 0, "Cost $": round(c or 0, 5), "Cache hits": ch or 0} for a, n, ok, f, lat, tok, c, ch in rows])


def handoffs(hours: int = 24) -> pd.DataFrame:
    rows = store.query("SELECT id, node, parents FROM steps WHERE t_start>?", (time.time() - hours * 3600,))
    name = {i: n for i, n, _ in rows}
    counts: dict[tuple, int] = {}
    for _, n, ps in rows:
        for p in json.loads(ps):
            if p in name:
                counts[(name[p], n)] = counts.get((name[p], n), 0) + 1
    return pd.DataFrame([{"From": a, "To": b, "Handoffs": c} for (a, b), c in sorted(counts.items(), key=lambda x: -x[1])])


def options_html(options: list[dict]) -> str:
    """The options the agent had, as HTML: the chosen one in green, rejected ones blurred (hover to reveal)."""
    css = ("<style>.opt{padding:6px 10px;margin:4px 0;border-radius:6px;font-size:14px}"
           ".opt.yes{background:#e6f4ea;border:1px solid #1e8e3e}"
           ".opt.no{background:#f1f3f4;border:1px dashed #bdc1c6;filter:blur(4px);opacity:.75;transition:all .2s}"
           ".opt.no:hover{filter:none;opacity:1}</style>")
    rows = []
    for o in options:
        cls = "yes" if o["chosen"] else "no"
        mark = "&#10004; <b>CHOSEN</b> " if o["chosen"] else "&#10007; not taken "
        rows.append(f'<div class="opt {cls}">{mark}<b>{_e(o["option"])}</b><br/><small>{_e(o.get("why", ""))}</small></div>')
    return css + "".join(rows)


def opt(option: str, chosen: bool, why: str = "") -> dict:
    return {"option": option, "chosen": bool(chosen), "why": why}
