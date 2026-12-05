from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from typing import Any
from dotenv import load_dotenv
import psycopg
from psycopg.rows import dict_row

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL", "")

def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_text(raw_text: str) -> str:
    return " ".join((raw_text or "").strip().lower().split())


def _fingerprint(external_id: Any, raw_text: Any) -> str:
    ext_id = str(external_id or "").strip().lower()
    if ext_id:
        return f"ext:{ext_id}"
    digest = hashlib.sha256(_normalize_text(str(raw_text or "")).encode("utf-8")).hexdigest()
    return f"text:{digest}"


def get_connection(db_url: str = DATABASE_URL) -> psycopg.Connection:
    if not db_url:
        raise RuntimeError("DATABASE_URL is not set.")
    return psycopg.connect(db_url, row_factory=dict_row)


def init_db(db_url: str = DATABASE_URL) -> None:
    with get_connection(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS lead_outputs (
                    id BIGSERIAL PRIMARY KEY,
                    external_id TEXT,
                    operation_time TEXT,
                    status TEXT NOT NULL,
                    routing_reason TEXT NOT NULL DEFAULT '',
                    raw_text TEXT NOT NULL DEFAULT '',
                    extracted_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                    enrichment_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
        conn.commit()


def filter_duplicates(
    items: list[dict[str, Any]],
    db_url: str = DATABASE_URL,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    init_db(db_url)
    seen: set[str] = set()
    with get_connection(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT external_id, raw_text FROM lead_outputs;")
            for row in cur.fetchall():
                seen.add(_fingerprint(row.get("external_id"), row.get("raw_text")))

    unique_items: list[dict[str, Any]] = []
    duplicate_items: list[dict[str, Any]] = []
    for item in items:
        fp = _fingerprint(item.get("external_id"), item.get("raw_text"))
        if fp in seen:
            duplicate_items.append(item)
        else:
            seen.add(fp)
            unique_items.append(item)

    return unique_items, duplicate_items


def save_outputs(
    records: list[dict[str, Any]],
    db_url: str = DATABASE_URL,
) -> list[int]:
    init_db(db_url)
    now = _utc_now()
    output_ids: list[int] = []
    with get_connection(db_url) as conn:
        with conn.cursor() as cur:
            for rec in records:
                extracted = rec.get("extracted") if isinstance(rec.get("extracted"), dict) else {}
                enrichment = rec.get("enrichment") if isinstance(rec.get("enrichment"), dict) else {}
                raw_text = str(rec.get("_raw_text", rec.get("raw_text", "")) or "")

                cur.execute(
                    """
                    INSERT INTO lead_outputs (
                        external_id,
                        operation_time,
                        status,
                        routing_reason,
                        raw_text,
                        extracted_json,
                        enrichment_json,
                        updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s)
                    RETURNING id;
                    """,
                    (
                        rec.get("external_id"),
                        rec.get("operation_time"),
                        str(rec.get("status") or "NEEDS_REVIEW").upper(),
                        str(rec.get("routing_reason") or ""),
                        raw_text,
                        json.dumps(extracted),
                        json.dumps(enrichment),
                        now,
                    ),
                )
                row = cur.fetchone()
                if row:
                    output_ids.append(int(row["id"]))
        conn.commit()
    return output_ids


def update_output_record(
    db_id: int,
    status: str,
    routing_reason: str,
    extracted: dict[str, Any],
    db_url: str = DATABASE_URL,
) -> None:
    init_db(db_url)
    with get_connection(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE lead_outputs
                SET status = %s,
                    routing_reason = %s,
                    extracted_json = %s::jsonb,
                    updated_at = %s
                WHERE id = %s;
                """,
                (
                    status.upper(),
                    routing_reason,
                    json.dumps(extracted),
                    _utc_now(),
                    db_id,
                ),
            )
        conn.commit()


def fetch_outputs(db_url: str = DATABASE_URL) -> list[dict[str, Any]]:
    init_db(db_url)
    with get_connection(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    id,
                    external_id,
                    operation_time,
                    status,
                    routing_reason,
                    raw_text,
                    extracted_json,
                    enrichment_json,
                    updated_at
                FROM lead_outputs
                ORDER BY id ASC;
                """
            )
            rows = cur.fetchall()

    records: list[dict[str, Any]] = []
    for r in rows:
        ext_raw = r["extracted_json"]
        enr_raw = r["enrichment_json"]
        extracted = ext_raw if isinstance(ext_raw, dict) else (json.loads(ext_raw) if ext_raw else {})
        enrichment = enr_raw if isinstance(enr_raw, dict) else (json.loads(enr_raw) if enr_raw else {})

        records.append(
            {
                "_uid": r["id"],
                "_db_id": r["id"],
                "_raw_text": r["raw_text"] or "",
                "external_id": r["external_id"],
                "operation_time": r["operation_time"],
                "status": r["status"],
                "routing_reason": r["routing_reason"],
                "extracted": extracted,
                "enrichment": enrichment,
                "updated_at": str(r["updated_at"]),
            }
        )
    return records


def clear_all_records(db_url: str = DATABASE_URL) -> None:
    init_db(db_url)
    with get_connection(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM lead_outputs;")
        conn.commit()