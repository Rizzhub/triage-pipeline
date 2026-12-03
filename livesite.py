import csv
import io
import os
from typing import Any

import pandas as pd
import requests
import streamlit as st

from webhook_tester import test_webhook_post

st.set_page_config(page_title="Lead Intake & Triage", layout="wide")

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
DEFAULT_WEBHOOK_URL = os.getenv(
    "WEBHOOK_URL",
    "https://bin.webhookrelay.com/v1/webhooks/3f2e3388-473c-4950-8441-522097d3069e",
)
SOURCE_OPTIONS = ["email", "form", "dm", "transcript"]
REQUIRED_COLUMNS = {"source", "raw_text"}

FILTER_OPTIONS = [
    "All",
    "Auto-Qualified",
    "Needs Review",
    "Approved",
    "Rejected",
]

STATUS_TO_FILTER = {
    "AUTO_QUALIFIED": "Auto-Qualified",
    "NEEDS_REVIEW": "Needs Review",
    "APPROVED": "Approved",
    "REJECTED": "Rejected",
}

# Bold white text over high-contrast translucent backgrounds
ROW_COLORS = {
    "APPROVED": "background-color: rgba(22, 163, 74, 0.78); color: #ffffff; font-weight: bold;",
    "AUTO_QUALIFIED": "background-color: rgba(21, 128, 61, 0.78); color: #ffffff; font-weight: bold;",
    "NEEDS_REVIEW": "background-color: rgba(202, 138, 4, 0.82); color: #ffffff; font-weight: bold;",
    "REJECTED": "background-color: rgba(220, 38, 38, 0.78); color: #ffffff; font-weight: bold;",
}
TRANSLUCENT_ROW_STYLE = (
    "background-color: rgba(148, 163, 184, 0.28); color: #ffffff; font-weight: bold;"
)

for key, default in {
    "lead_records": [],
    "results_table": [],
    "status_logs": [],
    "rerun_queue": [],
    "next_uid": 1,
    "webhook_url": DEFAULT_WEBHOOK_URL,
}.items():
    if key not in st.session_state:
        st.session_state[key] = default


def _active_webhook_url() -> str:
    return (st.session_state.get("webhook_url") or DEFAULT_WEBHOOK_URL).strip()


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
        "uid": record.get("_uid", index),
        "item": index,
        "external_id": _to_cell(record.get("external_id")),
        "operation_time": _to_cell(record.get("operation_time")),
        "status": _to_cell(record.get("status")),
        "routing_reason": _to_cell(record.get("routing_reason")),
    }

    for k, v in record.items():
        if not k.startswith("_") and k not in ("extracted", "enrichment", "enriched") and k not in row:
            row[k] = _to_cell(v)

    for nested_key in ("extracted", "enrichment", "enriched"):
        sub = record.get(nested_key)
        if isinstance(sub, dict):
            for k, v in sub.items():
                col_name = k if k not in row else f"{nested_key}_{k}"
                row[col_name] = _to_cell(v)

    return row


def _rebuild_results_table() -> None:
    st.session_state.results_table = [
        _flatten_record(rec, idx + 1)
        for idx, rec in enumerate(st.session_state.lead_records)
    ]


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


def _send_webhook_payload(payload: Any, webhook_url: str | None = None) -> tuple[bool, str]:
    target = (webhook_url or _active_webhook_url()).strip()
    if not target:
        return False, "No webhook URL configured"
    try:
        resp = requests.post(target, json=payload, timeout=15.0)
        return resp.ok, f"HTTP {resp.status_code}"
    except requests.RequestException as exc:
        return False, str(exc)


def _trigger_webhook(record: dict[str, Any], action: str) -> tuple[bool, str]:
    payload = {
        "action": action,
        "status": record.get("status"),
        "external_id": record.get("external_id"),
        "operation_time": record.get("operation_time"),
        "routing_reason": record.get("routing_reason"),
        "raw_text": record.get("_raw_text", ""),
        "extracted": record.get("extracted", {}),
        "enrichment": record.get("enrichment", {}),
    }
    return _send_webhook_payload(payload)


