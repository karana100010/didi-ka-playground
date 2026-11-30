// The chat as a graph: the didi, her questions in order, the permissions each one needed, their purposes and the
// registers they covered. Drawn with D3 (loaded only when opened); "Copy as Cypher" gives the same graph for Neo4j.

const TYPES = {  // label -> how it is drawn
    Didi: { color: '--navy', shape: 'circle', size: 520, fill: true },
    SHG: { color: '--navy', shape: 'circle', size: 260 },
    Question: { color: '--info', shape: 'circle', size: 300 },
    Consent: { color: '--ochre', shape: 'diamond', size: 260 },
    Purpose: { color: '--muted', shape: 'triangle', size: 220 },
    Register: { color: '--grant', shape: 'square', size: 260 },
};
const REFUSED = new Set(['denied', 'withdrawn', 'expired']);

/** {nodes, links} from GET /v1/sessions/{id} and GET /v1/sessions/{id}/consents. Pure, so a test can check it. */
export function buildGraph(session, consents, lang = 'hi') {
    const nodes = new Map(), links = [];
    const add = (id, type, label, props = {}) => nodes.get(id) || nodes.set(id, { id, type, label, props }).get(id);
    const link = (source, rel, target) => links.push({ source, rel, target });
    const words = value => (value && typeof value === 'object' ? value[lang] || value.en || value.hi : value) || '';
    const d = session.didi || {};
    add('didi', 'Didi', d.name_local || d.name || 'Didi', { didi_id: d.didi_id, name: d.name, shg: d.shg_name, village: d.village, district: d.district });
    if (d.shg_name) {
        add('shg', 'SHG', d.shg_name, { shg_id: d.shg_id });
        link('didi', 'MEMBER_OF', 'shg');
    }
    const turns = session.turns || [];
    turns.forEach((t, i) => {
        add(`t:${t.id}`, 'Question', `Q${i + 1}`, { order: i + 1, question: t.question, answer: t.answer || '', mode: t.mode, status: t.status });
        link('didi', 'ASKED', `t:${t.id}`);
        if (i) link(`t:${turns[i - 1].id}`, 'NEXT', `t:${t.id}`);
    });
    for (const c of [...consents].reverse()) {  // the API lists newest first
        const id = `c:${c.id}`;
        add(id, 'Consent', c.status, { consent_id: c.id, status: c.status, read: c.used, withdrawn_at: c.withdrawal?.at || '',
                                       summary: words(c.summary), notice_version: c.notice_version || '' });
        link(nodes.has(`t:${c.turn_id}`) ? `t:${c.turn_id}` : 'didi', 'NEEDED', id);
        const purpose = c.purpose || {};
        add(`p:${purpose.id}`, 'Purpose', words(purpose) || purpose.id, { purpose_id: purpose.id });
        link(id, 'FOR', `p:${purpose.id}`);
        for (const register of c.registers || []) {
            const name = register.en || words(register);
            add(`r:${name}`, 'Register', words(register), { name_en: name });
            link(id, c.used && !REFUSED.has(c.status) ? 'READ' : 'COVERS', `r:${name}`);
        }
    }
    return { nodes: [...nodes.values()], links };
}

/** The same graph as Cypher statements that recreate it in Neo4j. */
export function toCypher({ nodes, links }) {
    const value = v => (typeof v === 'number' || typeof v === 'boolean' ? String(v) : JSON.stringify(String(v ?? '')));
    const props = n => `{${[['key', n.id], ['label', n.label], ...Object.entries(n.props)]
        .filter(([, v]) => v !== undefined && v !== null && v !== '')
        .map(([k, v]) => `${k.replace(/\W/g, '_')}: ${value(v)}`).join(', ')}}`;
    const index = new Map(nodes.map((n, i) => [n.id, `n${i}`]));
    return [
        '// Didi ka Playground conversation graph. Paste into Neo4j Browser.',
        ...nodes.map(n => `CREATE (${index.get(n.id)}:${n.type} ${props(n)})`),
        ...links.map(l => `CREATE (${index.get(l.source.id ?? l.source)})-[:${l.rel}]->(${index.get(l.target.id ?? l.target)})`),
        ';',
    ].join('\n');
}

