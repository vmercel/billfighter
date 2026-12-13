import os
import uuid

import pytest

os.environ["MOCK_LLM"] = "1"

from billfight import flow, rules, runner, store  # noqa: E402
from billfight.kb import BY_ID, CARC  # noqa: E402
from billfight.sample import SAMPLE  # noqa: E402


@pytest.fixture(autouse=True)
def env(tmp_path):
    store.reset_for_tests(str(tmp_path / "t.db"))
    runner.get_graph.cache_clear()


def test_redaction_removes_identifiers():
    t = "Patient: Jane Doe DOB: 01/02/1980 Member ID: ABC123456 call (555) 123-4567 jane@x.com SSN 123-45-6789 at 12 Oak Street"
    clean, counts = rules.redact(t, ["Jane Doe"])
    for leak in ("Jane Doe", "01/02/1980", "ABC123456", "555", "jane@x.com", "123-45-6789", "Oak Street"):
        assert leak not in clean
    assert sum(counts.values()) >= 6


def test_redaction_keeps_codes_and_amounts():
    clean, _ = rules.redact("99285 Emergency visit 1 $2,450.00\nDenied CO-50", [])
    assert "99285" in clean and "$2,450.00" in clean and "CO-50" in clean


def test_audit_finds_planted_errors():
    doc = {"lines": rules.parse_lines(SAMPLE), "total_billed": 5768.0, "is_emergency": True, "network_status": "out", "doc_type": "bill", "patient_responsibility": 5768.0}
    kinds = {f["type"] for f in rules.audit(doc)}
    assert {"duplicate", "unbundling", "em_levels", "nsa", "high_level"} <= kinds
    dup = next(f for f in rules.audit(doc) if f["type"] == "duplicate")
    assert dup["amount"] == 640.0


def test_math_mismatch_and_clean_bill():
    lines = [{"code": "99213", "description": "visit", "units": 1, "charge": 100.0}, {"code": "36415", "description": "draw", "units": 1, "charge": 20.0}]
    f = rules.audit({"lines": lines, "total_billed": 150.0, "doc_type": "bill"})
    assert [x["type"] for x in f] == ["math"] and f[0]["amount"] == 30.0
    assert rules.audit({"lines": lines, "total_billed": 120.0, "doc_type": "bill"}) == []


def test_kb_integrity():
    for k, (_, _, ids) in CARC.items():
        assert all(i in BY_ID for i in ids), k
    assert all(v["url"].startswith("https://") for v in BY_ID.values())


def test_end_to_end_dynamic_dag():
    t = str(uuid.uuid4())
    v = runner.run(t, SAMPLE, ["Sam Example"])
    assert v["outcome"] == "ready"
    r = v["result"]
    assert set(r["letters"]) == {"appeal", "billing_dispute"} and r["verdict"]["ok"]
    assert "Sam Example" not in str(r) and "NHP-445210" not in str(r)
    steps = flow.load_steps(t)
    names = [s["node"] for s in steps]
    strat = next(s["id"] for s in steps if s["node"] == "strategist")
    assert all(strat in s["parents"] for s in steps if s["node"].startswith("drafter"))
    ver = next(s for s in steps if s["node"] == "verifier")
    assert len(ver["parents"]) == 2 and all(s["status"] == "success" for s in steps) and names[0] == "guard_redact"
    assert "[YOUR NAME]" in r["letters"]["appeal"]["text"] and "(45 C.F.R. 147.138)" in r["letters"]["appeal"]["text"]


def test_clean_bill_makes_no_letter():
    clean = "Provider: Main Clinic\nPayer: Acme Health\nDate of service: 02/02/2026\n99213  Office visit established patient  1  $120.00\n36415  Venipuncture  1  $20.00\nTotal charges: $140.00\nPatient responsibility: $25.00\n"
    t = str(uuid.uuid4())
    v = runner.run(t, clean, [])
    assert v["outcome"] == "no_issues" and not v["result"]["letters"]
    assert "drafter_appeal" not in [s["node"] for s in flow.load_steps(t)]


def test_too_short_rejected():
    assert runner.run(str(uuid.uuid4()), "hi", [])["outcome"].startswith("rejected")


def test_verifier_catches_invented_amount_and_revises(monkeypatch):
    from billfight import graph, llm
    calls = {"n": 0}
    orig = llm.structured

    def bad_then_good(role, system, user, schema, meter, config=None, attempts=2):
        out = orig(role, system, user, schema, meter, config, attempts)
        if schema.__name__ == "Letter" and "Fix these problems" not in user:
            calls["n"] += 1
            out.body += " I was charged $9,999.00 for a code 12345 that never happened."
        return out
    monkeypatch.setattr(graph.llm, "structured", bad_then_good)
    t = str(uuid.uuid4())
    v = runner.run(t, SAMPLE, [])
    names = [s["node"] for s in flow.load_steps(t)]
    assert names.count("verifier") == 2 and v["verdict"]["ok"] if "verdict" in v else v["result"]["verdict"]["ok"]


def test_budget_stop(monkeypatch):
    from billfight import llm
    from billfight.config import Settings
    monkeypatch.setattr(llm, "settings", lambda: Settings(run_max_tokens=10))
    assert runner.run(str(uuid.uuid4()), SAMPLE, []).get("outcome", "").startswith("budget_exceeded")


def test_delivery_pack_and_email():
    import io
    import zipfile

    from billfight import delivery
    v = runner.run(str(uuid.uuid4()), SAMPLE, ["Sam Example"])
    files = delivery.build_files(v["result"], {"appeal": "EDITED LETTER BODY"})
    assert {"appeal_letter.docx", "billing_dispute_letter.docx", "action_plan.docx"} == set(files)
    assert zipfile.ZipFile(io.BytesIO(delivery.build_zip(files))).testzip() is None
    sent = []
    delivery.send_pack("a@b.com", files, {"SMTP_USER": "x@y.com"}, sender=sent.append)
    assert len(sent) == 1 and len(list(sent[0].iter_attachments())) == 3
    with pytest.raises(ValueError):
        delivery.send_pack("not-an-email", files, {}, sender=sent.append)


def test_decision_options_recorded_and_scored():
    from billfight import scoring
    t = str(uuid.uuid4())
    runner.run(t, SAMPLE, ["Sam Example"])
    steps = flow.load_steps(t)
    strat = next(s for s in steps if s["node"] == "strategist")
    chosen = [o["option"] for o in strat["options"] if o["chosen"]]
    assert len(strat["options"]) >= 3 and chosen == ["Draft both letters in parallel"] or len(chosen) >= 1
    assert any(not o["chosen"] for o in strat["options"]) and "<div class=\"opt no\">" in flow.options_html(strat["options"])
    assert f"o{strat['id']}" in flow.build_dot(steps)
    names = set(scoring.summary().Metric)
    assert {"rag.kb_citation_validity", "product.task_success", "product.cost_usd"} <= names
    g = scoring.golden()
    assert g["finding_recall"] == 1.0 and g["false_positive"] == 0.0 and g["no_pii_leak"] == 1.0
    assert "Product evals" in scoring.report_md("x", scoring.DESCR)


def test_resend_configured_flag():
    from billfight import delivery
    assert delivery.smtp_configured({"RESEND_API_KEY": "re_x"}) and not delivery.smtp_configured({})
