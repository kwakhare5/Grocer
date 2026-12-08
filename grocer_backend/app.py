"""FastAPI entry points for the local account connection slice."""

import hashlib
import hmac
import os
import re
import ssl
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import asyncpg
import httpx
from cryptography.fernet import Fernet
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from grocer_backend.connect import Connect, ConnectAttempt
from grocer_backend.swiggy_oauth import (
    OAuthExchangeFailed,
    OAuthRequestUnavailable,
    SwiggyAuthorization,
    SwiggyCallback,
)
from grocer_backend.whatsapp_delivery import WhatsAppDelivery

WEB = Path(__file__).resolve().parents[1] / "web"
MAX_WEBHOOK_BYTES = 262_144
CONNECT_COMMAND = re.compile(r"connect ([A-Za-z0-9_-]{32})")
OAUTH_STATE = re.compile(r"[A-Za-z0-9_-]{43}")
PHONE = re.compile(r"91[6-9][0-9]{9}")


@dataclass(frozen=True)
class Settings:
    whatsapp_number: str
    app_secret: str
    connect_secret: str
    job_secret: str
    verify_token: str
    database_url: str = ""
    verify_database_tls: bool = False
    swiggy_client_id: str = ""
    token_encryption_key: str = ""
    whatsapp_access_token: str = ""
    whatsapp_phone_number_id: str = ""
    process_connect_after_webhook: bool = False

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[1-9][0-9]{7,14}", self.whatsapp_number):
            raise ValueError("Set a valid international WhatsApp business number in configuration.")
        if not all((self.app_secret, self.connect_secret, self.job_secret, self.verify_token)):
            raise ValueError("Set all WhatsApp and connect secrets in configuration.")
        if self.whatsapp_phone_number_id and not re.fullmatch(
            r"[0-9]+", self.whatsapp_phone_number_id
        ):
            raise ValueError("Set the numeric Meta Phone Number ID.")
        if (self.whatsapp_access_token or self.whatsapp_phone_number_id) and not all((
            self.whatsapp_access_token, self.whatsapp_phone_number_id,
            self.token_encryption_key, self.swiggy_client_id,
        )):
            raise ValueError("Set both WhatsApp credentials, the Swiggy client ID, and encryption.")


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True)


class StartRequest(StrictModel):
    phone_number: str = Field(pattern=r"^\+91[6-9][0-9]{9}$")


class WhatsAppText(StrictModel):
    body: str


class WhatsAppMessage(StrictModel):
    id: str = Field(min_length=1, max_length=256)
    sender: str = Field(alias="from", min_length=1, max_length=32)
    type: str
    text: WhatsAppText | None = None


class WhatsAppMetadata(StrictModel):
    phone_number_id: str


class WhatsAppValue(StrictModel):
    metadata: WhatsAppMetadata | None = None
    messages: list[WhatsAppMessage] = Field(default_factory=list)


class WhatsAppChange(StrictModel):
    value: WhatsAppValue


class WhatsAppEntry(StrictModel):
    changes: list[WhatsAppChange]


class WhatsAppEnvelope(StrictModel):
    object: str
    entry: list[WhatsAppEntry]


async def webhook_body(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_WEBHOOK_BYTES:
            raise HTTPException(status_code=413, detail="Webhook too large.")
        body.extend(chunk)
    return bytes(body)


def connect_attempts(envelope: WhatsAppEnvelope, phone_number_id: str) -> list[ConnectAttempt]:
    if envelope.object != "whatsapp_business_account":
        return []
    attempts: list[ConnectAttempt] = []
    for entry in envelope.entry:
        for change in entry.changes:
            metadata = change.value.metadata
            if phone_number_id and (metadata is None or metadata.phone_number_id != phone_number_id):
                continue
            for message in change.value.messages:
                if message.type != "text" or message.text is None:
                    continue
                match = CONNECT_COMMAND.fullmatch(message.text.body.strip())
                if match and PHONE.fullmatch(message.sender):
                    attempts.append(ConnectAttempt(message.id, message.sender, match[1]))
    return attempts


def callback_page(message: str, status: int) -> HTMLResponse:
    # All messages below are fixed strings. The script removes OAuth parameters
    # from the address bar before the shopper navigates away.
    return HTMLResponse(
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>Grocer sign-in</title><h1>{message}</h1>'
        '<p><a href="/">Back to Grocer</a></p>'
        '<script src="/assets/callback.js"></script></html>',
        status_code=status,
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; frame-ancestors 'none'",
        },
    )


