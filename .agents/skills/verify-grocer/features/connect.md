# Connect

The retained page presents Connect forms, but the new backend does not yet implement their submission.

## Sub-features

- Connect submission is pending R2.

## How to get to it (user POV)

- Open `/` and select Connect Swiggy.

## Driving it with HTTP

Preconditions: R2 must implement `/api/connect/start`. It is absent in R1; do not submit real data.

- The helper sends a bodyless `POST /api/connect/start` directly to loopback; 404 confirms the endpoint is absent, not that a handoff works.
- In a browser with all non-loopback requests blocked, select `[data-open-connect]`, enter `123` in `#phone`, submit `#connect-form`, and check `#form-error` says `Enter a valid 10-digit Indian mobile number.` No request should be sent.
- To exercise the blocked submission, enter synthetic `6000000000` and submit; check the local `POST /api/connect/start` is 404 and `#form-error` says `We couldn’t start your connection. Please try again.` Repeat using `#phone-inline`, `#connect-form-inline`, and `#error-inline`. No handoff should occur.

## Gotchas

- No provider or hosted services are authorized for R1. Do not follow the external Privacy and Proof links during local verification.
