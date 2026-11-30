"""Does the Plan-and-Execute planner generalise beyond the names it was tuned on?

The planner dataset (eval/dspy/planner_dataset.json) is scored twice with the live PLANNER prompt and the same model:
once with the registers as they are, once with every register and field renamed, as a new department's source would
name them (dar -> aajeevika_book, income -> kamai, ...). Labels and register names are reworded too. A planner that
works from keywords ("for income use the dar table") drops on the renamed set; one that reads what each register holds
does not. Decision tables and business plans are left out: their tables are fixed in code, not chosen by the planner.

    .venv/bin/python scripts/eval_planner_shift.py [--split test] [--limit N] [--threads 2]

Writes eval/planner_shift_results.json (appends a row per run) and prints both scores by category.
"""
import argparse
import json
import re
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'server'), str(ROOT / 'scripts')]

import dspy_planner as dp  # noqa: E402  (its dataset, contexts and code metric; DSPy itself is never imported)

SKIP = {'bank_ready', 'lakhpati', 'business_plan'}
TABLES = {'savings': 'bachat_khata', 'loans': 'rin_khata', 'dar': 'aajeevika_book', 'enterprise': 'udyam',
          'wages_vbg': 'rozgar_record', 'agristack': 'kisan_record', 'meetings': 'baithak'}
REGISTER_NAMES = {'savings': 'Bachat khata (monthly deposits)', 'loans': 'Rin khata (borrowings)',
                  'dar': 'Aajeevika book (livelihood earnings and spending)', 'enterprise': 'Udyam details (her business)',
                  'wages_vbg': 'Rozgar record (guaranteed work)', 'agristack': 'Kisan record (farm)',
                  'meetings': 'Baithak register (group meetings)'}
FIELDS = {'month': 'mahina', 'amount': 'jama', 'cumulative': 'kul_jama', 'income': 'kamai', 'expense': 'kharch',
          'cycle_no': 'chakra', 'activity': 'kaam', 'units_sold': 'becha', 'unit': 'ikaai', 'sale_rate': 'bhav',
          'loan_id': 'rin_id', 'source': 'srot', 'purpose': 'uddeshya', 'disbursed_on': 'diya_gaya', 'rate_pct': 'byaj_dar',
          'tenure_months': 'avadhi', 'emi': 'kist', 'outstanding': 'baaki', 'overdue_days': 'der_din',
          'enterprise_id': 'udyam_id', 'type': 'prakar', 'started_on': 'shuru', 'units': 'sankhya', 'unit_label': 'sankhya_naam',
          'monthly_turnover': 'mahina_bikri', 'monthly_cost': 'mahina_kharch', 'assets_value': 'sampatti',
          'job_card_no': 'job_card', 'days_worked': 'kaam_ke_din', 'wages_paid': 'mazdoori_mili', 'wages_pending': 'mazdoori_baaki',
          'farmer_id': 'kisan_id', 'land_acres': 'zameen_acre', 'irrigated': 'sinchit', 'crop_kharif': 'kharif_fasal',
          'crop_rabi': 'rabi_fasal', 'date': 'tareekh', 'held': 'hui', 'attendance': 'hazri', 'savings_collected': 'bachat_jama',
          'loans_given': 'rin_diye', 'repayments_due': 'vapsi_baaki', 'repayments_made': 'vapsi_hui', 'books_updated': 'khate_taaza'}
LINE = re.compile(r'^(  - table )(\w+)(: )(.*?)((?: \[[^\]]*\])?\. Fields: )(.*)$')
FIELD = re.compile(r'(\w+) \(([^)]*)\)')


def rename_registers(text):
    out = []
    for line in text.splitlines():
        m = LINE.match(line)
        if not m or m.group(2) not in TABLES:
            out.append(line)
            continue
        fields = FIELD.sub(lambda f: f'{FIELDS.get(f.group(1), f.group(1))} ({f.group(2)})', m.group(6))
        out.append(f'{m.group(1)}{TABLES[m.group(2)]}{m.group(3)}{REGISTER_NAMES[m.group(2)]}{m.group(5)}{fields}')
    return '\n'.join(out)


def rename_contexts(contexts):
    out = json.loads(json.dumps(contexts))
    for info in out['didis'].values():
        info['registers'] = rename_registers(info['registers'])
        info['tables'] = {s: {TABLES.get(t, t): [FIELDS.get(f, f) for f in cols] for t, cols in tables.items()}
                          for s, tables in info['tables'].items()}
    return out


def rename_case(case):
    case = json.loads(json.dumps(case))
    case['expected']['tables'] = {TABLES.get(t, t): {k: [FIELDS.get(f, f) for f in v] for k, v in spec.items()}
                                  for t, spec in case['expected']['tables'].items()}
    return case


