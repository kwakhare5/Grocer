# Grocer data inventory

Last updated: 2027-01-02 (single-user pilot). Never store secret values, tokens, or personal data in this file.

## Database tables (PostgreSQL on Neon)

| Table | Fields | Personal data or secrets | Why it exists | Kept for | How it is deleted | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `grocer_confirmed_connections` | `telegram_user_id`, `encrypted_payload` (encrypted JSON: `user_id`, `access_token`, `refresh_token`, `expires_at`, `refresh_uncertain`) | Yes. Telegram user ID and encrypted Swiggy tokens. | Keeps the owner's confirmed Swiggy login across restarts. | Until disconnect or reconnect | Confirmed `/disconnect` (`delete_if_current`) or reconnect overwrite | Live |
| `grocer_telegram_inbox` | `update_id`, `state` (`claimed`, `sending`, `sent`), `created_at` | Numeric Telegram update ID only. No messages, names, addresses, or phone numbers. | Stops duplicate handling when Telegram retries an update. | 24 hours | Automatic cleanup on startup and once per hour on new messages | Live |
| `grocer_checkout_attempts` | `attempt_id`, `telegram_user_id`, `cart_fingerprint`, `amount_paise`, `status`, `swiggy_order_id`, `paas_id`, `created_at`, `updated_at` | Telegram user ID and Swiggy order or payment IDs only. No items, addresses, names, or phone numbers. | Allows only one active (`dispatched` or `uncertain`) checkout attempt per user and helps recovery. | 24 hours for finished rows (`confirmed` or `failed`) | Automatic cleanup on startup and once per hour | Live |
| `pending_credentials` | Old table from before the fresh build | Old table not used by the current app. | Kept for history per project rules. | Untouched | Needs separate approval before reading, cleaning, or dropping | Untouched |

## In-memory data (single server process)

All in-memory data is lost right away on server restart. It is never saved to PostgreSQL or sent to the AI.

| Store | Contents | Personal data or secrets | Why it exists | Kept for | How it is deleted | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `PendingConnections` | `reference`, `access_token`, `refresh_token`, `expires_at`, button token, sequence | Yes. Swiggy tokens. | Holds a pending sign-in until the Telegram confirm tap. | Up to 10 minutes | Confirm tap, 10-minute lazy expiry, or restart | Live |
| `SignInAttempts` | `state`, PKCE `verifier`, browser binding token | OAuth state and verifier | Links the browser that started sign-in to its callback. | Up to 10 minutes | Callback use, 10-minute lazy expiry, or restart | Live (local tested) |
| `DisconnectRequests` | `token`, encrypted login copy, `update_id` | Encrypted login copy only | Links the `/disconnect` confirm button to the current login. | Up to 10 minutes | Button tap, new request, 10-minute lazy expiry, or restart | Live |
| `Shopping._active_address_id` | Selected Swiggy address ID | Address ID only (no street address or phone) | Keeps the selected address across token refreshes. | Current process run | Confirmed `/disconnect`, reconnect, or restart | Live |
| `Shopping._address_cache` | Short-lived saved address list and login copy | Address list (memory only) | Reuses Swiggy address lookups to cut repeat calls. | Up to 5 minutes | Address switch, 5-minute expiry, `/disconnect`, reconnect, or restart | Live |
| `Shopping._choices` | `a_` keys mapped to search text, address ID, login copy, expiry | Address ID and search text | Holds address choice buttons for product lookup. | Up to 10 minutes | Button tap, new prompt, 10-minute lazy expiry, `/disconnect`, reconnect, or restart | Live (local tested) |
| `Shopping._cart_choices` | `ca_`, `cr_`, `cc_`, `sa_`, `to_`, `ro_`, `co_`, `cx_`, `sr_`, `ct_` data, group IDs, expiry | Short-lived product, address, or order IDs | Holds confirm, cancel, search, and cart buttons. | Up to 10 minutes | Button tap, 10-minute lazy expiry, `/disconnect`, reconnect, or restart | Live (local tested) |
| `InstamartClient` `_SESSION_CACHE` | `(token_sha256, protocol, tool_names)` | SHA-256 hash only (no raw token) | Reuses Swiggy MCP setup for the current token. | Current token lifetime | 401 or 403 error, token change, `/disconnect`, reconnect, or restart | Live (local tested) |

## Idle cleanup limit

- **Memory expiry.** In-memory pending sign-ins, OAuth attempts, disconnect confirmations, and shopping button choices use bounded dicts with lazy expiry (up to 10 minutes) or disappear on restart.
- Numeric Telegram update IDs in `grocer_telegram_inbox` hold no personal data. Without a separate scheduler, rows older than 24 hours are deleted when the server next wakes up, restarts, or gets a message. Add a scheduled job only if multi-user support or saved copies are added later.

## Key decision (single-user pilot)

Previously flagged keys: `GROQ_API_KEY`, `GROCER_WEBHOOK_SECRET`, Render API key, and `GROCER_TELEGRAM_TOKEN`.

- On 2026-12-25, Karan kept these 4 keys for his single-user pilot. Rotate them on provider dashboards if a leak is suspected or before adding other users. `LIVE_CHECKOUT_ENABLED` stays `false`.
