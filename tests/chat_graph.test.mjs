import test from 'node:test';
import assert from 'node:assert/strict';
import { buildGraph, toCypher } from '../web/chat-graph.js';

const session = {
    didi: { didi_id: 'D-001', name: 'Sunita Devi', name_local: 'सुनीता देवी', shg_name: 'Maa Durga SHG' },
    turns: [{ id: 't1', question: 'मेरी बचत कितनी है?', answer: '₹12,000', status: 'done' },
            { id: 't2', question: 'और लोन?', answer: '', status: 'done' }],
};
const consents = [  // newest first, as the API sends them
    { id: 'c2', turn_id: 't2', status: 'denied', used: false, purpose: { id: 'loan_question', en: 'Loan question' }, registers: [{ en: 'Loan register', hi: 'लोन रजिस्टर' }] },
    { id: 'c1', turn_id: 't1', status: 'granted', used: true, purpose: { id: 'savings_question', en: 'Savings question' }, registers: [{ en: 'Savings register', hi: 'बचत रजिस्टर' }] },
];

test('the chat becomes didi, questions in order, permissions, purposes and registers', () => {
    const { nodes, links } = buildGraph(session, consents, 'en');
    const rel = (s, r, t) => links.some(l => l.source === s && l.rel === r && l.target === t);
    assert.deepEqual(nodes.map(n => n.type).sort(), ['Consent', 'Consent', 'Didi', 'Purpose', 'Purpose', 'Question', 'Question', 'Register', 'Register', 'SHG']);
    assert.ok(rel('t:t1', 'NEXT', 't:t2') && rel('didi', 'MEMBER_OF', 'shg'));
    assert.ok(rel('t:t1', 'NEEDED', 'c:c1') && rel('c:c1', 'READ', 'r:Savings register'), 'a used, granted permission READ its register');
    assert.ok(rel('c:c2', 'COVERS', 'r:Loan register'), 'a refused one only COVERS it');
});

test('the Cypher export creates every node and link with escaped text', () => {
    const graph = buildGraph({ ...session, turns: [{ id: 't1', question: 'say "hi"\nnow', status: 'done' }] }, [], 'en');
    const cypher = toCypher(graph);
    assert.match(cypher, /CREATE \(n0:Didi \{key: "didi"/);
    assert.match(cypher, /question: "say \\"hi\\"\\nnow"/);
    assert.equal((cypher.match(/\)-\[:/g) || []).length, graph.links.length);
});
