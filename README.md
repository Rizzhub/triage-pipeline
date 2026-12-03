# Lead Intake & Triage Pipeline

A decoupled lead ingestion, extraction, enrichment, routing, and review system built with **FastAPI**, **Streamlit**, **PostgreSQL / Supabase**, and configurable webhook delivery.

---

## Architecture Overview

The pipeline separates **intake**, **backend processing/routing**, and **human-in-the-loop review** across distinct entrypoints while sharing a PostgreSQL/Supabase persistence layer and `webhook_config.json`:

* **Lead Intake App (`livesite.py`)**: Dedicated Streamlit UI for **Single Lead**, **Bulk CSV** (`source`, `raw_text`, optional `external_id`), and **POST** webhook configuration/testing. Posts batches to `POST /ui/ingest` and links out to the standalone triage dashboard.
* **FastAPI Backend (`main.py`)**: Exposes `POST /ui/ingest` (batch UI ingestion) and `POST /api/ingest` (single-item ingestion with optional outbound webhook dispatch), running deduplication (`filter_duplicates`), extraction (`extractor`), enrichment (`enrichment`), routing (`triage`), and persistence (`save_outputs`).
* **Triage Dashboard (`dashboard.py`)**: Standalone Streamlit review app connecting directly to the database (`fetch_outputs`, `update_output_record`, `clear_all_records`) with status filtering, metrics, row selection preserved by `uid`, `NEEDS_REVIEW` inline editing/approval/rejection, CSV export, and a toggleable `60s` live-sync fragment (`@st.fragment(run_every="60s")`).
* **Shared Webhook Config (`webhook_config.json`)**: JSON file read dynamically by `main.py` and updated atomically (`os.replace`) from `livesite.py` so webhook changes take effect across processes without importing Streamlit into FastAPI.

---

## Project Structure

```text
.
├── main.py               # FastAPI service (/ui/ingest and /api/ingest)
├── livesite.py           # Streamlit lead intake UI (Single Lead, Bulk CSV, POST)
├── dashboard.py          # Standalone Streamlit