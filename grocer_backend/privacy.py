"""Local shopper controls for stored data, suggestions, and delivery notifications."""

import hashlib
import hmac
import re
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

import asyncpg
import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from grocer_backend.order_history import (
    Identifier,
    OrderCall,
    OrderDetails,
    OrderHistoryUnavailable,
    SwiggyOrderHistory,
)
from grocer_backend.shopper_language import public_text
from grocer_backend.whatsapp_delivery import AddressPrompt

_Consent = Literal["personalization", "deletion"]
_PREFERENCES = TypeAdapter(list[str])
class _DeletionOrders(BaseModel):
    model_config = ConfigDict(strict=True, hide_input_in_errors=True)
    known: list[Identifier]
    verified: list[Identifier]

_TERMINAL_DELIVERY = frozenset({"delivered", "completed", "cancelled", "canceled", "failed"})


@dataclass(frozen=True, slots=True)
class DeliveryCheck:
    known: tuple[str, ...]
    complete: bool
    verified: tuple[str, ...] = ()

    @property
    def resolved(self) -> bool:
        return self.complete and not self.known


DeliveryProbe = Callable[[tuple[str, ...]], Awaitable[DeliveryCheck]]


async def check_active_deliveries(
    call: OrderCall, known: tuple[str, ...] = (), *, unavailable: tuple[type[Exception], ...] = (),
) -> DeliveryCheck:
    """Only a complete active list and exact terminal details can release known orders."""
    errors = (httpx.HTTPError, ValidationError, OrderHistoryUnavailable, *unavailable)
    try:
        history = await SwiggyOrderHistory(call).list_orders(count=20, active_only=True)
    except errors:
        return DeliveryCheck(known, False)
    if len(history.orders) > 20:
        return DeliveryCheck(known, False)
    active = tuple(order.orderId for order in history.orders)
    if history.hasMore:
        return DeliveryCheck(tuple(dict.fromkeys((*known, *active))), False)
    remaining = dict.fromkeys((*known, *active))
    # Verify at most one disappeared order per scheduled check so a long order
    # list cannot produce a burst of detail requests.
    disappeared = next((order_id for order_id in known if order_id not in active), None)
    if disappeared is not None:
        try:
            detail = OrderDetails.model_validate(await call("get_order_details", {"orderId": disappeared}))
        except errors:
            return DeliveryCheck(tuple(remaining), False)
        status = " ".join(detail.status.casefold().replace("_", " ").split())
        if detail.orderId == disappeared and status in _TERMINAL_DELIVERY:
            del remaining[disappeared]
            return DeliveryCheck(tuple(remaining), True, (disappeared,))
    return DeliveryCheck(tuple(remaining), True)
