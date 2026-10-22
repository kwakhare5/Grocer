# 02 — Animated iPhone Chat Mockup

Add `app/site/demo.js` and supporting classes/keyframes in `app/site/style.css`:
- Staggered pop-in animation for each message in the iPhone mockup.
- Animated typing indicator (`• • •`) briefly shown before each bot reply.
- Subtle tap pulse on inline Telegram buttons before continuing.
- Smooth auto-scroll inside `.chat-viewport` and clean restart loop.
- Pause loop when `document.hidden` is true.
- Under `prefers-reduced-motion: reduce`, render all messages statically with no typing indicator or timers.
- Zero inline styles and no new dependencies.
