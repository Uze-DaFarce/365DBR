# Delivery Zoomed — EPIC FAILED / MOTHBALLED / DANGEROUS

> **WARNING: DO NOT USE IN PRODUCTION OR RELY ON THIS APP.**
>
> - **Status:** **Epic Failed, Mothballed, and Dangerous** (archived as of 2026-12-23).
> - **Why:** Repeated real-world reliability failures caused late deliveries and contributed to job loss.
> - **Policy:** Retained in the repo solely as a read-only archive in case someone later wants to inspect or rebuild from scratch. **Do not spend tokens, time, or engineering effort maintaining or extending this app.**
> - **Cross-App Safety Fix Applied (`sw.js` v21):** Previously, `sw.js` deleted *every* cache on the `mt-sin.ai` origin (`k !== CACHE_NAME`), wiping `365DBR` (`dbr-data-v1`) Bible verses and `mts-tts-v1` offline voices. `sw.js` is now strictly prefix-scoped (`delivery-zoomed-`) so accidental loads cannot harm other apps.
