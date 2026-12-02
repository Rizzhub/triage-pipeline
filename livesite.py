import csv
import io
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import requests
import streamlit as st

st.set_page_config(page_title="Messy Lead Intake & Triage", layout="wide")

st.markdown(
    """
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Newsreader:opsz,wght@6..72,500;6..72,600&display=swap" rel="stylesheet">

    <style>
    /* Claude-inspired editorial font stack + pale yellow off-white background */
    .stApp,
    [data-testid="stAppViewContainer"],
    [data-testid="stSidebar"] {
        --text-color: #2b241b;
        --secondary-text-color: #5c503f;
        --font: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        color: #2b241b;
        background-color: #faf4dc;
        background-image:
            radial-gradient(rgba(138, 112, 52, 0.07) 0.7px, transparent 0.8px),
            linear-gradient(135deg, rgba(252, 248, 232, 0.98), rgba(244, 235, 202, 0.98));
        background-size: 8px 8px, 100% 100%;
    }

    [data-testid="stSidebar"] {
        border-right: 1px solid #dfd2a8;
    }

    [data-testid="stHeader"] {
        background: transparent;
    }

    /* Editorial serif headings */
    .stApp h1,
    .stApp h2,
    .stApp h3 {
        font-family: "Newsreader", Georgia, "Times New Roman", serif !important;
        letter-spacing: -0.015em;
        color: #2b241b !important;
    }

    .stApp p,
    .stApp label,
    .stApp button,
    .stApp input,
    .stApp textarea,
    .stApp [data-testid="stMarkdownContainer"],
    .stApp [data-testid="stWidgetLabel"],
    .stApp [data-testid="stMetricLabel"],
    .stApp [data-testid="stMetricValue"],
    .stApp [data-testid="stTab"] {
        font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        color: #2b241b !important;
    }

    /* Remove line/indicator under active tab */
    .stApp [data-baseweb="tab-highlight"],
    .stApp [data-baseweb="tab-border"] {
        display: none !important;
        background: transparent !important;
        border: none !important;
    }

    .stApp [data-baseweb="tab-list"] {
        gap: 0.5rem;
        border-bottom: none !important;
    }

    .stApp [data-testid="stTab"] {
        border-bottom: none !important;
        border-radius: 999px;
        padding: 0.4rem 1.1rem;
        transition: background-color 120ms ease;
    }

    .stApp [data-testid="stTab"][aria-selected="true"] {
        background-color: #efe3b8 !important;
        font-weight: 600;
    }

    /* Form inputs: text input, textarea, selectbox, number input */
    .stApp input,
    .stApp textarea,
    .stApp [data-baseweb="input"] > div,
    .stApp [data-baseweb="textarea"] > div,
    .stApp [data-baseweb="select"] > div {
        background-color: #fffdf5 !important;
        color: #2b241b !important;
        border-color: #c8b88a !important;
        border-radius: 0.65rem !important;
    }

    .stApp input,
    .stApp textarea,
    .stApp [data-baseweb="input"] input,
    .stApp [data-baseweb="textarea"] textarea {
        color: #2b241b !important;
        caret-color: #f4511e !important;
        -webkit-text-fill-color: #2b241b !important;
    }

    .stApp input::placeholder,
    .stApp textarea::placeholder {
        color: #7d6f5b !important;
        opacity: 1;
    }

    .stApp input:focus,
    .stApp textarea:focus,
    .stApp [data-baseweb="input"] > div:focus-within,
    .stApp [data-baseweb="textarea"] > div:focus-within,
    .stApp [data-baseweb="select"] > div:focus-within {
        border-color: #f4511e !important;
        box-shadow: 0 0 0 1px #f4511e !important;
    }

    /* Dropdown popover menu */
    [data-baseweb="popover"] ul,
    [data-baseweb="popover"] li {
        background-color: #fffdf5 !important;
        color: #2b241b !important;
    }

    [data-baseweb="popover"] li:hover {
        background-color: #f3e8c2 !important;
    }

    /* File uploader dropzone */
    [data-testid="stFileUploaderDropzone"] {
        background-color: #fffdf5 !important;
        color: #2b241b !important;
        border: 1.5px dashed #b9a774 !important;
        border-radius: 0.85rem !important;
    }

    /* Expander styling */
    [data-testid="stExpander"] {
        background-color: #fffdf5 !important;
        border: 1px solid #d4c599 !important;
        border-radius: 0.75rem !important;
    }

    /* Compact, aligned, rounded buttons */
    .stApp [data-testid="stBaseButton-primary"],
    .stApp button[kind="primary"],
    .stApp [data-testid="stBaseButton-secondary"],
    .stApp button:not([kind="primary"]) {
        width: auto !important;
        min-width: 10.5rem;
        padding: 0.45rem 1.35rem !important;
        border-radius: 999px !important;
        font-weight: 500;
        font-size: 0.9rem;
        line-height: 1.3;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        transition: transform 120ms ease, box-shadow 120ms ease, filter 120ms ease, background-color 120ms ease;
    }

    .stApp [data-testid="stBaseButton-secondary"],
    .stApp button:not([kind="primary"]) {
        background-color: #fffdf5 !important;
        color: #2b241b !important;
        border: 1px solid #c4b382 !important;
    }

    .stApp [data-testid="stBaseButton-secondary"]:hover,
    .stApp button:not([kind="primary"]):hover {
        background-color: #f3e7c0 !important;
        border-color: #9e8a55 !important;
        transform: translateY(-1px);
    }

    /* Orangish-vermillion primary buttons */
    .stApp [data-testid="stBaseButton-primary"],
    .stApp button[kind="primary"] {
        color: #fffdf9 !important;
        border: 1px solid #c93b14 !important;
        background-color: #f4511e !important;
        background-image:
            repeating-linear-gradient(
                135deg,
                rgba(255, 255, 255, 0.09) 0,
                rgba(255, 255, 255, 0.09) 1px,
                transparent 1px,
                transparent 4px
            ),
            linear-gradient(145deg, #ff6a2b, #e84817) !important;
        box-shadow:
            inset 0 1px 0 rgba(255, 255, 255, 0.28),
            inset 0 -2px 0 rgba(145, 38, 10, 0.24),
            0 2px 5px rgba(105, 45, 14, 0.18);
    }

    .stApp [data-testid="stBaseButton-primary"]:hover,
    .stApp button[kind="primary"]:hover {
        filter: brightness(1.06);
        box-shadow:
            inset 0 1px 0 rgba(255, 255, 255, 0.28),
            inset 0 -2px 0 rgba(145, 38, 10, 0.24),
            0 4px 9px rgba(105, 45, 14, 0.24);
        transform: translateY(-1px);
    }

    .stApp [data-testid="stBaseButton-primary"]:active,
    .stApp button[kind="primary"]:active {
        box-shadow: inset 0 2px 4px rgba(95, 20, 8, 0.32);
        transform: translateY(1px);
    }
    </style>
    """,
    unsafe_allow_html=True,
)

