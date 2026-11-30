"""A local stand-in for GRAMStack, for the connect page's trial card. Not GRAMStack: a mock with throwaway keys.

It speaks the same contract the real `gramstack` SDK checks (version 0.3.0), so the real SDK and the reference
connector run unchanged against it:

  public gateway  http://127.0.0.1:8901   OAuth token, access requests, status, grant, cancel, and the consent portal
  data endpoint   https://127.0.0.1:8902  TLS 1.3, client certificate required (mTLS), one retrieval per grant

On start it writes throwaway certificates and a fixture-style config.json (default ~/.didi_playground/gramstack-mock)
and prints the GRAMSTACK_SDK_FIXTURE line to give the playground. It also serves the conformance fixture's control
routes (/_fixture/reset, /_fixture/status, /_fixture/counts), so tests/test_gramstack_sdk_example.py runs against it.

    .venv/bin/python scripts/gramstack_mock.py [--dir DIR] [--port 8901] [--data-port 8902]
"""
import argparse
import base64
import datetime as dt
import html
import json
import hashlib
import secrets
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

VERSION = '0.3.0'
DATA_SERVER_NAME = 'data.gramstack.mock'
CLIENT_ID = 'didi-playground-trial'
# The mock registry: member reference -> membership status. Anyone else is "not found" in the portal.
MEMBERS = {'member-12345': 'active', 'member-67890': 'inactive', 'member-00001': 'active'}
TERMINAL = {'COMPLETED', 'DELIVERY_UNKNOWN', 'REJECTED', 'DENIED', 'WITHDRAWN', 'EXPIRED', 'FAILED', 'CANCELLED'}
OTP = '111111'  # the mock's one-time code, as in GRAMStack's eSignet fixtures
OTP_TRIES = 3
NEXT = {'AUTHENTICATION_PENDING': 'open_interaction', 'CONSENT_PENDING': 'await_consent', 'CONSENTED': 'issue_grant',
        'AUTHORIZED': 'retrieve'}


def now():
    return dt.datetime.now(dt.timezone.utc)


def iso(moment):
    return moment.isoformat(timespec='seconds')


class Mock:
    """All state, behind one lock. Requests, idempotency replies, tokens and grants live in memory."""

    def __init__(self, public_origin, client_secret):
        self.public_origin, self.client_secret = public_origin, client_secret
        self.lock = threading.Lock()
        self.tokens = set()  # survive reset: clients cache their OAuth token, as against the real gateway
        self.reset()

    def reset(self, mode=None):
        """Forget requests, grants and counters. Issued access tokens stay valid."""
        with self.lock:
            self.requests, self.replies, self.grants = {}, {}, {}
            self.fetches, self.receipts, self.drop_next = 0, 0, mode == 'disconnect'

    def _set(self, req, status):
        req['status'], req['version'] = status, req['version'] + 1

    def status_body(self, req):
        if req['status'] not in TERMINAL and now() > req['expires_at']:
            self._set(req, 'EXPIRED')
        return {'request_id': req['id'], 'status': req['status'], 'version': req['version'],
                'next_action': NEXT.get(req['status'], 'none'), 'expires_at': iso(req['expires_at'])}

    def create(self, body):
        req_id = 'req-' + secrets.token_hex(4)
        self.requests[req_id] = {'id': req_id, 'body': body, 'status': 'AUTHENTICATION_PENDING', 'version': 1,
                                 'created_at': now(), 'expires_at': now() + dt.timedelta(minutes=15), 'receipt': None,
                                 'otp_tries': 0, 'presentations': {}, 'decision': None}
        return {'request_id': req_id, 'status': 'AUTHENTICATION_PENDING',
                'status_url': f'{self.public_origin}/v1/access-requests/{req_id}',
                'interaction_url': f'{self.public_origin}/interactions/{req_id}',
                'expires_at': iso(self.requests[req_id]['expires_at'])}


NOTICES = {
    'en': ('Didi ka Playground is asking GRAMStack for your {fields}, from the {registry} register, for {purpose}. '
           'It can be read only once, within {minutes} minutes, and is kept under policy {policy}. '
           'Do you allow this? Please say yes or no.'),
    'hi': ('दीदी का प्लेग्राउंड GRAMStack से आपकी {fields} माँग रहा है, {registry} रजिस्टर से, {purpose} के लिए। '
           'यह सिर्फ़ एक बार, {minutes} मिनट के अंदर ली जा सकती है, और नीति {policy} के तहत रखी जाएगी। '
           'क्या आप इसकी अनुमति देती हैं? हाँ या नहीं बोलिए।'),
}
WORDS = {'en': {'membership_status': 'SHG membership status', 'credit_eligibility': 'checking credit eligibility'},
         'hi': {'membership_status': 'SHG सदस्यता की स्थिति', 'credit_eligibility': 'कर्ज़ की पात्रता जाँचने'}}


