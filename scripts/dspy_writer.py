"""DSPy GEPA on Plan-and-Execute's writer (a prototype; the app never imports DSPy).

The writer turns the facts the plan fetched into her spoken answer (WRITER in server/agents/plan_execute.py). The
prompts are captured from live eval runs, so the baseline is exactly production; GEPA rewrites only the
instruction block, and scripts/writer_metric.py scores each answer in code with a reason for every lost point.

    .venv/bin/python scripts/eval_flows.py --flows pe_code --repeats 3 --capture-writer --tag writer-capture
    .venv/bin/python scripts/dspy_writer.py dataset                  # eval/dspy/writer_dataset.json
    .venv/bin/python scripts/dspy_writer.py dataset --feedback       # ... plus the answers people rated in the app
    .dspy-venv/bin/python scripts/dspy_writer.py eval                # the production instructions, held-out
    .dspy-venv/bin/python scripts/dspy_writer.py optimize --reflection claude-cli/claude-opus-5-5 --name opus
    .dspy-venv/bin/python scripts/dspy_writer.py eval --program eval/dspy/writer_program-opus.json

Results go to eval/dspy/writer_results.json, one row per eval.
"""
import argparse
import json
import random
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'scripts')]
OUT = ROOT / 'eval' / 'dspy'
DATASET, RESULTS = OUT / 'writer_dataset.json', OUT / 'writer_results.json'
GEMMA = 'bhashini/google/gemma-4-26B-A4B-it'
SCRIPTS = {'Devanagari': 'hi', 'Tamil': 'ta'}


# The writer's instruction block as production sends it (WRITER in server/agents/plan_execute.py, before its facts).
INSTRUCTIONS = (ROOT / 'server' / 'agents' / 'writer_instructions.txt').read_text(encoding='utf-8').strip()


def render(messages, instructions):
    """A copy of a captured writer call with the instruction block replaced."""
    system = messages[0]['content'] if messages and messages[0]['role'] == 'system' else ''
    if system.count(INSTRUCTIONS) != 1:
        raise ValueError('not a writer prompt: the production instruction block is not in its system message once')
    return [{**messages[0], 'content': system.replace(INSTRUCTIONS, instructions)}, *messages[1:]]


def build_dataset(run_files, seed=13, extra=()):
    """Writer prompts from eval runs, deduplicated per case, plus `extra` items (rated answers), split 60/20/20 by case
    within each topic."""
    import eval_flows
    cases = {c['id']: c for c in eval_flows.build_cases()}
    items, seen = [], set()
    for path in run_files:
        for run in json.loads(Path(path).read_text(encoding='utf-8'))['runs']:
            messages = run.get('writer_messages')
            key = (run['case'], json.dumps(messages, ensure_ascii=False, sort_keys=True))
            if not messages or key in seen:
                continue
            seen.add(key)
            items.append({'case': run['case'], 'topic': run['case'][6:], 'expect': cases[run['case']]['expect'],
                          'language': language_of_prompt(messages), 'messages': messages,
                          'question': next(m['content'] for m in reversed(messages) if m['role'] == 'user')})
    items += list(extra)
    rng, split_of = random.Random(seed), {}
    for topic in sorted({i['topic'] for i in items}):
        ids = sorted({i['case'] for i in items if i['topic'] == topic})
        rng.shuffle(ids)
        n_train, n_val = round(0.6 * len(ids)), round(0.2 * len(ids))
        for k, case in enumerate(ids):
            split_of[case] = 'train' if k < n_train else 'val' if k < n_train + n_val else 'test'
    return {name: [i for i in items if split_of[i['case']] == name] for name in ('train', 'val', 'test')}


def score_item(item, answer):
    known = ' '.join(m['content'] for m in item['messages'] if isinstance(m.get('content'), str))
    import writer_metric
    value, reasons = writer_metric.score(item['expect'], known, item['question'], answer, item['language'])
    if value < 1 and item.get('reference'):
        reasons = [*reasons, f'A person who checked this conversation gave this answer as right: {item["reference"]}']
    return value, reasons


def language_of_prompt(messages):
    script = re.search(r'Reply only in [^,]+, in (\w+) script', messages[0]['content'])
    return SCRIPTS.get(script.group(1), 'en') if script else 'en'


def feedback_items(rows):
    """Rated answers as training items: the kept writer input, and as reference the suggestion in Hindi (marked
    incorrect) or the answer itself (marked correct). Its figures of 100 or more are the figures to state."""
    import eval_flows
    items = []
    for row in rows:
        reference = row['answer'] if row['verdict'] == 'correct' else row.get('suggestion_hi')
        if not row.get('writer_messages') or not reference:
            continue
        # shortcut: a year in the reference (2026) counts as a figure to state; filter dates if it skews scores.
        figures = [[n] for n in eval_flows.figures_in(reference) if n >= 100]
        items.append({'case': f'feedback-{row["run_id"]}', 'topic': 'feedback', 'expect': {'figures': figures} if figures else {},
                      'language': language_of_prompt(row['writer_messages']), 'messages': row['writer_messages'],
                      'question': row['question'], 'reference': reference})
    return items


