"""The GRAMStack trial card on the connect page: one membership-status request through the reference connector.

Trial only. Nothing here adds a source, writes the consent ledger or the wallet, or reaches Didi. Connectors live in
memory by request_id; each open request's grant key and whether a fetch was tried are also kept in
{settings.LOCAL}/gramstack-trial.json, so a server restart (uvicorn --reload) does not lose a request mid-conversation
and never allows a second fetch.
"""
import base64
import json
import os
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from pathlib import Path
from threading import Lock

import settings
from connectors import ConnectorError

ENV_CONFIG = {  # gramstack.Config field -> settings name
    'public_origin': 'GRAMSTACK_PUBLIC_ORIGIN', 'token_url': 'GRAMSTACK_TOKEN_URL',
    'client_id': 'GRAMSTACK_CLIENT_ID', 'client_secret': 'GRAMSTACK_CLIENT_SECRET',
    'data_origin': 'GRAMSTACK_DATA_ORIGIN', 'data_server_name': 'GRAMSTACK_DATA_SERVER_NAME',
    'ca_file': 'GRAMSTACK_CA_FILE', 'certificate_file': 'GRAMSTACK_CERT_FILE', 'key_file': 'GRAMSTACK_KEY_FILE',
}

_lock = Lock()
_connectors = {}
_client = None


def reset():
    global _client
    with _lock:
        _connectors.clear()
        _client = None
        _token['value'] = None


def use_client(client):
    """Tests hand in a fake SDK client."""
    global _client
    _client = client


def _sdk():
    try:
        import gramstack
        from connectors.gramstack_example import GramstackMembershipConnector
    except ImportError:
        return None, None
    return gramstack, GramstackMembershipConnector


def _config():
    """('fixture' | 'env' | None, config dict or None, [missing settings])."""
    if settings.GRAMSTACK_SDK_FIXTURE:
        return 'fixture', None, []
    missing = [name for name in ENV_CONFIG.values() if not getattr(settings, name)]
    if not missing:
        return 'env', {field: getattr(settings, name) for field, name in ENV_CONFIG.items()}, []
    if len(missing) < len(ENV_CONFIG):  # a gateway half set up: name what is left
        return None, None, missing
    return None, None, ['GRAMSTACK_SDK_FIXTURE or the GRAMSTACK_* gateway settings']


def availability():
    gramstack, _ = _sdk()
    source, _, missing = _config()
    if _client is not None:
        source, missing = source or 'injected', []
    if not gramstack:
        missing = ['gramstack SDK (pip install -r requirements-gramstack-example.txt)', *missing]
    return {'ready': not missing, 'sdk': bool(gramstack), 'config': source, 'missing': missing}


def _off(message):
    return ConnectorError('gramstack_off', message, 503)


def _unavailable(error):
    return ConnectorError('gramstack_unavailable', f'GRAMStack did not answer: {error}', 502)


def _load_config():
    """The gramstack.Config fields, from the fixture file or the GRAMSTACK_* settings."""
    source, config, missing = _config()
    if not source:
        raise _off('GRAMStack is not configured: set ' + ', '.join(missing) + '.')
    if source == 'fixture':
        try:
            config = json.loads(Path(settings.GRAMSTACK_SDK_FIXTURE).read_text())
        except (OSError, ValueError) as error:
            raise _off(f'Could not read GRAMSTACK_SDK_FIXTURE: {error}') from error
        config.pop('issuer', None)
        config.pop('redirect_url', None)
    return config


def client():
    global _client
    gramstack, _ = _sdk()
    if not gramstack:
        raise _off('The GRAMStack SDK is not installed on this server.')
    with _lock:
        if _client is None:
            config = _load_config()
            try:
                _client = gramstack.Client(gramstack.Config(**config))
            except (TypeError, gramstack.GramstackError) as error:
                raise _off(f'Could not set up the GRAMStack client: {error}') from error
        return _client


def _state_path():
    return Path(settings.LOCAL) / 'gramstack-trial.json'


def _saved():
    try:
        return json.loads(_state_path().read_text())
    except (OSError, ValueError):
        return {}


def _remember(request_id, **fields):
    """Under _lock. Merge fields into this request's saved entry (mode 0600; holds no secrets beyond the grant key)."""
    saved = _saved()
    saved[request_id] = {**saved.get(request_id, {}), **fields}
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as out:
        json.dump(dict(list(saved.items())[-200:]), out)
    os.replace(tmp, path)


def _connector(request_id):
    with _lock:
        found = _connectors.get(request_id)
        entry = None if found else _saved().get(request_id)
    if found:
        return found
    if not entry:
        raise ConnectorError('unknown_request', 'This trial request is not open on the server. Start a new trial request.', 404)
    if entry.get('attempted'):  # a restart must not reopen the one retrieval attempt
        raise ConnectorError('retrieval_attempted', 'This request already tried its one retrieval.', 409)
    sdk = client()
    _, Connector = _sdk()
    with _lock:
        found = _connectors.setdefault(request_id, (sdk, Connector(sdk, request_id, entry['grant_key'])))
    return found


def _guard(work):
    """SDK errors outside the connector's own rows() become a plain 502."""
    gramstack, _ = _sdk()
    try:
        return work()
    except gramstack.GramstackError as error:
        raise _unavailable(error) from error


