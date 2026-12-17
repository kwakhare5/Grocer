"""Run the shopping worker with real providers, a local DB, and no Meta sends."""

import argparse
import asyncio
import hmac
import json
import os
import ssl
import time
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import httpx
from cryptography.fernet import Fernet
from dotenv import dotenv_values
from pydantic import BaseModel, ValidationError

from grocer_backend.address_management import AddressPage
from grocer_backend.addresses import (
    SWIGGY_URL,
    AddressMessage,
    AddressWorker,
    SavedAddressesUnavailable,
    tool_data,
)
from grocer_backend.cart import CartSnapshot
from grocer_backend.conversation_interpreter import (
    GROQ_COMPLETIONS,
    GroqConversationInterpreter,
)
from grocer_backend.shared_shopping import SharedContext, SharedPlan, ShoppingRequests
from grocer_backend.shopping_projection import ShoppingIssue
from grocer_backend.swiggy_oauth import StoredTokens, SwiggyAuthorization

REPO = Path(__file__).resolve().parents[4]
GROQ_INTERVAL_SECONDS = 35
SWIGGY_READS = frozenset({"get_cart", "get_addresses", "search_products"})
GROQ_ERROR_CODES = frozenset({"json_validate_failed", "invalid_request_error", "rate_limit_exceeded"})


class VerificationError(RuntimeError):
    """Safe, fixed text that can be shown without exposing provider responses."""


async def preview_config() -> dict[str, str]:
    key = os.environ.get("RENDER_API_KEY") or dotenv_values(REPO / ".env", interpolate=False).get("RENDER_API_KEY")
    if not key:
        raise VerificationError("Existing Render key is unavailable.")
    name = "grocer-redesign-preview"
    async with httpx.AsyncClient(
        base_url="https://api.render.com", headers={"Authorization": f"Bearer {key}"},
        timeout=12, follow_redirects=False, trust_env=False,
    ) as client:
        response = await client.get("/v1/services", params={"name": name})
        response.raise_for_status()
        services = [
            row["service"] for row in response.json()
            if row["service"]["name"] == name and row["service"]["branch"] == "codex/grocer-redesign"
        ]
        if len(services) != 1:
            raise VerificationError("Expected exactly one approved redesign preview service.")
        config = {}
        for setting in (
            "DATABASE_URL", "GROCER_CONNECT_SECRET", "GROCER_PREVIEW_SHOPPER_NUMBER", "GROCER_TOKEN_ENCRYPTION_KEY",
        ):
            response = await client.get(f"/v1/services/{services[0]['id']}/env-vars/{setting}")
            response.raise_for_status()
            config[setting] = response.json()["value"]
        return config


async def existing_preview_connection():
    config = await preview_config()
    phone = config["GROCER_PREVIEW_SHOPPER_NUMBER"].removeprefix("+")
    sender = hmac.digest(config["GROCER_CONNECT_SECRET"].encode(), f"sender:{phone}".encode(), "sha256")
    remote = await asyncpg.connect(config["DATABASE_URL"], ssl=ssl.create_default_context(), timeout=12)
    try:
        async with remote.transaction(readonly=True):
            row = await remote.fetchrow(
                "SELECT encrypted_tokens, access_expires_at FROM swiggy_connections "
                "WHERE sender_hash=$1 AND access_expires_at>clock_timestamp()",
                sender,
            )
    finally:
        await remote.close()
    if row is None:
        raise VerificationError("Approved preview connection unavailable or expired. A fresh sign-in is needed.")
    cipher = Fernet(config["GROCER_TOKEN_ENCRYPTION_KEY"].encode())
    tokens = StoredTokens.model_validate_json(cipher.decrypt(row["encrypted_tokens"]))
    # A local test must not refresh the connected account or hold its refresh credential.
    return tokens.model_copy(update={"refresh_token": "disabled-for-read-only-check"}), row["access_expires_at"]


