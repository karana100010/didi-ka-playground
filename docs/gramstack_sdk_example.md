# GRAMStack Python SDK example

**Reference only.** This example shows how an application can use the GRAMStack
Python SDK for one explicitly approved membership-status disclosure. It is
invoked separately from the voice bot's tools, routes, and source configuration.

## Install and configure

From the repository root, install the optional SDK in your virtual environment.

```sh
python -m pip install -r requirements-gramstack-example.txt
```

The platform operator supplies registered consumer OAuth credentials, approved
resource and purpose settings, and client certificates for the private mTLS data
endpoint. Load the credentials from backend configuration. See the
[Python SDK guide](https://docs.gramstack.try-dough.com/developers/sdks/python).

## Request, hand off, and retrieve

Run with `PYTHONPATH=server` from the repository root. The names below represent
backend configuration and an existing product request. Keep both idempotency keys
stable for that request.

```python
from gramstack import Client, Config
from connectors.gramstack_example import GramstackMembershipConnector

client = Client(Config(
    public_origin=gateway_origin,
    token_url=token_url,
    client_id=consumer_client_id,
    client_secret=consumer_client_secret,
    data_origin=private_data_origin,
    data_server_name=data_tls_name,
    ca_file=ca_path,
    certificate_file=client_certificate_path,
    key_file=client_key_path,
))

accepted, connector = GramstackMembershipConnector.request_consent(
    client,
    member_reference=member_reference,
    purpose=approved_purpose,
    retention_policy_id=approved_retention_policy_id,
    create_key=create_idempotency_key,
    grant_key=grant_idempotency_key,
)
# Present accepted.interaction_url to the person in the product UI.

# Later, after they approve the exact notice in the GRAMStack portal:
rows = connector.rows("shg.membership", ["membership_status"])
receipt_id = connector.receipt_id
```

The connector checks the platform's consent state, requests a grant, and uses
the SDK to fetch the single approved field. A voice conversation or the
playground's local consent ledger does not grant platform disclosure authority.
Call `connector.cancel()` before starting a fresh request with a changed scope.

The example tracks the attempt in one connector instance. An application that
runs across processes or restarts must persist its retrieval-attempt state
before sending the data request. After an uncertain result, check platform
status and evidence before taking another action.

## Run the example tests

Use the local TLS/mTLS fixture from a GRAMStack checkout. In a terminal with the
example SDK installed, run the fixture and leave it running during the tests.

```sh
umask 077
fixture_dir=$(mktemp -d)
python /path/to/GRAMStack/sdk/conformance/server.py "$fixture_dir/config.json"
```

In another terminal from this repository, install `requirements-dev.txt` and
run the tests with the fixture's config path.

```sh
GRAMSTACK_SDK_FIXTURE=/path/to/fixture/config.json python -m pytest -q tests/test_gramstack_sdk_example.py
```

The tests cover the portal handoff, consent gate, refusal and cancellation,
exact field scope, one-use retrieval, and a disconnected response. Stop the
fixture and remove its temporary directory after the tests.

## Try it from the connect page

The connect page has a **GRAMStack (trial)** card that drives this connector through
`server/gramstack_trial.py` and the `/v1/gramstack/trial` routes. It is a trial only:
it adds no source and nothing it fetches reaches Didi. Install the SDK, then set either
`GRAMSTACK_SDK_FIXTURE` (the fixture's `config.json`) or the `GRAMSTACK_*` gateway
settings listed in `.env.example`. Without them the card stays disabled and names what is
missing. Open trial requests live in server memory, so a restart forgets them. The flow,
step by step, is in `docs/gramstack_trial_dataflow.html`.

### Without a GRAMStack checkout: the local mock

`scripts/gramstack_mock.py` is a local stand-in for GRAMStack (not the real platform). It
speaks the SDK's contract, serves a consent portal where you sign in as the member and
allow or refuse, and runs the data endpoint over mTLS with throwaway certificates. It also
answers the conformance fixture's control routes, so the example tests above run against it.

```sh
.venv/bin/python scripts/gramstack_mock.py          # gateway + portal on :8901, data on :8902
GRAMSTACK_SDK_FIXTURE=~/.didi_playground/gramstack-mock/config.json \
  .venv/bin/uvicorn main:app --app-dir server --reload --port 8800
```

Mock members: `member-12345` (active), `member-67890` (inactive), `member-00001` (active).
Its page at http://127.0.0.1:8901/ lists requests and can drop the next data response to
try the `delivery_unknown` path. Restart the playground after restarting the mock, because
the mock makes new certificates and credentials each time.

### Joining in the chat (consent by voice, mock only)

Open `/chat` with nobody logged in (or `/chat?join=hi` / `?join=en`) and press **हिंदी में जुड़ें** or **Join in
English**. Didi asks for the member number, the member says the one-time code (mock: `111111`), Didi reads
GRAMStack's exact notice aloud with Bhashini TTS and listens with Bhashini ASR (typing works too). A yes is
confirmed with a second yes, then Didi fetches and says the membership status. Nothing is saved or reaches Didi's
answers.

The decision goes to GRAMStack as a structured record bound to the notice it rendered (`presentation_id`,
`notice_digest`, the words heard, channel `VOICE` or `TEXT`): the VOICE channel in GRAMStack's design
(`docs/content/architecture/04-consent.md`). Only `scripts/gramstack_mock.py` implements it
(`POST /v1/access-requests/{id}/voice/{authenticate,notice,decision}`). The real gateway takes consent only in its
own portal, so against it the chat says "voice_unsupported" and the connect-page card remains the way in.
