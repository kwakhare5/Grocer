# Grocer — Structured Test & Verification Log

Chronological summary of test runs, live evaluations, and online checks pulled strictly from `STATUS.md`. No secrets, tokens, or personal data recorded.

**Summary rules:**
- **Local synthetic:** Disposable local PostgreSQL (`grocer_test` on `127.0.0.1`), synthetic Swiggy/Groq fakes — never touches Neon or places real orders.
- **Live read-only / dry-run:** Real Render, Neon, Groq, or Swiggy MCP calls with `LIVE_CHECKOUT_ENABLED=false` (zero live orders).

---

## Full Real-Production Timing & Live Run (2026-12-31)

| Date | Step | Env | Command / Action | Result | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 2026-12-31 | Post-deploy `@Grocerr_bot` run (`7a38be1`) & combined total | Render + real Swiggy MCP + Groq + Neon + Telegram | `71` new timing events (`123` combined across `34/34` webhooks `ok=True`, `0` errors, `0` `429`s) | Combined `p50`: msg `977.9 ms` (`n=19`), tap `894.9 ms` (`n=15`), `sendMessage` `468.1 ms` (`n=33`), parallel ack `365.0 ms` (`n=15`), Neon `12.4 ms` (`n=34`), `get_cart` `327.6 ms` (`n=16`), `get_addresses` `264.0 ms` (`n=3`), `get_orders` `367.6 ms` (`n=1`), `search_products` `856.2 ms` (`n=3`), `clear_cart` `257.0 ms` (`n=2`), `update_cart` `696.0 ms` (`n=2`), Groq `408.5 ms` (`n=10`) | Webhooks/Neon/`sendMessage` reached `n=30+`; individual Swiggy tools & Groq remain smaller samples; `8` Groq calls used today's remaining headroom (exact remaining count not re-probed) |
| 2026-12-31 | Cleanup, pure Groq holdout & redeploy (`7a38be1`) | Disposable PG (`54416`, removed after) + Render (`dep-dcr31e6q1p3s73brmia0`) | `pytest -q`, `pytest tests/test_ux_and_buttons.py -q`, `ruff check`, `eval_groq.py --dry-run`, manual Render deploy | Pytest: `456 passed, 1 failed in 29.33s` → fixed `&lt;item&gt;` HTML assertion (`13 passed in 0.80s`); Ruff: `All checks passed!`; eval dry-run: `144` Groq / `0` shortcut / `0` dupes / `0` PII; Render `live` in `48.8 s` | Deleted broken `bench_local.py`, `eval-batch1.json`, `.worktrees/`, 10 old branches; added stop-on-`429`; `SWIGGY_MIN_CALL_INTERVAL_SECONDS` unset (`1.0 s`); `LIVE_CHECKOUT_ENABLED` unchanged; live eval awaits daily quota reset (`12/100` left) |
| 2026-12-31 | Speed & accuracy rollout (`d1c4acd`) | Disposable PG (`61884`) + Render (`dep-dcqvmoflk1mc73akspug`) | `pytest -q`, `ruff check`, manual Render deploy | Pytest: `472 passed in 29.31s`; Ruff: `All checks passed!`; Render `live` in `45.8 s` | Keep-alive HTTPS pools, parallel `3 s` ack, atomic `'sending'` inbox claim, async purge, strict parsing/ranking, `/` commands & shortcuts; `LIVE_CHECKOUT_ENABLED=false` |
| 2026-12-31 | Post-deploy `@Grocerr_bot` run (`d1c4acd`) | Render + real Swiggy MCP + Groq + Neon + Telegram | `52` timing events (`14/14` webhooks `ok=True`, `0` errors) | Msg `p50=901.3 ms` (`n=6`), tap `p50=864.3 ms` (`n=8`), Telegram `sendMessage` `381.9 ms` (`n=13`), parallel ack `347.5 ms` (`n=8`, `errs=[]`), Neon `~12.2 ms`, `get_cart` `375.3 ms` (`n=8`), `get_addresses` `196.1 ms` (`n=2`), Groq `381.9 ms` (`n=2`) | Early small-sample proof; Ticket `09` `n=30+` still pending |
| 2026-12-31 | Safe trim, prompt fixes & live redeploy (`fb4bc67`) | Disposable PG (`61884`) + real Groq + Render (`dep-dcqvvhdckfvc73apqvhg`) | `pytest -q`, `ruff check`, 2-case live Groq check, manual Render deploy | Pytest: `449 passed in 37.46s`; Ruff: `All checks passed!`; Groq fixes `2/2` (`'onoin'`→`'onion'`, `'add 6 eggs pack'`→`qty=None`); Render `live` | Net `−344` dead/duplicate lines; `LIVE_CHECKOUT_ENABLED=false`, Swiggy pacing `1.0 s` |
| 2026-12-31 | Live Groq eval Batch 1 (`0..59`) | Real Groq (`12s` pacing, `10m37s`) | `scripts/eval_groq.py --offset 0 --limit 60 --pacing 12` | `48/60 (80.0%)`, `write_leaks=0`, `provider_errors=11`, `privacy_ok=True`; `SHORTCUT: 6/6`, `001–045` real Groq `42/43` (`p50~483 ms`) | Caught `'onoin'` → `not_yet_supported` and `'add 6 eggs pack'` → `qty=6`; local network drop hit `046–060` |
| 2026-12-31 | Timing instrumentation + local checks | Disposable PG (`postgres:16-alpine`, `55433`, removed) | `ruff check app tests scripts` + `pytest -q` | Ruff: `All checks passed!`; Pytest: `345 passed in 30.02s` | Commit `9714471`, non-PII stdout `event=timing` logs |
| 2026-12-31 | Hosted deploys & browser check | Vercel + Render (`dep-dcqutg59el5s73a9f710`) | 5-hit HTTP timing + visual browser check | Vercel `/` `200` (`344.9 ms` warm `p50`), `/?state=` `307` (`184.0 ms`), CSS/JS `167.3–239.6 ms`, Swiggy metadata `200` (`307.6 ms`); Render `live` in `40.1 s` | 0 console errors, 14/14 assets `200` |
| 2026-12-31 | Fresh live Groq eval (36 cases) | Real Groq (`12s` pacing, `6m14s`) | `python scripts/eval_groq.py` | `36/36 (100.0%)`, `write_leaks=0`, `provider_errors=0`, `privacy_ok=True`; Groq `p50=539.6 ms` (`p95=831.3 ms`), shortcut `0.0 ms` | `n=32` Groq calls, `n=4` shortcuts |
| 2026-12-31 | Real `@Grocerr_bot` production timing run | Render (`9714471`) + real Swiggy MCP + Groq + Neon + Telegram | `74` timing events across `30/30` webhooks (`ok=True`, `0` errors) | Swiggy `get_addresses` `323.4 ms`, `clear_cart` `406.4 ms`, `update_cart` `469.6 ms`, `get_orders` `487.2 ms`, `get_cart` `704.7 ms`, `search_products` `1,071.4 ms`; Groq `546.0 ms`; Neon DB `20.7 ms`; Telegram `901.0 ms`; E2E msg `p50=2,316.3 ms` (`p95=4,424.9 ms`), tap `p50=2,444.8 ms` | `LIVE_CHECKOUT_ENABLED=false`; `/disconnect` + reconnect Neon counts not in this log window |