_PREFIX = r"(?:(?:please|can you|could you|would you|i want you to) )?"
_DELETE = re.compile(
    _PREFIX + r"(?:(?:delete|erase|wipe|remove|clear) "
    r"(?:(?:all |all of )?my (?:grocer )?(?:data|saved data|chat and preferences)|"
    r"what you(?:'ve| have) saved about me)|disconnect (?:my )?swiggy(?: account)?)"
)
_SUGGESTIONS = re.compile(
    _PREFIX + r"(?:(?:suggest|recommend) (?:groceries|products|items|something) "
    r"(?:(?:based on|from|using) (?:my )?(?:past orders|order history))|"
    r"(?:turn on|enable|allow) (?:personalized suggestions|personalized recommendations|personalization))"
)
_DISABLE_SUGGESTIONS = re.compile(
    _PREFIX + r"(?:(?:turn off|disable|stop) "
    r"(?:personalized suggestions|personalized recommendations|personalization)|"
    r"stop using (?:my )?(?:past orders|order history) (?:for suggestions|for recommendations))"
)
_PREFERENCE_LIST = re.compile(
    _PREFIX + r"(?:(?:show|list|see) (?:me )?(?:my |the )?(?:saved |shopping )?preferences|"
    r"what (?:are|preferences have you saved for) my(?: saved| shopping)? preferences|"
    r"what preferences have you saved(?: for me)?|what do you remember about my shopping)"
)
_PREFERENCE_SAVE = re.compile(
    _PREFIX + r"(?:remember (?:that )?i (?:prefer|like)|save (?:a |my )?preference for) (.+)"
)
_PREFERENCE_REMOVE = re.compile(
    _PREFIX + r"(?:forget (?:that )?i (?:prefer|like)|(?:forget|delete|remove) my preference for) (.+)"
)
_PREFERENCE_CHANGE = re.compile(
    _PREFIX + r"(?:change|update|replace) (?:my )?preference (?:for|from) (.+?) (?:to|with) (.+)"
)
_PREFERENCE_CLEAR = re.compile(_PREFIX + r"(?:forget|delete|remove|clear) (?:all )?my (?:saved )?preferences")
_NOTIFICATION_OFF = re.compile(
    _PREFIX + r"(?:(?:stop sending|stop|turn off|disable|pause) "
    r"(?:me )?(?:delivery |order )?(?:notifications|updates)|"
    r"(?:do not|don't) send (?:me )?(?:delivery |order )(?:notifications|updates))"
)
_NOTIFICATION_ON = re.compile(
    _PREFIX + r"(?:start sending|send|turn on|enable|resume) "
    r"(?:me )?(?:delivery |order )?(?:notifications|updates)(?: again)?"
)
_NOTIFICATION_READ = re.compile(
    _PREFIX + r"(?:(?:show|check) (?:my )?(?:delivery |order )?notifications|"
    r"are (?:my )?(?:delivery |order )?notifications (?:enabled|on))"
)
_PRIVACY_INFO = re.compile(
    _PREFIX + r"(?:show (?:me )?(?:your |the )?privacy policy|what data do you (?:store|keep)|"
    r"how long do you (?:keep|store) (?:my )?(?:messages|chats)|how do i delete my data)"
)
_CANCEL_DELETION = frozenset({"no", "cancel", "never mind", "cancel deletion", "keep my data"})
_ACTIVE = (
    "Grocer's saved chat and preferences have been cleared. I’m keeping only what’s needed to "
    "resolve your payment or delivery. I’ll disconnect Swiggy and remove that data when it’s "
    "resolved. Records held by Swiggy are separate."
)
_DELETED = "I deleted your saved data from Grocer and disconnected Swiggy. Records held by Swiggy are separate."


async def _installed(db: asyncpg.Connection) -> bool:
    return bool(await db.fetchval("SELECT to_regclass('shopper_preferences') IS NOT NULL"))


async def deletion_pending(db: asyncpg.Connection, sender_hash: bytes) -> bool:
    if not await _installed(db):
        return False
    return bool(await db.fetchval(
        "SELECT true FROM shopper_deletion_pending WHERE sender_hash = $1", sender_hash,
    ))


async def expire_privacy_consents(db: asyncpg.Connection) -> None:
    if await _installed(db):
        await db.execute("DELETE FROM shopper_consent WHERE expires_at <= clock_timestamp()")


async def personalization_allowed(db: asyncpg.Connection, sender_hash: bytes) -> bool:
    if not await _installed(db):
        return False
    return bool(await db.fetchval(
        "SELECT personalized_suggestions FROM shopper_preferences WHERE sender_hash = $1", sender_hash,
    ))


async def notifications_enabled(db: asyncpg.Connection, sender_hash: bytes) -> bool:
    if not await _installed(db):
        return False
    return bool(await db.fetchval(
        """
        SELECT EXISTS (SELECT 1 FROM swiggy_connections WHERE sender_hash = $1)
            AND NOT EXISTS (SELECT 1 FROM shopper_deletion_pending WHERE sender_hash = $1)
            AND COALESCE((SELECT delivery_notifications FROM shopper_preferences WHERE sender_hash = $1), true)
        """, sender_hash,
    ))


def _digest(value: bytes) -> bytes:
    return hashlib.sha256(value).digest()


async def _account(db: asyncpg.Connection, sender_hash: bytes) -> bytes | None:
    tokens = await db.fetchval("SELECT encrypted_tokens FROM swiggy_connections WHERE sender_hash = $1", sender_hash)
    # A new sign-in or a token refresh invalidates previously issued controls.
    return _digest(tokens) if tokens is not None else None


