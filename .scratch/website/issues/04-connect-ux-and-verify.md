# 04 — Connect UX & Verification

- Verify `app/site/connect.js` uses the agreed plain-English states: `Connect Swiggy` (idle), `Opening Swiggy…` (loading), clear error + `Try again` (error).
- Update `tests/test_website.py` to cover `/`, `/privacy`, `/terms`, and key finished-product sections.
- Run targeted checks: `python -m pytest tests/test_website.py -q` and `python -m ruff check app/website.py tests/test_website.py`.
