"""Verify the signed shopper journeys without contacting any live provider."""

import argparse
import asyncio
import os
import shlex
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg

G3_TESTS = [
    "tests/test_g3_cart.py",
    "tests/test_g3_catalog_receipt.py",
    "tests/test_shopping_replies.py",
]

FEATURES = {
    "connect": [
        "tests/test_connect_handoff.py::test_landing_serves_connect_form_and_assets",
        "tests/test_connect_handoff.py::test_callback_encrypts_credentials_and_accepts_state_once",
        "tests/test_connect_handoff.py::test_verified_sender_receives_one_whatsapp_link",
    ],
    "shopping": [
        "tests/test_connect_handoff.py::test_search_resumes_after_selection_and_rechecks_exact_packs",
        "tests/test_g2_reads.py",
        "tests/test_shared_shopping.py",
        "tests/test_cart_claim_shopping_read.py",
        *G3_TESTS,
    ],
    "addresses": [
        "tests/test_prose.py::test_private_address_by_chat_and_bound_button",
        "tests/test_prose.py::test_named_deletion_rejects_old_button_after_cancel_and_reconnect",
        "tests/test_prose.py::test_select_custom_address_and_add_exact_shown_pack",
    ],
    "orders": [
        "tests/test_order_chat_intent.py::test_typed_order_reads_use_current_account_and_keep_targets_private",
        "tests/test_prose.py::test_history_status_and_payment_are_separate",
        "tests/test_prose.py::test_reorder_revalidates_skips_and_preserves_other_packs",
        "tests/test_support_journey.py",
    ],
    "checkout-privacy": [
        "tests/test_checkout_chat.py",
        "tests/test_prose.py::test_settings_and_erasure_are_local_and_require_consent",
        "tests/test_privacy_journey.py",
        "tests/test_connect_handoff.py::test_signed_idle_recovery_scrubs_expired_claims_and_keeps_write_blocks",
    ],
}


async def doctor() -> None:
    if os.environ.get("LIVE_CHECKOUT_ENABLED", "").casefold() != "false":
        raise SystemExit("Doctor: set LIVE_CHECKOUT_ENABLED=false.")
    dsn = os.environ.get("GROCER_CONNECT_TEST_DSN", "")
    target = urlsplit(dsn)
    if (
        target.scheme not in {"postgres", "postgresql"}
        or target.hostname != "127.0.0.1"
        or target.path != "/grocer_connect_test"
        or target.query
        or target.fragment
    ):
        raise SystemExit("Doctor: expected disposable loopback PostgreSQL DSN without query or fragment.")
    try:
        db = await asyncpg.connect(dsn, timeout=5, server_settings={"default_transaction_read_only": "on"})
        try:
            can_create = await db.fetchval(
                "SELECT has_database_privilege(current_database(), 'CREATE')"
            )
        finally:
            await db.close()
    except (asyncpg.PostgresError, OSError, TimeoutError) as error:
        raise SystemExit(f"Doctor: loopback PostgreSQL connection failed ({type(error).__name__}).") from None
    if not can_create:
        raise SystemExit("Doctor: the local role cannot create fixture schemas.")
    print("Doctor OK: disposable loopback PostgreSQL authenticated; checkout locked.", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["doctor", "drive"])
    parser.add_argument("feature", nargs="?", choices=[*FEATURES, "g3", "all"], default="all")
    args = parser.parse_args()
    os.chdir(Path(__file__).resolve().parents[4])
    asyncio.run(doctor())
    if args.action == "doctor":
        return 0
    if args.feature == "g3":
        tests = G3_TESTS
    else:
        selected = FEATURES if args.feature == "all" else (args.feature,)
        tests = [test for feature in selected for test in FEATURES[feature]]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    state = subprocess.check_output(["git", "status", "--porcelain=v1"], text=True)
    source_state = "uncommitted changes present" if state.strip() else "clean"
    command = [sys.executable, "-m", "pytest", "-v", "-p", "no:cacheprovider", "--tb=short", *tests]
    now = datetime.now(UTC)
    proof_dir = Path(".scratch/verification-proof")
    proof_dir.mkdir(parents=True, exist_ok=True)
    proof = proof_dir / f"{now:%Y%m%dT%H%M%S%fZ}-{args.feature}.txt"
    summary = (
        f"UTC: {now.isoformat()}\nCheckout HEAD: {revision} ({source_state})\n"
        f"Boundary: signed ASGI HTTP; synthetic external providers\n"
        f"Doctor: disposable loopback PostgreSQL authenticated; checkout locked\n"
        f"Command: {shlex.join(['python', *command[1:]])}\n"
    )
    with proof.open("x", encoding="utf-8") as stream:
        stream.write(summary)
        stream.flush()
        result = subprocess.run(
            command, stdout=stream, stderr=subprocess.STDOUT, check=False,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        stream.write(f"Exit code: {result.returncode}\n")
    sys.stdout.reconfigure(errors="backslashreplace")
    print(proof.read_text(encoding="utf-8"), end="")
    print(f"Evidence retained: {proof}")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
