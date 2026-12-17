"""Address, search, and cart messages for the shopping worker."""

import hashlib
import hmac
import json
import math
import re
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Literal

import asyncpg
import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    ValidationError,
)

from grocer_backend import swiggy_transport
from grocer_backend.address_management import (
    SavedAddress,
    SavedAddressesUnavailable,
    SwiggyAddressManagement,
)
from grocer_backend.address_writer import (
    ADDRESS_ADD,
    ADDRESS_CHECK,
    AddressConfirmation,
    AddressWriter,
    PreparedAddressEdit,
    is_address_management_message,
)
from grocer_backend.cart import (
    CartQuantity,
    CartSnapshot,
    CartWriteReceipt,
    CartWriteUnconfirmed,
    SwiggyCart,
)
from grocer_backend.checkout_approval import CheckoutUnavailable
from grocer_backend.checkout_flow import (
    CHECKOUT_LOCKED,
    CHECKOUT_PENDING,
    CHECKOUT_UNKNOWN,
    CheckoutClaim,
    CheckoutFlow,
    IssuedCheckoutPrompt,
)
from grocer_backend.checkout_provider import SwiggyCheckout
from grocer_backend.checkout_recovery import CheckoutRecovery
from grocer_backend.conversation_interpreter import GroqConversationInterpreter
from grocer_backend.delivery_worker import DeliveryMilestoneWorker, delivery_status_poll
from grocer_backend.order_history import (
    OrderHistoryUnavailable,
    OrderReadRequest,
    SwiggyOrderHistory,
    grounded_order_overview,
    order_read_request,
)
from grocer_backend.privacy import deletion_pending, retain_confirmed_delivery_ids
from grocer_backend.privacy_worker import PrivacyWorker
from grocer_backend.private_address import PrivateAddressDraft
from grocer_backend.product_binding import bind_named_product
from grocer_backend.products import (
    MAX_LIST_ITEMS,
    ListedPack,
    Pack,
    SearchChoices,
    SearchPage,
    describe_changes,
    rank,
    rupees,
    variants,
)
from grocer_backend.reorder import ReorderRequest, ReorderUnavailable, plan_reorder
from grocer_backend.shared_shopping import (
    SHOPPING_MESSAGE_LIMIT,
    SharedAction,
    SharedContext,
    SharedPlan,
)
from grocer_backend.shopper_language import (
    ADD_ADDRESS,
    USE_ADDRESS,
    named_edit,
    public_text,
)
from grocer_backend.shopping_projection import (
    ShoppingIssue,
    has_ambiguous_demonstrative_subject,
    has_unresolved_clause_scope,
)
from grocer_backend.support import support_reply
from grocer_backend.swiggy_oauth import (
    TOKEN_URL,
    StoredTokens,
    SwiggyAuthorization,
    TokenResponse,
)
from grocer_backend.tips import unit_price_tip
from grocer_backend.tracking import SwiggyTracking
from grocer_backend.whatsapp_delivery import (
    AddressPrompt,
    WhatsAppDelivery,
    queue_reply,
)

# Keep the existing delivery and read-only verifier imports stable.
ReconnectRequired = swiggy_transport.ReconnectRequired
SWIGGY_URL = swiggy_transport.SWIGGY_URL
tool_data = swiggy_transport.tool_data

REPEAT_ORDER = re.compile(
    r"(?:(?:can|could|would) you |please |i(?:'d| would) like to )?"
    r"(?:(?:reorder|repeat) (?:my |the )?(?:last|previous|latest) order|"
    r"(?:buy|order|get) (?:my |the )?last order again|reorder|same as last time)[?.!]?"
)
SUGGEST_HISTORY = re.compile(
    r"(?:(?:please|can you|could you|would you) )?(?:suggest|recommend) "
    r"(?:groceries|products|items|something) (?:based on|from|using) (?:my )?(?:past orders|order history)[?.!]?"
)

GO_TO_ITEMS = re.compile(
    r"(?:(?:please|can you|could you) )?(?:show|find|see|list) (?:me )?(?:my |the )?"
    r"(?:frequently ordered|go.to|usual) items[?.!]?"
)

_RETIRED_CATALOG_REQUEST = re.compile(r"(?:find|search(?: for)?)(?:\s+.{1,120})?")
_RETIRED_CART_REQUEST = re.compile(
    r"(?:please )?(?:only )?add (?:the )?.+[.!]?"
    r"|(?:please )?(?:empty|clear) (?:(?:my|the) )?(?:basket|cart)[.!]?"
)
_RETIRED_CATALOG_FOLLOWUP = {"more options", "what else do you have", "show me more", "any other options"}


ADDRESS_COMMANDS = {"address", "addresses", "change address"}
ADDRESS_CHOICE = re.compile(r"(?:use )?([1-9][0-9]?)(?: (today|as default))?")
CART_READ = {
    "cart", "show cart", "bill", "show bill", "show my cart", "what's in my cart",
    "show my bill", "show me my bill", "show me my cart",
}
CART_UNCERTAIN = "I couldn’t confirm the last cart change. I’ve paused cart edits. Send ‘Show my cart’ to check again."
CART_DENIED_CHECK = "Swiggy declined the cart edit. Please check your cart before another edit."
CART_CLAIM_EXPIRED = (
    "I can’t verify the earlier cart change anymore. Cart edits here are paused. "
    "Please review your cart in Swiggy or contact Swiggy support."
)
UNAVAILABLE = "I couldn’t check your saved addresses. Please try again in a moment."
STOCK_UNKNOWN = "I couldn’t check stock or prices. Please try again in a moment."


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
    button: str | None = None


def is_cart_message(body: str) -> bool:
    return body.replace("’", "'").rstrip("?!.") in CART_READ


def _is_retired_shopping_request(command: str) -> bool:
    # A mixed request can still contain an independent account or order read.
    if re.search(r"\b(?:addresses|orders?|delivery)\b", command):
        return False
    return bool(
        is_cart_message(command)
        or command.rstrip("?!.") in _RETIRED_CATALOG_FOLLOWUP
        or re.fullmatch(r"keep(?: [1-3])?", command)
        or _RETIRED_CATALOG_REQUEST.fullmatch(command)
        or _RETIRED_CART_REQUEST.fullmatch(command)
        or named_edit(command)
    )


class Strict(BaseModel):
    model_config = ConfigDict(strict=True)


class QueuedAddressMessage(Strict):
    sender: str
    body: str
    button: str | None = None


@dataclass(frozen=True)
class CartClaim:
    target: bytes | None
    denied: bool


@dataclass(frozen=True)
class PreparedCartEdit:
    token: str
    address: str
    items: list[CartQuantity]
    extra: str = ""


@dataclass(frozen=True)
class PreparedPayment:
    token: str
    claim: CheckoutClaim


PreparedShoppingEdit = PreparedCartEdit | PreparedAddressEdit | PreparedPayment


class SearchPermission(Strict):
    query: str
    account: str
    code: str
    expires_at: int


class CartChoice(Strict):
    code: str
    account: str
    expires_at: int
    fingerprint: str
    options: SearchChoices | None = None
    condition: str | None = None
    quantity: int = Field(default=1, ge=1, le=99)


class RepeatChoice(Strict):
    code: str
    account: str
    digest: str
    expires_at: int


class CartReference(Strict):
    message_id: int = Field(gt=0)
    identity: tuple[str, str]
    outbox_id: int | None = None
    accepted_at: datetime | None = None


class CatalogReference(Strict):
    message_id: int = Field(gt=0)
    account: str
    address_id: str
    address_fingerprint: str
    query: str
    packs: list[Pack] = Field(min_length=1, max_length=3)
    outbox_id: int | None = None
    accepted_at: datetime | None = None


class SharedCartApproval(Strict):
    code: str
    account: str
    expires_at: int
    fingerprint: str
    bill_digest: str
    address_fingerprint: str
    actions: list[SharedAction] | None = None
    reference_identity: tuple[str, str] | None = None
    catalog_reference: CatalogReference | None = None
    replacement_digest: str | None = None
    # Existing encrypted sessions may contain the old single-item approval.
    identity: tuple[str, str] | None = None
    quantity: int | None = Field(default=None, ge=1, le=99)
    message_id: int = Field(gt=0)
    outbox_id: int | None = None
    accepted_at: datetime | None = None


