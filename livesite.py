import csv
import io
import os
from typing import Any
from urllib.parse import quote

import requests
import streamlit as st

from webhook_tester import test_webhook_post

st.set_page_config(page_title="Lead Intake", layout="wide")

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
DASHBOARD_URL = os.getenv("DASHBOARD_URL", "").rstrip("/")
DEFAULT_WEBHOOK_URL = "https://google.com"

SOURCE_OPTIONS = ["email", "form", "dm", "transcript"]
REQUIRED_COLUMNS = {"source", "raw_text"}

for key, default in {
    "status_logs": [],
    "rerun_queue": [],
    "webhook_url": DEFAULT_WEBHOOK_URL,
}.items():
    if key not in st.session_state:
        st.session_state[key] = default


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
) -> tuple[list[str], list[dict[str, Any]]]:
    logs: list[str] = []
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
            return logs, reruns

        for i, item in enumerate(data):
            if isinstance(item, dict):
                rid = item.get("external_id") or f"item_{i + 1}"
                status = str(item.get("status") or "UNKNOWN").upper()
                reason = item.get("routing_reason") or ""
                logs.append(f"[HTTP {status_code}] {rid}: {status}" + (f" - {reason}" if reason else ""))
        return logs, reruns

    if isinstance(data, dict):
        if isinstance(data.get("to_be_reran"), list):
            reruns = [x for x in data["to_be_reran"] if isinstance(x, dict)]

        summary = data.get("status_summary")
        if isinstance(summary, dict):
            logs.append(
                f"[HTTP {status_code}] saved={summary.get('saved', 0)} | "
                f"duplicates_skipped={summary.get('duplicates_skipped', 0)} | "
                f"failed={summary.get('failed', 0)}"
            )
        else:
            msg = data.get("detail") or data.get("error") or data.get("status") or "OK"
            logs.append(f"[HTTP {status_code}] {msg}")

        if status_code is not None and status_code >= 400 and not reruns:
            reruns = list(sent_items)
        return logs, reruns

    logs.append(f"[HTTP {status_code}] {data}")
    if status_code is None or status_code >= 400:
        reruns = list(sent_items)
    return logs, reruns


def _parse_csv(file_bytes: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    text = file_bytes.decode("utf-8-sig", errors="replace")
    sample = "\n".join(text.splitlines()[:5])
    delimiter = ","
    if sample.strip():
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            delimiter = dialect.delimiter
        except csv.Error:
            if ";" in sample and "," not in sample:
                delimiter = ";"
            elif "\t" in sample and "," not in sample:
                delimiter = "\t"

    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if reader.fieldnames is None:
        raise ValueError("CSV file is empty or missing a header row.")

    headers = {h.strip().lstrip("\ufeff").lower() for h in reader.fieldnames if h}
    missing = REQUIRED_COLUMNS - headers
    if missing:
        found = ", ".join(sorted(headers)) if headers else "(none)"
        raise ValueError(
            f"Missing required column(s): {', '.join(sorted(missing))}. Found headers: {found}"
        )

    valid_items: list[dict[str, Any]] = []
    skipped_logs: list[str] = []

    for row_num, raw_row in enumerate(reader, start=2):
        cleaned = {
            (k.strip().lstrip("\ufeff").lower() if k else ""): (
                v.strip() if isinstance(v, str) else ""
            )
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

    logs, reruns = _parse_response(data, code, items)
    st.session_state.status_logs.extend(list(prefix_logs or []) + logs)
    st.session_state.rerun_queue = reruns

    if ok:
        st.toast("Leads ingested and saved to database.")
    else:
        st.toast("Ingestion failed. Check Status Logs or rerun failed items.")


st.title("Lead Intake")
head_left, head_right = st.columns([4, 1.4])
with head_left:
    st.caption(f"Backend: `{BACKEND_URL}`")
with head_right:
    if DASHBOARD_URL:
        st.page_link(DASHBOARD_URL, label="Open Triage Dashboard", icon=":material/open_in_new:")

tab_single, tab_bulk, tab_post = st.tabs(["Single Lead", "Bulk CSV", "POST"])

with tab_single:
    source = st.selectbox("Source", options=SOURCE_OPTIONS, key="single_source")
    external_id = st.text_input("External ID (optional)", key="single_ext_id")
    raw_text = st.text_area("Lead Text", height=160, key="single_raw_text")

    col_a, col_b, _ = st.columns([1.2, 1.5, 4.3])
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

            b_col1, b_col2, _ = st.columns([1.2, 1.5, 4.3])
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

    webhook_input = st.text_input(
        "Output Webhook URL",
        value=st.session_state.webhook_url,
        placeholder="https://...",
        key="post_webhook_url_input",
    )
    cleaned_webhook = webhook_input.strip()
    st.session_state.webhook_url = cleaned_webhook

    post_ingest_url = (
        f"{BACKEND_URL}/api/ingest/?webhook_url={quote(cleaned_webhook, safe='')}"
        if cleaned_webhook
        else f"{BACKEND_URL}/api/ingest/"
    )

    st.markdown("**Ingest POST Link**")
    st.code(post_ingest_url, language="text")
    st.caption(
        'Send a JSON array of lead objects (`[{"source": "email", "raw_text": "...", "external_id": "optional"}]`) via `POST` to the link above.'
    )

    if st.button("Test POST Webhook", key="btn_test_post_webhook"):
        with st.spinner("Testing webhook POST..."):
            probe_res = test_webhook_post(cleaned_webhook)
        st.session_state.status_logs.append(
            f"[WEBHOOK TEST] valid_post={probe_res.is_valid_post} | status={probe_res.status_code} | {probe_res.message} -> {probe_res.url}"
        )
        if probe_res.is_valid_post:
            st.success(probe_res.message)
        else:
            st.error(probe_res.message)

if st.session_state.status_logs:
    st.divider()
    log_col, clear_col = st.columns([6, 1])
    with log_col:
        with st.expander("Status Logs", expanded=True):
            st.code("\n".join(st.session_state.status_logs), language="text")
    with clear_col:
        if st.button("Clear Logs", key="btn_clear_intake_logs"):
            st.session_state.status_logs = []
            st.rerun()