SOURCE_OPTIONS = ["email", "form", "dm", "transcript"]
REQUIRED_COLUMNS = {"source", "raw_text"}

if "rerun_queue" not in st.session_state:
    st.session_state.rerun_queue = []
if "status_log_lines" not in st.session_state:
    st.session_state.status_log_lines = []
if "show_status_log" not in st.session_state:
    st.session_state.show_status_log = False
if "response_rows" not in st.session_state:
    st.session_state.response_rows = []
if "run_counter" not in st.session_state:
    st.session_state.run_counter = 0


def post_ingest_batch(
    base_url: str,
    payload_list: list[dict[str, Any]],
    timeout: float = 30.0,
) -> tuple[bool, int | None, Any]:
    endpoint = f"{base_url.rstrip('/')}/ui/ingest"
    try:
        resp = requests.post(endpoint, json=payload_list, timeout=timeout)
        try:
            body = resp.json()
        except ValueError:
            body = resp.text
        return resp.ok, resp.status_code, body
    except requests.RequestException as exc:
        return False, None, {"error": "request_failed", "message": str(exc)}


def extract_rerun_items(body: Any, fallback_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract `to_be_reran` items from body[0] if present, or fallback items on request failure."""
    if isinstance(body, list) and len(body) > 0 and isinstance(body[0], dict):
        rerun_list = body[0].get("to_be_reran")
        if isinstance(rerun_list, list):
            return [item for item in rerun_list if isinstance(item, dict)]
        return []
    if not isinstance(body, list):
        return fallback_items
    return []


def build_status_logs_and_responses(
    body: Any,
    http_status: int | None,
    batch_label: str = "batch",
    fallback_items: list[dict[str, Any]] | None = None,
) -> tuple[list[str], list[dict[str, Any]]]:
    """
    Converts status info into plain text log lines and extracts response JSON objects
    into tabular rows.
    """
    log_lines: list[str] = []
    response_rows: list[dict[str, Any]] = []

    if isinstance(body, list) and len(body) > 0:
        first_elem = body[0]
        lead_responses = body[1:]

        if isinstance(first_elem, dict):
            statuses_obj = first_elem.get("statuses")
            if isinstance(statuses_obj, list):
                for idx, st_entry in enumerate(statuses_obj):
                    if isinstance(st_entry, dict):
                        req_id = st_entry.get("external_id") or f"item_{st_entry.get('index', idx)}"
                        st_val = st_entry.get("status", "UNKNOWN")
                        reason = st_entry.get("reason") or ""
                        log_lines.append(
                            f"[{batch_label} | HTTP {http_status}] {req_id}: status={st_val}"
                            + (f" ({reason})" if reason else "")
                        )
                    else:
                        log_lines.append(f"[{batch_label} | HTTP {http_status}] item_{idx}: {st_entry}")
            elif isinstance(statuses_obj, dict):
                for req_key, st_val in statuses_obj.items():
                    if isinstance(st_val, dict):
                        s_txt = st_val.get("status", "UNKNOWN")
                        r_txt = st_val.get("reason") or st_val.get("error") or st_val.get("message") or ""
                        log_lines.append(
                            f"[{batch_label} | HTTP {http_status}] {req_key}: status={s_txt}"
                            + (f" ({r_txt})" if r_txt else "")
                        )
                    else:
                        log_lines.append(f"[{batch_label} | HTTP {http_status}] {req_key}: {st_val}")
            else:
                s_txt = first_elem.get("status", "OK")
                r_txt = first_elem.get("reason") or first_elem.get("error") or first_elem.get("message") or ""
                log_lines.append(
                    f"[{batch_label} | HTTP {http_status}] status={s_txt}"
                    + (f" ({r_txt})" if r_txt else "")
                )
        elif isinstance(first_elem, list):
            for idx, st_entry in enumerate(first_elem):
                if isinstance(st_entry, dict):
                    req_id = st_entry.get("request") or st_entry.get("external_id") or f"req_{idx + 1}"
                    s_txt = st_entry.get("status", "UNKNOWN")
                    r_txt = st_entry.get("reason") or st_entry.get("error") or st_entry.get("message") or ""
                    log_lines.append(
                        f"[{batch_label} | HTTP {http_status}] {req_id}: status={s_txt}"
                        + (f" ({r_txt})" if r_txt else "")
                    )
                else:
                    log_lines.append(f"[{batch_label} | HTTP {http_status}] req_{idx + 1}: {st_entry}")
        else:
            log_lines.append(f"[{batch_label} | HTTP {http_status}] {first_elem}")

        for idx, resp_obj in enumerate(lead_responses):
            if isinstance(resp_obj, dict):
                op_time = resp_obj.get("operation_time", "")
                row_dict: dict[str, Any] = {
                    "batch": batch_label,
                    "item": idx + 1,
                    "operation_time": op_time,
                }
                if "contact_name" in resp_obj:
                    val = resp_obj["contact_name"]
                    row_dict["contact_name"] = str(val) if isinstance(val, (dict, list)) else val
                for k, v in resp_obj.items():
                    if k not in ("operation_time", "contact_name"):
                        row_dict[k] = str(v) if isinstance(v, (dict, list)) else v
                response_rows.append(row_dict)
            else:
                response_rows.append(
                    {
                        "batch": batch_label,
                        "item": idx + 1,
                        "operation_time": "",
                        "response": str(resp_obj),
                    }
                )

        return log_lines, response_rows

    if isinstance(body, dict):
        req_id = fallback_items[0].get("external_id") if fallback_items else "request_1"
        s_txt = body.get("status") or ("ERROR" if http_status and http_status >= 400 else "RECEIVED")
        r_txt = body.get("detail") or body.get("error") or body.get("message") or ""
        log_lines.append(
            f"[{batch_label} | HTTP {http_status}] {req_id}: status={s_txt}"
            + (f" ({r_txt})" if r_txt else "")
        )
        clean_resp = {k: (str(v) if isinstance(v, (dict, list)) else v) for k, v in body.items()}
        response_rows.append({"batch": batch_label, "item": 1, **clean_resp})
    else:
        log_lines.append(f"[{batch_label} | HTTP {http_status}] {body}")
        response_rows.append({"batch": batch_label, "item": 1, "response": str(body)})

    return log_lines, response_rows


def append_results(new_logs: list[str], new_rows: list[dict[str, Any]]) -> None:
    """Append new status log lines and extracted rows without overwriting prior runs."""
    st.session_state.run_counter += 1
    run_id = st.session_state.run_counter
    stamped_logs = [f"[run_{run_id}] {line}" for line in new_logs]
    stamped_rows = [{"run": run_id, **row} for row in new_rows]
    st.session_state.status_log_lines.extend(stamped_logs)
    st.session_state.response_rows.extend(stamped_rows)


def parse_and_validate_csv(
    file_bytes: bytes,
    allowed_sources: list[str],
) -> tuple[list[str], list[dict[str, Any]], list[dict[str, Any]]]:
    text = file_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))

    if reader.fieldnames is None:
        return [], [], []

    headers = [h.strip() for h in reader.fieldnames if h is not None]
    missing_cols = REQUIRED_COLUMNS - set(headers)
    if missing_cols:
        raise ValueError(f"Missing required CSV column(s): {', '.join(sorted(missing_cols))}")

    valid_rows: list[dict[str, Any]] = []
    malformed_rows: list[dict[str, Any]] = []
    allowed_set = {s.lower() for s in allowed_sources}

    for idx, row in enumerate(reader, start=2):
        clean_row = {
            (k.strip() if k else ""): (v.strip() if isinstance(v, str) else v)
            for k, v in row.items()
            if k is not None
        }

        if not any(val for val in clean_row.values()):
            malformed_rows.append(
                {
                    "row_num": idx,
                    "external_id": clean_row.get("external_id") or "",
                    "source": clean_row.get("source") or "",
                    "status": "SKIPPED_MALFORMED",
                    "reason": "Blank CSV row",
                    "payload": None,
                }
            )
            continue

        source_val = (clean_row.get("source") or "").lower()
        raw_text_val = clean_row.get("raw_text") or ""
        ext_id_val = clean_row.get("external_id") or ""

        reasons: list[str] = []
        if source_val not in allowed_set:
            reasons.append(f"Invalid source '{source_val}' (expected one of {allowed_sources})")
        if not raw_text_val:
            reasons.append("Missing or empty raw_text")

        if reasons:
            malformed_rows.append(
                {
                    "row_num": idx,
                    "external_id": ext_id_val,
                    "source": source_val,
                    "status": "SKIPPED_MALFORMED",
                    "reason": "; ".join(reasons),
                    "payload": None,
                }
            )
            continue

        lead_obj: dict[str, Any] = {
            "source": source_val,
            "raw_text": raw_text_val,
        }
        if ext_id_val:
            lead_obj["external_id"] = ext_id_val

        valid_rows.append(
            {
                "row_num": idx,
                "external_id": ext_id_val,
                "source": source_val,
                "payload": lead_obj,
            }
        )

    return headers, valid_rows, malformed_rows


def process_chunks_with_limits(
    base_url: str,
    valid_rows: list[dict[str, Any]],
    chunk_size: int,
    max_concurrency: int,
    rate_limit_delay_sec: float,
    progress_bar: Any,
    status_text: Any,
) -> tuple[list[str], list[dict[str, Any]], list[str], list[dict[str, Any]]]:
    chunks = [valid_rows[i : i + chunk_size] for i in range(0, len(valid_rows), chunk_size)]
    total_chunks = len(chunks)
    all_logs: list[str] = []
    all_response_rows: list[dict[str, Any]] = []
    warnings: list[str] = []
    collected_reruns: list[dict[str, Any]] = []

    if total_chunks == 0:
        progress_bar.progress(1.0)
        status_text.write("No valid rows to send.")
        return all_logs, all_response_rows, warnings, collected_reruns

    completed_chunks = 0

    def _send_one_chunk(
        chunk_idx: int, chunk_items: list[dict[str, Any]]
    ) -> tuple[int, list[dict[str, Any]], bool, int | None, Any]:
        if chunk_idx > 0 and rate_limit_delay_sec > 0:
            time.sleep(rate_limit_delay_sec * (chunk_idx % max(1, max_concurrency)))
        json_list = [item["payload"] for item in chunk_items]
        ok, code, body = post_ingest_batch(base_url, json_list)
        return chunk_idx, chunk_items, ok, code, body

    with ThreadPoolExecutor(max_workers=max_concurrency) as executor:
        futures = {
            executor.submit(_send_one_chunk, idx, chunk): idx
            for idx, chunk in enumerate(chunks)
        }

        for future in as_completed(futures):
            chunk_idx, chunk_items, ok, code, body = future.result()
            completed_chunks += 1
            progress_bar.progress(completed_chunks / total_chunks)
            status_text.write(f"Processed batch {completed_chunks}/{total_chunks} (HTTP {code or 'ERR'})")

            chunk_payloads = [item["payload"] for item in chunk_items]
            if not ok:
                warnings.append(f"Batch {chunk_idx + 1} failed with HTTP {code or 'ERR'}.")

            collected_reruns.extend(extract_rerun_items(body, chunk_payloads))

            b_logs, resp_rows = build_status_logs_and_responses(
                body=body,
                http_status=code,
                batch_label=f"batch_{chunk_idx + 1}",
                fallback_items=chunk_payloads,
            )
            all_logs.extend(b_logs)
            all_response_rows.extend(resp_rows)

    return all_logs, all_response_rows, warnings, collected_reruns


def render_log_and_table_outputs(key_prefix: str) -> None:
    """Renders status log controls (display toggle + download + clear) and dropdown data table."""
    log_lines = st.session_state.get("status_log_lines", [])
    response_rows = st.session_state.get("response_rows", [])

    if not log_lines and not response_rows:
        return

    log_text = "\n".join(log_lines)

    st.markdown("#### Status Log & Output Table")
    c1, c2, c3, _ = st.columns([1.2, 1.3, 1.2, 2.3])
    with c1:
        if st.button(
            "Hide Status Log" if st.session_state.show_status_log else "Show Status Log",
            key=f"toggle_log_{key_prefix}",
        ):
            st.session_state.show_status_log = not st.session_state.show_status_log
            st.rerun()
    with c2:
        st.download_button(
            label="Download Status Log",
            data=log_text,
            file_name="status_log.txt",
            mime="text/plain",
            key=f"dl_log_{key_prefix}",
        )
    with c3:
        if st.button("Clear History", key=f"clear_hist_{key_prefix}"):
            st.session_state.status_log_lines = []
            st.session_state.response_rows = []
            st.session_state.run_counter = 0
            st.rerun()

    if st.session_state.show_status_log and log_lines:
        st.code(log_text, language="text")

    with st.expander(f"Extracted Lead Data Table ({len(response_rows)} row(s))", expanded=False):
        if response_rows:
            st.dataframe(response_rows, use_container_width=True)
        else:
            st.write("No extracted lead rows available.")


st.title("Lead Intake & Triage Console")


backend_url = "http://localhost:8000"

tab_single, tab_bulk = st.tabs(["Single-Lead Form", "Bulk CSV Upload"])

with tab_single:
    st.subheader("Single-Lead Web Form")
    selected_source = st.selectbox("Select Source", options=SOURCE_OPTIONS)
    raw_text_input = st.text_area(
        "Unstructured Lead Text",
        height=150,
        placeholder="Paste an email, DM, form submission, or call transcript...",
    )

    b_col1, b_col2, _ = st.columns([1.3, 1.3, 3.4])
    with b_col1:
        submit_single = st.button("Submit Lead", type="primary", key="btn_submit_single")
    with b_col2:
        rerun_single = st.button(
            f"Rerun Failed ({len(st.session_state.rerun_queue)})",
            disabled=len(st.session_state.rerun_queue) == 0,
            key="btn_rerun_single",
        )

    if submit_single:
        if not raw_text_input.strip():
            st.error("Please enter non-empty lead text before submitting.")
        else:
            payload_list = [{"source": selected_source, "raw_text": raw_text_input}]
            with st.spinner("Sending POST /api/ingest..."):
                ok, status_code, body = post_ingest_batch(backend_url, payload_list)

            st.session_state.rerun_queue = extract_rerun_items(
                body, payload_list if not ok else []
            )
            logs, resp_rows = build_status_logs_and_responses(
                body=body,
                http_status=status_code,
                batch_label="single",
                fallback_items=payload_list,
            )
            append_results(logs, resp_rows)
            st.rerun()

    if rerun_single and st.session_state.rerun_queue:
        rerun_items = list(st.session_state.rerun_queue)
        with st.spinner("Retrying failed leads..."):
            ok, status_code, body = post_ingest_batch(backend_url, rerun_items)
        st.session_state.rerun_queue = extract_rerun_items(
            body, rerun_items if not ok else []
        )
        logs, resp_rows = build_status_logs_and_responses(
            body=body,
            http_status=status_code,
            batch_label="rerun",
            fallback_items=rerun_items,
        )
        append_results(logs, resp_rows)
        st.rerun()

    render_log_and_table_outputs("single")

with tab_bulk:
    st.subheader("Bulk CSV Upload")
    st.write("Required columns: `source`, `raw_text`. Optional column: `external_id`.")

    uploaded_csv = st.file_uploader("Upload `.csv` file", type=["csv"])
    warning_placeholder = st.empty()
    csv_warnings: list[str] = []

    if uploaded_csv is not None:
        try:
            headers, valid_rows, malformed_rows = parse_and_validate_csv(
                uploaded_csv.getvalue(),
                allowed_sources=SOURCE_OPTIONS,
            )
        except ValueError as exc:
            st.error(f"Header validation failed: {exc}")
            st.stop()

        st.info(
            f"Detected headers: `{headers}` | Valid rows: **{len(valid_rows)}** | "
            f"Isolated/skipped rows: **{len(malformed_rows)}**"
        )

        act_col1, act_col2, _ = st.columns([1.4, 1.4, 3.2])
        with act_col1:
            start_batch = st.button("Start Batch Ingestion", type="primary", key="btn_start_batch")
        with act_col2:
            rerun_batch = st.button(
                f"Rerun Failed ({len(st.session_state.rerun_queue)})",
                disabled=len(st.session_state.rerun_queue) == 0,
                key="btn_rerun_batch",
            )

        batch_size = 10
        max_workers = 1
        rate_delay = 1
        if start_batch:
            progress_bar = st.progress(0.0)
            status_text = st.empty()

            (
                batch_logs,
                batch_response_rows,
                batch_warnings,
                collected_reruns,
            ) = process_chunks_with_limits(
                base_url=backend_url,
                valid_rows=valid_rows,
                chunk_size=int(batch_size),
                max_concurrency=int(max_workers),
                rate_limit_delay_sec=float(rate_delay),
                progress_bar=progress_bar,
                status_text=status_text,
            )
            csv_warnings.extend(batch_warnings)
            st.session_state.rerun_queue = collected_reruns

            malformed_logs = [
                f"[csv_row_{m['row_num']}] {m['external_id'] or 'no_id'}: status={m['status']} ({m['reason']})"
                for m in malformed_rows
            ]
            append_results(malformed_logs + batch_logs, batch_response_rows)
            st.rerun()

        if rerun_batch and st.session_state.rerun_queue:
            rerun_items = list(st.session_state.rerun_queue)
            with st.spinner("Retrying failed leads..."):
                ok, status_code, body = post_ingest_batch(backend_url, rerun_items)
            st.session_state.rerun_queue = extract_rerun_items(
                body, rerun_items if not ok else []
            )
            logs, resp_rows = build_status_logs_and_responses(
                body=body,
                http_status=status_code,
                batch_label="rerun",
                fallback_items=rerun_items,
            )
            append_results(logs, resp_rows)
            st.rerun()

    render_log_and_table_outputs("bulk")

    if csv_warnings:
        warning_placeholder.warning(" | ".join(csv_warnings))
    else:
        warning_placeholder.empty()