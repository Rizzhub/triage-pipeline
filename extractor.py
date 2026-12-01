import os
import sys
import json
from dotenv import load_dotenv
from google import genai


def main() -> None:
    load_dotenv()


    content = [{ "source": "dm",
"raw_text": "Subject: Custom Speech-to-Text Model Inquiry for Gujarati Dialects — Stark Factories\n\nHi ChiSquareX Team,\n\nI’m Xach, CEO at Stark Factories. We are looking to procure or commission a custom Speech-to-Text (STT) model capable of accurately identifying and transcribing regional Gujarati dialects for our upcoming production deployment.\n\nWe have a very high budget allocated for this and are ready to move forward immediately if your team can support these dialect-specific accuracy requirements. Could we set up a call this week to discuss feasibility, timelines, and pricing?\n\nYou can reach me directly at xach@yahoo.com.\n\nBest,\nXach\nCEO, Stark Factories\nxach@yahoo.com"
}, ]



    demand = "Extract each messages' contact_name, company_name, company_domain(company website , not email-domains), e-mail, intent(Sales, Partnership, support, spam, or unknown)," \
    " urgency(HIGH, MED, LOW), budget(currency numerical)," \
    " and write summary(Purpose, 2 short sentence) from this message, return JSON. Dont assume info not provided(say null)"


    api_key = os.getenv("GEMINI_API_KEY")
    client = genai.Client(api_key=api_key)

    prompt = str(content) + " \n " + demand
    

    response = client.models.generate_content(
        model=os.getenv("GEMINI_MODEL"),
        contents=prompt,
    )


    if response.text is None:
        raise RuntimeError("Gemini returned no text.")
    
    jsontext = response.text
    jsontext = jsontext[jsontext.find('['):jsontext.rfind(']')+1]
    extracted = json.loads(jsontext)
    print(extracted)

if __name__ == "__main__":
    main()