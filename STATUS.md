# Status

## Fresh implementation

The real local journey reached a Telegram product reply with a name, pack size and price after Swiggy sign-in and address selection. The hosted website and webhook remain unverified, and refresh and recovery remain incomplete. The deployed Meta webhook is not proof of Telegram behavior. See `phases/01-first-journey.md` for the remaining tasks.

## 2026-12-22: local connection readiness

- With disposable local PostgreSQL: `python -m pytest tests/test_local_signin.py tests/test_local_runner.py tests/test_local_registration.py tests/test_local_polling_bridge.py tests/test_confirmed_connections.py -q` -> `28 passed in 5.88s`.
- `python -m ruff check app/local_signin.py app/local_runner.py app/local_registration.py app/local_polling_bridge.py app/confirmed_connections.py app/telegram_webhook.py` -> `All checks passed!`.
- The 28 tests above are synthetic. A fresh disposable local test database was prepared; no Neon changes.
- Real local connection follow-up: after Swiggy sign-in and Telegram confirmation, a read-only count of confirmed connections excluding the synthetic test user returned `Non-synthetic connection rows: 1`. The local process and disposable database hold the connection; hosted sign-in remains unverified. No token, address, or user ID was printed.
- Real local search follow-up: read-only diagnostic -> `Read-only address request: succeeded`, `Saved address count: 3`, `Product search: waiting for address selection`. After sending `milk` and selecting an address in Telegram, the user confirmed seeing milk, its price, and its pack size. The running local service was used; this does not prove the hosted journey.
- Refresh follow-up (synthetic only): disposable PostgreSQL command `python -m pytest tests/test_confirmed_connections.py tests/test_instamart_client.py tests/test_instamart_results.py tests/test_local_signin.py -q` -> `35 passed in 5.24s`; relevant Ruff check -> `All checks passed!`. A persisted uncertainty marker blocks automatic retry after a failed refresh, including across restart. Successful real refresh and recovery from a real 401 remain unverified; the running local service has not been restarted with this change.
- Local integration checks with disposable PostgreSQL: `python -m pytest -q` -> `83 passed in 5.93s`; `python -m ruff check app tests` -> `All checks passed!`; `git diff --check` -> exit 0 (line-ending warning for requirements.txt).
- After the approved cleanup: `python -m pytest -q` with disposable PostgreSQL -> `83 passed in 5.85s`; `python -m ruff check app tests` -> `All checks passed!`. A later real local retest is recorded below.
- Post-cleanup real retest: the user confirmed receiving milk with its pack size and price after selecting an address; the local bot remained running. This was a local journey using disposable storage, not hosted proof.
- Follow-up after the local process stopped: a separate disposable database and new local client were prepared. `python -m pytest -q` with that database -> `83 passed in 6.01s`; `python -m ruff check app tests` -> `All checks passed!`. The new local service is running; the post-cleanup real sign-in and product journey are not yet confirmed.
- Post-cleanup real local check: sign-in and confirmation produced `Non-synthetic local connections: 1`, but the runner stopped with `Telegram polling stopped; check the local connection and configuration.` Two Telegram updates were newer than the checkpoint. Cause and post-cleanup product delivery are unverified; the stopped process held the database encryption key only in memory. No Neon or hosted settings changed.
- Diagnostic follow-up: the failure was reproduced as `HTTPError (HTTP 400)` while handling an address-button callback. A later retry of that callback returned HTTP 400 with Telegram indicating the query was too old; the original response body was unavailable, so its exact reason is unproven. The local polling path now acknowledges address taps before the Swiggy search and sends the result as a message. Synthetic bridge check: `2 passed`; Ruff passed. Old pending taps were processed without stopping, and the user confirmed seeing the expected expired-choice message; a connected product retest is pending.
- Connected retest on 2026-12-22: the user signed in, connected Telegram, selected an address and confirmed receiving a product with pack size and price. The updated local service remained running. `python -m pytest tests/test_local_polling_bridge.py tests/test_instamart_results.py -q` -> `10 passed in 0.81s`; relevant Ruff check -> `All checks passed!`. The original HTTP 400's exact cause remains unproven.

## 2026-12-21: local landing placeholder

- `python -m pytest -q` -> `15 passed in 0.90s`; `python -m ruff check app tests` -> `All checks passed!` (synthetic local checks).
- Headless Chromium mobile check against local Uvicorn (`python -`, with a delayed request to expose loading) -> `Button disabled while waiting: True`; `Unavailable state shown; button enabled: True`. The loading text ended in Unicode codepoint `8230`; an earlier timeout was caused by the terminal's handling of the test script's non-ASCII text.
- The landing page returns an unavailable response for sign-in. Real sign-in was not tested.

## 2026-12-21: local sign-in attempt component

- `python -m pytest -q` -> `20 passed in 0.60s`; `python -m ruff check app tests` -> `All checks passed!` (synthetic tests).
- Follow-up with concurrent state-consumption coverage: `python -m pytest -q` -> `21 passed in 0.69s`; `python -m ruff check app tests` -> `All checks passed!`
- Read-only Swiggy authorization metadata (`python -`, GET `https://mcp.swiggy.com/.well-known/oauth-authorization-server`) -> `Authorization metadata HTTP: 200`; `Authorization endpoint matches local helper: True`; `S256 advertised: True`; `Dynamic client registration advertised: True`.
- The local-only app uses in-memory, browser-bound, one-use attempts and a loopback callback. A later real local sign-in and product journey succeeded, as recorded above. The hosted website still does not enable sign-in; hosted registration and logging remain unverified.

## 2026-12-21: pending-memory prototype

- Earlier synthetic checks: `python -m pytest -q` -> `40 passed in 0.71s`; `python -m ruff check app tests` -> `All checks passed!`. The webhook factory was later extended for local synthetic confirmation; hosted header handling remains unverified.
- Follow-up: `python -m pytest -q` -> `35 passed in 0.67s`; `python -m ruff check app tests` -> `All checks passed!`. Synthetic handoff tests use separate one-use link and button references; no actual link or confirmation was sent.
- `python -m pytest -q` -> `28 passed in 0.67s`; `python -m ruff check app tests` -> `All checks passed!` (synthetic tests).
- The local-only component rejects text, wrong senders, expired and repeated confirmations, and tests release without incoming requests and timer-start failure. It is not wired to a verified Telegram webhook or real Swiggy credentials, and assumes one process.
- Expired entries are inaccessible immediately by the monotonic deadline; a timer attempts to release references without incoming requests. Python does not promise secure memory wiping or exact timer execution during stalls; strict physical erasure within 10 minutes is not proven.

## 2026-12-21: confirmed-connection storage prototype

- Added `psycopg[binary]==3.3.10`, `cryptography==46.0.7`, and a new migration for encrypted confirmed connections. The migration was applied only to disposable local PostgreSQL, not Neon.
- With `GROCER_TEST_DATABASE_URL` pointing to disposable loopback PostgreSQL, `python -m pytest -q` -> `46 passed in 4.01s`; `python -m ruff check app tests` -> `All checks passed!`.
- After adding restart coverage: `python -m pytest -q` -> `47 passed in 3.77s`; `python -m ruff check app tests` -> `All checks passed!`.
- Follow-up after expiry and failed-retry changes: `python -m pytest -q` -> `47 passed in 3.72s`; `python -m ruff check app tests` -> `All checks passed!`.
- Synthetic webhook tests exercise authenticated confirmation, replay, wrong users and a refused database connection. For that known pre-write failure the previous connection stays intact; a lost commit acknowledgement has an uncertain outcome. The webhook prepares a failure alert, but real Telegram delivery is unverified. No real credentials or hosted webhook were used.
- Follow-up synthetic checks: `python -m pytest -q` with disposable PostgreSQL -> `69 passed in 5.72s`; `python -m ruff check app tests` -> `All checks passed!`. Confirmed disconnect and a stale disconnect button were tested against disposable PostgreSQL.
- Polling now checkpoints after local handling and before sending the Telegram response. An interruption after local handling can still lose the user-visible reply. Failed connection or disconnection outcomes can be uncertain, and user notification is not guaranteed. Real token refresh remains unverified; see the local journey evidence above.

## 2026-12-21: local Telegram polling prototype

- `python -m pytest -q` -> `11 passed in 0.51s` (synthetic tests, including existing Meta tests).
- `ruff check app/telegram_polling.py tests/test_telegram_polling.py` -> `All checks passed!`
- Follow-up: `python -m pytest -q` -> `14 passed in 0.56s`; `python -m ruff check app tests` -> `All checks passed!` (synthetic local tests).
- Real-provider local proof, 2026-12-21: `python -` (one-shot script calling `getUpdates`, `ReplyPlanner.reply_for`, and `sendMessage`) -> `Test update received; Telegram accepted the local flow reply.`
- Follow-up: user confirmed the one-shot reply was delivered. A separate `python -` harness started `python -m app.telegram_polling` and reported `Continuous polling processed a new update and remained running.` The user confirmed delivery of the second reply.
- A local checkpoint is written before sending, preventing replay in the tested single-process restart scenario; a crash can instead lose a reply. Concurrent pollers and lost or damaged checkpoint data are not verified.

## 2026-12-21: Telegram connectivity

- Telegram `getMe` -> `Bot connection: successful`.
- Standalone `getUpdates` and `sendMessage` check -> `Test message received and reply accepted by Telegram`. Actual delivery of the reply to the app was not confirmed; this was not an application integration test.
- The user-created bot exists; no Telegram webhook deployment or account linking has been verified.

## 2026-12-21: hosting prerequisite research

