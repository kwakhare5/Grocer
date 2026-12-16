"""FastAPI entry points for the local account connection slice."""

import hashlib
import hmac
import os
import re
import ssl
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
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

from grocer_backend.addresses import AddressMessage, AddressWorker
from grocer_backend.connect import Connect, ConnectAttempt
from grocer_backend.conversation_interpreter import GroqConversationInterpreter
from grocer_backend.scheduled_recovery import QStashRecovery, make_recovery_router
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
    preview_shopping_enabled: bool = False
    preview_shopper_number: str = field(default="", repr=False)
    preview_groq_enabled: bool = False
    preview_shared_shopping_enabled: bool = False
    groq_api_key: str = field(default="", repr=False)
    recovery: QStashRecovery | None = None
    preview_writes_until: datetime | None = None

    def __post_init__(self) -> None:
        deadline = self.preview_writes_until
        if deadline is not None and (
            not self.preview_shopping_enabled or self.recovery is None
            or deadline.utcoffset() is None or deadline > datetime.now(UTC) + timedelta(minutes=30)
        ):
            raise ValueError("Preview writes require one tester, scheduled recovery, and a deadline within 30 minutes.")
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
        if self.preview_shopping_enabled and (
            not self.whatsapp_phone_number_id or not self.verify_database_tls
            or not PHONE.fullmatch(self.preview_shopper_number)
        ):
            raise ValueError("Preview shopping requires a Meta test sender, verified DB TLS, and one tester.")
        if self.preview_groq_enabled and (not self.preview_shopping_enabled or not self.groq_api_key):
            raise ValueError("Preview Groq needs the existing shopping preview and a Groq key.")
        if self.preview_shared_shopping_enabled and not self.preview_groq_enabled:
            raise ValueError("Typed preview shopping needs the configured Groq adapter.")


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True)


class StartRequest(StrictModel):
    phone_number: str = Field(pattern=r"^\+91[6-9][0-9]{9}$")


class WhatsAppText(StrictModel):
    body: str


class ButtonReply(StrictModel):
    id: str


class InteractiveReply(StrictModel):
    type: str
    button_reply: ButtonReply | None = None


class WhatsAppMessage(StrictModel):
    interactive: InteractiveReply | None = None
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


