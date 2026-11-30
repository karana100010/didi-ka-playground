"""Tool-calling eval: the Laya planner against the chat models, on the tool calls in eval/cases.json.

Each setup asks every case through the running playground (consent answered yes) and records the run's
tool_call events. A call counts by its name and key argument (the table, decision, enterprise...), so
fetch_records(savings) and fetch_records(loans) are different calls. Per case: precision, recall, F1, exact
match (same set of calls, nothing missing, nothing extra) and seconds. No Langfuse or Ragas needed.

A setup is agent:planner:model, for example
    plan_execute:laya:nvidia/nemotron-3.5-lightning-30b-a3b   Laya plans, the model only writes
    plan_execute:llm:nvidia/nemotron-3.5-lightning-30b-a3b    the model plans and writes
    native_tools:llm:google/gemma-4-31b-it                    the model calls the tools itself

Needs the playground on http://localhost:8800 and, for Laya, scripts/laya_server.py on LAYA_URL.

    .venv/bin/python scripts/eval_tool_calls.py
    .venv/bin/python scripts/eval_tool_calls.py --setups plan_execute:laya:nvidia/nemotron-3.5-lightning-30b-a3b --cases sunita-savings
"""
import argparse
import json
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
APP = 'http://localhost:8800'
OUT = ROOT / 'eval' / 'tool_calls_results.json'
LIGHTNING = 'nvidia/nemotron-3.5-lightning-30b-a3b'
ULTRA = 'nvidia/nemotron-3-ultra-550b-a55b'
GEMMA = 'bhashini/google/gemma-4-26B-A4B-it'  # the app's default model; text only, so no native-tools setup
SETUPS = [f'plan_execute:laya:{LIGHTNING}', f'plan_execute:llm:{LIGHTNING}', f'plan_execute:llm:{GEMMA}', f'native_tools:llm:{LIGHTNING}',
          f'plan_execute:llm:{ULTRA}', f'native_tools:llm:{ULTRA}']  # gemma-4-31b and gpt-oss on NVIDIA timed out on 9 Nov 2026
# The argument that tells two calls of the same tool apart; the app and eval/cases.json name some differently.
KEY_ARGS = {'fetch_records': ('table',), 'decide': ('decision_id',), 'build_business_plan': ('enterprise_type', 'enterprise'),
            'project_savings': ('kind',), 'issue_credential': ('kind',), 'share_credential': ('verifier',)}
SCORED = {'fetch_records', 'decide', 'build_business_plan', 'project_savings', 'wallet_list', 'issue_credential',
          'share_credential', 'find_business_plan'}  # the rest (laya_plan, summarise, calculate...) are plumbing


def key(call):
    """(name, key value) for a scored call, else None."""
    name, args = call['name'], call.get('args') or {}
    if name not in SCORED:
        return None
    value = next((args[k] for k in KEY_ARGS.get(name, ()) if args.get(k) is not None), None)
    return name, value


def score(expected, actual):
    """Precision, recall, F1 and exact match of the actual calls against the expected ones.

    An expected call without a key value (or a tool with no key argument) matches any call of that tool.
    No calls expected and none made scores 1."""
    want = {k for k in map(key, expected or []) if k}
    got = {k for k in map(key, actual) if k}

    def hit(w, pool):
        return any(g[0] == w[0] and (w[1] is None or str(g[1]) == str(w[1])) for g in pool)
    matched_want = {w for w in want if hit(w, got)}
    matched_got = {g for g in got if hit(g, want)}
    precision = len(matched_got) / len(got) if got else (1.0 if not want else 0.0)
    recall = len(matched_want) / len(want) if want else (1.0 if not got else 0.0)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {'precision': round(precision, 3), 'recall': round(recall, 3), 'f1': round(f1, 3),
            'exact': len(matched_want) == len(want) and len(matched_got) == len(got),
            'missing': sorted(map(list, want - matched_want), key=str), 'extra': sorted(map(list, got - matched_got), key=str)}


