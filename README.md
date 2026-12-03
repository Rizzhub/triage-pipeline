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
├── dashboard.py          # Standalone Streamlit triage & review dashboard (60s live sync)
├── db.py                 # Database helpers (filter_duplicates, save_outputs, fetch_outputs, etc.)
├── extractor.py          # DataItem schema and LLM extraction/validation logic
├── enrichment.py         # External / DNS / website enrichment step
├── triage.py             # Deterministic lead status routing (AUTO_QUALIFIED, NEEDS_REVIEW, etc.)
├── webhook_tester.py     # Webhook POST verification helper (test_webhook_post)
└── webhook_config.json   # Shared webhook URL configuration
```

---

## Configuration

Set environment variables (via shell or `.env`) as needed:

| Variable | Description | Default |
| :--- | :--- | :--- |
| `DATABASE_URL` | PostgreSQL / Supabase connection string | — |
| `BACKEND_URL` | Base URL for the FastAPI backend | `http://localhost:8000` |
| `DASHBOARD_URL` | URL linked from `livesite.py` to open the triage dashboard | `http://localhost:8502` |
| `WEBHOOK_URL` | Fallback outbound webhook URL when `webhook_config.json` is absent/empty | WebhookRelay default URL |

Example `webhook_config.json`:

```json
{
  "webhook_url": "[https://bin.webhookrelay.com/v1/webhooks/3f2e3388-473c-4950-8441-522097d3069e](https://bin.webhookrelay.com/v1/webhooks/3f2e3388-473c-4950-8441-522097d3069e)"
}
```

---

## Running Locally

Start each service in its own terminal (or process manager):

```bash
# 1. FastAPI backend
uvicorn main:app --reload --host 0.0.0.0 --port 8000

# 2. Lead intake app
streamlit run livesite.py --server.port 8501

# 3. Standalone triage dashboard
streamlit run dashboard.py --server.port 8502
```

---

## API Endpoints (`main.py`)

* **`POST /ui/ingest`**
  * **Body**: `list[DataItem]` (`[{"source": "email", "raw_text": "...", "external_id": "optional"}]`)
  * **Behavior**: Deduplicates, extracts, enriches, triages, saves outputs to the database, and returns `status_summary` (`statuses`, `rerun_count`, `to_be_reran`).
* **`POST /api/ingest`**
  * **Body**: `DataItem` (with optional `webhook_url` query/parameter override)
  * **Behavior**: Runs `process_data([item], send_to_hook=True, webhook_url=webhook_url)`, posts triaged `leads` to the resolved webhook URL, and returns `status_summary` plus webhook delivery metadata.

---

## Deployment Notes

* **Render / VM / Container Hosting**: Run `main.py`, `livesite.py`, and `dashboard.py` as separate services or processes with `DATABASE_URL`, `BACKEND_URL`, `DASHBOARD_URL`, and `WEBHOOK_URL` configured in the environment.
* **Serverless / Ephemeral Filesystems**: Avoid serverless platforms like Vercel for long-running Streamlit WebSocket sessions; if running across separate containers without shared disk, prefer environment variables or database-backed config over relying solely on local `webhook_config.json` writes.