def notice_text(body, language):
    """The exact notice the platform renders for this request, in one language."""
    words = WORDS[language]
    return NOTICES[language].format(
        fields=', '.join(words.get(f, f) for f in body['fields']), registry={'lokos': 'LokOS'}.get(body['registry'], body['registry']),
        purpose=words.get(body['purpose'], body['purpose']), minutes=max(1, int(body['access']['valid_for_seconds']) // 60),
        policy=body['recipient_terms']['retention_policy_id'])


def make_certs(folder: Path):
    """A throwaway CA, a server certificate for DATA_SERVER_NAME and a client certificate, all signed by the CA."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    def name(cn):
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])

    def write(path, key, cert):
        (folder / f'{path}.pem').write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        if key:
            target = folder / f'{path}.key'
            target.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                 serialization.NoEncryption()))
            target.chmod(0o600)

    start, end = now() - dt.timedelta(minutes=5), now() + dt.timedelta(days=30)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca = (x509.CertificateBuilder().subject_name(name('GRAMStack mock CA')).issuer_name(name('GRAMStack mock CA'))
          .public_key(ca_key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(start)
          .not_valid_after(end).add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .sign(ca_key, hashes.SHA256()))
    write('ca', None, ca)

    def leaf(path, cn, usage, san=None):
        key = ec.generate_private_key(ec.SECP256R1())
        builder = (x509.CertificateBuilder().subject_name(name(cn)).issuer_name(ca.subject).public_key(key.public_key())
                   .serial_number(x509.random_serial_number()).not_valid_before(start).not_valid_after(end)
                   .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                   .add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
                   .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False))
        if san:
            builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(san)]), critical=False)
        write(path, key, builder.sign(ca_key, hashes.SHA256()))

    leaf('server', DATA_SERVER_NAME, ExtendedKeyUsageOID.SERVER_AUTH, DATA_SERVER_NAME)
    leaf('client', CLIENT_ID, ExtendedKeyUsageOID.CLIENT_AUTH)


# --- the public gateway: OAuth, the access-request API, the portal and the fixture controls -----------------------

class Public(BaseHTTPRequestHandler):
    mock: Mock = None
    server_version = 'GRAMStackMock/0.1'

    def log_message(self, fmt, *args):
        print('gateway', fmt % args, flush=True)

    def _send(self, status, body, kind='application/json', headers=()):
        raw = body if isinstance(body, bytes) else (json.dumps(body).encode() if kind == 'application/json' else body.encode())
        self.send_response(status)
        self.send_header('Content-Type', kind + ('; charset=utf-8' if kind.startswith('text/') else ''))
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        if kind == 'application/json':
            self.send_header('Gramstack-Contract-Version', VERSION)
        for key, value in headers:
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(raw)

    def _body(self):
        return self.rfile.read(int(self.headers.get('Content-Length') or 0))

    def _bearer(self):
        sent = self.headers.get('Authorization', '')
        return sent.startswith('Bearer ') and sent[7:] in self.mock.tokens

    def do_GET(self):
        path = self.path.split('?')[0].rstrip('/') or '/'
        parts = path.strip('/').split('/')
        if path == '/':
            return self._send(200, self.index(), 'text/html')
        if path == '/_fixture/counts':
            return self._send(200, {'fetches': self.mock.fetches})
        if parts[:1] == ['interactions'] and len(parts) == 2:
            return self.portal(parts[1])
        if parts[:2] == ['v1', 'access-requests'] and len(parts) == 3:
            if not self._bearer():
                return self._send(401, {'error': 'invalid_token'})
            with self.mock.lock:
                req = self.mock.requests.get(parts[2])
                return self._send(200, self.mock.status_body(req)) if req else self._send(404, {'error': 'not_found'})
        return self._send(404, {'error': 'not_found'})

    def do_POST(self):
        path = self.path.split('?')[0].rstrip('/')
        parts = path.strip('/').split('/')
        raw = self._body()
        if path == '/oauth/token':
            return self.token(raw)
        if parts[:1] == ['_fixture']:
            return self.fixture(parts[1] if len(parts) > 1 else '', raw)
        if parts[:1] == ['_mock']:
            return self.control(parts[1] if len(parts) > 1 else '', raw)
        if parts[:1] == ['interactions'] and len(parts) == 3:
            return self.decide(parts[1], parts[2])
        if parts[:2] != ['v1', 'access-requests']:
            return self._send(404, {'error': 'not_found'})
        if not self._bearer():
            return self._send(401, {'error': 'invalid_token'})
        key = self.headers.get('Idempotency-Key')
        with self.mock.lock:
            if key and (path, key) in self.mock.replies:
                return self._send(*self.mock.replies[(path, key)])
            reply = self.api(parts[2:], raw)
            if key and 200 <= reply[0] < 300:
                self.mock.replies[(path, key)] = reply
        return self._send(*reply)

    def token(self, raw):
        expected = 'Basic ' + base64.b64encode(f'{CLIENT_ID}:{self.mock.client_secret}'.encode()).decode()
        form = parse_qs(raw.decode())
        if self.headers.get('Authorization') != expected or form.get('grant_type') != ['client_credentials']:
            return self._send(401, {'error': 'invalid_client'})
        token = secrets.token_urlsafe(24)
        with self.mock.lock:
            self.mock.tokens.add(token)
        return self._send(200, {'access_token': token, 'token_type': 'Bearer', 'expires_in': 3600})

    def api(self, rest, raw):
        """Under the lock. Returns (status, body)."""
        mock = self.mock
        if not rest:
            try:
                body = json.loads(raw)
            except ValueError:
                return 400, {'error': 'invalid_json'}
            return 201, mock.create(body)
        req = mock.requests.get(rest[0])
        if not req:
            return 404, {'error': 'not_found'}
        mock.status_body(req)  # applies expiry
        action = rest[1] if len(rest) > 1 else ''
        if action == 'cancel':
            if req['status'] not in TERMINAL:
                mock._set(req, 'CANCELLED')
            return 200, mock.status_body(req)
        if action == 'voice':
            return self.voice(req, rest[2] if len(rest) > 2 else '', raw)
        if action == 'grant':
            if req['status'] != 'CONSENTED':
                return 409, {'error': 'not_consented'}
            mock._set(req, 'AUTHORIZED')
            token = secrets.token_urlsafe(24)
            seconds = req['body']['access']['valid_for_seconds']
            mock.grants[token] = {'request': req['id'], 'until': now() + dt.timedelta(seconds=seconds), 'used': False}
            return 200, {'grant': token, 'expires_at': iso(mock.grants[token]['until']), 'token_type': 'Bearer'}
        return 404, {'error': 'not_found'}

    def voice(self, req, step, raw):
        """Consent taken in the product's own voice/chat channel (GRAMStack's planned VOICE channel; see
        docs/content/architecture/04-consent.md in GRAMStack). Under the lock. The member authenticates with the
        one-time code, the product presents the exact notice the platform renders, and the platform accepts only a
        structured decision bound to that presentation. The real gateway does not offer this yet."""
        mock = self.mock
        try:
            body = json.loads(raw or b'{}')
        except ValueError:
            return 400, {'error': 'invalid_json'}
        member = req['body']['subject_hint']['value']
        if step == 'authenticate':
            if req['status'] != 'AUTHENTICATION_PENDING':
                return 409, {'error': 'wrong_state', 'status': req['status']}
            if member not in MEMBERS:
                mock._set(req, 'DENIED')
                return 403, {'error': 'unknown_member'}
            if str(body.get('otp', '')) != OTP:
                req['otp_tries'] += 1
                left = OTP_TRIES - req['otp_tries']
                if left <= 0:
                    mock._set(req, 'DENIED')
                return 403, {'error': 'authentication_failed', 'tries_left': max(left, 0)}
            mock._set(req, 'CONSENT_PENDING')
            return 200, mock.status_body(req)
        if step == 'notice':
            if req['status'] != 'CONSENT_PENDING':
                return 409, {'error': 'wrong_state', 'status': req['status']}
            language = body.get('language') if body.get('language') in NOTICES else 'en'
            text = notice_text(req['body'], language)
            presentation = {'presentation_id': 'pres-' + secrets.token_hex(4), 'notice_version': 'consent-notice-v1',
                            'language': language, 'text': text,
                            'notice_digest': 'sha256:' + hashlib.sha256(text.encode()).hexdigest()}
            req['presentations'][presentation['presentation_id']] = presentation
            return 200, presentation
        if step == 'decision':
            if req['status'] != 'CONSENT_PENDING':
                return 409, {'error': 'wrong_state', 'status': req['status']}
            shown = req['presentations'].get(body.get('presentation_id'))
            if not shown or body.get('notice_digest') != shown['notice_digest']:
                return 409, {'error': 'notice_mismatch'}
            action = body.get('decision')
            if action not in ('approve', 'reject'):
                return 400, {'error': 'invalid_decision'}
            if action == 'approve' and body.get('confirmation') != 'yes':
                return 400, {'error': 'confirmation_required'}
            req['decision'] = {'action': action, 'channel': body.get('channel', 'VOICE'), 'language': shown['language'],
                               'presentation_id': shown['presentation_id'], 'notice_digest': shown['notice_digest'],
                               'heard': [str(x)[:200] for x in body.get('heard', [])][:4], 'at': iso(now())}
            mock._set(req, 'CONSENTED' if action == 'approve' else 'REJECTED')
            return 200, mock.status_body(req)
        return 404, {'error': 'not_found'}

    def fixture(self, action, raw):
        """The conformance fixture's control routes, for tests/test_gramstack_sdk_example.py."""
        body = json.loads(raw or b'{}')
        mock = self.mock
        if action == 'reset':
            mock.reset(body.get('mode'))
            return self._send(200, {'ok': True})
        if action == 'status':
            with mock.lock:
                for req in mock.requests.values():
                    if req['status'] not in TERMINAL:
                        mock._set(req, body['status'])
            return self._send(200, {'ok': True})
        return self._send(404, {'error': 'not_found'})

    def control(self, action, raw):
        """The index page's own controls (form posts)."""
        if action == 'drop':
            with self.mock.lock:
                self.mock.drop_next = parse_qs(raw.decode()).get('on') == ['1']
        elif action == 'reset':
            self.mock.reset()
        return self._send(303, b'', 'text/plain', [('Location', '/')])

    def decide(self, req_id, action):
        with self.mock.lock:
            req = self.mock.requests.get(req_id)
            if req:
                self.mock.status_body(req)
                moves = {('AUTHENTICATION_PENDING', 'signin'): 'CONSENT_PENDING', ('CONSENT_PENDING', 'approve'): 'CONSENTED',
                         ('CONSENT_PENDING', 'reject'): 'REJECTED', ('AUTHENTICATION_PENDING', 'notme'): 'DENIED'}
                if (req['status'], action) in moves:
                    self.mock._set(req, moves[(req['status'], action)])
        return self._send(303, b'', 'text/plain', [('Location', f'/interactions/{req_id}')])

    # --- pages ---

    def page(self, title, *body):
        return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title><style>
