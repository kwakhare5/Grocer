import re

import httpx

from app.connect import OAuthProviderError
from app.worker import OutboundUncertain


class OAuthExchangeError(OAuthProviderError):
    pass


class SendUncertain(OutboundUncertain):
    pass


class SwiggyOAuth:
    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    async def exchange(self, code: str, verifier: str) -> dict[str, object]:
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=5.0, follow_redirects=False
            ) as client:
                response = await client.post(
                    "https://mcp.swiggy.com/auth/token",
                    json={
                        "grant_type": "authorization_code",
                        "code": code,
                        "code_verifier": verifier,
                        "redirect_uri": "https://grocerr.vercel.app/",
                    },
                )
            if response.status_code != 200:
                raise OAuthExchangeError("OAuth exchange failed")
            result = response.json()
        except (httpx.HTTPError, ValueError):
            raise OAuthExchangeError("OAuth exchange failed") from None
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("access_token"), str)
            or not result["access_token"]
            or not isinstance(result.get("refresh_token"), str)
            or not result["refresh_token"]
            or not isinstance(result.get("token_type"), str)
            or result["token_type"].lower() != "bearer"
            or type(result.get("expires_in")) is not int
            or result["expires_in"] <= 0
        ):
            raise OAuthExchangeError("OAuth exchange failed")
        return result


class WhatsAppOutbound:
    def __init__(
        self,
        phone_number_id: str,
        access_token: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not re.fullmatch(r"[0-9]+", phone_number_id) or not access_token:
            raise ValueError("Invalid WhatsApp provider configuration")
        self._url = f"https://graph.facebook.com/v25.0/{phone_number_id}/messages"
        self._token = access_token
        self._transport = transport

    async def send_once(self, recipient: str, text: str) -> None:
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=5.0, follow_redirects=False
            ) as client:
                response = await client.post(
                    self._url,
                    headers={"Authorization": f"Bearer {self._token}"},
                    json={
                        "messaging_product": "whatsapp",
                        "to": recipient,
                        "type": "text",
                        "text": {"body": text, "preview_url": False},
                    },
                )
            if not 200 <= response.status_code < 300:
                raise SendUncertain("WhatsApp delivery is unconfirmed")
            result = response.json()
        except (httpx.HTTPError, ValueError):
            raise SendUncertain("WhatsApp delivery is unconfirmed") from None
        messages = result.get("messages") if isinstance(result, dict) else None
        if (
            not isinstance(messages, list)
            or len(messages) != 1
            or not isinstance(messages[0], dict)
            or not isinstance(messages[0].get("id"), str)
            or not messages[0]["id"]
        ):
            raise SendUncertain("WhatsApp delivery is unconfirmed")

    async def send(self, sender: str, text: str) -> None:
        await self.send_once(sender, text)