def instructions():
    """The live PLANNER prompt without its registers, rendered as plan_execute.run renders it."""
    import tools
    from agents import plan_execute
    from consent import catalog
    from wallet import service as wallet_service
    return plan_execute.PLANNER % (', '.join(tools.DECISIONS), ', '.join(catalog.PURPOSES), ', '.join(catalog.SCHEME_INFO),
                                   ', '.join(wallet_service.KINDS), ', '.join(wallet_service.VERIFIERS), '')


def ask(model, system, case, problem=''):
    from llm import nvidia
    history = [m for q, a in case['history'] for m in ({'role': 'user', 'content': q}, {'role': 'assistant', 'content': a})]
    messages = [{'role': 'system', 'content': system}, *history, {'role': 'user', 'content': case['question'] + problem}]
    return nvidia.chat(model, messages, max_tokens=600, temperature=0, deadline=time.monotonic() + 90)['message']['content']


def planner_text(path):
    """PLANNER from another copy of plan_execute.py, to score an older prompt on the same inputs."""
    source = Path(path).read_text(encoding='utf-8')
    start = source.index('PLANNER = """') + len('PLANNER = """')
    return source[start:source.index('"""', start)]


def run(cases, contexts, model, threads):
    head = instructions()

    def one(case):
        system = head + contexts['didis'][case['didi']]['registers']
        try:
            text = ask(model, system, case)
            plan, problem = dp.check(contexts, case['didi'], text)
            if not plan:  # plan_execute.run asks once more with the problem, as here
                text = ask(model, system, case, f'\n\n({problem})')
        except Exception as error:  # noqa: BLE001 - an unreachable model scores 0 for that case, and says why
            return case, 0.0, f'error: {error}'[:200]
        value, feedback = dp.score(contexts, case, text)
        return case, value, feedback

    with ThreadPoolExecutor(threads) as pool:
        return list(pool.map(one, cases))


def summary(rows):
    by = defaultdict(list)
    for case, value, _ in rows:
        by[case['category']].append(value)
    return round(sum(v for _, v, _ in rows) / len(rows), 3), {k: round(sum(v) / len(v), 2) for k, v in sorted(by.items())}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--split', default='test')
    parser.add_argument('--limit', type=int, default=0)
    parser.add_argument('--threads', type=int, default=2)
    parser.add_argument('--label', default='production PLANNER')
    parser.add_argument('--contexts', help='saved contexts.json to use instead of eval/dspy/contexts.json')
    parser.add_argument('--planner-from', help='score the PLANNER prompt in this copy of plan_execute.py instead')
    args = parser.parse_args()
    if args.planner_from:
        from agents import plan_execute
        plan_execute.PLANNER = planner_text(args.planner_from)
    import settings  # noqa: F401  (loads .env)
    from llm import nvidia
    model = nvidia.DEFAULT_MODEL
    data = json.loads(dp.DATASET.read_text(encoding='utf-8'))['cases']
    cases = [c for c in data if c['split'] in args.split.split(',') and c['category'] not in SKIP]
    cases = cases[:args.limit] if args.limit else cases
    contexts = json.loads(Path(args.contexts or dp.CONTEXTS).read_text(encoding='utf-8'))
    as_is = run(cases, contexts, model, args.threads)
    renamed = run([rename_case(c) for c in cases], rename_contexts(contexts), model, args.threads)
    a, b = summary(as_is), summary(renamed)
    print(f'\n{model} · {args.label} · {len(cases)} cases ({args.split})')
    print(f'registers as named: {a[0]}   renamed: {b[0]}   drop: {round(a[0] - b[0], 3)}')
    for cat in a[1]:
        print(f'  {cat:18} {a[1][cat]:.2f} -> {b[1][cat]:.2f}')
    for name, rows in (('as named', as_is), ('renamed', renamed)):
        for v, cid, f in sorted(((v, c['id'], f) for c, v, f in rows if v < 1), key=lambda x: x[0])[:8]:
            print(f'  {name} {v:.2f} {cid}: {f[:170]}')
    out = ROOT / 'eval' / 'planner_shift_results.json'
    rows = json.loads(out.read_text(encoding='utf-8')) if out.exists() else []
    rows.append({'when': time.strftime('%Y-%m-%d %H:%M'), 'model': model, 'label': args.label, 'split': args.split,
                 'n': len(cases), 'as_named': a[0], 'renamed': b[0], 'by_category': {'as_named': a[1], 'renamed': b[1]},
                 'renamed_cases': [{'id': c['id'], 'score': v, 'feedback': f} for c, v, f in renamed]})
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