def verified_messages(
    envelope: WhatsAppEnvelope, phone_number_id: str, *, shared_shopping_enabled: bool = False,
) -> list[tuple[str, str, str, str | None]]:
    if envelope.object != "whatsapp_business_account":
        return []
    messages: list[tuple[str, str, str, str | None]] = []
    button_pattern = r"(?:address|checkout|cart):[a-f0-9]{32}" if shared_shopping_enabled else r"(?:address|checkout):[a-f0-9]{32}"
    for entry in envelope.entry:
        for change in entry.changes:
            metadata = change.value.metadata
            if phone_number_id and (metadata is None or metadata.phone_number_id != phone_number_id):
                continue
            for message in change.value.messages:
                if not PHONE.fullmatch(message.sender):
                    continue
                if message.type == "text" and message.text is not None:
                    messages.append((message.id, message.sender, message.text.body.strip(), None))
                reply = message.interactive
                if (message.type == "interactive" and reply and reply.type == "button_reply"
                        and reply.button_reply and re.fullmatch(button_pattern, reply.button_reply.id)):
                    messages.append((message.id, message.sender, "", reply.button_reply.id.removeprefix("address:")))
    return messages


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
    address_transport: httpx.AsyncBaseTransport | None = None,
    groq_transport: httpx.AsyncBaseTransport | None = None,
    cart_writes_enabled: bool = False,
    address_writes_enabled: bool = False,
    checkout_simulation: bool = False,
    shared_shopping_enabled: bool | None = None,
) -> FastAPI:
    isolated_shopping = pool is not None and all(
        isinstance(transport, httpx.MockTransport)
        for transport in (token_transport, address_transport, groq_transport, whatsapp_transport)
    )
    if shared_shopping_enabled is True and (
        not isolated_shopping or settings.preview_shopping_enabled or checkout_simulation
    ):
        raise ValueError("Explicit shared shopping qualification needs isolated HTTP transports.")
    if shared_shopping_enabled is None:
        shared_shopping_enabled = settings.preview_shared_shopping_enabled or (
            isolated_shopping and not settings.preview_shopping_enabled and not checkout_simulation
        )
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

    def make_addresses(db: asyncpg.Pool | None) -> AddressWorker | None:
        enabled = settings.preview_shopping_enabled or address_transport is not None
        if not enabled or db is None or reply_encryption is None:
            return None
        use_groq = settings.preview_groq_enabled or groq_transport is not None
        intent = GroqConversationInterpreter(settings.groq_api_key, groq_transport) if use_groq else None
        worker = AddressWorker(
            db, settings.connect_secret, reply_encryption,
            SwiggyAuthorization(settings.swiggy_client_id, settings.connect_secret),
            address_transport,
            preview_shopper=settings.preview_shopper_number if settings.preview_shopping_enabled else None,
            intent=intent,
            cart_writes_enabled=cart_writes_enabled,
            address_writes_enabled=address_writes_enabled,
            checkout_simulation=checkout_simulation,
            preview_writes_until=settings.preview_writes_until,
            shared_shopping_enabled=shared_shopping_enabled,
        )
        outbound = make_delivery(db)
        if outbound:
            worker.configure_delivery(outbound)
        return worker

    addresses = make_addresses(pool)
    callback = make_callback(pool)
    connect = make_connect(pool) if pool is not None else None
    delivery = make_delivery(pool)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        nonlocal connect, callback, delivery, addresses
        if pool is not None:
            yield
            return
        db_tls = ssl.create_default_context() if settings.verify_database_tls else None
        async with asyncpg.create_pool(
            settings.database_url, min_size=1, max_size=5, ssl=db_tls
        ) as live_pool:
            if settings.preview_shopping_enabled and not await live_pool.fetchval(
                """
                SELECT current_schema() = 'grocer_preview'
                    AND to_regclass('grocer_preview.shopping_state') IS NOT NULL
                    AND to_regclass('grocer_preview.shopping_inbox') IS NOT NULL
                """
            ):
                raise RuntimeError("Apply the reviewed shopping migration to the preview schema first.")
            connect = make_connect(live_pool)
            delivery = make_delivery(live_pool)
            addresses = make_addresses(live_pool)
            callback = make_callback(live_pool)
            try:
                yield
            finally:
                connect = None
                callback = None
                delivery = None
                addresses = None

    def store() -> Connect:
        if connect is None:
            raise HTTPException(status_code=503, detail="Connect temporarily unavailable.")
        return connect

    async def run_connect_queue() -> dict[str, int | list[str]]:
        result = await store().process_pending()
        if addresses is not None:
            await addresses.process_pending()
            await addresses.recover_checkout_and_delivery()
            await addresses.recover_deletions()
        if delivery is not None:
            on_outcome = addresses.record_cart_reply_outcome if addresses is not None else None
            result.update(await delivery.deliver_pending(settings.connect_secret, on_outcome=on_outcome))
        return result

    app = FastAPI(lifespan=lifespan)
    if settings.recovery is not None:
        app.include_router(make_recovery_router(settings.recovery, run_connect_queue))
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
        attempts = []
        address_messages = []
        for event_id, sender, text, button in verified_messages(
            envelope, settings.whatsapp_phone_number_id, shared_shopping_enabled=shared_shopping_enabled,
        ):
            match = CONNECT_COMMAND.fullmatch(text)
            if match:
                attempts.append(ConnectAttempt(event_id, sender, match[1]))
            elif addresses is not None and addresses.accepts(sender) and (button or addresses.accepts_message(text)):
                address_messages.append(AddressMessage(event_id, sender, text, button))
        if attempts:
            await store().save(attempts)
        if addresses is not None and address_messages:
            await addresses.save(address_messages)
        if (attempts or address_messages) and settings.process_connect_after_webhook and delivery is not None:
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
    deadline = os.environ.get("GROCER_PREVIEW_WRITES_UNTIL", "")
    recovery = (
        os.environ.get("GROCER_QSTASH_RECOVERY_URL", ""),
        os.environ.get("QSTASH_CURRENT_SIGNING_KEY", ""),
        os.environ.get("QSTASH_NEXT_SIGNING_KEY", ""),
    )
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
            preview_shopping_enabled=os.environ.get("GROCER_PREVIEW_SHOPPING_ENABLED") == "true",
            preview_shopper_number=os.environ.get("GROCER_PREVIEW_SHOPPER_NUMBER", "").removeprefix("+"),
            preview_groq_enabled=os.environ.get("GROCER_PREVIEW_GROQ_ENABLED") == "true",
            preview_shared_shopping_enabled=os.environ.get("GROCER_PREVIEW_SHARED_SHOPPING") == "true",
            groq_api_key=os.environ.get("GROQ_API_KEY", ""),
            recovery=QStashRecovery(*recovery) if any(recovery) else None,
            preview_writes_until=datetime.fromisoformat(deadline) if deadline else None,
        )
    )
