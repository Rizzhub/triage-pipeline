import csv
import io
import os
from typing import Any

import pandas as pd
import streamlit as st

from db import clear_all_records, fetch_outputs, update_output_record
from webhook_tester import test_webhook_post

st.set_page_config(page_title="Lead Triage Dashboard", layout="wide")

DEFAULT_WEBHOOK_URL = os.getenv(
    "WEBHOOK_URL",
    "https://bin.webhookrelay.com/v1/webhooks/3f2e3388-473c-4950-8441-522097d3069e",
)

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
    "dash_records": [],
    "dash_logs": [],
    "dash_selected_uid": None,
    "dash_live_poll": True,
    "dash_webhook_url": DEFAULT_WEBHOOK_URL,
}.items():
    if key not in st.session_state:
        st.session_state[key] = default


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


def _normalize_db_record(raw_rec: dict[str, Any]) -> dict[str, Any]:
    rec = dict(raw_rec)
    db_id = rec.get("_db_id") if rec.get("_db_id") is not None else rec.get("id")
    if db_id is not None:
        rec["_db_id"] = db_id
        rec["_uid"] = db_id

    extracted = dict(rec["extracted"]) if isinstance(rec.get("extracted"), dict) else {}
    ext_id = rec.get("external_id") if rec.get("external_id") is not None else extracted.pop("external_id", None)
    op_time = rec.get("operation_time") if rec.get("operation_time") is not None else extracted.pop("operation_time", None)

    rec["external_id"] = ext_id
    rec["operation_time"] = op_time
    rec["extracted"] = extracted
    rec["status"] = str(rec.get("status") or "NEEDS_REVIEW").upper()
    rec["routing_reason"] = rec.get("routing_reason") or ""

    if not isinstance(rec.get("enrichment"), dict):
        rec["enrichment"] = {}

    raw_text = rec.get("raw_text") or rec.get("_raw_text") or extracted.get("raw_text") or ""
    rec["_raw_text"] = str(raw_text)
    return rec


def _sync_records() -> None:
    try:
        rows = fetch_outputs()
        st.session_state.dash_records = [_normalize_db_record(r) for r in rows]
        st.session_state.pop("dash_sync_error", None)
    except Exception as exc:
        st.session_state.dash_sync_error = f"DB sync failed: {exc}"
        st.session_state.dash_logs.append(f"[DB SYNC ERROR] {exc}")


if "dash_initial_synced" not in st.session_state:
    _sync_records()
    st.session_state.dash_initial_synced = True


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


@st.fragment(run_every="60s" if st.session_state.get("dash_live_poll") else None)
def _dashboard_body() -> None:
    if st.session_state.get("dash_live_poll"):
        _sync_records()

    if st.session_state.get("dash_sync_error"):
        st.error(st.session_state["dash_sync_error"])

    c1, c2, c3, c4, c5, _ = st.columns([2.0, 1.1, 1.1, 1.1, 1.5, 1.2])
    with c1:
        selected_filter = st.selectbox("Filter by Status", options=FILTER_OPTIONS, key="dash_filter")
    with c2:
        if st.button("Refresh", key="btn_dash_refresh"):
            _sync_records()
            st.rerun()
    with c3:
        if st.button("Clear All", key="btn_dash_clear"):
            try:
                clear_all_records()
            except Exception as exc:
                st.session_state.dash_logs.append(f"[DB CLEAR ERROR] {exc}")
            st.session_state.dash_records = []
            st.session_state.dash_selected_uid = None
            st.rerun()
    with c4:
        st.download_button(
            "Save CSV",
            data=_records_to_csv_bytes(st.session_state.dash_records),
            file_name="triage_leads.csv",
            mime="text/csv",
            disabled=len(st.session_state.dash_records) == 0,
            key="btn_dash_save_csv",
        )
    with c5:
        st.session_state.dash_live_poll = st.toggle(
            "Live Sync (60s)",
            value=st.session_state.dash_live_poll,
            key="toggle_dash_live_sync",
        )

    records = st.session_state.dash_records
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

    if filtered_records:
        flat_filtered = [_flatten_record(rec, idx + 1) for idx, rec in enumerate(filtered_records)]
        df = pd.DataFrame(flat_filtered)
        st.caption("Click any row to inspect or review it below.")
        event = st.dataframe(
            _style_dataframe_rows(df),
            use_container_width=True,
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
            key="dash_leads_table",
        )
        selected_rows = event.selection.rows if event and event.selection else []
        if selected_rows:
            row_idx = selected_rows[0]
            if 0 <= row_idx < len(filtered_records):
                st.session_state.dash_selected_uid = filtered_records[row_idx].get("_uid")
    else:
        st.info("No leads match the selected filter.")

    selected_rec: dict[str, Any] | None = None
    if st.session_state.dash_selected_uid is not None:
        for r in records:
            if r.get("_uid") == st.session_state.dash_selected_uid:
                selected_rec = r
                break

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
            key=f"dash_raw_view_{uid}",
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
                        key=f"dash_edit_{uid}_{f_key}",
                    )
        else:
            st.caption("No extracted fields present.")

        if is_needs_review:
            act_left, act_right, _ = st.columns([1.4, 1.4, 5.2])
            with act_left:
                if st.button("Approve", type="primary", key=f"dash_approve_{uid}"):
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

                    new_reason = (
                        f"Approved by reviewer; {selected_rec.get('routing_reason') or ''}".strip(" ;")
                    )
                    if selected_rec.get("_db_id") is not None:
                        update_output_record(
                            int(selected_rec["_db_id"]),
                            "APPROVED",
                            new_reason,
                            updated_ext,
                        )
                    st.session_state.dash_logs.append(f"[REVIEW] {ext_label}: status=APPROVED")
                    _sync_records()
                    st.rerun()

            with act_right:
                if st.button("Reject", key=f"dash_reject_{uid}"):
                    new_reason = (
                        f"Rejected by reviewer; {selected_rec.get('routing_reason') or ''}".strip(" ;")
                    )
                    if selected_rec.get("_db_id") is not None:
                        update_output_record(
                            int(selected_rec["_db_id"]),
                            "REJECTED",
                            new_reason,
                            ext_dict,
                        )
                    st.session_state.dash_logs.append(f"[REVIEW] {ext_label}: status=REJECTED")
                    _sync_records()
                    st.rerun()


st.title("Lead Triage Dashboard")
_dashboard_body()

with st.expander("Webhook & Sync Logs", expanded=False):
    wh_url = st.text_input(
        "Webhook URL",
        value=st.session_state.dash_webhook_url,
        key="dash_wh_url_input",
    )
    st.session_state.dash_webhook_url = wh_url.strip()
    if st.button("Test Webhook POST", key="btn_dash_test_wh"):
        res = test_webhook_post(st.session_state.dash_webhook_url)
        st.session_state.dash_logs.append(f"[WEBHOOK TEST] status={res.status_code} | {res.message}")
    if st.session_state.dash_logs:
        st.code("\n".join(st.session_state.dash_logs), language="text")