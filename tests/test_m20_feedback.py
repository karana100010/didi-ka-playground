"""M20: rating answers. Each run keeps its writer prompt; a rating (correct, or incorrect with a suggested answer saved as
typed and in Hindi) is stored beside it, so scripts/dspy_writer.py can turn real conversations into GEPA data."""
import json

import pytest

from conftest import WS, login
from test_m4 import lokos_id, run_turn

SAVINGS_Q = 'मेरी कुल बचत कितनी है?'
WRITER_TEXT = 'सुनीता जी, आपकी कुल बचत ₹12,000 है।'


def answered(client, fake_llm, didi='D-001'):
    session = login(client, didi, verify='off', critic=False)
    plan = {'needs_records': True, 'purpose': 'savings_question', 'scheme_topics': [], 'steps': ['Read'],
            'items': [{'source': lokos_id(client), 'table': 'savings', 'fields': ['month', 'cumulative']}]}
    fake_llm.script += [json.dumps(plan), WRITER_TEXT]
    events, end = run_turn(client, session, SAVINGS_Q)
    assert end['status'] == 'done'
    return session, end['runs'][0]['id']


def rate(client, run_id, headers=WS, **body):
    return client.put(f'/v1/runs/{run_id}/feedback', headers=headers, json=body)


def test_the_writer_prompt_is_kept_for_the_run(client, fake_llm):
    from core import store
    _, run_id = answered(client, fake_llm)
    assert store.run_prompt(run_id) == fake_llm.calls[1]['messages']


def test_a_correct_rating_is_saved_with_the_prompt(client, fake_llm):
    from core import store
    _, run_id = answered(client, fake_llm)
    out = rate(client, run_id, verdict='correct')
    assert out.status_code == 200 and out.json()['verdict'] == 'correct' and out.json()['suggestion'] is None
    row = store.feedback_rows()[0]
    assert row['run_id'] == run_id and row['question'] == SAVINGS_Q and row['answer'] == WRITER_TEXT
    assert row['writer_messages'] == fake_llm.calls[1]['messages'] and row['language'] == 'hi'


def test_a_suggestion_is_saved_as_typed_and_in_hindi(client, fake_llm, monkeypatch):
    from agents import pivot
    calls = []
    monkeypatch.setattr(pivot, 'translate', lambda text, source, target, names=(): calls.append((source, target)) or f'HI:{text}')
    _, run_id = answered(client, fake_llm)
    out = rate(client, run_id, verdict='incorrect', suggestion='Your total savings are Rs 12,000.').json()
    assert out['suggestion'] == 'Your total savings are Rs 12,000.' and out['suggestion_hi'] == 'HI:Your total savings are Rs 12,000.'
    assert calls == [('en', 'hi')] and out['suggestion_language'] == 'en'


def test_a_hindi_suggestion_is_not_translated(client, fake_llm, monkeypatch):
    from agents import pivot
    monkeypatch.setattr(pivot, 'translate', lambda *a, **k: pytest.fail('a Hindi suggestion was sent to translation'))
    _, run_id = answered(client, fake_llm)
    out = rate(client, run_id, verdict='incorrect', suggestion='आपकी कुल बचत ₹12,500 है।').json()
    assert out['suggestion_hi'] == 'आपकी कुल बचत ₹12,500 है।' and out['suggestion_language'] == 'hi'


def test_a_failed_translation_still_saves_the_rating(client, fake_llm, monkeypatch):
    from agents import pivot
    from core import store

    def broken(*a, **k):
        raise RuntimeError('Bhashini timed out')
    monkeypatch.setattr(pivot, 'translate', broken)
    _, run_id = answered(client, fake_llm)
    out = rate(client, run_id, verdict='incorrect', suggestion='Rs 12,500')
    assert out.status_code == 200 and out.json()['suggestion_hi'] is None and 'timed out' in out.json()['translation_error']
    assert store.feedback_rows()[0]['suggestion'] == 'Rs 12,500'


def test_rating_again_replaces_the_rating(client, fake_llm):
    from core import store
    _, run_id = answered(client, fake_llm)
    rate(client, run_id, verdict='incorrect', suggestion='आपकी कुल बचत ₹12,500 है।')
    rate(client, run_id, verdict='correct')
    rows = store.feedback_rows()
    assert len(rows) == 1 and rows[0]['verdict'] == 'correct' and rows[0]['suggestion'] is None


def test_another_workspace_cannot_rate_the_run(client, fake_llm):
    _, run_id = answered(client, fake_llm)
    assert rate(client, run_id, headers={**WS, 'X-Workspace': 'someone-else-0001'}, verdict='correct').status_code == 404


def test_an_unknown_verdict_is_refused(client, fake_llm):
    _, run_id = answered(client, fake_llm)
    assert rate(client, run_id, verdict='maybe').status_code == 422


def test_forgetting_her_history_removes_prompts_and_ratings(client, fake_llm):
    from core import store
    _, run_id = answered(client, fake_llm)
    rate(client, run_id, verdict='correct')
    store.forget_didi_turns(WS['X-Workspace'], 'D-001')
    assert store.run_prompt(run_id) is None and store.feedback_rows() == []