def create_app(
    settings: Settings,
    pool: asyncpg.Pool | None = None,
    *,
    token_transport: httpx.AsyncBaseTransport | None = None,
    whatsapp_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    encryption = Fernet(settings.token_encryption_key.encode()) if settings.token_encryption_key else None

    def make_callback(db: asyncpg.Pool | None) -> SwiggyCallback | None:
        if db is None or encryption is None or not settings.swiggy_client_id:
            return None
        return SwiggyCallback(
            db, SwiggyAuthorization(settings.swiggy_client_id, settings.connect_secret),
            encryption, token_transport,
        )

    reply_encryption = encryption if settings.whatsapp_access_token else None

    def make_delivery(db: asyncpg.Pool | None) -> WhatsAppDelivery | None:
        if db is None or reply_encryption is None:
            return None
        return WhatsAppDelivery(
            db, reply_encryption, settings.whatsapp_phone_number_id,
            settings.whatsapp_access_token, whatsapp_transport,
        )

    def make_connect(db: asyncpg.Pool) -> Connect:
        return Connect(db, settings.connect_secret, settings.swiggy_client_id, reply_encryption)

    callback = make_callback(pool)
    connect = make_connect(pool) if pool is not None else None
    delivery = make_delivery(pool)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        nonlocal connect, callback, delivery
        if pool is not None:
            yield
            return
        db_tls = ssl.create_default_context() if settings.verify_database_tls else None
        async with asyncpg.create_pool(
            settings.database_url, min_size=1, max_size=5, ssl=db_tls
        ) as live_pool:
            connect = make_connect(live_pool)
            delivery = make_delivery(live_pool)
            callback = make_callback(live_pool)
            try:
                yield
            finally:
                connect = None
                callback = None
                delivery = None

    def store() -> Connect:
        if connect is None:
            raise HTTPException(status_code=503, detail="Connect temporarily unavailable.")
        return connect

    async def run_connect_queue() -> dict[str, int | list[str]]:
        result = await store().process_pending()
        if delivery is not None:
            result.update(await delivery.deliver_pending())
        return result

    app = FastAPI(lifespan=lifespan)
    app.mount("/assets", StaticFiles(directory=WEB), name="assets")

    @app.get("/", include_in_schema=False, response_model=None)
    async def landing(request: Request, background: BackgroundTasks):
        query = request.query_params
        if not any(name in query for name in ("state", "code", "error")):
            return FileResponse(WEB / "index.html")

        state, code, error = query.get("state"), query.get("code"), query.get("error")
        if (
            any(len(query.getlist(name)) > 1 for name in ("state", "code", "error"))
            or state is None or not OAUTH_STATE.fullmatch(state)
            or (code is None) == (error is None)
            or (code is not None and (not code or len(code) > 4096))
        ):
            return callback_page("This sign-in link is invalid. Start again in Grocer.", 400)
        if callback is None:
            return callback_page("Sign-in is temporarily unavailable. Try again later.", 503)
        try:
            await callback.complete(state, code)
        except OAuthRequestUnavailable:
            return callback_page("This sign-in link is no longer active. Start again in Grocer.", 400)
        except OAuthExchangeFailed:
            return callback_page("Swiggy sign-in could not be completed. Start again in Grocer.", 502)
        except (asyncpg.PostgresError, OSError, TimeoutError):
            return callback_page("Grocer could not save your connection. Start again in Grocer.", 503)
        if error is not None:
            return callback_page("Swiggy sign-in did not finish. Start again in Grocer.", 400)
        if settings.process_connect_after_webhook and delivery is not None:
            background.add_task(run_connect_queue)
        return callback_page("Swiggy is connected. You can return to WhatsApp.", 200)

    @app.post("/api/connect/start")
    async def start(payload: StartRequest) -> JSONResponse:
        url = await store().start(payload.phone_number, settings.whatsapp_number)
        return JSONResponse({"whatsapp_url": url}, headers={"Cache-Control": "no-store"})

    @app.get("/api/whatsapp/webhook")
    async def verify(
        mode: Annotated[str, Query(alias="hub.mode")] = "",
        token: Annotated[str, Query(alias="hub.verify_token")] = "",
        challenge: Annotated[str, Query(alias="hub.challenge")] = "",
    ) -> PlainTextResponse:
        if mode != "subscribe" or not challenge or not hmac.compare_digest(
            token.encode(), settings.verify_token.encode()
        ):
            raise HTTPException(status_code=403, detail="Webhook verification failed.")
        return PlainTextResponse(challenge)

    @app.post("/api/whatsapp/webhook")
    async def receive(
        request: Request,
        background: BackgroundTasks,
        signature: Annotated[str, Header(alias="X-Hub-Signature-256")] = "",
    ) -> dict[str, bool]:
        body = await webhook_body(request)
        digest = hmac.new(settings.app_secret.encode(), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature.encode(), f"sha256={digest}".encode()):
            raise HTTPException(status_code=403, detail="Webhook signature invalid.")
        try:
            envelope = WhatsAppEnvelope.model_validate_json(body)
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail="Webhook payload invalid.") from exc
        attempts = connect_attempts(envelope, settings.whatsapp_phone_number_id)
        if attempts:
            await store().save(attempts)
            if settings.process_connect_after_webhook and delivery is not None:
                background.add_task(run_connect_queue)
        return {"accepted": True}

    @app.post("/internal/connect/process")
    async def process(
        authorization: Annotated[str, Header()] = "",
    ) -> dict[str, int | list[str]]:
        if not hmac.compare_digest(
            authorization.encode(), f"Bearer {settings.job_secret}".encode()
        ):
            raise HTTPException(status_code=403, detail="Job authorization invalid.")
        return await run_connect_queue()

    return app


def create_from_env() -> FastAPI:
    return create_app(
        Settings(
            whatsapp_number=os.environ["NEXT_PUBLIC_WHATSAPP_NUMBER"].removeprefix("+"),
            app_secret=os.environ["WHATSAPP_APP_SECRET"],
            connect_secret=os.environ["GROCER_CONNECT_SECRET"],
            job_secret=os.environ["GROCER_JOB_SECRET"],
            verify_token=os.environ["WHATSAPP_VERIFY_TOKEN"],
            database_url=os.environ["DATABASE_URL"],
            verify_database_tls=os.environ.get("GROCER_DATABASE_TLS_VERIFY") == "true",
            swiggy_client_id=os.environ.get("SWIGGY_CLIENT_ID", ""),
            token_encryption_key=os.environ.get("GROCER_TOKEN_ENCRYPTION_KEY", ""),
            whatsapp_access_token=os.environ.get("WHATSAPP_ACCESS_TOKEN", ""),
            whatsapp_phone_number_id=os.environ.get("WHATSAPP_PHONE_NUMBER_ID", ""),
            process_connect_after_webhook=os.environ.get("GROCER_PREVIEW_AUTO_PROCESS") == "true",
        )
    )
