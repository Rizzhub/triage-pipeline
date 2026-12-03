"""
triage.py - deterministic lead routing (no LLM involved).

Takes the output of extractor.extract_data (extracted_jsons) and
enrichment.enrich_content (enrich_content), and decides a final status plus a
human-readable routing_reason for every lead.

Statuses (from the assignment spec):
  REJECTED        intent is SPAM, or there is nothing actionable at all
  AUTO_QUALIFIED  intent SALES/PARTNERSHIP, confidence >= 0.75, an email is
                  present, and (a valid non-free business email OR a live
                  company website) was verified
  NEEDS_REVIEW    everything else; the reason lists every blocker found

Usage:
    from triage import triage
    results = triage(extracted_jsons, enrich_content_json)
"""

from __future__ import annotations

from typing import Any

REJECTED = "REJECTED"
AUTO_QUALIFIED = "AUTO_QUALIFIED"
NEEDS_REVIEW = "NEEDS_REVIEW"

CONFIDENCE_THRESHOLD = 0.75
QUALIFYING_INTENTS = {"SALES", "PARTNERSHIP"}
IDENTITY_FIELDS = ("contact_name", "email", "company_name", "company_domain")


def _confidence(extracted: dict[str, Any]) -> float:
    try:
        return float(extracted.get("confidence_score") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def triage_lead(
    extracted: dict[str, Any], enrichment: dict[str, Any] | None
) -> tuple[str, str]:
    """Return (status, routing_reason) for one lead."""
    intent = extracted.get("intent") or "UNKNOWN"
    confidence = _confidence(extracted)
    email = extracted.get("email")
    enr = enrichment or {}

    # ---- Rule 1: REJECTED -------------------------------------------------
    if intent == "SPAM":
        return REJECTED, "Rejected: classified as SPAM."

    if intent == "UNKNOWN" and not any(extracted.get(f) for f in IDENTITY_FIELDS):
        return REJECTED, (
            "Rejected: no actionable business request - intent is unknown and no "
            "contact name, email, company or domain could be extracted."
        )

    # ---- Rule 2: AUTO_QUALIFIED requires every condition ------------------
    blockers: list[str] = []

    if intent == "SUPPORT":
        blockers.append("intent is SUPPORT (support requests always go to a human)")
    elif intent not in QUALIFYING_INTENTS:
        blockers.append("intent could not be determined (UNKNOWN)")

    if confidence < CONFIDENCE_THRESHOLD:
        blockers.append(
            f"confidence {confidence:.2f} is below the {CONFIDENCE_THRESHOLD:.2f} threshold"
        )

    if not email:
        blockers.append("no contact email was provided")

    if not enrichment:
        blockers.append("enrichment results are missing")

    business_email_ok = bool(
        email and enr.get("domain_valid") and not enr.get("is_free_email")
    )
    website_ok = bool(enr.get("website_live"))

    if enrichment and not (business_email_ok or website_ok):
        if enr.get("is_free_email"):
            domain = email.rsplit("@", 1)[-1] if email else "free provider"
            blockers.append(
                f"email is on a free provider ({domain}) and no live company website was verified"
            )
        else:
            errors = enr.get("enrichment_errors") or []
            detail = f" (first error: {errors[0]})" if errors else ""
            blockers.append(
                f"neither a valid business email nor a live company website could be verified{detail}"
            )

    if not blockers:
        if business_email_ok:
            domain = email.rsplit("@", 1)[-1]
            proof = f"valid non-free business email domain ({domain})"
        else:
            proof = f"live company website (HTTP {enr.get('website_status_code')})"
        return AUTO_QUALIFIED, (
            f"Auto-qualified: {intent} intent, confidence {confidence:.2f}, "
            f"contact email present, verified via {proof}."
        )

    # ---- Rule 3: everything else ------------------------------------------
    return NEEDS_REVIEW, "Needs review: " + "; ".join(blockers) + "."


def triage(
    extracted_jsons: list[dict[str, Any]],
    enrich_content_json: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """
    Route every lead. `enrich_content_json` is the list returned by
    enrichment.enrich_content (items shaped {"external_id", "enrichment"});
    plain enrichment dicts are accepted too. Lists are paired by position and
    must be the same length.
    """
    if len(extracted_jsons) != len(enrich_content_json):
        raise ValueError(
            f"extracted ({len(extracted_jsons)}) and enrichment "
            f"({len(enrich_content_json)}) lists must be the same length"
        )

    results: list[dict[str, Any]] = []
    for lead, enr_item in zip(extracted_jsons, enrich_content_json):
        enrichment = (
            enr_item.get("enrichment") if isinstance(enr_item, dict) and "enrichment" in enr_item
            else enr_item
        )
        status, reason = triage_lead(lead, enrichment)

        extracted_clean = dict(lead)
        external_id = extracted_clean.pop("external_id", None)
        operation_time = extracted_clean.pop("operation_time", None)

        results.append(
            {
                "lead_id": external_id,
                "operation_time": operation_time,
                "status": status,
                "routing_reason": reason,
                "extracted": extracted_clean,
                "enrichment": enrichment,
            }
        )
    return results