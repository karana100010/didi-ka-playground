# GRAMStack Trial Button Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A trial-only "GRAMStack (trial)" card on `connect.html` that drives `GramstackMembershipConnector` end to end.

**Architecture:** A new `server/gramstack_trial.py` owns SDK config, the in-memory `request_id → connector` map and
error mapping. Thin `/v1/gramstack/trial` routes in `main.py` call it. `connect.js` renders the card. Nothing touches
sources, the consent ledger, the wallet or Didi.

**Tech Stack:** FastAPI, optional `gramstack` SDK, vanilla ES modules (`api.js` helpers), pytest.

**Spec:** `docs/superpowers/specs/2026-11-09-gramstack-trial-button-design.md` · diagram `docs/gramstack_trial_dataflow.html`

## Global Constraints

- The SDK stays optional: the app and every existing test must import and run without `gramstack` installed.
- Card copy: title "GRAMStack (trial)", note "Trial only — does not add a source or share anything with Didi.", button "Try GRAMStack".
- Requested scope is fixed by the connector: `shg.membership` / `membership_status`, single use, 300 s.
- Errors reach the browser as `{'error': {'code', 'message'}}` via the existing `ConnectorError` handler.
- Fixture config drops `issuer` and `redirect_url` before `gramstack.Config(**config)`, as in `tests/test_gramstack_sdk_example.py`.

## Review Focus

1. SDK not installed or no config: `GET /v1/gramstack/trial` says what's missing, and other routes return 503 `gramstack_off`, never a 500.
2. Unknown or forgotten `request_id` (e.g. after a server restart): 404 `unknown_request` with "Start a new trial request.".
3. SDK raises on `create`, `status` or `cancel` (gateway down): 502 `gramstack_unavailable`, not a stack trace.
4. Bad member reference (empty, spaces, >64 chars): 422 from validation before any SDK call.
5. Fetch pressed twice: second returns 409 `retrieval_attempted` (connector's own guard), and the card says so.

---

### Task 1: Server module and routes

**Files:**
- Modify: `server/settings.py` (append GRAMStack env block)
- Create: `server/gramstack_trial.py`
- Modify: `server/main.py` (routes after the `/v1/llm/probe` section)
- Modify: `.env.example` (document the env vars)
- Test: `tests/test_gramstack_trial.py`

**Interfaces:**
- Produces: `GET /v1/gramstack/trial` → `{'ready': bool, 'sdk': bool, 'config': 'fixture'|'env'|None, 'missing': [str]}`
- `POST /v1/gramstack/trial/start {member_reference}` → `{'request_id', 'interaction_url', 'status': 'PENDING'}`
- `GET /v1/gramstack/trial/{request_id}` → `{'request_id', 'status'}`
- `POST /v1/gramstack/trial/{request_id}/fetch` → `{'rows': [...], 'receipt_id'}`
- `POST /v1/gramstack/trial/{request_id}/cancel` → `{'request_id', 'status'}`
- Module: `availability() -> dict`, `start(member_reference: str) -> dict`, `check(request_id) -> dict`,
  `fetch(request_id) -> dict`, `cancel(request_id) -> dict`, `use_client(client | None)` (test hook), `reset()`.

- [ ] **Step 1: Write the failing tests.** Install a stub `gramstack` module in `sys.modules` (classes `Client`,
  `Config`, `GramstackError`, `RemoteError(status)`), so the real connector imports. `FakeClient` implements
  `create/status/issue_grant/retrieve/cancel` with a settable status and a fetch counter. Tests:
  - `test_not_ready_without_sdk_or_config`: with no stub and no env → `ready is False`, `'gramstack SDK' in missing`; `POST start` → 503 `gramstack_off`.
  - `test_consented_flow_fetches_once`: start → `interaction_url` ends with `/interactions/<id>`; status PENDING; fetch → 409 `consent_required`; set CONSENTED; fetch → `rows == [{'membership_status': 'active'}]`, `receipt_id == 'receipt-1'`; fetch again → 409 `retrieval_attempted`; `fake.fetches == 1`.
  - `test_cancel_then_fetch_is_refused`: cancel → `status == 'CANCELLED'`; fetch → 409 `consent_required`; `fake.fetches == 0`.
  - `test_unknown_request_is_404`: `GET /v1/gramstack/trial/nope` → 404 `unknown_request`.
  - `test_gateway_error_is_502`: `create` raises `GramstackError` → 502 `gramstack_unavailable`.
  - `test_bad_member_reference_is_422`: `'a b'` and `''` → 422; `fake.created == 0`.
  - `test_trial_never_touches_sources`: after a full consented flow, `GET /v1/sources` lists no new source.
- [ ] **Step 2:** `pytest tests/test_gramstack_trial.py -q` → FAIL (404s / import error).
- [ ] **Step 3: Implement.** Settings: `GRAMSTACK_SDK_FIXTURE`, `GRAMSTACK_PUBLIC_ORIGIN`, `GRAMSTACK_TOKEN_URL`,
  `GRAMSTACK_CLIENT_ID`, `GRAMSTACK_CLIENT_SECRET`, `GRAMSTACK_DATA_ORIGIN`, `GRAMSTACK_DATA_SERVER_NAME`,
  `GRAMSTACK_CA_FILE`, `GRAMSTACK_CERT_FILE`, `GRAMSTACK_KEY_FILE`, `GRAMSTACK_TRIAL_PURPOSE` (default
  `credit_eligibility`), `GRAMSTACK_TRIAL_RETENTION` (default `terms-v1`). The module imports the SDK and connector
  lazily and builds one client, cached. Idempotency keys are `trial-create-<uuid4>` / `trial-grant-<uuid4>`. A `Lock`
  guards the map. SDK errors outside `rows()` are mapped to `ConnectorError('gramstack_unavailable', …, 502)`. Routes
  use `run_in_threadpool`. The body model has `member_reference: str = Field(pattern=r'^[A-Za-z0-9._-]{1,64}$')`.
- [ ] **Step 4:** `pytest tests/test_gramstack_trial.py -q` → PASS, then the full `pytest -q` → no new failures.
- [ ] **Step 5:** Commit `feat: GRAMStack trial routes around the membership connector`.

### Task 2: Trial card on the connect page

**Files:**
- Modify: `web/connect.html` (new `<section class="card" id="gramstack-trial">` after the source-tabs card; bump `connect.js?v=`)
- Modify: `web/connect.js` (card logic at the end)
- Modify: `docs/gramstack_sdk_example.md` (a "Try it from the connect page" paragraph linking the diagram)

**Interfaces:**
- Consumes: the Task 1 routes, `api`, `h`, `busy`, `errorNotice`, `toast` from `/api.js`.

- [ ] **Step 1:** Card markup: eyebrow "Trial", title, note, `Try GRAMStack` button (disabled with the `missing` list
  when `ready` is false). Clicking reveals a member reference input (default `member-12345`) and **Start**.
- [ ] **Step 2:** After Start: the status line, the **Open GRAMStack portal ↗** link (`target=_blank rel=noopener`),
  **Check status**, **Cancel** and **Fetch membership status** (enabled when the status is CONSENTED/AUTHORIZED).
  The result line shows `membership_status = … · receipt …`. Errors go through `errorNotice`, with the code shown.
- [ ] **Step 3: Verify.** Start uvicorn with the stub-free app. The card renders disabled with the "missing" text. Take a
  headless Chrome screenshot of `/connect` and eyeball it. With the fixture configured, run the four scenarios by hand.
- [ ] **Step 4:** Commit `feat: GRAMStack trial card on the connect page`.