def _normalize_lead_record(
    raw_rec: dict[str, Any],
    sent_item: dict[str, Any] | None = None,
) -> dict[str, Any]:
    rec = dict(raw_rec)
    st.session_state.next_uid += 1
    rec["_uid"] = st.session_state.next_uid

    extracted = dict(rec["extracted"]) if isinstance(rec.get("extracted"), dict) else {}
    ext_id = rec.get("external_id") if rec.get("external_id") is not None else extracted.pop("external_id", None)
    op_time = rec.get("operation_time") if rec.get("operation_time") is not None else extracted.pop("operation_time", None)

    if not ext_id and sent_item and sent_item.get("external_id"):
        ext_id = sent_item["external_id"]

    rec["external_id"] = ext_id
    rec["operation_time"] = op_time
    rec["extracted"] = extracted
    rec["status"] = str(rec.get("status") or "NEEDS_REVIEW").upper()
    rec["routing_reason"] = rec.get("routing_reason") or ""

    if not isinstance(rec.get("enrichment"), dict):
        rec["enrichment"] = {}

    raw_text = (
        rec.get("raw_text")
        or extracted.get("raw_text")
        or (sent_item.get("raw_text") if sent_item else "")
        or ""
    )
    rec["_raw_text"] = str(raw_text)
    return rec


def _parse_response(
    data: Any,
    status_code: int | None,
    sent_items: list[dict[str, Any]],
) -> tuple[list[str], list[dict[str, Any]], list[dict[str, Any]]]:
    logs: list[str] = []
    records: list[dict[str, Any]] = []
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
            for i, item in enumerate(data[1:]):
                if isinstance(item, dict):
                    sent = sent_items[i] if i < len(sent_items) else None
                    records.append(_normalize_lead_record(item, sent))
            return logs, records, reruns

        for i, item in enumerate(data):
            if isinstance(item, dict):
                sent = sent_items[i] if i < len(sent_items) else None
                norm = _normalize_lead_record(item, sent)
                records.append(norm)
                rid = norm.get("external_id") or f"item_{i + 1}"
                reason = norm.get("routing_reason") or ""
                logs.append(f"[HTTP {status_code}] {rid}: {norm['status']}" + (f" - {reason}" if reason else ""))
        return logs, records, reruns

    if isinstance(data, dict):
        if isinstance(data.get("to_be_reran"), list):
            reruns = [x for x in data["to_be_reran"] if isinstance(x, dict)]

        leads = data.get("leads")
        extracted = data.get("extracted")
        enriched = data.get("enriched")
        enriched_list = enriched if isinstance(enriched, list) else []

        if isinstance(leads, list) and leads:
            for i, lead in enumerate(leads):
                if isinstance(lead, dict):
                    sent = sent_items[i] if i < len(sent_items) else None
                    records.append(_normalize_lead_record(lead, sent))
        elif isinstance(extracted, list) and extracted:
            for i, ext in enumerate(extracted):
                merged: dict[str, Any] = {"extracted": ext if isinstance(ext, dict) else {}}
                if i < len(enriched_list) and isinstance(enriched_list[i], dict):
                    merged["enrichment"] = enriched_list[i]
                sent = sent_items[i] if i < len(sent_items) else None
                records.append(_normalize_lead_record(merged, sent))
        elif any(k in data for k in ("extracted", "enrichment", "enriched", "routing_reason", "status")):
            sent = sent_items[0] if sent_items else None
            records.append(_normalize_lead_record(data, sent))

        msg = data.get("detail") or data.get("error") or data.get("status") or "OK"
        logs.append(f"[HTTP {status_code}] {msg}")
        if status_code is not None and status_code >= 400 and not reruns:
            reruns = list(sent_items)
        return logs, records, reruns

    logs.append(f"[HTTP {status_code}] {data}")
    if status_code is None or status_code >= 400:
        reruns = list(sent_items)
    return logs, records, reruns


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

    logs, new_records, reruns = _parse_response(data, code, items)
    combined_logs = list(prefix_logs or []) + logs

    st.session_state.status_logs.extend(combined_logs)
    st.session_state.lead_records.extend(new_records)
    _rebuild_results_table()
    st.session_state.rerun_queue = reruns if not ok else reruns


