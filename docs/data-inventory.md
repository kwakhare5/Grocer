# Grocer Data Inventory

Last updated: 2026-12-25 (Phase 8 qualification, single-user pilot). No secret values, tokens, or personal data are stored in this document.

## Database Tables (PostgreSQL / Neon)

| Table | Fields | Personal Data / Secrets | Purpose | Retention | Deletion Trigger | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `grocer_confirmed_connections` | `telegram_user_id`, `encrypted_payload` (Fernet-encrypted JSON: `user_id`, `access_token`, `refresh_token`, `expires_at`, `refresh_uncertain`) | Yes — Telegram user ID and encrypted Swiggy OAuth tokens | Keep the owner's **Confirmed Connection** active across restarts | Until disconnect or reconnect overwrite | Confirmed `/disconnect` (`delete_if_current`) or reconnect overwrite | Live |
| `grocer_telegram_inbox` | `update_id`, `state` (`claimed` / `sending` / `sent`), `created_at` | No message text, names, addresses, or phone numbers (numeric Telegram update ID only) | Prevent duplicate handling of retried Telegram webhook updates | 24 hours | Automatic best-effort purge on startup and throttled on claim (once/hour) | Live |
| `grocer_checkout_attempts` | `attempt_id`, `telegram_user_id`, `cart_fingerprint`, `amount_paise`, `status`, `swiggy_order_id`, `paas_id`, `created_at`, `updated_at` | Telegram user ID and opaque order/payment IDs only (no items, addresses, names, or phone numbers) | Enforce one active (`dispatched`/`uncertain`) checkout attempt per user and support recovery | 24 hours for terminal rows (`confirmed`/`failed`) | Automatic best-effort purge on startup and throttled hourly | Live |
| `pending_credentials` | Legacy table from pre-fresh implementation | Legacy — not read or written by the current app | Historical table retained per project rules | Untouched | Requires separate approval before any inspection, cleanup, or drop | Untouched legacy |

## In-Memory Stores (Single Server Process)

All in-memory data is lost immediately on server restart and never persisted to PostgreSQL or sent to the language model.

| Store | Contents | Personal Data / Secrets | Purpose | Retention | Deletion Trigger | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `PendingConnections` | `reference`, `access_token`, `refresh_token`, `expires_at`, button token, sequence | Yes — Swiggy OAuth tokens | Hold a **Pending Connection** until the Telegram confirmation button tap | Up to 10 minutes | Button confirmation, 10-min daemon timer, or restart | Live |
| `SignInAttempts` | `state`, PKCE `verifier`, browser binding token | OAuth state/verifier | Bind the browser that started Swiggy sign-in to its callback | Up to 10 minutes | Callback consumption, 10-min daemon timer, or restart | Live (local verified) |
| `DisconnectRequests` | `token`, encrypted connection snapshot, `update_id` | Encrypted blob snapshot only | Bind the `/disconnect` confirmation button to the current connection | Up to 10 minutes | Button tap, replacement request, 10-min daemon timer, or restart | Live |
| `Shopping._active_address_id` | Selected Swiggy address ID string | Address identifier only (no address line or phone) | Track the in-memory **Active Address** across routine token refreshes | Current process session | Confirmed `/disconnect`, reconnect, or restart | Live |
| `Shopping._choices` | `a_` keys mapped to query, address ID, snapshot, expiry | Address ID and query (no phone/address line) | Hold address-selection buttons for product lookup | Up to 10 minutes | Button tap, new prompt, 10-min daemon timer, confirmed `/disconnect`, reconnect, or restart | Live (local verified) |
| `Shopping._cart_choices` | `ca_`/`cr_`/`cc_`/`sa_`/`to_`/`ro_` payloads, group IDs, expiry | Transient product/address/order IDs and candidates | Hold inline confirmation buttons for cart, address, tracking, and reorder prompts | Up to 10 minutes | Button tap, per-group 10-min daemon timer, confirmed `/disconnect`, reconnect, or restart | Live (local verified) |
| `InstamartClient` `_SESSION_CACHE` | `(token_sha256, protocol, tool_names)` | SHA-256 hash only (no raw token) | Reuse MCP initialization across calls for the active token | Current token lifetime | 401/403, token change, confirmed `/disconnect`, reconnect, or restart | Live (local verified) |

## Known Idle-Cleanup Limitation

- Delivery addresses and order snapshots are **never stored in PostgreSQL**; they stay only in process memory and vanish within 10 minutes or on restart even when no new messages arrive.
- Numeric Telegram update IDs in `grocer_telegram_inbox` contain no personal data. Without a separate external scheduler, rows older than 24 hours are purged at the next server wake-up/restart or incoming update (Ticket 02). Add a scheduled job only if multi-user support or persisted snapshots are introduced later.

## Credential Decision (Single-User Pilot)

Previously shared credentials flagged before Phase 7: `GROQ_API_KEY`, `GROCER_WEBHOOK_SECRET`, Render API key, `GROCER_TELEGRAM_TOKEN`.

- **2026-12-25 decision:** Karan confirmed these 4 keys stay in place for his single-user pilot (used only with his approval). Rotate them on provider dashboards if exposure is ever suspected or before opening access to other users. `LIVE_CHECKOUT_ENABLED` remains `false`.