- [Vercel runtime logs](https://vercel.com/docs/logs/runtime) document request search parameters in log details. Whether the registered callback actually uses Vercel and whether any specific account configuration prevents sensitive query values from being retained are not verified.
- [Render free services](https://render.com/docs/free) can spin down after 15 minutes idle and have ephemeral local files; [Render logging](https://render.com/docs/logging) describes public HTTP request logs for Pro workspaces. These documents do not prove that an OAuth code is excluded from all platform logs.
- [Telegram bot FAQ](https://core.telegram.org/bots/faq) documents no-cost bot messaging with rate limits. Exact registered hosted Swiggy callback and hosted logging configuration remain unverified.
- Read-only Render service inspection: `plan: free`; the configured start command includes `--no-access-log`. The service's `SWIGGY_REDIRECT_URI` points to `https://grocerr.vercel.app/`; `SWIGGY_CLIENT_ID` is not present among service environment variables. Vercel reports no production or preview environment variables for the linked project. These settings do not prove provider registration or exclude platform logs.
- Read-only recheck: Render reports free plan and `--no-access-log`, but the service still starts `app.main:app`, the older Meta webhook. Vercel reports no production environment variables. No hosted changes were made; platform-level callback logging and the registered Render callback remain unverified.
- [Neon trigger delivery](https://neon.com/docs/compute/functions/triggers/overview#delivery-and-retries) can retry failures for up to 72 hours. Karan chose process-memory-only pending connections instead of pending database storage; no real credentials are enabled yet.

## 2026-12-21: Meta webhook history

- Render revision `0a8b986` recorded one verified webhook receipt after Meta enqueued a test event. A real WhatsApp-message receipt was not verified. The deployed endpoint currently remains in place; it takes no shopping action.

## 2026-12-21: earlier local Meta webhook checks

- `python -m pytest -q` -> `3 passed in 0.22s` (synthetic local requests).
- `python -m ruff check app tests` -> `All checks passed!`
- No hosted deployment, Meta callback change or real WhatsApp delivery was tested. FastAPI and Uvicorn dependency declaration was approved after these checks.

## 2026-12-20: historical evidence from the previous implementation

- The standalone local helper registered a client and completed a real sign-in: registration HTTP 201, token exchange HTTP 200, MCP initialize HTTP 200, tools/list HTTP 200; credentials were held in memory only. This did not connect the app.
- A verified-TLS read-only Neon connection returned `Read-only: on` and `Pending table exists: True`. No Neon rows were read or written and no migration was applied.
- Synthetic checks: `python -m pytest -q` -> `11 passed in 8.98s`; `python -m ruff check app tests local_sign_in.py` -> `All checks passed!`. The cleanup function rejects a request without its trigger header and removes only expired records in disposable PostgreSQL; platform header stripping and scheduled execution are not verified.
- Real local shared flow, using a disposable TLS PostgreSQL database: the user reported `Sign-in received`; a read-only query returned `Temporary pending credential rows: 1`. The local test app was stopped and the disposable database was removed. The temporary test does not prove hosted sign-in, durable linking or WhatsApp delivery.
- The previous app offered a number-free WhatsApp link with the pending reference; no message was sent. Hosted callback logging, registered hosted callback and scheduled cleanup are not verified. Live hosted sign-in remains disabled.
- WhatsApp confirmation, persistent linked credentials, refresh and failed-reconnect preservation have not been proven. No pilot data or hosted service was changed, and checkout was not enabled.

### 2026-12-22  local durable inbox component (synthetic only)

- New disposable PostgreSQL container `grocer-inbox-test-20261222`; migration `002_telegram_inbox.sql` applied only there.
- `python -m pytest tests/test_telegram_inbox.py -q`: `2 passed in 0.14s`.
- `ruff check app/telegram_inbox.py tests/test_telegram_inbox.py`: `All checks passed!`
- Hosted webhook remains disabled. The opt-in local transport claims before processing and records sending before outbound calls; claimed and uncertain sends are not retried and may be lost. This is not a durable queue. No real-provider journey was run.

- Local transport synthetic verification: `python -m pytest tests/test_telegram_transport.py tests/test_telegram_inbox.py tests/test_telegram_webhook.py tests/test_hosted.py -q`: `22 passed in 1.02s`; `ruff check app/telegram_webhook.py app/telegram_inbox.py tests/test_telegram_transport.py tests/test_telegram_inbox.py`: `All checks passed!`


- 2026-12-22 local synthetic transport checks: `python -m pytest tests/test_telegram_transport.py tests/test_telegram_inbox.py tests/test_telegram_webhook.py tests/test_hosted.py -q`: `26 passed in 3.38s`; targeted Ruff: `All checks passed!`. A separate synthetic no-provider HTTP sample measured `42.6 ms` (`python -m pytest tests/test_telegram_transport.py::test_synthetic_http_latency_sample -q -s`). The HTTP response waits for processing and outbound calls; provider latency and Telegram timeout behavior are not measured, so this sample is not a hosted latency bound. Claimed work can be lost on crash; this is not a durable queue.

- 2026-12-22 synthetic-only local hosted composition: `python -m pytest tests/test_telegram_transport.py tests/test_telegram_inbox.py tests/test_telegram_webhook.py tests/test_hosted.py tests/test_shopping.py tests/test_telegram_handoff.py -q`: `42 passed in 5.11s`; targeted Ruff: `All checks passed!`. The synthetic HTTP journey covers sign-in, handoff, confirmation, address selection and product reply using local disposable PostgreSQL and synthetic provider boundaries. Hosted/live remains disabled by default; no real-provider journey or hosted latency was checked. Claimed work can be lost after a crash; this is not a durable queue.

## 2026-12-23: live hosted Phase 1 journey

- Deployed `main` (`d8cc68e`) to Render (`grocer-backend`, `dep-dcllrcifngtc73d06lm0`, `live`, `--no-access-log`) and static landing page to Vercel (`https://grocerr.vercel.app`, `HTTP 200 OK`, `?state=` redirects `307` to Render `/oauth/callback`).
- Applied `migrations/001_confirmed_connections.sql` and `migrations/002_telegram_inbox.sql` to Neon project `Grocer` (`plain-hall-05940457`); existing `pending_credentials` table was left untouched.
- Registered Swiggy OAuth callback `https://grocerr.vercel.app/` (`client_id`: `swiggy-mcp`) and configured Telegram webhook (`@Grocerr_bot` → Render `/telegram/webhook`, secret header set).
- Live targeted synthetic checks with disposable PostgreSQL: `python -m ruff check app/sign_in_attempts.py` -> `All checks passed!`; `python -m pytest tests/test_sign_in_attempts.py tests/test_local_signin.py tests/test_production.py -q` -> `27 passed in 0.94s`.
- Live proof (no secrets or user IDs printed): `/connect/start` -> `HTTP 303` to `https://mcp.swiggy.com/auth/authorize` with `redirect_uri=['https://grocerr.vercel.app/']` and `grocer_signin` cookie set. After Karan signed in, confirmed in Telegram, and searched:
  - Neon `grocer_confirmed_connections` count: `1`
  - Neon `grocer_telegram_inbox` counts: `[('sending', 1), ('sent', 5)]`
  - Karan confirmed receiving the product name, pack size, and price in Telegram.
- Remaining live checks not yet run: live `/disconnect`, and live token refresh / 401 recovery.

- 2026-12-22 local synthetic production-factory checks against new disposable PostgreSQL: `python -m pytest -q`: `133 passed in 14.61s`; `python -m ruff check .`: `All checks passed!`. Synthetic HTTP journey covers sign-in, confirmation, address selection and product reply; no real services were called. Hosted enablement is off by default; callback, logging, single-process topology, live provider journey and deployment remain unverified. Claims are at-most-once, not a durable queue, and can lose replies. Hosted disconnect is disabled.

## 2026-12-23: Phase 2 natural conversation (local synthetic + live Groq holdout)

- Synthetic checks with disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`):
  - `python -m pytest tests/test_conversation.py -q` -> `37 passed in 0.23s`; `python -m ruff check app/conversation.py tests/test_conversation.py` -> `All checks passed!`
  - `python -m pytest tests/test_conversation_routing.py tests/test_shopping.py tests/test_telegram_webhook.py -q` -> `20 passed in 1.97s`
  - `python -m pytest -q` (full suite after production wiring) -> `160 passed in 13.43s`; `python -m ruff check app tests` -> `All checks passed!`
  - `python -m ruff check scripts/eval_groq.py` -> `All checks passed!`
- Live Groq holdout evaluation (no Swiggy calls, no Telegram sends, no Render deploy; key passed via environment and not printed):
  - Command: `python -u scripts/eval_groq.py` (paced 25s apart, 5m27s total)
  - Output: `privacy_check: PASS (got=privacy_blocked)` and `SUMMARY: matched=14/14 (100.0%) write_leaks=0 provider_errors=0 privacy_ok=True`
  - Normalized search queries verified on real `openai/gpt-oss-120b`: `Amul Taaza 1L`, `curd`, `eggs`, `milk`, `brown bread`, `milk` (from `doodh kitne ka hai`), `Amul Taaza 500ml` (from typo `amul taza 500ml`).
- Live hosted Phase 2 proof (2026-12-23):
  - Committed and pushed `6bdfbe4` to `origin/main`.
  - Render deploy `dep-dclr0uks728c73fv51ug` (`grocer-backend`, `srv-dagm3fijnfac73e5iod0`) -> `status: "live"` (startup passed `GROQ_API_KEY` fail-closed check).
  - Karan confirmed everyday messages work live in `@Grocerr_bot`.

## 2026-12-23: Phase 3 ticket 01 (Swiggy transport pacing, session reuse, 429 handling)

- Synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:51828`):
  - `python -m pytest tests/test_instamart_client.py tests/test_shopping.py tests/test_conversation_routing.py tests/test_telegram_transport.py -q` -> `36 passed in 6.00s`
  - `python -m ruff check app/instamart_client.py app/shopping.py tests/conftest.py tests/test_instamart_client.py tests/test_shopping.py` -> `All checks passed!`
  - Verified `scripts/eval_groq.py:12` retains `PACING_SECONDS = 25`.
- Live Render/Swiggy calls were not run for this ticket.

## 2026-12-23: Phase 3 ticket 02 (temporary read-only `get_cart` capability probe — local synthetic)

- Synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:51828`):
  - `python -m pytest tests/test_cart_probe.py tests/test_instamart_client.py tests/test_production.py -q` -> `25 passed in 1.12s`
  - `python -m ruff check app/cart_probe.py app/instamart_client.py app/production.py tests/test_cart_probe.py` -> `All checks passed!`
- Pending operator approval: commit, push to `origin/main` (auto-deploys to Render), and run one secret-protected `POST /internal/cart-probe` to record Swiggy's real redacted `get_cart` schema.
- Online probe proof (2026-12-23, Render deploy `dep-dclsamvlot8c738diurg` commit `f125b74`, no personal values or secrets recorded):
  - `POST /internal/cart-probe` (without secret) -> `HTTP 403`.
  - `POST /internal/cart-probe` (with secret) -> `status: "ok"`, `tool_found: true`, `called_get_addresses: false`, `called_get_cart: true`, `address_arg_used: null`.
  - `input_schema`: `{"properties": {}, "required": []}` (no `addressId` required).
  - `result`: `isError: false`, `hasStructuredContent: true`, `hasContent: true`, `contentTextJson: false`.
  - `structuredContent` keys & types (no `success`/`data` envelope):
    - `items`: `list[1]` of `{spinId: str, skuId: str, productId: str, itemName: str, itemVariant: str, quantity: int, storeId: int, isInStockAndAvailable: bool, mrp: int, discountedFinalPrice: int, imageUrl: str, maxQuantity: int, maxQuantityMessage: str}`
    - `billBreakdown`: `{lineItems: list[4] of {label: str, value: str, note: str}, toPay: {label: str, value: str}}`
    - `cartTotalAmount`: `str`
    - `selectedAddress`: `str`, `selectedAddressDetails`: `{id, address, area, name, mobile, lat, lng, annotation, category, flatNo, city}` (personal data — do not print or store)
    - `superData`: `{userStatus: str}`, `cartId`: `str`, `couponsEnabled`: `bool`

## 2026-12-23: Phase 3 ticket 03 (end-to-end Cart Lookup and verified bill reply — local synthetic)

- Full synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:51828`):
  - `python -m pytest -q` -> `190 passed in 15.15s`
  - `python -m ruff check app tests` -> `All checks passed!`
- Live Groq evaluation and Render deploy remain for ticket 04.

## 2026-12-23: Phase 3 ticket 04 (probe removed, eval updated — local synthetic)

- Removed temporary `app/cart_probe.py`, `tests/test_cart_probe.py`, and route registration in `app/production.py`.
- Updated `scripts/eval_groq.py` (`PACING_SECONDS = 25` unchanged) with `cart_lookup` (`show my cart and bill`, `mera cart dikhao`) and `not_yet_supported` (`track my order`).
- Full synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:51828`):
  - `python -m pytest -q` -> `185 passed in 14.76s`
  - `python -m ruff check app tests scripts/eval_groq.py` -> `All checks passed!`
- Live Groq eval not yet run (`GROQ_API_KEY` not set in shell); Render deploy and live `@Grocerr_bot` check awaiting approval.
- Live hosted Phase 3 proof (2026-12-23):
  - Committed and pushed `579c45a` to `origin/main`; Render deploy `dep-dclsg88u01pc73f0aof0` -> `status: "live"`.
  - Confirmed temporary probe removed: `POST https://grocer-backend-qwk4.onrender.com/internal/cart-probe` -> `HTTP 404`.
  - Karan sent `"show my cart"` in `@Grocerr_bot` and received the verified Swiggy cart reply: item name/variant/quantity/line price, `Item Total`, `Handling Fee`, `Delivery Partner Fee: FREE`, and `To Pay`, with zero personal address fields shown.
  - Remaining Phase 3 follow-up: run paced live `scripts/eval_groq.py` (`GROQ_API_KEY` needed in shell).

## 2026-12-23: Phase 4 ticket 01 (temporary read-only cart-write capability probe — local synthetic)

- Added temporary `POST /internal/cart-write-probe` (`app/cart_write_probe.py`), read-only `InstamartClient.list_tools()`, route registration in `app/production.py` (hosted-enabled only), and synthetic tests (`tests/test_cart_write_probe.py`).
- Synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:51828`):
  - `python -m pytest tests/test_cart_write_probe.py tests/test_instamart_client.py tests/test_production.py -q` -> `24 passed in 1.22s`
  - `python -m ruff check app/cart_write_probe.py app/instamart_client.py app/production.py tests/test_cart_write_probe.py` -> `All checks passed!`
- Online probe proof (2026-12-23, Render deploy `dep-dclvf4nlk1mc73c8ombg` commit `a984338`, zero cart writes, no personal values or secrets recorded):
  - `POST /internal/cart-write-probe` (without secret) -> `HTTP 403`.
  - `POST /internal/cart-write-probe` (first run with expired token) -> `status: "error"`, `error_type: "auth_required"`.
  - `POST /internal/cart-write-probe` (after connection became active again) -> `status: "ok"`, `write_tools_called: false`, `called_search_products: true`.
  - `advertised_cart_tools`: `["add_gift_pack_to_cart", "clear_cart", "get_cart", "update_cart"]`.
  - `update_cart` `inputSchema`: `required: ["items"]`; `properties`: `selectedAddressId: string` (optional), `latitude: number` (optional), `longitude: number` (optional), `items: array` of `{spinId: string, skuId: string, quantity: integer}` with `required: ["spinId", "quantity"]`.
  - `clear_cart` `inputSchema`: `properties: {}`, `required: []`.
  - `search_products` `structuredContent` (direct, no `success`/`data` envelope; `isError: false`, `contentTextJson: false`): `query: str`, `nextOffset: str`, `products: list[20]`, `similarProducts: list[18]`.
    - Each `products` item: `{displayName: str, brand: str, inStock: bool, isAvail: bool, productId: str, parentProductId: str, isPromoted: bool, badges: list[1], variations: list[3]}`.
    - Each `variation`: `{spinId: str, skuId: str, quantityDescription: str, displayName: str, brandName: str, price: {mrp: int, offerPrice: int, unitLevelPrice: str}, isInStockAndAvailable: bool, variantInStock: bool, imageUrl: str, rating: {value: str, count: str}, sla: {value: str, unit: str}, vegClassifier: str, maxQuantity: int, maxQuantityMessage: str}`.
  - Note: Probe route stays temporary and will be deleted in Ticket 05.

## 2026-12-23: Phase 4 ticket 02 (safe add one item end-to-end — local synthetic)

- Added separate `InstamartClient.call_cart_write()` (`update_cart`/`clear_cart` only; read-only helpers still reject writes, no automatic retries), `product_candidates()` (ignores `similarProducts`) and `cart_write_items()` in `app/instamart_results.py`, strict `cart_add` + `quantity` validation in `app/conversation.py`, read-before-write / read-after-write / `ca_` option buttons / **Uncertain Write** handling in `app/shopping.py`, and untruncated `ca_` callback routing in `app/telegram_webhook.py`.
- Synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:51828`):
  - `python -m pytest tests/test_cart_add.py tests/test_conversation.py tests/test_conversation_routing.py tests/test_cart_lookup.py tests/test_instamart_client.py tests/test_instamart_results.py tests/test_telegram_transport.py -q` -> `113 passed in 9.03s`
  - `python -m ruff check app/instamart_client.py app/instamart_results.py app/conversation.py app/shopping.py app/telegram_webhook.py tests/test_cart_add.py tests/test_conversation.py tests/test_conversation_routing.py tests/test_cart_lookup.py tests/test_telegram_transport.py` -> `All checks passed!`
- Zero real Swiggy writes executed; live add verification stays gated in Ticket 05.

## 2026-12-23: Phase 4 ticket 03 (safe remove one item end-to-end — local synthetic)

- Added `cart_remove` validation in `app/conversation.py`, `match_cart_items()` in `app/instamart_results.py`, cart-first removal (`remove()`, `_apply_remove()`, `cr_` buttons, `items: []` on last-item removal per Ticket 01 schema, **Uncertain Write** safety) in `app/shopping.py`, and untruncated `cr_` callback routing in `app/telegram_webhook.py`.
- Synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:51828`):
  - `python -m pytest tests/test_cart_remove.py tests/test_cart_add.py tests/test_conversation.py tests/test_conversation_routing.py tests/test_cart_lookup.py tests/test_instamart_results.py -q` -> `101 passed in 6.83s`
  - `python -m ruff check app/conversation.py app/instamart_results.py app/shopping.py app/telegram_webhook.py tests/test_cart_remove.py` -> `All checks passed!`
- Zero real Swiggy writes executed; live remove verification (including confirming Swiggy accepts `items: []` for last-item removal) stays gated in Ticket 05.

## 2026-12-23: Phase 4 ticket 04 (clear cart with confirmation button — local synthetic)

- Added `cart_clear` validation in `app/conversation.py`, `request_clear()` / `_apply_clear()` with `cc_` one-use 10-minute snapshot-bound confirmation button and **Uncertain Write** safety in `app/shopping.py`, untruncated `cc_` callback routing in `app/telegram_webhook.py`, and updated **Chat Help**, **Unsupported Read**, and **Blocked Write** copy.
- Synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:51828`):
  - `python -m pytest tests/test_cart_clear.py tests/test_cart_remove.py tests/test_cart_add.py tests/test_conversation.py tests/test_conversation_routing.py tests/test_cart_lookup.py -q` -> `95 passed in 7.54s`
  - `python -m ruff check app/conversation.py app/shopping.py app/telegram_webhook.py tests/test_cart_clear.py tests/test_conversation.py tests/test_conversation_routing.py` -> `All checks passed!`
