# Grocer Product Requirements

## Goal and audience

Grocer lets regular Swiggy Instamart shoppers build, pay for, and track a grocery order in English over WhatsApp. It makes repeat grocery shopping easier by preserving what the shopper asked for and making reordering simple. The full scope ships together. Start with a small invite list after the first verified order and expand toward 35 users based on actual pilot results.

## The conversation is the interface

Shoppers talk to Grocer in everyday English throughout the journey: connect or reconnect, search, manage addresses and the cart, review the bill, pay, check orders and delivery, reorder, update preferences, get help, or delete data. They can refer to the last result or something already in the cart. They never have to learn commands, copy codes, type option numbers, or format personal details for a parser. Buttons and links can save a step. The WhatsApp payment approval tap is required. The website can send a prefilled sign-in handoff without asking the shopper to read, remember, or retype its token.

Act on clear requests after checking the latest relevant Swiggy state. If a message contains independent requests, do the clear parts, say what happened, and ask one focused question about what remains. When the shopper makes actions depend on each other, resolve all needed details before changing anything. If context is stale or more than one item fits, name the relevant choices and ask in plain English. An unclear request cannot change the cart, address, account, or payment state.

Accept delivery details in normal messages. Ask only for required information that is missing or ambiguous. Show the address and action back before saving or deleting it. A confirmation applies only to the specific current action. A generic acknowledgment or a stale reply never authorizes a destructive action.

The examples in this document are samples of everyday English. The same behavior must work when shoppers use their own wording, refer to the previous reply, correct themselves, or combine requests. Ask for the one missing detail when a request could mean more than one thing. A payment approval tap and exact-target confirmations still apply where required.

Handle a shopping list in one turn. Combine eligible changes in one cart update and return one verified final bill. When confirmation is needed, show one preview for the combined change. Explain any item that could not be included.

## Customer tips

Offer one short tip at a useful moment if live Swiggy data supports a concrete benefit. Examples include a cheaper comparable pack, better price per unit in the same unit, an availability alternative, or a lower confirmed payable total. Use the current address, pack, quantity, and availability. For a delivery-fee suggestion, show the required spend and net benefit only if Swiggy confirms the rule applies to this cart and gives enough evidence to calculate both totals. Otherwise omit the tip. Never invent offers, mutate a cart to test a hypothetical, apply a tip automatically, or use purchase history without the agreed consent.

## Keep shopping easy

Across the website, WhatsApp, and the backend, use sensible defaults and carry forward choices shoppers have already made. Show the choice and make it easy to change. Ask only when Grocer cannot make useful progress safely, or when the shopper needs to give approval or consent.

## Landing page preview