class AddressSession(Strict):
    shared_cart_approval: SharedCartApproval | None = None
    repeat: RepeatChoice | None = None
    shown_orders: list[str] = Field(default_factory=list, max_length=5)
    order_account: str | None = None
    order_kind: Literal["history", "tracking"] = "history"
    order_needs_explicit_reference: bool = False
    cart_choice: CartChoice | None = None
    search_permission: SearchPermission | None = None
    draft: PrivateAddressDraft | None = None
    adding_address: bool = False
    address_flow_account: str | None = None
    delete_choices: list[str] = Field(default_factory=list)
    address_confirmation: AddressConfirmation | None = None
    active_id: str | None = None
    choices: list[str] = Field(default_factory=list)
    pending_query: str | None = None
    pending_catalog: list[str] = Field(default_factory=list, max_length=4)
    search: SearchChoices | None = None
    search_account: str | None = None
    search_address_fingerprint: str | None = None
    shown: int = 0
    items: list[ListedPack] = Field(default_factory=list, max_length=MAX_LIST_ITEMS)
    checked_address: str | None = None
    cart_fingerprint: str | None = None
    cart_account: str | None = None
    cart_reference: CartReference | None = None
    catalog_reference: CatalogReference | None = None

    @property
    def temporary(self) -> bool:
        return bool(
            self.shared_cart_approval or self.repeat or self.shown_orders or self.cart_choice or self.search_permission or self.active_id or self.choices or self.pending_query or self.pending_catalog or self.search or self.items
            or self.catalog_reference or self.cart_fingerprint or self.adding_address or self.delete_choices or self.address_confirmation
        )


