"""Send the pack from the user's OWN mailbox (Gmail or Outlook) after they approve it.
Privacy design: send-only scope, no refresh token, nothing written to disk. The access token lives in process memory for at most
10 minutes between the OAuth redirect (a new browser tab) and the original tab claiming it, then in that user's session only."""
from __future__ import annotations

import base64
import json
import secrets
import threading
import time
import urllib.parse
import urllib.request
from email.message import EmailMessage

from .delivery import EMAIL_RE

DOCX = ("application", "vnd.openxmlformats-officedocument.wordprocessingml.document")
PROVIDERS = {
    "google": {"label": "Gmail", "auth": "https://accounts.google.com/o/oauth2/v2/auth", "token": "https://oauth2.googleapis.com/token",
               "scope": "openid email https://www.googleapis.com/auth/gmail.send", "extra": {"prompt": "select_account"}},
    "microsoft": {"label": "Outlook / Microsoft 365", "auth": "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
                  "token": "https://login.microsoftonline.com/common/oauth2/v2.0/token", "scope": "openid email Mail.Send", "extra": {"prompt": "select_account"}},
}
_PENDING: dict[str, dict] = {}
_LOCK = threading.Lock()
TTL = 600


def configured(secrets_: dict | None, provider: str) -> bool:
    k = "GOOGLE" if provider == "google" else "MS"
    return bool((secrets_ or {}).get(f"{k}_CLIENT_ID") and (secrets_ or {}).get(f"{k}_CLIENT_SECRET"))


def _creds(secrets_: dict, provider: str) -> tuple[str, str]:
    k = "GOOGLE" if provider == "google" else "MS"
    return secrets_[f"{k}_CLIENT_ID"], secrets_[f"{k}_CLIENT_SECRET"]


def redirect_uri(secrets_: dict) -> str:
    return (secrets_.get("APP_URL") or "https://billfighter.streamlit.app/").rstrip("/") + "/"


def _gc() -> None:
    now = time.time()
    for s in [s for s, v in _PENDING.items() if now - v["t"] > TTL]:
        _PENDING.pop(s, None)


def start(provider: str, secrets_: dict) -> tuple[str, str]:
    """Register a pending login and return the provider's consent URL."""
    state = provider[0] + "." + secrets.token_urlsafe(32)
    with _LOCK:
        _gc()
        _PENDING[state] = {"t": time.time(), "token": None}
    cid, _ = _creds(secrets_, provider)
    p = PROVIDERS[provider]
    q = {"client_id": cid, "redirect_uri": redirect_uri(secrets_), "response_type": "code", "scope": p["scope"], "state": state, **p["extra"]}
    return p["auth"] + "?" + urllib.parse.urlencode(q), state


def _post(url: str, data: dict, headers: dict | None = None, js: bool = False, http=None) -> dict:
    if http:
        return http(url, data, headers or {})
    body = json.dumps(data).encode() if js else urllib.parse.urlencode(data).encode()
    h = {"Content-Type": "application/json" if js else "application/x-www-form-urlencoded", "User-Agent": "billfighter/1.0", **(headers or {})}
    with urllib.request.urlopen(urllib.request.Request(url, body, h), timeout=30) as r:
        raw = r.read()
    return json.loads(raw) if raw else {}


def _email_from_id_token(tok: str) -> str:
    try:
        pay = tok.split(".")[1]
        d = json.loads(base64.urlsafe_b64decode(pay + "=" * (-len(pay) % 4)))
        return d.get("email") or d.get("preferred_username") or ""
    except Exception:  # noqa: BLE001
        return ""


def handle_callback(code: str, state: str, secrets_: dict, http=None) -> str:
    """Runs in the tab Google redirected to. Returns the connected email."""
    with _LOCK:
        known = state in _PENDING
    if not known:
        raise ValueError("This sign-in link expired. Start again from the original tab.")
    provider = "google" if state.startswith("g.") else "microsoft"
    cid, sec = _creds(secrets_, provider)
    tok = _post(PROVIDERS[provider]["token"], {"code": code, "client_id": cid, "client_secret": sec, "redirect_uri": redirect_uri(secrets_), "grant_type": "authorization_code"}, http=http)
    email = _email_from_id_token(tok.get("id_token", ""))
    with _LOCK:
        _PENDING[state].update(token={"provider": provider, "access_token": tok["access_token"], "email": email, "exp": time.time() + int(tok.get("expires_in", 3000))})
    return email


def claim(state: str) -> dict | None:
    """The original tab collects the token once. It is removed from the shared store immediately."""
    with _LOCK:
        v = _PENDING.get(state)
        if v and v["token"]:
            _PENDING.pop(state, None)
            return v["token"]
    return None


def build_message(sender: str, to: str, subject: str, body: str, files: dict[str, bytes]) -> EmailMessage:
    if not EMAIL_RE.match(to or ""):
        raise ValueError("Enter a valid recipient email address.")
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = sender, to, subject
    m.set_content(body)
    for n, d in files.items():
        m.add_attachment(d, maintype=DOCX[0], subtype=DOCX[1], filename=n)
    return m


def send(token: dict, to: str, subject: str, body: str, files: dict[str, bytes], http=None) -> None:
    if time.time() > token["exp"]:
        raise PermissionError("Your email connection expired. Connect again.")
    auth = {"Authorization": f"Bearer {token['access_token']}"}
    if token["provider"] == "google":
        m = build_message(token["email"], to, subject, body, files)
        raw = base64.urlsafe_b64encode(m.as_bytes()).decode()
        _post("https://gmail.googleapis.com/gmail/v1/users/me/messages/send", {"raw": raw}, auth, js=True, http=http)
    else:
        if not EMAIL_RE.match(to or ""):
            raise ValueError("Enter a valid recipient email address.")
        msg = {"subject": subject, "body": {"contentType": "Text", "content": body}, "toRecipients": [{"emailAddress": {"address": to}}],
               "attachments": [{"@odata.type": "#microsoft.graph.fileAttachment", "name": n, "contentType": DOCX[0] + "/" + DOCX[1], "contentBytes": base64.b64encode(d).decode()} for n, d in files.items()]}
        _post("https://graph.microsoft.com/v1.0/me/sendMail", {"message": msg, "saveToSentItems": True}, auth, js=True, http=http)
