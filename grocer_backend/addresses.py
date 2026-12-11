"""Address, search, and cart messages for the shopping worker."""

import hashlib
import hmac
import json
import math
import re
import secrets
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

from grocer_backend.address_management import NewAddress, SwiggyAddressManagement
from grocer_backend.cart import (
    CartQuantity,
    CartSnapshot,
    CartWriteReceipt,
    CartWriteUnconfirmed,
    SwiggyCart,
)
from grocer_backend.intent import GroqShoppingIntent, can_classify
from grocer_backend.order_history import (
    OrderHistoryUnavailable,
    SwiggyOrderHistory,
    format_order_details,
    format_order_history,
)
from grocer_backend.products import (
    KEEP,
    MAX_LIST_ITEMS,
    ListedPack,
    SearchChoices,
    SearchPage,
    describe_changes,
    rank,
    search_query,
    variants,
)
from grocer_backend.support import support_reply
from grocer_backend.swiggy_oauth import (
    TOKEN_URL,
    StoredTokens,
    SwiggyAuthorization,
    TokenResponse,
)
from grocer_backend.whatsapp_delivery import queue_reply

ORDER_HISTORY_COMMANDS = {"orders", "my orders", "order history", "recent orders", "last order", "my last order"}
LAST_ORDER_COMMANDS = {"last order", "my last order"}

ADDRESS_COMMANDS = {"address", "addresses", "change address"}
ADDRESS_CHOICE = re.compile(r"(?:use )?([1-9][0-9]?)(?: (today|as default))?")
ADDRESS_CHECK = "check address change"
ADDRESS_ADD = "add address"
ADDRESS_DELETE = "delete address"
ADDRESS_DETAILS = "address details "
ADDRESS_CONFIRM = re.compile(r"confirm address ([a-f0-9]{12})")
ADDRESS_DELETE_CHOICE = re.compile(r"delete address ([1-9][0-9]?)")
ADDRESS_WRITE_UNCERTAIN = (
    "I couldn’t confirm the address change. Address edits here are paused. "
    "Check your saved addresses in Swiggy or send ‘check address change’ to check again."
)
ADDRESS_WRITE_DENIED = "Swiggy declined the address change. Send ‘check address change’ to refresh your saved list."
CART_READ = {"cart", "show cart", "bill", "show bill"}
CART_ADD = re.compile(r"add ([1-3])(?: x ?([1-9][0-9]?))?(?: ([a-f0-9]{12}))?")
CART_REMOVE = re.compile(r"remove ([1-9][0-9]{0,2})(?: ([a-f0-9]{12}))?")
CART_SET = re.compile(r"set ([1-9][0-9]{0,2}) to ([1-9][0-9]?)(?: ([a-f0-9]{12}))?")
CART_CLEAR = re.compile(r"clear cart(?: ([a-f0-9]{12}))?")
CART_UNCERTAIN = "I couldn’t confirm the last cart change. I’ve paused cart edits. Send ‘cart’ to check again."
CART_DENIED_CHECK = "Swiggy declined the cart edit. Send ‘cart’ to check the current cart before another edit."
CART_CLAIM_EXPIRED = (
    "I can’t verify the earlier cart change anymore. Cart edits here are paused. "
    "Please review your cart in Swiggy or contact Swiggy support."
)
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


def is_cart_message(body: str) -> bool:
    return (
        body in CART_READ or CART_CLEAR.fullmatch(body) is not None or CART_ADD.fullmatch(body) is not None
        or CART_REMOVE.fullmatch(body) is not None or CART_SET.fullmatch(body) is not None
    )


def is_address_management_message(body: str) -> bool:
    return (
        body in {ADDRESS_ADD, ADDRESS_CHECK, ADDRESS_DELETE, "cancel address"} or body.startswith(ADDRESS_DETAILS)
        or ADDRESS_DELETE_CHOICE.fullmatch(body) is not None or ADDRESS_CONFIRM.fullmatch(body) is not None
    )


def is_shopping_message(body: str) -> bool:
    return (
        body in ADDRESS_COMMANDS or is_cart_message(body) or is_address_management_message(body) or ADDRESS_CHOICE.fullmatch(body) is not None
        or body == "more options" or KEEP.fullmatch(body) is not None
        or search_query(body) is not None
    )


class Strict(BaseModel):
    model_config = ConfigDict(strict=True)


class SavedAddress(Strict):
    id: str = Field(min_length=1, max_length=256)
    addressLine: str | None = Field(default=None, max_length=500)
    phoneNumber: str | None = Field(default=None, max_length=30)
    addressTag: str | None = None
    addressCategory: str | None = None

    @property
    def label(self) -> str:
        return " ".join((self.addressTag or self.addressCategory or "Saved address").split())[:60]


class Pagination(Strict):
    total: int = Field(ge=0)
    hasMore: bool
    page: int | None = Field(default=None, ge=1)
    totalPages: int | None = Field(default=None, ge=0)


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


@dataclass(frozen=True)
class CartClaim:
    target: bytes | None
    denied: bool


@dataclass(frozen=True)
class PreparedCartEdit:
    token: str
    address: str
    items: list[CartQuantity]


