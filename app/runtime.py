import os
from collections.abc import Mapping
from dataclasses import dataclass, field

import httpx

from app.providers import SwiggyOAuth, WhatsAppOutbound


@dataclass(frozen=True)
class ProviderSettings:
    whatsapp_app_secret: str = field(repr=False)
    whatsapp_verify_token: str = field(repr=False)
    whatsapp_phone_number_id: str
    whatsapp_access_token: str = field(repr=False)


@dataclass(frozen=True)
class ProviderRuntime:
    settings: ProviderSettings
    provider: SwiggyOAuth
    outbound: WhatsAppOutbound


def load_runtime(
    environ: Mapping[str, str] | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ProviderRuntime | None:
    env = os.environ if environ is None else environ
    keys = (
        "WHATSAPP_APP_SECRET",
        "WHATSAPP_VERIFY_TOKEN",
        "WHATSAPP_PHONE_NUMBER_ID",
        "WHATSAPP_ACCESS_TOKEN",
    )
    values = [env.get(key, "") for key in keys]
    if not any(values):
        return None
    if not all(values):
        raise ValueError("Incomplete provider configuration")
    settings = ProviderSettings(*values)
    return ProviderRuntime(
        settings=settings,
        provider=SwiggyOAuth(transport=transport),
        outbound=WhatsAppOutbound(
            settings.whatsapp_phone_number_id, settings.whatsapp_access_token, transport
        ),
    )
