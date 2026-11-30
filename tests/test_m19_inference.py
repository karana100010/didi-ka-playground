"""M19: per-call purpose and timing in eval runs, the writer's captured prompt, the writer instructions file, and the
optional code-worded path for one-register answers (docs/superpowers/plans/2026-11-09-writer-gepa-and-latency.md)."""
import json
import sys
from pathlib import Path

from conftest import login
from test_m4 import lokos_id, run_turn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))
import eval_flows  # noqa: E402

SAVINGS_Q = 'मेरी कुल बचत कितनी है?'
WRITER_TEXT = 'सुनीता जी, आपकी कुल बचत ₹12,000 है।'


def savings_plan(client):
    return json.dumps({'needs_records': True, 'purpose': 'savings_question', 'scheme_topics': [], 'steps': ['Read'],
                       'items': [{'source': lokos_id(client), 'table': 'savings', 'fields': ['month', 'cumulative']}]})


def test_llm_events_carry_purpose(client, fake_llm):
    session = login(client, 'D-001', verify='off', critic=False)
    fake_llm.script += [savings_plan(client), WRITER_TEXT]
    events, end = run_turn(client, session, SAVINGS_Q)
    assert end['status'] == 'done'
    assert [e['data']['purpose'] for e in events if e['type'] == 'llm'] == ['planner', 'writer']


def test_cached_calls_are_marked():
    events = [{'type': 'llm', 'data': {'purpose': 'planner', 'ms': 640, 'cached': False}},
              {'type': 'consent_request', 'data': {}},
              {'type': 'llm', 'data': {'purpose': 'writer', 'ms': 3, 'cached': True}}]
    assert eval_flows.calls_from(events) == [{'purpose': 'planner', 'ms': 640, 'cached': False},
                                             {'purpose': 'writer', 'ms': 3, 'cached': True}]


def test_latency_table_skips_cached():
    runs = [{'flow': 'pe_code', 'calls': [{'purpose': 'writer', 'ms': 700, 'cached': False},
                                          {'purpose': 'writer', 'ms': 5, 'cached': True}]}]
    assert '| pe_code | writer | 2.00 | 700 | 700 |' in eval_flows.latency_table(runs)


def test_writer_messages_picks_first_writer_call():
    events = [{'type': 'llm_detail', 'data': {'purpose': 'planner', 'request': {'messages': [1]}}},
              {'type': 'llm_detail', 'data': {'purpose': 'writer', 'request': {'messages': [2]}}},
              {'type': 'llm_detail', 'data': {'purpose': 'writer', 'request': {'messages': [3]}}}]
    assert eval_flows.writer_messages(events) == [2]


def test_writer_messages_none_without_writer():
    assert eval_flows.writer_messages([{'type': 'llm_detail', 'data': {'purpose': 'planner', 'request': {'messages': [1]}}}]) is None


def test_writer_template_has_one_slot():
    from agents import plan_execute
    text = (Path(plan_execute.__file__).with_name('writer_instructions.txt')).read_text(encoding='utf-8').strip()
    assert plan_execute.WRITER.count('%s') == 1 and plan_execute.WRITER.endswith('Facts:\n%s')
    assert plan_execute.WRITER_INSTRUCTIONS == text


def two_register_plan(client):
    lokos = lokos_id(client)
    return json.dumps({'needs_records': True, 'purpose': 'savings_question', 'scheme_topics': [], 'steps': ['Read'],
                       'items': [{'source': lokos, 'table': 'savings', 'fields': ['month', 'cumulative']},
                                 {'source': lokos, 'table': 'loans', 'fields': ['outstanding']}]})


def llm_calls(events):
    return [e['data']['purpose'] for e in events if e['type'] == 'llm']


def test_simple_savings_question_skips_the_writer(client, fake_llm):
    session = login(client, 'D-001', writer='code_when_simple', verify='off', critic=False)
    fake_llm.script += [savings_plan(client)]
    events, end = run_turn(client, session, SAVINGS_Q)
    assert end['status'] == 'done' and llm_calls(events) == ['planner']
    assert '12,000' in end['runs'][0]['result']['answer']


def test_two_registers_use_the_writer(client, fake_llm):
    session = login(client, 'D-001', writer='code_when_simple', verify='off', critic=False)
    fake_llm.script += [two_register_plan(client), WRITER_TEXT]
    events, end = run_turn(client, session, SAVINGS_Q)
    assert end['status'] == 'done' and llm_calls(events) == ['planner', 'writer']


def test_code_wording_skipped_when_refused(client, fake_llm):
    from conftest import WS, stream
    session = login(client, 'D-001', writer='code_when_simple', verify='off', critic=False)
    fake_llm.script += [two_register_plan(client), WRITER_TEXT]
    turn = client.post(f'/v1/sessions/{session["id"]}/turns', headers=WS, json={'text': SAVINGS_Q}).json()['id']
    events, end = stream(client, turn)
    while end['status'] == 'waiting':
        for e in events:
            if e['type'] == 'consent_request':
                granted = [{'source_id': i['source_id'], 'table': i['table'], 'fields': i['fields']}
                           for i in e['data']['items'] if i['table'] == 'savings']  # loans refused
                client.post(f'/v1/consents/{e["data"]["consent_id"]}/answer', headers=WS, json={'button': 'some', 'granted': granted})
        more, end = stream(client, turn, after=events[-1]['id'])
        events += more
    assert end['status'] == 'done' and llm_calls(events) == ['planner', 'writer']


def test_writer_pref_is_validated():
    import runner
    assert runner.clean_prefs({'writer': 'fast'})['writer'] == 'llm'
    assert runner.clean_prefs({'writer': 'code_when_simple'})['writer'] == 'code_when_simple'


def one_table_plan(client, table, fields):
    return json.dumps({'needs_records': True, 'purpose': 'savings_question', 'scheme_topics': [], 'steps': ['Read'],
                       'items': [{'source': lokos_id(client), 'table': table, 'fields': fields}]})


def test_empty_register_uses_the_writer(client, fake_llm):
    session = login(client, 'D-006', writer='code_when_simple', verify='off', critic=False)  # D-006 has no loans
    fake_llm.script += [one_table_plan(client, 'loans', ['outstanding']), 'गीता जी, आपका कोई कर्ज़ दर्ज नहीं है।']
    events, end = run_turn(client, session, 'मेरा कितना कर्ज़ बाकी है?')
    assert end['status'] == 'done' and llm_calls(events) == ['planner', 'writer']


def test_tamil_didi_uses_the_writer(client, fake_llm):
    session = login(client, 'D-008', writer='code_when_simple', verify='off', critic=False)
    fake_llm.script += [savings_plan(client), 'லட்சுமி, உங்கள் சேமிப்பு ₹20,500.']
    events, end = run_turn(client, session, SAVINGS_Q)
    assert end['status'] == 'done' and llm_calls(events) == ['planner', 'writer']
