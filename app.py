"""BillFighter: find billing errors and fight insurance denials. Privacy-first multi-agent assistant (not legal or medical advice)."""
import io
import threading
import time
import uuid
from datetime import datetime, timezone

import altair as alt
import pandas as pd
import streamlit as st

from billfight import flow, llm, runner, store
from billfight.config import kill_switch, mock_llm, settings
from billfight.kb import KB
from billfight.sample import SAMPLE

st.set_page_config(page_title="BillFighter", page_icon="🧾", layout="wide")
st.title("🧾 BillFighter")
st.caption("Upload or paste a medical bill, EOB or denial letter. Agents audit it for errors, explain the denial, and draft appeal and dispute letters grounded in real rules.")
def _secrets() -> dict:
    try:
        return dict(st.secrets)
    except Exception:  # noqa: BLE001
        return {}


_qp = st.query_params
if "code" in _qp and "state" in _qp:
    from billfight import mailer
    try:
        who = mailer.handle_callback(_qp["code"], _qp["state"], _secrets())
        st.success(f"Connected{' as ' + who if who else ''}. Close this tab and go back to the BillFighter tab, then click \"I have connected\".")
    except Exception as e:  # noqa: BLE001
        st.error(f"Could not connect: {type(e).__name__}. Go back to the BillFighter tab and try again.")
    st.stop()

if kill_switch():
    st.error("Kill switch is ON. Runs are disabled.")
    st.stop()
if mock_llm():
    st.info("Mock LLM mode (no GROQ_API_KEY): the audit rules are real, the language model is a deterministic stub.")

st.session_state.setdefault("tid", None)
st.session_state.setdefault("result", None)
st.session_state.setdefault("doc_text", "")
tab_main, tab_flow, tab_agents, tab_kb, tab_ops, tab_evals = st.tabs(["Fight my bill", "🧭 Flow", "🤖 Agents", "📖 Rules library", "Ops", "📊 Evals"])


def run_live(tid: str, text: str, names: list[str]) -> None:
    box: dict = {}
    th = threading.Thread(target=lambda: box.update(runner.run(tid, text, names)), daemon=True)
    th.start()
    with st.status("Agents are reviewing your document...", expanded=True) as status:
        ph = st.empty()
        while th.is_alive():
            ph.graphviz_chart(flow.build_dot(flow.load_steps(tid)), width="stretch")
            time.sleep(0.7)
        ph.graphviz_chart(flow.build_dot(flow.load_steps(tid)), width="stretch")
        out = str(box.get("outcome", ""))
        bad = out.startswith(("error", "budget", "rejected", "kill"))
        status.update(label="Could not complete" if bad else "Review complete", state="error" if bad else "complete")
    st.session_state.result = box.get("result")
    if bad:
        st.error(out)


def pick_run(key: str) -> str | None:
    runs = flow.recent_threads(25)
    if not runs:
        st.info("No runs yet.")
        return None
    cur = st.session_state.tid
    labels = {r["tid"]: f"{datetime.fromtimestamp(r['ts'], timezone.utc):%H:%M:%S} UTC · {r['steps']} steps · {r['tid'][:6]}" + ("  (current)" if r["tid"] == cur else "") for r in runs}
    default = cur if cur in labels else runs[0]["tid"]
    if st.session_state.get(key + "_seen") != cur or st.session_state.get(key) not in labels:
        st.session_state[key] = default
        st.session_state[key + "_seen"] = cur
    return st.selectbox("Run", list(labels), format_func=labels.get, key=key)


