# 04: Active 10-minute timer eviction for sign-in attempts

**What to build:** Evict expired sign-in attempts automatically after 10 minutes using a background daemon timer (matching **Pending Connection** and disconnect confirmations) instead of waiting for a future sign-in request to prune them.

**Blocked by:** None (can start immediately).

**Status:** done

- [x] Each new sign-in attempt starts a 10-minute daemon timer that removes the attempt on expiry without requiring any incoming request.
- [x] Consuming an attempt cancels its timer cleanly, and a timer-start failure cleans up the entry before re-raising.
- [x] Expired attempts cannot be consumed and are absent from internal tracking once the timer fires (verified with a short test lifetime or controlled timer behavior).
- [x] Targeted pytest and Ruff pass.
