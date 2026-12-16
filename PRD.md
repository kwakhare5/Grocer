# Grocer product requirements

Any Swiggy Instamart shopper can build, pay for, and track an order in everyday English on WhatsApp. The website starts Connect. The rest of the shopping journey is in chat, with Swiggy UPI handling the payment itself.

## First release

- Connect the shopper's own account through a prefilled WhatsApp handoff. Acknowledge a shopping request before prompting for Connect, and resume it if still current after sign-in.
- Find products, show more options, manage saved addresses, add and remove products, change quantities, clear the cart, and show the complete bill.
- Approve checkout in WhatsApp, complete UPI payment, and see verified order and delivery status.
- See past orders and preview a reorder at today's prices and stock. See what matches, what changed, and what's unavailable before applying it. Ask before substituting.
- Offer support and privacy controls. Explain unsupported actions and point to Swiggy where possible. Let the shopper review any report and send it themselves.

The first release handles typed English, typos, brands, shorthand, corrections, and references to previous replies. For voice notes and photos, ask for the detail in text. Proactive alerts, savings tips, personalization, Hinglish, and media interpretation are deferred. Cancellation, coupons, or other actions outside the approved scope or an account's verified capabilities get an honest unsupported reply.

The landing page makes Connect the primary action, explains the handoff briefly, and links to Privacy and Proof. Show useful loading and failure states and let shoppers retry. On narrow screens, place the form before the decorative phone illustration. Keep the illustration outside the accessibility tree and support keyboard focus and reduced motion. The shared styles in `web/connect.css` own the visual tokens. Add the animated shopping demo after the complete shopper journey is verified.

## Shopping UX

Use buttons for short choices and accept clear everyday text for routine choices. Connect may populate its own token. Never require shoppers to type a code, numbered choice, keyword, or structured address.

Lead with one relevant available search result including brand, size, and verified price. Offer more. Apply a clear add, quantity change, or removal of a specific pack directly and show the verified bill, without an extra tap. If the pack or quantity is unclear, ask only about the missing detail. Require fresh consent before applying a change at a higher price than the shopper was quoted. Require one WhatsApp button tap to clear the entire cart. Keep exact confirmation for saving or deleting an address and deleting Grocer data.

Use the known default or only saved address, name it, and offer to change it. With several addresses and no default, ask once. Switching applies to the current shop unless the shopper asks to save a new default. Preserve intended items and recheck stock and prices.

Do clear independent actions even if a sibling fails. Ask about the unresolved part in the same reply. For a linked action, verify the stated condition before acting. Stale or ambiguous references cause no affected changes. If an item price rises after the shopper selects a quoted pack, ask before adding it. A returning shopper can resume from the current Swiggy cart after old chat context expires.

## Bills and checkout

Handle a shopping list in one turn. Combine eligible changes in one cart update and return one verified final bill. When confirmation is needed, show one preview for the combined change. Explain any item that could not be included.

Show the full verified bill after every successful cart change, whenever the shopper opens the cart, and before payment. Show one final bill for a batch. A complete bill includes verified items and quantities, delivery address, the returned store breakdown, all fees and discounts, and a provider total that reconciles in paise. If incomplete, show verified details and block payment. Approval requires a current WhatsApp button tap tied to the exact cart, address, payment choice, and total. The cap is ₹1,000 including fees and all stores. Approval expires after 10 minutes and any change requires a new tap.

Block further cart and checkout writes while payment is uncertain. Keep reads available and offer a status check. Confirm only from Swiggy evidence. Report each store result and offer a new bill and approval for a failed part only after proving it has no order or pending payment.

## Privacy and launch

Expire temporary chat, address, and order context within 24 hours. Keep explicit settings and account connection until changed, disconnected, or deleted. Disconnect ends Swiggy access and retains explicit preferences. Deletion clears Grocer data and disconnects, closing ordinary account access immediately. Keep only encrypted recovery access and the minimum information required to resolve a pending order or payment, then remove both. Explain that Swiggy maintains its own records.

Prove a complete new-shopper journey and a returning-shopper reorder before inviting users. Verify replay and uncertain payments cannot produce another order. Karan places the first real order. The pilot starts on free hosting. Measure real reply delays before proposing changes with cost.