def _card_ui() -> None:
    from billfight import card as cardmod
    with st.expander("🪪 Add my insurance card (optional)", expanded=False):
        st.caption("The photo is read on the server in memory, never saved, and never sent to an AI model. Fields are filled into your letters locally.")
        img = st.file_uploader("Front of your card (photo or screenshot)", type=["png", "jpg", "jpeg", "webp"], key="card_img")
        if img is not None and st.session_state.get("_card_name") != (img.name, img.size):
            st.session_state["_card_name"] = (img.name, img.size)
            try:
                st.session_state["card"] = cardmod.parse_card(cardmod.ocr_image(img.getvalue()))
                st.session_state["_card_msg"] = "Read your card. Please check every field."
            except Exception as e:  # noqa: BLE001
                st.session_state["card"] = dict.fromkeys(cardmod.FIELDS, "")
                st.session_state["_card_msg"] = f"Could not read the image ({type(e).__name__}). Type the fields in yourself."
        if "card" in st.session_state:
            st.info(st.session_state.get("_card_msg", ""))
            labels = {"payer": "Insurance company", "member_name": "Member name", "member_id": "Member ID", "group": "Group number", "plan": "Plan", "rx_bin": "Rx BIN", "rx_pcn": "Rx PCN", "payer_phone": "Member services phone"}
            for k, lab in labels.items():
                st.session_state["card"][k] = st.text_input(lab, st.session_state["card"].get(k, ""), key=f"card_{k}")
            st.checkbox("Fill these into my letters", key="card_use", value=True)
            if st.button("Remove card details", key="card_clear"):
                for k in ["card", "_card_name", "_card_msg"]:
                    st.session_state.pop(k, None)
                st.rerun()


def _card_for_letters() -> dict:
    return st.session_state.get("card", {}) if st.session_state.get("card_use", True) else {}


def read_upload(f) -> str:
    if f.name.lower().endswith(".pdf"):
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(f.read())).pages)
    return f.read().decode("utf-8", errors="ignore")


def _delivery_ui(r: dict) -> None:
    from billfight import delivery
    edited = {k: st.session_state.get(f"letter_{k}") for k in r["letters"]}
    files = delivery.build_files(r, edited)
    st.subheader("Get your pack")
    c1, c2 = st.columns(2)
    c1.download_button("⬇ Download all (.zip of Word files)", delivery.build_zip(files), file_name="billfighter_pack.zip", key="dl_zip")
    try:
        sec = dict(st.secrets)
    except Exception:  # noqa: BLE001
        sec = {}
    with c2:
        if delivery.smtp_configured(sec):
            to = st.text_input("Email the pack to me", placeholder="you@example.com", key="mail_to")
            if st.button("✉ Send", key="mail_send"):
                n = st.session_state.get("mail_n", 0)
                if n >= delivery.MAX_SENDS_PER_SESSION:
                    st.warning("Email limit reached for this session. Use the download instead.")
                else:
                    try:
                        delivery.send_pack(to, files, sec)
                        st.session_state["mail_n"] = n + 1
                        st.success("Sent. Check your inbox (and spam). Your address is not stored.")
                    except Exception as e:  # noqa: BLE001
                        st.error(f"Could not send: {type(e).__name__}. Use the download instead.")
        else:
            st.caption("One-time email delivery is not configured on this deployment, so use the download.")
    _own_mail_ui(files, r)


def _own_mail_ui(files: dict, r: dict) -> None:
    from billfight import mailer
    sec = _secrets()
    provs = [p for p in mailer.PROVIDERS if mailer.configured(sec, p)]
    st.markdown("#### Send it from my own email (you approve first)")
    if not provs:
        st.caption("Sending from your own mailbox is not configured on this deployment. Use the download or the one-time email above.")
        return
    tok = st.session_state.get("mail_token")
    if not tok:
        st.caption("Connect your mailbox with send-only permission. BillFighter cannot read your mail, and the connection is dropped when you close the tab.")
        cols = st.columns(len(provs) + 1)
        for col, p in zip(cols, provs, strict=False):
            if f"oauth_{p}" not in st.session_state:
                st.session_state[f"oauth_{p}"] = mailer.start(p, sec)
            col.link_button("Connect " + mailer.PROVIDERS[p]["label"], st.session_state[f"oauth_{p}"][0])
        if cols[-1].button("I have connected", key="mail_claim"):
            for p in provs:
                t = mailer.claim(st.session_state[f"oauth_{p}"][1])
                if t:
                    st.session_state["mail_token"] = t
                    st.rerun()
            st.warning("Not connected yet. Finish the sign-in in the other tab, then click again.")
        return
    st.success(f"Connected: sending as {tok['email'] or 'your mailbox'}")
    card = _card_for_letters()
    c1, c2 = st.columns(2)
    to = c1.text_input("To (your insurer's or the provider's billing / appeals email)", key="own_to")
    subj = c2.text_input("Subject", "Billing review request" + (f" (member ID {card['member_id']})" if card.get("member_id") else ""), key="own_subj")
    body = st.text_area("Message", "Hello,\n\nPlease find my letter and supporting action plan attached. Please confirm receipt in writing and tell me the next steps and deadlines.\n\nSincerely,\n" + (card.get("member_name") or "[YOUR NAME]"), height=150, key="own_body")
    pick = st.multiselect("Attachments", list(files), default=[n for n in files if n.endswith("_letter.docx")], key="own_att")
    st.caption("Preview: from " + (tok["email"] or "you") + " to " + (to or "...") + " with " + (", ".join(pick) or "no attachments"))
    ok = st.checkbox("I have read the letters, filled in every [BRACKET], and approve sending this email from my account.", key="own_ok")
    if st.button("✉ Send from my account", disabled=not ok, type="primary", key="own_send"):
        n = st.session_state.get("mail_n", 0)
        if n >= 3:
            st.warning("Email limit reached for this session.")
        else:
            try:
                mailer.send(tok, to, subj, body, {k: files[k] for k in pick})
                st.session_state["mail_n"] = n + 1
                st.success("Sent from your account. It is also in your Sent folder.")
            except Exception as e:  # noqa: BLE001
                st.error(f"Could not send: {type(e).__name__}. {e if isinstance(e, (ValueError, PermissionError)) else 'Reconnect and try again, or use the download.'}")
    if st.button("Disconnect my mailbox", key="mail_off"):
        st.session_state.pop("mail_token", None)
        st.rerun()