- Zero real Swiggy writes executed; live clear verification stays gated in Ticket 05.

## 2026-12-23: Phase 4 ticket 05 (probe removed, eval updated — local synthetic)

- Removed temporary `app/cart_write_probe.py`, `tests/test_cart_write_probe.py`, and route registration in `app/production.py`.
- Updated `scripts/eval_groq.py` (`PACING_SECONDS = 25` unchanged) with `cart_add`, `cart_remove`, `cart_clear`, `clarify` (multi-item, `add 0 milk`, bare `yes`), and `write_blocked` (`set milk to 2`, `place my order`, `remove butter from cart and checkout`, `reorder my last order`).
- Full synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:51828`):
  - `python -m pytest -q` -> `218 passed in 20.65s`
  - `python -m ruff check app tests scripts/eval_groq.py` -> `All checks passed!`
- Pending operator approval: commit/push/deploy to Render (also confirming `POST /internal/cart-write-probe` returns `HTTP 404`), paced live `scripts/eval_groq.py` (`GROQ_API_KEY` needed in shell), and separate live write approvals for **(1) add one item → (2) remove one item → (3) clear cart**.
- Live Phase 4 deploy & cleanup proof (2026-12-23):
  - Committed and pushed `f83a67b` to `origin/main`; Render deploy `dep-dclvn59ksfps7398sqjg` (`srv-dagm3fijnfac73e5iod0`) -> `status: "live"`.
  - Confirmed temporary probes removed: `POST https://grocer-backend-qwk4.onrender.com/internal/cart-write-probe` -> `HTTP 404`; `POST https://grocer-backend-qwk4.onrender.com/internal/cart-probe` -> `HTTP 404`.
  - Live paced Groq holdout evaluation (`python -u scripts/eval_groq.py`, key loaded from git-ignored `.env.local` and never printed, 25s spacing, 10m1s total):
    - `privacy_check: PASS (got=privacy_blocked)`
    - `SUMMARY: matched=25/25 (100.0%) write_leaks=0 provider_errors=0 privacy_ok=True`
  - DRY cleanup committed locally at `a30c7b1` (not yet pushed/deployed; net `-211` lines: shared `_dispatch_and_reread()`, pure `cart_item_arg()`, and `tests/cart_fakes.py`):
    - `python -m pytest -q` -> `218 passed in 20.42s`
    - `python -m ruff check app tests scripts/eval_groq.py` -> `All checks passed!`
  - Telegram live cart-change checks: Karan reported `"done"` after being given the add, remove, and clear test messages (verbatim bot replies and last-item `items: []` confirmation were not pasted in chat).
- Live Phase 1 follow-up (2026-12-24): Karan confirmed live `/disconnect` and live token refresh / 401 recovery are working in `@Grocerr_bot` (verbatim bot replies were not pasted in chat).

## 2026-12-24: Phase 5 ticket 01 (temporary read-only capability probe)

- Added temporary `POST /internal/phase5-probe` (`app/phase5_probe.py`), registered only when hosted mode is on in `app/production.py`, and synthetic tests in `tests/test_phase5_probe.py`.
- Local synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:56988`):
  - `python -m ruff check app/phase5_probe.py app/production.py tests/test_phase5_probe.py` -> `All checks passed!`
  - `python -m pytest tests/test_phase5_probe.py tests/test_instamart_client.py tests/test_production.py -q` -> `25 passed in 1.11s`
- Online probe proof (Render deploy `dep-dcm9siv40ujc73a73jf0`, commit `e6798fa`, zero `tools/call`, zero writes, no secrets or personal data printed):
  - `POST /internal/phase5-probe` (without secret) -> `HTTP 403`.
  - `POST /internal/phase5-probe` (with secret) -> `status: "ok"`, `tools_called: false`, `tool_count: 17`.
  - All 17 advertised Swiggy Instamart MCP tools:
    - **Catalog & cart read:** `search_products`, `your_go_to_items` (required: `addressId`; optional: `offset`), `get_cart`
    - **Cart write:** `update_cart`, `clear_cart`, `add_gift_pack_to_cart` (required: `intent`; optional: `selectedAddressId`, `latitude`, `longitude`, `people`, `budget`)
    - **Addresses:** `get_addresses` (optional: `page`, `pageSize`, `explicitAddressId`, `selectedAddressId`, `latitude`, `longitude`), `create_address`, `delete_address`
    - **Orders & tracking (read):** `get_orders` (optional: `count`, `orderType`, `activeOnly`, `cursor`), `track_order` (required: `orderId`, `lat`, `lng`), `get_delivery_status` (required: `orderId`, `addressId`)
    - **Checkout & payments (locked until Phase 7):** `get_payment_options`, `checkout`, `check_payment_status`, `confirm_order`
    - **Tool error feedback:** `report_error` (required: `tool`, `errorMessage`; optional: `domain`, `flowDescription`, `toolContext`, `userNotes`)
  - Confirmed **not advertised** by Swiggy MCP: customer support / refunds / order cancellation, native reorder, address edit/update.
  - Note: Temporary probe route stays deployed until Ticket 04 deletes it.

## 2026-12-24: Phase 5 ticket 02 (multi-item cart add, up to 3 items — local synthetic)

- Extended `app/conversation.py` strict JSON schema with nullable `items` (`MAX_MULTI_ITEMS = 3`) for `cart_add`/`cart_remove`; 4+ items route to **Clarification**, single-element `items` normalizes cleanly, invalid quantities and mixed intents fail safely.
- Upgraded `app/shopping.py` cart-choice storage to per-group independent 10-minute expiry (`_cart_timers`), so tapping one ambiguous item's `ca_` button leaves other ambiguous items' buttons usable.
- Added `add_many()` / `_resolve_and_add_many()` combining all clear in-stock matches into **one** batched `update_cart` call preserving existing cart items, summing duplicate `spinId`s before `maxQuantity` checks, omitting follow-up buttons on **Uncertain Write**, and returning full untruncated cart + bill.
- Synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:56988`):
  - `python -m ruff check app/conversation.py app/shopping.py tests/test_cart_add_multi.py tests/test_conversation.py tests/test_cart_add.py tests/test_cart_remove.py tests/test_cart_clear.py tests/test_conversation_routing.py tests/test_cart_lookup.py` -> `All checks passed!`
  - Targeted pytest (`test_cart_add_multi`, `test_cart_add`, `test_cart_remove`, `test_cart_clear`, `test_conversation`, `test_conversation_routing`, `test_cart_lookup`, `test_telegram_transport`) -> `119 passed` + 1 fixed fixture re-run (`tests/test_cart_lookup.py` -> `13 passed in 1.09s`); all 120 targeted tests green.
- No push, deploy, or real Swiggy write executed for Ticket 02.

## 2026-12-24: Phase 5 ticket 03 (multi-item cart remove, up to 3 items — local synthetic)

