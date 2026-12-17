"""Prepare, reconcile, and finish exact saved-address write claims."""

import hmac
import json
import re
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

import asyncpg
import httpx
from pydantic import BaseModel, ConfigDict, JsonValue, ValidationError

from grocer_backend.address_management import (
    NewAddress,
    SavedAddress,
    SavedAddressesUnavailable,
    SwiggyAddressManagement,
)
from grocer_backend.private_address import PrivateAddressDraft
from grocer_backend.swiggy_transport import ReconnectRequired, SwiggyTransport
from grocer_backend.whatsapp_delivery import AddressPrompt

ADDRESS_CHECK = "check address change"
ADDRESS_ADD = "add address"
ADDRESS_DELETE = "delete address"
DELETE_NAMED = re.compile(r"(?:please )?delete (?:my )?([a-z ]{1,60}?) address[.!]?")
ADDRESS_DELETE_CHOICE = re.compile(r"delete address ([1-9][0-9]?)")
ADDRESS_WRITE_UNCERTAIN = (
    "I couldn’t confirm the address change. Address edits here are paused. "
    "Check your saved addresses in Swiggy or ask me to check the address change."
)
ADDRESS_WRITE_DENIED = "Swiggy declined the address change. Ask me to check the address change."


def is_address_management_message(body: str) -> bool:
    return (
        body in {ADDRESS_ADD, ADDRESS_CHECK, ADDRESS_DELETE, "cancel address"}
        or DELETE_NAMED.fullmatch(body) is not None or ADDRESS_DELETE_CHOICE.fullmatch(body) is not None
    )


class AddressConfirmation(BaseModel):
    model_config = ConfigDict(strict=True)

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


class AddressWriteState(Protocol):
    draft: PrivateAddressDraft | None
    adding_address: bool
    address_flow_account: str | None
    delete_choices: list[str]
    address_confirmation: AddressConfirmation | None


class AccountGeneration(Protocol):
    def __call__(
        self, db: asyncpg.Connection, sender: bytes, *, initialize: bool = False,
    ) -> Awaitable[str | None]: ...


ListSavedAddresses = Callable[[], Awaitable[list[SavedAddress]]]
PersistAddressState = Callable[[], Awaitable[None]]
RevokeCheckout = Callable[[asyncpg.Connection, bytes], Awaitable[None]]


