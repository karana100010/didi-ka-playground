"""The writer metric (scripts/writer_metric.py) and the GEPA dataset helpers (scripts/dspy_writer.py), which import no DSPy."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))
import writer_metric  # noqa: E402

PROMPT = 'Facts: {"cumulative": 12000}'
QUESTION = 'मेरी कुल बचत कितनी है?'
GOOD = 'सुनीता जी, आपकी कुल बचत ₹12,000 है।'


def test_perfect_answer_scores_one():
    assert writer_metric.score({'figures': [[12000]]}, PROMPT, QUESTION, GOOD, 'hi') == (1.0, [])


def test_foreign_figure_scores_zero():
    value, reasons = writer_metric.score({'figures': [[12000]]}, PROMPT, QUESTION, 'सुनीता जी, आपकी कुल बचत ₹13,000 है।', 'hi')
    assert value == 0.0 and any('13000' in r for r in reasons)


def test_missing_mention_loses_content():
    value, reasons = writer_metric.score({'figures': [[12000]], 'mention': ['loans']}, PROMPT, QUESTION, GOOD, 'hi')
    assert value == 0.75 and any('loans' in r for r in reasons)


def test_language_uses_her_script():
    value, reasons = writer_metric.score({'figures': [[12000]]}, PROMPT, QUESTION, GOOD, 'ta')
    assert value == 0.8 and reasons


def test_long_answer_loses_brevity():
    sentences = [GOOD,
                 'आपका समूह हर महीने बैठक करता है और सभी दीदियाँ मिलकर अपनी बचत जमा करती हैं, जो बहुत अच्छी आदत है।',
                 'नियमित बचत से समूह की साख बढ़ती है और बैंक से कर्ज़ मिलना आसान हो जाता है।',
                 'अगर आप चाहें तो अगले महीने से थोड़ा ज़्यादा जमा करके अपना लक्ष्य जल्दी पा सकती हैं।',
                 'बचत का पैसा मुश्किल समय में परिवार के काम आता है, जैसे बीमारी या पढ़ाई का खर्च।',
                 'आपकी पासबुक में हर जमा की तारीख लिखी रहती है, उसे संभालकर रखिए।',
                 'समूह की सचिव से आप कभी भी अपनी जमा राशि की जानकारी ले सकती हैं।',
                 'आजीविका मिशन में जुड़ी दीदियाँ अपनी बचत से छोटे धंधे भी शुरू करती हैं, जैसे सिलाई, किराना या डेयरी, और धीरे-धीरे अपनी आमदनी बढ़ाती हैं।',
                 'क्या आप जानना चाहेंगी कि हर महीने थोड़ा और जमा करने से साल के अंत में कितना होगा?']
    answer = ' '.join(sentences)
    assert len(answer) >= 700
    value, reasons = writer_metric.score({'figures': [[12000]]}, PROMPT, QUESTION, answer, 'hi')
    assert value == 0.7 and reasons


import json  # noqa: E402

import dspy_writer  # noqa: E402

SYSTEM = 'PERSONA\n- Reply only in Hindi, in Devanagari script.\n'


def writer_run(case, facts='{"a": 1}', messages=True):
    msgs = [{'role': 'system', 'content': SYSTEM + dspy_writer.INSTRUCTIONS + f'\n\nFacts:\n{facts}'},
            {'role': 'user', 'content': QUESTION}]
    return {'flow': 'pe_code', 'case': case, 'writer_messages': msgs if messages else None}


def test_render_swaps_only_the_instructions():
    messages = writer_run('D-001-savings')['writer_messages']
    out = dspy_writer.render(messages, 'NEW')
    assert out[0]['content'] == SYSTEM + 'NEW\n\nFacts:\n{"a": 1}' and out[1] == messages[1]
    assert messages[0]['content'].startswith(SYSTEM + dspy_writer.INSTRUCTIONS)  # the input is not changed


def test_render_refuses_unknown_prompt():
    import pytest
    with pytest.raises(ValueError):
        dspy_writer.render([{'role': 'system', 'content': 'something else'}], 'NEW')


def test_runs_without_writer_prompt_are_skipped(tmp_path):
    (tmp_path / 'a.json').write_text(json.dumps({'runs': [writer_run('D-001-savings')]}))
    (tmp_path / 'b.json').write_text(json.dumps({'runs': [writer_run('D-001-loans', messages=False)]}))
    data = dspy_writer.build_dataset([tmp_path / 'a.json', tmp_path / 'b.json'])
    items = [i for split in data.values() for i in split]
    assert [i['case'] for i in items] == ['D-001-savings']
    assert items[0]['language'] == 'hi' and items[0]['question'] == QUESTION and items[0]['topic'] == 'savings'


def test_split_keeps_a_case_in_one_split(tmp_path):
    runs = [writer_run('D-001-savings')] * 3 + [writer_run('D-002-savings', facts=f'{{"b": {i}}}') for i in range(3)] + \
        [writer_run(f'D-00{d}-savings') for d in range(3, 9)]
    (tmp_path / 'r.json').write_text(json.dumps({'runs': runs}))
    data = dspy_writer.build_dataset([tmp_path / 'r.json'])
    where = {}
    for name, split in data.items():
        for item in split:
            where.setdefault(item['case'], set()).add(name)
    assert sum(i['case'] == 'D-001-savings' for s in data.values() for i in s) == 1  # identical prompts kept once
    assert sum(i['case'] == 'D-002-savings' for s in data.values() for i in s) == 3
    assert all(len(s) == 1 for s in where.values()) and all(data[k] for k in ('train', 'val', 'test'))


def test_text_any_is_a_content_check():
    expect = {'text_any': ['0.6']}
    assert writer_metric.score(expect, 'Facts: {"land_acres": 0.6}', 'मेरे पास कितनी ज़मीन है?', 'सुनीता जी, आपके पास 0.6 एकड़ ज़मीन है।', 'hi') == (1.0, [])
    value, reasons = writer_metric.score(expect, 'Facts: {"land_acres": 0.6}', 'मेरे पास कितनी ज़मीन है?', 'सुनीता जी, आपके पास ज़मीन है।', 'hi')
    assert value == 0.5 and any('0.6' in r for r in reasons)


def rated(verdict, suggestion_hi=None, messages=True):
    return {'run_id': 'run_1', 'verdict': verdict, 'suggestion_hi': suggestion_hi, 'question': QUESTION, 'answer': GOOD,
            'writer_messages': writer_run('x')['writer_messages'] if messages else None}


def test_an_incorrect_rating_trains_on_the_suggestion():
    item = dspy_writer.feedback_items([rated('incorrect', 'आपकी कुल बचत ₹12,500 है।')])[0]
    assert item['case'] == 'feedback-run_1' and item['topic'] == 'feedback' and item['language'] == 'hi'
    assert item['reference'] == 'आपकी कुल बचत ₹12,500 है।' and item['expect'] == {'figures': [[12500]]}


def test_a_correct_rating_trains_on_the_answer():
    item = dspy_writer.feedback_items([rated('correct')])[0]
    assert item['reference'] == GOOD and item['expect'] == {'figures': [[12000]]}


def test_ratings_without_a_prompt_or_a_hindi_suggestion_are_skipped():
    assert dspy_writer.feedback_items([rated('correct', messages=False), rated('incorrect'), rated('incorrect', '')]) == []


def test_the_reference_answer_is_gepa_feedback():
    item = dspy_writer.feedback_items([rated('incorrect', 'आपकी कुल बचत ₹12,500 है।')])[0]
    value, reasons = dspy_writer.score_item(item, GOOD)
    assert value < 1 and any('आपकी कुल बचत ₹12,500 है।' in r for r in reasons)
