# Grocer deletion-first handoff

The attached worktree is `C:/Users/kwakh/.codex/worktrees/grocer-deletion-first/Grocer` on `codex/grocer-deletion-first`, based on local main `d7494f5`. Do not touch `D:/Grocer` or its original staged deletion. Swiggy's unused index is deleted here; the full reference and migrations stay. No push, PR, merge, deployment or real writes authorized.

Read [STATUS.md](../STATUS.md) for candidate and provider evidence. The preview factory leaves typed shopping off unless `GROCER_PREVIEW_SHARED_SHOPPING` is explicitly enabled with preview Groq; do not set it on the hosted preview. The catalog/bill and cart candidate is exercised through signed local WhatsApp requests. Restore no retired reference or route just to make a fixture pass.

The [verifier](../.agents/skills/verify-grocer/SKILL.md) describes launch, doctor, drive, evidence and cleanup. Do not run multiple signed test processes against one database: per-shopper advisory locks are database-wide, even with isolated fixture schemas. Use a disposable loopback PostgreSQL database only. Never copy release credentials into this worktree.

Replay fixed the local privacy false positive, but correction and conditional latency remain unqualified. After the prompt change the Groq-only correction run scored 0/3; the frozen cases now replay with `--model-only --corrections`. Final local result: 369 passed; mapped verifier: 37 passed. Block cutover: exact catalog follow-up/conditional add, general mixed private/public handling, and the remaining account/recovery migration still need parity. No live Meta, account writes or checkout checks were run.
