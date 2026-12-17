# Landing page

A visitor can reach the retained Grocer landing page and its stylesheet.

## Sub-features

- Landing HTML and local stylesheet are reachable.

## How to get to it (user POV)

- Open `/` on the local app.

## Driving it with HTTP

Preconditions: install the local dependencies and run the helper described in the skill.

- The helper requests `/` and `/assets/connect.css`, `/assets/connect.js`, `/assets/logo-mark.svg`; all must return 200 with expected content types and the HTML must reference the assets.

## Gotchas

- This HTTP check does not prove browser rendering, external fonts, or the Connect flow.
