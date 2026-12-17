import hashlib
import hmac
import json
from collections.abc import Awaitable, Callable

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, Response

MAX_WEBHOOK_BYTES = 1024 * 1024


class IntakeUnavailable(Exception):
    pass


class InvalidWebhookPayload(Exception):
    pass


def create_webhook_router(
    app_secret: str,
    verify_token: str,
    accept: Callable[[bytes], Awaitable[None]],
) -> APIRouter:
    if not app_secret or not verify_token:
        raise ValueError("Webhook credentials must not be empty")

    router = APIRouter()
    secret = app_secret.encode("utf-8")
    token = verify_token.encode("utf-8")

    @router.get("/webhook")
    async def verify(request: Request) -> Response:
        params = request.query_params
        modes = params.getlist("hub.mode")
        tokens = params.getlist("hub.verify_token")
        challenges = params.getlist("hub.challenge")
        if (
            modes == ["subscribe"]
            and len(tokens) == 1
            and len(challenges) == 1
            and hmac.compare_digest(tokens[0].encode("utf-8"), token)
        ):
            return PlainTextResponse(challenges[0])
        return Response(status_code=403)

    @router.post("/webhook")
    async def receive(request: Request) -> Response:
        signatures = request.headers.getlist("x-hub-signature-256")
        if len(signatures) != 1:
            return Response(status_code=401)
        signature = signatures[0]
        if (
            len(signature) != 71
            or not signature.startswith("sha256=")
            or any(c not in "0123456789abcdef" for c in signature[7:])
        ):
            return Response(status_code=401)

        body = bytearray()
        async for chunk in request.stream():
            if len(chunk) > MAX_WEBHOOK_BYTES - len(body):
                return Response(status_code=413)
            body.extend(chunk)
        raw = bytes(body)
        expected = hmac.new(secret, raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature[7:], expected):
            return Response(status_code=401)
        try:
            payload = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            return Response(status_code=400)
        if not isinstance(payload, dict):
            return Response(status_code=400)
        try:
            await accept(raw)
        except InvalidWebhookPayload:
            return Response(status_code=400)
        except IntakeUnavailable:
            return Response(status_code=503)
        return Response(status_code=200)

    return router