def dspy_parts():
    import dspy

    class Write(dspy.Signature):
        messages_json: str = dspy.InputField()
        answer: str = dspy.OutputField()

    Write = Write.with_instructions(INSTRUCTIONS)

    class WriterAdapter(dspy.ChatAdapter):
        """Sends the captured writer call with the candidate instructions; GEPA's own calls use the ChatAdapter."""

        def __init__(self):
            super().__init__(use_json_adapter_fallback=False)

        def format(self, signature, demos, inputs):
            if 'messages_json' not in signature.input_fields:
                return super().format(signature, demos, inputs)
            return render(json.loads(inputs['messages_json']), signature.instructions)

        def parse(self, signature, completion):
            if 'messages_json' not in signature.input_fields:
                return super().parse(signature, completion)
            return {'answer': completion or ''}

    class Writer(dspy.Module):
        def __init__(self):
            super().__init__()
            self.write = dspy.Predict(Write)

        def forward(self, messages_json):
            return self.write(messages_json=messages_json)

    return dspy, Writer, WriterAdapter


def examples(dspy, split):
    data = json.loads(DATASET.read_text(encoding='utf-8'))
    return [dspy.Example(messages_json=json.dumps(i['messages'], ensure_ascii=False), item=i).with_inputs('messages_json')
            for i in data[split]]


def run_eval(args):
    from dspy_planner import make_lm
    dspy, Writer, WriterAdapter = dspy_parts()
    dspy.configure(lm=make_lm(GEMMA, max_tokens=450), adapter=WriterAdapter())
    program = Writer()
    if args.program:
        program.load(str(ROOT / args.program))
    rows = []
    for ex in examples(dspy, args.split):
        try:
            answer = program(messages_json=ex.messages_json).answer
        except Exception as error:  # noqa: BLE001 - an unreachable model scores 0 for that case, and says why
            answer, value, reasons = '', 0.0, [f'error: {error}'[:300]]
        else:
            value, reasons = score_item(ex.item, answer)
        rows.append({'case': ex.item['case'], 'score': value, 'reasons': reasons, 'answer': answer})
    mean = round(sum(r['score'] for r in rows) / len(rows), 4) if rows else 0.0
    results = json.loads(RESULTS.read_text(encoding='utf-8')) if RESULTS.exists() else []
    results.append({'at': time.strftime('%Y-%m-%d %H:%M'), 'program': args.program or 'production', 'model': GEMMA,
                    'split': args.split, 'n': len(rows), 'score': mean, 'rows': rows})
    RESULTS.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'{args.program or "production"} on {args.split}: {mean} (n={len(rows)})')


def run_optimize(args):
    from dspy_planner import make_lm
    dspy, Writer, WriterAdapter = dspy_parts()
    dspy.configure(lm=make_lm(GEMMA, max_tokens=450), adapter=WriterAdapter())

    def metric(gold, pred, trace=None, pred_name=None, pred_trace=None):
        value, reasons = score_item(gold.item, pred.answer)
        return dspy.Prediction(score=value, feedback='; '.join(reasons) or 'A good answer: keep what made it work.')

    optimizer = dspy.GEPA(metric=metric, max_metric_calls=args.budget, reflection_minibatch_size=5,
                          reflection_lm=make_lm(args.reflection, max_tokens=6000), seed=0, track_stats=True)
    best = optimizer.compile(Writer(), trainset=examples(dspy, 'train'), valset=examples(dspy, 'val'))
    path = OUT / f'writer_program-{args.name}.json'
    best.save(str(path))
    print(f'wrote {path.relative_to(ROOT)}')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    d = sub.add_parser('dataset')
    d.add_argument('--runs', nargs='+', default=[str(p) for p in sorted((ROOT / 'eval' / 'flows').glob('*.json'))])
    d.add_argument('--feedback', action='store_true', help="add the answers people rated in the app (needs the app's database)")
    e = sub.add_parser('eval')
    e.add_argument('--program')
    e.add_argument('--split', default='test')
    o = sub.add_parser('optimize')
    o.add_argument('--reflection', default='claude-cli/claude-opus-5-5')
    o.add_argument('--name', required=True)
    o.add_argument('--budget', type=int, default=350)
    args = parser.parse_args()
    if args.command == 'dataset':
        extra = []
        if args.feedback:
            sys.path.insert(0, str(ROOT / 'server'))
            from core import store
            extra = feedback_items(store.feedback_rows())
        data = build_dataset(args.runs, extra=extra)
        DATASET.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        print(', '.join(f'{k}: {len(v)} items, {len({i["case"] for i in v})} cases' for k, v in data.items()))
    elif args.command == 'eval':
        run_eval(args)
    else:
        run_optimize(args)


if __name__ == '__main__':
    main()
