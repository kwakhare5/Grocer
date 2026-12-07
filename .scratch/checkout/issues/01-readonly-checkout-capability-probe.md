# 01: Temporary read-only checkout capability probe

**What to build:** Expose a temporary, secret-protected, read-only diagnostic endpoint on the hosted service (disabled whenever hosted mode is off, zero orders placed) that inspects Swiggy's real `inputSchema` for `get_payment_options`, `checkout`, `check_payment_status`, and `confirm_order`, and calls `get_payment_options` only if its schema confirms it is read-only and safe — returning strictly redacted structural metadata (never payment details, addresses, IDs, or personal data).

**Blocked by:** None (can start immediately).

**Status:** done

- [x] Diagnostic route rejects missing/wrong webhook secret with HTTP `403` and is disabled/unavailable when hosted mode is off.
- [x] Probe never calls `checkout`, `confirm_order`, or any write tool; calls `get_payment_options` only if confirmed read-only with no side effects. *(Schema-only `tools/list` run confirmed `get_payment_options` is `readOnlyHint: true, destructiveHint: false, idempotentHint: true`.)*
- [x] Output contains only redacted structural metadata (property names, required flags, primitive types, list lengths, safe option category enums if present); never prints tokens, IDs, addresses, phone numbers, or account values.
- [x] Synthetic tests cover secret rejection, disabled mode, zero calls to `checkout`/`confirm_order`, and zero leakage of synthetic personal strings/numbers.
- [x] Targeted pytest and Ruff pass locally.
- [x] After operator approval to deploy (and after Swiggy is reconnected), run once online and record the redacted schemas and payment/status findings in `STATUS.md`.
