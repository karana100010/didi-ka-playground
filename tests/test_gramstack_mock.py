"""The trial card's routes against scripts/gramstack_mock.py, through the real `gramstack` SDK and the reference
connector (mTLS included). Skipped when the optional SDK is not installed."""
import sys
from urllib.request import Request, urlopen

import pytest

from conftest import ROOT, WS

pytest.importorskip('gramstack')
sys.path.insert(0, str(ROOT / 'scripts'))
import gramstack_mock  # noqa: E402

BASE = '/v1/gramstack/trial'


@pytest.fixture
def mock(client, tmp_path, monkeypatch):
    import gramstack_trial
    import settings
    path, state, servers = gramstack_mock.serve(tmp_path / 'gs', 0, 0, quiet=True)
    monkeypatch.setattr(settings, 'GRAMSTACK_SDK_FIXTURE', str(path))
    gramstack_trial.reset()
    yield state
    gramstack_trial.reset()
    for server in servers:
        server.shutdown()
        server.server_close()


def portal(url, action):
    urlopen(Request(f'{url}/{action}', data=b''), timeout=5).read()


def test_portal_signin_and_approve_then_one_fetch(client, mock):
    assert client.get(BASE, headers=WS).json() == {'ready': True, 'sdk': True, 'config': 'fixture', 'missing': []}
    started = client.post(f'{BASE}/start', json={'member_reference': 'member-12345'}, headers=WS).json()
    assert started['status'] == 'AUTHENTICATION_PENDING' and started['interaction_url'].startswith(mock.public_origin)
    rid, url = started['request_id'], started['interaction_url']
    assert 'Continue as member-12345' in urlopen(url, timeout=5).read().decode()
    portal(url, 'signin')
    assert client.get(f'{BASE}/{rid}', headers=WS).json()['status'] == 'CONSENT_PENDING'
    early = client.post(f'{BASE}/{rid}/fetch', headers=WS)
    assert early.status_code == 409 and early.json()['error']['code'] == 'consent_required'
    portal(url, 'approve')
    got = client.post(f'{BASE}/{rid}/fetch', headers=WS).json()
    assert got['rows'] == [{'membership_status': 'active'}] and got['receipt_id'] == 'receipt-1'
    assert client.get(f'{BASE}/{rid}', headers=WS).json()['status'] == 'COMPLETED'
    assert client.post(f'{BASE}/{rid}/fetch', headers=WS).json()['error']['code'] == 'retrieval_attempted'
    assert mock.fetches == 1


def test_rejected_in_portal_never_fetches(client, mock):
    started = client.post(f'{BASE}/start', json={'member_reference': 'member-67890'}, headers=WS).json()
    portal(started['interaction_url'], 'signin')
    portal(started['interaction_url'], 'reject')
    rid = started['request_id']
    assert client.get(f'{BASE}/{rid}', headers=WS).json()['status'] == 'REJECTED'
    assert client.post(f'{BASE}/{rid}/fetch', headers=WS).json()['error']['code'] == 'consent_required'
    assert mock.fetches == 0


def test_dropped_response_is_delivery_unknown(client, mock):
    mock.drop_next = True
    started = client.post(f'{BASE}/start', json={'member_reference': 'member-12345'}, headers=WS).json()
    portal(started['interaction_url'], 'signin')
    portal(started['interaction_url'], 'approve')
    rid = started['request_id']
    dropped = client.post(f'{BASE}/{rid}/fetch', headers=WS)
    assert dropped.status_code == 502 and dropped.json()['error']['code'] == 'delivery_unknown'
    assert client.get(f'{BASE}/{rid}', headers=WS).json()['status'] == 'DELIVERY_UNKNOWN'
    assert client.post(f'{BASE}/{rid}/fetch', headers=WS).json()['error']['code'] == 'retrieval_attempted'


def test_unknown_member_cannot_sign_in(client, mock):
    started = client.post(f'{BASE}/start', json={'member_reference': 'member-99999'}, headers=WS).json()
    page = urlopen(started['interaction_url'], timeout=5).read().decode()
    assert 'No member' in page and 'Continue as' not in page


def test_mock_reset_keeps_the_cached_token_working(client, mock):
    """Regression: "Forget all requests" on the mock page used to revoke the token the SDK had cached (HTTP 401)."""
    assert client.post(f'{BASE}/start', json={'member_reference': 'member-12345'}, headers=WS).status_code == 200
    urlopen(Request(f'{mock.public_origin}/_mock/reset', data=b''), timeout=5).read()
    again = client.post(f'{BASE}/start', json={'member_reference': 'member-12345'}, headers=WS)
    assert again.status_code == 200, again.json()


# --- consent in the chat (the mock's VOICE channel) ---

def voice(client, rid, step, body):
    return client.post(f'{BASE}/{rid}/voice/{step}', json=body, headers=WS)


def heard_notice(client, rid, language='hi'):
    shown = voice(client, rid, 'notice', {'language': language})
    assert shown.status_code == 200, shown.json()
    return shown.json()


