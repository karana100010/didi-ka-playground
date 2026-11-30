"""The tool-call eval's scorer (scripts/eval_tool_calls.py): calls match on name and key argument."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))
from eval_tool_calls import _ms, score  # noqa: E402

FETCH = lambda t: {'name': 'fetch_records', 'args': {'table': t}}  # noqa: E731


def test_exact_and_plumbing_ignored():
    s = score([FETCH('savings')], [{'name': 'laya_plan', 'args': {}}, FETCH('savings'), {'name': 'summarise', 'args': {'table': 'savings'}}])
    assert s['exact'] and s['f1'] == 1.0


def test_wrong_table_is_both_missing_and_extra():
    s = score([FETCH('savings')], [FETCH('loans')])
    assert s['f1'] == 0.0 and s['missing'] == [['fetch_records', 'savings']] and s['extra'] == [['fetch_records', 'loans']]


def test_extra_call_costs_precision_only():
    s = score([FETCH('dar'), {'name': 'decide', 'args': {'decision_id': 'lakhpati_status'}}],
              [FETCH('dar'), FETCH('savings'), {'name': 'decide', 'args': {'decision_id': 'lakhpati_status'}}])
    assert s['recall'] == 1.0 and s['precision'] == 0.667 and not s['exact']


def test_arg_aliases_and_no_key_tools():
    s = score([{'name': 'build_business_plan', 'args': {'enterprise_type': 'dairy'}}, {'name': 'wallet_list', 'args': {'didi_id': 'D-001'}}],
              [{'name': 'build_business_plan', 'args': {'enterprise': 'dairy'}}, {'name': 'wallet_list', 'args': {'didi_id': 'D-001'}}])
    assert s['exact']


def test_call_without_key_arg_matches_nothing():
    assert score([FETCH('savings')], [{'name': 'fetch_records', 'args': {}}])['f1'] == 0.0


def test_no_tools_expected():
    assert score(None, [])['f1'] == 1.0
    assert score(None, [FETCH('savings')])['f1'] == 0.0
    assert score([FETCH('savings')], [])['recall'] == 0.0


def test_laya_ms_from_summary():
    assert _ms('intent=my_numbers (0.97) · register=savings (0.90) · 41 ms on multilingual') == 41.0
    assert _ms('no timing') is None


def test_branch_and_planned_calls_follow_the_planner():
    from eval_tool_calls import branch_of, planned_calls
    assert branch_of('lakhpati', 0.6, 'none', 'none') == 'unsure_no_records'  # below SURE: no decision
    assert branch_of('lakhpati', 0.99, 'none', 'none') == 'decision'
    assert branch_of('my_numbers', 0.3, 'land', 'none') == 'register'
    assert planned_calls('register', 'my_numbers', 'land', 'none') == [{'name': 'fetch_records', 'args': {'table': 'agristack'}}]
    assert planned_calls('follow_up', 'needs_money', 'savings', 'none') == []


def test_cascade_narrows_to_top_k_and_renormalises(monkeypatch):
    import eval_tool_calls as e
    lp, laya = e._planner()
    raw = {'intent': {'my_numbers': .40, 'lakhpati': .35, 'help': .1, 'meaning': .08, 'needs_money': .04, 'bank_loan_ready': .02, 'business_plan': .01},
           'register': {'land': .6, 'savings': .3, 'none': .05, 'loans': .02, 'income': .01, 'wages': .01, 'enterprise': .01},
           'enterprise': {'none': .7, 'dairy': .2, 'kirana': .05, 'tailoring': .05}}
    asked = []

    def predict(state, questions, timeout=120):
        asked.append({q: sorted(s['criteria']) for q, s in questions.items()})
        answers = {}
        for q, spec in questions.items():
            probs = {lab: raw[q][lab] for lab in spec['criteria']}
            total = sum(probs.values())
            probs = {lab: v / total for lab, v in probs.items()}
            answers[q] = {'choice': max(probs, key=probs.get), 'probabilities': probs}
        return {'answers': answers, 'ms': 1}
    monkeypatch.setattr(laya, 'predict', predict)
    out = e.laya_cascade([{'id': 'sunita-land', 'question': 'मेरे पास कितनी ज़मीन है?', 'tools': [{'name': 'fetch_records', 'args': {'table': 'agristack'}}]}])
    row = out['sunita-land']
    deep = row['strategies']['top5_top3_top1']
    assert deep['calls'] == 3 and row['strategies']['single']['calls'] == 1
    assert asked[-1]['intent'] == ['help', 'lakhpati', 'my_numbers']  # the last pass sees only the top 3
    assert deep['labels']['intent'][0] == 'my_numbers' and deep['labels']['intent'][1] > 0.40  # renormalised over fewer labels
    assert deep['exact'] and row['topk']['intent'] == {1: True, 3: True, 5: True}
