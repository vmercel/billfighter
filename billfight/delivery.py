"""Build the letter pack (Word files) and optionally email it. Nothing is stored: bytes live in memory only."""
from __future__ import annotations

import io
import os
import re
import smtplib
import zipfile
from email.message import EmailMessage

from docx import Document
from docx.shared import Pt

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[A-Za-z]{2,}$")
MAX_SENDS_PER_SESSION = 3
DISCLAIMER = "BillFighter is an information tool, not legal or medical advice. Fill in every [BRACKET] yourself before sending."


def _docx(title: str, paras: list[str]) -> bytes:
    d = Document()
    d.styles["Normal"].font.name = "Calibri"
    d.styles["Normal"].font.size = Pt(11)
    if title:
        d.add_heading(title, level=1)
    for p in paras:
        d.add_paragraph(p)
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def build_files(result: dict, letters: dict[str, str] | None = None) -> dict[str, bytes]:
    """letters: optional user-edited texts keyed like result['letters']."""
    files: dict[str, bytes] = {}
    for k, let in result["letters"].items():
        text = (letters or {}).get(k) or let["text"]
        files[f"{k}_letter.docx"] = _docx("", text.split("\n"))
    plan = ["WHAT WE FOUND"]
    plan += [f"- {f['title']}" + (f" (${f['amount']:,.2f})" if f.get("amount") else "") + f": {f['detail']}" for f in result["findings"]] or ["- No billing rule was triggered."]
    plan += [f"- Denial {d['code']}: {d['meaning']}. {d['strategy']}" for d in result["denials"]]
    plan += ["", "NEXT STEPS"] + [f"{i}. {c['step']} ({c['why']})" for i, c in enumerate(result["checklist"], 1)]
    plan += ["", "PHONE SCRIPT"] + [f"- {x}" for x in result["phone"]]
    plan += ["", "SOURCES"] + [f"- {s['cite']}: {s['title']} {s['url']}" for s in result["sources"]]
    plan += ["", DISCLAIMER]
    files["action_plan.docx"] = _docx("BillFighter action plan", plan)
    return files


def build_zip(files: dict[str, bytes]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for n, data in files.items():
            z.writestr(n, data)
    return b.getvalue()


def smtp_configured(secrets: dict | None = None) -> bool:
    c = _cfg(secrets)
    return bool(c["resend"] or (c["host"] and c["user"] and c["password"]))


def _cfg(secrets: dict | None) -> dict:
    g = lambda k, d="": (secrets or {}).get(k) or os.getenv(k, d)  # noqa: E731
    return {"resend": g("RESEND_API_KEY"), "rfrom": g("RESEND_FROM", "BillFighter <billfighter@mdaics.org>"), "host": g("SMTP_HOST"), "port": int(g("SMTP_PORT", "587")), "user": g("SMTP_USER"), "password": g("SMTP_PASSWORD"), "from": g("SMTP_FROM") or g("SMTP_USER")}


def send_pack(to: str, files: dict[str, bytes], secrets: dict | None = None, sender=None) -> None:
    if not EMAIL_RE.match(to or ""):
        raise ValueError("Enter a valid email address.")
    c = _cfg(secrets)
    msg = EmailMessage()
    msg["Subject"] = "Your BillFighter letter pack"
    msg["From"], msg["To"] = c["from"] or c["rfrom"], to
    msg.set_content("Attached are your draft letters and action plan.\n\nFill in every [BRACKET] with your own details before sending. " + DISCLAIMER + "\n\nThis message was sent once and BillFighter does not keep a copy of your documents or your email address.")
    for n, data in files.items():
        msg.add_attachment(data, maintype="application", subtype="vnd.openxmlformats-officedocument.wordprocessingml.document", filename=n)
    if sender:  # test hook
        sender(msg)
        return
    if c["resend"]:
        import base64
        import json
        import urllib.request
        body = {"from": c["rfrom"], "to": [to], "subject": msg["Subject"], "text": msg.get_body().get_content(),
                "attachments": [{"filename": n, "content": base64.b64encode(d).decode()} for n, d in files.items()]}
        req = urllib.request.Request("https://api.resend.com/emails", json.dumps(body).encode(),
                                     {"Authorization": f"Bearer {c['resend']}", "Content-Type": "application/json", "User-Agent": "billfighter/1.0"})
        urllib.request.urlopen(req, timeout=30).read()
        return
    with smtplib.SMTP(c["host"], c["port"], timeout=30) as s:
        s.starttls()
        s.login(c["user"], c["password"])
        s.send_message(msg)
