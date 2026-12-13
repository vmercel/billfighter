"""LLM gateway: model routing, budgets, token pacing (free-tier TPM), 429 backoff, retries, mock mode. No response caching (privacy)."""
import json
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from pydantic import BaseModel

from . import store
from .config import PRICES, mock_llm, settings


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Meter:
    tokens: int = 0
    cost_usd: float = 0.0
    calls: int = 0
    cache_hits: int = 0
    tin: int = 0
    tout: int = 0
    models: list = field(default_factory=list)
    started: float = field(default_factory=time.time)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def charge(self, model: str, tin: int, tout: int) -> None:
        pi, po = PRICES.get(model, PRICES["openai/gpt-oss-120b"])
        with self._lock:
            self.tokens += tin + tout
            self.tin += tin
            self.tout += tout
            self.models.append(model)
            self.cost_usd += (tin * pi + tout * po) / 1e6
            self.calls += 1
            s = settings()
            over = self.cost_usd > s.run_max_usd or self.tokens > s.run_max_tokens
            msg = f"run budget exceeded: ${self.cost_usd:.4f}, {self.tokens} tokens"
        if over:
            raise BudgetExceeded(msg)


def daily_spend() -> float:
    return float(store.query("SELECT COALESCE(SUM(cost_usd),0) FROM runs WHERE ts>?", (time.time() - 86400,))[0][0])


def check_daily_budget() -> None:
    if daily_spend() >= settings().daily_max_usd:
        raise BudgetExceeded("daily budget exhausted")


class _Pacer:
    """Sliding-window token pacer: keeps parallel agents under the provider's tokens-per-minute limit instead of failing with 429."""

    def __init__(self) -> None:
        self.win: deque[tuple[float, int]] = deque()
        self.lock = threading.Lock()

    def acquire(self, est: int) -> None:
        limit = settings().tpm_limit
        est = min(est, limit)
        while True:
            with self.lock:
                now = time.time()
                while self.win and now - self.win[0][0] > 60:
                    self.win.popleft()
                used = sum(t for _, t in self.win)
                if used + est <= limit:
                    self.win.append((now, est))
                    return
                wait = 60 - (now - self.win[0][0]) + 0.2
            time.sleep(max(0.2, min(wait, 15)))


PACER = _Pacer()


def _est(*texts: str) -> int:
    return sum(len(t) for t in texts) // 3 + 700  # prompt tokens (conservative) + room for output/reasoning


def _chat(model: str, json_mode: bool = False):
    from langchain_groq import ChatGroq
    kw: dict = {}
    if json_mode:
        kw["model_kwargs"] = {"response_format": {"type": "json_object"}}
    if "gpt-oss" in model and "reasoning_effort" in ChatGroq.model_fields:
        kw["reasoning_effort"] = "low"  # fewer hidden reasoning tokens: faster, cheaper, fits free-tier TPM
    return ChatGroq(model=model, temperature=0, max_retries=2, timeout=60, **kw)


def _is_missing_model(e: Exception) -> bool:
    t = f"{type(e).__name__} {e}".lower()
    return "model_not_found" in t or "notfounderror" in t or "decommissioned" in t


def _invoke(fn, est: int):
    """Pace, call, and on a 429 wait for the 'try again in Xs' hint (max 3 times)."""
    for attempt in range(4):
        PACER.acquire(est)
        try:
            return fn()
        except Exception as e:
            t = str(e).lower()
            if attempt < 3 and ("rate_limit" in t or "429" in t or "rate limit" in t):
                m = re.search(r"try again in ([\d.]+)(ms|s)", t)
                wait = (float(m.group(1)) / (1000 if m.group(2) == "ms" else 1)) + 1 if m else 8 * (attempt + 1)
                time.sleep(min(wait, 30))
                continue
            raise