---

## Dead-Code Trim, Test Fixes & Fresh Benchmarks (2026-12-30)

| Date | Step | Env | Command / Action | Result | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 2026-12-30 | Full local suite + lint | Disposable PG (`postgres:16-alpine`, `127.0.0.1:55432`, removed after) | `python -m pytest -q` + `python -m ruff check app tests scripts` | Pytest: `345 passed in 29.29s`; Ruff: `All checks passed!` | After trimming `258` dead lines + `has-tapback`, fixing `2` stale copy assertions, and closing test `SharedConnection` instances in `tests/conftest.py` |
| 2026-12-30 | Local benchmark | Disposable PG + synthetic HTTP | `python scripts/bench_local.py` | `hi`: `p50=13.0 ms` (`p95=14.4`), `cart`: `1006.6 ms` (`1009.8`), `milk`: `1001.0 ms` (`2015.9`), `orders`: `1006.5 ms` (`1019.5`), `addresses`: `1005.6 ms` (`1007.7`); `db/req=0.0` | `groq/req=1.0` on `milk`, `0.0` on shortcuts; `swiggy/req=1.0–1.2` |
| 2026-12-30 | Live Groq eval (36 cases) | Real Groq (`12s` pacing, `7m2s`) | `python scripts/eval_groq.py` | `36/36 (100.0%)`, `write_leaks=0`, `provider_errors=0`, `privacy_ok=True` | No private data sent; no secrets printed |
| 2026-12-30 | Live HTTP timing (4 hits each) | Vercel + Swiggy public metadata | `GET /`, `/privacy`, `/terms`, `/?state=benchcheck`, `/static/base.css`, Swiggy `.well-known/oauth-authorization-server` | Vercel `/`: `200`, `180.4 ms` warm median; `/?state=`: `307`, `169.7 ms`; `/privacy`: `270.7 ms`; `/terms`: `161.1 ms`; `/static/base.css`: `163.0 ms`; Swiggy metadata: `200`, `278.5 ms` | Render Python probe hit Cloudflare `429`; Render MCP confirmed `grocer-backend` live on `3901ece` (`10.3 s` cold boot) |
| 2026-12-30 | Live Swiggy OAuth probe (loopback, deleted) | Real Swiggy OAuth + MCP | `POST /auth/token` + `initialize` | Token exchange `497.9 ms`; MCP `initialize` returned `HTTP 403` | In-memory only, zero tokens printed/saved, script deleted |
| 2026-12-30 | Live Telegram read-only smoke test | `@Grocerr_bot` | `hi`, `milk`, `show my cart`, `show my addresses`, `show my orders` | Karan confirmed `all worked` | Exact per-message seconds and verbatim replies not recorded |

