from pydantic import BaseModel

import requests


data = [{
"source": "email",
"raw_text": "Hey team, I'm Rohan from Acme Logistics (rohan@acmelogistics.io). Looking"
" to automate our invoice processing ASAP. Budget around $8k, need something live"
" next month."
}]

res = requests.post(url = "http://localhost:8000/api/ingest", json = data)  

print(res.json())