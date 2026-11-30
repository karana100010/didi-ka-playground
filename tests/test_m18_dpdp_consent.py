"""DPDP Act 2023 and Rules 2025 on the consent record: the notice names who asks, how to withdraw, her rights and the
Board (s.5, Rule 3); withdrawing is as easy as saying yes (s.6(4)) and stops further reads (s.6(6)); the record keeps
the notice version and when and how she withdrew, and so does her receipt (s.6(10))."""
import json

import pytest

from conftest import WS, login
from test_m4 import lokos_id, run_turn


def savings_turn(client, session, fake_llm):
    plan = {'needs_records': True, 'purpose': 'savings_question', 'scheme_topics': [], 'steps': ['Read her savings'],
            'items': [{'source': lokos_id(client), 'table': 'savings', 'fields': ['month', 'cumulative']}]}
    fake_llm.script += [json.dumps(plan), 'सुनीता जी, आपके बचत रजिस्टर के अनुसार आपकी बचत हर महीने जमा हुई है।']
    return run_turn(client, session, 'मेरी कुल बचत कितनी है?')


def consents(client, session):
    return client.get(f'/v1/sessions/{session["id"]}/consents', headers=WS).json()['consents']


def test_notice_names_who_asks_how_to_withdraw_her_rights_and_the_board(client, fake_llm):
    import settings
    from consent import catalog
    session = login(client, 'D-001', agent='plan_execute', critic=False)
    events, _ = savings_turn(client, session, fake_llm)
    request = next(e['data'] for e in events if e['type'] == 'consent_request')
    for lang in ('hi', 'en'):
        told = request['statement'][lang]
        assert told['notice_version'] == catalog.NOTICE_VERSION
        assert settings.GRIEVANCE_CONTACT in told['rights']
        assert all(told[part] in told['speech'] for part in ('fiduciary', 'withdraw', 'rights'))  # the voice notice is whole
    assert settings.DATA_FIDUCIARY_HI in request['statement']['hi']['fiduciary']
    assert 'डेटा संरक्षण बोर्ड' in request['statement']['hi']['rights'] and 'Data Protection Board' in request['statement']['en']['rights']
    assert 'मेरी अनुमति वापस लो' in request['statement']['hi']['withdraw']


def test_saying_withdraw_takes_back_her_consents_and_the_next_question_asks_again(client, fake_llm):
    session = login(client, 'D-001', agent='plan_execute', critic=False)
    savings_turn(client, session, fake_llm)
    calls = len(fake_llm.calls)
    events, end = run_turn(client, session, 'मेरी अनुमति वापस लो')
    assert len(fake_llm.calls) == calls, 'code withdraws and words the answer; no LLM'
    assert 'वापस ले ली गई' in end['runs'][0]['result']['answer']
    withdrawn = next(e['data'] for e in events if e['type'] == 'consent_withdrawn')['consent_ids']
    row = next(c for c in consents(client, session) if c['id'] in withdrawn)
    assert row['status'] == 'withdrawn' and row['withdrawal']['by'] == 'text' and row['withdrawal']['was'] == 'granted'

    events, _ = savings_turn(client, session, fake_llm)
    assert any(e['type'] == 'consent_request' for e in events), 'a withdrawn consent is never carried to a new question'

    _, end = run_turn(client, session, 'मेरी सहमति रद्द करो')
    assert 'वापस ले ली गई' in end['runs'][0]['result']['answer']
    _, end = run_turn(client, session, 'मेरी अनुमति वापस लो')
    assert 'कोई अनुमति चालू नहीं' in end['runs'][0]['result']['answer']


def test_button_withdrawal_keeps_her_original_decision_and_records_when(client, fake_llm):
    from core import store
    session = login(client, 'D-001', agent='plan_execute', critic=False)
    savings_turn(client, session, fake_llm)
    consent_id = consents(client, session)[0]['id']
    decided = store.get_consent(consent_id)['decided_at']
    assert client.delete(f'/v1/consents/{consent_id}', headers=WS).json()['status'] == 'withdrawn'
    row = store.get_consent(consent_id)
    assert row['decided_at'] == decided and row['answer']['withdrawal']['by'] == 'button' and row['discarded_at']
    assert row['answer']['history'], 'her original answer stays on the record'
    events = client.get('/v1/audit', headers=WS).json()['events']
    assert any(e['kind'] == 'consent_withdrawn' and e['detail'] == {'consent_id': consent_id, 'by': 'button'} for e in events)


def test_receipt_carries_the_notice_version_and_the_withdrawal(client, fake_llm):
    import settings
    from consent import catalog
    from core import store
    from wallet import service
    session = login(client, 'D-001', agent='plan_execute', critic=False)
    savings_turn(client, session, fake_llm)
    consent_id = consents(client, session)[0]['id']
    client.delete(f'/v1/consents/{consent_id}', headers=WS)
    subject = service.receipt_subject({'name': 'Sunita'}, store.get_consent(consent_id))
    assert subject['notice_version'] == catalog.NOTICE_VERSION and subject['decision'] == 'withdrawn'
    assert subject['withdrawn_at'] and subject['grievance_contact'] == settings.GRIEVANCE_CONTACT
    assert all(service.label(claim)['hi'] != claim for claim in subject if claim not in ('name', 'purpose_id'))


@pytest.mark.parametrize('said, wants', [
    ('मेरी अनुमति वापस लो', True), ('सहमति रद्द कर दीजिए', True), ('मेरी इजाज़त वापस ले लो', True),
    ('withdraw my consent', True), ('please take back my permission', True),
    ('क्या मुझे लोन वापस करने की अनुमति है?', False), ('मेरा कर्ज़ कब वापस होगा', False), ('अनुमति क्यों चाहिए', False),
])
def test_withdrawal_words(said, wants):
    from consent import ledger
    assert ledger.wants_withdrawal(said) is wants