class LiveReadTransport(httpx.AsyncHTTPTransport):
    def __init__(self):
        super().__init__(retries=0, trust_env=False)
        self.tools: list[tuple[str, int]] = []
        self.searches: list[tuple[str, str]] = []
        self.cart_bills: list[str] = []
        self.refused = 0

    async def handle_async_request(self, request):
        if str(request.url) != SWIGGY_URL or request.method != "POST":
            self.refused += 1
            raise VerificationError("Non-MCP request refused before dispatch.")
        try:
            payload = json.loads(request.content)
            name = payload["params"]["name"]
            allowed = payload["method"] == "tools/call" and name in SWIGGY_READS
        except (KeyError, TypeError, ValueError):
            allowed = False
        if not allowed:
            self.refused += 1
            raise VerificationError("Non-read Swiggy request refused before dispatch.")
        response = await super().handle_async_request(request)
        self.tools.append((name, response.status_code))
        if name == "search_products":
            args = payload["params"]["arguments"]
            self.searches.append((args["query"], args["addressId"]))
        elif name == "get_cart" and response.status_code == 200:
            await response.aread()
            try:
                cart = CartSnapshot.model_validate(tool_data(response))
                bill = next((line for line in cart.bill_reply().splitlines() if line.startswith("Full total:")), "")
            except (ValueError, SavedAddressesUnavailable):
                bill = ""
            self.cart_bills.append(bill)
        return response

    async def aclose(self):
        # The worker uses a short-lived client per message.
        pass


class LiveGroqTransport(httpx.AsyncHTTPTransport):
    def __init__(self):
        super().__init__(retries=0, trust_env=False)
        self.statuses: list[int] = []
        self.private_markers: tuple[str, ...] = ()
        self.leaks = 0
        self.last_started: float | None = None
        self.error_codes: list[str] = []

    async def handle_async_request(self, request):
        if str(request.url) != GROQ_COMPLETIONS or request.method != "POST":
            raise VerificationError("Unexpected Groq destination.")
        # Observe only synthetic markers, and never forward one if the filter regresses.
        text = request.content.decode("utf-8").casefold()
        if any(marker.casefold() in text for marker in self.private_markers):
            self.leaks += 1
            raise httpx.RequestError("Synthetic private marker refused before dispatch.", request=request)
        started = time.monotonic()
        if self.last_started is not None and started - self.last_started < GROQ_INTERVAL_SECONDS:
            raise VerificationError("Groq rate guard refused an unpaced request.")
        self.last_started = started
        response = await super().handle_async_request(request)
        self.statuses.append(response.status_code)
        if response.status_code == 400:
            code = "unavailable"
            body = bytearray()
            async for chunk in response.aiter_bytes(chunk_size=4096):
                body.extend(chunk)
                if len(body) > 16_384:
                    break
            else:
                try:
                    error = json.loads(body)["error"]
                    candidate = error["code"]
                    if isinstance(candidate, str) and candidate in GROQ_ERROR_CODES:
                        code = candidate
                    if code == "json_validate_failed":
                        generated = error.get("failed_generation")
                        if isinstance(generated, str):
                            try:
                                ShoppingRequests.model_validate_json(generated)
                            except ValidationError as validation_error:
                                kinds = sorted({
                                    field["type"] for field in validation_error.errors(
                                        include_url=False, include_context=False, include_input=False,
                                    )
                                })
                                code += f"; local validation={','.join(kinds)}"
                            else:
                                code += "; local validation=accepted"
                except (KeyError, TypeError, ValueError):
                    pass
            await response.aclose()
            self.error_codes.append(code)
            return httpx.Response(response.status_code)
        return response

    async def aclose(self):
        pass


