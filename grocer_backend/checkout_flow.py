"""Qualify a checkout, commit its claim, and reconcile provider outcomes."""

import hashlib
import hmac
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from email.utils import parsedate_to_datetime
from uuid import UUID, uuid4

import asyncpg
import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from grocer_backend.cart import CartSnapshot, _paise
from grocer_backend.checkout_approval import (
    BUTTON_ID,
    CheckoutAboveLimit,
    CheckoutApproval,
    CheckoutReview,
    CheckoutUnavailable,
    issue_checkout_approval,
    matches_checkout_tap,
)
from grocer_backend.checkout_provider import (
    PLACED,
    PaymentMethod,
    SplitCheckout,
    SwiggyCheckout,
    normalized,
)

AddressLookup = Callable[[str], Awaitable[str | None]]

CHECKOUT_LOCKED = "Checkout is locked in this preview. No payment or order was started."
CHECKOUT_STALE = "This checkout approval has expired or changed. Ask to review your current cart and payment option."
CHECKOUT_PENDING = "Swiggy payment is pending. Cart edits and new checkout attempts are paused."
CHECKOUT_UNKNOWN = (
    "I couldn’t confirm the checkout with Swiggy. Cart edits and new checkout attempts are paused. "
    "Check your orders and payment in Swiggy or contact Swiggy support."
)
CHECKOUT_CONFIRMED = "Swiggy confirmed your Instamart order. You can check delivery updates here or in Swiggy."
CHECKOUT_FAILED = "Swiggy confirmed the payment failed. Ask for a fresh checkout review if you want to try again."
_CHECKOUT_UNAVAILABLE = "Swiggy couldn’t provide the full cart, delivery address, bill, and UPI option for approval."
_RETRY_READ = timedelta(minutes=5)
_RETRY_LATE_ORDER = timedelta(hours=1)
_FAILED_STATUSES = {"failed", "payment failed", "cancelled", "canceled"}
_ORDER_IDS = TypeAdapter(tuple[str, ...])


@dataclass(frozen=True, slots=True)
class IssuedCheckoutPrompt:
    text: str = field(repr=False)
    button_id: str = field(repr=False)
    title: str = "Approve checkout"


@dataclass(frozen=True, slots=True)
class CheckoutClaim:
    attempt_id: UUID
    sender_hash: bytes = field(repr=False)
    address_id: str = field(repr=False)
    upi_app_id: str | None = field(repr=False)
    payable_paise: int
    store_count: int
    approval_expires_at: datetime


@dataclass(frozen=True, slots=True)
class CheckoutNotice:
    attempt_id: UUID
    sender_hash: bytes = field(repr=False)
    encrypted_recipient: bytes | None = field(repr=False)
    text: str
    address_id: str | None = field(default=None, repr=False)
    order_ids: tuple[str, ...] = field(default=(), repr=False)


NotifyCheckout = Callable[[asyncpg.Connection, CheckoutNotice], Awaitable[None]]
RetainConfirmed = Callable[[asyncpg.Connection, bytes, Fernet, tuple[str, ...]], Awaitable[None]]


class _PaymentReference(BaseModel):
    model_config = ConfigDict(strict=True, hide_input_in_errors=True)
    order_id: str
    payment_id: str
    address_id: str
    payable_paise: int
    window_ends_at: datetime
    cadence_ms: int
    payment_link: str | None


def _choice_key(choice: str) -> str:
    key = normalized(choice)
    return {
        "gpay": "google pay",
        "qr": "upi qr",
        "qr code": "upi qr",
        "scan qr": "upi qr",
        "scan a qr code": "upi qr",
    }.get(key, key)


def _cart_review(
    cart: CartSnapshot, address_line: str, generation: str,
    selected: PaymentMethod, available: list[PaymentMethod],
) -> CheckoutReview:
    assert cart.address_id is not None
    return CheckoutReview(
        cart=cart,
        address_id=cart.address_id,
        address_line=address_line,
        connection_generation=generation,
        upi_app_id=selected.id if selected.kind == "intent" else None,
        available_upi_app_ids=frozenset(method.id for method in available if method.kind == "intent"),
        qr_available=selected.kind == "qr",
        qr_option_id=selected.id if selected.kind == "qr" else None,
        payment_label=selected.label,
    )


