# 01: Faster, rate-limit-safe Swiggy transport

**What to build:** Make normal Swiggy requests responsive and compliant with Swiggy's gateway guidance: use 1-second serial spacing instead of the blind 25-second sleep, reuse one initialized Swiggy session for the active access token in memory, allowlist read-only `get_cart`, and surface HTTP `429` (`Retry-After`) and JSON-RPC `-32000` immediately as an honest rate-limit reply without sleeping or retrying blindly. Bulk live evaluations keep 25-second pacing.

**Blocked by:** None (can start immediately).

**Status:** ready-for-agent

- [ ] Normal Swiggy calls enforce `1.0` second minimum spacing inside the serial lock instead of `25` seconds.
- [ ] Repeated calls with the same active access token reuse the cached protocol version and tool list (skipping redundant initialize and tool-list requests); at most one token's session is held in memory, and token change or authorization failure clears the cache cleanly.
- [ ] `get_cart` is allowlisted alongside `get_addresses` and `search_products`; write tools remain rejected before any outbound call.
- [ ] HTTP `429` (parsing numeric seconds or HTTP-date `Retry-After` as a bounded optional wait hint, never sleeping) and JSON-RPC error `-32000` raise a distinct rate-limit error without retrying.
- [ ] Shopping replies honestly when Swiggy rate-limits a request.
- [ ] Standalone live evaluation pacing remains at `25` seconds.
- [ ] Targeted pytest suite (HTTP boundary fakes) and Ruff pass.