class AddressWriter:
    def __init__(
        self, key: bytes, transport: httpx.AsyncBaseTransport | None, provider_io: SwiggyTransport,
        *, generation: AccountGeneration, revoke_checkout: RevokeCheckout,
    ) -> None:
        self._key = key
        self._transport = transport
        self._provider_io = provider_io
        self._generation = generation
        self._revoke_checkout = revoke_checkout

    def fingerprint(self, address: SavedAddress) -> str | None:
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
        self, db: asyncpg.Connection, sender: bytes, list_saved: ListSavedAddresses,
        generation: str | None, claim: AddressWriteClaim,
    ) -> str:
        if claim.write_denied:
            await list_saved()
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
            current = await list_saved()
            if any(
                self._address_claim_digest(sender, generation, "delete", address.id) == claim.target_digest
                for address in current
            ):
                return ADDRESS_WRITE_UNCERTAIN
            reply = "Swiggy’s saved address list confirmed the address was deleted."
        elif claim.target_digest is not None and claim.line_digest is not None and claim.prior_matches_digest is not None:
            current = await list_saved()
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

    async def prepare(
        self, db: asyncpg.Connection, sender: bytes, session: AddressWriteState,
        body: str, token: str, button: str | None, *, enabled: bool,
        list_saved: ListSavedAddresses, persist: PersistAddressState,
    ) -> str | AddressPrompt | PreparedAddressEdit:
        """Prepare a claim in the existing inbox transaction without sending a write."""
        if not enabled:
            return (
                "This preview can list and select saved addresses. To replace a saved address, "
                "add the new one in Swiggy, then delete the old one."
            )
        command = body.lower()
        claim = await self._get_address_claim(db, sender)
        if claim is not None:
            if command != ADDRESS_CHECK:
                return ADDRESS_WRITE_DENIED if claim.write_denied else ADDRESS_WRITE_UNCERTAIN
            account = await self._generation(db, sender)
            return await self._recover_address_edit(db, sender, list_saved, account, claim)
        if command == ADDRESS_CHECK:
            return "There is no address change waiting for confirmation from Swiggy."
        account = await self._generation(db, sender, initialize=True)
        if account is None:
            raise ReconnectRequired
        session.draft = None
        if command == "cancel address":
            session.adding_address = False
            session.address_flow_account = None
            session.delete_choices = []
            session.address_confirmation = None
            await persist()
            return "Address change cancelled."
        if command == ADDRESS_ADD:
            session.adding_address = True
            session.address_flow_account = account
            session.delete_choices = []
            session.address_confirmation = None
            await persist()
            return PrivateAddressDraft().question or "What’s the street address?"
        if button:
            pending = session.address_confirmation
            if pending and (pending.account != account or pending.expires_at <= time.time()):
                session.address_confirmation = None
                await persist()
                return "That address confirmation isn’t current. Please start again."
            if (
                pending is None or pending.expires_at <= time.time() or pending.code != button
                or pending.account != account
            ):
                return "That address confirmation isn’t current. Please start again."
            addresses = await list_saved()
            line_digest = prior_digest = None
            if pending.delete_id is not None:
                current = next((item for item in addresses if item.id == pending.delete_id), None)
                if (
                    current is None or pending.delete_fingerprint is None
                    or self.fingerprint(current) != pending.delete_fingerprint
                ):
                    session.address_confirmation = None
                    await persist()
                    return "That saved address changed in Swiggy. Please review it again."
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
                    await persist()
                    return (
                        "Swiggy didn’t provide enough saved address details to check for an existing match. "
                        "Please add this address in Swiggy."
                    )
                prior_digest = self._address_claim_digest(sender, account, "prior matches", prior)
            else:
                return "That address confirmation isn’t current. Please start again."
            if await db.fetchval("SELECT to_regclass('shopping_checkout_approval') IS NOT NULL"):
                await self._revoke_checkout(db, sender)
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
            await persist()
            return PreparedAddressEdit(token, pending)

        current = {item.id: item for item in await list_saved()}
        if command == ADDRESS_DELETE:
            session.adding_address = False
            session.address_confirmation = None
            session.delete_choices = list(current)
            session.address_flow_account = account
            await persist()
            if not current:
                return "You have no saved Swiggy addresses to delete."
            options = "\n".join(f"{i}. {item.label}" for i, item in enumerate(current.values(), start=1))
            return f"Which saved address do you want to delete? You can say ‘Delete my work address’.\n{options}"

        choice = ADDRESS_DELETE_CHOICE.fullmatch(command)
        index = int(choice[1]) - 1 if choice else -1
        chosen = current.get(session.delete_choices[index]) if 0 <= index < len(session.delete_choices) else None
        named_delete = DELETE_NAMED.fullmatch(command)
        if named_delete:
            matches = [item for item in current.values() if item.label.casefold() == named_delete[1]]
            if len(matches) != 1:
                return "Which saved address should I delete? Please use its full saved name."
            chosen = matches[0]
        if chosen is None or (not named_delete and session.address_flow_account != account):
            return "Which saved address do you want to delete?"
        if sum(item.label.casefold() == chosen.label.casefold() for item in current.values()) > 1:
            return "Several saved addresses have this label. Use Swiggy to choose the exact address to delete."
        fingerprint = self.fingerprint(chosen)
        if fingerprint is None:
            return "Swiggy didn’t provide enough details to confirm this address. Delete it in Swiggy instead."
        confirmation = AddressConfirmation(
            code=secrets.token_hex(16), expires_at=int(time.time()) + 600, account=account,
            delete_id=chosen.id, delete_fingerprint=fingerprint,
        )
        session.delete_choices = []
        session.address_flow_account = None
        session.address_confirmation = confirmation
        await persist()
        return AddressPrompt(
            f"Delete {chosen.label} ({chosen.addressLine}) from Swiggy? This can’t be undone.",
            confirmation.code, "Delete address",
        )

    async def send(self, edit: PreparedAddressEdit) -> tuple[str | None, bool]:
        async with httpx.AsyncClient(transport=self._transport, timeout=5, follow_redirects=False) as client:
            async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
                return await self._provider_io.call(client, edit.token, name, arguments)

            addresses = SwiggyAddressManagement(call)
            try:
                if edit.confirmation.new_address is not None:
                    await addresses.create(edit.confirmation.new_address)
                    return "Swiggy saved your address. Which address should I use for shopping?", False
                if edit.confirmation.delete_id is not None:
                    address_id = edit.confirmation.delete_id
                    await addresses.delete(address_id, confirmed_address_id=address_id)
                    return "Swiggy deleted that address. Which address should I use for shopping?", False
            except ReconnectRequired:
                return None, True
            except httpx.HTTPStatusError as error:
                return None, error.response.status_code == 403
            except (httpx.HTTPError, ValidationError, SavedAddressesUnavailable):
                return None, False
        return None, False

    async def complete(
        self, db: asyncpg.Connection, sender: bytes, reply: str | None, denied: bool,
    ) -> str:
        """Finish the claim in the same transaction as the caller's reply."""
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
        return reply or ADDRESS_WRITE_UNCERTAIN
