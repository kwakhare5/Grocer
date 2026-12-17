# Interactive landing controls

Visitors can navigate the retained landing page and explore its demonstrations. These are examples, not live shopping.

## Sub-features

- Section navigation and mobile drawer.
- Search, address and architecture demo tabs.
- Tool filter and quick-jump palette.

## How to get to it (user POV)

- Open `/` in a browser against the verifier's own local server.

## Driving it with browser

Preconditions: start your own loopback server and doctor it as in the parent skill. Block all non-loopback requests in the browser before navigation, including fonts; do not follow external Privacy or Proof links. Capture screenshots and action/result notes.

- At mobile viewport width, click `#mobile-menu-btn`; `#mobile-drawer` becomes visible and `aria-expanded` is `true`. Click its Features link and verify the drawer closes.
- Click `[data-tab-group="search"][data-tab="more"]`; verify it has `aria-selected="true"` and `[data-panel-group="search"] [data-panel="more"]` is visible. Repeat with address/work and arch/guards.
- Fill `#tool-filter` with `cart`; matching chips in `#tool-chip-grid` get `is-match` and nonmatches `is-dim`. Clear it and verify both classes disappear.
- Press Ctrl+K (Cmd+K on macOS); `#palette-modal` opens. Fill `#palette-input` with `Safety`, check its matching entry remains visible and another is hidden; press Escape and check the palette closes.

## Gotchas

- These browser steps are recipes, not evidence of a completed browser pass. The verifier helper itself drives HTTP only. Never use a shared server or allow off-loopback requests.