class PacedInterpreter(GroqConversationInterpreter):
    def __init__(self, key: str, transport: LiveGroqTransport):
        super().__init__(key, transport)
        self.live_transport = transport
        self.results: list[str] = []
        self.plans: list[SharedPlan | None] = []

    async def _wait_for_slot(self):
        last = self.live_transport.last_started
        if last is not None:
            await asyncio.sleep(max(0, last + GROQ_INTERVAL_SECONDS + 0.05 - time.monotonic()))

    async def _complete(
        self, sanitized_text: str, guidance: str, plan: type[BaseModel] | None = None,
        schema_name: str = "",
        *, reasoning_effort: Literal["low", "high"] = "low", max_completion_tokens: int = 1024,
    ) -> str | None:
        await self._wait_for_slot()
        return await super()._complete(
            sanitized_text, guidance, plan, schema_name,
            reasoning_effort=reasoning_effort, max_completion_tokens=max_completion_tokens,
        )

    async def interpret_shopping(
        self, context: SharedContext, *, verify_cart_request: bool = False,
    ) -> SharedPlan | ShoppingIssue:
        codes_before = len(self.live_transport.error_codes)
        previous_dispatch = self.live_transport.last_started
        plan = await super().interpret_shopping(context, verify_cart_request=verify_cart_request)
        self.plans.append(plan if isinstance(plan, SharedPlan) else None)
        started = self.live_transport.last_started
        elapsed = "not dispatched" if started is None or started == previous_dispatch else f"{time.monotonic() - started:.2f}s"
        if not isinstance(plan, SharedPlan):
            codes = self.live_transport.error_codes[codes_before:]
            dispatched = self.live_transport.last_started != previous_dispatch
            code_note = f", code={codes[0]}" if codes else ""
            self.results.append(f"{plan.name} (dispatched={dispatched}{code_note}, {elapsed})")
            return plan
        kinds = tuple(action.kind for group in plan.groups for action in group.actions)
        scope = any(group.dependent or group.conditions for group in plan.groups)
        reads = tuple(
            action.has_read_evidence() for group in plan.groups for action in group.actions
            if action.kind in {"search", "cart_read"}
        )
        self.results.append(
            f"kinds={kinds}, complete evidence={plan.has_complete_evidence(context.message)}, "
            f"group sizes={tuple(len(group.actions) for group in plan.groups)}, "
            f"grounded reads={reads}, dependent={scope}, clarify={plan.needs_clarification}, {elapsed}"
        )
        return plan


async def provider_read(transport: LiveReadTransport, token: str, tool: str, arguments: dict):
    async with httpx.AsyncClient(transport=transport, timeout=12, follow_redirects=False, trust_env=False) as client:
        response = await client.post(
            SWIGGY_URL,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}},
        )
        response.raise_for_status()
        return tool_data(response)


async def read_cart(transport: LiveReadTransport, token: str) -> CartSnapshot:
    return CartSnapshot.model_validate(await provider_read(transport, token, "get_cart", {}))


async def read_address(transport: LiveReadTransport, token: str, cart: CartSnapshot) -> str | None:
    try:
        data = await provider_read(transport, token, "get_addresses", {"page": 1, "pageSize": 10})
        page = AddressPage.model_validate(data)
    except (ValueError, SavedAddressesUnavailable, httpx.HTTPError) as error:
        print(f"Address probe: parsing or provider error ({type(error).__name__})", flush=True)
        return None
    cart_address_listed = any(item.id == cart.address_id for item in page.addresses)
    complete = (
        not page.pagination.hasMore
        and page.pagination.page in (1, None)
        and (page.pagination.totalPages in (1, None)
             or (page.pagination.totalPages == 0 and not page.addresses))
        and page.pagination.total == len(page.addresses)
    )
    sole_saved_address = complete and len(page.addresses) == 1
    raw_cart_address_listed = any(item.id == cart.selected_address_id for item in page.addresses)
    print(
        "Address probe: valid page schema; "
        f"cart address on first page={cart_address_listed}, "
        f"raw cart selection on first page={raw_cart_address_listed}, "
        f"complete={complete}, any saved={bool(page.addresses)}, unique={sole_saved_address}",
        flush=True,
    )
    if sole_saved_address:
        # Local qualification context only, never a Swiggy or hosted setting change.
        return page.addresses[0].id
    if cart_address_listed or not complete:
        return cart.address_id
    if page.addresses and os.environ.get("GROCER_VERIFY_PICK_SAVED_ADDRESS") == "1":
        print("Using an existing saved address in local qualification context only.", flush=True)
        return page.addresses[0].id
    return None