def _style_dataframe_rows(df: pd.DataFrame) -> Any:
    def _row_style(row: pd.Series) -> list[str]:
        st_val = str(row.get("status", "")).upper()
        css = ROW_COLORS.get(st_val, TRANSLUCENT_ROW_STYLE)
        return [css] * len(row)

    return df.style.apply(_row_style, axis=1)


def _records_to_csv_bytes(records: list[dict[str, Any]]) -> bytes:
    flat_rows = [_flatten_record(rec, idx + 1) for idx, rec in enumerate(records)]
    buf = io.StringIO()
    all_keys: list[str] = []
    for r in flat_rows:
        for k in r.keys():
            if k not in all_keys:
                all_keys.append(k)
    writer = csv.DictWriter(buf, fieldnames=all_keys)
    writer.writeheader()
    writer.writerows(flat_rows)
    return buf.getvalue().encode("utf-8")


st.title("Lead Intake & Triage")
st.caption(f"Backend: `{BACKEND_URL}`")

tab_single, tab_bulk, tab_post, tab_dashboard = st.tabs(
    ["Single Lead", "Bulk CSV", "POST", "Dashboard"]
)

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

with tab_post:
    st.subheader("Direct POST Endpoint & Webhook Relay")
    st.markdown("**Ingest POST Link**")
    st.code(f"{BACKEND_URL}/ui/ingest", language="text")
    st.caption(
        'Send a JSON array of lead objects (`[{"source": "email", "raw_text": "...", "external_id": "optional"}]`) via `POST` to the link above.'
    )

    webhook_input = st.text_input(
        "Output Webhook URL",
        value=st.session_state.webhook_url,
        placeholder="https://...",
        key="post_webhook_url_input",
    )
    st.session_state.webhook_url = webhook_input.strip()

    w_col1, w_col2, _ = st.columns([1.4, 2.0, 4.6])
    with w_col1:
        if st.button("Test POST Webhook", key="btn_test_post_webhook"):
            with st.spinner("Testing webhook POST..."):
                probe_res = test_webhook_post(_active_webhook_url())
            st.session_state.status_logs.append(
                f"[WEBHOOK TEST] valid_post={probe_res.is_valid_post} | status={probe_res.status_code} | {probe_res.message} -> {probe_res.url}"
            )
            if probe_res.is_valid_post:
                st.success(probe_res.message)
            else:
                st.error(probe_res.message)