async def _confirm(
    db: asyncpg.Connection, sender_hash: bytes, purpose: _Consent, text: str, title: str,
) -> AddressPrompt | str:
    account = await _account(db, sender_hash)
    if account is None:
        return "Please reconnect Swiggy before changing this setting."
    code = secrets.token_hex(16)
    await db.execute(
        """
        INSERT INTO shopper_consent (sender_hash, purpose, code_digest, account_digest, expires_at)
        VALUES ($1, $2, $3, $4, clock_timestamp() + interval '10 minutes')
        ON CONFLICT (sender_hash, purpose) DO UPDATE SET code_digest = EXCLUDED.code_digest,
            account_digest = EXCLUDED.account_digest, expires_at = EXCLUDED.expires_at
        """, sender_hash, purpose, _digest(code.encode()), account,
    )
    return AddressPrompt(text, code, title)


async def _consume(
    db: asyncpg.Connection, sender_hash: bytes, button: str,
) -> _Consent | None:
    account = await _account(db, sender_hash)
    row = await db.fetchrow(
        """
        DELETE FROM shopper_consent WHERE sender_hash = $1 AND code_digest = $2
        RETURNING purpose, account_digest, expires_at > clock_timestamp() AS fresh
        """, sender_hash, _digest(button.encode()),
    )
    if row is None:
        return None
    if row["fresh"] and account is not None and hmac.compare_digest(row["account_digest"], account):
        return row["purpose"]
    return None


async def _remove_outbound(db: asyncpg.Connection, recipient: bytes, encryption: Fernet) -> None:
    sender = encryption.decrypt(recipient)
    # Existing replies are encrypted with a randomized ciphertext, so match the
    # decrypted recipient within the short-lived outbox.
    rows = await db.fetch("SELECT id, encrypted_recipient FROM connect_outbound ORDER BY id")
    matches = []
    for row in rows:
        try:
            if hmac.compare_digest(encryption.decrypt(row["encrypted_recipient"]), sender):
                matches.append(row["id"])
        except InvalidToken:
            # An unreadable row cannot identify any recipient and expires on schedule.
            continue
    await db.execute("DELETE FROM connect_outbound WHERE id = ANY($1::bigint[])", matches)


async def _checkout_resolved(db: asyncpg.Connection, sender_hash: bytes) -> bool:
    if not await db.fetchval("SELECT to_regclass('shopping_checkout_attempt') IS NOT NULL"):
        return True
    return not await db.fetchval(
        "SELECT true FROM shopping_checkout_attempt WHERE sender_hash = $1 AND state NOT IN ('confirmed', 'failed')",
        sender_hash,
    )


async def _clear_connect_history(db: asyncpg.Connection, sender_hash: bytes) -> None:
    await db.execute("DELETE FROM connect_inbox WHERE sender_hash = $1", sender_hash)
    await db.execute("DELETE FROM connect_challenges WHERE sender_hash = $1", sender_hash)
    await db.execute("DELETE FROM swiggy_oauth_requests WHERE sender_hash = $1", sender_hash)


async def _clear_connection(db: asyncpg.Connection, sender_hash: bytes) -> None:
    if await db.fetchval("SELECT to_regclass('shopping_checkout_attempt') IS NOT NULL"):
        await db.execute(
            "DELETE FROM shopping_checkout_attempt WHERE sender_hash = $1 AND state IN ('confirmed', 'failed')",
            sender_hash,
        )
    await db.execute("DELETE FROM swiggy_connections WHERE sender_hash = $1", sender_hash)


def _encrypt_orders(
    deliveries: DeliveryCheck, encryption: Fernet, verified: tuple[str, ...] = (),
) -> bytes | None:
    done = [order_id for order_id in dict.fromkeys((*verified, *deliveries.verified))
            if order_id not in deliveries.known]
    if not deliveries.known and not done:
        return None
    state = _DeletionOrders(known=list(deliveries.known), verified=done)
    return encryption.encrypt(state.model_dump_json().encode())


def _read_orders(encrypted: bytes | None, encryption: Fernet) -> _DeletionOrders:
    if encrypted is None:
        return _DeletionOrders(known=[], verified=[])
    return _DeletionOrders.model_validate_json(encryption.decrypt(encrypted))