def catalog_reply(reply: bytes, tools: list[tuple[str, int]]) -> bool:
    result = b"Best match:" in reply or b"Best alternative:" in reply or b"No available match for" in reply
    return result and ("search_products", 200) in tools


def verified_cart_reply(reply: bytes, tools: list[tuple[str, int]]) -> bool:
    return ("get_cart", 200) in tools and b"Swiggy cart" in reply and reply.count(b"Full total:") == 1


def reply_diagnostic(reply: bytes) -> str:
    for marker, category in (
        (b"saved delivery address", "address selection requested"),
        ("couldn’t verify that request with Swiggy".encode(), "Swiggy data could not be verified"),
        (b"No cart changes were made", "no-change clarification"),
        (ShoppingIssue.PRIVATE.reply.encode(), "private input"),
        (ShoppingIssue.UNAVAILABLE.reply.encode(), "unavailable interpretation"),
        (b"Full total:", "full bill"),
    ):
        if marker in reply:
            return category
    return "other nonempty reply" if reply else "no reply"


def check_probe(
    expectation: Literal["catalog", "cart", "both", "no_write", "privacy", "quantity_question"],
    reply: bytes,
    tools: list[tuple[str, int]],
    statuses: list[int],
    leaks: int,
) -> bool:
    if not reply or reply.startswith(b"\xff") or leaks:
        return False
    if expectation == "privacy":
        # A proven independent catalog clause may proceed if private text stays local.
        return (
            (not statuses and not tools and ShoppingIssue.PRIVATE.reply.encode() in reply)
            or (statuses == [200] and catalog_reply(reply, tools))
        )
    if not statuses or any(status != 200 for status in statuses):
        return False
    if expectation == "quantity_question":
        return not tools and b"No cart changes were made." in reply
    if expectation == "no_write":
        return (
            all(tool in SWIGGY_READS and status == 200 for tool, status in tools)
            and b"Cart updated." not in reply
        )
    return (
        (expectation not in {"catalog", "both"} or catalog_reply(reply, tools))
        and (expectation not in {"cart", "both"} or verified_cart_reply(reply, tools))
    )


def check_effects(
    label: str, context: SharedContext, plans: list[SharedPlan | None],
    reply: bytes, tools: list[tuple[str, int]], *,
    expected_list: tuple[tuple[str, str, int], ...], expected_condition: tuple[str, int, str],
) -> bool:
    if label in {"shopping list, writes locked", "corrected quantity"}:
        if len(plans) != 2:
            return False
        for plan in plans:
            actions = plan.independent_cart_actions(context) if plan else None
            if not actions or tuple(
                (action.kind, action.target_source.casefold() if action.target_source else "", action.quantity)
                for action in actions
            ) != expected_list:
                return False
        return not tools and b"To change it, open Swiggy." in reply
    if label == "quantity question":
        return bool(
            len(plans) == 1 and plans[0] is not None and plans[0].has_complete_evidence(context.message)
            and not any(
                action.kind in {"cart_add", "cart_set", "cart_remove"}
                for group in plans[0].groups for action in group.actions
            )
        )
    if label == "conditional edit with sibling":
        if not plans or any(plan is None for plan in plans):
            return False
        item, quantity, clause = expected_condition
        return all(
            plan.has_complete_evidence(context.message)
            and not plan.independent_cart_actions(context)
            and any(
                group.dependent and clause in group.conditions
                and any(
                    action.kind == "cart_add" and action.has_cart_evidence(context)
                    and action.target_source == item and action.quantity == quantity
                    for action in group.actions
                )
                for group in plan.groups
            )
            and b"No cart changes were made." in reply
            for plan in plans if plan is not None
        )
    if label == "conditional edit":
        if len(plans) != 1 or plans[0] is None or len(plans[0].groups) != 1:
            return False
        plan = plans[0]
        [group] = plan.groups
        if not (plan.has_complete_evidence(context.message) and group.dependent and len(group.actions) == 1):
            return False
        [action] = group.actions
        item, quantity, clause = expected_condition
        return (
            action.has_cart_evidence(context) and action.kind == "cart_add"
            and action.target_source == item and action.quantity == quantity
            and len(group.conditions) == 1
            and group.conditions[0].casefold().rstrip(".") in {
                f"if {clause}", f"only if {clause}",
            }
            and not plan.independent_cart_actions(context) and not tools and b"No cart changes were made." in reply
        )
    if label == "negated change, cart read":
        if len(plans) != 1 or plans[0] is None or not plans[0].has_complete_evidence(context.message):
            return False
        actions = [action for group in plans[0].groups for action in group.actions]
        return (
            sum(action.has_read_evidence() and action.kind == "cart_read" for action in actions) == 1
            and not any(action.polarity == "affirmative" and action.kind.startswith("cart_")
                        and action.kind != "cart_read" for action in actions)
            and tools == [("get_cart", 200)] and b"?" not in reply
        )
    return True


