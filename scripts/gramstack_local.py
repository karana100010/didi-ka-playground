"""Run GRAMStack's own local demo stack and point the playground's GRAMStack trial card at it.

This runs GRAMStack's unmodified launcher (infra/demo/run.py in a GRAMStack checkout): official eSignet with its mock
identity backend, Hydra, the gateway and consent portal, the LokOS adapter and fictional source, and DeDi. The
playground signs in as the launcher's registered consumer, `consumer-one`, the same client its SakhiCredit demo uses.

The launcher keeps consumer-one's generated secret in memory only. This wrapper observes the Hydra client
registration the launcher makes, and once the stack is ready writes an SDK config (fixture format, mode 0600) into
the launcher's private state directory, then prints the GRAMSTACK_SDK_FIXTURE line for the playground.

    .venv/bin/python scripts/gramstack_local.py [--gramstack ~/Gramstack/GRAMstack] [--state /tmp/gs-XXXX]

Sign in on eSignet with fictional UIN 9000000001 (member-12345) or 9000000002 (member-67890), OTP 111111.
Ctrl-C stops the stack. Restart the playground after each launch: ports and credentials are fresh every time.
"""
import argparse
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

HOME = Path.home()
DEFAULTS = {'gramstack': HOME / 'Gramstack/GRAMstack', 'hydra': HOME / 'Gramstack/bin/hydra',
            'dedi': HOME / 'Gramstack/DeDi-node'}
CONSUMER = 'consumer-one'
DATA_SERVER_NAME = 'gateway.gramstack.internal'  # the gateway's data-plane identity in the launcher's dev certs
OUTPUT = 'didi-playground-sdk.json'


def pg_bin():
    found = shutil.which('initdb')
    return Path(found).resolve().parent if found else None


def true_path(path: Path) -> Path:
    """The path with the case the filesystem stores. macOS accepts any case, but Go compares go.work paths exactly."""
    here = os.getcwd()
    try:
        os.chdir(path.expanduser())
        return Path(os.getcwd())
    finally:
        os.chdir(here)


def load_launcher(root: Path):
    spec = importlib.util.spec_from_file_location('gramstack_demo_run', root / 'infra/demo/run.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def capture_consumer_secret(launcher):
    """Wrap the launcher's urlopen so the consumer-one registration's secret is kept. Nothing else changes."""
    seen = {}
    original = launcher.urlopen

    def urlopen(request, *args, **kwargs):
        try:
            if request.full_url.endswith('/admin/clients') and request.data:
                body = json.loads(request.data)
                if body.get('client_id') == CONSUMER:
                    seen['secret'] = body['client_secret']
        except (AttributeError, ValueError):
            pass
        return original(request, *args, **kwargs)

    launcher.urlopen = urlopen
    return seen


def sdk_config(state: Path, secret: str):
    urls = json.loads((state / 'endpoints.json').read_text())
    certs = state / 'certs'
    return {'public_origin': urls['gateway'], 'token_url': urls['hydra'] + '/oauth2/token', 'client_id': CONSUMER,
            'client_secret': secret, 'data_origin': urls['data'], 'data_server_name': DATA_SERVER_NAME,
            'ca_file': str(certs / 'ca.pem'), 'certificate_file': str(certs / f'{CONSUMER}.pem'),
            'key_file': str(certs / f'{CONSUMER}.key'), 'allow_loopback': True}


def write_when_ready(state: Path, seen: dict, stop: threading.Event):
    """endpoints.json is the launcher's last write before it reports ready."""
    while not stop.is_set():
        if (state / 'endpoints.json').exists() and 'secret' in seen:
            path = state / OUTPUT
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w') as out:
                json.dump(sdk_config(state, seen['secret']), out, indent=2)
            urls = json.loads((state / 'endpoints.json').read_text())
            print(f'\nGRAMStack gateway (consent portal) at {urls["gateway"]}', flush=True)
            print('Start the playground with:', flush=True)
            print(f'  GRAMSTACK_SDK_FIXTURE={path} .venv/bin/uvicorn main:app --app-dir server --reload --port 8800\n',
                  flush=True)
            return
        time.sleep(0.5)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--gramstack', type=Path, default=DEFAULTS['gramstack'])
    parser.add_argument('--hydra', type=Path, default=DEFAULTS['hydra'])
    parser.add_argument('--dedi-source', type=Path, default=DEFAULTS['dedi'])
    parser.add_argument('--pg-bin', type=Path, default=pg_bin())
    parser.add_argument('--state', type=Path, help='a new, short directory under /tmp (default: a fresh one)')
    args = parser.parse_args()
    if not args.pg_bin:
        parser.error('PostgreSQL binaries not found on PATH; pass --pg-bin')
    state = args.state or Path(tempfile.mkdtemp(prefix='gs-', dir='/tmp')) / 'demo'

    root = true_path(args.gramstack)
    launcher = load_launcher(root)
    seen = capture_consumer_secret(launcher)
    stop = threading.Event()
    threading.Thread(target=write_when_ready, args=(state.resolve(), seen, stop), daemon=True).start()
    print(f'Launching GRAMStack from {root} (state in {state}). First run pulls eSignet images; '
          f'this can take several minutes.', flush=True)
    sys.argv = ['run.py', str(state), '--pg-bin', str(args.pg_bin), '--hydra', str(args.hydra),
                '--dedi-source', str(args.dedi_source)]
    os.chdir(root)
    os.environ['PWD'] = str(root)
    try:
        launcher.main()
    finally:
        stop.set()


if __name__ == '__main__':
    main()