def test_chat_consent_by_voice_then_one_fetch(client, mock):
    rid = client.post(f'{BASE}/start', json={'member_reference': 'member-12345'}, headers=WS).json()['request_id']
    assert voice(client, rid, 'notice', {'language': 'hi'}).json()['error']['code'] == 'wrong_state'  # sign in first
    assert voice(client, rid, 'authenticate', {'otp': '111111'}).json()['status'] == 'CONSENT_PENDING'
    notice = heard_notice(client, rid)
    assert 'सदस्यता' in notice['text'] and notice['notice_digest'].startswith('sha256:') and notice['language'] == 'hi'
    body = {'decision': 'approve', 'presentation_id': notice['presentation_id'], 'notice_digest': notice['notice_digest'],
            'heard': ['हाँ', 'हाँ पक्का'], 'channel': 'VOICE'}
    unconfirmed = voice(client, rid, 'decision', body)
    assert unconfirmed.status_code == 400 and unconfirmed.json()['error']['code'] == 'confirmation_required'
    assert voice(client, rid, 'decision', {**body, 'confirmation': 'yes'}).json()['status'] == 'CONSENTED'
    got = client.post(f'{BASE}/{rid}/fetch', headers=WS).json()
    assert got['rows'] == [{'membership_status': 'active'}] and mock.fetches == 1
    decision = mock.requests[rid]['decision']
    assert decision['channel'] == 'VOICE' and decision['heard'] == ['हाँ', 'हाँ पक्का'] and decision['language'] == 'hi'


def test_chat_consent_refused_never_fetches(client, mock):
    rid = client.post(f'{BASE}/start', json={'member_reference': 'member-67890'}, headers=WS).json()['request_id']
    voice(client, rid, 'authenticate', {'otp': '111111'})
    notice = heard_notice(client, rid, 'en')
    assert 'Do you allow this?' in notice['text']
    out = voice(client, rid, 'decision', {'decision': 'reject', 'presentation_id': notice['presentation_id'],
                                         'notice_digest': notice['notice_digest'], 'heard': ['no']})
    assert out.json()['status'] == 'REJECTED'
    assert client.post(f'{BASE}/{rid}/fetch', headers=WS).json()['error']['code'] == 'consent_required'
    assert mock.fetches == 0


def test_chat_consent_needs_the_notice_she_heard(client, mock):
    rid = client.post(f'{BASE}/start', json={'member_reference': 'member-12345'}, headers=WS).json()['request_id']
    voice(client, rid, 'authenticate', {'otp': '111111'})
    notice = heard_notice(client, rid)
    wrong = voice(client, rid, 'decision', {'decision': 'approve', 'confirmation': 'yes', 'presentation_id': notice['presentation_id'],
                                           'notice_digest': 'sha256:other'})
    assert wrong.status_code == 409 and wrong.json()['error']['code'] == 'notice_mismatch'


def test_chat_wrong_otp_locks_after_three(client, mock):
    rid = client.post(f'{BASE}/start', json={'member_reference': 'member-12345'}, headers=WS).json()['request_id']
    codes = [voice(client, rid, 'authenticate', {'otp': '000000'}).json()['error']['code'] for _ in range(3)]
    assert codes == ['otp_wrong', 'otp_wrong', 'otp_locked']
    assert client.get(f'{BASE}/{rid}', headers=WS).json()['status'] == 'DENIED'


def test_chat_unknown_member(client, mock):
    rid = client.post(f'{BASE}/start', json={'member_reference': 'member-99999'}, headers=WS).json()['request_id']
    assert voice(client, rid, 'authenticate', {'otp': '111111'}).json()['error']['code'] == 'unknown_member'


def test_chat_consent_on_a_gateway_without_voice(client, mock, monkeypatch):
    """The real gateway has no voice routes: the chat is told plainly instead of a bare 404."""
    rid = client.post(f'{BASE}/start', json={'member_reference': 'member-12345'}, headers=WS).json()['request_id']
    monkeypatch.setattr(gramstack_mock.Public, 'voice', lambda self, req, step, raw: (404, {'error': 'not_found'}))
    out = voice(client, rid, 'authenticate', {'otp': '111111'})
    assert out.status_code == 501 and out.json()['error']['code'] == 'voice_unsupported'


def test_open_request_survives_a_server_restart(client, mock):
    """uvicorn --reload restarts the server when any file changes; the chat's open request must carry on."""
    import gramstack_trial
    rid = client.post(f'{BASE}/start', json={'member_reference': 'member-12345'}, headers=WS).json()['request_id']
    voice(client, rid, 'authenticate', {'otp': '111111'})
    notice = heard_notice(client, rid)
    gramstack_trial.reset()  # what a restart does to the in-memory connectors
    out = voice(client, rid, 'decision', {'decision': 'approve', 'confirmation': 'yes', 'heard': ['han', 'han'],
                                         'presentation_id': notice['presentation_id'], 'notice_digest': notice['notice_digest']})
    assert out.status_code == 200, out.json()
    assert client.post(f'{BASE}/{rid}/fetch', headers=WS).json()['rows'] == [{'membership_status': 'active'}]
    gramstack_trial.reset()
    assert client.post(f'{BASE}/{rid}/fetch', headers=WS).json()['error']['code'] == 'retrieval_attempted'
    assert mock.fetches == 1
