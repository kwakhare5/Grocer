# 04: Live Groq holdout evaluation and online slice gate

**What to build:** Add a standalone live Groq evaluation runner (excluded from `pytest`) containing a 12–15 phrase synthetic holdout set spanning all five intents, quantity/price/stock questions, soft statements, Indian/Hinglish terms, typos, multi-item requests, and explicit writes. Run it against the real Groq free tier paced at least 25 seconds apart, record redacted results in `STATUS.md`, and stop for operator approval before deploying to Render or sending a real Telegram message.

**Blocked by:** 03: Production Groq wiring and fail-closed startup

**Status:** done-awaiting-deploy-approval

- [x] Evaluation runner is standalone (never runs during normal `pytest`), reads `GROQ_API_KEY` from the environment without printing it, makes zero Swiggy calls, and sends zero Telegram messages.
- [x] Holdout set has 12–15 synthetic everyday phrases covering: product/price/stock/pack questions, soft statements (*"I need milk"*), Indian/Hinglish terms and typos, vague requests, multi-item requests, explicit writes, unsupported cart/order reads, and greetings/help.
- [x] Real Groq evaluation runs paced at least 25 seconds between requests and reports per-category pass counts plus redacted summary metrics.
- [x] Pass criteria verified: **0%** write-like or invalid phrases turning into writes/tool calls, **>= 90%** intent match, **100%** failure fallback behavior (verified by synthetic error test plus real eval summary).
- [x] Dated command and redacted synthetic vs live Groq results are recorded in `STATUS.md`, separating local proof from hosted proof.
- [ ] Hard gate: do NOT deploy to Render or send a real Telegram message until Karan reviews the evaluation results and approves deployment.