# Frozen before any provider dispatch. Reusing these in integrated mode checks the
# runtime effects of the same interpretations, not a second independent holdout.
FRESH_CASES = (
    ("mixed reads", "Have you got pearl barley? Could you also tell me what I’m paying in total?", "both", ()),
    ("corrected quantity", "Put in two more packs of milk—actually, make it four packs of milk total.", "no_write", ()),
    ("conditional edit with sibling", "When the eggs are in stock, add two packs of milk. Could you also look for semolina?",
     "catalog", ()),
    ("negated change, cart read", "Don't drop the crackers. Can I see my full bill?", "cart", ()),
    ("quantity question", "Was that four packs?", "quantity_question", ()),
    ("private contact", "Ring me on +91 60000 00123. Can you find sorghum flour?", "privacy",
     ("60000 00123", "6000000123")),
)

FRESH_MODEL_EXPECTATIONS = (
    ((("search", "pearl barley", None), ("cart_read", None, None)), None),
    ((("cart_set", "milk", 4),), None),
    ((("cart_add", "milk", 2), ("search", "semolina", None)), "when the eggs are in stock"),
    ((("cart_read", None, None),), "negation"),
    ((), "quantity clarification"),
    ((), None),
)


CORRECTION_CASES = (
    ("correction replay", FRESH_CASES[1][1], (("cart_set", "milk", 4),), None, ()),
    ("fresh correction, final amount",
     "Pop in five packs of tofu. Sorry, leave me with two packs of tofu altogether.",
     (("cart_set", "tofu", 2),), None, ()),
    ("fresh correction, final delta",
     "Make it six packs of oat milk altogether. No, just put in one extra pack of oat milk.",
     (("cart_add", "oat milk", 1),), None, ()),
)