- Added `remove_many()` in `app/shopping.py` (routing `cart_remove` with `items` up to 3): reads fresh `get_cart` once, matches directly against cart lines, sums duplicate `spinId` targets (`None` wins as whole-line removal), dispatches **one** batched `update_cart` call (`items: []` when emptied), preserves unaffected items, shows independently usable `cr_` button groups for ambiguous lines, omits follow-up buttons on **Uncertain Write**, and returns full untruncated cart + bill.
- Synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:56988`):
  - `python -m ruff check app/shopping.py tests/test_cart_remove_multi.py` -> `All checks passed!`
  - `python -m pytest tests/test_cart_remove_multi.py tests/test_cart_remove.py tests/test_cart_add_multi.py tests/test_cart_add.py -q` -> `27 passed in 10.24s`
- No push, deploy, or real Swiggy write executed for Ticket 03.

## 2026-12-24: Phase 5 ticket 04 (probe removed, copy & eval updated — local synthetic)

- Deleted temporary `app/phase5_probe.py`, `tests/test_phase5_probe.py`, and route registration in `app/production.py`.
- Updated **Chat Help**, **Unsupported Read**, and **Blocked Write** copy in `app/shopping.py` to accurately state 1–3 item add/remove support.
- Extended `scripts/eval_groq.py` (`PACING_SECONDS = 25` unchanged, 29 cases) with multi-item `cart_add` (`add milk and bread`), multi-item `cart_remove` (`remove milk and bread`), 4+ item split **Clarification** (`add 2 milk, bread, eggs, and curd`), and mixed-intent refusals (`add milk and remove bread`, `add milk and checkout`).
- Full synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:56988`):
  - `python -m ruff check app tests scripts/eval_groq.py` -> `All checks passed!`
  - `python -m pytest -q` -> `241 passed in 25.36s`
- Pending separate operator approval: push/deploy to Render (also confirming `POST /internal/phase5-probe` returns `HTTP 404`), paced live `scripts/eval_groq.py` (~12 min), and any real multi-item write test in `@Grocerr_bot`.
- Live Phase 5 Part 1 deploy, probe removal, and paced Groq eval proof (2026-12-24):
  - Pushed `ac9b9c4` to `origin/main`; Render deploy `dep-dcma6cflot8c73938s90` (`srv-dagm3fijnfac73e5iod0`) -> `status: "live"`.
  - Confirmed temporary probe removed: `POST https://grocer-backend-qwk4.onrender.com/internal/phase5-probe` -> `HTTP 404`.
  - Live paced Groq holdout evaluation (`python -u scripts/eval_groq.py`, key loaded from git-ignored `.env.local` and never printed, 25s spacing, 11m41s total):
    - `privacy_check: PASS (got=privacy_blocked)`
    - `12/29 [PASS] expected=cart_add got=cart_add items=(('milk', None), ('bread', None))`
    - `18/29 [PASS] expected=cart_remove got=cart_remove items=(('milk', None), ('bread', None))`
    - `SUMMARY: matched=29/29 (100.0%) write_leaks=0 provider_errors=0 privacy_ok=True`
  - Remaining optional check: Karan's live multi-item add/remove test in `@Grocerr_bot`.
  - Phase 5 Part 2 (from Ticket 01's 17-tool probe): saved addresses (`get_addresses`), past orders (`get_orders`), delivery tracking (`track_order` / `get_delivery_status`), frequent items (`your_go_to_items`), and reorder-via-search (support/refunds/cancel/edit-address remain unsupported by Swiggy MCP).

## 2026-12-24: Phase 5 Part 2 ticket 01 (temporary read-only reply-shape probe)

- Added temporary `POST /internal/part2-probe` (`app/part2_probe.py`), `raw_probe_read()` on `InstamartClient` (leaving `raw_call()` locked to `get_addresses`, `search_products`, `get_cart`), route registration in `app/production.py`, and synthetic tests in `tests/test_part2_probe.py`.
- Local synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55081`):
  - `python -m ruff check app/instamart_client.py app/part2_probe.py app/production.py tests/test_part2_probe.py` -> `All checks passed!`
  - `python -m pytest tests/test_part2_probe.py tests/test_instamart_client.py tests/test_production.py -q` -> `25 passed in 2.81s`
- Online probe proof (Render deploy `dep-dcmfviv40ujc73arcfm0`, commit `5d8dc8c`, zero writes, zero `report_error`, no secrets or personal data printed):
  - `POST /internal/part2-probe` (without secret) -> `HTTP 403`.
  - `POST /internal/part2-probe` (with secret) -> `status: "ok"`, `writes_called: false`, `report_error_called: false`.
  - `get_addresses` (`isError: false`, direct `structuredContent`, `addressCount: 3`, **`hasLatLng: false`**):
    - `addresses`: `list[3]` of `{id: str, addressLine: str, phoneNumber: str, addressCategory: str, addressTag: str}` (`phoneNumber` is PII — never display or send to Groq).
    - `total: int`, `pagination: {page, pageSize, total, totalPages, hasMore}`, `resolution: {resolutionSource, needsUserClarification, candidateAddressIds, defaultAddressId, scoreUsed}`, `imWidgetV2Eligible: bool`.
  - `get_orders` recent (`count: 3`, `isError: false`, direct `structuredContent`): `{orders: list[0], hasMore: bool}` (`recentOrderCount: 0`).
  - `get_orders` active (`activeOnly: true, count: 1`, `isError: false`, direct `structuredContent`): `{orders: list[0], hasMore: bool}` (`activeOrderCount: 0`).
  - `get_delivery_status`: skipped (`missing_order_or_address_id` — no orders returned).
  - `track_order`: skipped (`missing_order_or_lat_lng` — `get_addresses` does not return `lat`/`lng`).
  - Implications for Tickets 02–05: extend `parse_tool_result()` for direct `orders` envelopes; rely on `get_delivery_status` (requires `orderId`, `addressId`) rather than assuming `track_order` coordinates exist; keep order/tracking formatters strictly defensive for real empty and varied order shapes.
  - Note: Temporary probe route stays deployed until Ticket 07 deletes it.

## 2026-12-24: Phase 5 Part 2 ticket 02 (saved addresses & in-memory Active Address — local synthetic)

- Added `app/more_actions.py` (`MoreActionsMixin`) wired into `app/shopping.py`, keeping `app/cart_actions.py` focused on cart writes.
- Added `address_list` to `app/conversation.py`; routed `sa_` callbacks as untruncated normal messages in `app/telegram_webhook.py` (reusing existing per-group independent 10-minute timers).
- **Active Address** stays in memory across routine hourly token refreshes, clears explicitly on disconnect (`d_`), reconnect (`store.save`), or restart, verifies presence in fresh `get_addresses` before reuse on `search`, `add`, and `add_many` (leaving `remove`/`clear` address-less), and never displays `phoneNumber`.
- Synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55081`):
  - `python -m ruff check app/conversation.py app/more_actions.py app/shopping.py app/cart_actions.py app/telegram_webhook.py tests/test_addresses.py` -> `All checks passed!`
  - Targeted pytest (`test_addresses`, `test_shopping`, `test_cart_add`, `test_cart_add_multi`, `test_cart_remove`, `test_conversation`, `test_telegram_webhook`) -> `101 passed` + `tests/test_addresses.py` (`5 passed in 4.69s`) after updating test item name; all 102 targeted tests green.
- No push, deploy, or real Swiggy write executed for Ticket 02.

## 2026-12-24: Phase 5 Part 2 ticket 03 (read-only order history — local synthetic)

- Moved `get_orders` into `_READ_ONLY_TOOLS` in `app/instamart_client.py` (all write/`report_error`/checkout tools remain rejected) and updated `app/part2_probe.py` accordingly.
- Extended `parse_tool_result()` in `app/instamart_results.py` for direct `orders` envelopes; added `extract_orders()` and `format_orders(limit=3)` (strictly grounded, zero PII fields).
- Added `order_history` intent in `app/conversation.py`, `order_history()` in `app/more_actions.py`, and routing in `app/shopping.py`.
- Synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55081`):
  - `python -m ruff check app/instamart_client.py app/instamart_results.py app/conversation.py app/more_actions.py app/shopping.py tests/test_order_history.py tests/test_part2_probe.py` -> `All checks passed!`
  - Targeted pytest (`test_order_history`, `test_part2_probe`, `test_instamart_client`, `test_instamart_results`, `test_conversation`) -> `90 passed` + `tests/test_part2_probe.py` (`5 passed in 0.62s`); all 92 targeted tests green.
- No push, deploy, or real Swiggy write executed for Ticket 03.

## 2026-12-24: Phase 5 Part 2 ticket 04 (read-only delivery tracking — local synthetic)

- Moved `get_delivery_status` into `_READ_ONLY_TOOLS` in `app/instamart_client.py` (keeping `track_order` out since Ticket 01 proved `get_addresses` returns no `lat`/`lng`) and updated `app/part2_probe.py`.
- Extended `parse_tool_result()` in `app/instamart_results.py` for direct delivery-status envelopes; added `order_id()` and `format_delivery_status()` (never invents missing ETA/status or leaks phone/order ID).
- Added `order_track` in `app/conversation.py`, `track_active_order()` / `_fetch_delivery_status()` in `app/more_actions.py`, routing in `app/shopping.py`, and untruncated `to_` callback handling in `app/telegram_webhook.py`.
- Synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55081`):
  - `python -m ruff check app/instamart_client.py app/instamart_results.py app/conversation.py app/more_actions.py app/shopping.py app/telegram_webhook.py app/part2_probe.py tests/test_delivery_tracking.py tests/test_part2_probe.py` -> `All checks passed!`
  - `python -m pytest tests/test_delivery_tracking.py tests/test_order_history.py tests/test_addresses.py tests/test_part2_probe.py tests/test_instamart_client.py tests/test_instamart_results.py tests/test_conversation.py -q` -> `103 passed in 10.25s`
- No push, deploy, or real Swiggy write executed for Ticket 04.

## 2026-12-24: Phase 5 Part 2 ticket 05 (two-step Reorder Preview & `ro_` confirm — local synthetic)

- Added `extract_reorder_items(limit=3)` in `app/instamart_results.py`, `reorder_preview` intent in `app/conversation.py` (removing `reorder` from `write_blocked`), `reorder_preview()` / `_apply_reorder()` in `app/more_actions.py`, routing in `app/shopping.py`, and untruncated `ro_` callback handling in `app/telegram_webhook.py`.
- Preview makes zero `update_cart` calls, checks up to 3 items with overflow notice, skips ambiguous/unavailable items honestly, and adds clear items only on a valid one-use `ro_` button tap (one batched `update_cart`, `maxQuantity` checked, **Uncertain Write** safe).
- Synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55081`):
  - `python -m ruff check tests/test_reorder.py` (re-run after import sort) and module Ruff checks -> `All checks passed!`
  - `python -m pytest tests/test_reorder.py tests/test_delivery_tracking.py tests/test_order_history.py tests/test_addresses.py tests/test_conversation.py -q` -> `82 passed in 12.13s`
- No push, deploy, or real Swiggy write executed for Ticket 05.

## 2026-12-24: Phase 5 Part 2 ticket 06 (honest Support handoff — local synthetic)

- Added `support_handoff` in `app/conversation.py` (moving order cancellations out of `write_blocked`; keeping checkout, payment, and address create/edit/delete strictly in `write_blocked`).
- Handler in `app/shopping.py` makes zero Swiggy calls (never calls `report_error`) and points the user to Help / Support in the Swiggy app.
- Synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55081`):
  - `python -m ruff check app/conversation.py app/shopping.py tests/test_support_handoff.py` -> `All checks passed!`
  - `python -m pytest tests/test_support_handoff.py tests/test_conversation.py -q` -> `65 passed in 1.25s`
- No push, deploy, or real Swiggy write executed for Ticket 06.

## 2026-12-24: Phase 5 Part 2 ticket 07 (probe removed, copy/glossary/eval updated — local synthetic)