with tab_dashboard:
    st.subheader("Triage Dashboard & Review Queue")

    top_c1, top_c2, top_c3, _ = st.columns([2, 1.2, 1.2, 2.6])
    with top_c1:
        selected_filter = st.selectbox("Filter by Status", options=FILTER_OPTIONS, key="dashboard_filter")
    with top_c2:
        if st.button("Clear All", key="btn_dashboard_clear"):
            st.session_state.lead_records = []
            st.session_state.results_table = []
            st.session_state.status_logs = []
            st.session_state.rerun_queue = []
            st.rerun()
    with top_c3:
        st.download_button(
            "Save CSV",
            data=_records_to_csv_bytes(st.session_state.lead_records),
            file_name="dashboard_leads.csv",
            mime="text/csv",
            disabled=len(st.session_state.lead_records) == 0,
            key="btn_dashboard_save",
        )

    records = st.session_state.lead_records
    if selected_filter == "All":
        filtered_records = records
    else:
        filtered_records = [
            r for r in records
            if STATUS_TO_FILTER.get(str(r.get("status", "")).upper(), "All") == selected_filter
        ]

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Total", len(records))
    m2.metric("Auto-Qualified", sum(1 for r in records if str(r.get("status", "")).upper() == "AUTO_QUALIFIED"))
    m3.metric("Needs Review", sum(1 for r in records if str(r.get("status", "")).upper() == "NEEDS_REVIEW"))
    m4.metric("Approved", sum(1 for r in records if str(r.get("status", "")).upper() == "APPROVED"))
    m5.metric("Rejected", sum(1 for r in records if str(r.get("status", "")).upper() == "REJECTED"))

    selected_rec: dict[str, Any] | None = None

    if filtered_records:
        flat_filtered = [
            _flatten_record(rec, idx + 1)
            for idx, rec in enumerate(filtered_records)
        ]
        df = pd.DataFrame(flat_filtered)
        st.caption("Click any row to open its detailed overview below.")
        event = st.dataframe(
            _style_dataframe_rows(df),
            use_container_width=True,
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
            key="dashboard_leads_table",
        )
        selected_rows = event.selection.rows if event and event.selection else []
        if selected_rows:
            row_idx = selected_rows[0]
            if 0 <= row_idx < len(filtered_records):
                selected_rec = filtered_records[row_idx]
    else:
        st.info("No leads match the selected filter.")

    if selected_rec is not None:
        uid = selected_rec["_uid"]
        status_val = str(selected_rec.get("status", "")).upper()
        ext_label = selected_rec.get("external_id") or f"Lead #{uid}"
        company_label = (selected_rec.get("extracted") or {}).get("company_name") or "Unknown Company"

        st.markdown("---")
        st.markdown(f"### Detailed Overview — {ext_label} ({company_label}) · `{status_val}`")

        st.markdown("**Raw Text**")
        st.text_area(
            "Raw Text",
            value=selected_rec.get("_raw_text", ""),
            height=110,
            disabled=True,
            key=f"raw_view_{uid}",
        )

        if selected_rec.get("routing_reason"):
            st.info(f"**Routing Reason:** {selected_rec['routing_reason']}")

        if selected_rec.get("enrichment"):
            st.markdown("**Enrichment Data**")
            st.json(selected_rec["enrichment"])

        ext_dict = dict(selected_rec.get("extracted") or {})
        is_needs_review = status_val == "NEEDS_REVIEW"

        st.markdown("**Extracted Fields**" + (" *(Editable for Review)*" if is_needs_review else " *(Read-Only)*"))
        edited_fields: dict[str, Any] = {}

        if ext_dict:
            cols = st.columns(2)
            for idx, (f_key, f_val) in enumerate(ext_dict.items()):
                with cols[idx % 2]:
                    raw_val_str = (
                        ", ".join(str(x) for x in f_val)
                        if isinstance(f_val, list)
                        else "" if f_val is None
                        else str(f_val)
                    )
                    edited_fields[f_key] = st.text_input(
                        f_key,
                        value=raw_val_str,
                        disabled=not is_needs_review,
                        key=f"edit_{uid}_{f_key}",
                    )
        else:
            st.caption("No extracted fields present.")

        if is_needs_review:
            act_left, act_right, _ = st.columns([1.4, 1.4, 5.2])
            with act_left:
                if st.button("Approve", type="primary", key=f"approve_{uid}"):
                    updated_ext: dict[str, Any] = {}
                    for k, v in edited_fields.items():
                        orig = ext_dict.get(k)
                        if isinstance(orig, list):
                            updated_ext[k] = [x.strip() for x in v.split(",") if x.strip()]
                        elif isinstance(orig, (int, float)) and not isinstance(orig, bool):
                            try:
                                updated_ext[k] = type(orig)(v)
                            except ValueError:
                                updated_ext[k] = v
                        else:
                            updated_ext[k] = v

                    selected_rec["extracted"] = updated_ext
                    selected_rec["status"] = "APPROVED"
                    selected_rec["routing_reason"] = (
                        f"Approved by reviewer; {selected_rec.get('routing_reason') or ''}".strip(" ;")
                    )

                    wh_ok, wh_info = _trigger_webhook(selected_rec, action="APPROVED")
                    st.session_state.status_logs.append(
                        f"[REVIEW] {ext_label}: status=APPROVED | webhook={'OK' if wh_ok else 'FAILED'} ({wh_info})"
                    )
                    _rebuild_results_table()
                    st.rerun()

            with act_right:
                if st.button("Reject", key=f"reject_{uid}"):
                    selected_rec["status"] = "REJECTED"
                    selected_rec["routing_reason"] = (
                        f"Rejected by reviewer; {selected_rec.get('routing_reason') or ''}".strip(" ;")
                    )
                    st.session_state.status_logs.append(
                        f"[REVIEW] {ext_label}: status=REJECTED"
                    )
                    _rebuild_results_table()
                    st.rerun()

if st.session_state.status_logs:
    st.divider()
    with st.expander("Status Logs", expanded=False):
        st.code("\n".join(st.session_state.status_logs), language="text")