def ask(setup, case):
    """One case in a fresh login; returns the tool calls made, the answer and seconds."""
    agent, planner, model = setup.split(':', 2)
    WORKSPACE = {'X-Workspace': f'eval-tool-calls-{uuid.uuid4().hex[:12]}'}  # memory is per workspace: no turn sees another's answers
    session =requests.post(f'{APP}/v1/sessions', headers=WORKSPACE, json={'didi_id': case['didi']}, timeout=30).json()['id']
    requests.put(f'{APP}/v1/sessions/{session}/prefs', headers=WORKSPACE, timeout=30,
                 json={'agent': agent, 'planner': planner, 'model': model, 'compare_with': '', 'critic': False, 'language_mode': 'direct'})
    started = time.time()
    turn = requests.post(f'{APP}/v1/sessions/{session}/turns', headers=WORKSPACE, json={'text': case['question']}, timeout=30).json()['id']
    after, calls, laya_ms, status, fell_back = 0, [], None, 'running', False
    for _ in range(10):
        with requests.get(f'{APP}/v1/turns/{turn}/stream', headers=WORKSPACE, params={'after': after}, stream=True, timeout=240) as reply:
            for line in reply.iter_lines(decode_unicode=True):
                if not line or not line.startswith('data:'):
                    continue
                event = json.loads(line[5:])
                after = event.get('id') or after
                data = event.get('data') or {}
                if event.get('type') == 'tool_call' and data.get('tool'):
                    calls.append({'name': data['tool'], 'args': data.get('args') or {}})
                    if data['tool'] == 'laya_plan':
                        laya_ms = _ms(data.get('summary', ''))
                if event.get('type') == 'status' and 'Laya unavailable' in str(data.get('en', '')):
                    fell_back = True
                if event.get('type') == 'consent_request':
                    requests.post(f'{APP}/v1/consents/{data["consent_id"]}/answer', headers=WORKSPACE, json={'button': 'yes'}, timeout=30)
        state = requests.get(f'{APP}/v1/turns/{turn}/events', headers=WORKSPACE, params={'after': 10 ** 9}, timeout=30).json()
        status = state['status']
        if status in ('done', 'error', 'failed'):
            break
    run = state['runs'][0]
    return {'calls': calls, 'status': run['status'], 'answer': (run.get('result') or {}).get('answer') or '',
            'error': (run.get('error') or {}).get('message', ''), 'seconds': round(time.time() - started, 1), 'laya_ms': laya_ms,
            'laya_fell_back': fell_back}  # Laya down: the LLM planned, so the row is not Laya's


def _ms(summary):
    """The Laya call's milliseconds from its tool summary ('... · 41 ms on multilingual')."""
    try:
        return float(summary.rsplit(' ms on ', 1)[0].rsplit('· ', 1)[1])
    except (IndexError, ValueError):
        return None


def run_case(setup, case):
    try:
        result = ask(setup, case)
    except Exception as error:  # noqa: BLE001 - one bad reply is an error row, never the whole run
        result = {'calls': [], 'status': 'error', 'answer': '', 'error': str(error), 'seconds': None, 'laya_ms': None, 'laya_fell_back': False}
    scored = score(case.get('tools'), result['calls'])
    print(f'{setup:70} {case["id"]:32} f1={scored["f1"]:.2f} {"exact" if scored["exact"] else ""} {result["seconds"]}s', flush=True)
    return {'setup': setup, 'case': case['id'], 'question': case['question'], 'expected': case.get('tools') or [], **result, **scored}


def _planner():
    sys.path.insert(0, str(ROOT / 'server'))
    from agents import laya_planner
    from llm import laya
    return laya_planner, laya


def branch_of(intent, p, register, enterprise):
    """Which branch of agents/laya_planner.plan these labels lead to (one question, no history), in plan()'s order."""
    lp, _ = _planner()
    branch = None
    if intent in lp.SURE and p < lp.SURE[intent]:  # not sure enough for a decision or a plan: fall back on the register
        branch, intent = 'unsure', 'my_numbers' if register != 'none' else 'meaning'
    if intent == 'business_plan' and enterprise == 'none':
        intent = 'reply'
    branch = branch or ('follow_up' if intent in lp.FOLLOW_UP else 'decision' if intent in lp.DECISION else
                        'business_plan' if intent == 'business_plan' else
                        'register' if register in lp.REGISTER and intent != 'reply' else 'no_records')
    if branch == 'unsure':
        branch += '_register' if register in lp.REGISTER else '_no_records'
    return branch


