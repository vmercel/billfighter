"""Deterministic privacy, parsing and billing-audit rules. No LLM here: these checks are exact and reproducible."""
import re
from itertools import combinations

# ---------------------------------------------------------------- privacy
_PATTERNS = [
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[SSN]"),
    ("email", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"), "[EMAIL]"),
    ("phone", re.compile(r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)"), "[PHONE]"),
    ("dob", re.compile(r"(?i)\b(dob|date of birth|birth date)\b[:\s]*\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"), "[DOB]"),
    ("id", re.compile(r"(?i)\b(member|subscriber|policy|group|claim|account|patient|mrn|acct|id)\b(?: ?(?:id|number|no\.?|#))?\s*[:#]\s*[A-Z0-9][A-Z0-9-]{4,}"), "[ID]"),
    ("address", re.compile(r"\b\d{1,5}\s+(?:[A-Z][a-z]+\s+){1,3}(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|Court|Ct|Way)\b\.?(?:,?\s+[A-Za-z .]+,?\s+[A-Z]{2}\s+\d{5})?"), "[ADDRESS]"),
]


def redact(text: str, names: list[str] | None = None) -> tuple[str, dict]:
    """Remove direct identifiers before any text leaves this process. Returns (clean_text, counts)."""
    counts: dict[str, int] = {}
    for n in sorted([n.strip() for n in (names or []) if len(n.strip()) >= 3], key=len, reverse=True):
        text, c = re.subn(re.escape(n), "[PATIENT]", text, flags=re.IGNORECASE)
        if c:
            counts["name"] = counts.get("name", 0) + c
    for label, rx, repl in _PATTERNS:
        if label == "id":
            text, c = rx.subn(lambda m: m.group(0).split(":")[0].split("#")[0].rstrip() + ": [ID]", text)
        else:
            text, c = rx.subn(repl, text)
        if c:
            counts[label] = c
    return text, counts


def has_identifiers(text: str) -> list[str]:
    return [label for label, rx, _ in _PATTERNS if label in ("ssn", "email", "phone") and rx.search(text)]


# ---------------------------------------------------------------- parsing
MONEY = re.compile(r"\$\s?([\d,]+\.\d{2})")
CODE = re.compile(r"^\s*(\d{5}|[A-Z]\d{4})\b[\s:.-]*(.*)$")
CARC_RX = re.compile(r"\b(CO|PR|OA|PI|CR)[-\s:]?(\d{1,3})\b")


def money(s) -> float | None:
    try:
        return float(str(s).replace("$", "").replace(",", "").strip())
    except Exception:
        return None


def parse_lines(text: str) -> list[dict]:
    """Regex line-item parser used as grounding reference and as fallback when the LLM misses lines."""
    out = []
    for ln in text.splitlines():
        m = CODE.match(ln)
        amounts = MONEY.findall(ln)
        if not (m and amounts):
            continue
        desc = MONEY.sub("", m.group(2))
        u = re.search(r"(?<![\d.$])(\d{1,3})(?![\d.$,])\s*$", desc.strip())
        units = int(u.group(1)) if u else 1
        desc = re.sub(r"\s+", " ", desc[: u.start()] if u else desc).strip(" .:-")
        out.append({"code": m.group(1), "description": desc[:100], "units": units, "charge": money(amounts[-1])})
    return out


def parse_denials(text: str) -> list[str]:
    return sorted({f"{g}-{n}" for g, n in CARC_RX.findall(text)})


# ---------------------------------------------------------------- audit rules
# parent code -> component codes that are normally included in it (possible unbundling; verify against current NCCI edits)
BUNDLES = {
    "80053": {"82947": "glucose", "84132": "potassium", "82565": "creatinine", "84295": "sodium", "82374": "carbon dioxide", "82435": "chloride",
              "82310": "calcium", "84520": "BUN", "84075": "alkaline phosphatase", "84450": "AST", "84460": "ALT", "82040": "albumin", "82247": "bilirubin", "84155": "total protein"},
    "80048": {"82947": "glucose", "84132": "potassium", "82565": "creatinine", "84295": "sodium", "82374": "carbon dioxide", "82435": "chloride", "82310": "calcium", "84520": "BUN"},
    "80061": {"82465": "cholesterol", "83718": "HDL cholesterol", "84478": "triglycerides"},
    "85025": {"85027": "CBC without differential"},
    "93000": {"93005": "ECG tracing only", "93010": "ECG interpretation only"},
    "71046": {"71045": "chest X-ray, single view"},
}
EM_PAIRS = [{"99281", "99282", "99283", "99284", "99285"}, {"99211", "99212", "99213", "99214", "99215"}, {"99202", "99203", "99204", "99205"}]
HIGH_EM = {"99285": "emergency visit, highest level", "99215": "office visit, highest level", "99205": "new patient office visit, highest level"}


def _f(i, kind, sev, title, detail, codes, amount, kb):
    return {"id": f"F{i}", "type": kind, "severity": sev, "title": title, "detail": detail, "codes": codes, "amount": round(amount or 0, 2), "kb": kb}


def audit(doc: dict) -> list[dict]:
    """Billing audit over the extracted, grounded line items. Flags are possible errors to verify, never accusations."""
    lines, F = doc.get("lines") or [], []

    def add(*a):
        F.append(_f(len(F) + 1, *a))

    groups: dict[tuple, list[dict]] = {}
    for ln in lines:
        groups.setdefault((ln["code"], ln["charge"]), []).append(ln)
    for (code, charge), g in groups.items():
        if len(g) > 1 and not any(re.search(r"\b(-?7[67]|mod(ifier)?\s*7[67])\b", x.get("description", ""), re.IGNORECASE) for x in g):
            extra = charge * (len(g) - 1)
            add("duplicate", "high", f"Possible duplicate charge: {code}", f"Code {code} appears {len(g)} times at ${charge:,.2f} each with no repeat-procedure modifier (76/77). "
                f"If it was performed once, ${extra:,.2f} is a duplicate.", [code], extra, ["K6", "K7"])
    present = {ln["code"]: ln for ln in lines}
    for parent, comps in BUNDLES.items():
        if parent in present:
            hit = [c for c in comps if c in present]
            if hit:
                amt = sum(present[c]["charge"] for c in hit)
                add("unbundling", "high", f"Possible unbundling: {', '.join(hit)} billed with {parent}",
                    f"{parent} already includes {', '.join(f'{c} ({comps[c]})' for c in hit)}. Billing them separately may duplicate ${amt:,.2f} of charges.", [parent, *hit], amt, ["K5", "K7"])
    for group in EM_PAIRS:
        hit = [c for c in present if c in group]
        if len(hit) > 1:
            amt = min(present[c]["charge"] for c in hit)
            add("em_levels", "med", f"Multiple visit levels billed together: {', '.join(sorted(hit))}", "Only one level of evaluation-and-management service is normally billed for one encounter. "
                "Ask which level applies and remove the other.", sorted(hit), amt, ["K5", "K7"])
    for c, label in HIGH_EM.items():
        if c in present:
            add("high_level", "low", f"Highest visit level billed: {c}", f"{c} is the {label}. Ask for the documentation that supports this level, since upcoding is a common error.", [c], 0, ["K7"])
    total_lines = sum(ln["charge"] for ln in lines) if lines else None
    tb = doc.get("total_billed")
    if tb and total_lines and abs(total_lines - tb) > 1.0:
        add("math", "high", "Line items do not add up to the stated total", f"Line items sum to ${total_lines:,.2f} but the stated total is ${tb:,.2f} (difference ${abs(total_lines - tb):,.2f}).", [], abs(total_lines - tb), ["K7"])
    if doc.get("is_emergency") and doc.get("network_status") == "out":
        add("nsa", "high", "Emergency care billed at out-of-network cost-sharing", "Emergency services must be covered at in-network cost-sharing and balance billing is prohibited, "
            "even at an out-of-network facility.", [], doc.get("patient_responsibility") or 0, ["K1", "K2"])
    if doc.get("doc_type") in ("bill", "other") and not lines:
        add("itemize", "med", "No itemized charges found", "A summary bill hides errors. Request a fully itemized statement with procedure codes.", [], 0, ["K7"])
    return F


def analyze_denials(doc: dict) -> list[dict]:
    from .kb import CARC
    out = []
    for full in doc.get("denial_codes") or []:
        grp, num = full.split("-")
        meaning, strategy, kb = CARC.get(num, ("Not in the common-code table. Look it up on the X12 code list.", "Ask the payer to explain the code in writing and cite the plan provision.", ["K8"]))
        kb = list(kb)
        if doc.get("is_emergency") and num in ("50", "96", "197", "204", "242", "109") and "K2" not in kb:
            kb += ["K2", "K1"]
        out.append({"code": full, "group": grp, "meaning": meaning, "strategy": strategy, "kb": kb, "patient_owes": grp == "PR"})
    return out


def known_amounts(doc: dict, findings: list[dict]) -> set[float]:
    vals = {ln["charge"] for ln in doc.get("lines", [])}
    for k in ("total_billed", "patient_responsibility", "plan_paid", "allowed_amount"):
        if doc.get(k) is not None:
            vals.add(round(doc[k], 2))
    vals |= {f["amount"] for f in findings if f["amount"]}
    vals.add(round(sum(f["amount"] for f in findings if f["severity"] != "low"), 2))
    return {round(v, 2) for v in vals}


def pair_sums(vals: set[float]) -> set[float]:
    return {round(a + b, 2) for a, b in combinations(sorted(vals), 2)}
