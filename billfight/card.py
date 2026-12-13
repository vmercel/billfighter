"""Insurance card reader. The image is OCR'd on the server in memory and never stored or sent to an AI model.
The extracted fields are shown to the user to confirm, and are only merged into letters locally, after the model has finished."""
from __future__ import annotations

import io
import re

FIELDS = ("payer", "member_name", "member_id", "group", "plan", "rx_bin", "rx_pcn", "payer_phone")
KNOWN_PAYERS = ("Aetna", "Anthem", "Blue Cross", "Blue Shield", "BlueCross", "Cigna", "Humana", "Kaiser", "UnitedHealthcare", "United Healthcare",
                "Oscar", "Molina", "Centene", "Ambetter", "CareFirst", "Highmark", "Medicare", "Medicaid", "Tricare", "Northstar")
_LBL = {
    "member_id": r"(?:member\s*id|subscriber\s*id|member\s*#|id\s*(?:no|number|#)|ID)",
    "group": r"(?:group\s*(?:no|number|#)?|grp\s*#?)",
    "member_name": r"(?:member\s*name|name|subscriber|member)",
    "rx_bin": r"(?:rx\s*bin|bin)",
    "rx_pcn": r"(?:rx\s*pcn|pcn)",
    "plan": r"(?:plan(?:\s*name)?|network)",
}
PHONE_RE = re.compile(r"(?:\+?1[\s.-]?)?\(?\b(\d{3})\)?[\s.-]?(\d{3})[\s.-]?(\d{4})\b")


def ocr_image(data: bytes) -> str:
    """Return raw OCR text, or raise RuntimeError if no OCR engine is available."""
    from PIL import Image, ImageOps
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    img.thumbnail((2200, 2200))
    import numpy as np
    arr = np.array(img)[:, :, ::-1]
    engine = None
    try:
        from rapidocr_onnxruntime import RapidOCR
        engine = RapidOCR()
        res, _ = engine(arr)
        rows = [(b, t) for b, t, _c in (res or [])]
    except ImportError:
        try:
            from rapidocr import RapidOCR as R3
            out = R3()(arr)
            rows = list(zip(out.boxes if out.boxes is not None else [], out.txts or (), strict=False))
        except ImportError as e:
            raise RuntimeError("No OCR engine installed") from e
    # group words into lines by vertical centre
    items = sorted(((sum(p[1] for p in b) / len(b), min(p[0] for p in b), t) for b, t in rows), key=lambda x: x[0])
    lines: list[list[tuple[float, str]]] = []
    last_y = None
    for y, x, t in items:
        if last_y is None or abs(y - last_y) > 14:
            lines.append([])
        lines[-1].append((x, t))
        last_y = y
    return "\n".join("  ".join(t for _x, t in sorted(ln)) for ln in lines)


def _after(label: str, text: str, pat: str) -> str:
    m = re.search(rf"\b{label}\b[ \t]*[:#.\-]?[ \t]*({pat})", text, re.I)
    return m.group(1).strip() if m else ""


def parse_card(text: str) -> dict:
    t = text.replace("\r", "")
    out = dict.fromkeys(FIELDS, "")
    for name in KNOWN_PAYERS:
        if re.search(name, t, re.I):
            out["payer"] = name if name.lower() != "northstar" else "Northstar Health Plan"
            break
    if not out["payer"]:
        first = next((ln.strip() for ln in t.split("\n") if len(ln.strip()) > 3 and not re.search(r"\d{4}", ln)), "")
        out["payer"] = first[:60]
    out["member_id"] = _after(_LBL["member_id"], t, r"[A-Z0-9][A-Z0-9\-]{5,19}")
    if out["member_id"].lower() in {"member", "number", "subscriber"}:
        out["member_id"] = ""
    out["group"] = _after(_LBL["group"], t, r"[A-Z0-9][A-Z0-9\-]{2,14}")
    out["rx_bin"] = _after(_LBL["rx_bin"], t, r"\d{6}")
    out["rx_pcn"] = _after(_LBL["rx_pcn"], t, r"[A-Z0-9]{3,10}")
    out["member_name"] = _after(_LBL["member_name"], t, r"[A-Za-z][A-Za-z.'\-]+(?:[ ]+[A-Za-z][A-Za-z.'\-]+){1,3}")
    out["plan"] = _after(_LBL["plan"], t, r"[A-Za-z0-9][A-Za-z0-9 &\-]{2,40}")
    m = PHONE_RE.search(t)
    if m:
        out["payer_phone"] = f"({m.group(1)}) {m.group(2)}-{m.group(3)}"
    return out


PLACEHOLDERS = {"[YOUR NAME]": "member_name", "[PATIENT NAME]": "member_name", "[MEMBER ID]": "member_id", "[GROUP NUMBER]": "group", "[INSURER NAME]": "payer", "[INSURANCE COMPANY]": "payer", "[PAYER NAME]": "payer"}


def apply_to_letter(text: str, card: dict) -> str:
    """Local fill of placeholders with confirmed card fields. Runs after the model is done, so the model never sees them."""
    for ph, key in PLACEHOLDERS.items():
        if card.get(key):
            text = text.replace(ph, card[key])
    return text
