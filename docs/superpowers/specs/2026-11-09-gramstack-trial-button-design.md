# GRAMStack trial button — short design

**Date:** 2026-11-09 · **Size:** small change

## Intent
Let someone try the new GRAMStack membership connector (`server/connectors/gramstack_example.py`) from the
playground UI: check that GRAMStack is reachable and see the consent handoff end to end. It is a **trial only**:
nothing it fetches feeds Didi, the sources list, or the local consent ledger.

## Approaches
- **A. Admin-only test panel:** safest, but hidden behind the admin login.
- **B. One-shot health check (create + cancel):** smallest, but shows no handoff or fetch.
- **C. Trial button on `connect.html`:** **chosen.** Visible where data gets connected. Clearly labelled as a
  trial so nobody mistakes it for a data source.

## Design
**UI (`web/connect.html`, `web/connect.js`).** Below the source tabs, a small card titled
"GRAMStack (trial)" with a muted note: "Trial only — does not add a source or share anything with Didi."
One **Try GRAMStack** button opens the flow inline:

```
GRAMStack (trial)                               [Try GRAMStack]
Member reference [member-12345]   [Start]
Status: PENDING   → Open GRAMStack portal ↗     [Check status] [Cancel]
Status: CONSENTED                               [Fetch membership status]
Result: membership_status = active · receipt receipt-1
```

Errors show as one plain line, using the connector's code (`consent_required`, `retrieval_attempted`,
`delivery_unknown`, `gramstack_unavailable`, …).

**Server (`server/main.py` + new `server/gramstack_trial.py`).** Routes under `/v1/gramstack/trial`:
- `GET  /` reports whether it can run: is the SDK installed, and is it configured?
- `POST /start {member_reference}` calls `GramstackMembershipConnector.request_consent` with fixed trial purpose
  and retention values and fresh idempotency keys, and returns `request_id`, `interaction_url`.
- `GET  /{request_id}` returns the platform status.
- `POST /{request_id}/fetch` runs `connector.rows('shg.membership', ['membership_status'])` and returns the rows and receipt id.
- `POST /{request_id}/cancel` calls `connector.cancel()`.

Connectors are held in memory per `request_id`, in one process, as the connector's docstring requires. A
restart loses them, which is acceptable for a trial.

**Configuration.** The SDK stays optional (`requirements-gramstack-example.txt`). Config comes from either
`GRAMSTACK_SDK_FIXTURE` (the local conformance fixture's `config.json`, with `issuer`/`redirect_url` dropped as
in the tests) or `GRAMSTACK_*` env vars for a real gateway (public origin, token URL, client id/secret, data
origin, TLS name, CA/cert/key paths), documented in `.env.example`. When the SDK or config is missing, the card
stays visible but disabled, and says what's missing.

## Non-goals
- No GRAMStack data in Didi's answers, sources, wallet, or consent ledger.
- No persistence of trial requests; no multi-process safety.

## Left to the builder
Exact env var names, polling vs. manual "Check status" (manual by default), and tests. Route tests should
use a stubbed connector so they run without the SDK. The existing `tests/test_gramstack_sdk_example.py` stays
as the fixture-backed check.
