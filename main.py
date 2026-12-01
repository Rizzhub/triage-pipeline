import os
import sys

from dotenv import load_dotenv
from google import genai


def main() -> None:
    load_dotenv()


    content ={ "source": "email",
"raw_text": "Hey team, I'm Rohan from Acme Logistics (rohan@acmelogistics.io). Looking "
"to automate our invoice processing ASAP. Budget around $8k, need something live"
"next month."
}



    demand = "Extract contact_name, company_name, company_domain, e-mail, intent(Sales, Partnership, support, spam, or unknown)," \
    " urgency(HIGH, MED, LOW), budget," \
    " and write summary from this message in JSON scheme. Dont assume info not provided"



    """{
    "lead_id": "string",
    "status": "AUTO_QUALIFIED | NEEDS_REVIEW | REJECTED",
    "extracted": {
    "contact_name": "string | null",
    "email": "string | null",
    "company_name": "string | null",
    "company_domain": "string | null",
    "intent": "SALES | PARTNERSHIP | SUPPORT | SPAM | UNKNOWN",
    "urgency": "HIGH | MEDIUM | LOW",
    "budget": "string | null",
    "summary": "string",
    "confidence_score": 0.92,
    "missing_fields": []
    },
    "enrichment": {
    "domain_valid": true,
    "is_free_email": false,
    "website_live": true,
    "website_status_code": 200,
    "website_title": "string | null",
    "enrichment_errors": []
    },
    "routing_reason":"""


    api_key = os.getenv("GEMINI_API_KEY")
    client = genai.Client(api_key=api_key)

    prompt = str(content) + " \n " + demand
    

    response = client.models.generate_content(
        model=os.getenv("GEMINI_MODEL"),
        contents=prompt,
    )


    if response.text is None:
        raise RuntimeError("Gemini returned no text.")

    print(response.text)


if __name__ == "__main__":
    main()