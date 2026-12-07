# 05: Guarded live checkout dispatch and Uncertain Order recovery

**What to build:** Wire the guarded Swiggy checkout-write client path (`checkout` / `confirm_order`, strictly gated behind `LIVE_CHECKOUT_ENABLED=true`, default `false`) plus read-only status checking (`check_payment_status` if proven safe in Ticket 01) so that when live checkout is later enabled, Grocer writes a persistent `dispatched` lock before calling Swiggy, never retries automatically, transitions timeouts/ambiguous failures into **Uncertain Order**, and blocks repeat orders until resolved.

**Blocked by:** 02, 03, 04.

**Status:** done

- [x] Swiggy client exposes checkout writes only through a dedicated method guarded by `LIVE_CHECKOUT_ENABLED=true`; read-only methods and non-checkout writes remain strictly separated and rejected.
- [x] Persistent `dispatched` lock row is committed *before* calling Swiggy's checkout/order write tools.
- [x] Zero automatic retries occur on timeout, network drop, HTTP `5xx`, or rate limit (`429` / `-32000`).
- [x] Any uncertain response, timeout, or post-dispatch error marks the lock `uncertain`, reports an honest **Uncertain Order** message advising not to reorder, and blocks subsequent checkout attempts.
- [x] Confirmed success records `confirmed` (and opaque Swiggy order ID if returned) and replies with a grounded confirmation summary; definite pre-payment refusal records `failed` honestly.
- [x] If Ticket 01 confirms `check_payment_status` is read-only and safe, wire a status-check action that resolves an **Uncertain Order** without issuing another write. *(Swiggy marks `readOnlyHint: false` due to `finalize`; wired strictly with `finalize: False` and `paasId` required.)*
- [x] Verified purely with synthetic boundary fakes and disposable PostgreSQL (zero live orders placed); targeted pytest and Ruff pass.
