from datetime import datetime
import json
import os
from typing import Any, Literal

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from zoneinfo import ZoneInfo
IST = ZoneInfo("Asia/Kolkata")

load_dotenv()
api_key = os.getenv("GEMINI_API_KEY")
client = genai.Client(api_key=api_key)

ALLOWED_SOURCES = ["email", "form", "dm", "transcript"]
IntentType = Literal["SALES", "PARTNERSHIP", "SUPPORT", "SPAM", "UNKNOWN"]
UrgencyType = Literal["HIGH", "MEDIUM", "LOW"]

CHECKABLE_FIELDS = (
    "contact_name",
    "email",
    "company_name",
    "company_domain",
    "budget",
)


class DataItem(BaseModel):
    source: str | None = None
    raw_text: str | None = None
    external_id: str | None = None


class ExtractedLead(BaseModel):
    model_config = ConfigDict(extra="allow")

    external_id: str | None = None
    operation_time: str = Field(
        default_factory=lambda: datetime.now(IST).strftime("%d/%m/%y %H:%M:%S %Z")
    )
    contact_name: str | None = None
    email: str | None = None
    company_name: str | None = None
    company_domain: str | None = None
    intent: IntentType = "UNKNOWN"
    urgency: UrgencyType = "LOW"
    budget: str | None = None
    summary: str = ""
    confidence_score: float = Field(default=0.0, ge=0.0, le=1.0)
    missing_fields: list[str] = Field(default_factory=list)

    @field_validator(
        "external_id",
        "contact_name",
        "email",
        "company_name",
        "company_domain",
        "budget",
        mode="before",
    )
    @classmethod
    def clean_nullable_strings(cls, val: Any) -> str | None:
        if val is None:
            return None
        if isinstance(val, (int, float)):
            val = str(val)
        if isinstance(val, str):
            cleaned = val.strip()
            if not cleaned or cleaned.lower() in {"null", "none", "n/a", "na", "unknown"}:
                return None
            return cleaned
        return None

    @field_validator("intent", mode="before")
    @classmethod
    def normalize_intent(cls, val: Any) -> str:
        if not isinstance(val, str):
            return "UNKNOWN"
        normalized = val.strip().upper()
        mapping = {
            "SALES": "SALES",
            "SALE": "SALES",
            "PARTNERSHIP": "PARTNERSHIP",
            "PARTNER": "PARTNERSHIP",
            "SUPPORT": "SUPPORT",
            "SPAM": "SPAM",
            "UNKNOWN": "UNKNOWN",
        }
        return mapping.get(normalized, "UNKNOWN")

    @field_validator("urgency", mode="before")
    @classmethod
    def normalize_urgency(cls, val: Any) -> str:
        if not isinstance(val, str):
            return "LOW"
        normalized = val.strip().upper()
        if normalized in {"HIGH", "URGENT", "ASAP"}:
            return "HIGH"
        if normalized in {"MED", "MEDIUM", "MODERATE"}:
            return "MEDIUM"
        return "LOW"

    @field_validator("confidence_score", mode="before")
    @classmethod
    def normalize_confidence(cls, val: Any) -> float:
        if val is None:
            return 0.0
        try:
            score = float(val)
        except (TypeError, ValueError):
            return 0.0
        if 1.0 < score <= 100.0:
            score = score / 100.0
        return max(0.0, min(1.0, score))

    @field_validator("summary", mode="before")
    @classmethod
    def normalize_summary(cls, val: Any) -> str:
        if val is None:
            return ""
        if isinstance(val, list):
            return " ".join(str(part).strip() for part in val if str(part).strip())
        return str(val).strip()

    @model_validator(mode="after")
    def populate_missing_fields(self) -> "ExtractedLead":
        self.missing_fields = [
            field for field in CHECKABLE_FIELDS if getattr(self, field) is None
        ]
        return self


def validate_items(
    content: list[DataItem],
) -> tuple[list[DataItem], list[dict[str, Any]]]:
    """
    Validates the full list of DataItem objects.
    Drops invalid items and records a status message for each dropped item.
    Returns: (valid_items, statuses)
    """
    valid_items: list[DataItem] = []
    statuses: list[dict[str, Any]] = []

    for idx, item in enumerate(content):
        reasons: list[str] = []

        if item.source not in ALLOWED_SOURCES:
            reasons.append(f"Invalid source '{item.source}' (expected one of {ALLOWED_SOURCES})")

        if not isinstance(item.raw_text, str) or not item.raw_text.strip():
            reasons.append("Missing or empty raw_text")

        if reasons:
            statuses.append(
                {
                    "index": idx,
                    "external_id": item.external_id,
                    "status": "DROPPED",
                    "reason": "; ".join(reasons),
                }
            )
            continue

        valid_items.append(item)
        statuses.append(
            {
                "index": idx,
                "external_id": item.external_id,
                "status": "PASSED",
                "reason": "",
            }
        )

    return valid_items, statuses


def _is_uninterpreted(record: dict[str, Any]) -> bool:
    """
    Detects whether Gemini failed to meaningfully interpret a lead item.
    """
    if not isinstance(record, dict) or len(record) == 0:
        return True

    key_fields = ("contact_name", "company_name", "company_domain", "email", "intent", "summary")
    present_values = [
        record.get(k)
        for k in key_fields
        if record.get(k) not in (None, "", "null", "unknown", "UNKNOWN")
    ]
    return len(present_values) == 0