Give Karan one stable, bookmarkable Vercel URL to start Swiggy Connect independently. The hero says that Grocer brings Instamart shopping to WhatsApp and gives **Connect Swiggy** the main action. Keep the Grocer bag shape and use the green accent, light surfaces, and system sans defined in [DESIGN.md](DESIGN.md). Use [21st.dev](https://21st.dev/) as inspiration for a hero that puts the product in view.

For this version, use a static phone visual and show the steps to connect. Defer the shopping conversation demo until the full project is complete. Then have the messages animate automatically, with a readable static view for people who prefer reduced motion.

The connection form opens WhatsApp with the existing prefilled message. The shopper sends it to receive their personal sign-in link. The existing allowlisted Swiggy callback remains at `https://grocerr.vercel.app/`. Keep the preview entry separate from the current production landing. Shopper-facing errors should explain how to retry the connection without exposing account details or sign-in codes.

## Connect and manage addresses

- The website explains what Grocer does and starts Swiggy Connect. Shopping and account management happen in WhatsApp.

- Connect the shopper's own Swiggy account through the allowlisted Grocer Vercel URL. Refresh the session when possible, otherwise offer a new connect link.
- Remember the shopper's chosen default delivery address in Grocer and name it when shopping starts. If there is no usable default, use the only saved address if there is one. If several remain, ask once and remember the choice. If there are none, direct the shopper to add one in Swiggy until address management is available in Grocer. An address switch applies to the current shop unless the shopper asks to make it the default.
- List, select, add, and delete saved addresses. Explain that changing an existing address requires adding a new one and then deleting the old one.
- When the address changes, preserve the intended list, recheck stock and prices, and show the differences. Ask before replacing any item.

## Shop and reorder

- Search by product and pack size. Lead with the most relevant available result when the request is broad. If the requested product or pack has no confirmed match, say so and show the best available alternative as an option. Show the brand, pack size, and live price for the selected address. Offer more options on request. If there is too little information to search, ask one focused question. A search suggestion never changes the intended list or cart by itself.
- Add, remove, change quantities, and clear the cart. Read the current cart before writing because the update replaces the full cart. If an outside edit is detected during the flow, pause and show the latest cart before overwriting anything.
- Show items, quantities, delivery address, all fees, and the full total before asking for approval.
- Let shoppers look up past orders and build a cart from past orders or Swiggy's frequently ordered items. Verify current prices and availability.

## Checkout and payment

- Show the available UPI option. Require a WhatsApp button tap to approve the exact items, quantities, delivery address, payment choice, and full total. A text reply cannot approve checkout.
- Apply the ₹1,000 cap to the entire approved checkout, including fees and every store. Ask the shopper to edit the cart if it exceeds the cap.
- Approval expires after 10 minutes. Any change to an approved detail invalidates the button. Show the new bill and ask for a new tap. Duplicate taps cannot start another checkout.
- Hand off payment to Swiggy's UPI flow. Confirm the order only when Swiggy confirms it. While payment is pending, check its status and tell the shopper what is known. Block additional orders and payment attempts for that checkout.
- Before offering a retry, reconcile against order history, the current cart, and available payment status. Explain a confirmed failure in plain English. If the result remains unclear, keep retries blocked.
- For a multi-store cart, show each store's order result. If only part succeeds, offer a fresh approval for the failed part only after verifying it has no order and no pending payment.

## Track and get help

- Show order history, current status, and the latest available delivery estimate. Send each reported milestone once for orders placed through Grocer. Let shoppers switch those messages off.
- Explain failures in plain English without exposing credentials, internal IDs, or raw errors. Help the shopper prepare an error report for Swiggy and let them choose whether to send it.
- Return an honest unsupported reply for unavailable actions. For cancellation, direct the shopper to Swiggy customer care at 080-67466729, as listed in the Instamart order-history reference.

## Personalization and privacy

- Ask once before using past orders for personalized suggestions. A shopper can skip or turn off personalization and still request history or reorder directly.
- Look up history when needed for a suggestion. Keep the opt-in setting and only the preferences the shopper explicitly asks to remember. Let shoppers see, change, and delete those preferences.
- Wipe Grocer chat messages after 24 hours. When a shopper asks to delete their data, clear Grocer's saved data and disconnect Swiggy after the existing consent checks. During an active order, delete chat and preferences immediately, explain any data kept to resolve payment or delivery, and remove it once resolved. Explain that records held by Swiggy are separate.

## Out of scope

Cancellation inside Grocer, direct address editing, coupons, refunds, returns, tipping, ratings, Swiggy One, Food, Dineout, Scenes, recipe planning, Hinglish, sending orders to someone else, COD, and expansion beyond the pilot size.

## External checks

The [Swiggy Instamart reference](https://mcp.swiggy.com/builders/docs/reference/instamart/) listed 16 tools on Dec 8, 2026. Confirm the account-specific tool and payment availability, production access, and applicable order and gateway limits before inviting shoppers.

- Use only the payment options returned for the current cart. Follow Swiggy's polling intervals and confirm only after terminal payment success if Swiggy has not already confirmed the order.
- Order history covers the last 15 days. Use Swiggy's Go To Items alongside order history when the shopper has opted in to suggestions.
- Live tracking requires delivery coordinates, which the published address and order-history schemas do not guarantee. Structured delivery polling uses order and address IDs, and live ETA may be disabled on some accounts. Verify the fallback before promising live ETA.
- Honor HTTP 429 Retry-After. If a cart update is unconfirmed, read the cart before retrying.

## Acceptance and launch

- Prove each supported journey from ordinary WhatsApp messages and follow-ups, without a command list or shopper-facing codes. Verify clear and ambiguous requests, independent and conditional changes, stale references, and verified versus unavailable savings evidence.
- Record proof for each agreed journey. Test reconnect, address changes, outside cart edits, stale approvals, the cap, duplicate taps, pending and failed UPI, uncertain results, partial orders, duplicate delivery events, opt-out, data expiry, and deletion during an active order.
- Karan completes the first real order and checks the bill, UPI payment, receipt, and tracking before invitations begin. Confirm that invited shoppers can connect under the approved Swiggy setup.
- During the pilot, measure whether shoppers can build an accurate cart and complete an order without help, and whether they return for a second shop.

## Cart and full bill — approved slice (2026-12-11)

A shopper can view the current Swiggy cart, add a chosen available pack, remove an item, change its quantity, or clear the cart in WhatsApp. A search result is only a suggestion until the shopper explicitly chooses an action. Identify the item and quantity clearly; ask when the request is ambiguous. Show confirmed changes and report an uncertain outcome honestly.

Swiggy remains authoritative for the cart, stock, address, prices, fees and total. Before each replacement write, read the current cart and build the replacement from that fresh state, preserving unrelated items. Process each shopper's accepted requests in order and serialize writes. Compare the fresh cart with the last relevant snapshot; if an outside change is detected, stop, show the latest cart and obtain the shopper's direction before another write. Ask the shopper to repeat the edit against the latest cart. A read immediately before a write cannot prevent an outside edit in the intervening provider call; use a provider conditional-write mechanism if available, and otherwise state this limitation rather than claiming perfect conflict detection.

After an unconfirmed write, read the cart before any retry or later write; do not blindly repeat it. If the outcome cannot be established, pause writes and explain how to retry safely. Respect Swiggy's rate limits and reconnect rules. Never invent a fee or total: show the current address, each item and quantity, all returned fees and the provider's full total, including store breakdowns where returned. If the complete bill is unavailable, say so and do not present a partial amount as the final total.

Finish the remaining address-management work from ticket 2: list, select, add and delete saved addresses; changing an address means adding a new one and deleting the old one. Confirm a deletion with the shopper, and preserve the intended shopping list and recheck availability and prices after a switch. Do not replace an item without consent. Validate provider capabilities and required address fields before finalizing the interaction; explain any unavailable action honestly.

Checkout, payment, checkout approval and orders are outside this slice and stay locked. Verify normal safe flows using the approved tester and providers after the necessary permissions are granted; use local tests for conflicts, uncertain outcomes, concurrency and other difficult failures. Ask separately before any live Swiggy cart access or changes and before any order. Do not store addresses or cart snapshots longer than required by the existing privacy rules.

## Further planning decisions (2026-12-11)

- If live ETA is unavailable, show the latest confirmed status, explain that the ETA is unavailable, and direct the shopper to Swiggy for more detail.
- For a reorder into an existing cart, preview current matches and skipped items; merge after explicit acceptance and keep unrelated cart items. Never silently substitute.
- Begin the pilot with up to five invited shoppers. Review cart accuracy, completed orders, repeat use, and unresolved errors before expanding toward 35. Karan still places the first real order before invitations.
- If payment remains unclear after permitted provider checks, explain that the result is unknown, direct the shopper to Swiggy for help, and keep checkout attempts blocked until reliable evidence resolves it.