def laya_branches(cases):
    """Per case: Laya's labels and which branch of agents/laya_planner.plan they lead to, for the report's diagram.

    Asks the sidecar directly (one question, no history), so the follow-up-reply branch never shows here."""
    lp, laya = _planner()
    out = {}
    for c in cases:
        try:
            a = laya.predict(c['question'], lp.QUESTIONS)['answers']
        except laya.LayaError as error:
            out[c['id']] = {'branch': 'laya_down', 'error': str(error)}
            continue
        (intent, p), (register, _), (enterprise, _) = (lp._top(a[k]) for k in ('intent', 'register', 'enterprise'))
        out[c['id']] = {'intent': intent, 'p': round(p, 3), 'register': register, 'enterprise': enterprise,
                        'branch': branch_of(intent, p, register, enterprise)}
    return out


# What a careful reader labels each planner case (None: not scored). Projection questions have no fitting intent in
# laya_planner.QUESTIONS, so their intent is None; their register is still savings. Wallet cases are routed to the
# wallet agent before the planner runs, so they are left out.
TRUTH = {
    'sunita-savings': ('my_numbers', 'savings', 'none'), 'santosh-savings': ('my_numbers', 'savings', 'none'),
    'sunita-loans': ('my_numbers', 'loans', 'none'), 'sunita-land': ('my_numbers', 'land', 'none'),
    'santosh-land': ('my_numbers', 'land', 'none'), 'sunita-wages': ('my_numbers', 'wages', 'none'),
    'sunita-lakhpati': ('lakhpati', None, 'none'), 'sunita-dairy-plan': ('business_plan', 'enterprise', 'dairy'),
    'sunita-panchsutra': ('meaning', 'none', 'none'), 'sunita-vague-money': ('needs_money', None, None),
    **{k: (None, 'savings', 'none') for k in ('sunita-proj-add', 'sunita-proj-target', 'sunita-proj-rate', 'santosh-proj-no-horizon',
                                             'santosh-proj-lump', 'santosh-proj-target', 'sunita-proj-follow-up')},
}
STRATEGIES = {'single': [], 'top3_top1': [3], 'top5_top3_top1': [5, 3]}  # as laya_planner.NARROW: laya, laya_top3, laya_top5


def planned_calls(branch, intent, register, enterprise):
    """The scored tool calls a plan on this branch makes (agents/laya_planner.plan, then plan_execute)."""
    lp, _ = _planner()
    if branch == 'decision':
        return [{'name': 'fetch_records', 'args': {'table': 'dar'}}, {'name': 'decide', 'args': {'decision_id': lp.DECISION[intent]}}]
    if branch == 'business_plan':
        return [{'name': 'build_business_plan', 'args': {'enterprise': enterprise}}]
    if branch.endswith('register'):
        return [{'name': 'fetch_records', 'args': {'table': lp.REGISTER[register][0]}}]
    return []


def laya_cascade(cases):
    """Narrowing: ask Laya with every label, keep its k most likely per question, ask again with only those, ...

    Per case and strategy: the final labels, the branch, the planned calls scored like a run, and per question
    whether the true label was in the single-shot top 1, 3 and 5."""
    lp, laya = _planner()
    out = {}
    for c in cases:
        truth = dict(zip(('intent', 'register', 'enterprise'), TRUTH[c['id']]))
        row = {'question': c['question'], 'truth': truth, 'strategies': {}}
        for name, ks in STRATEGIES.items():
            reply = lp.predict(c['question'], ks)  # the planner's own narrowing (laya_planner.NARROW)
            calls = reply['passes']
            labels = {q: lp._top(a) for q, a in reply['answers'].items()}
            (intent, p), (register, _), (enterprise, _) = labels['intent'], labels['register'], labels['enterprise']
            branch = branch_of(intent, p, register, enterprise)
            scored = score(c['tools'], planned_calls(branch, intent, register, enterprise))
            row['strategies'][name] = {'labels': {q: [lab, round(pr, 3)] for q, (lab, pr) in labels.items()}, 'branch': branch,
                                       'calls': calls, 'f1': scored['f1'], 'exact': scored['exact'],
                                       'correct': {q: labels[q][0] == t for q, t in truth.items() if t is not None}}
            if name == 'single':
                ranked = {q: sorted(a['probabilities'], key=a['probabilities'].get, reverse=True) for q, a in reply['answers'].items()}
                row['topk'] = {q: {k: t in ranked[q][:k] for k in (1, 3, 5)} for q, t in truth.items() if t is not None}
        out[c['id']] = row
        print(c['id'], {n: (s['labels']['intent'], s['branch'], s['f1']) for n, s in row['strategies'].items()}, flush=True)
    return out


