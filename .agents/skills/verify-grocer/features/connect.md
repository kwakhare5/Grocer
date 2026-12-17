# Connect

The retained page presents Connect forms. The default unconfigured app does not enable Connect; a separately configured app supports a synthetic handoff and OAuth journey.

## Sub-features

- Synthetic handoff, signed intake, deduplication, ordered processing and OAuth callback.

## How to get to it (user POV)

- Open `/` and select Connect Swiggy.

## Driving it with HTTP

Preconditions: the helper runs the unconfigured app. Do not submit real data.

- The helper sends a bodyless `POST /api/connect/start` directly to loopback; 404 confirms the endpoint is disabled in that instance, not that a handoff works.
- Run `tests/test_journey.py` with `JOURNEY_TEST_DATABASE_URL` targeting a newly created disposable loopback PostgreSQL database named `journey_test` and `GROCER_TEST_CONTAINER` set to that labeled container's ID, as described in README. The test installs only migrations 011–013 and scripts external provider boundaries; it verifies one OAuth link after duplicate signed messages and that the callback fails closed without exchanging credentials. Run `tests/test_consent.py` for the consent-enabled synthetic boundary; it installs migrations 011�016, uses scripted providers, and does not verify real WhatsApp delivery. Never follow the generated links.
- In a browser with all non-loopback requests blocked, select `[data-open-connect]`, enter `123` in `#phone`, submit `#connect-form`, and check `#form-error` says `Enter a valid 10-digit Indian mobile number.` No request should be sent.
- To exercise the blocked submission, enter synthetic `6000000000` and submit; check the local `POST /api/connect/start` is 404 and `#form-error` says `We couldn’t start your connection. Please try again.` Repeat using `#phone-inline`, `#connect-form-inline`, and `#error-inline`. No handoff should occur.

## Gotchas

- Do not use real providers or hosted services during verification. The URL guard does not prove a database is disposable. Do not follow the external Privacy and Proof links.
