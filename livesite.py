import csv
import io
import os
from typing import Any

import requests
import streamlit as st

st.set_page_config(page_title="Lead Intake & Triage", layout="wide")

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
SOURCE_OPTIONS = ["email", "form", "dm", "transcript"]
REQUIRED_COLUMNS = {"source", "raw_text"}

if "results_table" not in st.session_state:
    st.session_state.results_table = []
if "status_logs" not in st.session_state:
    st.session_state.status_logs = []
if "rerun_queue" not in st.session_state:
    st.session_state.rerun_queue = []


def _to_cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value)
    if isinstance(value, dict):
        return str(value)
    return value


def _flatten_record(record: dict[str, Any], index: int) -> dict[str, Any]:
    row: dict[str, Any] = {
        "item": index,
        "external_id": _to_cell(record.get("external_id")),
        "status": _to_cell(record.get("status")),
        "routing_reason": _to_cell(record.get("routing_reason")),
    }

    for k, v in record.items():
        if k not in ("extracted", "enrichment", "enriched") and k not in row:
            row[k] = _to_cell(v)

    for nested_key in ("extracted", "enrichment", "enriched"):
        sub = record.get(nested_key)
        if isinstance(sub, dict):
            for k, v in sub.items():
                col_name = k if k not in row else f"{nested_key}_{k}"
                row[col_name] = _to_cell(v)

    return row


def _call_ingest(payload: list[dict[str, Any]], timeout: float = 45.0) -> tuple[bool, int | None, Any]:
    url = f"{BACKEND_URL}/ui/ingest"
    try:
        resp = requests.post(url, json=payload, timeout=timeout)
        try:
            data = resp.json()
        except ValueError:
            data = resp.text
        return resp.ok, resp.status_code, data
    except requests.RequestException as exc:
        return False, None, {"error": str(exc)}


def _parse_response(
    data: Any,
    status_code: int | None,
    sent_items: list[dict[str, Any]],
) -> tuple[list[str], list[dict[str, Any]], list[dict[str, Any]]]:
    logs: list[str] = []
    rows: list[dict[str, Any]] = []
    reruns: list[dict[str, Any]] = []

    if isinstance(data, list) and data:
        first = data[0]
        if isinstance(first, dict) and ("statuses" in first or "to_be_reran" in first):
            if isinstance(first.get("to_be_reran"), list):
                reruns = [x for x in first["to_be_reran"] if isinstance(x, dict)]
            statuses = first.get("statuses")
            if isinstance(statuses, list):
                for i, s in enumerate(statuses):
                    if isinstance(s, dict):
                        rid = s.get("external_id") or f"item_{i + 1}"
                        logs.append(f"[HTTP {status_code}] {rid}: {s.get('status', 'UNKNOWN')}")
                    else:
                        logs.append(f"[HTTP {status_code}] item_{i + 1}: {s}")
            for i, item in enumerate(data[1:], start=1):
                if isinstance(item, dict):
                    rows.append(_flatten_record(item, i))
            return logs, rows, reruns

        for i, item in enumerate(data, start=1):
            if isinstance(item, dict):
                rows.append(_flatten_record(item, i))
                rid = item.get("external_id") or f"item_{i}"
                st_val = item.get("status", "PROCESSED")
                reason = item.get("routing_reason") or ""
                logs.append(f"[HTTP {status_code}] {rid}: {st_val}" + (f" - {reason}" if reason else ""))
        return logs, rows, reruns

    if isinstance(data, dict):
        if isinstance(data.get("to_be_reran"), list):
            reruns = [x for x in data["to_be_reran"] if isinstance(x, dict)]

        leads = data.get("leads")
        extracted = data.get("extracted")
        enriched = data.get("enriched")
        enriched_list = enriched if isinstance(enriched, list) else []

        if isinstance(leads, list) and leads:
            for i, lead in enumerate(leads, start=1):
                if isinstance(lead, dict):
                    rows.append(_flatten_record(lead, i))
        elif isinstance(extracted, list) and extracted:
            for i, ext in enumerate(extracted, start=1):
                merged: dict[str, Any] = dict(ext) if isinstance(ext, dict) else {}
                if i - 1 < len(enriched_list) and isinstance(enriched_list[i - 1], dict):
                    merged["enrichment"] = enriched_list[i - 1]
                rows.append(_flatten_record(merged, i))
        elif any(k in data for k in ("extracted", "enrichment", "enriched", "routing_reason", "status")):
            rows.append(_flatten_record(data, 1))

        msg = data.get("detail") or data.get("error") or data.get("status") or "OK"
        logs.append(f"[HTTP {status_code}] {msg}")
        return logs, rows, reruns

    logs.append(f"[HTTP {status_code}] {data}")
    if status_code is None or status_code >= 500:
        reruns = sent_items
    return logs, rows, reruns


