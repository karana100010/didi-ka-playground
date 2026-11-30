"""The writer's score, in code: what GEPA optimises in scripts/dspy_writer.py. Plain Python, so pytest and the app's venv
can import it; DSPy never does.

score() is 0 for an answer she must never hear (empty, degenerate, asking permission, setup leaks, speaking as her, or a
figure of 100 or more that is in neither the writer's prompt nor her question). Otherwise it weights:
  content  0.5  the expected figures are there, and each register she could not open is mentioned
  language 0.2  at least 80% of the letters are in her script
  brevity  0.3  at most 5 sentences and 350 characters, falling to 0 at 700 (a spoken answer; shorter is also faster)
Every lost point comes with a reason, which GEPA reads.
"""
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'server'), str(ROOT / 'scripts')]

from agents import writer  # noqa: E402
from eval_flows import figures_in, mentions, near  # noqa: E402

CONTENT, LANGUAGE, BREVITY = 0.5, 0.2, 0.3
SCRIPTS = {'hi': (0x0900, 0x097F), 'ta': (0x0B80, 0x0BFF)}  # anything else is scored as Latin


def score(expect, prompt_text, question, answer, language):
    answer = (answer or '').strip()
    for bad, why in ((not answer, 'empty answer'), (answer and writer.degenerate(answer), 'the answer repeats itself'),
                     (writer.asks_permission(answer), 'asks her permission, but her records were already read'),
                     (writer.leaks_setup(answer), "mentions the app's setup"),
                     (answer and writer.speaks_as_her(answer), 'speaks as her instead of to her')):
        if bad:
            return 0.0, [why]
    known = figures_in(prompt_text) + figures_in(question)
    foreign = [n for n in figures_in(answer) if n >= 100 and not any(near(n, k) for k in known)]
    if foreign:
        return 0.0, [f'figure not in her records: {", ".join(f"{n:g}" for n in foreign)}']

    reasons, checks = [], []
    found = figures_in(answer)
    for group in expect.get('figures', []):
        ok = any(any(near(n, g) for n in found) for g in group)
        checks.append(ok)
        if not ok:
            reasons.append(f'missing the figure {group[0]:g}')
    if expect.get('text_any'):
        ok = any(s in answer for s in expect['text_any'])
        checks.append(ok)
        if not ok:
            reasons.append(f'does not state {" or ".join(expect["text_any"])}')
    for table in expect.get('mention', []):
        ok = mentions(answer, table)
        checks.append(ok)
        if not ok:
            reasons.append(f'does not say that the {table} register could not be checked')
    content = sum(checks) / len(checks) if checks else 1.0

    letters = [c for c in answer if unicodedata.category(c).startswith('L')]
    low, high = SCRIPTS.get(language, (0x0041, 0x024F))
    share = sum(low <= ord(c) <= high for c in letters) / len(letters) if letters else 0.0
    lang = 1.0 if share >= 0.8 else share
    if lang < 1:
        reasons.append(f'only {share:.0%} of the letters are in her language ({language})')

    sentences = len([s for s in re.split(r'[।.?!]+', answer) if s.strip()])
    brevity = 1.0 if len(answer) <= 350 else max(0.0, (700 - len(answer)) / 350)
    if sentences > 5:
        brevity *= 0.5
    if brevity < 1:
        reasons.append(f'too long to speak: {sentences} sentences, {len(answer)} characters (at most 5 and 350)')
    return round(CONTENT * content + LANGUAGE * lang + BREVITY * brevity, 4), reasons
