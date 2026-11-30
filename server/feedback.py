"""Ratings of answers: correct, or incorrect with the answer it should have been. The suggestion is kept as typed and in
Hindi, beside the writer's exact input (store.run_prompts), so scripts/dspy_writer.py can retrain the writer's prompt
with GEPA on real conversations."""
import re

from connectors import ConnectorError
from core import store

SCRIPTS = (('hi', r'[ऀ-ॿ]'), ('ta', r'[஀-௿]'))  # anything else is taken as English


def language_of(text):
    letters = re.findall(r'\w', text)
    for code, pattern in SCRIPTS:
        if letters and len(re.findall(pattern, text)) >= 0.5 * len(letters):
            return code
    return 'en'


def save(workspace, run_id, verdict, suggestion=None):
    run = store.get_run(run_id)
    turn = store.get_turn(workspace, run['turn_id']) if run else None
    session = store.get_session(workspace, turn['session_id']) if turn else None
    answer = ((run or {}).get('result') or {}).get('answer')
    if not session:
        raise ConnectorError('not_found', 'No such answer in this playground.', 404)
    if not answer:
        raise ConnectorError('not_answered', 'This question has no answer to rate yet.', 409)
    suggestion = (suggestion or '').strip() if verdict == 'incorrect' else ''
    row = {'run_id': run_id, 'workspace': workspace, 'turn_id': turn['id'], 'didi_id': str(session['didi_id']),
           'language': (session['didi'] or {}).get('language') or 'hi', 'question': turn['question'], 'answer': answer,
           'verdict': verdict, 'suggestion': suggestion or None, 'suggestion_language': None, 'suggestion_hi': None,
           'translation_error': None}
    if suggestion:
        row['suggestion_language'] = language_of(suggestion)
        if row['suggestion_language'] == 'hi':
            row['suggestion_hi'] = suggestion
        else:
            from agents import pivot
            try:
                row['suggestion_hi'] = pivot.translate(suggestion, row['suggestion_language'], 'hi')
            except Exception as error:  # noqa: BLE001 - keep the rating and what was typed; the Hindi can be redone later
                row['translation_error'] = str(error)[:300]
    store.save_feedback(row)
    return {k: row[k] for k in ('run_id', 'verdict', 'suggestion', 'suggestion_language', 'suggestion_hi', 'translation_error')}
