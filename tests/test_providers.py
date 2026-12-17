import asyncio
import json

import httpx
import pytest

from app.providers import (
    OAuthExchangeError,
    SendUncertain,
    SwiggyOAuth,
    WhatsAppOutbound,
)
from app.runtime import load_runtime


def test_oauth_exchange_uses_documented_json() -> None:
    async def scenario() -> None:
        def respond(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == "https://mcp.swiggy.com/auth/token"
            assert json.loads(request.content) == {
                "grant_type": "authorization_code", "code": "synthetic-code",
                "code_verifier": "synthetic-verifier", "redirect_uri": "https://grocerr.vercel.app/",
            }
            return httpx.Response(200, json={
                "access_token": "synthetic-access", "refresh_token": "synthetic-refresh",
                "token_type": "Bearer", "expires_in": 432000,
            })

        provider = SwiggyOAuth(transport=httpx.MockTransport(respond))
        result = await provider.exchange("synthetic-code", "synthetic-verifier")
        assert result["access_token"] == "synthetic-access"

    asyncio.run(scenario())


def test_delivery_acceptance_and_ambiguous_failure() -> None:
    async def scenario() -> None:
        def accepted(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == "https://graph.facebook.com/v25.0/123456/messages"
            assert json.loads(request.content) == {
                "messaging_product": "whatsapp", "to": "synthetic-recipient",
                "type": "text", "text": {"body": "hello", "preview_url": False},
            }
            return httpx.Response(200, json={"messages": [{"id": "synthetic-id"}]})

        outbound = WhatsAppOutbound("123456", "synthetic-token", httpx.MockTransport(accepted))
        await outbound.send_once("synthetic-recipient", "hello")
        for response in (httpx.Response(302, headers={"Location": "https://example.invalid/"}),
                         httpx.Response(200, json={"messages": []}), httpx.Response(503)):
            outbound = WhatsAppOutbound(
                "123456", "synthetic-token",
                httpx.MockTransport(lambda request, response=response: response),
            )
            with pytest.raises(SendUncertain):
                await outbound.send_once("synthetic-recipient", "hello")

    asyncio.run(scenario())


def test_oauth_rejects_redirect_and_runtime_requires_complete_configuration() -> None:
    async def scenario() -> None:
        provider = SwiggyOAuth(transport=httpx.MockTransport(lambda request: httpx.Response(
            302, headers={"Location": "https://example.invalid/"}
        )))
        with pytest.raises(OAuthExchangeError):
            await provider.exchange("synthetic-code", "synthetic-verifier")

    asyncio.run(scenario())
    assert load_runtime({}) is None
    with pytest.raises(ValueError):
        load_runtime({"WHATSAPP_ACCESS_TOKEN": "synthetic-token"})


def test_transport_failure_is_uncertain_and_settings_hide_secrets() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("synthetic-private-value", request=request)

    async def scenario() -> None:
        outbound = WhatsAppOutbound("123456", "synthetic-token", httpx.MockTransport(fail))
        with pytest.raises(SendUncertain) as error:
            await outbound.send_once("synthetic-recipient", "hello")
        assert "synthetic-private-value" not in str(error.value)
        provider = SwiggyOAuth(transport=httpx.MockTransport(fail))
        with pytest.raises(OAuthExchangeError) as error:
            await provider.exchange("synthetic-code", "synthetic-verifier")
        assert "synthetic-private-value" not in str(error.value)

    asyncio.run(scenario())
    runtime = load_runtime({
        "WHATSAPP_APP_SECRET": "synthetic-app-secret",
        "WHATSAPP_VERIFY_TOKEN": "synthetic-verify-token",
        "WHATSAPP_PHONE_NUMBER_ID": "123456",
        "WHATSAPP_ACCESS_TOKEN": "synthetic-access-token",
    }, transport=httpx.MockTransport(fail))
    assert runtime is not None
    assert "synthetic" not in repr(runtime)