def _feedback(tid) -> None:
    if tid and hasattr(st, "feedback"):
        fb = st.feedback("thumbs", key=f"fb_{tid}")
        if fb is not None and st.session_state.get(f"fb_sent_{tid}") != fb:
            from billfight import scoring
            scoring.record(tid, [("product", "user_feedback", float(fb), "thumbs")])
            st.session_state[f"fb_sent_{tid}"] = fb
            st.caption("Thanks, feedback recorded.")


with tab_main:
    st.success("🔒 Privacy: names, SSN, phone, email, birth date, member/claim numbers and street addresses are removed on the server before any AI model sees your text. "
               "Your document and letters are never saved; they disappear when you close the tab. You fill in your personal details in the letters yourself.")
    c1, c2 = st.columns([3, 2])
    with c2:
        up = st.file_uploader("Upload a PDF or text file", type=["pdf", "txt"], help="Scanned images are not supported. Paste the text instead.")
        names = st.text_input("Your name(s), comma separated (so they can be removed)", placeholder="Jane Doe, Jane Q. Doe")
        _card_ui()
        if st.button("Try a synthetic example"):
            st.session_state.doc_text = SAMPLE
            st.rerun()
    with c1:
        if up is not None and st.session_state.get("_up") != up.name:
            st.session_state._up = up.name
            st.session_state.doc_text = read_upload(up)
            if len(st.session_state.doc_text.strip()) < 40:
                st.warning("No text found in the file (scanned PDF?). Please paste the text instead.")
        text = st.text_area("Bill, EOB or denial letter text", key="doc_text", height=280, placeholder="Paste the itemized bill, the EOB, or the denial letter here...")
    if st.button("Review my document", type="primary"):
        st.session_state.tid = tid = str(uuid.uuid4())
        st.session_state.result = None
        run_live(tid, text, [n for n in names.split(",") if n.strip()])
    r = st.session_state.result
    if r:
        s, v = r["summary"], r["verdict"] or {}
        m = st.columns(4)
        m[0].metric("Billed", f"${s['billed']:,.2f}" if s["billed"] else "-")
        m[1].metric("You are being asked to pay", f"${s['patient_responsibility']:,.2f}" if s["patient_responsibility"] is not None else "-")
        m[2].metric("Charges to question", f"${s['potential_errors']:,.2f}", help="Sum of possible duplicate, unbundled or extra-level charges. Possible errors to verify, not guaranteed savings.")
        m[3].metric("Letter checks passed", f"{v.get('passed', 0)}/{v.get('checks', 0)}" if v else "-")
        if not r["letters"]:
            st.success("No clear errors or appealable denial found. See the checklist below.")
        if v and not v.get("ok"):
            st.warning("The verifier still flagged items in a letter. Read it carefully before sending: " + "; ".join(i for p in v["per_letter"].values() for i in p["issues"][:2]))
        if r["redactions"]:
            st.caption("Removed before analysis: " + ", ".join(f"{k} x{n}" for k, n in r["redactions"].items()))
        st.subheader("What the agents found")
        if r["findings"]:
            sev = {"high": "🔴", "med": "🟠", "low": "🟡"}
            for f in r["findings"]:
                with st.expander(f"{sev[f['severity']]} {f['title']}" + (f" · ${f['amount']:,.2f}" if f["amount"] else ""), expanded=f["severity"] == "high"):
                    st.write(f["detail"])
                    st.caption("Basis: " + ", ".join(next(k["cite"] for k in KB if k["id"] == i) for i in f["kb"]))
        else:
            st.write("No billing rule was triggered.")
        for d in r["denials"]:
            with st.expander(f"⛔ Denial code {d['code']}: {d['meaning']}", expanded=True):
                st.write("**What to do:** " + d["strategy"])
                st.caption({"CO": "Contractual: the provider, not you, is normally responsible", "PR": "Patient responsibility", "OA": "Other adjustment", "PI": "Payer initiated"}.get(d["group"], d["group"]))
                st.caption("Basis: " + ", ".join(next(k["cite"] for k in KB if k["id"] == i) for i in d["kb"]))
        if r["letters"]:
            st.subheader("Your letters (edit, fill in the [brackets], then send)")
            from billfight import card as cardmod
            _cd = _card_for_letters()
            _sig = (st.session_state.get("tid"), tuple(sorted(_cd.items())))
            if st.session_state.get("_fillsig") != _sig:
                st.session_state["_fillsig"] = _sig
                for k, let in r["letters"].items():
                    st.session_state[f"letter_{k}"] = cardmod.apply_to_letter(let["text"], _cd)
            tabs = st.tabs([k.replace("_", " ").title() for k in r["letters"]])
            for t, k in zip(tabs, r["letters"], strict=True):
                with t:
                    txt = st.text_area("Letter", height=420, key=f"letter_{k}", label_visibility="collapsed")
                    st.download_button("⬇ Download (.txt)", txt, file_name=f"{k}_letter.txt", key=f"dl_{k}")
        _delivery_ui(r)
        _feedback(st.session_state.get("tid"))
        st.subheader("Next steps")
        for i, c in enumerate(r["checklist"], 1):
            st.markdown(f"**{i}.** {c['step']}  \n<small>{c['why']}</small>", unsafe_allow_html=True)
        with st.expander("📞 Phone script"):
            for line in r["phone"]:
                st.markdown("- " + line)
        with st.expander("📚 Sources for every rule cited"):
            for k in r["sources"]:
                st.markdown(f"**{k['cite']}**: {k['title']}  \n[{k['url']}]({k['url']})")
        st.caption("BillFighter is an information tool, not legal or medical advice. Medicare and Medicaid have separate appeal processes. Check deadlines on your own documents.")

