"""Saved delivery address selection for the local shopping worker."""

import hashlib
import hmac
import math
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import asyncpg
import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    TypeAdapter,
    ValidationError,
)

from grocer_backend.intent import GroqShoppingIntent, can_classify
from grocer_backend.products import (
    KEEP,
    MAX_LIST_ITEMS,
    ListedPack,
    SearchChoices,
    SearchPage,
    describe_changes,
    rank,
    search_query,
)
from grocer_backend.swiggy_oauth import (
    TOKEN_URL,
    SwiggyAuthorization,
    TokenResponse,
    lock_shopper_connection,
)
from grocer_backend.whatsapp_delivery import queue_reply

ADDRESS_COMMANDS = {"address", "addresses", "change address"}
ADDRESS_CHOICE = re.compile(r"(?:use )?([1-9][0-9]?)(?: (today|as default))?")
SWIGGY_URL = "https://mcp.swiggy.com/im"
UNAVAILABLE = "I couldn’t check your saved addresses. Please try again in a moment."
STOCK_UNKNOWN = "I couldn’t check stock or prices. Please try again in a moment."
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


def retry_message(seconds: float) -> str:
    if not math.isfinite(seconds):
        return "Swiggy is limiting requests. Please stop the live check for now."
    if seconds >= 60:
        minutes = math.ceil(seconds / 60)
        duration = f"{minutes} minute{'s' if minutes != 1 else ''}"
    else:
        duration = f"{math.ceil(seconds)} seconds"
    return f"Please wait {duration} before asking Swiggy again."


@dataclass(frozen=True)
class AddressMessage:
    event_id: str
    sender: str
    body: str


def is_shopping_message(body: str) -> bool:
    return (
        body in ADDRESS_COMMANDS or ADDRESS_CHOICE.fullmatch(body) is not None
        or body == "more options" or KEEP.fullmatch(body) is not None
        or search_query(body) is not None
    )


class Strict(BaseModel):
    model_config = ConfigDict(strict=True)


class SavedAddress(Strict):
    id: str = Field(min_length=1, max_length=256)
    addressTag: str | None = None
    addressCategory: str | None = None

    @property
    def label(self) -> str:
        return " ".join((self.addressTag or self.addressCategory or "Saved address").split())[:60]


class Pagination(Strict):
    total: int = Field(ge=0)
    hasMore: bool


class AddressPage(Strict):
    addresses: list[SavedAddress] = Field(max_length=10)
    pagination: Pagination


class ToolData(Strict):
    success: bool
    data: JsonValue = None


class TextContent(Strict):
    type: str
    text: str | None = None


class ToolResult(Strict):
    isError: bool = False
    structuredContent: dict[str, JsonValue] | None = None
    content: list[TextContent] = Field(default_factory=list)


class AddressResponse(Strict):
    jsonrpc: str
    id: int | None = None
    result: ToolResult | None = None
    error: object = None


class QueuedAddressMessage(Strict):
    sender: str
    body: str


class AddressSession(Strict):
    active_id: str | None = None
    choices: list[str] = Field(default_factory=list)
    pending_query: str | None = None
    search: SearchChoices | None = None
    items: list[ListedPack] = Field(default_factory=list, max_length=MAX_LIST_ITEMS)
    checked_address: str | None = None

    @property
    def temporary(self) -> bool:
        return bool(self.active_id or self.choices or self.pending_query or self.search or self.items)


class SavedAddressesUnavailable(Exception):
    pass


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


