import hashlib
import hmac
import logging
import os

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
MAX_BODY_BYTES = 1_048_576


@app.get('/api/whatsapp/webhook', response_class=PlainTextResponse)
async def verify_webhook(request: Request) -> str:
    expected = os.environ.get('WHATSAPP_VERIFY_TOKEN')
    if not expected:
        raise HTTPException(status_code=503)
    supplied = request.query_params.get('hub.verify_token', '')
    challenge = request.query_params.get('hub.challenge')
    if (request.query_params.get('hub.mode') != 'subscribe' or not challenge
            or not hmac.compare_digest(supplied.encode(), expected.encode())):
        raise HTTPException(status_code=403)
    return challenge


@app.post('/api/whatsapp/webhook')
async def receive_webhook(request: Request) -> dict[str, str]:
    secret = os.environ.get('WHATSAPP_APP_SECRET')
    if not secret:
        raise HTTPException(status_code=503)
    digest = hmac.new(secret.encode(), digestmod=hashlib.sha256)
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise HTTPException(status_code=413)
        digest.update(chunk)
    supplied = request.headers.get('X-Hub-Signature-256', '')
    expected = 'sha256=' + digest.hexdigest()
    if not hmac.compare_digest(supplied.encode(), expected.encode()):
        raise HTTPException(status_code=403)
    logging.getLogger('uvicorn.error').info('Verified WhatsApp webhook received')
    return {'status': 'received'}