with tab_flow:
    sel = pick_run("flow_run")
    if sel:
        steps = flow.load_steps(sel)
        m = st.columns(4)
        m[0].metric("Steps", len(steps))
        m[1].metric("Completed ✔", sum(s["status"] == "success" for s in steps))
        m[2].metric("Tokens", sum(s["tokens_in"] + s["tokens_out"] for s in steps))
        m[3].metric("Cost", f"${sum(s['cost_usd'] for s in steps):.5f}")
        st.caption("Built from what actually executed. The strategist decides which letters to draft (none, one, or two in parallel) and the verifier can send a letter back for revision. Step records contain no personal data.")
        st.graphviz_chart(flow.build_dot(steps), width="stretch")
        dec = [(i, s_) for i, s_ in enumerate(steps, 1) if s_.get("options")]
        if dec:
            st.subheader("🧠 Decisions: what was on the table")
            st.caption("The system chose the green option. Rejected options are blurred; hover to reveal them and why they were ruled out.")
            for i, s_ in dec:
                with st.expander(f"{i}. {s_['node']} · {s_['summary']}", expanded=True):
                    st.markdown(f"**Why:** {s_['reasoning']}")
                    st.markdown(flow.options_html(s_["options"]), unsafe_allow_html=True)
        for i, s in enumerate(steps, 1):
            with st.expander(f"{flow.EMOJI[s['status']]} {i}. {s['node']} · {s['agent']} · {s['dur_ms']}ms"):
                st.markdown(f"**Why:** {s['reasoning']}")
                st.markdown(f"**Result:** {s['summary']}")
                if s["models"]:
                    st.caption(f"model: {s['models']} · tokens in/out: {s['tokens_in']}/{s['tokens_out']} · cost ${s['cost_usd']:.6f}")
                if s["detail"]:
                    st.json(s["detail"], expanded=False)

