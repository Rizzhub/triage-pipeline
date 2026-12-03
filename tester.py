from pydantic import BaseModel

import requests

#for testing only

data = {
"source": "email",
"raw_text": "Hey team, I'm Rohan from Acme Logistics (rohan@acmelogistics.io). Looking"
" to automate our invoice processing ASAP. Budget around $8k, need something live"
" next month."
}

requests.post(url = "https://triage-pipeline-api1.onrender.com/api/ingest", json = data)  

    