def _parse_csv(file_bytes: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    text = file_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise ValueError("CSV file is empty or missing a header row.")

    headers = {h.strip() for h in reader.fieldnames if h}
    missing = REQUIRED_COLUMNS - headers
    if missing:
        raise ValueError(f"Missing required column(s): {', '.join(sorted(missing))}")

    valid_items: list[dict[str, Any]] = []
    skipped_logs: list[str] = []

    for row_num, raw_row in enumerate(reader, start=2):
        cleaned = {
            (k.strip() if k else ""): (v.strip() if isinstance(v, str) else "")
            for k, v in raw_row.items()
            if k is not None
        }
        if not any(cleaned.values()):
            skipped_logs.append(f"[CSV row {row_num}] Skipped blank row.")
            continue

        src = cleaned.get("source", "").lower()
        raw_text = cleaned.get("raw_text", "")
        ext_id = cleaned.get("external_id", "")

        if src not in SOURCE_OPTIONS:
            skipped_logs.append(f"[CSV row {row_num}] Skipped: invalid source '{src}'.")
            continue
        if not raw_text:
            skipped_logs.append(f"[CSV row {row_num}] Skipped: empty raw_text.")
            continue

        payload: dict[str, Any] = {"source": src, "raw_text": raw_text}
        if ext_id:
            payload["external_id"] = ext_id
        valid_items.append(payload)

    return valid_items, skipped_logs


def _run_ingestion(items: list[dict[str, Any]], prefix_logs: list[str] | None = None) -> None:
    with st.spinner("Sending leads to backend..."):
        ok, code, data = _call_ingest(items)

    logs, rows, reruns = _parse_response(data, code, items)
    combined_logs = (prefix_logs or []) + logs

    st.session_state.status_logs.extend(combined_logs)
    st.session_state.results_table.extend(rows)
    st.session_state.rerun_queue = reruns if not ok else reruns


st.title("Lead Intake & Triage")
st.caption(f"Backend: `{BACKEND_URL}`")

tab_single, tab_bulk = st.tabs(["Single Lead", "Bulk CSV"])

with tab_single:
    source = st.selectbox("Source", options=SOURCE_OPTIONS, key="single_source")
    external_id = st.text_input("External ID (optional)", key="single_ext_id")
    raw_text = st.text_area("Lead Text", height=140, key="single_raw_text")

    col_a, col_b = st.columns([1, 1])
    with col_a:
        if st.button("Ingest Lead", type="primary", key="btn_single_ingest"):
            if not raw_text.strip():
                st.error("Lead text cannot be empty.")
            else:
                item: dict[str, Any] = {"source": source, "raw_text": raw_text.strip()}
                if external_id.strip():
                    item["external_id"] = external_id.strip()
                _run_ingestion([item])
                st.rerun()

    with col_b:
        if st.button(
            f"Rerun Failed ({len(st.session_state.rerun_queue)})",
            disabled=len(st.session_state.rerun_queue) == 0,
            key="btn_single_rerun",
        ):
            queue = list(st.session_state.rerun_queue)
            st.session_state.rerun_queue = []
            _run_ingestion(queue)
            st.rerun()

with tab_bulk:
    uploaded = st.file_uploader("Upload CSV (`source`, `raw_text`, optional `external_id`)", type=["csv"])
    if uploaded is not None:
        try:
            valid_items, skipped_logs = _parse_csv(uploaded.getvalue())
            st.write(f"Valid rows: **{len(valid_items)}** | Skipped rows: **{len(skipped_logs)}**")

            b_col1, b_col2 = st.columns([1, 1])
            with b_col1:
                if st.button(
                    "Ingest CSV",
                    type="primary",
                    disabled=len(valid_items) == 0,
                    key="btn_csv_ingest",
                ):
                    _run_ingestion(valid_items, prefix_logs=skipped_logs)
                    st.rerun()

            with b_col2:
                if st.button(
                    f"Rerun Failed ({len(st.session_state.rerun_queue)})",
                    disabled=len(st.session_state.rerun_queue) == 0,
                    key="btn_csv_rerun",
                ):
                    queue = list(st.session_state.rerun_queue)
                    st.session_state.rerun_queue = []
                    _run_ingestion(queue)
                    st.rerun()

        except ValueError as exc:
            st.error(str(exc))

st.divider()

ctrl1, ctrl2, _ = st.columns([1, 1, 4])
with ctrl1:
    if st.button("Clear Output", key="btn_clear_output"):
        st.session_state.results_table = []
        st.session_state.status_logs = []
        st.session_state.rerun_queue = []
        st.rerun()

with ctrl2:
    if st.session_state.results_table:
        buf = io.StringIO()
        all_keys: list[str] = []
        for r in st.session_state.results_table:
            for k in r.keys():
                if k not in all_keys:
                    all_keys.append(k)
        writer = csv.DictWriter(buf, fieldnames=all_keys)
        writer.writeheader()
        writer.writerows(st.session_state.results_table)
        st.download_button(
            "Download CSV",
            data=buf.getvalue(),
            file_name="leads_output.csv",
            mime="text/csv",
            key="btn_download_csv",
        )

if st.session_state.results_table:
    st.subheader("Leads Table")
    st.dataframe(st.session_state.results_table, use_container_width=True)

if st.session_state.status_logs:
    with st.expander("Status Logs", expanded=False):
        st.code("\n".join(st.session_state.status_logs), language="text")