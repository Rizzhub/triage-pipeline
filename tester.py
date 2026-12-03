from pydantic import BaseModel

import requests

#for testing only

data = {
"source": "email",
"raw_text": "Hey team, I'm Rohan from Acme Logistics (rohan@acmelogistics.io). Looking"
" to automate our invoice processing ASAP. Budget around $8k, need something live"
" next month."
}

res = requests.post(url = "http://localhost:8000/api/ingest/?webhook_url=https%3A%2F%2Fbin.webhookrelay.com%2Fv1%2Fwebhooks%2F3eeabd77-a354-4ad6-8afd-2d158b6e2931", json = data)  

print(res.json())