class CartWriteDenied(Exception):
    """The provider refused authorization on the mutation request itself."""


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
        intent: GroqConversationInterpreter | None = None,
        cart_writes_enabled: bool = False,
        address_writes_enabled: bool = False,
        preview_writes_until: datetime | None = None,
        checkout_simulation: bool = False,
        shared_shopping_enabled: bool = False,
    ) -> None:
        self._pool = pool
        self._key = secret.encode()
        # No environment flag or real HTTP client can enable automated orders.
        if checkout_simulation and (not isinstance(transport, httpx.MockTransport) or preview_shopper):
            raise ValueError("Checkout simulation needs an isolated HTTP transport.")
        self._simulate_checkout = checkout_simulation
        self._delivery_worker: DeliveryMilestoneWorker | None = None
        self._checkout = CheckoutFlow(hashlib.sha256(self._key).digest(), encryption, execution_enabled=checkout_simulation, retain_confirmed=retain_confirmed_delivery_ids)
        self._encryption = encryption
        self._authorization = authorization
        self._transport = transport
        self._intent = intent
        self._shared_shopping_enabled = shared_shopping_enabled
        self._local_cart_writes_enabled = cart_writes_enabled
        self._local_address_writes_enabled = address_writes_enabled
        self._preview_writes_until = preview_writes_until
        self._preview_shopper_hash = self._sender_hash(preview_shopper) if preview_shopper else None
        self._provider_io = swiggy_transport.SwiggyTransport(
            pause_on_rate_limit=self._preview_shopper_hash is not None,
        )
        self._address_writer = AddressWriter(
            self._key, transport, self._provider_io,
            generation=self._get_cart_generation, revoke_checkout=self._checkout.revoke,
        )
        self._privacy = PrivacyWorker(
            pool, encryption, transport, self._checkout, call=self._call,
            refresh=self._refresh, generation=self._get_cart_generation, reconnect=ReconnectRequired,
        )

    def configure_delivery(self, delivery: WhatsAppDelivery) -> None:
        poll = delivery_status_poll(self._encryption, self._transport, call=self._call, refresh=self._refresh,
                                    reconnect=ReconnectRequired, unavailable=(SavedAddressesUnavailable,))
        self._delivery_worker = DeliveryMilestoneWorker(self._pool, self._key.decode(), self._encryption,
                                                         self._checkout, poll, delivery.send_once)

    @asynccontextmanager
    async def _open_checkout_provider(self, db: asyncpg.Connection, sender: bytes):
        row = await db.fetchrow("SELECT encrypted_tokens, access_expires_at FROM swiggy_connections WHERE sender_hash=$1", sender)
        if not row:
            yield None
            return
        try:
            tokens = StoredTokens.model_validate_json(self._encryption.decrypt(row["encrypted_tokens"]))
            async with httpx.AsyncClient(transport=self._transport, timeout=25, follow_redirects=False) as client:
                if row["access_expires_at"] <= datetime.now(UTC):
                    tokens = await self._refresh(client, db, sender, tokens)
                if not tokens.cart_generation:
                    yield None
                else:
                    refreshed = row["access_expires_at"] <= datetime.now(UTC)
                    async def call(name: str, args: dict[str, JsonValue]) -> JsonValue:
                        nonlocal tokens, refreshed
                        try:
                            return await self._call(client, tokens.access_token, name, args)
                        except SavedAddressesUnavailable as error:
                            raise CheckoutUnavailable("Swiggy response unavailable") from error
                        except ReconnectRequired:
                            if refreshed or name not in {"get_cart", "get_orders", "get_order_details", "check_payment_status"}:
                                raise
                            refreshed = True
                            tokens = await self._refresh(client, db, sender, tokens)
                            return await self._call(client, tokens.access_token, name, args)
                    yield tokens.cart_generation, SwiggyCheckout(call)
        except (ReconnectRequired, SavedAddressesUnavailable) as error:
            raise CheckoutUnavailable("Connection unavailable") from error

    async def recover_checkout_and_delivery(self) -> None:
        async def confirmed(db, generation, notice):
            if self._delivery_worker:
                await self._delivery_worker.register_confirmed(db, notice.sender_hash, notice.encrypted_recipient,
                                                               generation, notice.attempt_id, notice.address_id)
        recovery = CheckoutRecovery(self._pool, self._checkout, self._encryption)
        await recovery.process_due(self._open_checkout_provider, allowed_sender_hash=self._preview_shopper_hash,
                                   on_confirmed=confirmed)
        if self._delivery_worker:
            await self._delivery_worker.process_due()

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
        # Admit private follow-ups before inspecting the current session.
        # The encrypted inbox and shopper lock preserve worker ordering.
        return 0 < len(text) <= 2000

    async def save(self, messages: list[AddressMessage]) -> None:
        async with self._pool.acquire() as db:
            privacy_installed = await db.fetchval("SELECT to_regclass('shopper_deletion_pending') IS NOT NULL")
            for message in messages:
                if not self.accepts(message.sender):
                    continue
                sender = self._sender_hash(message.sender)
                async with db.transaction():
                    if privacy_installed:
                        connected = await db.fetchval(
                            "SELECT true FROM swiggy_connections WHERE sender_hash = $1 FOR KEY SHARE", sender,
                        )
                        if not connected or await deletion_pending(db, sender):
                            continue
                    payload = QueuedAddressMessage(
                        sender=message.sender, body=message.body, button=message.button,
                    )
                    await db.execute(
                        """
                        INSERT INTO shopping_inbox (event_id, sender_hash, encrypted_message)
                        SELECT $1, sender_hash, $3 FROM swiggy_connections WHERE sender_hash = $2
                        ON CONFLICT (event_id) DO NOTHING
                        """,
                        message.event_id, sender, self._encryption.encrypt(payload.model_dump_json().encode()),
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

    async def recover_deletions(self) -> None:
        await self._privacy.recover_deletions(shopper=self._preview_shopper_hash)

    async def _process_shopper(self, db: asyncpg.Connection, sender: bytes) -> bool:
        async with db.transaction():
            row = await db.fetchrow(
                """
                SELECT id, encrypted_message, EXISTS (
                    SELECT 1 FROM shopping_inbox prior WHERE prior.sender_hash = shopping_inbox.sender_hash
                    AND prior.id < shopping_inbox.id AND prior.processed_at >= shopping_inbox.received_at
                ) AS queued FROM shopping_inbox
                WHERE sender_hash = $1 AND processed_at IS NULL AND expires_at > clock_timestamp()
                ORDER BY id LIMIT 1 FOR UPDATE
                """, sender,
            )
            if row is None:
                return False
            try:
                message = QueuedAddressMessage.model_validate_json(
                    self._encryption.decrypt(row["encrypted_message"])
                )
            except (InvalidToken, ValidationError):
                # Keep the turn's position until normal expiry. An earlier
                # contextual reply cannot skip over this unreadable request.
                await db.execute("UPDATE shopping_inbox SET processed_at = clock_timestamp() WHERE id = $1", row["id"])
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
            last_rate_limit = self._provider_io.retry_until
            try:
                local = await self._privacy.reply(
                    db, sender, connection, message.body, message.button, recipient=recipient,
                )
                if local is not None:
                    result = local
                else:
                    result = await self._respond(
                        db, connection, message.body, message.button, message_id=row["id"], queued=row["queued"],
                    )
            except ReconnectRequired:
                link = await self._authorization.prepare(db, sender, recipient)
                result = f"Please reconnect Swiggy to continue shopping: {link}"
            except (httpx.HTTPError, ValidationError, InvalidToken, UnicodeError, SavedAddressesUnavailable):
                result = "I couldn’t check your Swiggy cart. Please try again." if is_cart_message(
                    message.body.lower()
                ) else UNAVAILABLE
            if isinstance(result, PreparedPayment):
                await self._checkout.bind_recipient(db, result.claim, recipient)
            if isinstance(result, (str, AddressPrompt)):
                outbox_id = await self._queue_shopping_reply(db, recipient, result, last_rate_limit)
                try:
                    saved, session = await self._load_state(db, sender)
                except (InvalidToken, UnicodeError, ValidationError):
                    session = None
                if session is not None:
                    attachment = (
                        session.shared_cart_approval if isinstance(result, AddressPrompt) and result.purpose == "cart"
                        else session.cart_reference if isinstance(result, str) else None
                    )
                    attachments: list[CartReference | CatalogReference | SharedCartApproval | None] = [attachment]
                    if isinstance(result, str):
                        attachments.append(session.catalog_reference)
                    linked = False
                    for exposure in attachments:
                        if exposure is not None and exposure.message_id == row["id"]:
                            exposure.outbox_id = outbox_id
                            linked = True
                    if linked:
                        await self._save_state(db, sender, saved, session)
            # Consume the event in the same commit as its mutation claim. A crash cannot replay it.
            if await deletion_pending(db, sender):
                await db.execute("DELETE FROM shopping_inbox WHERE id = $1", row["id"])
            else:
                await db.execute("UPDATE shopping_inbox SET processed_at = clock_timestamp() WHERE id = $1", row["id"])

        if isinstance(result, PreparedPayment):
            async with httpx.AsyncClient(transport=self._transport, timeout=5) as client:
                try:
                    async def confirmed(connection, notice):
                        generation = await self._get_cart_generation(connection, sender)
                        if self._delivery_worker and generation and notice.order_ids:
                            await self._delivery_worker.register_confirmed(connection, sender, notice.encrypted_recipient,
                                                                           generation, notice.attempt_id, notice.address_id)
                    reply = await self._checkout.send(db, self._payment_provider(client, result.token), result.claim,
                                                      notify=confirmed)
                except (ReconnectRequired, SavedAddressesUnavailable, httpx.HTTPError, ValidationError):
                    reply = CHECKOUT_UNKNOWN
                await self._queue_shopping_reply(db, recipient, reply, last_rate_limit)
        elif isinstance(result, PreparedCartEdit):
            current, receipt = await self._send_cart_edit(db, sender, result)
            async with db.transaction():
                reply = await self._finish_cart_edit(db, sender, current, receipt)
                if result.extra:
                    reply += "\n" + result.extra
                await self._queue_shopping_reply(db, recipient, reply, last_rate_limit)
        elif isinstance(result, PreparedAddressEdit):
            reply, denied = await self._address_writer.send(result)
            async with db.transaction():
                reply = await self._address_writer.complete(db, sender, reply, denied)
                await self._queue_shopping_reply(db, recipient, reply, last_rate_limit)
        return True

    async def _queue_shopping_reply(
        self, db: asyncpg.Connection, recipient: bytes, reply: str | AddressPrompt, last_rate_limit: float,
    ) -> int:
        remaining = self._provider_io.retry_until - time.monotonic()
        if isinstance(reply, str) and self._provider_io.retry_until > last_rate_limit and remaining > 0:
            reply += "\n" + retry_message(remaining)
        return await queue_reply(db, recipient, reply, self._encryption)

    async def record_cart_reply_outcome(
        self, db: asyncpg.Connection, sender: bytes, outbox_id: int, accepted_at: datetime | None,
    ) -> None:
        # Delivery holds the same shopper lock as shopping and reconnect.
        try:
            saved, session = await self._load_state(db, sender)
        except (InvalidToken, UnicodeError, ValidationError):
            return
        changed = False
        for name, attachment in (("cart_reference", session.cart_reference),
                                 ("catalog_reference", session.catalog_reference),
                                 ("shared_cart_approval", session.shared_cart_approval)):
            if attachment is None or attachment.outbox_id is None:
                continue
            if attachment.outbox_id == outbox_id and accepted_at is not None:
                attachment.accepted_at = accepted_at
            elif attachment.accepted_at is not None or outbox_id >= attachment.outbox_id:
                setattr(session, name, None)
            else:
                continue
            changed = True
        if changed:
            await self._save_state(db, sender, saved, session)

    async def _independent_search(
        self, db: asyncpg.Connection, sender: bytes, row: asyncpg.Record, session: AddressSession,
        saved: str | None, query: str,
    ) -> str:
        tokens = StoredTokens.model_validate_json(self._encryption.decrypt(row["encrypted_tokens"]))
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=5, follow_redirects=False) as client:
                if row["access_expires_at"] <= datetime.now(UTC):
                    tokens = await self._refresh(client, db, sender, tokens)
                addresses = await self._list(client, tokens.access_token)
                address = next((a for a in addresses if a.id == (session.active_id or saved)), None)
                if not address:
                    return "I’ll need a saved delivery address for the search.\n"
                result = await self._lookup(client, tokens.access_token, address, session, query)
                session.search_account = await self._get_cart_generation(db, sender)
                return result + "\n"
        except (ReconnectRequired, httpx.HTTPError, ValidationError, SavedAddressesUnavailable):
            return STOCK_UNKNOWN + "\n"

    async def _respond(
        self, db: asyncpg.Connection, row: asyncpg.Record, body: str, button: str | None, *,
        message_id: int, queued: bool,
    ) -> str | AddressPrompt | PreparedShoppingEdit:
        sender = row["sender_hash"]
        saved, session = await self._load_state(db, sender)
        command = body.lower()
        if self._shared_shopping_enabled:
            approval = session.shared_cart_approval
            if button and button.startswith("cart:"):
                if (queued or approval is None or button != "cart:" + approval.code
                        or approval.expires_at <= time.time()
                        or not await self._reply_is_current(db, sender, message_id, approval)):
                    return "That cart confirmation isn’t current. Please check your cart again."
                return await self._respond_shared(db, row, session, body, message_id, approval=approval)
            if approval is not None:
                session.shared_cart_approval = None
                await self._save_state(db, sender, saved, session)
        pending = session.address_confirmation
        repeat = session.repeat
        if repeat and button != repeat.code:
            session.repeat = None
            await self._save_state(db, sender, saved, session)
        if button and button.startswith("checkout:"):
            body = command = "checkout"
        elif button and repeat and button == repeat.code:
            body = command = "reorder"
        elif button:
            if not pending or pending.code != button or pending.expires_at <= time.time():
                return "That confirmation isn’t current. It expired or was already used."
            body = command = "confirm address " + button
        elif command in {"cancel", "never mind", "stop", "cancel address"} and (
            session.adding_address or pending or session.delete_choices
        ):
            body = command = "cancel address"
        elif ADD_ADDRESS.fullmatch(command):
            body = command = ADDRESS_ADD
        elif session.adding_address and not is_address_management_message(command):
            if not self._address_writes_enabled:
                return "Address changes are paused. You can manage addresses in Swiggy."
            account = await self._get_cart_generation(db, sender)
            if not account or session.address_flow_account != account:
                session.draft = None
                session.adding_address = False
                await self._save_state(db, sender, saved, session)
                return "Please start a new address after reconnecting."
            # Separate only an explicitly independent, fully public search.
            # The address fragment stays in the local collector.
            extra = ""
            split = re.fullmatch(
                r"(.+?)[,;]?\s+and (?:please )?(?:find|search for) (?:some )?([a-z ]{1,60})[?.!]?",
                body, re.IGNORECASE,
            )
            if split and public_text(split[2]) and not re.search(r"\b(if|unless|only|when)\b", body, re.IGNORECASE):
                body = split[1]
                extra = await self._independent_search(db, sender, row, session, saved, split[2].lower())
            draft = (session.draft or PrivateAddressDraft()).accept(body)
            session.draft = draft
            if draft.question or not draft.address:
                await self._save_state(db, sender, saved, session)
                return extra + (draft.question or "Which street should I use?")
            address = draft.address
            session.draft = None
            session.adding_address = False
            session.address_flow_account = None
            code = secrets.token_hex(16)
            session.address_confirmation = AddressConfirmation(
                code=code, expires_at=int(time.time()) + 600, account=account, new_address=address,
            )
            await self._save_state(db, sender, saved, session)
            return AddressPrompt(
                extra + f"Save {address.full_address} as {address.category} for {address.user_name}, "
                f"phone ending {address.user_phone[-4:]}? You can also cancel.", code, "Save address",
            )
        elif pending and not is_address_management_message(command) and pending.expires_at > time.time():
            return "Please confirm the address from my last message, or cancel."
        elif command.rstrip("?.!") in {"check the address change", "check my address change", "did my address change"}:
            body = command = ADDRESS_CHECK
        elif USE_ADDRESS.fullmatch(command):
            pass
        elif command.rstrip("?!.") in {"delete what you’ve saved about me", "delete what you've saved about me",
                                        "delete my data", "disconnect swiggy", "stop sending updates"}:
            return "This preview can’t change those account settings yet. No data or preferences were changed."
        elif re.fullmatch(
            r"(?:(?:can i|please|i'd like to|i want to|let me) )?(?:place my order|checkout|check out|"
            r"pay(?: (?:by|with|using|via))?|use)? ?(?:upi|google pay|gpay|phonepe|paytm|qr|qr code)?[?.!]?", command
        ) and re.search(r"\b(?:pay|upi|checkout|check out|place my order|gpay|phonepe|paytm|qr)\b", command):
            body = command = "checkout " + command.rstrip("?.!")
        elif command.rstrip("?!.") in {"yes", "sure", "ok", "okay"}:
            return "No changes made. What would you like to do?"
        help_reply = support_reply(body)
        if help_reply is not None:
            return help_reply
        retained_route = (
            USE_ADDRESS.fullmatch(command) or is_address_management_message(command)
            or command in ADDRESS_COMMANDS or ADDRESS_CHOICE.fullmatch(command)
            or command.startswith("checkout ") or button
            or REPEAT_ORDER.fullmatch(command) or GO_TO_ITEMS.fullmatch(command) or SUGGEST_HISTORY.fullmatch(command)
        )
        order_request = order_read_request(
            body, has_displayed_orders=bool(session.shown_orders), displayed_kind=session.order_kind,
        )
        # Reorder and existing durable claims still need a way to review an uncertain cart outcome.
        recover_cart = False
        read_addresses = False
        order_reads: list[OrderReadRequest] = []
        unresolved = False
        if not (retained_route or order_request):
            if self._shared_shopping_enabled:
                return await self._respond_shared(db, row, session, body, message_id, queued=queued)
            recover_cart = (
                is_cart_message(command)
                and await db.fetchval("SELECT to_regclass('shopping_cart_claim') IS NOT NULL")
                and await self._get_cart_claim(db, sender) is not None
            )
            if not recover_cart:
                if _is_retired_shopping_request(command) or self._intent is None or not public_text(body):
                    return "Shopping requests aren’t available here right now."
                # Only account and order reads remain on the interpreter used by the preview.
                plan = await self._intent.interpret(sanitized_text=body)
                if not plan or not plan.groups:
                    return "What would you like me to check first?"
                unresolved = bool(plan.question)
                for group in plan.groups:
                    if group.dependent:
                        unresolved = True
                        continue
                    action = group.actions[0]
                    if action.kind == "address_list" and re.search(r"\baddresses\b", command):
                        read_addresses = True
                    elif action.kind in {"history", "tracking"}:
                        order_read = grounded_order_overview(body, action.kind) if (
                            action.reference is None and action.quantity is None
                        ) else None
                        if order_read is None:
                            unresolved = True
                        elif order_read not in order_reads:
                            order_reads.append(order_read)
                    else:
                        unresolved = True
                if not (read_addresses or order_reads):
                    return "Shopping requests aren’t available here right now. No changes were made."
        if (
            order_request and order_request.reference and session.order_needs_explicit_reference
            and not re.search(r"\b(?:order|delivery|track)\b", body, re.IGNORECASE)
        ):
            return "Did you mean a product or an order?"
        now = time.monotonic()
        if self._provider_io.retry_until > now:
            return retry_message(self._provider_io.retry_until - now)
        try:
            tokens = StoredTokens.model_validate_json(self._encryption.decrypt(row["encrypted_tokens"]))
        except (InvalidToken, ValidationError):
            raise ReconnectRequired from None
        async with httpx.AsyncClient(transport=self._transport, timeout=5, follow_redirects=False) as client:
            async def dispatch(active: TokenResponse) -> str | AddressPrompt | PreparedShoppingEdit:
                if recover_cart:
                    return await self._prepare_cart(db, sender, saved, session, client, active.access_token)
                if retained_route or order_request:
                    return await self._shop(
                        db, sender, body, client, active, button, message_id=message_id,
                    )
                other_replies: list[str] = []
                if read_addresses:
                    try:
                        addresses = await self._list(client, active.access_token)
                        labels = ", ".join(address.label for address in addresses)
                        other_replies.append("Saved addresses: " + labels if labels else "You have no saved addresses.")
                    except (httpx.HTTPError, SavedAddressesUnavailable, ValidationError):
                        other_replies.append("I couldn’t verify your saved addresses.")
                if order_reads:
                    default, latest = await self._load_state(db, sender)
                    remember_order = len(order_reads) == 1
                    mixed_presentation = bool(other_replies or unresolved)
                    if not remember_order:
                        # Multiple order views have no unique order for a follow-up.
                        latest.shown_orders = []
                        latest.order_account = None
                        latest.order_needs_explicit_reference = False
                        await self._save_state(db, sender, default, latest)
                    for order_read in order_reads:
                        other_replies.append(await self._read_order(
                            db, sender, default, latest, client, active.access_token, order_read,
                            remember=remember_order, explicit_reference=mixed_presentation,
                        ))
                if unresolved:
                    other_replies.append("What else should I check? No changes were made.")
                return "\n".join(other_replies)

            refreshed = row["access_expires_at"] <= datetime.now(UTC)
            if refreshed:
                tokens = await self._refresh(client, db, row["sender_hash"], tokens)
            try:
                # The preparation phase only reads Swiggy. Roll back consumed
                # choices on a 401 so refresh can revalidate the same tap.
                async with db.transaction():
                    return await dispatch(tokens)
            except ReconnectRequired:
                if refreshed:
                    raise
                tokens = await self._refresh(client, db, row["sender_hash"], tokens)
                return await dispatch(tokens)

    @staticmethod
    async def _reply_is_current(
        db: asyncpg.Connection, sender: bytes, message_id: int,
        reference: CartReference | CatalogReference | SharedCartApproval,
    ) -> bool:
        if reference.accepted_at is None:
            return False
        previous = await db.fetchval(
            """
            SELECT id FROM shopping_inbox WHERE sender_hash = $1 AND id < $2
                AND expires_at > clock_timestamp()
                AND (SELECT received_at FROM shopping_inbox WHERE id = $2) > $3::timestamptz
                AND clock_timestamp() < $3::timestamptz + interval '5 minutes'
            ORDER BY id DESC LIMIT 1
            """, sender, message_id, reference.accepted_at,
        )
        return previous == reference.message_id

    async def _current_catalog_reference(
        self, db: asyncpg.Connection, sender: bytes, message_id: int, session: AddressSession,
    ) -> CatalogReference | None:
        reference = session.catalog_reference
        if (reference is not None and await self._reply_is_current(db, sender, message_id, reference)
                and reference.account == await self._get_cart_generation(db, sender)):
            return reference
        return None

    def _remember_catalog_exposure(
        self, session: AddressSession, message_id: int, address: SavedAddress,
    ) -> None:
        choices = session.search
        fingerprint = self._address_writer.fingerprint(address)
        if (choices is not None and not choices.alternative and fingerprint is not None
                and session.search_address_fingerprint == fingerprint
                and session.search_account and choices.address_id == address.id and session.shown
                and choices.packs):
            session.catalog_reference = CatalogReference(
                message_id=message_id, account=session.search_account, address_id=address.id,
                address_fingerprint=fingerprint, query=choices.query, packs=choices.packs[:session.shown],
            )

    async def _respond_shared(
        self, db: asyncpg.Connection, row: asyncpg.Record, session: AddressSession,
        body: str, message_id: int, *, queued: bool = False,
        approval: SharedCartApproval | None = None,
    ) -> str | AddressPrompt | PreparedCartEdit:
        sender = row["sender_hash"]
        reference = None
        catalog = None
        actions = ()
        plan = None
        missing_pack = False
        if approval is None:
            if self._intent is None:
                return ShoppingIssue.UNAVAILABLE.reply
            body = body.strip()
            if len(body) > SHOPPING_MESSAGE_LIMIT:
                return ShoppingIssue.TOO_LONG.reply
            if not body:
                return ShoppingIssue.UNCLEAR.reply
            shown = session.cart_reference
            if (
                not queued and shown and session.cart_account
                and session.cart_account == await self._get_cart_generation(db, sender)
                and await self._reply_is_current(db, sender, message_id, shown)
            ):
                reference = shown
            if not queued:
                catalog = await self._current_catalog_reference(db, sender, message_id, session)
            catalog_alias = "catalog_item" if catalog and len(catalog.packs) == 1 else None
            context = SharedContext(
                message=body, cart_item="cart_item" if reference else None, catalog_item=catalog_alias,
            )
            plan = await self._intent.interpret_shopping(context)
            if isinstance(plan, ShoppingIssue):
                return plan.reply
            actions = plan.independent_cart_actions(context) or ()
            if (
                reference is None and catalog_alias is None and not actions
                and plan.single_independent_action() is not None
                and plan.single_independent_action().kind == "cart_read"
                and has_ambiguous_demonstrative_subject(body)
            ):
                return "Please tell me which pack you mean."
            if actions:
                if len(actions) > 1 and any(action.target == "catalog_item" for action in actions):
                    return "Please tell me which pack to add on its own. No changes were made."
                if has_unresolved_clause_scope(body):
                    return "Please clarify the cart change. No cart changes were made."
                checked = await self._intent.interpret_shopping(context, verify_cart_request=True)
                if isinstance(checked, ShoppingIssue) and checked is ShoppingIssue.UNAVAILABLE:
                    return f"{checked.reply} No cart changes were made."
                checked_actions = checked.independent_cart_actions(context) if isinstance(checked, SharedPlan) else None
                if not checked_actions or self._shared_effects(checked_actions) != self._shared_effects(actions):
                    if isinstance(checked, SharedPlan) and (read := checked.single_independent_action()) and read.kind == "cart_read":
                        plan, actions = checked, ()
                    else:
                        return "Please clarify the cart change. No cart changes were made."
            else:
                missing_pack = any(
                    (action.target == "cart_item" and reference is None)
                    or (action.target == "catalog_item" and catalog_alias is None)
                    for group in plan.groups for action in group.actions
                )
                if missing_pack and not self._shared_read_effects(plan):
                    return "Please tell me which pack you mean. No changes were made."
            if (not actions and not plan.compact_reads and plan.has_complete_evidence(body)
                    and self._shared_read_effects(plan) and has_unresolved_clause_scope(body)):
                checked = await self._intent.interpret_shopping(context, verify_cart_request=True)
                if isinstance(checked, ShoppingIssue) and checked is ShoppingIssue.UNAVAILABLE:
                    return f"{checked.reply} No cart changes were made."
                if (not isinstance(checked, SharedPlan) or not checked.has_complete_evidence(body)
                        or self._shared_read_effects(checked) != self._shared_read_effects(plan)):
                    return "Which part should I check first? No cart changes were made."
        else:
            if not approval.actions or approval.replacement_digest is None:
                return "That cart confirmation isn’t current. Please check your cart again."
            actions = tuple(approval.actions)
        now = time.monotonic()
        if now < self._provider_io.retry_until:
            return retry_message(self._provider_io.retry_until - now)
        try:
            tokens = StoredTokens.model_validate_json(self._encryption.decrypt(row["encrypted_tokens"]))
        except (InvalidToken, ValidationError):
            raise ReconnectRequired from None
        async with httpx.AsyncClient(transport=self._transport, timeout=5, follow_redirects=False) as client:
            refreshed = row["access_expires_at"] <= datetime.now(UTC)
            if refreshed:
                tokens = await self._refresh(client, db, sender, tokens)

            async def dispatch(active: TokenResponse) -> str | AddressPrompt | PreparedCartEdit:
                default, state = await self._load_state(db, sender)
                if actions:
                    if not self._cart_writes_enabled and plan is not None:
                        reads = await self._shared_reads(
                            db, sender, default, state, client, active.access_token, body, message_id,
                            plan, skip_cart_effects=True,
                        )
                        return "\n\n".join(filter(None, (
                            reads, "You can view the cart here. To change it, open Swiggy.",
                        )))
                    result = await self._prepare_shared_cart(
                        db, sender, default, state, client, active.access_token, message_id, actions,
                        reference.identity if reference else None, approval=approval, catalog=catalog,
                        direct=(
                            self._local_cart_writes_enabled and approval is None and not queued
                            and len(actions) == 1 and self._corroborates_single_edit(body, actions[0])
                        ),
                    )
                    if plan is not None and isinstance(result, (str, AddressPrompt)):
                        catalog_reply = await self._shared_reads(
                            db, sender, default, state, client, active.access_token, body, message_id,
                            plan, catalog_only=True,
                        )
                        if catalog_reply:
                            if isinstance(result, AddressPrompt):
                                return replace(result, text=f"{catalog_reply}\n\n{result.text}")
                            return f"{catalog_reply}\n\n{result}"
                    return result
                if plan is None:
                    return "No changes were made."
                return await self._shared_reads(
                    db, sender, default, state, client, active.access_token, body, message_id, plan,
                    missing_pack=missing_pack,
                )

            try:
                async with db.transaction():
                    return await dispatch(tokens)
            except ReconnectRequired:
                if refreshed:
                    raise
                tokens = await self._refresh(client, db, sender, tokens)
                return await dispatch(tokens)

    @staticmethod
    def _corroborates_single_edit(body: str, action: SharedAction) -> bool:
        """Corroborate an exact single effect; this never routes a message or proposes a write."""
        if not action.target_source or "?" in body:
            return False
        words = " ".join(body.casefold().rstrip(" .!").split())
        target = " ".join(action.target_source.casefold().split())
        if correction := re.fullmatch(r"(.+?)[.!—] (?:actually,? |scratch that[, —]+)(.+)", words):
            earlier, final = correction.groups()
            if action.target is not None or not AddressWorker._supersedes_same_pack(earlier, target):
                return False
            words = final.removesuffix(" altogether").removesuffix(" total")
        if action.kind == "cart_add":
            if action.target not in {None, "catalog_item"} or not action.quantity_source or not action.unit_source:
                return False
            count, unit = action.quantity_source.casefold(), action.unit_source.casefold()
            return words in {f"add {count} {unit} of {target}", f"add {count} more {unit} of {target}"}
        if action.kind not in {"cart_set", "cart_remove"} or action.target is not None:
            return False
        if action.kind == "cart_set":
            words = words.removesuffix(" packs").removesuffix(" pack")
        edit = named_edit(words)
        return bool(
            edit and not edit.relative and not edit.unnamed and not edit.search and not edit.others
            and edit.name == target
            and edit.quantity == action.quantity
            and (edit.quantity is not None if action.kind == "cart_set" else edit.quantity is None)
        )

    @staticmethod
    def _supersedes_same_pack(earlier: str, target: str) -> bool:
        if prefix := re.fullmatch(r"add ([a-z]+|[1-9][0-9]?) (?:more )?packs? of (.+)", earlier):
            count, name = prefix.groups()
            if name != target:
                return False
            earlier = f"set {name} {count}"
        else:
            earlier = earlier.removesuffix(" altogether").removesuffix(" total")
            earlier = earlier.removesuffix(" packs").removesuffix(" pack")
        edit = named_edit(earlier)
        return bool(
            edit and edit.name == target and edit.quantity is not None and not edit.unnamed
            and not edit.relative and not edit.others and not edit.search
        )

    @staticmethod
    def _shared_effects(actions: tuple[SharedAction, ...]) -> tuple[tuple[str, str, int | None], ...]:
        return tuple(
            (action.kind, action.target or " ".join((action.target_source or "").casefold().split()), action.quantity)
            for action in actions
        )

    @staticmethod
    def _shared_read_effects(plan: SharedPlan) -> tuple[tuple[str, str | None], ...]:
        return tuple(
            (action.kind, action.query) for group in plan.groups
            if not group.conditions and not group.dependent and len(group.actions) == 1
            for action in group.actions if action.has_read_evidence()
        )

    async def _prepare_shared_cart(
        self, db: asyncpg.Connection, sender: bytes, saved: str | None, session: AddressSession,
        client: httpx.AsyncClient, token: str, message_id: int, actions: tuple[SharedAction, ...],
        reference_identity: tuple[str, str] | None, *, approval: SharedCartApproval | None = None,
        direct: bool = False, catalog: CatalogReference | None = None,
    ) -> str | AddressPrompt | PreparedCartEdit:
        session.shared_cart_approval = None
        session.cart_reference = None
        await self._save_state(db, sender, saved, session)
        if not self._cart_writes_enabled:
            return "You can view the cart here. To change it, open Swiggy."
        if (await db.fetchval("SELECT to_regclass('shopping_checkout_attempt') IS NOT NULL")
                and await self._checkout.blocks_cart(db, sender)):
            return CHECKOUT_PENDING
        if await self._get_cart_claim(db, sender):
            return CART_UNCERTAIN
        current = await self._cart(client, token).read()
        latest = current.bill_reply()
        account = await self._get_cart_generation(db, sender, initialize=approval is None)
        if not account or not current.safe_to_replace:
            return f"I can’t safely edit this cart here. Please review it in Swiggy.\n\n{latest}"
        if approval:
            reference_identity = approval.reference_identity
            catalog = approval.catalog_reference
        if ((approval and (approval.account != account or approval.fingerprint != current.fingerprint))
                or (reference_identity and (session.cart_account != account
                                            or session.cart_fingerprint != current.fingerprint))):
            return f"Your Swiggy cart changed. Please check it before asking again.\n\n{latest}"
        selected = session.active_id or saved
        addresses = await self._list(client, token)
        address = current.address_id
        if address is None and not current.items:
            address = selected or (addresses[0].id if len(addresses) == 1 else None)
        if not address or selected not in {None, address}:
            return f"I couldn’t verify the cart’s delivery address. No changes were made.\n\n{latest}"
        saved_address = next((item for item in addresses if item.id == address), None)
        address_fingerprint = self._address_writer.fingerprint(saved_address) if saved_address else None
        if not address_fingerprint or (approval and address_fingerprint != approval.address_fingerprint):
            return "I couldn’t verify the cart’s delivery address. No changes were made."
        bill_digest = hashlib.sha256(json.dumps(
            [current.cart_total, current.raw_bill], sort_keys=True, separators=(",", ":"),
        ).encode()).hexdigest()
        if approval and bill_digest != approval.bill_digest:
            return f"Your Swiggy bill changed. Please check it before asking again.\n\n{latest}"
        if catalog and (
            catalog.account != account or catalog.address_id != address or catalog.address_fingerprint != address_fingerprint
        ):
            catalog = None
        if catalog is None and any(action.target == "catalog_item" for action in actions):
            return "That delivery or pack choice is no longer current. Please tell me which pack to look for."
        result = await self._shared_replacement(client, token, current, address, actions, reference_identity, catalog)
        if result is None:
            return (
                "I couldn’t match every change to one available pack. "
                f"Which exact packs should I use? No cart changes were made.\n\n{latest}"
            )
        items, changes, prices = result
        if not changes:
            return latest
        digest = hashlib.sha256(json.dumps(
            [self._cart_target(sender, account, address, items).hex(), prices], separators=(",", ":"),
        ).encode()).hexdigest()
        if approval:
            if approval.expires_at <= time.time():
                return "That cart confirmation expired. Please check your cart again."
            if digest != approval.replacement_digest:
                return "The pack or price changed. Please review your list before asking again. No cart changes were made."
            return await self._claim_cart(db, sender, saved, session, token, current, address, items, latest)

        quoted = {pack.identity: pack.price_paise for pack in catalog.packs} if catalog else {}
        if direct and all(identity in quoted and price <= quoted[identity] for identity, price in prices):
            return await self._claim_cart(db, sender, saved, session, token, current, address, items, latest)
        price_notes = [
            f"Price rose from {rupees(quoted[identity])} to {rupees(price)} per pack."
            for identity, price in prices if identity in quoted and price > quoted[identity]
        ] if len(actions) == 1 else []

        code = secrets.token_hex(16)
        session.shared_cart_approval = SharedCartApproval(
            code=code, expires_at=int(time.time()) + 300, account=account, fingerprint=current.fingerprint,
            bill_digest=bill_digest, address_fingerprint=address_fingerprint, actions=list(actions),
            replacement_digest=digest, reference_identity=reference_identity, message_id=message_id,
            catalog_reference=catalog,
        )
        await self._save_state(db, sender, saved, session)
        return AddressPrompt("\n".join(["Confirm these cart changes?", *changes, *price_notes]), code, "Update cart", "cart")

    async def _shared_replacement(
        self, client: httpx.AsyncClient, token: str, current: CartSnapshot, address: str,
        actions: tuple[SharedAction, ...], reference_identity: tuple[str, str] | None,
        catalog: CatalogReference | None,
    ) -> tuple[list[CartQuantity], list[str], list[tuple[tuple[str, str], int]]] | None:
        if len(actions) == 1 and actions[0].kind == "cart_clear":
            return [], ["Remove all packs from your cart."] if current.quantities else [], []
        quantities = {line.identity: line for line in current.quantities}
        prices = []
        changes = []
        seen = set()
        for action in actions:
            catalog_pack = None
            named_cart_item = None
            if action.target is None and action.target_source:
                matches = [
                    line for line in current.items if bind_named_product(action.target_source, [line]) is not None
                ]
                if len(matches) > 1:
                    return None
                if matches:
                    [named_cart_item] = matches
            if action.kind == "cart_add" and catalog:
                if action.target == "catalog_item" and len(catalog.packs) == 1:
                    [catalog_pack] = catalog.packs
                elif action.target is None and action.target_source:
                    catalog_pack = bind_named_product(action.target_source, catalog.packs)
                    if catalog_pack and named_cart_item and catalog_pack.identity != named_cart_item.identity:
                        return None
            if action.target == "catalog_item" and catalog_pack is None:
                return None
            item = None
            if catalog_pack and catalog:
                page = await self._search(client, token, catalog.query, address)
                exact = [pack for pack in variants(page.products)
                         if pack.identity == catalog_pack.identity and pack.label == catalog_pack.label and pack.available]
                if len(exact) != 1:
                    return None
                [pack] = exact
                identity = pack.identity
                label = f"{pack.label} at {rupees(pack.price_paise)} per pack"
                prices.append((identity, pack.price_paise))
            else:
                if action.target == "cart_item":
                    if reference_identity is None or len(current.items) != 1 or current.items[0].identity != reference_identity:
                        return None
                    [item] = current.items
                else:
                    item = named_cart_item
                if item is not None:
                    identity, label = item.identity, item.label
                elif action.kind == "cart_add" and action.target_source:
                    choices = rank(action.target_source, address, await self._search(client, token, action.target_source, address))
                    if choices.alternative or len(choices.packs) != 1:
                        return None
                    [pack] = choices.packs
                    identity, label = pack.identity, f"{pack.label} at {rupees(pack.price_paise)} per pack"
                    prices.append((identity, pack.price_paise))
                else:
                    return None
            if identity in seen:
                return None
            seen.add(identity)
            previous = quantities[identity].quantity if identity in quantities else 0
            if action.kind == "cart_remove":
                quantity = previous - (action.quantity if action.quantity is not None else previous)
            elif action.quantity is not None:
                quantity = previous + action.quantity if action.kind == "cart_add" else action.quantity
            else:
                return None
            if not 0 <= quantity <= 99:
                return None
            if quantity == previous:
                continue
            if item is not None and quantity > previous:
                if item.available is False:
                    return None
                page = await self._search(client, token, item.name.casefold(), address)
                exact = [pack for pack in variants(page.products) if pack.identity == identity and pack.available]
                if len(exact) != 1:
                    return None
                [quote] = exact
                if catalog and any(
                    shown.identity == identity and shown.label != quote.label for shown in catalog.packs
                ):
                    return None
                label = f"{label} at {rupees(quote.price_paise)} per pack"
                prices.append((identity, quote.price_paise))
            if quantity:
                quantities[identity] = CartQuantity(spin_id=identity[0], sku_id=identity[1], quantity=quantity)
            else:
                quantities.pop(identity)
            changes.append(f"{label}: {previous} → {quantity} {'pack' if quantity == 1 else 'packs'}")
        return list(quantities.values()), changes, prices

    async def _shared_reads(
        self, db: asyncpg.Connection, sender: bytes, saved: str | None, session: AddressSession,
        client: httpx.AsyncClient, token: str, body: str, message_id: int, plan: SharedPlan,
        *, catalog_only: bool = False, missing_pack: bool = False, skip_cart_effects: bool = False,
    ) -> str:
        if not plan.has_complete_evidence(body):
            return "Which part should I check first? No cart changes were made."
        replies = []
        seen: set[tuple[str, str | None]] = set()
        unresolved = plan.needs_clarification
        catalog = list(dict.fromkeys(query for kind, query in self._shared_read_effects(plan) if kind == "search" and query))
        addresses = None
        address_prompted = False
        for group in plan.groups:
            if group.dependent or group.conditions or len(group.actions) != 1:
                unresolved = True
                continue
            [action] = group.actions
            if action.kind == "ignore":
                continue
            if catalog_only and action.kind != "search":
                continue
            if skip_cart_effects and action.kind in {"cart_set", "cart_add", "cart_remove", "cart_clear"}:
                continue
            key = (action.kind, action.query.casefold() if action.query else None)
            if key in seen or not action.has_read_evidence():
                unresolved = True
                continue
            seen.add(key)
            try:
                if action.kind == "cart_read":
                    replies.append(await self._prepare_cart(
                        db, sender, saved, session, client, token, message_id=message_id,
                        remember_cart=len(plan.groups) == 1 and not unresolved,
                    ))
                elif action.kind == "more_options":
                    options = session.search
                    account = await self._get_cart_generation(db, sender)
                    if catalog or options is None or not session.shown or session.search_account != account:
                        replies.append("Which product would you like more options for?")
                        continue
                    if not account:
                        replies.append("Reconnect Swiggy to see more options from a verified search.")
                        continue
                    if addresses is None:
                        addresses = await self._list(client, token)
                    selected = session.active_id or saved
                    if selected is None and len(addresses) == 1:
                        selected = addresses[0].id
                    address = next((item for item in addresses if item.id == selected), None)
                    if (options.address_id != selected or address is None
                            or (session.search_address_fingerprint is not None
                                and session.search_address_fingerprint != self._address_writer.fingerprint(address))):
                        session.search = None
                        session.shown = 0
                        await self._save_state(db, sender, saved, session)
                        replies.append("That search's delivery address is no longer current. Which address should I use?")
                        continue
                    replies.append(self._more_options(session))
                    if len(plan.groups) == 1 and not unresolved:
                        self._remember_catalog_exposure(session, message_id, address)
                    await self._save_state(db, sender, saved, session)
                elif action.kind == "search" and action.query:
                    if addresses is None:
                        addresses = await self._list(client, token)
                    selected = session.active_id or saved
                    address = next((item for item in addresses if item.id == selected), None)
                    if address is None and selected is None and len(addresses) == 1:
                        [address] = addresses
                    if address is None:
                        if not address_prompted:
                            address_prompted = True
                            if addresses:
                                session.choices = [item.id for item in addresses]
                                session.pending_query = None
                                session.pending_catalog = catalog
                                session.search = None
                                await self._save_state(db, sender, saved, session)
                                options = "\n".join(f"{i}. {item.label}" for i, item in enumerate(addresses, 1))
                                replies.append(f"Which delivery address should I use?\n{options}")
                            else:
                                replies.append("Please add a delivery address in Swiggy, then ask me to check again.")
                        continue
                    session.pending_query = None
                    session.pending_catalog = []
                    session.search = None
                    session.shown = 0
                    replies.append(await self._lookup(client, token, address, session, action.query))
                    session.search_account = await self._get_cart_generation(db, sender)
                    if len(catalog) > 1:
                        session.search = None  # A generic follow-up cannot select one of several searches.
                        session.shown = 0
                    elif not catalog_only and len(plan.groups) == 1 and not unresolved:
                        self._remember_catalog_exposure(session, message_id, address)
                    await self._save_state(db, sender, saved, session)
                else:
                    unresolved = True
            except (httpx.HTTPError, ValidationError, SavedAddressesUnavailable):
                if action.kind == "search":
                    session.search = None
                    session.shown = 0
                    session.pending_catalog = []
                    session.pending_query = None
                    await self._save_state(db, sender, saved, session)
                replies.append("I couldn’t verify that request with Swiggy.")
        if not catalog_only and (unresolved or (not replies and not skip_cart_effects)):
            if missing_pack:
                question = "Please tell me which pack to change."
            else:
                question = "Please clarify the rest." if replies else "Which part should I check first?"
            replies.append(f"{question} No cart changes were made.")
        return "\n".join(replies)

    async def _refresh(
        self, client: httpx.AsyncClient, db: asyncpg.Connection, sender: bytes, tokens: StoredTokens
    ) -> StoredTokens:
        response = await self._provider_io.post(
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

    async def _call(
        self, client: httpx.AsyncClient, token: str, name: str, arguments: dict[str, JsonValue],
    ) -> JsonValue:
        return await self._provider_io.call(client, token, name, arguments)

    async def _list(self, client: httpx.AsyncClient, token: str) -> list[SavedAddress]:
        async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
            return await self._call(client, token, name, arguments)

        return await SwiggyAddressManagement(call).list_saved()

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
            FROM shopping_state WHERE sender_hash = $1 FOR UPDATE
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
        tokens: TokenResponse, button: str | None, *, message_id: int,
    ) -> str | AddressPrompt | PreparedShoppingEdit:
        token = tokens.access_token
        command = body.lower()
        saved, session = await self._load_state(db, sender)
        checkout = command.startswith("checkout ") or (button and button.startswith("checkout:"))
        if checkout or REPEAT_ORDER.fullmatch(command):
            installed = await db.fetchval("SELECT to_regclass('shopping_checkout_attempt') IS NOT NULL")
            if installed and await self._checkout.blocks_cart(db, sender):
                if checkout:
                    account = await self._get_cart_generation(db, sender)
                    if account:
                        return await self._checkout.status_reply(db, sender, account) or CHECKOUT_UNKNOWN
                    return CHECKOUT_UNKNOWN
                return CHECKOUT_PENDING
            if checkout:
                if not installed or not self._simulate_checkout:
                    return CHECKOUT_LOCKED
                if self._cart_writes_enabled and await self._get_cart_claim(db, sender):
                    return CART_UNCERTAIN
                account = await self._get_cart_generation(db, sender)
                if not account:
                    raise ReconnectRequired

                async def lookup(address_id: str) -> str | None:
                    saved_addresses = await self._list(client, token)
                    return next((a.addressLine for a in saved_addresses if a.id == address_id), None)

                provider = self._payment_provider(client, token)
                if button:
                    claimed = await self._checkout.claim_tap(db, sender, account, provider, lookup, button)
                    return PreparedPayment(token, claimed) if isinstance(claimed, CheckoutClaim) else claimed
                choice = re.search(r"\b(google pay|gpay|phonepe|paytm|qr(?: code)?)$", command)
                prompt = await self._checkout.prepare(db, sender, account, provider, lookup, choice[1] if choice else None)
                if isinstance(prompt, IssuedCheckoutPrompt):
                    return AddressPrompt(prompt.text, prompt.button_id, prompt.title, "checkout")
                return prompt
        if GO_TO_ITEMS.fullmatch(command) or SUGGEST_HISTORY.fullmatch(command):
            addresses = await self._list(client, token)
            active = session.active_id or saved or (addresses[0].id if len(addresses) == 1 else None)
            address = next((item for item in addresses if item.id == active), None)
            if not address:
                return "Which saved delivery address should I use?"
            if SUGGEST_HISTORY.fullmatch(command):
                from grocer_backend.privacy import personalization_allowed
                if not await personalization_allowed(db, sender):
                    return "Personalized suggestions are off."
                async def history_call(name: str, args: dict[str, JsonValue]) -> JsonValue:
                    return await self._call(client, token, name, args)
                history = await SwiggyOrderHistory(history_call).list_orders(count=5)
                bought = {(item.spinId, item.skuId) for order in history.orders for item in order.items
                          if item.spinId and item.skuId}
            else:
                bought = None
            page = SearchPage.model_validate(await self._call(client, token, "your_go_to_items", {"addressId": address.id}))
            packs = [pack for pack in variants(page.products) if pack.available and (bought is None or pack.identity in bought)][:3]
            if not packs:
                return "I couldn’t match your past orders to available packs at this address." if bought is not None else "Swiggy didn’t return any available frequently ordered items for this address."
            session.search = SearchChoices(query="", address_id=address.id, packs=packs, alternative=False)
            session.search_account = await self._get_cart_generation(db, sender)
            session.shown = len(packs)
            await self._save_state(db, sender, saved, session)
            reply = "Frequently ordered items for " + address.label + ":\n" + "\n".join(
                f"• {pack.listing}" for pack in packs
            )
            if self._shared_shopping_enabled and self._cart_writes_enabled:
                reply += "\nYou can ask to add a pack."
            return reply
        request = order_read_request(body, has_displayed_orders=bool(session.shown_orders), displayed_kind=session.order_kind)
        if request:
            return await self._read_order(db, sender, saved, session, client, token, request)
        if REPEAT_ORDER.fullmatch(command):
            async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
                return await self._call(client, token, name, arguments)

            account = await self._get_cart_generation(db, sender)
            try:
                return await self._repeat_order(
                    db, sender, saved, session, account, SwiggyOrderHistory(call), client, token, button,
                )
            except (OrderHistoryUnavailable, ValidationError, httpx.HTTPError, SavedAddressesUnavailable):
                return "I couldn’t verify your order history. Try again or check Orders in Swiggy."
        if button or is_address_management_message(body.lower()):
            async def list_saved() -> list[SavedAddress]:
                return await self._list(client, token)

            async def persist() -> None:
                await self._save_state(db, sender, saved, session)

            return await self._address_writer.prepare(
                db, sender, session, body, token, button, enabled=self._address_writes_enabled,
                list_saved=list_saved, persist=persist,
            )
        current = {item.id: item for item in await self._list(client, token)}
        if saved is not None and saved not in current:
            saved = None
        if session.active_id not in current:
            session.active_id = None
        address = current.get(session.active_id or saved or "")
        if not current:
            session.search = None
            session.choices = []
            await self._save_state(db, sender, None, session)
            return "Please add a delivery address in Swiggy, then ask me to check again."

        command = body.lower()
        choice = ADDRESS_CHOICE.fullmatch(command)
        confirmed_default = False
        named = USE_ADDRESS.fullmatch(command)
        if named:
            matches = [item for item in current.values() if item.label.casefold() == named[1]]
            if len(matches) != 1:
                return "Which saved delivery address should I use? " + ", ".join(i.label for i in current.values())
            address = matches[0]
            confirmed_default = "default" in (named[2] or "") or (saved is None and not named[2])
            if confirmed_default:
                saved = address.id
            session.active_id = None if confirmed_default else address.id
            session.choices = []
        elif choice is not None:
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
            return f"Which delivery address? You can use its name.\n{options}"

        if session.search is not None and session.search.address_id != address.id:
            session.search = None
        notices = await self._recheck(client, token, address, session)
        if (choice or named) and session.pending_catalog:
            queries = session.pending_catalog
            session.pending_catalog = []
            session.search_account = await self._get_cart_generation(db, sender)
            results = []
            for pending_query in queries:
                try:
                    results.append(await self._lookup(client, token, address, session, pending_query))
                except (httpx.HTTPError, ValidationError):
                    results.append(STOCK_UNKNOWN)
            if len(queries) > 1:
                session.search = None
                session.shown = 0
            elif self._shared_shopping_enabled and message_id is not None:
                self._remember_catalog_exposure(session, message_id, address)
            reply = "\n".join(results)
        elif (choice or named) and confirmed_default:
            reply = f"Your default is {address.label}."
        elif choice or named:
            reply = f"Using {address.label} for this shop."
        else:
            reply = f"Using {address.label}."
            if confirmed_default:
                reply += " I’ll remember it as your default."

        if choice is not None:
            session.choices = []
        await self._save_state(db, sender, saved, session)
        return "\n".join([reply, *notices])

    async def _read_order(
        self, db: asyncpg.Connection, sender: bytes, saved: str | None, session: AddressSession,
        client: httpx.AsyncClient, token: str, request: OrderReadRequest, *, remember: bool = True,
        explicit_reference: bool = False,
    ) -> str:
        async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
            return await self._call(client, token, name, arguments)

        account = await self._get_cart_generation(db, sender)
        shown = tuple(session.shown_orders) if account and session.order_account == account else ()
        reader = (
            SwiggyTracking(call, unavailable=(SavedAddressesUnavailable,))
            if request.kind == "tracking" else SwiggyOrderHistory(call)
        )
        try:
            reply = await reader.reply(request.reference, displayed_order_ids=shown)
        except (OrderHistoryUnavailable, ValidationError, httpx.HTTPError, SavedAddressesUnavailable):
            if request.reference is None and session.shown_orders:
                session.shown_orders = []
                session.order_account = None
                session.order_needs_explicit_reference = False
                await self._save_state(db, sender, saved, session)
            return "I couldn’t verify your order history. Try again or check Orders in Swiggy."
        if remember:
            session.shown_orders = list(reply.displayed_order_ids)
            session.order_kind = request.kind
            session.order_account = account
            session.order_needs_explicit_reference = explicit_reference and bool(reply.displayed_order_ids)
            await self._save_state(db, sender, saved, session)
        return reply.text

    def _payment_provider(self, client: httpx.AsyncClient, token: str) -> SwiggyCheckout:
        async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
            return await self._call(client, token, name, arguments)

        return SwiggyCheckout(call)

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

    async def _repeat_order(
        self, db: asyncpg.Connection, sender: bytes, saved: str | None, session: AddressSession,
        account: str | None, history: SwiggyOrderHistory, client: httpx.AsyncClient, token: str, button: str | None,
    ) -> str | AddressPrompt | PreparedCartEdit:
        pending = session.repeat
        if button:
            session.repeat = None
            await self._save_state(db, sender, saved, session)
            if not pending or pending.code != button or pending.account != account or pending.expires_at <= time.time():
                return "This reorder preview expired. Please review a fresh one."
        if not account:
            raise ReconnectRequired
        if self._cart_writes_enabled and await self._get_cart_claim(db, sender):
            return CART_UNCERTAIN
        addresses = await self._list(client, token)
        active = session.active_id or saved or (addresses[0].id if len(addresses) == 1 else None)
        address = next((item for item in addresses if item.id == active), None)
        if not address:
            return "Which saved delivery address should I use for your reorder?"
        orders = await history.list_orders(count=1)
        if not orders.orders:
            return "Swiggy shows no recent Instamart order to repeat."
        order = orders.orders[0]
        if order.isActive or (order.currentStatus or order.status).lower() not in {"delivered", "completed"}:
            return "Your last order isn’t confirmed as delivered. Which items would you like instead?"
        if not 1 <= len(order.items) <= MAX_LIST_ITEMS:
            return "I can’t verify the full list here. Which items would you like to buy again?"
        requested = []
        offers = []
        for row in order.items:
            identity = (row.spinId, row.skuId) if row.spinId and row.skuId else None
            requested.append(ReorderRequest(label=row.name, quantity=row.quantity, identity=identity))
            if identity:
                page = await self._search(client, token, row.name.lower(), address.id)
                offers.extend(variants(page.products))
        current = await self._cart(client, token).read()
        try:
            preview = plan_reorder(requested, offers, offer_address_id=address.id, cart=current)
        except ReorderUnavailable:
            return "Please check your cart and delivery address in Swiggy before reordering."
        text = f"For {address.label} · {preview.reply()}"
        if not preview.available or not self._cart_writes_enabled:
            return text + "\nNo cart changes were made."
        binding = [account, order.orderId, address.model_dump(), current.fingerprint,
                   [item.model_dump() for item in requested], text, [line.identity for line in preview.available]]
        digest = hmac.digest(self._key, json.dumps(binding, sort_keys=True).encode(), "sha256").hex()
        if button and pending:
            if not hmac.compare_digest(digest, pending.digest):
                return "Your cart, order or offers changed. Please request a fresh reorder preview."
            items = preview.quantities_after_acceptance(preview)
            session.cart_account = account
            session.cart_fingerprint = current.fingerprint
            return await self._claim_cart(db, sender, saved, session, token, current, address.id, items, current.bill_reply())
        if len(text) > 900:
            return text[:3500] + "\nThis preview is too long to confirm here. No changes made."
        session.repeat = RepeatChoice(account=account, digest=digest, code=secrets.token_hex(16),
                                      expires_at=int(time.time()) + 300)
        await self._save_state(db, sender, saved, session)
        return AddressPrompt(text + "\nKeep the rest of your cart and add these packs?", session.repeat.code, "Add shown packs")

    async def _prepare_cart(
        self, db: asyncpg.Connection, sender: bytes, saved: str | None, session: AddressSession,
        client: httpx.AsyncClient, token: str, *, message_id: int | None = None, remember_cart: bool = False,
    ) -> str:
        installed = await db.fetchval("SELECT to_regclass('shopping_cart_claim') IS NOT NULL")
        claim = await self._get_cart_claim(db, sender) if installed else None
        current = await self._cart(client, token).read()
        latest = current.bill_reply()
        session.cart_account = await self._get_cart_generation(db, sender, initialize=claim is None and self._cart_writes_enabled)
        session.cart_fingerprint = current.fingerprint
        session.cart_reference = None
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
            return f"{prefix}\n\n{current.bill_reply()}"
        if (remember_cart and message_id is not None and session.cart_account
                and current.address_id and current.safe_to_replace and len(current.items) == 1):
            session.cart_reference = CartReference(message_id=message_id, identity=current.items[0].identity)
        await self._save_state(db, sender, saved, session)
        return latest

    async def _claim_cart(
        self, db: asyncpg.Connection, sender: bytes, saved: str | None, session: AddressSession,
        token: str, current: CartSnapshot, address: str | None, items: list[CartQuantity],
        latest: str, extra: str = "",
    ) -> str | PreparedCartEdit:
        if address is None:
            return "Swiggy hasn’t confirmed the cart’s address. Please review it in Swiggy."
        generation = await self._get_cart_generation(db, sender, initialize=True)
        if generation is None:
            return CART_UNCERTAIN
        target = self._cart_target(sender, generation, address, items)
        if target == self._cart_target(sender, generation, current.address_id, current.quantities):
            return "\n".join(filter(None, (latest, extra)))

        if await db.fetchval("SELECT to_regclass('shopping_checkout_approval') IS NOT NULL"):
            await self._checkout.revoke(db, sender)
        await db.execute(
            """
            INSERT INTO shopping_cart_claim (sender_hash, target_digest, target_expires_at)
            VALUES ($1, $2, clock_timestamp() + interval '23 hours 30 minutes')
            """, sender, target,
        )
        await self._save_state(db, sender, saved, session)
        return PreparedCartEdit(token=token, address=address, items=items, extra=extra)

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
                return f"{CART_UNCERTAIN}\n\n{current.bill_reply()}"
            matched = self._matches_claim(sender, generation, current, claim)
            adjusted = (
                receipt is not None and receipt.acknowledged.safe_to_replace and current.safe_to_replace
                and self._cart_target(sender, generation, receipt.acknowledged.address_id, receipt.acknowledged.quantities)
                == self._cart_target(sender, generation, current.address_id, current.quantities)
            )
            if not matched and not adjusted:
                return f"{CART_UNCERTAIN}\n\n{current.bill_reply()}"
            prefix = "Cart updated." if matched else "Swiggy shows a different cart than requested. Review the items below."
        await self._clear_cart_claim(db, sender)
        saved, session = await self._load_state(db, sender)
        session.cart_fingerprint = current.fingerprint
        await self._save_state(db, sender, saved, session)
        notes = list(receipt.adjustments) if receipt else []
        return "\n".join([prefix, *notes, "", current.bill_reply()])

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
        session.search_address_fingerprint = self._address_writer.fingerprint(address)
        session.shown = 1
        if not options.packs:
            return f"No available match for ‘{query}’ at {address.label}."
        lead = options.packs[0].listing
        if options.alternative:
            lead = f"No exact available match for ‘{query}’. Best alternative: {lead}"
        else:
            lead = f"Best match: {lead}"
        actions = "You can ask for more options."
        if self._cart_writes_enabled and not options.alternative:
            actions = "You can add this pack or ask for more options."
        tip = None if options.alternative else unit_price_tip(page, options.packs[0])
        return f"For {address.label}: {lead}. {actions}" + ("\n" + tip if tip else "")

    def _more_options(self, session: AddressSession) -> str:
        if session.search is None or not session.search.packs:
            return "What product should I look for?"
        if not session.shown:
            return "Which product would you like more options for?"
        options = session.search
        session.shown = len(options.packs)
        title = "Available alternatives" if options.alternative else "Available matches"
        lines = "\n".join(f"{i}. {pack.listing}" for i, pack in enumerate(options.packs, start=1))
        return f"{title}:\n{lines}\nWhich pack would you like?"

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