def start(member_reference):
    sdk = client()
    _, Connector = _sdk()
    grant_key = f'trial-grant-{uuid.uuid4()}'
    accepted, connector = _guard(lambda: Connector.request_consent(
        sdk, member_reference=member_reference, purpose=settings.GRAMSTACK_TRIAL_PURPOSE,
        retention_policy_id=settings.GRAMSTACK_TRIAL_RETENTION,
        create_key=f'trial-create-{uuid.uuid4()}', grant_key=grant_key))
    with _lock:
        _connectors[accepted.request_id] = (sdk, connector)
        _remember(accepted.request_id, grant_key=grant_key)
    return {'request_id': accepted.request_id, 'interaction_url': accepted.interaction_url,
            'status': getattr(accepted, 'status', 'PENDING')}


def check(request_id):
    sdk, _ = _connector(request_id)
    return {'request_id': request_id, 'status': _guard(lambda: sdk.status(request_id)).status}


def fetch(request_id):
    _, connector = _connector(request_id)
    try:
        rows = connector.rows('shg.membership', ['membership_status'])  # raises the connector's own ConnectorErrors
    finally:
        if getattr(connector, '_attempted', True):  # only a real retrieval attempt uses up the request
            with _lock:
                _remember(request_id, attempted=True)
    return {'request_id': request_id, 'rows': rows, 'receipt_id': connector.receipt_id}


def cancel(request_id):
    _, connector = _connector(request_id)
    return {'request_id': request_id, 'status': _guard(connector.cancel).status}


# --- consent in the chat (VOICE channel) -----------------------------------------------------------------------------
# GRAMStack's design has the product present the platform's exact notice by voice and send a structured decision bound
# to the authenticated member and that notice (GRAMStack docs/content/architecture/04-consent.md). Only the local mock
# (scripts/gramstack_mock.py) implements it; the real gateway answers 404 and the chat says so.

VOICE_ERRORS = {  # gateway error -> (code, status, message)
    'authentication_failed': ('otp_wrong', 403, 'That code is not right.'),
    'unknown_member': ('unknown_member', 403, 'GRAMStack has no member with this number.'),
    'notice_mismatch': ('notice_mismatch', 409, 'The notice changed. Hear it again before deciding.'),
    'confirmation_required': ('confirmation_required', 400, 'Approval needs an explicit second yes.'),
    'wrong_state': ('wrong_state', 409, 'This request is not waiting for that step.'),
}
_token = {'value': None}


def _gateway_token(config, fresh=False):
    if _token['value'] and not fresh:
        return _token['value']
    basic = base64.b64encode(f"{config['client_id']}:{config['client_secret']}".encode()).decode()
    sent = Request(config['token_url'], data=urlencode({'grant_type': 'client_credentials'}).encode(),
                   headers={'Authorization': f'Basic {basic}', 'Content-Type': 'application/x-www-form-urlencoded'})
    try:
        with urlopen(sent, timeout=10) as reply:
            _token['value'] = json.loads(reply.read())['access_token']
    except (HTTPError, URLError, OSError, ValueError, KeyError) as error:
        raise _unavailable(f'token: {error}') from error
    return _token['value']


def _voice(request_id, step, body):
    """POST {public_origin}/v1/access-requests/{id}/voice/{step} as the consumer. Returns the JSON reply."""
    _connector(request_id)  # only requests this server opened
    config = _load_config()
    url = f"{config['public_origin'].rstrip('/')}/v1/access-requests/{request_id}/voice/{step}"
    for attempt in (0, 1):
        sent = Request(url, data=json.dumps(body).encode(), method='POST', headers={
            'Authorization': f'Bearer {_gateway_token(config, fresh=attempt == 1)}', 'Content-Type': 'application/json'})
        try:
            with urlopen(sent, timeout=10) as reply:
                return json.loads(reply.read())
        except HTTPError as error:
            if error.code == 401 and attempt == 0:
                continue
            try:
                detail = json.loads(error.read())
            except ValueError:
                detail = {}
            if error.code in (404, 405):
                raise ConnectorError('voice_unsupported', 'This GRAMStack takes consent only in its own portal, not in '
                                     'the chat. Use the mock GRAMStack (scripts/gramstack_mock.py) for chat consent.', 501)
            code, status, message = VOICE_ERRORS.get(detail.get('error'), ('gramstack_unavailable', 502, None))
            if 'tries_left' in detail:
                code = 'otp_wrong' if detail['tries_left'] else 'otp_locked'
                message = f"{message} Tries left: {detail['tries_left']}."
            raise ConnectorError(code, message or f'GRAMStack did not answer: HTTP {error.code}', status) from error
        except (URLError, OSError, ValueError) as error:
            raise _unavailable(error) from error


def voice_authenticate(request_id, otp):
    return {'request_id': request_id, 'status': _voice(request_id, 'authenticate', {'otp': otp})['status']}


def voice_notice(request_id, language):
    return _voice(request_id, 'notice', {'language': language})


def voice_decide(request_id, decision, presentation_id, notice_digest, confirmation, heard, channel):
    reply = _voice(request_id, 'decision', {
        'decision': decision, 'presentation_id': presentation_id, 'notice_digest': notice_digest,
        'confirmation': confirmation, 'heard': heard, 'channel': channel})
    return {'request_id': request_id, 'status': reply['status']}