async def retain_confirmed_delivery_ids(
    db: asyncpg.Connection, sender_hash: bytes, encryption: Fernet, order_ids: tuple[str, ...],
) -> None:
    """Copy exact checkout IDs in the outcome transaction while deletion is pending."""
    if not order_ids or not await _installed(db):
        return
    if not db.is_in_transaction():
        raise RuntimeError("Attach confirmed orders inside the checkout outcome transaction.")
    row = await db.fetchrow(
        "SELECT encrypted_order_ids FROM shopper_deletion_pending WHERE sender_hash = $1 FOR UPDATE",
        sender_hash,
    )
    if row is None:
        return
    state = _read_orders(row["encrypted_order_ids"], encryption)
    known = tuple(order_id for order_id in dict.fromkeys((*state.known, *order_ids))
                  if order_id not in state.verified)
    await db.execute(
        "UPDATE shopper_deletion_pending SET encrypted_order_ids = $2 WHERE sender_hash = $1",
        sender_hash, _encrypt_orders(DeliveryCheck(known, False), encryption, tuple(state.verified)),
    )


async def _delete(
    db: asyncpg.Connection,
    sender_hash: bytes,
    recipient: bytes,
    encryption: Fernet,
    deliveries: DeliveryCheck,
) -> str:
    await _remove_outbound(db, recipient, encryption)
    await _clear_connect_history(db, sender_hash)
    if deliveries.resolved and await _checkout_resolved(db, sender_hash):
        await _clear_connection(db, sender_hash)
        return _DELETED
    await db.execute("DELETE FROM shopping_inbox WHERE sender_hash = $1", sender_hash)
    await db.execute("DELETE FROM shopping_state WHERE sender_hash = $1", sender_hash)
    await db.execute("DELETE FROM shopper_preferences WHERE sender_hash = $1", sender_hash)
    await db.execute("DELETE FROM shopper_consent WHERE sender_hash = $1", sender_hash)
    if await db.fetchval("SELECT to_regclass('shopping_address_claim') IS NOT NULL"):
        await db.execute("DELETE FROM shopping_address_claim WHERE sender_hash = $1", sender_hash)
    if await db.fetchval("SELECT to_regclass('shopping_cart_claim') IS NOT NULL"):
        await db.execute("DELETE FROM shopping_cart_claim WHERE sender_hash = $1", sender_hash)
    if await db.fetchval("SELECT to_regclass('shopping_checkout_approval') IS NOT NULL"):
        await db.execute("DELETE FROM shopping_checkout_approval WHERE sender_hash = $1", sender_hash)
    if await db.fetchval("SELECT to_regclass('shopping_checkout_attempt') IS NOT NULL"):
        await db.execute(
            "UPDATE shopping_checkout_attempt SET encrypted_recipient = NULL WHERE sender_hash = $1",
            sender_hash,
        )
    if await db.fetchval("SELECT to_regclass('delivery_tracking') IS NOT NULL"):
        await db.execute("DELETE FROM delivery_tracking WHERE sender_hash = $1", sender_hash)
    await db.execute(
        """
        INSERT INTO shopper_deletion_pending (sender_hash, encrypted_order_ids)
        VALUES ($1, $2) ON CONFLICT DO NOTHING
        """, sender_hash, _encrypt_orders(deliveries, encryption),
    )
    return _ACTIVE


async def purge_resolved_deletion(db: asyncpg.Connection, sender_hash: bytes) -> bool:
    """Called under the shopper lock after positive resolution of every retained order."""
    if not await deletion_pending(db, sender_hash) or not await _checkout_resolved(db, sender_hash):
        return False
    await _clear_connect_history(db, sender_hash)
    await _clear_connection(db, sender_hash)
    return True


async def due_deletions(db: asyncpg.Connection, *, shopper: bytes | None = None) -> list[bytes]:
    if not await _installed(db):
        return []
    rows = await db.fetch(
        """
        SELECT sender_hash FROM shopper_deletion_pending WHERE next_check_at <= clock_timestamp()
            AND ($1::bytea IS NULL OR sender_hash = $1)
        ORDER BY next_check_at, sender_hash LIMIT 5
        """, shopper,
    )
    return [row["sender_hash"] for row in rows]