# ---------------- mock mode (deterministic, offline; used by CI and when no key is configured) ----------------
def _mock_structured(schema: type[BaseModel], user: str) -> BaseModel:
    from . import rules
    name = schema.__name__
    if name == "DocInfo":
        text = user.split("DOCUMENT:\n", 1)[-1]
        low = text.lower()
        amt = lambda label: next((rules.money(m.group(1)) for m in re.finditer(label + r"[^$\n]*\$\s?([\d,]+\.\d{2})", text, re.IGNORECASE)), None)
        codes = rules.parse_denials(text)
        return schema(doc_type="denial" if codes or "denied" in low else "bill", payer=(re.search(r"(?i)payer:\s*(.+)", text) or [None, ""])[1].strip(),
                      provider=(re.search(r"(?i)provider:\s*(.+)", text) or [None, ""])[1].strip(), date_of_service=(re.search(r"(?i)date of service:\s*([\d/]+)", text) or [None, ""])[1],
                      total_billed=amt("total charges"), plan_paid=amt("plan paid"), patient_responsibility=amt("patient responsibility"), allowed_amount=amt("allowed"),
                      denial_codes=codes, denial_reason=(re.search(r"(?i)reason:\s*(.+)", text) or [None, ""])[1].strip(), is_emergency="emergency" in low,
                      network_status="out" if re.search(r"out[- ]of[- ]network", low) else ("in" if "in-network" in low else "unknown"), lines=rules.parse_lines(text))
    if name == "Letter":
        facts = json.loads(user.split("FACTS_JSON: ", 1)[1].split("\n", 1)[0])
        ks = re.findall(r"^\[(K\d+)\]", user, re.MULTILINE)
        cite = "".join(f"[{k}]" for k in ks[:2])
        pts = " ".join(f"{f['title']}: {f['detail']}" for f in facts.get("findings", [])[:4])
        codes = ", ".join(d["code"] for d in facts.get("denials", []))
        body = (f"I am writing about the claim for services on {facts.get('date_of_service') or '[DATE OF SERVICE]'}. "
                + (f"The claim was denied with code(s) {codes}. I request reconsideration. " if facts["kind"] == "appeal" and codes else "")
                + f"{pts} {cite} I request a written response, the supporting documentation, and a corrected itemized statement. "
                + "Please confirm in writing that collection activity is on hold while this is reviewed.")
        return schema(subject="Request for review of claim", body=body, requests=["Provide an itemized statement and the claim file", "Reprocess or correct the claim"])
    raise ValueError(f"no mock for {name}")


def structured(role: str, system: str, user: str, schema: type[BaseModel], meter: Meter, config: dict | None = None, attempts: int = 2) -> BaseModel:
    """Schema-validated output with a repair loop. Nothing is cached: prompts may contain (redacted) health information."""
    s = settings()
    model = s.cheap_model if role == "cheap" else s.strong_model
    if mock_llm():
        out = _mock_structured(schema, user)
        meter.charge("mock", len(user) // 4, 80)
    else:
        from langchain_core.messages import HumanMessage, SystemMessage
        spec = json.dumps(schema.model_json_schema(), separators=(",", ":"))
        sysmsg = f"{system}\n\nRespond with ONLY one JSON object that validates against this JSON Schema (escape any double quotes inside strings):\n{spec}"
        msgs = [SystemMessage(content=sysmsg), HumanMessage(content=user)]
        use, out, last_err = model, None, None
        for _ in range(attempts + 1):
            try:
                r = _invoke(lambda m=use, ms=msgs: _chat(m, json_mode=True).invoke(ms, config=config), _est(sysmsg, user))
            except Exception as e:
                t = str(e).lower()
                if use != s.strong_model and _is_missing_model(e):
                    use = s.strong_model
                    continue
                if "json_validate_failed" in t or "failed to generate json" in t or "tool_use_failed" in t:
                    last_err = "model produced malformed JSON"
                    msgs.append(HumanMessage(content="Your last output was not valid JSON. Return one valid JSON object only, with escaped quotes."))
                    continue
                raise
            um = r.usage_metadata or {}
            meter.charge(use, um.get("input_tokens", 0), um.get("output_tokens", 0))
            try:
                txt = r.content.strip()
                txt = txt[txt.index("{"): txt.rindex("}") + 1]
                out = schema.model_validate_json(txt)
                break
            except Exception as e:
                last_err = str(e)[:300]
                msgs += [r, HumanMessage(content=f"That failed validation: {last_err}. Return corrected JSON only.")]
        if out is None:
            raise ValueError(f"structured output failed: {last_err}")
    return out