def _order_record_with_time(record: dict[str, Any]) -> dict[str, Any]:
    """Places `operation_time` immediately before `contact_name`."""
    ordered: dict[str, Any] = {}
    op_time = record.get("operation_time")

    if record.get("external_id") is not None:
        ordered["external_id"] = record["external_id"]

    for key, value in record.items():
        if key in ("external_id", "operation_time"):
            continue
        if key == "contact_name" and op_time is not None:
            ordered["operation_time"] = op_time
        ordered[key] = value

    if op_time is not None and "operation_time" not in ordered:
        ordered["operation_time"] = op_time

    return ordered


def _parse_json_list(raw_text: str) -> list[Any] | None:
    text = raw_text.strip()
    start_idx = text.find("[")
    end_idx = text.rfind("]")

    if start_idx != -1 and end_idx != -1 and end_idx >= start_idx:
        try:
            parsed = json.loads(text[start_idx : end_idx + 1])
            if isinstance(parsed, list):
                return parsed
        except json.JSONDecodeError:
            pass

    try:
        parsed_obj = json.loads(text)
        if isinstance(parsed_obj, list):
            return parsed_obj
        if isinstance(parsed_obj, dict):
            for val in parsed_obj.values():
                if isinstance(val, list):
                    return val
            return [parsed_obj]
    except json.JSONDecodeError:
        return None

    return None


def extract_data(
    content: list[DataItem],
) -> tuple[list[dict[str, Any]], list[DataItem], list[dict[str, Any]]]:
    """
    1. Validates full list and drops malformed items with status messages.
    2. Sends valid items to Gemini with strict JSON output mode.
    3. Validates each item with Pydantic (`ExtractedLead`), dropping invalid JSONs,
       computing `missing_fields` from `None` values, setting `operation_time`
       (`dd/mm/yy HH:MM:SS`) right before `contact_name`, and queuing failed items
       in `to_be_reran`.
    Returns: (extracted_jsons, to_be_reran, statuses)
    """
    valid_items, statuses = validate_items(content)
    to_be_reran: list[DataItem] = []

    if not valid_items:
        return [], [], statuses

    demand = (
        "Extract from each input message into a JSON array of objects in the exact same order. "
        "Do not reply with questions, explanations, or markdown outside the JSON array.\n\n"
        "Use these exact keys for every object:\n"
        '- "contact_name": string or null\n'
        '- "email": string or null\n'
        '- "company_name": string or null\n'
        '- "company_domain": string or null (company website hostname like "acmelogistics.io"; '
        "never a free email provider like gmail.com, yahoo.com, or outlook.com)\n"
        '- "intent": "SALES" | "PARTNERSHIP" | "SUPPORT" | "SPAM" | "UNKNOWN"\n'
        '- "urgency": "HIGH" | "MEDIUM" | "LOW"\n'
        '- "budget": string or null (e.g. "$8k", or null if not stated)\n'
        '- "summary": string (1-2 short sentences describing the lead\'s purpose/request)\n'
        '- "confidence_score": number between 0.0 and 1.0\n'
        '- "missing_fields": array of strings listing any of ["contact_name", "email", '
        '"company_name", "company_domain", "budget"] that are null\n\n'
        "Do not invent or assume missing information; use null when absent."
    )

    serialized_input = [item.model_dump() for item in valid_items]
    prompt = f"{json.dumps(serialized_input, ensure_ascii=False)}\n\n{demand}"

    model_name = os.getenv("GEMINI_MODEL") or "gemini-2.5-flash"
    response = client.models.generate_content(
        model=model_name,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.1,
        ),
    )

    if not response.text:
        for st in statuses:
            if st["status"] == "PASSED":
                st["status"] = "TO_BE_RERAN"
                st["reason"] = "Empty response from Gemini"
        return [], list(valid_items), statuses

    parsed = _parse_json_list(response.text)
    if parsed is None:
        for st in statuses:
            if st["status"] == "PASSED":
                st["status"] = "TO_BE_RERAN"
                st["reason"] = "Malformed JSON response from Gemini"
        return [], list(valid_items), statuses

    operation_time = datetime.now().strftime("%d/%m/%y %H:%M:%S")
    extracted_jsons: list[dict[str, Any]] = []

    for idx, item in enumerate(valid_items):
        if idx >= len(parsed) or not isinstance(parsed[idx], dict) or _is_uninterpreted(parsed[idx]):
            to_be_reran.append(item)
            for st in statuses:
                if st["index"] == idx and st["status"] == "PASSED":
                    st["status"] = "TO_BE_RERAN"
                    st["reason"] = "Missing or uninterpreted JSON from Gemini"
            continue

        candidate = dict(parsed[idx])
        candidate["operation_time"] = operation_time
        if item.external_id and not candidate.get("external_id"):
            candidate["external_id"] = item.external_id

        try:
            validated = ExtractedLead.model_validate(candidate)
        except ValidationError as exc:
            # Drop invalid JSON record and queue item for rerun
            to_be_reran.append(item)
            for st in statuses:
                if st["index"] == idx and st["status"] == "PASSED":
                    st["status"] = "TO_BE_RERAN"
                    st["reason"] = f"Pydantic validation error: {exc.errors()[0].get('msg', 'invalid')}"
            continue

        dumped = validated.model_dump()
        dumped["missing_fields"] = [
            field for field in CHECKABLE_FIELDS if dumped.get(field) is None
        ]
        extracted_jsons.append(_order_record_with_time(dumped))

    return extracted_jsons, to_be_reran, statuses