"""web/chat-join.js: how the chat reads a spoken member number, one-time code and yes/no. Runs under Node."""
import json
import shutil
import subprocess

import pytest

from conftest import ROOT

NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(not NODE, reason='node not installed')


def run(expr):
    script = f"import * as j from {json.dumps(str(ROOT / 'web/chat-join.js'))}; console.log(JSON.stringify({expr}));"
    out = subprocess.run([NODE, '--input-type=module', '-e', script], capture_output=True, text=True, timeout=20)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_digits_from_speech_or_typing():
    said = ['एक दो तीन चार पाँच', '१२३४५', '12 345', 'one two three four five', 'मेंबर एक दो तीन चार पांच']
    assert run(f'{json.dumps(said)}.map(j.spokenDigits)') == ['12345'] * 5
    assert run("j.spokenDigits('one one one, one one one')") == '111111'


def test_member_reference():
    assert run("['member-12345', 'Member 67890', 'मेरा नंबर एक दो तीन चार पाँच', 'hello', '12'].map(j.memberReference)") == \
        ['member-12345', 'member-67890', 'member-12345', None, None]


@pytest.mark.parametrize('said, meant', [
    ('हाँ', 'yes'), ('हां जी', 'yes'), ('जी हाँ, पक्का', 'yes'), ('yes', 'yes'), ('ok', 'yes'), ('haan', 'yes'),
    ('नहीं', 'no'), ('मत दीजिए', 'no'), ('No thanks', 'no'), ('nahi', 'no'),
    ('हाँ नहीं', None), ('पता नहीं', None), ("I don't know", None), ('शायद', None), ('नमस्ते', None),
])
def test_yes_or_no(said, meant):
    assert run(f'j.yesOrNo({json.dumps(said)})') == meant