class CheckoutFlow:
    def __init__(
        self, secret: bytes, encryption: Fernet, *, execution_enabled: bool = False,
        retain_confirmed: RetainConfirmed | None = None,
    ) -> None:
        if len(secret) < 32:
            raise ValueError("Checkout requires a signing secret of at least 32 bytes.")
        self._secret = secret
        self._encryption = encryption
        self._execution_enabled = execution_enabled
        self._retain_confirmed = retain_confirmed

    @property
    def execution_enabled(self) -> bool:
        return self._execution_enabled

    @staticmethod
    async def bind_recipient(db: asyncpg.Connection, claim: CheckoutClaim, encrypted_recipient: bytes) -> None:
        """Bind the signed inbox sender before committing the corresponding checkout claim."""
        if not db.is_in_transaction():
            raise RuntimeError("Bind the verified inbox recipient in the checkout claim transaction.")
        await db.execute(
            """
            UPDATE shopping_checkout_attempt SET encrypted_recipient = $3
            WHERE sender_hash = $1 AND attempt_id = $2 AND state = 'claimed'
            """,
            claim.sender_hash, claim.attempt_id, encrypted_recipient,
        )

    @staticmethod
    async def blocks_cart(db: asyncpg.Connection, shopper_hash: bytes) -> bool:
        return await db.fetchval(
            """
            SELECT EXISTS (SELECT FROM shopping_checkout_attempt
                           WHERE sender_hash = $1 AND state NOT IN ('confirmed', 'failed'))
            """,
            shopper_hash,
        )

    @staticmethod
    async def revoke(db: asyncpg.Connection, shopper_hash: bytes) -> None:
        await db.execute("DELETE FROM shopping_checkout_approval WHERE sender_hash = $1", shopper_hash)

    @staticmethod
    async def due_shoppers(
        db: asyncpg.Connection, *, limit: int = 8, allowed_sender_hash: bytes | None = None,
    ) -> list[bytes]:
        return [row["sender_hash"] for row in await db.fetch(
            """
            SELECT sender_hash FROM shopping_checkout_attempt
            WHERE next_check_at <= clock_timestamp()
                AND (expires_at > clock_timestamp() OR encrypted_recovery_order IS NOT NULL)
                AND ($2::bytea IS NULL OR sender_hash = $2)
            ORDER BY next_check_at, sender_hash LIMIT $1
            """,
            limit, allowed_sender_hash,
        )]

    @staticmethod
    async def defer_unavailable(
        db: asyncpg.Connection, shopper_hash: bytes, *, error: httpx.HTTPError | None = None,
    ) -> None:
        await db.execute(
            """
            UPDATE shopping_checkout_attempt
            SET next_check_at = greatest(clock_timestamp() + $2::interval, $3::timestamptz)
            WHERE sender_hash = $1 AND next_check_at <= clock_timestamp()
                AND (expires_at > clock_timestamp() OR encrypted_recovery_order IS NOT NULL)
            """,
            shopper_hash, _RETRY_READ, _retry_at(error) if error else None,
        )

    @staticmethod
    async def expire(db: asyncpg.Connection) -> None:
        await db.execute("DELETE FROM shopping_checkout_approval WHERE expires_at <= clock_timestamp()")
        await db.execute("DELETE FROM shopping_checkout_receipt WHERE expires_at <= clock_timestamp()")
        await db.execute(
            """
            DELETE FROM shopping_checkout_attempt
            WHERE expires_at <= clock_timestamp() AND state IN ('confirmed', 'failed')
            """
        )
        await db.execute(
            """
            UPDATE shopping_checkout_attempt SET state = 'unknown', encrypted_payment = NULL,
                cart_digest = NULL, encrypted_recipient = NULL, confirm_claimed_at = NULL,
                next_check_at = CASE WHEN encrypted_recovery_order IS NOT NULL THEN next_check_at END
            WHERE expires_at <= clock_timestamp()
                AND (state <> 'unknown' OR encrypted_payment IS NOT NULL OR cart_digest IS NOT NULL
                     OR encrypted_recipient IS NOT NULL OR confirm_claimed_at IS NOT NULL
                     OR (encrypted_recovery_order IS NULL AND next_check_at IS NOT NULL))
            """
        )

    @staticmethod
    async def _facts(
        provider: SwiggyCheckout, address_lookup: AddressLookup,
    ) -> tuple[CartSnapshot, str, list[PaymentMethod], str | None]:
        cart = await provider.cart.read()
        if not cart.items or not cart.address_id or not cart.safe_to_replace:
            raise CheckoutUnavailable(_CHECKOUT_UNAVAILABLE)
        address_line = await address_lookup(cart.address_id)
        if not address_line or not address_line.strip():
            raise CheckoutUnavailable(_CHECKOUT_UNAVAILABLE)
        options = await provider.options()
        return cart, address_line, options.upi_methods(), options.paymentAmount

    async def prepare(
        self, db: asyncpg.Connection, shopper_hash: bytes, generation: str, provider: SwiggyCheckout,
        address_lookup: AddressLookup, choice: str | None = None,
    ) -> str | IssuedCheckoutPrompt:
        if not self._execution_enabled:
            return CHECKOUT_LOCKED
        status = await self.status_reply(db, shopper_hash, generation)
        if status:
            return status
        # Subsequent payment choices revoke the earlier button even if qualification fails.
        await self.revoke(db, shopper_hash)
        try:
            cart, address_line, methods, provider_amount = await self._facts(provider, address_lookup)
            if not methods:
                return "Swiggy did not offer UPI for this cart. You can check the available options in Swiggy."
            selected = [method for method in methods if choice and _choice_key(method.label) == _choice_key(choice)]
            if len(selected) != 1:
                labels = ", ".join(dict.fromkeys(method.label for method in methods))
                return f"Swiggy offers {labels} for this cart. Which would you like to use?"
            [method] = selected
            current = _cart_review(cart, address_line, generation, method, methods)
            issued = issue_checkout_approval(
                current, shopper_hash=shopper_hash, secret=self._secret, now=datetime.now(UTC),
            )
            if provider_amount is not None and _paise(provider_amount) != issued.payable_paise:
                raise CheckoutUnavailable(_CHECKOUT_UNAVAILABLE)
        except CheckoutAboveLimit:
            return "The full bill is over ₹1,000. Edit your cart and ask for a fresh checkout review."
        except (CheckoutUnavailable, ValidationError):
            return _CHECKOUT_UNAVAILABLE
        text = f"{cart.bill_reply(address_line)}\nPayment: {method.label}\nTap to approve within 10 minutes."
        if len(text.encode("utf-16-le")) // 2 > 1024:
            return "The full bill is too long for the WhatsApp approval. Review your cart and check out in Swiggy."
        await db.execute(
            """
            INSERT INTO shopping_checkout_approval (sender_hash, button_digest, review_digest, encrypted_choice, expires_at)
            VALUES ($1, $2, $3, $4, $5)
            """,
            shopper_hash, issued.approval.button_digest, issued.approval.review_digest,
            self._encryption.encrypt(method.id.encode()), issued.approval.expires_at,
        )
        return IssuedCheckoutPrompt(text, issued.button_id.removeprefix("checkout:"))

    def _digest(self, shopper_hash: bytes, label: bytes, value: str) -> bytes:
        return hmac.digest(self._secret, label + b"\0" + shopper_hash + value.encode(), "sha256")

    async def claim_tap(
        self, db: asyncpg.Connection, shopper_hash: bytes, generation: str,
        provider: SwiggyCheckout, address_lookup: AddressLookup, button_id: str,
    ) -> str | CheckoutClaim:
        if not self._execution_enabled:
            return CHECKOUT_LOCKED
        if BUTTON_ID.fullmatch(button_id) is None:
            return CHECKOUT_STALE
        if not db.is_in_transaction():
            raise RuntimeError("Commit the checkout claim with the verified WhatsApp inbox event.")
        status = await self.status_reply(db, shopper_hash, generation)
        if status:
            return status
        # Consume only the matching button, even when a fresh read subsequently finds a changed cart.
        row = await db.fetchrow(
            """
            DELETE FROM shopping_checkout_approval WHERE sender_hash = $1 AND button_digest = $2
                AND expires_at > clock_timestamp()
            RETURNING button_digest, review_digest, encrypted_choice, expires_at
            """,
            shopper_hash, hashlib.sha256(button_id.encode()).digest(),
        )
        if row is None:
            return CHECKOUT_STALE
        try:
            choice_id = self._encryption.decrypt(row["encrypted_choice"]).decode()
            cart, address_line, methods, provider_amount = await self._facts(provider, address_lookup)
            method = next((method for method in methods if method.id == choice_id), None)
            if method is None:
                return CHECKOUT_STALE
            current = _cart_review(cart, address_line, generation, method, methods)
            approval = CheckoutApproval(row["button_digest"], row["review_digest"], row["expires_at"])
            now = datetime.now(UTC)
            if not matches_checkout_tap(
                approval, current, button_id=button_id, shopper_hash=shopper_hash, secret=self._secret, now=now,
            ):
                return CHECKOUT_STALE
            payable = issue_checkout_approval(current, shopper_hash=shopper_hash, secret=self._secret, now=now)
            if provider_amount is not None and _paise(provider_amount) != payable.payable_paise:
                return CHECKOUT_STALE
        except (CheckoutUnavailable, ValidationError, InvalidToken, UnicodeError):
            return CHECKOUT_STALE
        claim = CheckoutClaim(
            uuid4(), shopper_hash, current.address_id, current.upi_app_id, payable.payable_paise,
            len({item.store_id for item in cart.items}), approval.expires_at,
        )
        claimed = await db.fetchval(
            """
            INSERT INTO shopping_checkout_attempt AS a
                (sender_hash, attempt_id, state, generation_digest, cart_digest, next_check_at, expires_at)
            VALUES ($1, $2, 'claimed', $3, $4, clock_timestamp() + $5, clock_timestamp() + interval '24 hours')
            ON CONFLICT (sender_hash) DO UPDATE SET
                attempt_id = EXCLUDED.attempt_id, state = EXCLUDED.state,
                generation_digest = EXCLUDED.generation_digest, cart_digest = EXCLUDED.cart_digest,
                next_check_at = EXCLUDED.next_check_at, expires_at = EXCLUDED.expires_at
            WHERE a.state IN ('confirmed', 'failed')
            RETURNING attempt_id
            """,
            shopper_hash, claim.attempt_id, self._digest(shopper_hash, b"connection", generation),
            self._digest(shopper_hash, b"cart", cart.fingerprint), _RETRY_READ,
        )
        return claim if claimed is not None else CHECKOUT_PENDING

    @staticmethod
    async def _notice_row(db: asyncpg.Connection, attempt_id: UUID) -> asyncpg.Record | None:
        return await db.fetchrow(
            """
            SELECT sender_hash, state,
                CASE WHEN expires_at > clock_timestamp() THEN encrypted_recipient END AS encrypted_recipient
            FROM shopping_checkout_attempt
            WHERE attempt_id = $1 AND (expires_at > clock_timestamp() OR encrypted_recovery_order IS NOT NULL)
            FOR UPDATE
            """,
            attempt_id,
        )

    async def _terminal(
        self, db: asyncpg.Connection, attempt_id: UUID, state: str, order_ids: tuple[str, ...] = (),
        *, text: str = "", address_id: str | None = None, notify: NotifyCheckout | None = None,
    ) -> None:
        async with db.transaction():
            row = await self._notice_row(db, attempt_id)
            if row is None or row["state"] in {"confirmed", "failed"}:
                return
            await db.execute(
                """
                UPDATE shopping_checkout_attempt SET state = $2, encrypted_payment = NULL,
                    cart_digest = NULL, next_check_at = NULL, encrypted_recipient = NULL,
                    encrypted_recovery_order = NULL, confirm_claimed_at = NULL
                WHERE attempt_id = $1
                """,
                attempt_id, state,
            )
            await self._write_receipt(db, attempt_id, order_ids)
            if notify is not None:
                await notify(db, CheckoutNotice(
                    attempt_id, row["sender_hash"], row["encrypted_recipient"], text, address_id, order_ids,
                ))

    async def _write_receipt(
        self, db: asyncpg.Connection, attempt_id: UUID, order_ids: tuple[str, ...],
    ) -> None:
        if order_ids:
            sender = await db.fetchval(
                """
                INSERT INTO shopping_checkout_receipt
                    (attempt_id, sender_hash, generation_digest, encrypted_orders, expires_at)
                SELECT attempt_id, sender_hash, generation_digest, $2, clock_timestamp() + interval '24 hours'
                FROM shopping_checkout_attempt WHERE attempt_id = $1
                ON CONFLICT (attempt_id) DO NOTHING
                RETURNING sender_hash
                """,
                attempt_id, self._encryption.encrypt(_ORDER_IDS.dump_json(order_ids)),
            )
            if sender is not None and self._retain_confirmed is not None:
                await self._retain_confirmed(db, sender, self._encryption, order_ids)

    async def confirmed_order_ids(
        self, db: asyncpg.Connection, shopper_hash: bytes, generation: str, *, attempt_id: UUID | None = None,
    ) -> tuple[str, ...]:
        rows = await db.fetch(
            """
            SELECT generation_digest, encrypted_orders FROM shopping_checkout_receipt
            WHERE sender_hash = $1 AND expires_at > clock_timestamp() AND ($2::uuid IS NULL OR attempt_id = $2)
            """,
            shopper_hash, attempt_id,
        )
        current = self._digest(shopper_hash, b"connection", generation)
        if any(row["generation_digest"] != current for row in rows):
            raise CheckoutUnavailable("A prior checkout receipt belongs to an earlier connection.")
        try:
            return tuple(dict.fromkeys(
                order_id
                for row in rows
                for order_id in _ORDER_IDS.validate_json(self._encryption.decrypt(row["encrypted_orders"]), strict=True)
            ))
        except (InvalidToken, ValidationError) as error:
            raise CheckoutUnavailable("A prior checkout receipt could not be read.") from error

    async def send(
        self, db: asyncpg.Connection, provider: SwiggyCheckout, claim: CheckoutClaim,
        *, notify: NotifyCheckout | None = None,
    ) -> str:
        if not self._execution_enabled:
            return CHECKOUT_LOCKED
        if db.is_in_transaction():
            raise RuntimeError("Commit the checkout claim before sending the provider mutation.")
        sending = await db.fetchval(
            """
            UPDATE shopping_checkout_attempt SET state = 'sending'
            WHERE sender_hash = $1 AND attempt_id = $2 AND state = 'claimed'
            RETURNING attempt_id
            """,
            claim.sender_hash, claim.attempt_id,
        )
        if sending is None:
            return CHECKOUT_PENDING
        if datetime.now(UTC) >= claim.approval_expires_at:
            await self._terminal(db, claim.attempt_id, "failed")
            return CHECKOUT_STALE
        try:
            result = await provider.start(claim.address_id, claim.upi_app_id)
        except httpx.HTTPError as error:
            await self._mark_unknown(db, claim.attempt_id, retry_after=_retry_at(error))
            return CHECKOUT_UNKNOWN
        except ValidationError:
            await self._mark_unknown(db, claim.attempt_id)
            return CHECKOUT_UNKNOWN
        if isinstance(result, SplitCheckout):
            return await self._settle_split(db, claim, result, notify=notify)

        now = datetime.now(UTC)
        if (
            claim.store_count != 1 or result.addressId not in (None, claim.address_id)
            or result.isQrFlow != (claim.upi_app_id is None)
            or (result.cartTotal is not None and Decimal(str(result.cartTotal)) * 100 != claim.payable_paise)
        ):
            await self._mark_unknown(db, claim.attempt_id)
            return CHECKOUT_UNKNOWN
        reference = _PaymentReference(
            order_id=result.orderId, payment_id=result.paasId, address_id=claim.address_id,
            payable_paise=claim.payable_paise,
            window_ends_at=now + timedelta(milliseconds=result.maxTimeToPollForInMs),
            cadence_ms=result.pollingIntervalInMs, payment_link=result.payment_link,
        )
        next_check = now + timedelta(milliseconds=reference.cadence_ms)
        await db.execute(
            """
            UPDATE shopping_checkout_attempt SET state = 'pending', encrypted_payment = $2,
                next_check_at = $3, encrypted_recovery_order = $4
            WHERE attempt_id = $1
            """,
            claim.attempt_id, self._encryption.encrypt(reference.model_dump_json().encode()), next_check,
            self._encryption.encrypt(result.orderId.encode()),
        )
        if reference.payment_link is None:
            await self._mark_unknown(db, claim.attempt_id)
            return CHECKOUT_UNKNOWN
        return self._payment_reply(reference.payment_link)

    async def _settle_split(
        self, db: asyncpg.Connection, claim: CheckoutClaim, result: SplitCheckout,
        *, notify: NotifyCheckout | None = None,
    ) -> str:
        placed = tuple(
            store.orderId for store in result.orders
            if store.orderId and not store.error and normalized(store.status or "") in PLACED
        )
        order_ids = [store.orderId for store in result.orders if store.orderId]
        if (
            claim.store_count > 1 and claim.store_count == result.orderCount == len(result.orders)
            and result.addressId in (None, claim.address_id)
            and (result.cartTotal is None or Decimal(str(result.cartTotal)) * 100 == claim.payable_paise)
            and len(set(order_ids)) == len(order_ids)
            and result.successCount == len(placed)
            and result.failureCount + result.successCount == result.orderCount
            and result.allSucceeded == (result.failureCount == 0)
        ):
            lines = ["Swiggy reported these results for the Instamart checkout:"]
            for index, store in enumerate(result.orders, 1):
                status = "unconfirmed"
                if store.orderId in placed:
                    status = "confirmed"
                elif normalized(store.status or "") in _FAILED_STATUSES:
                    status = "failed"
                lines.append(f"Store result {index} · {status}")
            if result.allSucceeded:
                reply = "\n".join(lines)
                await self._terminal(
                    db, claim.attempt_id, "confirmed", placed, text=reply, address_id=claim.address_id, notify=notify,
                )
                return reply
            reply = "\n".join([*lines, CHECKOUT_UNKNOWN])
            async with db.transaction():
                row = await self._notice_row(db, claim.attempt_id)
                if row is not None:
                    await self._mark_unknown(db, claim.attempt_id)
                    await self._write_receipt(db, claim.attempt_id, placed)
                    if notify is not None and placed:
                        await notify(db, CheckoutNotice(
                            claim.attempt_id, row["sender_hash"], row["encrypted_recipient"],
                            reply, claim.address_id, placed,
                        ))
            return reply
        return CHECKOUT_UNKNOWN

    @staticmethod
    def _payment_reply(link: str) -> str:
        return f"Finish paying with Swiggy UPI: {link}\n{CHECKOUT_PENDING}"

    async def status_reply(self, db: asyncpg.Connection, shopper_hash: bytes, generation: str) -> str | None:
        row = await db.fetchrow(
            """
            SELECT state, encrypted_payment,
                generation_digest = $2 AND expires_at > clock_timestamp() AS current
            FROM shopping_checkout_attempt
            WHERE sender_hash = $1 AND state NOT IN ('confirmed', 'failed')
            """,
            shopper_hash, self._digest(shopper_hash, b"connection", generation),
        )
        if row is None:
            return None
        if row["current"] and row["state"] == "pending" and row["encrypted_payment"]:
            try:
                ref = _PaymentReference.model_validate_json(self._encryption.decrypt(row["encrypted_payment"]))
            except (ValidationError, InvalidToken):
                return CHECKOUT_UNKNOWN
            if ref.payment_link and datetime.now(UTC) < ref.window_ends_at:
                return self._payment_reply(ref.payment_link)
        return CHECKOUT_UNKNOWN

    async def reconcile(
        self, db: asyncpg.Connection, shopper_hash: bytes, generation: str, provider: SwiggyCheckout,
        *, notify: NotifyCheckout | None = None,
    ) -> str | None:
        if not self._execution_enabled:
            return None
        if db.is_in_transaction():
            raise RuntimeError("Checkout reconciliation must commit its provider claims before making calls.")
        # Lease the check even if the provider fails. The caller also uses the shopper lock.
        row = await db.fetchrow(
            """
            UPDATE shopping_checkout_attempt SET next_check_at = clock_timestamp() + $3
            WHERE sender_hash = $1 AND generation_digest = $2
                AND next_check_at <= clock_timestamp()
                AND (expires_at > clock_timestamp() OR encrypted_recovery_order IS NOT NULL)
            RETURNING attempt_id, encrypted_recovery_order, cart_digest, confirm_claimed_at,
                CASE WHEN expires_at > clock_timestamp() THEN encrypted_payment END AS encrypted_payment
            """,
            shopper_hash, self._digest(shopper_hash, b"connection", generation), _RETRY_READ,
        )
        if row is None:
            await db.execute(
                """
                UPDATE shopping_checkout_attempt SET state = 'unknown', next_check_at = NULL,
                    encrypted_payment = NULL, encrypted_recipient = NULL, cart_digest = NULL,
                    encrypted_recovery_order = NULL, confirm_claimed_at = NULL
                WHERE sender_hash = $1 AND generation_digest <> $2 AND next_check_at <= clock_timestamp()
                """,
                shopper_hash, self._digest(shopper_hash, b"connection", generation),
            )
            return None
        attempt_id = row["attempt_id"]
        try:
            if not row["encrypted_payment"]:
                if row["encrypted_recovery_order"]:
                    order_id = self._encryption.decrypt(row["encrypted_recovery_order"]).decode()
                    return await self._reconcile_order(db, attempt_id, provider, order_id, notify=notify)
                # Without an exact reference these reads cannot establish a safe retry.
                await provider.cart.read()
                await provider.history.list_orders(count=20)
                await self._mark_unknown(db, attempt_id, stop=True, notify=notify)
                return CHECKOUT_UNKNOWN
            ref = _PaymentReference.model_validate_json(self._encryption.decrypt(row["encrypted_payment"]))
            if datetime.now(UTC) >= ref.window_ends_at:
                return await self._reconcile_order(
                    db, attempt_id, provider, ref.order_id, address_id=ref.address_id, notify=notify,
                )
            await db.execute(
                """
                UPDATE shopping_checkout_attempt SET next_check_at = clock_timestamp() + $2
                WHERE attempt_id = $1
                """,
                attempt_id, max(_RETRY_READ, timedelta(milliseconds=ref.cadence_ms)),
            )
            status = await provider.status(ref.order_id, ref.payment_id)
            if (
                status.paasId != ref.payment_id or status.orderId not in (None, ref.order_id)
                or status.addressId not in (None, ref.address_id)
                or (status.cartTotal is not None and Decimal(str(status.cartTotal)) * 100 != ref.payable_paise)
            ):
                await self._mark_unknown(db, attempt_id, forget_binding=True, notify=notify)
                return CHECKOUT_UNKNOWN
            if (
                status.isTerminalSuccess and status.isTerminalFailure
                or (not status.terminal and (status.isTerminalSuccess or status.isTerminalFailure or status.confirmed))
                or (status.confirmed and (
                    not status.isTerminalSuccess or (
                        status.orderStatus is not None and normalized(status.orderStatus) not in PLACED
                    )
                ))
            ):
                await self._mark_unknown(db, attempt_id, notify=notify)
                return CHECKOUT_UNKNOWN
            payment_state = normalized(status.status)
            if not status.terminal and payment_state == "pending":
                await db.execute(
                    "UPDATE shopping_checkout_attempt SET next_check_at = clock_timestamp() + $2 WHERE attempt_id = $1",
                    attempt_id, timedelta(milliseconds=ref.cadence_ms),
                )
                return None
            if status.isTerminalSuccess and payment_state in {"success", "paid"}:
                confirmed = status.confirmed is True
                if status.confirmed is False and await self._claim_confirmation(db, attempt_id):
                    confirmation = await provider.confirm(ref.order_id, ref.payment_id)
                    confirmed = (
                        confirmation.orderId == ref.order_id and confirmation.paasId in (None, ref.payment_id)
                        and normalized(confirmation.result) == "success"
                    )
                if not confirmed:
                    history = await provider.history.list_orders(count=20)
                    confirmed = any(
                        order.orderId == ref.order_id and normalized(order.currentStatus or order.status) in PLACED
                        for order in history.orders
                    )
                if confirmed:
                    await self._terminal(
                        db, attempt_id, "confirmed", (ref.order_id,),
                        text=CHECKOUT_CONFIRMED, address_id=ref.address_id, notify=notify,
                    )
                    return CHECKOUT_CONFIRMED
            if status.isTerminalFailure and payment_state == "failed" and row["confirm_claimed_at"] is None:
                history = await provider.history.list_orders(count=20)
                cart = await provider.cart.read()
                order = next((order for order in history.orders if order.orderId == ref.order_id), None)
                if (
                    not history.hasMore and (order is None or (
                        not order.isActive and normalized(order.currentStatus or order.status) in _FAILED_STATUSES
                    ))
                    and cart.safe_to_replace and row["cart_digest"] == self._digest(shopper_hash, b"cart", cart.fingerprint)
                ):
                    await self._terminal(db, attempt_id, "failed", text=CHECKOUT_FAILED, notify=notify)
                    return CHECKOUT_FAILED
            await self._mark_unknown(db, attempt_id, notify=notify)
            return CHECKOUT_UNKNOWN
        except httpx.HTTPError as error:
            await self._mark_unknown(db, attempt_id, retry_after=_retry_at(error), notify=notify)
            return CHECKOUT_UNKNOWN
        except (CheckoutUnavailable, ValidationError, InvalidToken, UnicodeError):
            await self._mark_unknown(db, attempt_id, notify=notify)
            return CHECKOUT_UNKNOWN

    @staticmethod
    async def _claim_confirmation(db: asyncpg.Connection, attempt_id: UUID) -> bool:
        # The first claim commits before calling confirm_order. Only reads may recover it.
        return bool(await db.fetchval(
            """
            UPDATE shopping_checkout_attempt SET confirm_claimed_at = clock_timestamp()
            WHERE attempt_id = $1 AND confirm_claimed_at IS NULL AND encrypted_payment IS NOT NULL
                AND expires_at > clock_timestamp() AND state NOT IN ('confirmed', 'failed')
            RETURNING true
            """,
            attempt_id,
        ))

    async def _reconcile_order(
        self, db: asyncpg.Connection, attempt_id: UUID, provider: SwiggyCheckout, order_id: str,
        *, address_id: str | None = None, notify: NotifyCheckout | None = None,
    ) -> str:
        # Swiggy's payment polling window ended. Only read the exact order after this point.
        retry_at = datetime.now(UTC) + _RETRY_LATE_ORDER
        try:
            details = await provider.order_details(order_id)
        except httpx.HTTPError as error:
            await self._mark_unknown(
                db, attempt_id, retry_after=max(retry_at, _retry_at(error) or retry_at), notify=notify,
            )
            return CHECKOUT_UNKNOWN
        except (CheckoutUnavailable, ValidationError):
            await self._mark_unknown(db, attempt_id, retry_after=retry_at, notify=notify)
            return CHECKOUT_UNKNOWN
        if normalized(details.status) in PLACED:
            await self._terminal(
                db, attempt_id, "confirmed", (order_id,),
                text=CHECKOUT_CONFIRMED, address_id=address_id, notify=notify,
            )
            return CHECKOUT_CONFIRMED
        await self._mark_unknown(db, attempt_id, retry_after=retry_at, notify=notify)
        return CHECKOUT_UNKNOWN

    async def _mark_unknown(
        self, db: asyncpg.Connection, attempt_id: UUID, *, stop: bool = False, retry_after: datetime | None = None,
        forget_binding: bool = False, notify: NotifyCheckout | None = None,
    ) -> None:
        async with db.transaction():
            row = await self._notice_row(db, attempt_id)
            if row is None or row["state"] in {"confirmed", "failed"}:
                return
            await db.execute(
                """
                UPDATE shopping_checkout_attempt SET state = 'unknown',
                    next_check_at = CASE WHEN $2 THEN NULL ELSE GREATEST(next_check_at, $3) END,
                    encrypted_recipient = CASE WHEN $2 THEN NULL ELSE encrypted_recipient END,
                    encrypted_recovery_order = CASE WHEN $4 THEN NULL ELSE encrypted_recovery_order END,
                    encrypted_payment = CASE WHEN $4 THEN NULL ELSE encrypted_payment END
                WHERE attempt_id = $1
                """,
                attempt_id, stop, retry_after, forget_binding,
            )
            if notify is not None and row["state"] != "unknown":
                await notify(db, CheckoutNotice(
                    attempt_id, row["sender_hash"], row["encrypted_recipient"], CHECKOUT_UNKNOWN,
                ))


def _retry_at(error: httpx.HTTPError) -> datetime | None:
    if not isinstance(error, httpx.HTTPStatusError) or error.response.status_code != 429:
        return None
    now = datetime.now(UTC)
    hint = error.response.headers.get("Retry-After", "")
    if hint.isascii() and hint.isdecimal() and len(hint) <= 9:
        return now + timedelta(seconds=int(hint))
    try:
        resume_at = parsedate_to_datetime(hint)
    except (ValueError, OverflowError):
        return now + timedelta(seconds=30)
    return resume_at.astimezone(UTC) if resume_at.tzinfo else resume_at.replace(tzinfo=UTC)