with tab_agents:
    sel = pick_run("agents_run")
    if sel:
        steps = flow.load_steps(sel)
        st.dataframe(flow.steps_df(steps), width="stretch", hide_index=True)
        tl = flow.timeline_df(steps)
        if len(tl):
            st.altair_chart(alt.Chart(tl).mark_bar().encode(x=alt.X("start:Q", title="ms since start"), x2="end:Q", y=alt.Y("step:N", sort=None, title=None),
                                                            color=alt.Color("agent:N")).properties(height=max(160, 26 * len(tl))), width="stretch")
    st.subheader("Agent scorecard (last 24h)")
    sc = flow.scorecard()
    st.dataframe(sc, width="stretch", hide_index=True) if len(sc) else st.caption("No data yet.")

with tab_kb:
    st.caption("Every rule the letters can cite lives here with its public source. A letter that cites anything else fails verification.")
    for k in KB:
        with st.expander(f"{k['id']} · {k['title']}"):
            st.write(k["text"])
            st.markdown(f"Source: [{k['cite']}]({k['url']})")

with tab_ops:
    rows = store.query("SELECT ts, outcome, model_calls, tokens, cost_usd, latency_s FROM runs ORDER BY ts DESC LIMIT 200")
    df = pd.DataFrame(rows, columns=["ts", "outcome", "calls", "tokens", "cost_usd", "latency_s"])
    c = st.columns(4)
    c[0].metric("Reviews", len(df))
    c[1].metric("Spend (24h)", f"${llm.daily_spend():.4f} / ${settings().daily_max_usd:.2f}")
    c[2].metric("Letters ready", int((df.outcome == "ready").sum()) if len(df) else 0)
    c[3].metric("Avg latency", f"{df.latency_s.mean():.0f}s" if len(df) else "-")
    if len(df):
        st.dataframe(df.assign(ts=pd.to_datetime(df.ts, unit="s")), width="stretch", hide_index=True)
    st.caption(f"Models: {settings().cheap_model} (extraction), {settings().strong_model} (letters). Run budget ${settings().run_max_usd}, day ${settings().daily_max_usd}.")


with tab_evals:
    from billfight import scoring
    st.markdown("**What is measured.** Every run is scored automatically. *RAG evals* check retrieval and grounding. *Product evals* check whether the product did its job "
                "(success, verifier pass rate, cost, latency, feedback). Scores are saved locally and, when Langfuse keys are set, attached to that run's Langfuse trace.")
    sm = scoring.summary()
    if sm.empty:
        st.info("No scored runs yet. Run the app once and the metrics appear here.")
    else:
        st.dataframe(sm, width="stretch", hide_index=True)
        st.caption("Per-run scores (latest runs)")
        st.dataframe(scoring.per_run(), width="stretch")
        md = scoring.report_md("BillFighter", scoring.DESCR)
        st.download_button("⬇ Download eval report (.md)", md, file_name="eval_report.md", key="dl_eval_report")
        with st.expander("Preview the report, with what each metric means"):
            st.markdown(md)
    if st.button("Run the golden bill set now (offline evals)", key="run_golden"):
        with st.spinner("Running a synthetic bill with planted errors and a clean bill..."):
            st.session_state["golden"] = scoring.golden()
        st.rerun()
    if st.session_state.get("golden"):
        st.success("Golden set: " + ", ".join(f"{k}={v}" for k, v in st.session_state["golden"].items()))
    st.markdown("**In Langfuse:** open *Tracing*, pick a trace, then the *Scores* tab. For the aggregate view use *Scores* in the left menu and filter by name "
                "(`rag.*`, `product.*`" + (", `offline.*`" if True else "") + "). Scores appear a few seconds after the run.")
