# Landing, WhatsApp and Swiggy sign-in

The landing starts the WhatsApp handoff. Grocer verifies ownership, sends a Swiggy sign-in link to that sender, then lets the shopper return to chat.

## Sub-features

- `connect-landing`: Load the form and its assets.
- `connect-link`: Send the one-time chat code and receive one OAuth link.
- `connect-callback`: Complete sign-in once and store encrypted credentials.

## How to get to it (user POV)

Open the landing, enter the WhatsApp number, and send the prefilled Connect message. Open the Swiggy sign-in link from that chat and return after the callback.

## Driving it with the signed HTTP harness

Preconditions: Doctor passes; each case uses a fresh synthetic phone and provider response.

- Run `python .agents/skills/verify-grocer/scripts/verify-local.py drive connect`. The landing serves the form without embedding a phone number. A verified sender gets one link through the outbound transport. A valid callback reports the connection, stores encrypted tokens, and rejects state replay.

## Gotchas

The browser's opening of WhatsApp and actual device delivery need hosted proof. Local signing and OAuth exchange responses are synthetic.