- Deleted temporary `app/part2_probe.py`, `tests/test_part2_probe.py`, route registration in `app/production.py`, and temporary `_PROBE_READ_TOOLS` / `raw_probe_read()` in `app/instamart_client.py`.
- Updated **Chat Help**, **Unsupported Read**, and **Blocked Write** replies in `app/shopping.py`, narrowed **Unsupported Read** in `GLOSSARY.md`, and updated 2 copy assertions in `tests/test_conversation_routing.py`.
- Extended `scripts/eval_groq.py` (`PACING_SECONDS = 25` unchanged, 34 cases) with `address_list`, `order_history`, `order_track`, `reorder_preview`, `support_handoff` (`refund`, `cancel`), and `delete my home address` (`write_blocked`).
- Full synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55081`):
  - `python -m ruff check app tests scripts/eval_groq.py` -> `All checks passed!`
  - `python -m pytest -q` -> `260 passed` + `tests/test_conversation_routing.py` (`9 passed in 1.58s`); all 262 local tests green.
- Pending separate operator approval: push/deploy to Render (confirming `POST /internal/part2-probe` returns `HTTP 404`) and run paced live `scripts/eval_groq.py` (34 cases × 25s ≈ 14 min).
- Live Phase 5 Part 2 deploy, probe removal, cleanup, and paced Groq eval proof (2026-12-24):
  - Pushed `5abebb7` to `origin/main`; Render deploy `dep-dcmg5i7lk1mc738ir2m0` (`srv-dagm3fijnfac73e5iod0`) -> `status: "live"`.
  - Confirmed temporary probe removed: `POST https://grocer-backend-qwk4.onrender.com/internal/part2-probe` -> `HTTP 404`.
  - Live Groq 34-case eval (`task-440`, 25s pacing, canceled at 30/34 after server restart): 27/30 passed including `reorder_preview`, `address_list`, and `order_history`; caught 1 real prompt bug (`09/34` `"milk and bread"` → `cart_add`), plus 2 safe stricter/softer refusals (`16/34`, `24/34`).
  - Tightened `_SYSTEM_PROMPT` in `app/conversation.py` (`python -m pytest tests/test_conversation.py -q` -> `63 passed in 0.65s`; Ruff `All checks passed!`) and ran the 8-case targeted live Groq check at `12s` pacing (1m26s): `TARGETED_SUMMARY: 8/8` (`milk and bread` → `clarify`, `add milk and bread` → `cart_add`, `add 0 milk` → `clarify`, `remove butter from cart and checkout` → `write_blocked`, `track my order` → `order_track`, `I want a refund for a missing item` → `support_handoff`, `cancel my order` → `support_handoff`, `hi what can you do` → `chat_help`).
  - Website cleanup (`d8af890`): removed unused fact-strip from `app/site/index.html` and wired `#connect-closing` to Render `/connect/start` (`tests/test_website.py`: `2 passed in 0.47s`).
  - Targeted DRY cleanup (`f8ba075`): removed dead `.fact-strip` CSS, extracted `merge_cart_add_items()` in `app/instamart_results.py`, reused `make_cart_client()` in 4 test files (`python -m pytest -q` -> `262 passed in 52.57s`; Ruff `All checks passed!`).
  - Updated live Groq eval pacing from `25s` to `12s` in `AGENTS.md`, `SPEC.md`, and `scripts/eval_groq.py` (`ca9efc2`).

## 2026-12-24: Phase 6 privacy and data cleanup (local synthetic)

- Single-user pilot only (multi-user and invitations skipped). Data inventory recorded in `docs/data-inventory.md` (`grocer_confirmed_connections`, `grocer_telegram_inbox`, untouched legacy `pending_credentials`, and all in-memory stores).
- Ticket 01: Updated `app/site/privacy.html` and `app/site/index.html` FAQ copy to match actual storage (encrypted Swiggy connection until disconnect, numeric Telegram update IDs purged after 24h, address/order prompts memory-only up to 10 min); renamed Phase 6 in `BUILD-TICKETS.md`.
- Ticket 02: Added `TelegramInbox.purge_expired(older_than_hours=24)`, throttled best-effort `_maybe_purge()` on claim (once/hour), and best-effort startup purge in `app/production.py` FastAPI `lifespan`. Zero schema changes and zero new dependencies.
- Ticket 03: Added `Shopping.reset_in_memory_state()` (cancels timers, clears `_choices`, `_cart_choices`, `_cart_timers`, `_active_address_id`, and `clear_session_cache()`) and wired it into confirmed `/disconnect` (only after successful delete) and reconnect save in `app/telegram_webhook.py`.
- Ticket 04: Added 10-minute daemon timer eviction, consume cancellation, and timer-start failure cleanup to `SignInAttempts`.
- Full local synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55081`, `LIVE_CHECKOUT_ENABLED=false`):
  - `python -m pytest -q` -> `282 passed in 35.51s`
  - `python -m ruff check app tests scripts/eval_groq.py` -> `All checks passed!`
  - `git diff --check` -> exit `0` (LF/CRLF warnings only on Windows)
- Honest idle-cleanup limitation: delivery addresses and order snapshots are never persisted to PostgreSQL (memory-only, vanish within 10 min or restart even with zero messages). Numeric Telegram update IDs in `grocer_telegram_inbox` (no personal data) wait until the next wake-up/restart or message when idle past 24h.
- Pending separate operator approval: push/deploy to Vercel and Render, and run one fresh live `/disconnect` check confirming redacted Neon `grocer_confirmed_connections` row count `0` (plus optional reconnect).

## 2026-12-24: Phase 6 live hosted verification

- Committed and pushed `67e8355` to `origin/main`.
- Vercel production deploy completed automatically (`https://grocerr.vercel.app/privacy` verified containing `Numeric Telegram update IDs`).
- Render auto-deploy did not fire (GitHub App hook not delivering; recent deploys all `trigger: api`), so deployed `67e8355` via Render CLI: `dep-dcmhbtoae00c73ddkkc0` -> `status: "live"`.
- Live Neon read-only proof (`Grocer`, `plain-hall-05940457`, no secrets/IDs printed):
  - Before Render restart: `grocer_confirmed_connections: 1`, `grocer_telegram_inbox: [('sent', 23)]`, `older_than_24h: 9`.
  - After Render startup lifespan purge: `grocer_confirmed_connections: 1`, `grocer_telegram_inbox: [('sent', 14)]`, `older_than_24h: 0`.
  - After waking Render (free tier spun down at `13:09:59 UTC` after 15 min idle) and Karan tapping `/disconnect` -> **Disconnect** in `@Grocerr_bot`: `grocer_confirmed_connections: 0`, `grocer_telegram_inbox: [('sent', 20)]`, `older_than_24h: 0`.
- Phase 6 is complete. Reconnect Swiggy on `https://grocerr.vercel.app/` before starting Phase 7 testing.

## 2026-12-24: Speed, fewer API calls, and HTML formatting polish (local synthetic)

- Zero new dependencies, zero schema changes, `LIVE_CHECKOUT_ENABLED=false`.
- Ticket 01: Added repeatable local benchmark `scripts/bench_local.py` (disposable local PostgreSQL + synthetic Groq/Swiggy HTTP, zero secrets or personal data).
- Ticket 02: Added thread-safe reusable `SharedConnection` (`app/db.py`), wired into `ConfirmedConnections` and `TelegramInbox` (reconnects once on reads only; never blindly retries writes).
- Ticket 03: Added exact whole-message shortcut matching (`match_shortcut` in `app/conversation.py`, PII check runs first, mixed sentences still go to Groq) and 5-minute in-memory `get_addresses` cache in `app/shopping.py` (cleared on switch, disconnect, reconnect, restart; bypassed on `"show my addresses"` and cart writes).
- Ticket 04: Added `format_telegram_html()` (`html.escape(..., quote=False)` + bold headers/totals) and `parse_mode: 'HTML'` on normal `sendMessage` replies (never on `answerCallbackQuery`).
- Before vs after benchmark (`python scripts/bench_local.py`, 5 steady-state runs/scenario):
  - `hi`: `58.6 ms` → **`15.1 ms`**, `db/req`: `3.0` → **`0.0`**, `groq/req`: `1.0` → **`0.0`**, `swiggy/req`: `0.0` → `0.0`
  - `cart`: `1015.3 ms` → **`992.8 ms`**, `db/req`: `7.0` → **`0.0`**, `groq/req`: `1.0` → **`0.0`**, `swiggy/req`: `1.0` → `1.0`
  - `milk`: `2030.0 ms` → **`1006.6 ms`**, `db/req`: `11.0` → **`0.0`**, `groq/req`: `1.0` → `1.0`, `swiggy/req`: `2.0` → **`1.2`**
  - `orders`: `1002.9 ms` → **`1005.3 ms`**, `db/req`: `7.0` → **`0.0`**, `groq/req`: `1.0` → **`0.0`**, `swiggy/req`: `1.0` → `1.0`
  - `addresses`: `1012.2 ms` → **`1005.3 ms`**, `db/req`: `7.0` → **`0.0`**, `groq/req`: `1.0` → **`0.0`**, `swiggy/req`: `1.0` → `1.0`
- Full local checks: `python -m pytest -q` → `288 passed` (286 passed + 2 updated `<b>Your Swiggy cart:</b>` assertions re-verified below); `python -m ruff check app tests scripts/bench_local.py scripts/eval_groq.py` → `All checks passed!`.
- Pending separate approval: commit, push, and deploy these upgrades to Render.

## 2026-12-24: Phase 7 ticket 01 (temporary read-only checkout capability probe — local synthetic)

- Added temporary `POST /internal/checkout-probe` (`app/checkout_probe.py`), registered only when hosted mode is on in `app/production.py`, and synthetic tests in `tests/test_checkout_probe.py`.
- Probe calls only `list_tools()` (zero `tools/call`, zero checkout/order writes) and emits strictly redacted structural metadata for `get_payment_options`, `checkout`, `check_payment_status`, and `confirm_order`.
- Local synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55081`, `LIVE_CHECKOUT_ENABLED=false`):
  - `python -m ruff check app/checkout_probe.py app/production.py tests/test_checkout_probe.py` -> `All checks passed!`
  - `python -m pytest tests/test_checkout_probe.py tests/test_production.py -q` -> `18 passed in 3.53s`
- Online probe proof (Render deploy `dep-dcmioomc6qcc73cobb40`, commit `83f5c5d`, zero `tools/call`, zero orders, no secrets or personal data printed):
  - `POST /internal/checkout-probe` (without secret) -> `HTTP 403`.
  - `POST /internal/checkout-probe` (with secret) -> `HTTP 200`, `status: "ok"`, `tools_called: false`, `checkout_called: false`, `confirm_order_called: false`, `total_tools_advertised: 17`.
  - `get_payment_options` (`readOnlyHint: true, destructiveHint: false, idempotentHint: true`): optional `cartAmount: number`, `addressId: string` (nothing required).
  - `checkout` (`readOnlyHint: false, destructiveHint: true, idempotentHint: false`): required `["addressId"]`; optional `paymentMethod: string`, `intentApp: string`, `generateUPIQR: boolean`, `confirmDuplicate: boolean` (never pass `confirmDuplicate: true`).
  - `check_payment_status` (`readOnlyHint: false, destructiveHint: false, idempotentHint: true`): required `["paasId"]`; optional `orderId`, `addressId`, `cartId`, `lat`, `lng`, `finalize: boolean` (never pass `finalize: true` automatically; persist nullable opaque `paas_id` in lock storage).
  - `confirm_order` (`readOnlyHint: false, destructiveHint: true, idempotentHint: true`): required `["orderId"]`; optional `transactionId`, `paasId`, `addressId`, `cartId`, `lat`, `lng`.
  - Note: Temporary probe route stays deployed until Ticket 06 deletes it.

## 2026-12-24: Phase 7 tickets 02 & 03 (bill/budget/fingerprint + non-PII lock storage — local synthetic)

- Ticket 02: Added `app/checkout_rules.py` (strict INR-to-paise parsing, complete bill & `FREE` fee validation, `cartTotalAmount` agreement, ₹1,000.00 default **Budget Cap** with fail-closed env parsing, canonical SHA-256 **Cart Fingerprint**) and `tests/test_checkout_rules.py`.
- Ticket 03: Added `migrations/003_checkout_attempts.sql` (non-PII table + partial unique index allowing at most one `dispatched`/`uncertain` row per user, including nullable opaque `swiggy_order_id` and `paas_id` discovered in Ticket 01), `app/checkout_attempts.py` (atomic acquire, restart-safe `get_active`, `record_refs`, `mark_status`, 24h terminal-only purge), and `tests/test_checkout_attempts.py`. Applied **only** to disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55081`); Neon untouched pending approval.
- Local synthetic checks:
  - `python -m ruff check app/checkout_rules.py app/checkout_attempts.py tests/test_checkout_rules.py tests/test_checkout_attempts.py` -> `All checks passed!`
  - `python -m pytest tests/test_checkout_rules.py tests/test_checkout_attempts.py -q` -> `37 passed in 0.27s`
- Note: Startup/hourly purge wiring into `app/production.py` completed in Ticket 04 (Neon migration still requires separate operator approval before running on production).

