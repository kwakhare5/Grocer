# Grocer design system

Grocer helps people shop Swiggy Instamart through WhatsApp. The light landing page explains that in one sentence and makes Connect the first useful action. It uses the large type, quiet navigation, and restrained surfaces of the supplied [21st.dev reference](https://21st.dev/) as inspiration. The layout, content, and product visual are Grocer's own.

## Color

| Role | Color | Use |
| --- | --- | --- |
| Canvas | #FAFBF8 | Warm, light page background |
| Surface | #FFFFFF | Connect form and text surfaces |
| Ink | #101815 | Headings, body text, phone frame |
| Muted | #4C5C53 | Help, captions, and supporting text |
| Accent | #257B40 | Primary button, headline accent, and focus ring |
| Accent hover | #1B5930 | Primary button hover |
| Accent mark | #03A94E | Bright Grocer logo |
| Accent soft | #EAF7EC | Pale phone panel |
| Border | #D9E5DB | Panel and section dividers |
| Field border | #78887E | Visible input boundary |
| Error | #A32A20 | Short error text with an explicit explanation |

Match the lightness and strength of the earlier blue in green. Use the deeper green for actions and text, paired with white on the primary button. Use the brighter green for the Grocer bag mark.

## Type, spacing and layout

Use system sans-serif, with Segoe UI as the Windows fallback. Keep the wordmark shape and use bold, tightly spaced display lettering. Headline size runs from 40 to 78 px. Body text starts at 16 px and help text at 13 px. Keep the 10 px control radius and 24 px panel radius. Use hairline panel borders and keep shadows limited to the phone illustration.

Center the headline. Put the working Connect form to the left of a static upright Grocer phone on larger screens. On narrow screens, put the form before the phone. Use a minimal header, short sign-in instructions, and links to Privacy and Proof. Keep the illustrated phone out of the accessibility tree and serve visible keyboard focus and reduced-motion options.

## Product behavior

- The Connect form retains the existing Vercel and Render handoff and lets shoppers retry when a request fails.
- Use the current logo on the phone screen. The animated shopping demo comes after the complete shopper journey is verified.
- Verify the landing in mobile and desktop layouts. Check keyboard access, visible loading and failure states, and the real WhatsApp and Swiggy handoff after publishing.

## Shopper conversation target

Use the agreed journey and policies in [PRD-REDESIGN.md](PRD-REDESIGN.md). Prefer a short result and one focused question. Offer buttons for short choices and accept a clear text choice where safe. Do not require typed codes, keywords, numeric menus or an address template. Show selected product, pack size and relevant verified price. Show the full verified bill on cart views and after successful changes, including one final bill for a batch. Use the payment approval button only after showing the exact bill. Provide useful loading, empty, uncertain and failed states.