let d3Ready;
function loadD3() {
    d3Ready ||= window.d3 ? Promise.resolve(window.d3) : new Promise((resolve, reject) => {
        const script = document.createElement('script');
        script.src = 'https://cdnjs.cloudflare.com/ajax/libs/d3/7.9.0/d3.min.js';
        script.onload = () => resolve(window.d3);
        script.onerror = () => { d3Ready = null; reject(new Error('Could not load the graph library. Check the connection and try again.')); };
        document.head.append(script);
    });
    return d3Ready;
}

let dialog;
function makeDialog(h) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', 'Graph of this conversation');
    dialog = h('dialog', { class: 'graph-dialog', 'aria-labelledby': 'graph-title' },
        h('div', { class: 'row between' },
            h('h2', { id: 'graph-title' }, 'This conversation as a graph'),
            h('div', { class: 'row', style: 'gap:6px' },
                h('button', { class: 'btn small', type: 'button', id: 'graph-cypher' }, 'Copy as Cypher'),
                h('button', { class: 'btn small', type: 'button', onclick: () => dialog.close() }, 'Close'))),
        h('p', { class: 'muted small' }, 'Her questions run left to right. Below each: the permission it needed, what for, and the registers it covered. Click a node for details; drag, scroll or pinch to move around.'),
        h('div', { class: 'graph-legend', id: 'graph-legend' }),
        h('div', { class: 'graph-stage' }, h('div', { class: 'graph-canvas' }, svg), h('aside', { class: 'graph-detail', id: 'graph-detail', 'aria-live': 'polite' })),
        h('textarea', { class: 'graph-cypher', id: 'graph-cypher-text', readonly: true, rows: 6, hidden: true, 'aria-label': 'Cypher statements' }));
    document.body.append(dialog);
    return dialog;
}

/** Open the graph of a session. deps: { api, h, sessionId, language } */
export async function openChatGraph({ api, h, sessionId, language }) {
    const box = dialog || makeDialog(h);
    const detail = box.querySelector('#graph-detail');
    detail.replaceChildren(h('p', { class: 'muted small' }, 'Loading…'));
    if (!box.open) box.showModal();
    const lang = language === 'hi' ? 'hi' : 'en';
    let graph;
    try {
        const [session, consents, d3] = await Promise.all([api(`/v1/sessions/${sessionId}`), api(`/v1/sessions/${sessionId}/consents`), loadD3()]);
        graph = buildGraph(session, consents.consents || [], lang);
        draw(d3, h, box, graph);
    } catch (error) {
        detail.replaceChildren(h('p', { class: 'notice error', role: 'alert' }, error.message));
        return;
    }
    const text = box.querySelector('#graph-cypher-text');
    box.querySelector('#graph-cypher').onclick = async () => {
        text.value = toCypher(graph);
        try {
            await navigator.clipboard.writeText(text.value);
            text.hidden = true;
            box.querySelector('#graph-cypher').textContent = 'Copied';
            setTimeout(() => { box.querySelector('#graph-cypher').textContent = 'Copy as Cypher'; }, 1600);
        } catch {
            text.hidden = false;  // the browser refused the clipboard: show the text to copy by hand
            text.select();
        }
    };
}