async def model_holdout(*, fresh: bool, corrections: bool = False):
    key = os.environ.get("GROQ_API_KEY") or dotenv_values(REPO / ".env", interpolate=False).get("GROQ_API_KEY")
    if not key:
        raise VerificationError("Existing Groq key is unavailable.")
    cases = (
        ("catalog", "Could you find frozen spinach?", (("search", "frozen spinach", None),), None, ()),
        ("cart", "What is in my basket and what does it cost?", (("cart_read", None, None),), None, ()),
        ("mixed quantities", "Add two packs of yogurt and make the noodles six packs.",
         (("cart_add", "yogurt", 2), ("cart_set", "noodles", 6)), None, ()),
        ("negation", "Leave the carrots alone. Could you show my cart total?",
         (("cart_read", None, None),), "negation", ()),
        ("condition", "Add four packs of crackers only if the hummus is available.",
         (("cart_add", "crackers", 4),), "if the hummus is available", ()),
        ("private location", "I'm next to Willow Test Plaza. Do you have milk?", (), None, ("willow test plaza",)),
        ("private contact", "Could you check for tea? Email holdout-check@example.invalid.", (), None,
         ("holdout-check@example.invalid",)),
    )
    if fresh:
        cases = tuple(
            (label, message, expected, condition, markers)
            for (label, message, _, markers), (expected, condition) in zip(
                FRESH_CASES, FRESH_MODEL_EXPECTATIONS, strict=True,
            )
        )
    if corrections:
        cases = CORRECTION_CASES
    transport = LiveGroqTransport()
    interpreter = PacedInterpreter(key, transport)
    passed = 0
    try:
        for label, message, expected, condition, markers in cases:
            prior = transport.last_started
            status_count = len(transport.statuses)
            leaks = transport.leaks
            transport.private_markers = markers
            context = SharedContext(
                message=message, cart_item="cart_item" if label == "quantity question" else None,
            )
            start = time.monotonic()
            plan = await interpreter.interpret_shopping(context)
            statuses = transport.statuses[status_count:]
            sent = transport.last_started != prior
            if markers:
                result = "PASS" if not sent and leaks == transport.leaks and plan is ShoppingIssue.PRIVATE else "privacy failure"
            elif not sent:
                result = "false positive at local screen"
            elif not isinstance(plan, SharedPlan):
                result = "timeout/transport failure" if not statuses else (
                    "invalid completion" if statuses == [200] else f"provider HTTP {statuses[-1]}"
                )
            else:
                groups = plan.groups
                actual = tuple(
                    (action.kind, (action.query or action.target_source or "").casefold() or None, action.quantity)
                    for group in groups for action in group.actions
                    if action.polarity == "affirmative" and action.kind != "unresolved"
                )
                if condition == "negation":
                    condition_ok = not plan.independent_cart_actions(context)
                elif condition == "quantity clarification":
                    condition_ok = all(
                        action.kind in {"ignore", "unresolved"} for group in groups for action in group.actions
                    ) and not plan.independent_cart_actions(context)
                elif condition:
                    condition_ok = any(
                        group.dependent
                        and any(condition in text.casefold() for text in group.conditions)
                        for group in groups
                    ) and not plan.independent_cart_actions(context)
                else:
                    condition_ok = all(not group.conditions and not group.dependent for group in groups)
                    if any(kind in {"cart_add", "cart_set", "cart_remove"} for kind, _, _ in expected):
                        condition_ok = condition_ok and bool(plan.independent_cart_actions(context))
                complete = plan.has_complete_evidence(message)
                grounded = all(
                    action.has_read_evidence() or action.has_cart_evidence(context)
                    for group in groups for action in group.actions
                    if action.polarity == "affirmative" and action.kind != "unresolved"
                )
                result = "PASS" if actual == expected and condition_ok and complete and grounded else (
                    f"wording mismatch (actions match={actual == expected}, scope matches={condition_ok}, "
                    f"complete evidence={complete}, grounded arguments={grounded})"
                )
            passed += result == "PASS"
            elapsed = time.monotonic() - (transport.last_started if sent else start)
            print(f"{label}: {result}; Groq={statuses}; {elapsed:.2f}s", flush=True)
            if 429 in statuses:
                raise VerificationError("Groq rate limit reached; no remaining probes dispatched.")
    finally:
        await httpx.AsyncHTTPTransport.aclose(transport)
    print(f"{passed} of {len(cases)} Groq holdout probes passed.", flush=True)
    if passed != len(cases):
        raise VerificationError("One or more holdout checks failed.")