async def reconcile_pending_deletion(
    db: asyncpg.Connection,
    sender_hash: bytes,
    encryption: Fernet,
    check_delivery: DeliveryProbe,
    *,
    confirmed_order_ids: tuple[str, ...] = (),
) -> bool:
    """Check under the same shopper lock as checkout and OAuth finalization."""
    if not await _installed(db):
        return False
    row = await db.fetchrow(
        """
        UPDATE shopper_deletion_pending SET next_check_at = clock_timestamp() + interval '1 minute'
        WHERE sender_hash = $1 AND next_check_at <= clock_timestamp()
        RETURNING encrypted_order_ids
        """, sender_hash,
    )
    if row is None:
        return False
    try:
        state = _read_orders(row["encrypted_order_ids"], encryption)
    except (InvalidToken, ValidationError):
        return False
    known = tuple(order_id for order_id in dict.fromkeys((*state.known, *confirmed_order_ids))
                  if order_id not in state.verified)
    deliveries = await check_delivery(known)
    async with db.transaction():
        await db.execute(
            "UPDATE shopper_deletion_pending SET encrypted_order_ids = $2 WHERE sender_hash = $1",
            sender_hash, _encrypt_orders(deliveries, encryption, tuple(state.verified)),
        )
        if not deliveries.resolved:
            return False
        # Exclude admission until we either commit the disconnect or leave the
        # existing connection for unresolved payment recovery.
        await db.fetchval("SELECT true FROM swiggy_connections WHERE sender_hash = $1 FOR UPDATE", sender_hash)
        return await purge_resolved_deletion(db, sender_hash)


async def _upsert_policy(
    db: asyncpg.Connection, sender_hash: bytes, *, personalization: bool | None = None, delivery: bool | None = None,
) -> None:
    await db.execute(
        """
        INSERT INTO shopper_preferences (sender_hash, personalization_asked, personalized_suggestions,
                                         delivery_notifications)
        VALUES ($1, $2::boolean IS NOT NULL, COALESCE($2, false), COALESCE($3, true))
        ON CONFLICT (sender_hash) DO UPDATE SET
            personalization_asked = shopper_preferences.personalization_asked OR EXCLUDED.personalization_asked,
            personalized_suggestions = COALESCE($2, shopper_preferences.personalized_suggestions),
            delivery_notifications = COALESCE($3, shopper_preferences.delivery_notifications)
        """, sender_hash, personalization, delivery,
    )


def _grocery_preference(value: str) -> bool:
    return len(value) <= 80 and (public_text(value) or value in {
        "vegetarian", "vegan", "gluten free", "dairy free", "lactose free", "low sugar", "no added sugar",
    }) and not re.search(r"\b(and|or|when|only|if|unless|except)\b", value)


async def _preferences(db: asyncpg.Connection, sender_hash: bytes, encryption: Fernet) -> list[str]:
    value = await db.fetchval(
        "SELECT encrypted_preferences FROM shopper_preferences WHERE sender_hash = $1", sender_hash,
    )
    return _PREFERENCES.validate_json(encryption.decrypt(value), strict=True) if value else []


async def _save_preferences(
    db: asyncpg.Connection, sender_hash: bytes, encryption: Fernet, preferences: list[str],
) -> None:
    encrypted = encryption.encrypt(_PREFERENCES.dump_json(preferences)) if preferences else None
    await db.execute(
        """
        INSERT INTO shopper_preferences (sender_hash, encrypted_preferences) VALUES ($1, $2)
        ON CONFLICT (sender_hash) DO UPDATE SET encrypted_preferences = EXCLUDED.encrypted_preferences
        """, sender_hash, encrypted,
    )


async def _preference_reply(
    db: asyncpg.Connection, sender_hash: bytes, text: str, encryption: Fernet,
) -> str | None:
    if _PREFERENCE_LIST.fullmatch(text):
        preferences = await _preferences(db, sender_hash, encryption)
        return "Your saved shopping preferences: " + ", ".join(preferences) if preferences else (
            "You don’t have any saved shopping preferences."
        )
    if _PREFERENCE_CLEAR.fullmatch(text):
        await _save_preferences(db, sender_hash, encryption, [])
        return "I cleared your saved shopping preferences."
    save = _PREFERENCE_SAVE.fullmatch(text)
    remove = _PREFERENCE_REMOVE.fullmatch(text)
    change = _PREFERENCE_CHANGE.fullmatch(text)
    if not (save or remove or change):
        return None
    values = (save or remove or change).groups()
    if not all(_grocery_preference(value) for value in values):
        return "Which grocery or dietary preference should I save or change? Please leave out personal details."
    preferences = await _preferences(db, sender_hash, encryption)
    if save:
        value = values[0]
        if value in preferences:
            return f"I already remember that you prefer {value}."
        if len(preferences) >= 12:
            return "You’ve saved 12 preferences. Which one should I remove first?"
        preferences.append(value)
        reply = f"I’ll remember that you prefer {value}."
    else:
        previous = values[0]
        if previous not in preferences:
            return f"I couldn’t find a saved preference for {previous}."
        index = preferences.index(previous)
        preferences.remove(previous)
        if change:
            updated = values[1]
            if updated not in preferences:
                preferences.insert(index, updated)
            reply = f"I changed your preference from {previous} to {updated}."
        else:
            reply = f"I removed your preference for {previous}."
    await _save_preferences(db, sender_hash, encryption, preferences)
    return reply


