import os
import time
import logging
from fastapi import FastAPI, Header, HTTPException, status
from pydantic import BaseModel, EmailStr
from openai import OpenAI, RateLimitError


from dotenv import load_dotenv
load_dotenv()
#
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("EnterpriseAutomationBridge")

app = FastAPI(title="Enterprise n8n and FastAPI Bridge", version="2.0")


client = OpenAI(
    api_key=os.getenv("GEMINI_API_KEY", "api_keyy_here"),
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/"
)


PROCESSED_REQUESTS = {}

class AutomationRequest(BaseModel):
    user_email: EmailStr
    request_text: str

@app.post("/api/v1/process")
def process_automation(
    payload: AutomationRequest, 
    x_idempotency_key: str = Header(None, description="Unique key to prevent duplicate processing under load")
):
    
    if x_idempotency_key:
        if x_idempotency_key in PROCESSED_REQUESTS:
            logger.warning(f"Duplicate request intercepted via Idempotency Key: {x_idempotency_key}")
            return {
                "status": "cached_duplicate_prevented",
                "message": "Duplicate request detected under load. Returning cached state safely.",
                "cached_result": PROCESSED_REQUESTS[x_idempotency_key]
            }

    
    max_retries = 3
    backoff_factor = 2
    attempt = 0

    while attempt < max_retries:
        try:
            logger.info(f"Processing request for {payload.user_email} (Attempt {attempt + 1})")
            
            completion = client.chat.completions.create(
                model="gemini-2.5-flash", 
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are an enterprise support operations classifier. Analyze the user request and return "
                            "a structured JSON format containing: 'category' (Technical, Billing, General), "
                            "'urgency' (High, Medium, Low), and a professional 'suggested_reply'."
                        )
                    },
                    {"role": "user", "content": payload.request_text}
                ],
                temperature=0.2
            )
            
            ai_response = completion.choices[0].message.content

            result = {
                "status": "success",
                "client_email": payload.user_email,
                "original_request": payload.request_text,
                "ai_analysis": ai_response,
                "processed_at": time.time()
            }

            
            if x_idempotency_key:
                PROCESSED_REQUESTS[x_idempotency_key] = result

            return result

        except RateLimitError as rle:
            attempt += 1
            sleep_time = backoff_factor ** attempt
            logger.warning(f"AI Rate limit hit. Backing off for {sleep_time} seconds... (Attempt {attempt}/{max_retries})")
            if attempt == max_retries:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS, 
                    detail="AI provider rate limit exceeded after maximum retry attempts."
                )
            time.sleep(sleep_time)

        except Exception as e:
            logger.error(f"Critical execution failure: {str(e)}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, 
                detail=f"Pipeline processing failed: {str(e)}"
            )