class AddressWorker:
    def __init__(
        self,
        pool: asyncpg.Pool,
        secret: str,
        encryption: Fernet,
        authorization: SwiggyAuthorization,
        transport: httpx.AsyncBaseTransport | None,
        *,
        preview_shopper: str | None = None,
        intent: GroqShoppingIntent | None = None,
    ) -> None:
        self._pool = pool
        self._key = secret.encode()
        self._encryption = encryption
        self._authorization = authorization
        self._transport = transport
        self._intent = intent
        self._preview_shopper_hash = self._sender_hash(preview_shopper) if preview_shopper else None
        self._retry_until = 0.0

    def _sender_hash(self, sender: str) -> bytes:
        return hmac.digest(self._key, f"sender:{sender}".encode(), hashlib.sha256)

    def accepts(self, sender: str) -> bool:
        return self._preview_shopper_hash is None or hmac.compare_digest(
            self._sender_hash(sender), self._preview_shopper_hash,
        )

    def accepts_message(self, text: str) -> bool:
        return is_shopping_message(text.lower()) or (self._intent is not None and can_classify(text))

    async def save(self, messages: list[AddressMessage]) -> None:
        await self._pool.executemany(
            """
            INSERT INTO shopping_inbox (event_id, sender_hash, encrypted_message)
            SELECT $1, sender_hash, $3 FROM swiggy_connections WHERE sender_hash = $2
            ON CONFLICT (event_id) DO NOTHING
            """,
            [
                (
                    message.event_id,
                    self._sender_hash(message.sender),
                    self._encryption.encrypt(
                        QueuedAddressMessage(sender=message.sender, body=message.body).model_dump_json().encode()
                    ),
                )
                for message in messages if self.accepts(message.sender)
            ],
        )

    async def process_pending(self) -> None:
        async with self._pool.acquire() as db, db.transaction():
            # One local address worker drains the inbox in accepted order.
            if not await db.fetchval("SELECT pg_try_advisory_xact_lock(638541071)"):
                return
            await db.execute("DELETE FROM shopping_inbox WHERE expires_at <= clock_timestamp()")
            await db.execute(
                """
                UPDATE shopping_state SET encrypted_session = NULL, session_saved_at = NULL,
                    session_expires_at = NULL WHERE session_expires_at <= clock_timestamp()
                """
            )
            for _ in range(2):
                row = await db.fetchrow(
                    """
                    SELECT e.id, e.sender_hash, e.encrypted_message FROM shopping_inbox e
                    WHERE e.processed_at IS NULL AND e.expires_at > clock_timestamp()
                        AND ($1::bytea IS NULL OR e.sender_hash = $1)
                    ORDER BY e.id LIMIT 1
                    """,
                    self._preview_shopper_hash,
                )
                if row is None:
                    break
                try:
                    message = QueuedAddressMessage.model_validate_json(
                        self._encryption.decrypt(row["encrypted_message"])
                    )
                except (InvalidToken, ValidationError):
                    await db.execute("DELETE FROM shopping_inbox WHERE id = $1", row["id"])
                    continue
                sender = row["sender_hash"]
                await lock_shopper_connection(db, sender)
                connection = await db.fetchrow(
                    """
                    SELECT sender_hash, encrypted_tokens, access_expires_at
                    FROM swiggy_connections WHERE sender_hash = $1 FOR UPDATE
                    """,
                    sender,
                )
                if connection is None:
                    continue
                recipient = self._encryption.encrypt(message.sender.encode())
                last_rate_limit = self._retry_until
                try:
                    reply = await self._respond(db, connection, message.body)
                except ReconnectRequired:
                    link = await self._authorization.prepare(db, sender, recipient)
                    reply = f"Please reconnect Swiggy to check your addresses: {link}"
                except (httpx.HTTPError, ValidationError, InvalidToken, UnicodeError, SavedAddressesUnavailable):
                    reply = UNAVAILABLE
                remaining = self._retry_until - time.monotonic()
                if self._retry_until > last_rate_limit and remaining > 0:
                    reply += "\n" + retry_message(remaining)
                await queue_reply(db, recipient, reply, self._encryption)
                await db.execute(
                    "UPDATE shopping_inbox SET processed_at = clock_timestamp() WHERE id = $1", row["id"]
                )

    async def _respond(self, db: asyncpg.Connection, row: asyncpg.Record, body: str) -> str:
        query = search_query(body)
        if not is_shopping_message(body.lower()):
            if self._intent is None or not can_classify(body):
                return "Tell me which grocery to find, for example ‘find milk’."
            try:
                preferred = await self._intent.classify(body)
            except (httpx.HTTPError, ValidationError):
                return "I couldn’t read that request. Try ‘find milk’ to look for a product."
            if preferred.action == "search":
                query = (preferred.query or "").strip()
            elif preferred.action in {"addresses", "change_address"}:
                body = preferred.action.replace("_", " ")
            elif preferred.action == "clarify":
                return "What product should I look for?"
            else:
                return "I can look for products and show saved delivery addresses in this preview."
        if query == "":
            return "What product should I look for?"
        if query is not None and (len(query) > 120 or not can_classify(query)):
            return "Please send only the product name and pack size."
        now = time.monotonic()
        if self._retry_until > now:
            return retry_message(self._retry_until - now)
        try:
            tokens = TokenResponse.model_validate_json(self._encryption.decrypt(row["encrypted_tokens"]))
        except (InvalidToken, ValidationError):
            raise ReconnectRequired from None
        async with httpx.AsyncClient(transport=self._transport, timeout=5, follow_redirects=False) as client:
            refreshed = row["access_expires_at"] <= datetime.now(UTC)
            if refreshed:
                tokens = await self._refresh(client, db, row["sender_hash"], tokens)
            try:
                return await self._shop(db, row["sender_hash"], body, client, tokens.access_token, query)
            except ReconnectRequired:
                if refreshed:
                    raise
                tokens = await self._refresh(client, db, row["sender_hash"], tokens)
                return await self._shop(db, row["sender_hash"], body, client, tokens.access_token, query)

    async def _refresh(
        self, client: httpx.AsyncClient, db: asyncpg.Connection, sender: bytes, tokens: TokenResponse
    ) -> TokenResponse:
        response = await self._post(
            client, TOKEN_URL, {"grant_type": "refresh_token", "refresh_token": tokens.refresh_token}
        )
        if response.status_code in (400, 401, 403):
            raise ReconnectRequired
        response.raise_for_status()
        refreshed = TokenResponse.model_validate_json(response.content)
        await db.execute(
            """
            UPDATE swiggy_connections SET encrypted_tokens = $2,
                access_expires_at = clock_timestamp() + $3 * interval '1 second' WHERE sender_hash = $1
            """,
            sender, self._encryption.encrypt(refreshed.model_dump_json().encode()), refreshed.expires_in,
        )
        return refreshed

    async def _post(
        self, client: httpx.AsyncClient, url: str, body: dict[str, JsonValue],
        *, headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        if self._retry_until > time.monotonic():
            raise httpx.RequestError("Swiggy shopping is waiting after a rate limit")
        response = await client.post(url, headers=headers, json=body)
        if response.status_code == 429 and self._preview_shopper_hash is not None:
            delay = retry_delay(response.headers.get("retry-after"))
            self._retry_until = time.monotonic() + delay
        return response

    async def _call(
        self, client: httpx.AsyncClient, token: str, name: str, arguments: dict[str, str | int],
    ) -> JsonValue:
        payload: dict[str, JsonValue] = {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": dict(arguments)},
        }
        response = await self._post(
            client, SWIGGY_URL, payload,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"},
        )
        if response.status_code == 401:
            raise ReconnectRequired
        response.raise_for_status()
        return tool_data(response)

    async def _list(self, client: httpx.AsyncClient, token: str) -> list[SavedAddress]:
        addresses: dict[str, SavedAddress] = {}
        # Never guess a default from an incomplete set.
        for page in range(1, 6):
            data = await self._call(client, token, "get_addresses", {"page": page, "pageSize": 10})
            result = AddressPage.model_validate(data)
            addresses.update((item.id, item) for item in result.addresses)
            if not result.pagination.hasMore:
                if len(addresses) != result.pagination.total:
                    break
                return list(addresses.values())
        raise SavedAddressesUnavailable

    async def _search(
        self, client: httpx.AsyncClient, token: str, query: str, address: str,
    ) -> SearchPage:
        data = await self._call(client, token, "search_products", {"query": query, "addressId": address})
        return SearchPage.model_validate(data)

    async def _shop(
        self, db: asyncpg.Connection, sender: bytes, body: str, client: httpx.AsyncClient,
        token: str, query: str | None,
    ) -> str:
        state = await db.fetchrow(
            """
            SELECT encrypted_default_address,
                CASE WHEN session_expires_at > clock_timestamp() THEN encrypted_session END AS session
            FROM shopping_state WHERE sender_hash = $1
            """, sender,
        )
        session = AddressSession()
        saved = None
        if state is not None:
            if state["encrypted_default_address"] is not None:
                saved = self._encryption.decrypt(state["encrypted_default_address"]).decode()
            if state["session"] is not None:
                session = AddressSession.model_validate_json(self._encryption.decrypt(state["session"]))

        current = {item.id: item for item in await self._list(client, token)}
        if saved is not None and saved not in current:
            saved = None
        if session.active_id not in current:
            session.active_id = None
        address = current.get(session.active_id or saved or "")
        if query is not None:
            session.pending_query = query
            session.search = None
        if not current:
            session.search = None
            session.choices = []
            await self._save_state(db, sender, None, session)
            return "Please add a delivery address in Swiggy, then message me ‘address’ again."

        command = body.lower()
        choice = ADDRESS_CHOICE.fullmatch(command)
        confirmed_default = False
        if choice is not None:
            index, mode = int(choice[1]) - 1, choice[2]
            address = current.get(session.choices[index]) if index < len(session.choices) else None
            if address is not None:
                confirmed_default = mode == "as default" or (saved is None and mode != "today")
                if confirmed_default:
                    saved = address.id
                session.active_id = None if confirmed_default else address.id
        elif command in {"change address", "addresses"}:
            address = None
        elif address is None and len(current) == 1:
            address = next(iter(current.values()))
            saved = address.id
            confirmed_default = True

        if address is None:
            session.choices = list(current)
            await self._save_state(db, sender, saved, session)
            options = "\n".join(f"{i}. {item.label}" for i, item in enumerate(current.values(), start=1))
            return f"Which delivery address?\n{options}\nReply with a number, or say ‘1 as default’."

        if session.search is not None and session.search.address_id != address.id:
            session.search = None
        notices = await self._recheck(client, token, address, session)
        if session.pending_query is not None:
            query = session.pending_query
            session.pending_query = None
            reply = await self._lookup(client, token, address, session, query)
        elif command == "more options":
            reply = self._more_options(session)
        elif (keep := KEEP.fullmatch(body)) is not None:
            reply = self._keep(session, int(keep[1] or 1))
        elif choice is not None and confirmed_default:
            reply = f"Your default is {address.label}."
        elif choice is not None:
            reply = f"Using {address.label} for this shop."
        else:
            reply = f"Using {address.label}."
            if confirmed_default:
                reply += " I’ll remember it as your default."

        if choice is not None:
            session.choices = []
        await self._save_state(db, sender, saved, session)
        return "\n".join([reply, *notices])

    async def _lookup(
        self, client: httpx.AsyncClient, token: str, address: SavedAddress,
        session: AddressSession, query: str,
    ) -> str:
        try:
            page = await self._search(client, token, query, address.id)
        except (httpx.HTTPError, ValidationError, SavedAddressesUnavailable):
            return STOCK_UNKNOWN
        options = rank(query, address.id, page)
        session.search = options
        if not options.packs:
            return f"No available match for ‘{query}’ at {address.label}."
        lead = options.packs[0].listing
        if options.alternative:
            lead = f"No exact available match for ‘{query}’. Best alternative: {lead}"
        else:
            lead = f"Best match: {lead}"
        return f"For {address.label}: {lead}. Reply ‘keep’ to put it on your list, or ‘more options’."

    @staticmethod
    def _more_options(session: AddressSession) -> str:
        if session.search is None or not session.search.packs:
            return "Search first, for example ‘find milk’."
        options = session.search
        title = "Available alternatives" if options.alternative else "Available matches"
        lines = "\n".join(f"{i}. {pack.listing}" for i, pack in enumerate(options.packs, start=1))
        return f"{title}:\n{lines}\nReply ‘keep 1’ to choose the first option."

    @staticmethod
    def _keep(session: AddressSession, choice: int) -> str:
        options = session.search
        if options is None or not options.packs:
            return "Search first, for example ‘find milk’."
        if choice > len(options.packs):
            return "That option isn’t on the current list. Try ‘more options’."
        selected = options.packs[choice - 1]
        if any(item.pack.identity == selected.identity for item in session.items):
            return f"{selected.label} is already on your list."
        if len(session.items) >= MAX_LIST_ITEMS:
            return "Your preview list is full. You can still look up other items."
        if not session.items:
            session.checked_address = options.address_id
        session.items.append(ListedPack(query=options.query, pack=selected))
        return f"{selected.label} is on your list."

    async def _recheck(
        self, client: httpx.AsyncClient, token: str, address: SavedAddress, session: AddressSession,
    ) -> list[str]:
        if not session.items or session.checked_address == address.id:
            return []
        queries = {item.query.casefold(): item.query for item in session.items}
        try:
            results = {
                key: await self._search(client, token, query, address.id) for key, query in queries.items()
            }
        except (httpx.HTTPError, ValidationError, SavedAddressesUnavailable):
            return ["I kept your list, but couldn’t recheck its stock or prices at this address."]
        session.items, changes = describe_changes(session.items, results)
        session.checked_address = address.id
        return changes or ["Your saved packs have the same stock and prices here."]

    async def _save_state(
        self, db: asyncpg.Connection, sender: bytes, saved: str | None, session: AddressSession
    ) -> None:
        temporary = session.temporary
        await db.execute(
            """
            INSERT INTO shopping_state
                (sender_hash, encrypted_default_address, encrypted_session, session_saved_at, session_expires_at)
            VALUES ($1, $2, $3::bytea, CASE WHEN $3 IS NOT NULL THEN now() END,
                CASE WHEN $3 IS NOT NULL THEN now() + interval '24 hours' END)
            ON CONFLICT (sender_hash) DO UPDATE SET
                encrypted_default_address = EXCLUDED.encrypted_default_address,
                encrypted_session = EXCLUDED.encrypted_session,
                session_saved_at = CASE WHEN EXCLUDED.encrypted_session IS NOT NULL
                    THEN COALESCE(shopping_state.session_saved_at, EXCLUDED.session_saved_at) END,
                session_expires_at = CASE WHEN EXCLUDED.encrypted_session IS NOT NULL
                    THEN COALESCE(shopping_state.session_expires_at, EXCLUDED.session_expires_at) END
            """,
            sender,
            self._encryption.encrypt(saved.encode()) if saved is not None else None,
            self._encryption.encrypt(session.model_dump_json().encode()) if temporary else None,
        )