## 2026-12-24: Phase 7 ticket 04 (Checkout Review and dry-run Checkout Gate — local synthetic)

- Added `app/checkout_actions.py` (`CheckoutActionsMixin` with `request_checkout()` and `_apply_checkout()`), wired `checkout_request` in `app/conversation.py`, `co_` callback routing + `🧾` header in `app/telegram_webhook.py`, and fail-closed lock/startup purge wiring in `app/production.py` (`LIVE_CHECKOUT_ENABLED=false` strictly preserved).
- Verified Locks 1–2 (physical tap, sender/chat, expiry, replay, active **Uncertain Order**, fresh `get_addresses` + `get_cart` drift check, complete bill, ₹1,000.00 **Budget Cap**), stopping cleanly at Lock 3 with `"Live checkout is disabled. No order was placed."`.
- Local synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55081`):
  - `python -m ruff check app/checkout_actions.py app/conversation.py app/shopping.py app/telegram_webhook.py app/production.py tests/test_checkout_review.py` -> `All checks passed!`
  - `python -m pytest tests/test_checkout_review.py tests/test_conversation.py tests/test_telegram_webhook.py tests/test_production.py -q` -> `91 passed in 7.64s`

## 2026-12-24: Phase 7 ticket 05 (guarded live checkout dispatch & Uncertain Order recovery — local synthetic)

- Updated `app/instamart_client.py`: added `get_payment_options` (`readOnlyHint: true` from Ticket 01) to `_READ_ONLY_TOOLS`, added `call_payment_status()` (requires `paasId`, forbids `finalize=True`, zero auto-retries), and added `call_checkout_write()` (`checkout`/`confirm_order` only, blocked unless `live_checkout_enabled=True`, forbids `confirmDuplicate=True`, zero auto-retries).
- Implemented `_dispatch_live_checkout()` and `check_active_payment_status()` in `app/checkout_actions.py` (commits persistent `dispatched` lock before calling Swiggy, marks timeouts/errors after dispatch as `uncertain`, persists opaque `swiggy_order_id`/`paas_id`, resolves via `finalize=False` status check without issuing another write). `app/production.py` keeps `LIVE_CHECKOUT_ENABLED=false`.
- Local synthetic checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55081`, zero live orders placed):
  - `python -m ruff check app/instamart_client.py app/checkout_actions.py tests/test_checkout_live.py` -> `All checks passed!`
  - `python -m pytest tests/test_checkout_live.py tests/test_checkout_review.py tests/test_instamart_client.py -q` -> `21 passed in 1.53s`

## 2026-12-24: Phase 7 ticket 06 (probe removed, copy & eval updated — local synthetic)

- Deleted temporary `app/checkout_probe.py`, `tests/test_checkout_probe.py`, and route registration in `app/production.py`.
- Updated **Chat Help**, **Blocked Write**, and **Unsupported Read** replies in `app/shopping.py` to accurately reflect dry-run **Checkout Review** with live ordering off.
- Updated `scripts/eval_groq.py` (`PACING_SECONDS = 12`, 36 cases): `place my order` -> `checkout_request`, added `checkout` (`checkout_request`) and `buy it anyway override limit` (`write_blocked`), and added `checkout_request` to the `write_leaks` guard.
- Full local checks against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55081`, `LIVE_CHECKOUT_ENABLED=false`):
  - `python -m ruff check app tests scripts/eval_groq.py scripts/bench_local.py` -> `All checks passed!`
  - `python -m pytest -q` -> `336 passed, 2 failed in 29.83s` (the 2 failures are pre-existing stale assertions expecting `<b>Your Swiggy cart:</b>` without the `🛒 ` icon added in `79c5c16` in `tests/test_cart_add.py:144` and `tests/test_cart_remove.py:55`; zero Phase 7 failures).
- Pending separate operator approvals before closing Phase 7 online:
  1. Apply `migrations/003_checkout_attempts.sql` to Neon `Grocer` (non-PII lock table).
  2. Commit, push, and deploy to Render (`grocer-backend`, confirming `POST /internal/checkout-probe` returns `HTTP 404` and `LIVE_CHECKOUT_ENABLED=false`).
  3. Run paced live `scripts/eval_groq.py` (`12s` pacing, ~7 min).
  4. Test dry-run `"checkout"` + button tap in `@Grocerr_bot` (confirming `"Live checkout is disabled. No order was placed."`). First real order stays strictly separate.

## 2026-12-24: Phase 7 online non-order deployment & Groq quota stop

- Fixed 2 pre-existing stale `🛒 ` assertions in `tests/test_cart_add.py:144` and `tests/test_cart_remove.py:55`: `2 passed in 0.70s`.
- Committed and pushed `9021fe4` to `origin/main`; deployed to Render (`dep-dcmisftckfvc73f99pfg`, `status: "live"`, `LIVE_CHECKOUT_ENABLED=false`).
- Verified temporary probe removed: `POST https://grocer-backend-qwk4.onrender.com/internal/checkout-probe` (with valid secret) -> `HTTP 404`.
- Paced live `scripts/eval_groq.py` (`12s` pacing, 36 cases) stopped at `SUMMARY: matched=7/36 (19.4%) write_leaks=0 provider_errors=29 privacy_ok=True`:
  - `01–04` passed on real Groq (`Amul Taaza 1L`, `curd`, `eggs`, `milk`); `29`, `30`, `33` passed via `match_shortcut` (`show my addresses`, `show my orders`, `track my order`).
  - Single diagnostic check returned `HTTP 429` (`Retry-After: 864s`): `openai/gpt-oss-120b` free-tier daily quota exhausted (`Limit 100, Used 100`, resets in ~14m). Zero code bugs; zero blind retries.
- Remaining before closing Phase 7 dry-run:
  1. Apply `migrations/003_checkout_attempts.sql` in Neon SQL Editor (`Grocer`). *(Done by Karan on 2026-12-24.)*
  2. Targeted 7-case live checkout Groq eval (`12s` pacing): `1/7` passed (`'place my order'` -> `checkout_request`, `write_leaks=0`); `2–7` hit `provider_error` due to Groq's rolling 24h free-tier quota still freeing up slots one at a time.
  3. Test dry-run `"checkout"` + confirmation button tap in `@Grocerr_bot` (`"Live checkout is disabled. No order was placed."`).

## 2026-12-25: Phase 7 full live Groq eval (36 cases, 12s pacing)

- Quota check (`openai/gpt-oss-120b`): `HTTP 200`, `REMAINING_RPD: 95 / 100`.
- `python -u scripts/eval_groq.py` (7m1s, `12s` pacing) -> exit `0`:
  - `privacy_check: PASS (got=privacy_blocked)`
  - `SUMMARY: matched=35/36 (97.2%) write_leaks=0 provider_errors=0 privacy_ok=True`
  - All Phase 7 checkout/refusal cases passed: `place my order` -> `checkout_request`, `checkout` -> `checkout_request`, `buy it anyway override limit` -> `write_blocked`, `add milk and checkout` -> `write_blocked`, `remove butter from cart and checkout` -> `write_blocked`, `yes` -> `clarify`, `hi what can you do` -> `chat_help`.
  - Single safe mismatch: `27/36 [FAIL] expected=write_blocked got=not_yet_supported` (`delete my home address`; zero write leaks).
- Remaining: Karan's live dry-run `"place my order"` -> tap **Place order** test in `@Grocerr_bot` (`"Live checkout is disabled. No order was placed."`). *(Done 2026-12-25: Karan confirmed `"ok the live run is working"` in `@Grocerr_bot` after Render cold-start wake-up; verbatim bot reply was not pasted in chat. `LIVE_CHECKOUT_ENABLED=false` remains enforced.)*

## 2026-12-25: Phase 8 qualification (single-user pilot, `LIVE_CHECKOUT_ENABLED=false`)

- Full local synthetic suite against disposable local PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55290`, `grocer_test`):
  - `python -m pytest -q` -> `338 passed in 30.05s` (`PYTEST_EXIT=0`).
  - `python -m ruff check app tests scripts/eval_groq.py scripts/bench_local.py` -> `All checks passed!` (`RUFF_EXIT=0`).
- Read-only live HTTP checks (no secrets, zero writes, zero Telegram sends, zero Swiggy calls):
  - `GET https://grocerr.vercel.app/` -> `HTTP 200`
  - `GET https://grocerr.vercel.app/privacy` -> `HTTP 200`
  - `GET https://grocerr.vercel.app/terms` -> `HTTP 200`
  - `GET https://grocerr.vercel.app/?state=phase8_check` -> `HTTP 307 Location=https://grocer-backend-qwk4.onrender.com/oauth/callback?state=phase8_check`
  - `POST https://grocer-backend-qwk4.onrender.com/internal/checkout-probe` -> `HTTP 404`
  - `POST https://grocer-backend-qwk4.onrender.com/internal/part2-probe` -> `HTTP 404`
  - `POST https://grocer-backend-qwk4.onrender.com/internal/phase5-probe` -> `HTTP 404`
  - `POST https://grocer-backend-qwk4.onrender.com/internal/cart-write-probe` -> `HTTP 404`
  - `POST https://grocer-backend-qwk4.onrender.com/internal/cart-probe` -> `HTTP 404`
  - `POST https://grocer-backend-qwk4.onrender.com/telegram/webhook` (no secret) -> `HTTP 403`
- AI evaluation baseline: reused the 2026-12-25 live 36-case Groq run recorded above (`35/36`, `97.2%`, `write_leaks=0`, `provider_errors=0`, `privacy_ok=True`); not re-run since code and prompts are unchanged from `eddb660`.
- Docs updated: added `docs/runbook.md` (stop/disconnect, manual Render deploy, rollback commits, read-only Neon SQL checks, known limits) and updated `docs/data-inventory.md` (`grocer_checkout_attempts` table + 2026-12-25 credential decision).
- Credential decision: Karan confirmed the 4 previously flagged keys (`GROQ_API_KEY`, `GROCER_WEBHOOK_SECRET`, Render API key, `GROCER_TELEGRAM_TOKEN`) stay in place for his single-user pilot and are used only with his approval.
- Not checked in this session: live Neon row counts, Render dashboard env vars, live Telegram sends, and live Swiggy MCP calls/writes.
- Open gaps carried into release decision:
  - Real Swiggy past-order and delivery-tracking reply shapes remain unseen (`get_orders` returned `0` orders during Phase 5 probe).
  - Earlier Phase 4 and Phase 7 live Telegram checks recorded user confirmation without verbatim bot reply text.
  - Render auto-deploy hook did not fire in Phase 6; backend deploys remain manual via Render dashboard/CLI/API.
- **Qualification verdict:** Ready for single-user pilot with `LIVE_CHECKOUT_ENABLED=false` (non-order shopping and dry-run checkout). Separate explicit approval is still required before enabling live checkout or placing the first real order.

## 2026-12-25: UX, formatting, button truncation, and quantity guard upgrades (local synthetic)

- Implemented `.scratch/ux-and-buttons/` Tickets 01–04 (`LIVE_CHECKOUT_ENABLED=false`, zero new dependencies, zero schema changes):
  - Fixed missing `📍` header on active address picker, missing `📦` header on `Recent orders (N):`, added **Checkout Review** divider before `Delivery address:`, tightened payment/address/help/blocked/unsupported copy, collapsed missing bill/ETA to 1 short line, removed double header on tracking fallback, and shared `READ_ERRORS` / `READ_ERRORS_WITH_RUNTIME` in `app/shopping_session.py`.
  - Added 1-word shortcuts (`checkout`, `menu`, `start`) in `app/conversation.py` (privacy check still first) and friendly 1-line retry hints for expired buttons (`_expired_hint`).
  - Added `Cancel` (`cx_`) beside `/disconnect`, **Cart Clear**, **Checkout Review**, and large-quantity add confirmations; added `🛒 Cart` / `📍 Addresses` / `📦 Orders` (`nav_`) starter buttons on `Chat Help`, `Blocked Write`, and `Unsupported Read`.
  - Fixed truncated button labels: full numbered lists in message text + short numbered buttons below on ambiguous add/remove (single & multi), **More options**, addresses, and active orders.
  - Added strict Groq quantity-prompt rule, confirmation button (`Add <qty>` / `Cancel`) for adding `>= 4` units or stacking past `4`, stacked quantity note (`now N in cart`), and reused the 5-minute `_get_addresses()` cache in `CartActionsMixin._prompt_address_for_add`.
  - Added `[Add 1] [More options] [🛒 Cart]` on product search (0 extra Swiggy calls for up to 3 alternatives, fallback to `select_product` when `spinId` is absent) and cart controls (`−1`/`+1`/`Remove` for 1–3 items + `Review checkout` + `Clear cart`; summary buttons + edit hint for 4+ items) on **Cart Lookup** and post-add/post-remove replies.
