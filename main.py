import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
import requests

from db import filter_duplicates, save_outputs
from enrichment import enrich_content
import extractor
from extractor import DataItem
from triage import triage

app = FastAPI()



def get_webhook():
    with open("param.json") as f:
        params = json.load(f)
        return params["webhook_url"]

def process_data(
    items: list[DataItem],
    send_to_hook: bool = False,
    webhook_url: str | None = None,
) -> dict[str, Any]:
    if not items:
        raise HTTPException(status_code=400, detail="Payload list cannot be empty.")

    raw_items = [item.model_dump() for item in items]
    unique_items, _ = filter_duplicates(raw_items)

    if not unique_items:
        return {
            "statuses": [],
            "rerun_count": 0,
            "to_be_reran": [],
        }

    filtered_data_items = [DataItem(**d) for d in unique_items]

    # 1) LLM extraction + validation
    extracted, to_be_reran, statuses = extractor.extract_data(filtered_data_items)

    # 2) Live DNS / website enrichment (never raises; failures land in enrichment_errors)
    enriched = enrich_content(extracted)

    # 3) Deterministic routing: needs BOTH lists, in the same order
    leads = triage(extracted, enriched)

    save_outputs(leads)

    status_summary: dict[str, Any] = {
        "statuses": statuses,
        "rerun_count": len(to_be_reran),
        "to_be_reran": [item.model_dump() for item in to_be_reran],
    }

    if send_to_hook:
        target_url = get_webhook()
        if target_url:
            try:
                resp = requests.post(target_url, json=leads, timeout=15.0)
                status_summary["webhook_url"] = target_url
                status_summary["webhook_status"] = resp.status_code
                status_summary["webhook_ok"] = resp.ok
            except requests.RequestException as exc:
                status_summary["webhook_url"] = target_url
                status_summary["webhook_ok"] = False
                status_summary["webhook_error"] = str(exc)

    return status_summary


@app.post("/ui/ingest")
def ingest_ui(items: list[DataItem]):
    return process_data(items, send_to_hook=False)


@app.post("/api/ingest")
def ingest_api(item: DataItem, webhook_url: str | None = None):
    _ = process_data([item], send_to_hook=True, webhook_url=webhook_url)