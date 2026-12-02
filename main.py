from fastapi import FastAPI, HTTPException
import extractor
from extractor import DataItem

app = FastAPI()


@app.post("/ui/ingest")
def process_data(items: list[DataItem]):
    if not items:
        raise HTTPException(status_code=400, detail="Payload list cannot be empty.")

    extracted, to_be_reran, statuses = extractor.extract_data(items)
    status_summary = {
        "statuses": statuses,
        "rerun_count": len(to_be_reran),
        "to_be_reran": [item.model_dump() for item in to_be_reran],
    }
    return [status_summary, *extracted]

