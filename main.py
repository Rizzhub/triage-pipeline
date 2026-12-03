from fastapi import FastAPI, HTTPException
import requests
import extractor
from enrichment import enrich_content
from extractor import DataItem
from triage import triage

app = FastAPI()


@app.post("/ui/ingest")
def process_data(items:list[DataItem]):

    if not items:
        raise HTTPException(status_code=400, detail="Payload list cannot be empty.")

    # 1) LLM extraction + validation
    extracted, to_be_reran, statuses = extractor.extract_data(items)

    # 2) Live DNS / website enrichment (never raises; failures land in enrichment_errors)
    enriched = enrich_content(extracted)

    # 3) Deterministic routing: needs BOTH lists, in the same order
    leads = triage(extracted, enriched)

    status_summary = {
        "statuses": statuses,
        "rerun_count": len(to_be_reran),
        "to_be_reran": [item.model_dump() for item in to_be_reran],
    }
    print(leads)
    requests.post("https://bin.webhookrelay.com/v1/webhooks/3f2e3388-473c-4950-8441-522097d3069e", json = leads)

    return [status_summary, *leads]

