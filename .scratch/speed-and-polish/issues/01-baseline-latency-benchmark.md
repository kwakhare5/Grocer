# 01: Baseline latency and API-call benchmark

**What to build:** Add a repeatable local benchmark script measuring p50/p95 latency (`ms`) and exact outbound call counts (DB connects, Groq HTTP calls, Swiggy HTTP calls) across core messages (`hi`, `cart`, `milk`, `orders`, `addresses`), and record the "before" baseline.

**Blocked by:** None (can start immediately).

**Status:** done

- [x] A standalone benchmark script runs cleanly against disposable local PostgreSQL and deterministic synthetic Groq/Swiggy HTTP boundaries (zero secrets, zero personal data, zero live calls).
- [x] Reports aggregate p50/p95 latency in milliseconds plus exact DB connect count, Groq call count, and Swiggy call count per scenario (`hi`, `cart`, `milk`, `orders`, `addresses`).
- [x] Baseline "before" numbers are recorded cleanly for comparison in Ticket 05.
- [x] Ruff passes on the new script.

## Baseline ("before", disposable local PostgreSQL + synthetic HTTP)

```
scenario       p50_ms   p95_ms   db/req  groq/req  swiggy/req
hi               58.6     59.3      3.0       1.0         0.0
cart           1015.3   1023.7      7.0       1.0         1.0
milk           2030.0   2048.5     11.0       1.0         2.0
orders         1002.9   1021.9      7.0       1.0         1.0
addresses      1012.2   1022.0      7.0       1.0         1.0
```
