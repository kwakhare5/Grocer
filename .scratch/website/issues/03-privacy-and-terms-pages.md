# 03 — Privacy & Terms Pages

Add standalone pages styled with the existing `app/site/style.css`:
- `app/site/privacy.html` (`/privacy`): plain-English DPDP privacy policy (24h data wipe, encrypted credentials, `/disconnect`, what is/isn't sent to AI).
- `app/site/terms.html` (`/terms`): plain-English terms (Swiggy as source of truth, assistant role, tap-to-order confirmation).
- Wire `/privacy` and `/terms` routes in `app/website.py` (and static routing in `vercel.json` if needed).
- Zero inline styles.