def report(results_path, caveats=''):
    """eval/tool_calls_report.html: scripts/tool_calls_report.html with the results inlined (one file, no server)."""
    data = json.loads(Path(results_path).read_text(encoding='utf-8'))
    if 'laya' not in data:  # Laya's labels per case, asked once and kept in the results file
        cases = {r['case']: {'id': r['case'], 'question': r['question']} for r in data['rows']}
        data['laya'] = laya_branches(cases.values())
    if 'cascade' not in data:  # top 5 -> top 3 -> top 1 against one shot, on the planner cases
        cases = {r['case']: {'id': r['case'], 'question': r['question'], 'tools': r['expected']} for r in data['rows'] if r['case'] in TRUTH}
        data['cascade'] = laya_cascade(cases.values())
    Path(results_path).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    data['caveats'] = caveats or data.get('caveats', '')
    narrow = ROOT / 'eval' / 'laya_narrow_results.json'
    if narrow.exists():  # full turns with the narrowing planner prefs (laya, laya_top3, laya_top5), run on their own
        data['narrow_runs'] = json.loads(narrow.read_text(encoding='utf-8'))['rows']
    page = (ROOT / 'scripts' / 'tool_calls_report.html').read_text(encoding='utf-8')
    blob = json.dumps(data, ensure_ascii=False).replace('</', '<\\/')  # answers are model text: keep them out of </script>
    out = ROOT / 'eval' / 'tool_calls_report.html'
    out.write_text(page.replace('/*DATA*/null', blob), encoding='utf-8')
    return out


def main():
    global APP
    parser = argparse.ArgumentParser()
    parser.add_argument('--report', metavar='RESULTS', help='only rebuild eval/tool_calls_report.html from a results file')
    parser.add_argument('--caveats', default='', help='a note printed under the summary table')
    parser.add_argument('--setups', nargs='+', default=SETUPS)
    parser.add_argument('--cases', nargs='+', help='case ids (default: all)')
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--app', default=APP, help='the playground to ask (default %(default)s)')
    parser.add_argument('--out', default=str(OUT))
    a = parser.parse_args()
    APP = a.app.rstrip('/')
    if a.report:
        print(f'wrote {report(a.report, a.caveats)}')
        return
    cases = json.loads((ROOT / 'eval' / 'cases.json').read_text(encoding='utf-8'))['cases']
    cases = [c for c in cases if not a.cases or c['id'] in a.cases]
    jobs = [(s, c) for s in a.setups for c in cases]
    with ThreadPoolExecutor(a.workers) as pool:
        rows = list(pool.map(lambda job: run_case(*job), jobs))
    out = Path(a.out)
    out.write_text(json.dumps({'at': time.strftime('%Y-%m-%d %H:%M'), 'setups': a.setups, 'rows': rows}, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    for s in a.setups:
        mine = [r for r in rows if r['setup'] == s]
        print(f'{s:70} F1 {sum(r["f1"] for r in mine) / len(mine):.2f}  exact {sum(r["exact"] for r in mine)}/{len(mine)}')
    print(f'wrote {out}' + (f' and {report(out, a.caveats)}' if out == OUT else ''))  # side runs feed the report via narrow_runs


if __name__ == '__main__':
    main()