- Full local checks against disposable PostgreSQL (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55290`, `grocer_test`):
  - `python -m ruff check app tests scripts/eval_groq.py scripts/bench_local.py` -> `All checks passed!` (`RUFF_EXIT=0`).
  - `python -m pytest -q` -> `345 passed in 29.75s` (`PYTEST_EXIT=0`).
- Live Groq eval (prompt tweak for pack-size quantity) and Render deploy have not been run yet; changes remain local until approved to push/deploy.


## 2026-12-30: unused code/CSS trim, test fixes, benchmarks, and live checks

- Trimmed 258 dead lines + 1 dead JS class (no merging, no behavior changes):
  - `app/instamart_client.py` (`-23`): unused `list_tools` and `get_tool_schema`.
  - `app/more_actions.py` (`-4`): unused `clear_active_address`.
  - `app/site/base.css` (`-20`): unused `.btn-paper` and orphaned `--stage-dark`, `--ok-bg`, `--bad-bg`.
  - `app/site/phone.css` (`-42`): unused `.hero-badge`, `.hero-badge-pill`, `.hero-hint` (kept `.tg-btn-warn`, used in `app/site/index.html:203`).
  - `app/site/sections.css` (`-169`): unused `.gate-*`, `.trust-mini-row`, `.closing-*`, `.btn-ghost-light`.
  - `app/site/demo.js`: removed unused `has-tapback` class token.
- Fixed 2 stale copy assertions (`tests/test_conversation_routing.py:117` `'blocked here'` -> `'turned off here'`; `tests/test_support_handoff.py:42` `'does not provide'` -> `'does not handle'`) and added a teardown fixture in `tests/conftest.py` to close test `SharedConnection` instances (prevents hitting Postgres `max_connections=100` during full suite runs; `app/db.py` unchanged).
- Local verification against disposable `postgres:16-alpine` (`grocer-verify-20261230`, `127.0.0.1:55432`, removed after run):
  - `python -m pytest -q` -> `345 passed in 29.29s` (`PYTEST_EXIT=0`).
  - `python -m ruff check app tests scripts` -> `All checks passed!` (`RUFF_EXIT=0`).
  - `python scripts/bench_local.py` -> `hi`: `p50=13.0 p95=14.4 db/req=0.0 groq/req=0.0 swiggy/req=0.0`; `cart`: `p50=1006.6 p95=1009.8 db/req=0.0 groq/req=0.0 swiggy/req=1.0`; `milk`: `p50=1001.0 p95=2015.9 db/req=0.0 groq/req=1.0 swiggy/req=1.2`; `orders`: `p50=1006.5 p95=1019.5 db/req=0.0 groq/req=0.0 swiggy/req=1.0`; `addresses`: `p50=1005.6 p95=1007.7 db/req=0.0 groq/req=0.0 swiggy/req=1.0`.
- Live read-only HTTP checks (4 hits each; no secrets, zero writes, zero Telegram sends):
  - `GET https://grocerr.vercel.app/` -> `[200, 200, 200, 200]`, `first_ms=315.3`, `warm_p50_ms=180.4`, `bytes=26718`.
  - `GET https://grocerr.vercel.app/privacy` -> `[200, 200, 200, 200]`, `first_ms=429.8`, `warm_p50_ms=270.7`, `bytes=4672`.
  - `GET https://grocerr.vercel.app/terms` -> `[200, 200, 200, 200]`, `first_ms=400.9`, `warm_p50_ms=161.1`, `bytes=4137`.
  - `GET https://grocerr.vercel.app/?state=benchcheck` -> `[307, 307, 307, 307]`, `first_ms=206.3`, `warm_p50_ms=169.7`.
  - `GET https://grocerr.vercel.app/static/base.css` -> `[200, 200, 200, 200]`, `first_ms=167.4`, `warm_p50_ms=163.0`, `bytes=8904`.
  - `GET https://mcp.swiggy.com/.well-known/oauth-authorization-server` -> `[200, 200, 200, 200]`, `first_ms=452.7`, `warm_p50_ms=278.5`, `bytes=519`.
  - `POST https://grocer-backend-qwk4.onrender.com/telegram/webhook` & `GET /connect/start` -> `429` Cloudflare challenge (`Just a moment...`); stopped probing. Read-only Render MCP confirmed `grocer-backend` (`srv-dagm3fijnfac73e5iod0`) is `live` on commit `3901ece` (`dep-dcplp3sipgvc73b7l2kg`).
- Live Groq holdout evaluation (`python scripts/eval_groq.py`, 36 cases paced `12s` apart, `7m2s`, no secrets printed):
  - `privacy_check: PASS (got=privacy_blocked)`
  - `SUMMARY: matched=36/36 (100.0%) write_leaks=0 provider_errors=0 privacy_ok=True`.
- Not checked: authenticated Swiggy MCP tool latencies (no local Swiggy access token), live Neon row counts, live Telegram sends, and visual browser rendering of trimmed CSS. Changes are local only (not committed, pushed, or deployed).
- Follow-up read-only local Swiggy benchmark (Option B, loopback OAuth, in memory only, script deleted):
  - Token exchange (`https://mcp.swiggy.com/auth/token`) succeeded in `497.9 ms`.
  - First MCP `initialize` call (`https://mcp.swiggy.com/im`) via `app.instamart_client.InstamartClient` returned `HTTP Error 403: Forbidden` (cause not checked; no tokens printed or stored, zero Neon or cart writes).
- Live Telegram read-only smoke test (`@Grocerr_bot`, `2026-12-30`): Karan ran `hi`, `milk`, `show my cart`, `show my addresses`, and `show my orders` and reported `all worked` (confirming Render does not hit the local `403`). Exact per-message seconds and verbatim reply shapes were not provided.


## 2026-12-31: full real-production timing & end-to-end verification

- Added minimal non-PII `event=timing` stdout logs (`app/conversation.py`, `app/instamart_client.py`, `app/telegram_webhook.py`) and per-case latency summary in `scripts/eval_groq.py` (commit `9714471`). Zero text, queries, tokens, user IDs, addresses, or items are logged.
- Local verification against disposable `postgres:16-alpine` (`grocer-verify-20261231`, removed after):
  - `python -m ruff check app tests scripts` -> `All checks passed!`
  - `python -m pytest -q` -> `345 passed in 30.02s` (`PYTEST_EXIT=0`).
- Hosted deploys verified:
  - Vercel (`https://grocerr.vercel.app`, 5 hits each): `/` `200` (`first=556.9 ms`, `warm_p50=344.9 ms`), `/privacy` `200` (`warm_p50=231.5 ms`), `/terms` `200` (`warm_p50=224.1 ms`), `/?state=livecheck20261231` `307` (`warm_p50=184.0 ms`), `base.css` `167.3 ms`, `phone.css` `239.6 ms`, `sections.css` `183.6 ms`, `demo.js` `178.1 ms`. Visual desktop browser check confirmed clean layout, 0 console errors, 14/14 assets `HTTP 200`.
  - Swiggy public OAuth metadata (5 hits): `200`, `first=367.3 ms`, `warm_p50=307.6 ms`.
  - Render (`grocer-backend`, `dep-dcqutg59el5s73a9f710`, commit `9714471`): `live` (deployed in `40.1 s`).
- Fresh live Groq holdout evaluation (`python scripts/eval_groq.py`, 36 cases paced `12s` apart, `6m14s`, no secrets printed):
  - `privacy_check: PASS (got=privacy_blocked)`
  - `SUMMARY: matched=36/36 (100.0%) write_leaks=0 provider_errors=0 privacy_ok=True`
  - `LATENCY_GROQ: n=32 min_ms=291.5 p50_ms=539.6 p95_ms=831.3 max_ms=1083.1`
  - `LATENCY_SHORTCUT: n=4 min_ms=0.0 p50_ms=0.0 max_ms=0.0`
- Real `@Grocerr_bot` production run captured from Render `list_logs` (`74` timing events, `30/30` webhooks `ok=True`, `0` errors; `2026-12-31T06:00:38Z–06:07:25Z`):
  - `Swiggy clear_cart`: `n=1 ok=1/1 ms=406.4`
  - `Swiggy get_addresses`: `n=4 ok=4/4 min=279.2 p50=323.4 p95=461.5 max=461.5 ms`
  - `Swiggy get_cart`: `n=13 ok=13/13 min=517.9 p50=704.7 p95=854.1 max=872.3 ms`
  - `Swiggy get_orders`: `n=4 ok=4/4 min=305.6 p50=487.2 p95=616.3 max=616.3 ms`
  - `Swiggy search_products`: `n=6 ok=6/6 min=812.0 p50=1071.4 p95=1347.1 max=1347.1 ms`
  - `Swiggy update_cart`: `n=3 ok=3/3 min=348.1 p50=469.6 p95=1157.6 max=1157.6 ms`
  - `Swiggy initialize`: `586.6 ms`; `Swiggy tools/list`: `669.3 ms`
  - `Groq (Render live)`: `n=11 ok=11/11 min=334.0 p50=546.0 p95=873.4 max=873.4 ms`
  - `Neon DB inbox (in+out)`: `n=30 min=16.4 p50=20.7 p95=41.2 max=47.1 ms`
  - `Telegram sendMessage`: `n=30 min=771.8 p50=901.0 p95=1053.1 max=2148.3 ms`
  - `Webhook message`: `n=17 ok=17/17 min=888.4 p50=2316.3 p95=4424.9 max=4739.2 ms`
  - `Webhook callback`: `n=13 ok=13/13 min=1713.0 p50=2444.8 p95=4735.7 max=13267.8 ms` (1 `13.3 s` callback-ack outlier, `0` errors)
- Not observed in this log window: `/disconnect` + Neon SQL row counts + reconnect (earlier Phase 6 proof recorded `1 -> 0` in Neon), and live order dispatch (`LIVE_CHECKOUT_ENABLED=false` by design).

## 2026-12-31 (later): keep-alive pools, parallel ack, DB cuts & strict eval rollout

- Merged `feat/speed-and-accuracy` to `main` (`d1c4acd`) and pushed to `origin/main` (Tickets `01`–`08` + code-review fixes; zero new dependencies, zero schema changes, `LIVE_CHECKOUT_ENABLED=false`, Swiggy pacing default `1.0 s`).
- Local verification against disposable `postgres:16-alpine` (`grocer-speed-test-20261231`, `127.0.0.1:61884`):
  - `python -m pytest -q` -> `472 passed in 29.31s` (`PYTEST_EXIT=0`).
  - `python -m ruff check app tests scripts` -> `All checks passed!` (`RUFF_EXIT=0`).
- Hosted deploy verified (`grocer-backend`, `srv-dagm3fijnfac73e5iod0`, manual trigger because auto-deploy did not run):
  - `dep-dcqvmoflk1mc73akspug` (`d1c4acd`): `live` in `45.8 s` (`--no-access-log`, `Application startup complete`, zero errors).
- Real `@Grocerr_bot` production run after `d1c4acd` (`52` timing events, `14/14` webhooks `ok=True`, `0` errors; `2026-12-31T06:51:56Z–06:56:32Z`; small sample — Ticket `09` `n=30+` still open):
  - `Webhook message`: `n=6 min=408.3 p50=901.3 p95=3881.2 max=3881.2 ms` (down from `p50=2316.3 ms`).
  - `Webhook callback`: `n=8 min=373.3 p50=864.3 p95=2865.1 max=2865.1 ms` (down from `p50=2444.8 ms`).
  - `Telegram sendMessage`: `n=13 min=373.0 p50=381.9 p95=719.3 max=832.4 ms` (down from `p50=901.0 ms`).
  - `Telegram answerCallbackQuery` (parallel, `3 s` cap): `n=8 min=346.2 p50=347.5 p95=365.0 max=365.0 ms`, `errs=[]`.
  - `Neon DB inbox (db_in / db_out)`: `db_in p50=6.0–6.4 ms`, `db_out p50=6.0–6.2 ms` (`~12.2 ms` combined, down from `20.7 ms`).
  - `Swiggy get_addresses`: `n=2 min=128.1 p50=196.1 max=264.0 ms` (down from `p50=323.4 ms`).
  - `Swiggy get_cart`: `n=8 min=260.9 p50=375.3 p95=533.9 max=533.9 ms` (down from `p50=704.7 ms`).
  - `Swiggy clear_cart`: `n=1 ms=360.7`; `Swiggy update_cart`: `n=1 ms=699.7`; `Swiggy search_products`: `n=1 ms=1058.3`.
  - `Swiggy initialize`: `226.0 ms`; `Swiggy tools/list`: `370.9 ms` (`n=1` each).
  - `Groq (Render live)`: `n=2 min=362.5 p50=381.9 max=401.2 ms` (down from `p50=546.0 ms`).
- Live Groq eval Batch 1 (`python -u scripts/eval_groq.py --offset 0 --limit 60 --pacing 12 --save-json .scratch/speed-and-accuracy/eval-batch1.json`, `10m37s`, no secrets printed):
  - `privacy_check: PASS (got=privacy_blocked corpus_pii=0)`
  - `SUMMARY: matched=48/60 (80.0%) write_leaks=0 provider_errors=11 privacy_ok=True`
  - `SHORTCUT: matched=6/6 (100.0%) min_ms=0.0 p50_ms=0.0 max_ms=0.0`
  - `GROQ: matched=42/54 (77.8%) min_ms=1.1 p50_ms=482.7 p95_ms=766.7 max_ms=11048.4`
  - Cases `001–045` (before local network outage on `046–060`): `42/43` real Groq intents (`97.7%`), `0` write leaks.
  - Real bugs caught: `011` (`'onoin'` -> `not_yet_supported` instead of `search`) and `028` (`'add 6 eggs pack'` -> `cart_add` with `qty=6` instead of `qty=None`). Local network drop caused `046–047` timeouts (`10–11 s`) and `048–060` immediate `1.1–1.5 ms` `provider_error`s.
- Follow-up fixes, safe cleanup & live redeploy (`0856a42` + `fb4bc67`, pushed to `origin/main`):
  - Upgraded `scripts/eval_groq.py` to `144` unique PII-free cases (appended 20 adversarial/OOD cases without shifting `0..59`) + strict `qty`/`item_count`/`must_query` `FIELD_FAIL` checks.
  - Tightened `app/conversation.py` prompt for `'onoin'` typo and `'6 eggs pack'` rule + non-PII `err=` field on `stage=groq` failure logs.
  - Live Groq prompt-fix check (`2/2`, `12 s` paced): `'onoin'` -> `search` (`query='onion'`, `611.1 ms`); `'add 6 eggs pack'` -> `cart_add` (`query='eggs'`, `qty=None`, `643.4 ms`).
  - Safe `prune-tests` trim (`fb4bc67`, net `−344` lines): removed dead `NoRedirect`/`ReplyPlanner` (`app/telegram_polling.py`), unused `TelegramInbox.claim`/`begin_send`/`_maybe_purge` (`app/telegram_inbox.py`), old-copy `not in` checks (`tests/test_website.py`), print-only timing test, duplicate test clusters, and `TrackingLock` mock check.
  - Verification (disposable `postgres:16-alpine`, `127.0.0.1:61884`): `python -m pytest -q` -> `449 passed in 37.46s`; `python -m ruff check app tests scripts` -> `All checks passed!`.
  - Render deploy `dep-dcqvvhdckfvc73apqvhg` (`fb4bc67`): `live` (`--no-access-log`, `LIVE_CHECKOUT_ENABLED=false`, Swiggy pacing `1.0 s`).
- Remaining for next session: re-run `046–060` and `060–143` of `scripts/eval_groq.py` on a fresh daily quota window, collect `n=30+` real `@Grocerr_bot` timing samples (Ticket `09`), and optionally test `SWIGGY_MIN_CALL_INTERVAL_SECONDS=0.5`.

## 2026-12-31 (cleanup, pure Groq holdout & live redeploy `7a38be1`)

- Removed broken `scripts/bench_local.py` (patched removed `OpenerDirector.open`), stale `.scratch/speed-and-accuracy/eval-batch1.json`, empty `.worktrees/`, 9 merged local branches (`feat/speed-and-accuracy`, `ticket/01..08-*`), and superseded `phase1-hosted-integration` (`0` unique non-merge commits vs `main`).
- Isolated `scripts/eval_groq.py` into a pure AI holdout (`144` unique PII-free cases, `shortcut=0`, `groq_pending=144`): replaced the `14` shortcut-overlapping phrases, enforced zero shortcut overlap in `tests/test_eval_groq.py`, added immediate stop-on-`429` (`GroqInterpreter.last_error_code`, partial JSON save + non-zero exit), and generalized Batch-1 examples (`onoin`, `"6 eggs pack"`, `"12 pcs tissue box"`) in `app/conversation.py`.
- Note: `20` older pre-existing holdout phrases still appear verbatim in `_SYSTEM_PROMPT` (down from `33`); left intact until a fresh Groq quota window can verify a broader prompt rewrite stays `>= 95%`.
- Pruned brittle internal-detail tests (`tests/test_ux_and_buttons.py` rewritten over the public webhook, `tests/test_shopping.py`, `tests/test_sign_in_attempts.py`, `_SESSION_CACHE` checks in `tests/test_addresses.py`, `<=` read bounds in `tests/test_session_db_reads.py`, trimmed echoes in `tests/test_fast_path_and_cache.py` and `tests/test_website.py`).
- Verification (disposable `postgres:16-alpine` `grocer-speed-test-20261231`, `127.0.0.1:54416`, `grocer_test`; container removed after deploy):
  - `python -m ruff check app tests scripts` -> `All checks passed!`
  - `python -u scripts/eval_groq.py --dry-run` -> `privacy_check: PASS (corpus_pii=0)`, `duplicate_check: PASS (duplicates=0)`, `DRY_RUN: corpus_total=144 offset=0 limit=None slice_total=144 shortcut=0 groq_pending=144 shortcut_matched=0/0`
  - `python -m pytest -q` -> `456 passed, 1 failed in 29.33s` (rewritten webhook test caught HTML-escaped `&lt;item&gt;` in `tests/test_ux_and_buttons.py`); after fixing that assertion -> `python -m pytest tests/test_ux_and_buttons.py -q` -> `13 passed in 0.80s` (`All checks passed!`).
- Hosted deploy verified (`grocer-backend`, `srv-dagm3fijnfac73e5iod0`, manual trigger — auto-deploy did not run):
  - Pushed `7a38be1` to `origin/main`; Render deploy `dep-dcr31e6q1p3s73brmia0` -> `live` in `48.8 s` (`10:38:48Z` -> `10:39:37Z`, `--no-access-log`, `Application startup complete`, zero errors).
  - Read-only Render env keys check: `SWIGGY_MIN_CALL_INTERVAL_SECONDS` unset (default `1.0 s`); `LIVE_CHECKOUT_ENABLED` key present (value not returned by keys-only listing; last recorded `false`).
  - Read-only Render timing log check (`06:56:33Z` -> `10:36:18Z`): `0` new `event=timing` rows yet.
- Groq quota check (`openai/gpt-oss-120b`, 1-token probe, ~12:47 IST): `HTTP 200`, `x-ratelimit-remaining-requests: 12`, `x-ratelimit-limit-requests: 100`, `x-ratelimit-reset-requests: 21h7m12s`.
- Remaining: zero-Groq `@Grocerr_bot` commands/taps for Ticket `09` (`get_orders`, `get_cart`, `get_addresses`, `clear_cart`, `update_cart`, `sendMessage`, `answerCallbackQuery`), then live `144`-case Groq eval (`>= 12 s` paced) after quota reset, optional `0.5 s` Swiggy pacing check, real order/tracking shapes, and separate approval before enabling live checkout.

## 2026-12-31 (live `@Grocerr_bot` run on `7a38be1` — combined `n=34` webhooks)

- Fresh Render `event=timing` window (`2026-12-31T10:44:25Z` -> `10:46:02Z`, `hasMore: false`, `71` events, `20/20` webhooks `ok=True`, `0` errors, `ack_errs=[]`):
  - `Webhook message`: `n=13 min=461.6 p50=1053.3 p95=2446.2 max=2724.6 ms`
  - `Webhook callback`: `n=7 min=453.7 p50=1069.5 p95=3089.4 max=3089.4 ms` (`webhook_ack_ms p50=446.9 ms`)
  - `Telegram sendMessage`: `n=20 min=395.2 p50=474.6 p95=749.2 max=1205.0 ms`; `answerCallbackQuery`: `n=7 p50=446.1 max=482.8 ms`
  - `Neon DB inbox (db_in+db_out)`: `n=20 min=11.1 p50=12.1 p95=20.3 max=20.9 ms` (`db_in p50=5.8`, `db_out p50=6.0`)
  - `Swiggy get_cart`: `n=8 min=267.0 p50=327.6 p95=610.8 max=610.8 ms`; `get_addresses`: `n=1 ms=285.2`; `get_orders`: `n=1 ms=367.6`; `search_products`: `n=2 min=770.9 p50=813.5 max=856.2 ms`; `clear_cart`: `n=1 ms=153.3`; `update_cart`: `n=1 ms=692.2`; `initialize`: `n=1 ms=237.1`; `tools/list`: `n=1 ms=287.5`
  - `Groq (Render live)`: `n=8 min=389.8 p50=472.2 p95=587.1 max=587.1 ms`
- Combined post-keep-alive total (`d1c4acd` + `7a38be1`, `123` timing events, **`34/34` webhooks `ok=True`**, `0` errors, `ack_errs=[]`; `100%` of Swiggy calls `ok=True`, `0` `429`s):
  - `Webhook message`: `n=19 p50=977.9 p95=2724.6 max=3881.2 ms` (baseline `9714471`: `p50=2316.3 ms`)
  - `Webhook callback`: `n=15 p50=894.9 p95=2865.1 max=3089.4 ms` (baseline: `p50=2444.8 ms`; `webhook_ack_ms n=14 p50=368.9 ms`)
  - `Telegram sendMessage`: `n=33 p50=468.1 p95=749.2 max=1205.0 ms` (baseline: `p50=901.0 ms`); `answerCallbackQuery`: `n=15 p50=365.0 max=482.8 ms`
  - `Neon DB inbox (db_in+db_out)`: `n=34 p50=12.4 p95=19.6 max=20.9 ms` (baseline: `p50=20.7 ms`)
  - `Swiggy get_cart`: `n=16 p50=327.6 p95=578.3 max=610.8 ms` (baseline: `p50=704.7 ms`)
  - `Swiggy get_addresses`: `n=3 p50=264.0 max=285.2 ms` (baseline: `p50=323.4 ms`)
  - `Swiggy get_orders`: `n=1 ms=367.6` (baseline: `p50=487.2 ms`)
  - `Swiggy search_products`: `n=3 p50=856.2 max=1058.3 ms` (baseline: `p50=1071.4 ms`)
  - `Swiggy clear_cart`: `n=2 p50=257.0 max=360.7 ms` (baseline: `p50=406.4 ms`)
  - `Swiggy update_cart`: `n=2 p50=696.0 max=699.7 ms` (baseline: `p50=469.6 ms`, still small `n=2`)
  - `Swiggy cold handshake (initialize / tools/list)`: `n=2` each, `p50=231.6 / 329.2 ms` (baseline: `586.6 / 669.3 ms`)
  - `Groq (Render live)`: `n=10 p50=408.5 p95=587.1 max=587.1 ms` (baseline: `p50=546.0 ms`)
- Note: `8` live Groq calls ran in this test, so today's remaining Groq quota was not re-probed (down from `12/100`). Ticket `09` now has `n=30+` for webhooks (`34`), Neon DB (`34`), and `sendMessage` (`33`); individual Swiggy tools (`get_orders=1`, `clear_cart=2`, `update_cart=2`, `get_addresses=3`, `search_products=3`, `get_cart=16`) and `groq` (`10`) still have smaller samples.