:root {{ --bg:#f4f6f5; --surface:#fff; --ink:#17212b; --muted:#55626f; --line:#d9dee3; --brand:#0c6b62; --bad:#b3261e; color-scheme: light; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#11171c; --surface:#182128; --ink:#e4e9ed; --muted:#9aa7b2; --line:#2b3640; --brand:#5cc2b5; --bad:#ef7a72; color-scheme: dark; }} }}
body {{ margin:0; background:var(--bg); color:var(--ink); font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif; padding:24px 16px 48px; }}
main {{ max-width:620px; margin:0 auto; display:grid; gap:16px; }}
.mock {{ font:12px ui-monospace,Menlo,monospace; letter-spacing:.06em; text-transform:uppercase; color:var(--bad); border:1px dashed var(--bad); border-radius:6px; padding:6px 10px; }}
.brand {{ font-weight:700; color:var(--brand); }}
.card {{ background:var(--surface); border:1px solid var(--line); border-radius:10px; padding:18px 20px; display:grid; gap:10px; }}
h1 {{ font-size:22px; margin:0; }} p {{ margin:0; }} .muted {{ color:var(--muted); font-size:14px; }}
dl {{ display:grid; grid-template-columns:max-content 1fr; gap:6px 14px; margin:0; }} dt {{ color:var(--muted); }} dd {{ margin:0; }}
code, .mono {{ font-family:ui-monospace,Menlo,monospace; font-size:13px; }}
.row {{ display:flex; gap:10px; flex-wrap:wrap; }}
button {{ font:inherit; border-radius:8px; padding:9px 16px; border:1px solid var(--line); background:var(--surface); color:var(--ink); cursor:pointer; }}
button.primary {{ background:var(--brand); border-color:var(--brand); color:var(--surface); }}
.status {{ font:600 13px ui-monospace,Menlo,monospace; }}
table {{ border-collapse:collapse; width:100%; font-size:13px; }} td, th {{ text-align:left; padding:6px 8px; border-bottom:1px solid var(--line); }}
</style></head><body><main><p class="mock">Mock GRAMStack · local test only · not the real platform</p>{''.join(body)}</main></body></html>'''

    def portal(self, req_id):
        with self.mock.lock:
            req = self.mock.requests.get(req_id)
            if req:
                self.mock.status_body(req)
                req = json.loads(json.dumps(req, default=str))
        if not req:
            return self._send(404, self.page('Not found', '<div class="card"><h1>No such request</h1></div>'), 'text/html')
        b, status, e = req['body'], req['status'], html.escape
        member = b['subject_hint']['value']
        form = lambda action, label, cls='': f'<form method="post" action="/interactions/{e(req_id)}/{action}"><button class="{cls}">{label}</button></form>'
        notice = f'''<dl><dt>Asked by</dt><dd><code>{e(CLIENT_ID)}</code> (Didi ka Playground trial)</dd>
<dt>From</dt><dd><code>{e(b["registry"])}</code> · <code>{e(b["resource"])}</code></dd>
<dt>Exactly these fields</dt><dd><code>{e(", ".join(b["fields"]))}</code></dd>
<dt>Purpose</dt><dd><code>{e(b["purpose"])}</code></dd>
<dt>Access</dt><dd>{e(b["access"]["mode"].replace("_", " "))}, within {int(b["access"]["valid_for_seconds"])} seconds</dd>
<dt>Kept under</dt><dd>retention policy <code>{e(b["recipient_terms"]["retention_policy_id"])}</code></dd></dl>'''
        if status == 'AUTHENTICATION_PENDING':
            known = member in MEMBERS
            step = (f'<p>Sign in as the member this request names: <b class="mono">{e(member)}</b>.</p>'
                    f'<p class="muted">The real portal verifies the member here. This mock just asks you to confirm.</p>'
                    f'<div class="row">{form("signin", "Continue as " + e(member), "primary") if known else ""}{form("notme", "This is not me")}</div>'
                    + ('' if known else f'<p class="muted">No member <code>{e(member)}</code> in the mock registry. Try one of: '
                       f'{", ".join(f"<code>{m}</code>" for m in MEMBERS)}.</p>'))
        elif status == 'CONSENT_PENDING':
            step = f'<p>Do you allow this?</p>{notice}<div class="row">{form("approve", "Allow", "primary")}{form("reject", "Do not allow")}</div>'
        else:
            step = f'{notice}<p class="muted">Nothing more to do here. You can close this tab and go back to the playground.</p>'
        return self._send(200, self.page('GRAMStack consent', f'''<div class="card">
<p class="brand">GRAMStack consent</p><h1>A request to read your SHG membership</h1>
<p>Status: <span class="status">{e(status)}</span> · request <code>{e(req_id)}</code></p>{step}</div>'''), 'text/html')

    def index(self):
        with self.mock.lock:
            rows = [(r['id'], r['body']['subject_hint']['value'], r['status'] + (f" · {r['decision']['channel']}" if r['decision'] else ''),
                     r['receipt'] or '') for r in
                    sorted(self.mock.requests.values(), key=lambda r: r['created_at'], reverse=True)]
            drop, fetches = self.mock.drop_next, self.mock.fetches
        e = html.escape
        table = ''.join(f'<tr><td><a href="/interactions/{e(i)}"><code>{e(i)}</code></a></td><td><code>{e(m)}</code></td>'
                        f'<td class="status">{e(s)}</td><td><code>{e(r)}</code></td></tr>' for i, m, s, r in rows) \
            or '<tr><td colspan="4" class="muted">No requests yet. Press Start on the playground\'s GRAMStack (trial) card.</td></tr>'
        return self.page('GRAMStack mock', f'''<div class="card"><h1>GRAMStack mock</h1>
<p class="muted">Members in the mock registry: {", ".join(f"<code>{m}</code> ({s})" for m, s in MEMBERS.items())}. Data released: {fetches}.</p></div>
<div class="card"><h1 style="font-size:17px">Requests</h1><table><tr><th>Request</th><th>Member</th><th>Status</th><th>Receipt</th></tr>{table}</table></div>
<div class="card"><h1 style="font-size:17px">Simulate a fault</h1>
<p>Next data request: <b>{"drop the connection" if drop else "answer normally"}</b></p>
<form method="post" action="/_mock/drop" class="row"><input type="hidden" name="on" value="{"0" if drop else "1"}">
<button>{"Answer normally again" if drop else "Drop the next data response"}</button></form>
<form method="post" action="/_mock/reset"><button>Forget all requests</button></form></div>''')


# --- the private data endpoint: mTLS, one retrieval per grant -------------------------------------------------------

class Data(BaseHTTPRequestHandler):
    mock: Mock = None

    def log_message(self, fmt, *args):
        print('data   ', fmt % args, flush=True)

    def do_GET(self):
        parts = self.path.strip('/').split('/')
        sent = self.headers.get('Authorization', '')
        mock = self.mock
        with mock.lock:
            grant = mock.grants.get(sent[7:]) if sent.startswith('Bearer ') else None
            valid = grant and not grant['used'] and grant['until'] > now() and parts == ['v1', 'access-requests', grant['request'], 'data']
            if not valid:
                status, body = (403, {'error': 'invalid_grant'})
            else:
                grant['used'] = True
                req = mock.requests[grant['request']]
                mock.fetches += 1
                if mock.drop_next:
                    mock.drop_next = False
                    mock._set(req, 'DELIVERY_UNKNOWN')
                    self.close_connection = True
                    self.connection.close()  # no response: the SDK cannot tell whether data left
                    return
                mock.receipts += 1
                req['receipt'] = f'receipt-{mock.receipts}'
                mock._set(req, 'COMPLETED')
                member = req['body']['subject_hint']['value']
                record = {'membership_status': MEMBERS.get(member, 'not_found')}
                status, body = 200, {'request_id': req['id'], 'data': {f: record.get(f) for f in req['body']['fields']},
                                     'receipt_id': req['receipt']}
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Gramstack-Contract-Version', VERSION)
        self.end_headers()
        self.wfile.write(raw)


def serve(folder: Path, port=8901, data_port=8902, quiet=False):
    """Start both servers in background threads. Returns (config_path, mock, [servers])."""
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    make_certs(folder)
    public_origin = f'http://127.0.0.1:{port}'
    mock = Mock(public_origin, secrets.token_urlsafe(24))
    public = ThreadingHTTPServer(('127.0.0.1', port), type('P', (Public,), {'mock': mock}))
    public_origin = f'http://127.0.0.1:{public.server_address[1]}'  # port 0 picks a free one
    mock.public_origin = public_origin

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(folder / 'server.pem', folder / 'server.key')
    context.verify_mode = ssl.CERT_REQUIRED
    context.load_verify_locations(folder / 'ca.pem')
    data = ThreadingHTTPServer(('127.0.0.1', data_port), type('D', (Data,), {'mock': mock}))
    data.socket = context.wrap_socket(data.socket, server_side=True)
    if quiet:
        for handler in (public.RequestHandlerClass, data.RequestHandlerClass):
            handler.log_message = lambda *a: None

    config = {'public_origin': public_origin, 'token_url': public_origin + '/oauth/token', 'client_id': CLIENT_ID,
              'client_secret': mock.client_secret, 'data_origin': f'https://127.0.0.1:{data.server_address[1]}',
              'data_server_name': DATA_SERVER_NAME, 'ca_file': str(folder / 'ca.pem'),
              'certificate_file': str(folder / 'client.pem'), 'key_file': str(folder / 'client.key'),
              'allow_loopback': True, 'issuer': public_origin, 'redirect_url': 'http://127.0.0.1:8800/'}
    path = folder / 'config.json'
    path.write_text(json.dumps(config, indent=2))
    path.chmod(0o600)
    servers = [public, data]
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    return path, mock, servers


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--dir', default='~/.didi_playground/gramstack-mock')
    parser.add_argument('--port', type=int, default=8901)
    parser.add_argument('--data-port', type=int, default=8902)
    args = parser.parse_args()
    path, mock, servers = serve(Path(args.dir).expanduser(), args.port, args.data_port)
    print(f'GRAMStack mock on {mock.public_origin} (portal and controls at {mock.public_origin}/)', flush=True)
    print(f'Give the playground:  GRAMSTACK_SDK_FIXTURE={path}', flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        for server in servers:
            server.shutdown()


if __name__ == '__main__':
    main()
