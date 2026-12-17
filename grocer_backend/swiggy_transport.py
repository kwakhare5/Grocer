"""Swiggy MCP envelope handling and the per-worker provider cooldown."""

import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx
from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter

from grocer_backend.address_management import SavedAddressesUnavailable

SWIGGY_URL = "https://mcp.swiggy.com/im"

DEFAULT_RETRY_DELAY = 30


def retry_delay(header: str | None) -> float:
    if not header:
        return DEFAULT_RETRY_DELAY
    try:
        value = header.strip()
        if value.isascii() and value.isdecimal():
            return float(value)
        until = parsedate_to_datetime(value)
        if until.tzinfo is None:
            until = until.replace(tzinfo=UTC)
        return max(0, (until - datetime.now(UTC)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return DEFAULT_RETRY_DELAY


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True)


class ToolData(_Strict):
    success: bool
    data: JsonValue = None


class TextContent(_Strict):
    type: str
    text: str | None = None


class ToolResult(_Strict):
    isError: bool = False
    structuredContent: dict[str, JsonValue] | None = None
    content: list[TextContent] = Field(default_factory=list)


class AddressResponse(_Strict):
    jsonrpc: str
    id: int | None = None
    result: ToolResult | None = None
    error: object = None


class ReconnectRequired(Exception):
    pass


def tool_data(response: httpx.Response) -> JsonValue:
    if response.headers.get("content-type", "").startswith("text/event-stream"):
        envelopes = (
            "\n".join(line[5:].lstrip(" ") for line in block.splitlines() if line.startswith("data:"))
            for block in response.text.replace("\r\n", "\n").split("\n\n")
        )
    else:
        envelopes = iter([response.text])
    for payload in filter(None, envelopes):
        envelope = AddressResponse.model_validate_json(payload)
        if envelope.jsonrpc != "2.0" or envelope.id != 1:
            continue
        result = envelope.result
        if envelope.error is not None or result is None or result.isError:
            break
        data = result.structuredContent
        if data is None and len(result.content) == 1:
            [content] = result.content
            if content.type == "text" and content.text is not None:
                data = TypeAdapter(dict[str, JsonValue]).validate_json(content.text)
        if data is None or data.get("error") is not None:
            break
        if "success" not in data:
            # Instamart can return tool fields directly in structuredContent.
            return data
        wrapped = ToolData.model_validate(data)
        if wrapped.success and wrapped.data is not None:
            return wrapped.data
        break
    raise SavedAddressesUnavailable


class SwiggyTransport:
    def __init__(self, *, pause_on_rate_limit: bool) -> None:
        self._pause_on_rate_limit = pause_on_rate_limit
        self._retry_until = 0.0

    @property
    def retry_until(self) -> float:
        return self._retry_until

    async def post(
        self, client: httpx.AsyncClient, url: str, body: dict[str, JsonValue],
        *, headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        if self._retry_until > time.monotonic():
            raise httpx.RequestError("Swiggy shopping is waiting after a rate limit")
        response = await client.post(url, headers=headers, json=body)
        if response.status_code == 429 and self._pause_on_rate_limit:
            delay = retry_delay(response.headers.get("retry-after"))
            self._retry_until = time.monotonic() + delay
        return response

    async def call(
        self, client: httpx.AsyncClient, token: str, name: str, arguments: dict[str, JsonValue],
    ) -> JsonValue:
        payload: dict[str, JsonValue] = {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": dict(arguments)},
        }
        response = await self.post(
            client, SWIGGY_URL, payload,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"},
        )
        if response.status_code == 401:
            raise ReconnectRequired
        response.raise_for_status()
        return tool_data(response)
