import asyncio
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

import asyncpg
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from app.connect import ConnectService, OAuthProvider, create_connect_router
from app.pending import PendingHandoff
from app.queue import WorkQueue
from app.webhook import IntakeUnavailable, create_webhook_router
from app.whatsapp_intake import WhatsAppIntake
from app.worker import ConnectWorker, Outbound

web = Path(__file__).resolve().parent.parent / "web"


@dataclass(frozen=True)
class RuntimeSettings:
    database_url: str = field(repr=False)
    whatsapp_number: str
    whatsapp_phone_number_id: str
    oauth_client_id: str
    token_key: bytes = field(repr=False)
    webhook_secret: str = field(repr=False)
    webhook_verify_token: str = field(repr=False)
    dedupe_key: bytes = field(repr=False)
    effect_key: bytes = field(repr=False)


def create_app(
    settings: RuntimeSettings | None = None,
    provider: OAuthProvider | None = None,
    outbound: Outbound | None = None,
    *,
    consent_enabled: bool = False,
) -> FastAPI:
    if settings and (provider is None or outbound is None):
        raise ValueError("Configured intake requires OAuth and outbound providers")

    service = (
        ConnectService(
            settings.database_url,
            settings.whatsapp_number,
            oauth_client_id=settings.oauth_client_id,
            token_key=settings.token_key,
            provider=provider,
            consent_outbound=outbound if consent_enabled else None,
            pending_key=settings.effect_key if consent_enabled else None,
        )
        if settings else None
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        if settings is None or service is None or outbound is None:
            yield
            return
        pool = await asyncpg.create_pool(settings.database_url)
        queue = WorkQueue(pool, settings.dedupe_key)
        try:
            if service.sender_key is None:
                raise RuntimeError("Pending recovery is not configured")
            await PendingHandoff(pool, settings.effect_key).recover_existing(
                settings.dedupe_key, service.sender_key
            )
        except BaseException:
            await pool.close()
            raise
        worker = ConnectWorker(queue, pool, settings.effect_key, service, outbound)
        application.state.intake = WhatsAppIntake(queue, settings.whatsapp_phone_number_id)
        application.state.worker_healthy = True
        stop = asyncio.Event()

        async def run_worker() -> None:
            while not stop.is_set():
                result = await worker.process_once()
                if result in {"idle", "uncertain"}:
                    await asyncio.sleep(0.1)

        async def cleanup() -> None:
            while not stop.is_set():
                await queue.expire()
                await service.purge_expired()
                await worker.purge_expired()
                await asyncio.sleep(1)

        async def supervise() -> None:
            while not stop.is_set():
                tasks = [asyncio.create_task(run_worker()), asyncio.create_task(cleanup())]
                application.state.worker_healthy = True
                try:
                    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    application.state.worker_healthy = False
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
                if not stop.is_set():
                    await asyncio.sleep(1)

        supervisor = asyncio.create_task(supervise())
        try:
            yield
        finally:
            stop.set()
            supervisor.cancel()
            await asyncio.gather(supervisor, return_exceptions=True)
            await pool.close()

    application = FastAPI(lifespan=lifespan)

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    if settings and service:
        application.include_router(create_connect_router(service))

        async def accept(raw: bytes) -> None:
            if not getattr(application.state, "worker_healthy", False):
                raise IntakeUnavailable
            await application.state.intake(raw)

        application.include_router(
            create_webhook_router(settings.webhook_secret, settings.webhook_verify_token, accept)
        )

    application.mount("/assets", StaticFiles(directory=web), name="assets")

    @application.get("/")
    async def website(request: Request) -> Response:
        codes = request.query_params.getlist("code")
        states = request.query_params.getlist("state")
        if codes or states:
            headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
            if (
                service
                and len(codes) == 1
                and len(states) == 1
                and await service.complete_oauth(states[0], codes[0])
            ):
                return HTMLResponse(
                    '<script src="/assets/callback.js"></script>Confirm this connection in WhatsApp.',
                    headers=headers,
                )
            return HTMLResponse(
                '<script src="/assets/callback.js"></script>Connection could not be completed.',
                status_code=400,
                headers=headers,
            )
        return FileResponse(web / "index.html")

    return application


def configured_app() -> FastAPI:
    if os.environ.get("GROCER_INTAKE_ENABLED") != "true":
        return create_app()
    raise RuntimeError("Intake disabled: account ownership cannot be verified")


app = create_app()