function draw(d3, h, box, { nodes, links }) {
    const canvas = box.querySelector('.graph-canvas');
    const W = Math.max(320, canvas.clientWidth), H = Math.max(360, Math.min(620, Math.round(W * 0.62)));
    const svg = d3.select(box.querySelector('svg')).attr('viewBox', `0 0 ${W} ${H}`).attr('width', W).attr('height', H);
    svg.selectAll('*').remove();
    const detail = box.querySelector('#graph-detail');
    const legend = box.querySelector('#graph-legend');
    const symbol = t => d3.symbol({ circle: d3.symbolCircle, diamond: d3.symbolDiamond, triangle: d3.symbolTriangle, square: d3.symbolSquare }[TYPES[t].shape], TYPES[t].size)();
    const icon = t => `<svg viewBox="-12 -12 24 24" width="16" height="16" aria-hidden="true"><path d="${symbol(t)}" transform="scale(.7)" style="fill:${TYPES[t].fill ? `var(${TYPES[t].color})` : 'var(--surface)'};stroke:var(${TYPES[t].color});stroke-width:2.5"/></svg>`;
    legend.innerHTML = Object.keys(TYPES).filter(t => nodes.some(n => n.type === t))
        .map(t => `<span>${icon(t)}${t === 'SHG' ? 'SHG' : t.toLowerCase()} ${nodes.filter(n => n.type === t).length}</span>`).join('');

    const questions = nodes.filter(n => n.type === 'Question');
    if (!questions.length) {
        detail.replaceChildren(h('p', {}, 'No questions yet. Ask Didi something: each question, the permission it needed and the registers it covered will appear here.'));
    }
    // A timeline: questions left to right, what each needed below it; shared purposes and registers further down.
    const step = Math.max(110, (W - 160) / Math.max(1, questions.length));
    const order = new Map(questions.map((q, i) => [q.id, i]));
    const owner = new Map();  // consent -> the question it belongs to
    links.forEach(l => { if (l.rel === 'NEEDED') owner.set(l.target, l.source); });
    const columnOf = n => order.get(n.id) ?? order.get(owner.get(n.id));
    const rowY = { Didi: 0.18, SHG: 0.06, Question: 0.3, Consent: 0.52, Purpose: 0.72, Register: 0.88 };
    nodes.forEach(n => {
        const col = columnOf(n);
        n.x = col == null ? W / 2 : 140 + col * step;
        n.y = rowY[n.type] * H;
    });
    const didi = nodes.find(n => n.type === 'Didi');
    didi.fx = 60; didi.fy = H * 0.3;
    const sim = d3.forceSimulation(nodes)
        .force('link', d3.forceLink(links).id(n => n.id).distance(70).strength(0.25))
        .force('charge', d3.forceManyBody().strength(-220))
        .force('collide', d3.forceCollide(30))
        .force('x', d3.forceX(n => { const col = columnOf(n); return col == null ? W / 2 : 140 + col * step; }).strength(n => n.type === 'Question' ? 0.9 : 0.25))
        .force('y', d3.forceY(n => rowY[n.type] * H).strength(0.6))
        .stop();
    for (let i = 0; i < 300; i++) sim.tick();

    svg.append('defs').append('marker').attr('id', 'graph-arrow').attr('viewBox', '0 0 10 10').attr('refX', 9).attr('refY', 5)
        .attr('markerWidth', 6).attr('markerHeight', 6).attr('orient', 'auto')
        .append('path').attr('d', 'M0,0 L10,5 L0,10 z').style('fill', 'var(--muted)');
    const world = svg.append('g');
    const linkSel = world.append('g').selectAll('line').data(links).join('line').attr('class', l => `glink ${l.rel === 'NEXT' ? 'next' : ''}`)
        .attr('marker-end', 'url(#graph-arrow)');
    const relSel = world.append('g').selectAll('text').data(links).join('text').attr('class', 'grel').attr('text-anchor', 'middle').text(l => l.rel);
    const nodeSel = world.append('g').selectAll('g').data(nodes).join('g').attr('class', 'gnode').attr('tabindex', 0).attr('role', 'button')
        .attr('aria-label', n => `${n.type}: ${n.label}`)
        .on('click', (event, n) => { event.stopPropagation(); select(n); })
        .on('keydown', (event, n) => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); select(n); } });
    nodeSel.append('path').attr('d', n => symbol(n.type))
        .style('fill', n => TYPES[n.type].fill ? `var(${TYPES[n.type].color})` : 'var(--surface)')
        .style('stroke', n => n.type === 'Consent' && REFUSED.has(n.props.status) ? 'var(--deny)' : `var(${TYPES[n.type].color})`);
    nodeSel.append('text').attr('text-anchor', 'middle').attr('y', n => n.type === 'Didi' ? 26 : 22)
        .text(n => (n.label.length > 22 ? `${n.label.slice(0, 21)}…` : n.label));

    const radius = n => Math.sqrt(TYPES[n.type].size) / 1.6;
    function place() {
        linkSel.each(function (l) {
            const a = l.source, b = l.target, dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1;
            d3.select(this).attr('x1', a.x + dx / len * radius(a)).attr('y1', a.y + dy / len * radius(a))
                .attr('x2', b.x - dx / len * (radius(b) + 3)).attr('y2', b.y - dy / len * (radius(b) + 3));
        });
        relSel.attr('x', l => (l.source.x + l.target.x) / 2).attr('y', l => (l.source.y + l.target.y) / 2 - 3);
        nodeSel.attr('transform', n => `translate(${n.x},${n.y})`);
    }
    place();
    sim.on('tick', place);
    nodeSel.call(d3.drag()
        .on('start', (event, n) => { if (!event.active) sim.alphaTarget(0.2).restart(); n.fx = n.x; n.fy = n.y; })
        .on('drag', (event, n) => { n.fx = event.x; n.fy = event.y; })
        .on('end', (event, n) => { if (!event.active) sim.alphaTarget(0); if (n.type !== 'Didi') { n.fx = null; n.fy = null; } }));
    svg.call(d3.zoom().scaleExtent([0.4, 3]).on('zoom', event => world.attr('transform', event.transform)))
        .on('dblclick.zoom', null).on('click', () => select(null));

    function select(n) {
        const near = n ? new Set([n.id, ...links.filter(l => l.source.id === n.id || l.target.id === n.id).flatMap(l => [l.source.id, l.target.id])]) : null;
        nodeSel.classed('dim', m => near && !near.has(m.id)).classed('on', m => n && m.id === n.id);
        linkSel.classed('dim', l => n && l.source.id !== n.id && l.target.id !== n.id);
        relSel.classed('show', l => n && (l.source.id === n.id || l.target.id === n.id));
        if (!n) { summary(); return; }
        const rows = Object.entries(n.props).filter(([, v]) => v !== undefined && v !== null && v !== '');
        const out = links.filter(l => l.source.id === n.id).map(l => [l.rel, l.target]);
        const inn = links.filter(l => l.target.id === n.id).map(l => [`← ${l.rel}`, l.source]);
        detail.replaceChildren(
            h('p', { class: 'eyebrow' }, n.type),
            h('h3', { class: 'hi' }, n.label),
            ...rows.map(([k, v]) => h('p', { class: 'small' }, h('span', { class: 'muted mono' }, `${k} `), h('span', { class: 'hi' }, String(v)))),
            h('ul', { class: 'graph-links' }, ...[...out, ...inn].map(([rel, m]) =>
                h('li', {}, h('button', { class: 'linklike', type: 'button', onclick: () => select(m) }, h('span', { class: 'mono muted' }, `${rel} `), h('span', { class: 'hi' }, m.label))))));
    }
    function summary() {
        if (!questions.length) return;
        const count = t => nodes.filter(n => n.type === t).length;
        detail.replaceChildren(h('h3', {}, 'This conversation'),
            h('p', { class: 'small' }, `${count('Question')} questions, ${count('Consent')} permissions asked, ${count('Register')} registers involved.`),
            h('p', { class: 'muted small' }, 'Green squares are registers: a READ link means her permission was used to read it. A red diamond is a permission she refused or withdrew.'));
    }
    summary();
}