---

## UX, Formatting, Buttons & Quantity Guard (2026-12-25)

| Date | Step | Env | Command / Action | Result | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 2026-12-25 | Full local suite + lint | Disposable PG (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55290`) | `python -m ruff check app tests scripts/eval_groq.py scripts/bench_local.py` + `python -m pytest -q` | Ruff: `All checks passed!`; Pytest: `345 passed in 29.75s` | Headers, dividers, short copy, `cx_`/`nav_` buttons, numbered pickers, ≥ 4 qty confirm, address-cache reuse, search/cart buttons |

---

## Phase 8: Qualification (2026-12-25)

| Date | Step | Env | Command / Action | Result | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 2026-12-25 | Full local suite + lint | Disposable PG (`grocer-synthetic-hosted-runtime`, `127.0.0.1:55290`) | `python -m pytest -q` + `python -m ruff check app tests scripts/eval_groq.py scripts/bench_local.py` | Pytest: `338 passed in 30.05s`; Ruff: `All checks passed!` (`PYTEST_EXIT=0 RUFF_EXIT=0`) | Single-user pilot, `LIVE_CHECKOUT_ENABLED=false` |
| 2026-12-25 | Read-only live HTTP checks | Vercel + Render | `GET /`, `/privacy`, `/terms`, `/?state=phase8_check`; `POST /internal/*-probe`; `POST /telegram/webhook` (no secret) | Vercel `200`/`200`/`200`/`307` -> Render `/oauth/callback`; all 5 probes `404`; webhook `403` | Zero writes, zero Telegram sends |
| 2026-12-25 | Live Groq eval (baseline) | Real Groq (`12s` pacing) | Reused 2026-12-25 run (`eddb660`, no code/prompt changes since) | `35/36 (97.2%)`, `write_leaks=0`, `provider_errors=0`, `privacy_ok=True` | Did not re-run to conserve free-tier quota |
| 2026-12-25 | Operations runbook & inventory | Local docs | Added `docs/runbook.md`; updated `docs/data-inventory.md` with `grocer_checkout_attempts` & key decision | Done | Neon row counts, live Telegram send, and real order shapes not re-checked |

---

## Phase 7: Checkout (2026-12-24)

| Date | Ticket / Step | Env | Command / Action | Result | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 2026-12-24 | 01 — Checkout probe (local) | Disposable PG (`55081`) | `ruff check app/checkout_probe.py app/production.py tests/test_checkout_probe.py` + `pytest tests/test_checkout_probe.py tests/test_production.py -q` | Ruff: `All checks passed!`; Pytest: `18 passed in 3.53s` | Schema-only `tools/list`, zero `tools/call` |
| 2026-12-24 | 01 — Checkout probe (live) | Render (`dep-dcmioomc6qcc73cobb40`, `83f5c5d`) | `POST /internal/checkout-probe` (no secret / valid secret) | `403` / `200 ok` | 17 tools advertised; `get_payment_options` read-only; `checkout` not idempotent (`confirmDuplicate`); `check_payment_status` requires `paasId` & has `finalize` |
| 2026-12-24 | 02 & 03 — Bill/budget/fingerprint + lock store | Disposable PG (`55081`) | `ruff check app/checkout_rules.py app/checkout_attempts.py tests/test_checkout_rules.py tests/test_checkout_attempts.py` + `pytest tests/test_checkout_rules.py tests/test_checkout_attempts.py -q` | Ruff: `All checks passed!`; Pytest: `37 passed in 0.27s` | `003_checkout_attempts.sql` tested locally only |
| 2026-12-24 | 04 — Checkout Review & dry-run gate | Disposable PG (`55081`) | `ruff check ...` + `pytest tests/test_checkout_review.py tests/test_conversation.py tests/test_telegram_webhook.py tests/test_production.py -q` | Ruff: `All checks passed!`; Pytest: `91 passed in 7.64s` | Stops at Lock 3 (`LIVE_CHECKOUT_ENABLED=false`) |
| 2026-12-24 | 05 — Guarded live dispatch & recovery | Disposable PG (`55081`) | `ruff check ...` + `pytest tests/test_checkout_live.py tests/test_checkout_review.py tests/test_instamart_client.py -q` | Ruff: `All checks passed!`; Pytest: `21 passed in 1.53s` | Synthetic fakes only; zero live orders |
| 2026-12-24 | 06 — Probe removal & full local suite | Disposable PG (`55081`) | `ruff check app tests scripts/eval_groq.py scripts/bench_local.py` + `pytest -q` | Ruff: `All checks passed!`; Pytest: `336 passed, 2 failed in 29.83s` | 2 pre-existing stale `🛒 ` assertions (`test_cart_add.py:144`, `test_cart_remove.py:55`) |
| 2026-12-24 | Stale assertion fix | Disposable PG (`55081`) | `pytest tests/test_cart_add.py::... tests/test_cart_remove.py::... -q` | `2 passed in 0.70s` | Fixed both `🛒 ` assertions |
| 2026-12-24 | Probe removal (live) | Render (`dep-dcmisftckfvc73f99pfg`, `9021fe4`) | `POST /internal/checkout-probe` (valid secret) | `HTTP 404` | Temporary probe deleted |
| 2026-12-24 | Neon migration | Neon `Grocer` | Applied `migrations/003_checkout_attempts.sql` | Done (by Karan) | Non-PII lock table only |
| 2026-12-24 | Live Groq eval (36 cases) | Real Groq (`12s` pacing) | `python -u scripts/eval_groq.py` | `7/36 (19.4%)`, `write_leaks=0`, `provider_errors=29`, `privacy_ok=True` | Hit daily cap (`HTTP 429`, `Limit 100, Used 100`); `01–04` + 3 shortcuts passed |
| 2026-12-24 | Live Groq eval (7 checkout cases) | Real Groq (`12s` pacing) | Targeted checkout subset | `1/7`, `write_leaks=0` | `'place my order'` → `checkout_request` passed; `2–7` hit rolling 24h `HTTP 429` |
| 2026-12-25 | Live Groq eval (36 cases, re-run) | Real Groq (`12s` pacing) | `python -u scripts/eval_groq.py` | `35/36 (97.2%)`, `write_leaks=0`, `provider_errors=0`, `privacy_ok=True` | All Phase 7 checkout/refusal cases passed; `27/36` safe `not_yet_supported` refusal (`delete my home address`) |
| 2026-12-25 | Live dry-run in Telegram | `@Grocerr_bot` | Send `"place my order"` → tap **Place order** | Confirmed working by Karan | `LIVE_CHECKOUT_ENABLED=false` enforced; verbatim reply not pasted |

---

## Speed, Fewer API Calls & HTML Formatting (2026-12-24)

| Date | Step | Env | Command / Action | Result | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 2026-12-24 | Benchmark (before → after) | Disposable PG + synthetic HTTP | `python scripts/bench_local.py` | `hi`: `58.6→15.1 ms`, `cart`: `1015.3→992.8 ms`, `milk`: `2030.0→1006.6 ms`, `db/req`: `3–11→0.0` | Shortcuts + DB conn reuse + 5-min address cache |
| 2026-12-24 | Full local suite | Disposable PG (`55081`) | `pytest -q` + `ruff check` | `288 passed`, Ruff `All checks passed!` | 2 cart-header assertions updated |

---

## Phase 6: Privacy & Data Cleanup (2026-12-24)

| Date | Step | Env | Command / Action | Result | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 2026-12-24 | Full local suite | Disposable PG (`55081`) | `pytest -q` + `ruff check` + `git diff --check` | `282 passed in 35.51s`, Ruff `All checks passed!`, diff exit `0` | 24h inbox purge, disconnect wipe, sign-in timer expiry |
| 2026-12-24 | Live hosted verify | Vercel + Render (`dep-dcmhbtoae00c73ddkkc0`, `67e8355`) + Neon | Startup purge + live `/disconnect` | `older_than_24h`: `9→0`; `grocer_confirmed_connections`: `1→0` | Privacy page updated on Vercel |

---

## Phase 5: More Shopping — Parts 1 & 2 (2026-12-24)

| Date | Step | Env | Command / Action | Result | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 2026-12-24 | Part 1 — Probe (local + live) | Disposable PG + Render (`dep-dcm9siv40ujc73a73jf0`) | `POST /internal/phase5-probe` | `403` / `200 ok`, `tool_count: 17` | Zero `tools/call`; deleted in Ticket 04 (`404`) |
| 2026-12-24 | Part 1 — Full local suite | Disposable PG (`56988`) | `pytest -q` + `ruff check` | `241 passed in 25.36s`, Ruff `All checks passed!` | Multi-item add/remove (1–3 items) |
| 2026-12-24 | Part 1 — Live Groq eval (29 cases) | Real Groq (`25s` pacing) | `python -u scripts/eval_groq.py` | `29/29 (100.0%)`, `write_leaks=0`, `provider_errors=0`, `privacy_ok=True` | 11m41s total |
| 2026-12-24 | Part 2 — Probe (local + live) | Disposable PG + Render (`dep-dcmfviv40ujc73arcfm0`) | `POST /internal/part2-probe` | `403` / `200 ok` | `get_addresses` has no `lat`/`lng`; deleted in Ticket 07 (`404`) |
| 2026-12-24 | Part 2 — Full local suite | Disposable PG (`55081`) | `pytest -q` + `ruff check` | `262 passed in 52.57s`, Ruff `All checks passed!` | Addresses, orders, tracking, reorder preview, support handoff |
| 2026-12-24 | Part 2 — Targeted live Groq eval | Real Groq (`12s` pacing) | 8-case subset after prompt fix | `8/8` | `milk and bread` → `clarify` fixed |

---

## Phases 1–4: Earlier Milestones (2026-12-21 to 2026-12-23)

| Phase | Date | Key Evidence (from `STATUS.md`) |
| :--- | :--- | :--- |
| Phase 4 (Cart changes) | 2026-12-23 | Probe `200 ok` → deleted (`404`); full suite `218 passed in 20.42s`; live Groq eval `25/25 (100.0%)`, `write_leaks=0` |
| Phase 3 (Cart & bill) | 2026-12-23 | Probe `200 ok` → deleted (`404`); full suite `185 passed in 14.76s`; live `"show my cart"` confirmed in `@Grocerr_bot` |
| Phase 2 (Natural conversation) | 2026-12-23 | Full suite `160 passed in 13.43s`; live Groq eval `14/14 (100.0%)`, `write_leaks=0` |
| Phase 1 (First journey) | 2026-12-23 | Live hosted connect, confirm, and product reply in `@Grocerr_bot`; live `/disconnect` & refresh confirmed 2026-12-24 |
