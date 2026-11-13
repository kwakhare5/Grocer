# 03: Exact whole-message shortcuts and 5-minute address cache

**What to build:** Skip Groq AI for ~25 exact whole-message quick phrases (help, cart/bill, orders, addresses, tracking) and cache Swiggy's saved address response in memory for 5 minutes to eliminate redundant `get_addresses` round-trips and 1-second waits.

**Blocked by:** None (can start immediately).

**Status:** done

- [x] Normalized exact whole-message matching handles the agreed ~25 shortcuts (case-insensitive, trailing `?`/`!`/`.` stripped) directly in Python with zero Groq calls: help (`hi`, `hello`, `hey`, `help`, `what can you do`), cart/bill (`cart`, `my cart`, `show cart`, `show my cart`, `view cart`, `bill`, `my bill`, `show bill`, `mera cart`), orders (`orders`, `my orders`, `show orders`, `show my orders`, `last order`, `past orders`), addresses (`addresses`, `my addresses`, `show addresses`, `show my addresses`, `address`, `change address`), and tracking (`track`, `track order`, `track my order`, `delivery status`).
- [x] Substring/mixed messages (`"remove milk from cart"`, `"show cart and checkout"`, `"milk"`, `"doodh"`, `"add 2 bread"`) never match a shortcut and continue going to Groq unchanged.
- [x] Saved `get_addresses` responses cache in memory for 5 minutes per connection snapshot, clearing immediately on snapshot change, address switch, `/disconnect`, reconnect, or restart — and bypassing cache before final cart writes (and on explicit `"show my addresses"`).
- [x] Targeted pytest and Ruff pass, proving 0 Groq calls on shortcuts, no hijacking of mixed commands, cache hits within 5 min, and invalidation on expiry/switch/disconnect/reconnect.
