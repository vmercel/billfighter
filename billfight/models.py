from typing import Literal

from pydantic import BaseModel, Field


class Line(BaseModel):
    code: str = Field(description="CPT/HCPCS code exactly as printed, e.g. 99285")
    description: str = ""
    units: int = 1
    charge: float = Field(description="Charge in dollars for this line as printed")


class DocInfo(BaseModel):
    doc_type: Literal["bill", "eob", "denial", "other"] = "other"
    payer: str = ""
    provider: str = ""
    date_of_service: str = ""
    total_billed: float | None = None
    allowed_amount: float | None = None
    plan_paid: float | None = None
    patient_responsibility: float | None = None
    denial_codes: list[str] = Field(default_factory=list, description="Claim adjustment codes like CO-50 or PR-1 exactly as printed")
    denial_reason: str = ""
    is_emergency: bool = False
    network_status: Literal["in", "out", "unknown"] = "unknown"
    lines: list[Line] = Field(default_factory=list)


class Letter(BaseModel):
    subject: str = Field(max_length=200)
    body: str = Field(description="Plain-text letter body: paragraphs only, no greeting header, no signature. Cite law as [K1], [K3].")
    requests: list[str] = Field(default_factory=list, description="The specific actions requested of the recipient")