class AddressConfirmation(Strict):
    code: str
    expires_at: int
    account: str
    new_address: NewAddress | None = None
    delete_id: str | None = None
    delete_fingerprint: str | None = None


@dataclass(frozen=True)
class AddressWriteClaim:
    write_denied: bool
    operation: str | None
    generation_digest: bytes | None
    target_digest: bytes | None
    line_digest: bytes | None
    prior_matches_digest: bytes | None


@dataclass(frozen=True)
class PreparedAddressEdit:
    token: str
    confirmation: AddressConfirmation


PreparedShoppingEdit = PreparedCartEdit | PreparedAddressEdit


class AddressSession(Strict):
    adding_address: bool = False
    address_flow_account: str | None = None
    delete_choices: list[str] = Field(default_factory=list)
    address_confirmation: AddressConfirmation | None = None
    active_id: str | None = None
    choices: list[str] = Field(default_factory=list)
    pending_query: str | None = None
    search: SearchChoices | None = None
    items: list[ListedPack] = Field(default_factory=list, max_length=MAX_LIST_ITEMS)
    checked_address: str | None = None
    cart_fingerprint: str | None = None

    @property
    def temporary(self) -> bool:
        return bool(
            self.active_id or self.choices or self.pending_query or self.search or self.items
            or self.cart_fingerprint or self.adding_address or self.delete_choices or self.address_confirmation
        )


class SavedAddressesUnavailable(Exception):
    pass


