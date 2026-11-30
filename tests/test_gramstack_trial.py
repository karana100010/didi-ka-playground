"""The GRAMStack trial card's routes: they drive the reference membership connector and never touch Didi.

A stub `gramstack` module stands in for the optional SDK, so these run without it. The real SDK is exercised by
tests/test_gramstack_sdk_example.py against the conformance fixture."""
import sys
import types

import pytest

from conftest import WS

BASE = '/v1/gramstack/trial'


class GramstackError(Exception):
    pass


class RemoteError(GramstackError):
    def __init__(self, status):
        super().__init__(f'remote {status}')
        self.status = status


class FakeClient:
    def __init__(self):
        self.state, self.created, self.fetches, self.fail_create = 'PENDING', 0, 0, False

    def create(self, key, body):
        if self.fail_create:
            raise GramstackError('gateway down')
        self.created += 1
        self.body = body
        return types.SimpleNamespace(request_id='req-1', interaction_url='https://gs.example/interactions/req-1')

    def status(self, request_id):
        return types.SimpleNamespace(status=self.state)

    def cancel(self, request_id):
        self.state = 'CANCELLED'
        return types.SimpleNamespace(status=self.state)

    def issue_grant(self, request_id, key):
        return 'grant-1'

    def retrieve(self, grant, fields):
        self.fetches += 1
        return types.SimpleNamespace(data={'membership_status': 'active'}, receipt_id='receipt-1')


@pytest.fixture
def no_sdk(monkeypatch):
    monkeypatch.setitem(sys.modules, 'gramstack', None)  # import gramstack -> ImportError
    monkeypatch.delitem(sys.modules, 'connectors.gramstack_example', raising=False)
    import gramstack_trial
    gramstack_trial.reset()
    yield
    gramstack_trial.reset()


@pytest.fixture
def fake(monkeypatch):
    stub = types.ModuleType('gramstack')
    stub.Client, stub.Config = object, dict
    stub.GramstackError, stub.RemoteError = GramstackError, RemoteError
    monkeypatch.setitem(sys.modules, 'gramstack', stub)
    monkeypatch.delitem(sys.modules, 'connectors.gramstack_example', raising=False)
    import gramstack_trial
    gramstack_trial.reset()
    client = FakeClient()
    gramstack_trial.use_client(client)
    yield client
    gramstack_trial.reset()


def start(client, ref='member-12345'):
    return client.post(f'{BASE}/start', json={'member_reference': ref}, headers=WS)


def test_not_ready_without_sdk_or_config(client, no_sdk):
    info = client.get(BASE, headers=WS).json()
    assert info['ready'] is False and info['sdk'] is False and info['missing'][0].startswith('gramstack SDK')
    refused = start(client)
    assert refused.status_code == 503 and refused.json()['error']['code'] == 'gramstack_off'


def test_ready_when_a_client_is_available(client, fake):
    assert client.get(BASE, headers=WS).json()['ready'] is True


def test_consented_flow_fetches_once(client, fake):
    started = start(client).json()
    assert started['interaction_url'].endswith('/interactions/' + started['request_id']) and started['status'] == 'PENDING'
    assert fake.body['resource'] == 'shg.membership' and fake.body['fields'] == ['membership_status']
    rid = started['request_id']
    assert client.get(f'{BASE}/{rid}', headers=WS).json()['status'] == 'PENDING'
    early = client.post(f'{BASE}/{rid}/fetch', headers=WS)
    assert early.status_code == 409 and early.json()['error']['code'] == 'consent_required'
    fake.state = 'CONSENTED'
    got = client.post(f'{BASE}/{rid}/fetch', headers=WS).json()
    assert got == {'request_id': rid, 'rows': [{'membership_status': 'active'}], 'receipt_id': 'receipt-1'}
    again = client.post(f'{BASE}/{rid}/fetch', headers=WS)
    assert again.status_code == 409 and again.json()['error']['code'] == 'retrieval_attempted'
    assert fake.fetches == 1


def test_cancel_then_fetch_is_refused(client, fake):
    rid = start(client).json()['request_id']
    assert client.post(f'{BASE}/{rid}/cancel', headers=WS).json()['status'] == 'CANCELLED'
    refused = client.post(f'{BASE}/{rid}/fetch', headers=WS)
    assert refused.status_code == 409 and refused.json()['error']['code'] == 'consent_required'
    assert fake.fetches == 0


def test_unknown_request_is_404(client, fake):
    for call in (lambda: client.get(f'{BASE}/nope', headers=WS), lambda: client.post(f'{BASE}/nope/fetch', headers=WS)):
        missing = call()
        assert missing.status_code == 404 and missing.json()['error']['code'] == 'unknown_request'


def test_gateway_error_is_502(client, fake):
    fake.fail_create = True
    failed = start(client)
    assert failed.status_code == 502 and failed.json()['error']['code'] == 'gramstack_unavailable'


@pytest.mark.parametrize('ref', ['a b', '', 'x' * 65])
def test_bad_member_reference_is_422(client, fake, ref):
    assert start(client, ref).status_code == 422 and fake.created == 0


def test_trial_never_touches_sources(client, fake):
    before = client.get('/v1/sources', headers=WS).json()['sources']
    rid = start(client).json()['request_id']
    fake.state = 'CONSENTED'
    client.post(f'{BASE}/{rid}/fetch', headers=WS)
    assert client.get('/v1/sources', headers=WS).json()['sources'] == before