async def privacy_reply(
    db: asyncpg.Connection,
    sender_hash: bytes,
    body: str,
    button: str | None,
    encryption: Fernet,
    *,
    recipient: bytes | None = None,
    active_order: bool | None = None,
    check_delivery: DeliveryProbe | None = None,
    confirmed_order_ids: tuple[str, ...] = (),
) -> str | AddressPrompt | None:
    """Handle an explicit request inside the worker's serialized shopper transaction."""
    if not await _installed(db):
        return None
    if await deletion_pending(db, sender_hash):
        return _ACTIVE
    if button:
        consent = await _consume(db, sender_hash, button)
        if consent == "deletion":
            if recipient is None:
                raise ValueError("Data deletion requires the verified encrypted recipient.")
            deliveries = await check_delivery(confirmed_order_ids) if check_delivery else DeliveryCheck((), active_order is False)
            return await _delete(db, sender_hash, recipient, encryption, deliveries)
        if consent == "personalization":
            await _upsert_policy(db, sender_hash, personalization=True)
            return "Personalized suggestions are on. I’ll use your past orders when you ask for suggestions."
        return None
    text = " ".join(body.casefold().replace("’", "'").split()).rstrip("?.!")
    if text in _CANCEL_DELETION and await db.fetchval(
        """
        DELETE FROM shopper_consent WHERE sender_hash = $1 AND purpose = 'deletion'
        RETURNING expires_at > clock_timestamp()
        """, sender_hash,
    ):
        return "Data deletion cancelled."
    if _DELETE.fullmatch(text):
        return await _confirm(
            db, sender_hash, "deletion",
            "Delete your Grocer data and disconnect Swiggy? If a payment or delivery is unresolved, "
            "Grocer will keep only what’s needed until it’s resolved. Records held by Swiggy are separate.",
            "Delete my data",
        )
    if _DISABLE_SUGGESTIONS.fullmatch(text) or text in {"skip personalization", "skip personalized suggestions"}:
        await db.execute(
            "DELETE FROM shopper_consent WHERE sender_hash = $1 AND purpose = 'personalization'", sender_hash,
        )
        await _upsert_policy(db, sender_hash, personalization=False)
        return "Personalized suggestions are off. You can still ask for your order history or a reorder."
    if _SUGGESTIONS.fullmatch(text):
        if await personalization_allowed(db, sender_hash):
            return None
        asked = await db.fetchval(
            "SELECT personalization_asked FROM shopper_preferences WHERE sender_hash = $1", sender_hash,
        )
        if asked and not text.endswith(
            ("personalized suggestions", "personalized recommendations", "personalization"),
        ):
            return "Personalized suggestions are off. You can ask me to turn them on."
        await _upsert_policy(db, sender_hash, personalization=False)
        return await _confirm(
            db, sender_hash, "personalization",
            "May I use your past orders for personalized suggestions? You can skip this or turn it off later.",
            "Use my past orders",
        )
    if _NOTIFICATION_OFF.fullmatch(text):
        await _upsert_policy(db, sender_hash, delivery=False)
        return "Delivery updates are off. You can still ask me to check your order."
    if _NOTIFICATION_ON.fullmatch(text):
        await _upsert_policy(db, sender_hash, delivery=True)
        return "Delivery updates are on."
    if _NOTIFICATION_READ.fullmatch(text):
        return "Delivery updates are on." if await notifications_enabled(db, sender_hash) else "Delivery updates are off."
    if _PRIVACY_INFO.fullmatch(text):
        return (
            "Grocer clears stored chats after 24 hours and keeps the shopping preferences you ask to save. "
            "You can ask to delete your Grocer data and disconnect Swiggy. Records held by Swiggy are separate."
        )
    return await _preference_reply(db, sender_hash, text, encryption)