class CartWriteDenied(Exception):
    """The provider refused authorization on the mutation request itself."""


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
        cart_writes_enabled: bool = False,
        address_writes_enabled: bool = False,
        preview_writes_until: datetime | None = None,
    ) -> None:
        self._pool = pool
        self._key = secret.encode()
        self._encryption = encryption
        self._authorization = authorization
        self._transport = transport
        self._intent = intent
        self._local_cart_writes_enabled = cart_writes_enabled
        self._local_address_writes_enabled = address_writes_enabled
        self._preview_writes_until = preview_writes_until
        self._preview_shopper_hash = self._sender_hash(preview_shopper) if preview_shopper else None
        self._retry_until = 0.0

    @property
    def _preview_writes_open(self) -> bool:
        return (
            self._preview_shopper_hash is not None and self._preview_writes_until is not None
            and datetime.now(UTC) < self._preview_writes_until
        )

    @property
    def _cart_writes_enabled(self) -> bool:
        return self._local_cart_writes_enabled or self._preview_writes_open

    @property
    def _address_writes_enabled(self) -> bool:
        return self._local_address_writes_enabled or self._preview_writes_open

    def _sender_hash(self, sender: str) -> bytes:
        return hmac.digest(self._key, f"sender:{sender}".encode(), hashlib.sha256)

    def accepts(self, sender: str) -> bool:
        return self._preview_shopper_hash is None or hmac.compare_digest(
            self._sender_hash(sender), self._preview_shopper_hash,
        )

    def accepts_message(self, text: str) -> bool:
        return (
            support_reply(text) is not None or text.lower() in ORDER_HISTORY_COMMANDS
            or is_shopping_message(text.lower())
            or (self._intent is not None and can_classify(text))
        )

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
        async with self._pool.acquire() as db:
            await db.execute("DELETE FROM shopping_inbox WHERE expires_at <= clock_timestamp()")
            await db.execute(
                """
                UPDATE shopping_state SET encrypted_session = NULL, session_saved_at = NULL,
                    session_expires_at = NULL WHERE session_expires_at <= clock_timestamp()
                """
            )
            for _ in range(2):
                candidates = await db.fetch(
                    """
                    SELECT sender_hash FROM (
                        SELECT DISTINCT ON (sender_hash) sender_hash, id FROM shopping_inbox
                        WHERE processed_at IS NULL AND expires_at > clock_timestamp()
                            AND ($1::bytea IS NULL OR sender_hash = $1)
                        ORDER BY sender_hash, id
                    ) AS heads ORDER BY id LIMIT 16
                    """,
                    self._preview_shopper_hash,
                )
                for candidate in candidates:
                    sender = candidate["sender_hash"]
                    key = int.from_bytes(sender[:4], "big", signed=True)
                    # Same lock as OAuth finalization, held across the committed claim and provider call.
                    if not await db.fetchval("SELECT pg_try_advisory_lock(638541072, $1)", key):
                        continue
                    try:
                        if await self._process_shopper(db, sender):
                            break
                    finally:
                        await db.execute("SELECT pg_advisory_unlock(638541072, $1)", key)
                else:
                    break

    async def _process_shopper(self, db: asyncpg.Connection, sender: bytes) -> bool:
        async with db.transaction():
            row = await db.fetchrow(
                """
                SELECT id, encrypted_message FROM shopping_inbox
                WHERE sender_hash = $1 AND processed_at IS NULL AND expires_at > clock_timestamp()
                ORDER BY id LIMIT 1
                """, sender,
            )
            if row is None:
                return False
            try:
                message = QueuedAddressMessage.model_validate_json(
                    self._encryption.decrypt(row["encrypted_message"])
                )
            except (InvalidToken, ValidationError):
                await db.execute("DELETE FROM shopping_inbox WHERE id = $1", row["id"])
                return True
            connection = await db.fetchrow(
                """
                SELECT sender_hash, encrypted_tokens, access_expires_at
                FROM swiggy_connections WHERE sender_hash = $1 FOR UPDATE
                """, sender,
            )
            if connection is None:
                return False
            recipient = self._encryption.encrypt(message.sender.encode())
            last_rate_limit = self._retry_until
            try:
                result = await self._respond(db, connection, message.body)
            except ReconnectRequired:
                link = await self._authorization.prepare(db, sender, recipient)
                result = f"Please reconnect Swiggy to continue shopping: {link}"
            except (httpx.HTTPError, ValidationError, InvalidToken, UnicodeError, SavedAddressesUnavailable):
                result = "I couldn’t check your Swiggy cart. Please try again." if is_cart_message(
                    message.body.lower()
                ) else UNAVAILABLE
            if isinstance(result, str):
                await self._queue_shopping_reply(db, recipient, result, last_rate_limit)
            # Consume the event in the same commit as its mutation claim. A crash cannot replay it.
            await db.execute("UPDATE shopping_inbox SET processed_at = clock_timestamp() WHERE id = $1", row["id"])

        if isinstance(result, PreparedCartEdit):
            current, receipt = await self._send_cart_edit(db, sender, result)
            async with db.transaction():
                reply = await self._finish_cart_edit(db, sender, current, receipt)
                await self._queue_shopping_reply(db, recipient, reply, last_rate_limit)
        elif isinstance(result, PreparedAddressEdit):
            reply, denied = await self._send_address_edit(result)
            async with db.transaction():
                if denied:
                    await db.execute(
                        """
                        UPDATE shopping_address_claim SET write_denied = true, operation = NULL,
                            generation_digest = NULL, target_digest = NULL, line_digest = NULL,
                            prior_matches_digest = NULL, expires_at = NULL
                        WHERE sender_hash = $1
                        """, sender,
                    )
                    reply = ADDRESS_WRITE_DENIED
                elif reply is not None:
                    await db.execute("DELETE FROM shopping_address_claim WHERE sender_hash = $1", sender)
                await self._queue_shopping_reply(db, recipient, reply or ADDRESS_WRITE_UNCERTAIN, last_rate_limit)
        return True

    async def _queue_shopping_reply(
        self, db: asyncpg.Connection, recipient: bytes, reply: str, last_rate_limit: float,
    ) -> None:
        remaining = self._retry_until - time.monotonic()
        if self._retry_until > last_rate_limit and remaining > 0:
            reply += "\n" + retry_message(remaining)
        await queue_reply(db, recipient, reply, self._encryption)

    async def _respond(self, db: asyncpg.Connection, row: asyncpg.Record, body: str) -> str | PreparedShoppingEdit:
        command = body.lower()
        if self._address_writes_enabled and not is_address_management_message(command):
            _, session = await self._load_state(db, row["sender_hash"])
            if session.adding_address:
                return "Start your reply with ‘address details’, or use ‘add address’ to see the format again."
            pending = session.address_confirmation
            if pending is not None and pending.new_address is not None and pending.expires_at > time.time():
                return "Please confirm the address from my last message, or reply ‘cancel address’."
        help_reply = support_reply(body)
        if help_reply is not None:
            return help_reply
        query = search_query(body)
        if not is_shopping_message(command) and command not in ORDER_HISTORY_COMMANDS:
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
            tokens = StoredTokens.model_validate_json(self._encryption.decrypt(row["encrypted_tokens"]))
        except (InvalidToken, ValidationError):
            raise ReconnectRequired from None
        async with httpx.AsyncClient(transport=self._transport, timeout=5, follow_redirects=False) as client:
            refreshed = row["access_expires_at"] <= datetime.now(UTC)
            if refreshed:
                tokens = await self._refresh(client, db, row["sender_hash"], tokens)
            try:
                return await self._shop(db, row["sender_hash"], body, client, tokens, query)
            except ReconnectRequired:
                if refreshed:
                    raise
                tokens = await self._refresh(client, db, row["sender_hash"], tokens)
                return await self._shop(db, row["sender_hash"], body, client, tokens, query)

    async def _refresh(
        self, client: httpx.AsyncClient, db: asyncpg.Connection, sender: bytes, tokens: StoredTokens
    ) -> StoredTokens:
        response = await self._post(
            client, TOKEN_URL, {"grant_type": "refresh_token", "refresh_token": tokens.refresh_token}
        )
        if response.status_code in (400, 401, 403):
            raise ReconnectRequired
        response.raise_for_status()
        refreshed = StoredTokens.from_provider(TokenResponse.model_validate_json(response.content), tokens.cart_generation)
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
        self, client: httpx.AsyncClient, token: str, name: str, arguments: dict[str, JsonValue],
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
        # Never infer a default or recover a write from an incomplete list.
        expected_total = None
        expected_pages = None
        for page in range(1, 6):
            data = await self._call(client, token, "get_addresses", {"page": page, "pageSize": 10})
            result = AddressPage.model_validate(data)
            pagination = result.pagination
            if pagination.page is not None and pagination.page != page:
                break
            if pagination.totalPages is not None:
                if (
                    (expected_pages is not None and pagination.totalPages != expected_pages)
                    or pagination.hasMore != (page < pagination.totalPages)
                    or (page > pagination.totalPages and pagination.total != 0)
                ):
                    break
                expected_pages = pagination.totalPages
            if expected_total is not None and pagination.total != expected_total:
                break
            expected_total = pagination.total
            for item in result.addresses:
                if item.id in addresses:
                    raise SavedAddressesUnavailable
                addresses[item.id] = item
            if not result.pagination.hasMore:
                if len(addresses) != expected_total:
                    break
                return list(addresses.values())
            if not result.addresses or len(addresses) >= expected_total:
                break
        raise SavedAddressesUnavailable

    async def _search(
        self, client: httpx.AsyncClient, token: str, query: str, address: str,
    ) -> SearchPage:
        data = await self._call(client, token, "search_products", {"query": query, "addressId": address})
        return SearchPage.model_validate(data)

    async def _load_state(
        self, db: asyncpg.Connection, sender: bytes,
    ) -> tuple[str | None, AddressSession]:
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
            if state["session"] is not None:
                session = AddressSession.model_validate_json(self._encryption.decrypt(state["session"]))
            if state["encrypted_default_address"] is not None:
                saved = self._encryption.decrypt(state["encrypted_default_address"]).decode()

        return saved, session

    async def _shop(
        self, db: asyncpg.Connection, sender: bytes, body: str, client: httpx.AsyncClient,
        tokens: TokenResponse, query: str | None,
    ) -> str | PreparedShoppingEdit:
        token = tokens.access_token
        command = body.lower()
        if command in ORDER_HISTORY_COMMANDS:
            async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
                return await self._call(client, token, name, arguments)

            history_reader = SwiggyOrderHistory(call)
            try:
                history = await history_reader.list_orders(count=1 if command in LAST_ORDER_COMMANDS else 5)
                if command in LAST_ORDER_COMMANDS and history.orders:
                    return format_order_details(await history_reader.get_details(history.orders[0]))
                return format_order_history(history)
            except (OrderHistoryUnavailable, ValidationError, httpx.HTTPError, SavedAddressesUnavailable):
                return "I couldn’t verify your order history. Try again or check Orders in Swiggy."
        saved, session = await self._load_state(db, sender)
        if is_cart_message(body.lower()):
            return await self._prepare_cart(db, sender, saved, session, body.lower(), client, token)
        if is_address_management_message(body.lower()):
            return await self._prepare_address_edit(db, sender, saved, session, body, client, token)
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

    def _address_fingerprint(self, address: SavedAddress) -> str | None:
        if not (address.addressLine or "").strip():
            return None
        payload = address.model_dump_json().encode()
        return hmac.digest(self._key, b"address-delete:" + payload, "sha256").hex()

    def _address_claim_digest(self, sender: bytes, generation: str, purpose: str, value: object) -> bytes:
        payload = json.dumps([sender.hex(), generation, purpose, value], separators=(",", ":")).encode()
        return hmac.digest(self._key, b"address-recovery:v1:" + payload, "sha256")

    def _matching_address_ids(
        self, sender: bytes, generation: str, current: list[SavedAddress],
        target: bytes, line: bytes,
    ) -> list[str] | None:
        matches = []
        for address in current:
            if not address.addressLine:
                return None
            if self._address_claim_digest(sender, generation, "line", address.addressLine) != line:
                continue
            if not address.phoneNumber or not address.addressCategory:
                return None
            fields = [address.addressLine, address.phoneNumber, address.addressCategory]
            if self._address_claim_digest(sender, generation, "create", fields) == target:
                matches.append(address.id)
        return sorted(matches)

    @staticmethod
    async def _get_address_claim(db: asyncpg.Connection, sender: bytes) -> AddressWriteClaim | None:
        row = await db.fetchrow(
            """
            SELECT CASE WHEN expires_at > clock_timestamp() THEN operation END AS operation,
                   write_denied, generation_digest, target_digest, line_digest, prior_matches_digest
            FROM shopping_address_claim WHERE sender_hash = $1
            """, sender,
        )
        return AddressWriteClaim(**dict(row)) if row is not None else None

    async def _recover_address_edit(
        self, db: asyncpg.Connection, sender: bytes, client: httpx.AsyncClient, token: str,
        generation: str | None, claim: AddressWriteClaim,
    ) -> str:
        if claim.write_denied:
            await self._list(client, token)
            await db.execute("DELETE FROM shopping_address_claim WHERE sender_hash = $1", sender)
            return "I checked your saved addresses. Swiggy declined the earlier change, so it didn’t apply."
        if claim.operation is None:
            return (
                "I can’t verify the earlier change anymore. Address edits here are paused. "
                "Please review your addresses in Swiggy or contact Swiggy support."
            )
        if generation is None or self._address_claim_digest(sender, generation, "generation", None) != claim.generation_digest:
            return ADDRESS_WRITE_UNCERTAIN
        if claim.operation == "delete":
            current = await self._list(client, token)
            if any(
                self._address_claim_digest(sender, generation, "delete", address.id) == claim.target_digest
                for address in current
            ):
                return ADDRESS_WRITE_UNCERTAIN
            reply = "Swiggy’s saved address list confirmed the address was deleted."
        elif claim.target_digest is not None and claim.line_digest is not None and claim.prior_matches_digest is not None:
            current = await self._list(client, token)
            matching = self._matching_address_ids(sender, generation, current, claim.target_digest, claim.line_digest)
            if matching is None or sum(
                self._address_claim_digest(sender, generation, "prior matches", matching[:i] + matching[i + 1:])
                == claim.prior_matches_digest for i in range(len(matching))
            ) != 1:
                return ADDRESS_WRITE_UNCERTAIN
            reply = "Swiggy’s saved address list confirmed a new matching address."
        else:
            return ADDRESS_WRITE_UNCERTAIN
        await db.execute("DELETE FROM shopping_address_claim WHERE sender_hash = $1", sender)
        return reply

    async def _prepare_address_edit(
        self, db: asyncpg.Connection, sender: bytes, saved: str | None, session: AddressSession,
        body: str, client: httpx.AsyncClient, token: str,
    ) -> str | PreparedAddressEdit:
        if not self._address_writes_enabled:
            return (
                "This preview can list and select saved addresses. To replace a saved address, "
                "add the new one in Swiggy, then delete the old one."
            )
        command = body.lower()
        claim = await self._get_address_claim(db, sender)
        if claim is not None:
            if command != ADDRESS_CHECK:
                return ADDRESS_WRITE_DENIED if claim.write_denied else ADDRESS_WRITE_UNCERTAIN
            account = await self._get_cart_generation(db, sender)
            return await self._recover_address_edit(db, sender, client, token, account, claim)
        if command == ADDRESS_CHECK:
            return "There is no address change waiting for confirmation from Swiggy."
        account = await self._get_cart_generation(db, sender, initialize=True)
        if account is None:
            raise ReconnectRequired
        if command == "cancel address":
            session.adding_address = False
            session.address_flow_account = None
            session.delete_choices = []
            session.address_confirmation = None
            await self._save_state(db, sender, saved, session)
            return "Address change cancelled."
        if command == ADDRESS_ADD:
            session.adding_address = True
            session.address_flow_account = account
            session.delete_choices = []
            session.address_confirmation = None
            await self._save_state(db, sender, saved, session)
            return (
                "To add your own address, reply in this format:\n"
                "address details complete address, city PIN | Swiggy account name | "
                "Swiggy account phone | HOME, WORK, OFFICE, FRIENDS_AND_FAMILY, or OTHER\n"
                "Use commas between parts of the full address. I’ll show it for confirmation before saving. "
                "To replace an address, save the new one first, then delete the old one."
            )
        if command.startswith(ADDRESS_DETAILS):
            if not session.adding_address or session.address_flow_account != account:
                return "Send ‘add address’ first to start a new address."
            try:
                full, name, phone, category = (part.strip() for part in body[len(ADDRESS_DETAILS):].split("|"))
                street, *details, city_pin = (part.strip() for part in full.split(","))
                city, pin = city_pin.rsplit(maxsplit=1)
                address = NewAddress.model_validate({
                    "full_address": full, "address_line": street, "address_line2": ", ".join(details),
                    "city": city, "postal_code": pin, "category": category.upper(), "user_name": name,
                    "user_phone": phone,
                })
            except ValueError:
                return "I couldn’t read those details. Use ‘add address’ to see the format again."
            confirmation = AddressConfirmation(
                code=secrets.token_hex(6), expires_at=int(time.time()) + 600, account=account, new_address=address,
            )
            session.adding_address = False
            session.address_flow_account = None
            session.address_confirmation = confirmation
            await self._save_state(db, sender, saved, session)
            return (
                f"Save {address.full_address} as {address.category} for {address.user_name}, "
                f"phone ending {address.user_phone[-4:]}? "
                f"If these are your own Swiggy details, reply ‘confirm address {confirmation.code}’. "
                "Or reply ‘cancel address’."
            )

        if (confirmation_command := ADDRESS_CONFIRM.fullmatch(command)) is not None:
            pending = session.address_confirmation
            if (
                pending is None or pending.expires_at <= time.time() or pending.code != confirmation_command[1]
                or pending.account != account
            ):
                return "That address confirmation isn’t current. Start again with ‘add address’ or ‘delete address’."
            addresses = await self._list(client, token)
            line_digest = prior_digest = None
            if pending.delete_id is not None:
                current = next((item for item in addresses if item.id == pending.delete_id), None)
                if (
                    current is None or pending.delete_fingerprint is None
                    or self._address_fingerprint(current) != pending.delete_fingerprint
                ):
                    session.address_confirmation = None
                    await self._save_state(db, sender, saved, session)
                    return "That saved address changed in Swiggy. Send ‘delete address’ to review it again."
                operation = "delete"
                target = self._address_claim_digest(sender, account, operation, pending.delete_id)
            elif (new := pending.new_address) is not None:
                operation = "create"
                fields = [new.full_address, new.user_phone, new.category]
                target = self._address_claim_digest(sender, account, operation, fields)
                line_digest = self._address_claim_digest(sender, account, "line", new.full_address)
                prior = self._matching_address_ids(sender, account, addresses, target, line_digest)
                if prior is None:
                    session.address_confirmation = None
                    await self._save_state(db, sender, saved, session)
                    return (
                        "Swiggy didn’t provide enough saved address details to check for an existing match. "
                        "Please add this address in Swiggy."
                    )
                prior_digest = self._address_claim_digest(sender, account, "prior matches", prior)
            else:
                return "That address confirmation isn’t current. Start again with ‘add address’ or ‘delete address’."
            await db.execute(
                """
                INSERT INTO shopping_address_claim
                    (sender_hash, operation, generation_digest, target_digest, line_digest,
                     prior_matches_digest, expires_at)
                VALUES ($1, $2, $3, $4, $5, $6, clock_timestamp() + interval '23 hours 30 minutes')
                """,
                sender, operation, self._address_claim_digest(sender, account, "generation", None),
                target, line_digest, prior_digest,
            )
            session.address_confirmation = None
            await self._save_state(db, sender, saved, session)
            return PreparedAddressEdit(token, pending)

        current = {item.id: item for item in await self._list(client, token)}
        if command == ADDRESS_DELETE:
            session.adding_address = False
            session.address_confirmation = None
            session.delete_choices = list(current)
            session.address_flow_account = account
            await self._save_state(db, sender, saved, session)
            if not current:
                return "You have no saved Swiggy addresses to delete."
            options = "\n".join(f"{i}. {item.label}" for i, item in enumerate(current.values(), start=1))
            return f"Which saved address do you want to delete?\n{options}\nReply ‘delete address 1’ for address 1."

        choice = ADDRESS_DELETE_CHOICE.fullmatch(command)
        index = int(choice[1]) - 1 if choice else -1
        chosen = current.get(session.delete_choices[index]) if 0 <= index < len(session.delete_choices) else None
        if chosen is None or session.address_flow_account != account:
            return "Send ‘delete address’ to see your current saved addresses first."
        if sum(item.label.casefold() == chosen.label.casefold() for item in current.values()) > 1:
            return "Several saved addresses have this label. Use Swiggy to choose the exact address to delete."
        fingerprint = self._address_fingerprint(chosen)
        if fingerprint is None:
            return "Swiggy didn’t provide enough details to confirm this address. Delete it in Swiggy instead."
        confirmation = AddressConfirmation(
            code=secrets.token_hex(6), expires_at=int(time.time()) + 600, account=account,
            delete_id=chosen.id, delete_fingerprint=fingerprint,
        )
        session.delete_choices = []
        session.address_flow_account = None
        session.address_confirmation = confirmation
        await self._save_state(db, sender, saved, session)
        return (
            f"Delete {chosen.label} ({chosen.addressLine}) from Swiggy? This can’t be undone. "
            f"Reply ‘confirm address {confirmation.code}’ or ‘cancel address’."
        )

    async def _send_address_edit(self, edit: PreparedAddressEdit) -> tuple[str | None, bool]:
        async with httpx.AsyncClient(transport=self._transport, timeout=5, follow_redirects=False) as client:
            async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
                return await self._call(client, edit.token, name, arguments)

            addresses = SwiggyAddressManagement(call)
            try:
                if edit.confirmation.new_address is not None:
                    await addresses.create(edit.confirmation.new_address)
                    return "Swiggy saved your address. Send ‘addresses’ to choose where to shop.", False
                if edit.confirmation.delete_id is not None:
                    address_id = edit.confirmation.delete_id
                    await addresses.delete(address_id, confirmed_address_id=address_id)
                    return "Swiggy deleted that address. Send ‘addresses’ to choose where to shop.", False
            except ReconnectRequired:
                return None, True
            except httpx.HTTPStatusError as error:
                return None, error.response.status_code == 403
            except (httpx.HTTPError, ValidationError, SavedAddressesUnavailable):
                return None, False
        return None, False

    def _cart(self, client: httpx.AsyncClient, token: str) -> SwiggyCart:
        async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
            try:
                return await self._call(client, token, name, arguments)
            except ReconnectRequired:
                if name in {"update_cart", "clear_cart"}:
                    raise CartWriteDenied from None
                raise
            except httpx.HTTPStatusError as exc:
                if name in {"update_cart", "clear_cart"} and exc.response.status_code == 403:
                    raise CartWriteDenied from None
                raise
        return SwiggyCart(call)

    def _cart_target(
        self, sender: bytes, generation: str, address: str | None, items: list[CartQuantity],
    ) -> bytes:
        target = [generation, address if items else None, sorted((item.identity, item.quantity) for item in items)]
        return hmac.digest(self._key, b"cart-target:v2:" + sender + repr(target).encode(), "sha256")

    async def _get_cart_generation(
        self, db: asyncpg.Connection, sender: bytes, *, initialize: bool = False,
    ) -> str | None:
        encrypted = await db.fetchval("SELECT encrypted_tokens FROM swiggy_connections WHERE sender_hash = $1", sender)
        tokens = StoredTokens.model_validate_json(self._encryption.decrypt(encrypted))
        generation = tokens.cart_generation
        # Seed older credentials only when no unresolved claim exists. An old writer
        # that dropped the generation cannot thereby make an old claim verifiable.
        if generation is None and initialize:
            generation = secrets.token_hex(16)
            stored = StoredTokens.from_provider(tokens, generation)
            await db.execute(
                "UPDATE swiggy_connections SET encrypted_tokens = $2 WHERE sender_hash = $1",
                sender, self._encryption.encrypt(stored.model_dump_json().encode()),
            )
        return generation

    def _search_code(self, search: SearchChoices) -> str:
        return hmac.digest(self._key, search.model_dump_json().encode(), "sha256").hex()[:12]

    def _cart_reply(self, cart: CartSnapshot, *, editable: bool = True) -> str:
        bill = cart.bill_reply()
        if not editable or not self._cart_writes_enabled or not cart.items or not cart.safe_to_replace:
            return bill
        code = cart.fingerprint[:12]
        return f"{bill}\n\nTo edit this cart, say ‘remove 1 {code}’, ‘set 1 to 2 {code}’, or ‘clear cart {code}’."

    @staticmethod
    async def _get_cart_claim(db: asyncpg.Connection, sender: bytes) -> CartClaim | None:
        row = await db.fetchrow(
            """
            SELECT CASE WHEN target_expires_at > clock_timestamp() THEN target_digest END AS target, write_denied
            FROM shopping_cart_claim WHERE sender_hash = $1
            """, sender,
        )
        return CartClaim(target=row["target"], denied=row["write_denied"]) if row is not None else None

    @staticmethod
    async def _clear_cart_claim(db: asyncpg.Connection, sender: bytes) -> None:
        await db.execute("DELETE FROM shopping_cart_claim WHERE sender_hash = $1", sender)

    async def _prepare_cart(
        self, db: asyncpg.Connection, sender: bytes, saved: str | None, session: AddressSession,
        body: str, client: httpx.AsyncClient, token: str,
    ) -> str | PreparedShoppingEdit:
        if body not in CART_READ and not self._cart_writes_enabled:
            return "You can view the cart here. To change it, open Swiggy."
        claim = await self._get_cart_claim(db, sender) if self._cart_writes_enabled else None
        add = CART_ADD.fullmatch(body)
        requested = None
        if add is not None and claim is None:
            options = session.search
            index = int(add[1]) - 1
            if options is None or index >= len(options.packs):
                return "Find a product and choose one of its numbered options first."
            if add[3] != self._search_code(options):
                return self._more_options(session)
            requested = options.packs[index]
            results = await self._search(client, token, options.query, options.address_id)
            if not any(
                item.identity == requested.identity and item.available
                for item in variants(results.products + (results.similarProducts or []))
            ):
                return "That pack is no longer confirmed in stock. Search again for current options."

        current = await self._cart(client, token).read()
        latest = self._cart_reply(current, editable=claim is None)
        previous = session.cart_fingerprint
        session.cart_fingerprint = current.fingerprint
        if claim is not None:
            if claim.denied:
                prefix = "Swiggy declined the previous cart edit."
            else:
                if claim.target is None:
                    return f"{CART_CLAIM_EXPIRED}\n\n{latest}"
                generation = await self._get_cart_generation(db, sender)
                if generation is None or not self._matches_claim(sender, generation, current, claim):
                    return f"{CART_UNCERTAIN}\n\n{latest}"
                prefix = "The cart now matches your previous edit."
            await self._clear_cart_claim(db, sender)
            await self._save_state(db, sender, saved, session)
            return f"{prefix}\n\n{self._cart_reply(current)}"
        if body in CART_READ:
            await self._save_state(db, sender, saved, session)
            return latest
        remove, change, clear = CART_REMOVE.fullmatch(body), CART_SET.fullmatch(body), CART_CLEAR.fullmatch(body)
        code = remove[2] if remove else change[3] if change else clear[1] if clear else None
        if ((add is None and code != current.fingerprint[:12])
                or (previous is not None and previous != current.fingerprint)):
            await self._save_state(db, sender, saved, session)
            return f"Here’s the latest Swiggy cart. Please repeat the edit if you still want it.\n\n{latest}"
        if not current.safe_to_replace:
            return f"I can’t safely edit this cart here. Please review it in Swiggy.\n\n{latest}"

        items = current.quantities
        address = current.address_id
        if add is not None and requested is not None and session.search is not None:
            chosen_address = session.search.address_id
            if items and address != chosen_address:
                return f"Your cart uses a different delivery address. Please review it in Swiggy.\n\n{latest}"
            address = chosen_address
            quantity = int(add[2] or 1)
            for index, item in enumerate(items):
                if item.identity == requested.identity:
                    items[index] = item.model_copy(update={"quantity": item.quantity + quantity})
                    break
            else:
                items.append(CartQuantity(
                    spin_id=requested.spin_id, sku_id=requested.sku_id, quantity=quantity,
                ))
        elif clear is not None:
            if not items:
                return latest
            items = []
        else:
            choice = remove or change
            if choice is None:
                return f"Show your cart to choose an item.\n\n{latest}"
            index = int(choice[1]) - 1
            if index >= len(items):
                return f"That item number is outside your current cart.\n\n{latest}"
            if change is not None:
                items[index] = items[index].model_copy(update={"quantity": int(change[2])})
            else:
                items.pop(index)
        if address is None:
            return "Swiggy hasn’t confirmed the cart’s address. Please review it in Swiggy."
        generation = await self._get_cart_generation(db, sender, initialize=True)
        if generation is None:
            return CART_UNCERTAIN
        target = self._cart_target(sender, generation, address, items)
        if target == self._cart_target(sender, generation, current.address_id, current.quantities):
            return latest

        await db.execute(
            """
            INSERT INTO shopping_cart_claim (sender_hash, target_digest, target_expires_at)
            VALUES ($1, $2, clock_timestamp() + interval '23 hours 30 minutes')
            """, sender, target,
        )
        await self._save_state(db, sender, saved, session)
        return PreparedCartEdit(token=token, address=address, items=items)

    def _matches_claim(self, sender: bytes, generation: str, cart: CartSnapshot, claim: CartClaim) -> bool:
        return (
            claim.target is not None and cart.safe_to_replace
            and hmac.compare_digest(
                self._cart_target(sender, generation, cart.address_id, cart.quantities), claim.target,
            )
        )

    async def _send_cart_edit(
        self, db: asyncpg.Connection, sender: bytes, prepared: PreparedCartEdit,
    ) -> tuple[CartSnapshot | None, CartWriteReceipt | None]:
        async with httpx.AsyncClient(transport=self._transport, timeout=5, follow_redirects=False) as client:
            cart = self._cart(client, prepared.token)
            receipt = None
            try:
                receipt = await cart.replace(prepared.address, prepared.items)
            except CartWriteDenied:
                # Commit the denial before the follow-up read, which can fail independently.
                await db.execute(
                    """
                    UPDATE shopping_cart_claim SET write_denied = true,
                        target_digest = NULL, target_expires_at = NULL
                    WHERE sender_hash = $1
                    """, sender,
                )
            except (httpx.HTTPError, ValidationError, SavedAddressesUnavailable, CartWriteUnconfirmed):
                # A timeout, malformed response or provider failure might follow an applied write.
                pass
            try:
                return await cart.read(), receipt
            except (ReconnectRequired, httpx.HTTPError, ValidationError, SavedAddressesUnavailable):
                return None, receipt

    async def _finish_cart_edit(
        self, db: asyncpg.Connection, sender: bytes, current: CartSnapshot | None, receipt: CartWriteReceipt | None,
    ) -> str:
        claim = await self._get_cart_claim(db, sender)
        if claim is None:
            return CART_UNCERTAIN
        if current is None:
            return CART_DENIED_CHECK if claim.denied else CART_UNCERTAIN
        if claim.denied:
            prefix = "Swiggy declined the cart edit."
        else:
            generation = await self._get_cart_generation(db, sender)
            if claim.target is None or generation is None:
                return f"{CART_UNCERTAIN}\n\n{self._cart_reply(current, editable=False)}"
            matched = self._matches_claim(sender, generation, current, claim)
            adjusted = (
                receipt is not None and receipt.acknowledged.safe_to_replace and current.safe_to_replace
                and self._cart_target(sender, generation, receipt.acknowledged.address_id, receipt.acknowledged.quantities)
                == self._cart_target(sender, generation, current.address_id, current.quantities)
            )
            if not matched and not adjusted:
                return f"{CART_UNCERTAIN}\n\n{self._cart_reply(current, editable=False)}"
            prefix = "Cart updated." if matched else "Swiggy shows a different cart than requested. Review the items below."
        await self._clear_cart_claim(db, sender)
        saved, session = await self._load_state(db, sender)
        session.cart_fingerprint = current.fingerprint
        await self._save_state(db, sender, saved, session)
        notes = list(receipt.adjustments) if receipt else []
        return "\n".join([prefix, *notes, "", self._cart_reply(current)])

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
        actions = "Reply ‘keep’ for your list, or ‘more options’."
        if self._cart_writes_enabled:
            actions = f"Reply ‘add 1 {self._search_code(options)}’ for your cart, ‘keep’ for your list, or ‘more options’."
        return f"For {address.label}: {lead}. {actions}"

    def _more_options(self, session: AddressSession) -> str:
        if session.search is None or not session.search.packs:
            return "Search first, for example ‘find milk’."
        options = session.search
        title = "Available alternatives" if options.alternative else "Available matches"
        lines = "\n".join(f"{i}. {pack.listing}" for i, pack in enumerate(options.packs, start=1))
        actions = "Reply ‘keep 1’ for your list."
        if self._cart_writes_enabled:
            actions = f"Reply ‘add 1 {self._search_code(options)}’ for your cart or ‘keep 1’ for your list."
        return f"{title}:\n{lines}\n{actions}"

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
            self._encryption.encrypt(session.model_dump_json().encode()) if session.temporary else None,
        )