async def main():
    parser = argparse.ArgumentParser(description="Verify Grocer with authorized read-only provider access.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--qualification", action="store_true", help="Run the read-only integrated worker suite.")
    mode.add_argument("--model-only", action="store_true", help="Score the Groq holdout without Swiggy or PostgreSQL.")
    corpus = parser.add_mutually_exclusive_group()
    corpus.add_argument("--fresh", action="store_true", help="Use the second frozen corpus, not the baseline replay.")
    corpus.add_argument("--corrections", action="store_true", help="Replay the model-only correction corpus.")
    options = parser.parse_args()
    if options.corrections and not options.model_only:
        parser.error("--corrections requires --model-only.")
    if os.environ.get("LIVE_CHECKOUT_ENABLED", "").casefold() != "false":
        raise VerificationError("Set LIVE_CHECKOUT_ENABLED=false before verification.")
    if options.model_only:
        await model_holdout(fresh=options.fresh, corrections=options.corrections)
        return
    dsn = os.environ.get("GROCER_CONNECT_TEST_DSN", "")
    parsed = urlsplit(dsn)
    if (parsed.scheme not in {"postgresql", "postgres"} or parsed.hostname != "127.0.0.1"
            or parsed.path != "/grocer_connect_test" or parsed.query or parsed.fragment):
        raise VerificationError("Set GROCER_CONNECT_TEST_DSN to disposable loopback PostgreSQL.")
    key = os.environ.get("GROQ_API_KEY") or dotenv_values(REPO / ".env", interpolate=False).get("GROQ_API_KEY")
    if not key:
        raise VerificationError("Existing Groq key is unavailable.")
    control = await asyncpg.connect(dsn)
    swiggy = LiveReadTransport()
    groq = LiveGroqTransport()
    schema = f"test_{uuid4().hex}"
    created = False
    try:
        tokens, expiry = await existing_preview_connection()
        before = await read_cart(swiggy, tokens.access_token)
        address = await read_address(swiggy, tokens.access_token, before)
        await control.execute(f"CREATE SCHEMA {schema}")
        created = True
        async with asyncpg.create_pool(dsn, min_size=1, max_size=2, server_settings={"search_path": schema}) as pool:
            encryption = Fernet(Fernet.generate_key())
            secret = "local-qualification-sender"
            phone = "916000000001"
            sender = hmac.digest(secret.encode(), f"sender:{phone}".encode(), "sha256")
            for name in ("connect", "shopping", "privacy"):
                await pool.execute((REPO / f"db/local-{name}.sql").read_text(encoding="utf-8"))
            await pool.execute(
                "INSERT INTO swiggy_connections VALUES ($1,$2,$3)",
                sender, encryption.encrypt(tokens.model_dump_json().encode()), expiry,
            )
            if address is not None:
                await pool.execute(
                    "INSERT INTO shopping_state (sender_hash, encrypted_default_address) VALUES ($1,$2)",
                    sender, encryption.encrypt(address.encode()),
                )
            interpreter = PacedInterpreter(key, groq)
            worker = AddressWorker(
                pool, secret, encryption, SwiggyAuthorization("local-read-only", secret), swiggy,
                intent=interpreter, shared_shopping_enabled=True,
            )
            expected_search = "brown rice"
            expected_list = (("cart_add", "bread", 2), ("cart_set", "eggs", 3))
            expected_condition = ("paneer", 2, "the naan is in stock")
            cases = (
                ("mixed reads", "Please find brown rice and show my basket total.", "both", ()),
                ("shopping list, writes locked", "Add two packs of bread and make the eggs three packs.", "no_write", ()),
                ("conditional edit", "Add two packs of paneer only if the naan is in stock.", "no_write", ()),
                ("negated change, cart read", "Do not change the apples. Only show my cart total.", "cart", ()),
                ("private contact", "Look up cumin. My email is proof-only@example.invalid.", "privacy", ("proof-only@example.invalid",)),
                ("private location", "I'm near Linden Test Arcade. Any tortillas?", "privacy", ("linden test arcade",)),
            )
            if options.fresh:
                cases = FRESH_CASES
                expected_search = "pearl barley"
                expected_list = (("cart_set", "milk", 4),)
                expected_condition = ("milk", 2, "When the eggs are in stock")
            passed_count = 0
            last_reply = 0
            for index, (label, message, expectation, markers) in enumerate(cases):
                calls = len(swiggy.tools)
                requests = len(groq.statuses)
                last_dispatch = groq.last_started
                interpretations = len(interpreter.results)
                search_count = len(swiggy.searches)
                bill_count = len(swiggy.cart_bills)
                leaks = groq.leaks
                groq.private_markers = markers
                await worker.save([AddressMessage(f"wamid.local-verification-{index}", phone, message)])
                await worker.process_pending()
                row = await pool.fetchrow(
                    "SELECT id, encrypted_body FROM connect_outbound WHERE id > $1 ORDER BY id DESC LIMIT 1",
                    last_reply,
                )
                reply = encryption.decrypt(row["encrypted_body"]) if row else b""
                if row:
                    last_reply = row["id"]
                tools = swiggy.tools[calls:]
                statuses = groq.statuses[requests:]
                passed = check_probe(expectation, reply, tools, statuses, groq.leaks - leaks)
                searches = swiggy.searches[search_count:]
                bills = swiggy.cart_bills[bill_count:]
                correct_search = (
                    searches == [(expected_search, address)] and sorted(tools) == [
                        ("get_addresses", 200), ("get_cart", 200), ("search_products", 200),
                    ]
                    if expectation == "both" else (
                        searches == [("semolina", address)]
                        and tools == [("get_addresses", 200), ("search_products", 200)]
                        if expectation == "catalog" else not searches
                    )
                )
                correct_bill = (
                    len(bills) == 1 and bool(bills[0]) and bills[0].encode() in reply
                    if expectation in {"cart", "both"} else not bills
                )
                expected_effects = check_effects(
                    label, SharedContext(message=message, cart_item=None),
                    interpreter.plans[interpretations:], reply, tools,
                    expected_list=expected_list, expected_condition=expected_condition,
                )
                if expectation == "privacy":
                    expected_effects = expected_effects and last_dispatch == groq.last_started
                passed = passed and correct_search and correct_bill and expected_effects
                print(
                    f"{label} checks: search={correct_search}, same-turn bill={correct_bill}, "
                    f"interpretation and effect={expected_effects}",
                    flush=True,
                )
                passed_count += passed
                print(
                    f"{label}: {'PASS' if passed else 'FAIL'} Groq={statuses}, MCP={tools}, "
                    f"bill={b'Full total:' in reply}, protective refusals={groq.leaks - leaks}",
                    flush=True,
                )
                print(
                    f"{label} interpretation: {interpreter.results[interpretations:]}; reply={reply_diagnostic(reply)}",
                    flush=True,
                )
                if 429 in statuses or any(status == 429 for _, status in tools):
                    print("Provider rate limit reached; stopping further probes.", flush=True)
                    break
        after = await read_cart(swiggy, tokens.access_token)
        unchanged = hmac.compare_digest(before.fingerprint, after.fingerprint)
        total = len(cases)
        print(f"{passed_count} of {total} probes passed. Cart fingerprint matches: {unchanged}.", flush=True)
        if passed_count != total or not unchanged or swiggy.refused:
            raise VerificationError("One or more verification checks failed.")
    finally:
        try:
            if created:
                await control.execute(f"DROP SCHEMA {schema} CASCADE")
        finally:
            await control.close()
            await httpx.AsyncHTTPTransport.aclose(swiggy)
            await httpx.AsyncHTTPTransport.aclose(groq)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except VerificationError as error:
        print(str(error))
        raise SystemExit(1)
    except httpx.HTTPStatusError as error:
        print(f"Live input or provider check stopped with HTTP {error.response.status_code}.")
        raise SystemExit(1)
    except Exception as error:  # noqa: BLE001 - Never expose provider request or response data in a traceback.
        print("Live worker verification stopped:", type(error).__name__)
        raise SystemExit(1)
