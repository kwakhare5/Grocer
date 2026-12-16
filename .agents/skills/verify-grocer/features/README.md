# Grocer verification map

Use the [local skill](../SKILL.md) to launch a disposable database and run Doctor. Every drive constructs a fresh app from this checkout and uses its normal HTTP routes. No live account or Meta access is needed. To exercise every feature below, run `python .agents/skills/verify-grocer/scripts/verify-local.py drive all`.

| Driver ID | Feature |
|---|---|
| `connect` | [Landing, WhatsApp and Swiggy sign-in](connect.md) |
| `shopping` | [Find products, change the cart and read the bill](shopping.md) |
| `addresses` | [Manage saved delivery addresses](addresses.md) |
| `orders` | [Order history, delivery, reorder and support](orders.md) |
| `checkout-privacy` | [Checkout, deletion and recovery](checkout-privacy.md) |

Each file maps shopper actions to assertions at the HTTP and provider boundaries. A drive is local evidence, not a hosted check. Report the attempted entry point and the missing prerequisites for any unreachable hosted follow-up.
