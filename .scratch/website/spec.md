# Website Spec — Grocer

## Goal
Build the Grocer website as the finished product with no "coming soon", "ordering paused", or pilot disclaimers.

## Visual Language
- Editorial pairing: `EB Garamond` headings (italic emphasis on the hero H1 only) and `DM Sans` body/UI/prices with `tabular-nums`. No mono font.
- Cool paper (`#fcfcfd`) and deep navy ink (`#08152e`) with flat matte editorial stages (`#f1f2f5`) and a solid deep-navy closing band.
- Zero inline styles; styling split cleanly across `app/site/base.css`, `app/site/phone.css`, and `app/site/sections.css`.
- Plain English copy (say "Swiggy sign-in" and "confirm in Telegram", never "OAuth" or "PKCE").

## Pages & Routes
- `/` (`app/site/index.html`): Header (`Connect Swiggy`), Hero with `SAFE` pill + animated Telegram-on-iOS mockup (`iPhone.webp` + `demo.js`), Statement + 3-item fact strip with icons, 3 Feature chapters (Text naturally, Real Swiggy bill, Tap-only confirmation), 3-step How it works split, interactive Safe-by-default gate toggle + 5 FAQ accordions, solid navy closing CTA, and 3-column footer.
- `/privacy` (`app/site/privacy.html`): 24h deletion, encrypted connections, `/disconnect`, what is/isn't sent to AI.
- `/terms` (`app/site/terms.html`): Swiggy as source of truth, physical tap required for orders.
- `404.html`: Matching header/brand fallback page.

## Verification
- `python -m pytest tests/test_website.py` and `ruff check app/website.py tests/test_website.py`.
- `node --check app/site/demo.js; node --check app/site/connect.js`.
- Zero inline styles and live browser check at `1440×900` and `390×844`.
