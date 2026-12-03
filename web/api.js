// Shared helpers for every page: API calls (with access code and workspace), the top bar, small DOM helpers.

const KEYS = { code: 'playground.accessCode', workspace: 'playground.workspace', session: 'playground.session', admin: 'playground.admin' };

export const LANGUAGES = {
    hi: 'Hindi · हिंदी', bho: 'Bhojpuri', hne: 'Chhattisgarhi', mag: 'Magahi', mai: 'Maithili', raj: 'Rajasthani',
    mr: 'Marathi · मराठी', ta: 'Tamil · தமிழ்', te: 'Telugu · తెలుగు', bn: 'Bengali · বাংলা', or: 'Odia · ଓଡ଼ିଆ',
    gu: 'Gujarati · ગુજરાતી', kn: 'Kannada · ಕನ್ನಡ', ml: 'Malayalam · മലയാളം', pa: 'Punjabi · ਪੰਜਾਬੀ', en: 'English',
};

export const saved = {
    get(key) { try { return localStorage.getItem(KEYS[key]); } catch { return null; } },
    set(key, value) { try { value == null ? localStorage.removeItem(KEYS[key]) : localStorage.setItem(KEYS[key], value); } catch { /* storage blocked */ } },
};

let memoryWorkspace = null;
// Uncaught page errors go to the server, which forwards them to the error tracker when one is set up (local only).
const reportedErrors = new Set();
function reportError(kind, error, fallback) {
    const message = String(error?.message || fallback || error || 'Unknown error').slice(0, 2000);
    if (reportedErrors.has(message) || reportedErrors.size >= 10) return;
    reportedErrors.add(message);
    const headers = { 'Content-Type': 'application/json', 'X-Workspace': workspace() };
    if (accessCode) headers['X-Access-Code'] = accessCode;
    fetch('/v1/client-error', {
        method: 'POST', headers, keepalive: true,
        body: JSON.stringify({ kind, message, stack: String(error?.stack || '').slice(0, 8000), page: location.pathname }),
    }).catch(() => {});
}
if (typeof window !== 'undefined') {
    window.addEventListener('error', (event) => reportError('error', event.error, event.message));
    window.addEventListener('unhandledrejection', (event) => reportError('unhandledrejection', event.reason));
}

export function workspace() {
    let id = saved.get('workspace') || memoryWorkspace;
    if (!id) {
        id = (crypto.randomUUID?.() || `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`).replace(/[^A-Za-z0-9-]/g, '');
        saved.set('workspace', id);
        memoryWorkspace = id;
    }
    return id;
}

export class ApiError extends Error {
    constructor(message, code, status) { super(message); this.code = code; this.status = status; }
}

let accessCode = saved.get('code') || '';

/** Headers for calls that do not go through api(): the Bhashini routes and the event stream. */
export function authHeaders() {
    return accessCode ? { 'X-Access-Code': accessCode } : {};
}

/** Ask for the access code (after a 401 outside api()). */
export function requestAccessCode() {
    return askAccessCode(accessCode ? 'That code did not work. Try again.' : '');
}

export async function api(path, { method = 'GET', body, form } = {}, retried = false) {
    const headers = { 'X-Workspace': workspace() };
    if (accessCode) headers['X-Access-Code'] = accessCode;
    if (path.startsWith('/v1/admin/') && saved.get('admin')) headers['X-Admin-Token'] = saved.get('admin');
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    let response;
    try {
        response = await fetch(path, { method, headers, body: form || (body !== undefined ? JSON.stringify(body) : undefined) });
    } catch {
        throw new ApiError('Could not reach the playground server. Check your connection and try again.', 'offline', 0);
    }
    const data = await response.json().catch(() => null);
    if (response.status === 401 && data?.error?.code === 'access_denied' && !retried) {
        await askAccessCode(accessCode ? 'That code did not work. Try again.' : '');
        return api(path, { method, body, form }, true);
    }
    if (response.status === 413 && !data) throw new ApiError('That file is too large to upload.', 'too_large', 413);
    if (!response.ok) throw new ApiError(data?.error?.message || `Request failed (${response.status}).`, data?.error?.code, response.status);
    return data;
}

function askAccessCode(message) {
    return new Promise(resolve => {
        const dialog = h('dialog', {},
            h('form', { method: 'dialog', class: 'stack' },
                h('h2', {}, 'Enter the access code'),
                h('p', { class: 'muted small' }, 'This playground is shared with the field team. Ask whoever sent you the link for the code.'),
                message ? h('p', { class: 'notice error' }, message) : null,
                h('label', { class: 'field' }, 'Access code', h('input', { type: 'password', id: 'access-code', autocomplete: 'off', required: true })),
                h('div', { class: 'row', style: 'justify-content:flex-end' }, h('button', { class: 'btn primary', type: 'submit' }, 'Continue'))));
        dialog.addEventListener('cancel', event => event.preventDefault());
        dialog.querySelector('form').addEventListener('submit', () => {
            accessCode = dialog.querySelector('input').value.trim();
            saved.set('code', accessCode);
            dialog.remove();
            resolve();
        });
        document.body.append(dialog);
        dialog.showModal();
    });
}

// --- top bar -------------------------------------------------------------------------------

const LOGO = '<svg width="40" height="40" viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" rx="11" fill="#1B2559"/><circle cx="20" cy="12.5" r="4.5" fill="#E8A317"/><rect x="9" y="20" width="22" height="4.5" rx="2.25" fill="#fff"/><rect x="13" y="28" width="14" height="4.5" rx="2.25" fill="#fff" fill-opacity=".7"/></svg>';
// Fixed order on every screen (brand kit): funder, grant recipient, anchor, technology, pilot partner.
const PARTNERS = [['Funder', 'Gates Foundation'], ['Grant recipient & programme manager', 'Nexora Foundation'], ['Anchor partner', 'PCI Advisory'],
    ['Technology partner', 'APLYD / Athena Infonomics'], ['Pilot partner', 'JEEViKA (BRLPS), Bihar']];

export async function topBar(active) {
    const here = active || location.pathname.replace(/\.html$/, '');
    const about = () => import('/about.js').then(m => m.openAbout());
    const link = (href, label, attrs = {}) => h('a', { href, class: here === href.split(/[.#]/)[0] ? 'on' : null, 'aria-current': here === href.split(/[.#]/)[0] ? 'page' : null, ...attrs }, label);
    const adminLabel = saved.get('admin') ? 'Admin' : 'Admin login';
    const logo = h('span', { class: 'logo' });
    logo.innerHTML = LOGO;
    // On a phone the nav folds into a menu: her pages first, then the staff pages.
    const menu = h('div', { class: 'menu', id: 'menu', hidden: true },
        h('div', { class: 'menu-didi' }, link('/chat', h('span', { class: 'hi' }, 'सवाल पूछें')), link('/connect#login-step', h('span', { class: 'hi' }, 'दीदी चुनें · लॉगिन'))),
        h('div', { class: 'menu-sec' }, h('span', { class: 'hi' }, 'अधिकारियों और टीम के लिए'), ' · FOR STAFF'),
        h('div', { class: 'menu-staff' },
            link('/department', 'Department view'), link('/decisions', 'Decision tables'), link('/connect', 'Set up · Operator'),
            link('/login.html#admin', adminLabel),
            h('button', { type: 'button', onclick: () => { menu.hidden = true; toggle.setAttribute('aria-expanded', 'false'); about(); } }, 'About · partners')));
    const toggle = h('button', { class: 'menu-toggle', type: 'button', 'aria-controls': 'menu', 'aria-expanded': 'false', 'aria-label': 'मेनू · Menu',
        onclick: () => { menu.hidden = !menu.hidden; toggle.setAttribute('aria-expanded', String(!menu.hidden)); } });
    toggle.innerHTML = '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16"/></svg>';
    const bar = h('header', { class: 'top' },
        h('div', { class: 'strip' }, h('span', {}, 'A GramStack prototype · Bihar pilot with JEEViKA · Mock data only'), h('span', { class: 'status', id: 'status' })),
        h('div', { class: 'nav' },
            h('a', { class: 'brand', href: '/' }, logo,
                h('span', {}, h('b', {}, h('span', { class: 'brand-en' }, 'Didi ka Playground'), h('span', { class: 'brand-hi hi' }, 'दीदी का प्लेग्राउंड')),
                    h('small', {}, 'GramStack shared-layer simulation'))),
            h('nav', { 'aria-label': 'Pages' },
                link('/connect', 'Set up & log in'), link('/chat', 'Ask'), link('/department', 'Department view'), link('/decisions', 'Decision tables'),
                link('/login.html#admin', adminLabel), h('button', { type: 'button', onclick: about }, 'About & brand')),
            toggle),
        menu);
    if (!document.body.classList.contains('chat-page')) document.body.append(footer());
    document.body.prepend(bar);
    try {
        const s = await api('/v1/status');
        const chips = [
            ['Bhashini', s.bhashini_key ? 'ok' : 'bad', s.bhashini_key ? 'Bhashini key set' : 'Bhashini key missing'],
            ['Database', s.database === 'postgres' ? 'ok' : s.database === 'missing' ? 'bad' : 'warn',
                s.database === 'postgres' ? 'Core store: Postgres' : s.database === 'missing' ? 'DATABASE_URL missing' : 'Core store: local SQLite'],
            ['Files', s.files === 'blob' ? 'ok' : s.files === 'missing' ? 'bad' : 'warn',
                s.files === 'blob' ? 'Files: Vercel Blob' : s.files === 'missing' ? 'Blob token missing' : 'Files: local disk'],
        ];
        bar.querySelector('#status').append(...chips.map(([, kind, text]) => h('span', { class: `chip ${kind}`, title: text }, h('span', { class: 'dot' }), text)));
        return s;
    } catch { return null; }
}

function footer() {
    return h('footer', { class: 'site-foot' }, h('div', { class: 'foot-in' },
        h('div', { class: 'fh' },
            h('div', {}, h('span', { class: 'eyebrow' }, 'Built together'), h('div', { class: 'ft' }, 'One stack, five partners, one pilot in Bihar')),
            h('span', { class: 'fn' }, 'Logo boxes are placeholders. Each partner supplies its own approved logo file; do not redraw or recolour them.')),
        h('div', { class: 'partners' }, ...PARTNERS.map(([role, name]) =>
            h('div', { class: 'pc' }, h('span', { class: 'pr' }, role), h('div', { class: 'lb', 'aria-hidden': 'true' }, 'Logo · 240 × 56'), h('b', {}, name)))),
        h('div', { class: 'fb' }, h('span', {}, 'Didi ka Playground is a prototype with mock registers. It is not an official government service.'),
            h('span', {}, 'Consent first · Her language · Nothing kept'))));
}

// --- DOM helpers ---------------------------------------------------------------------------

export function h(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
        if (value == null || value === false) continue;
        if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
        else if (key === 'text') node.textContent = value;
        else node.setAttribute(key, value === true ? '' : value);
    }
    for (const child of children.flat()) if (child != null && child !== false) node.append(child);
    return node;
}

export function toast(message, ms = 3200) {
    const node = h('div', { class: 'toast', role: 'status' }, message);
    document.body.append(node);
    setTimeout(() => node.remove(), ms);
}

export async function busy(button, label, work) {
    const original = [...button.childNodes];
    button.disabled = true;
    button.replaceChildren(h('span', { class: 'spinner', 'aria-hidden': 'true' }), label);
    try { return await work(); } finally { button.disabled = false; button.replaceChildren(...original); }
}

export function errorNotice(error) {
    return h('p', { class: 'notice error', role: 'alert' }, h('b', {}, 'Could not do that. '), error.message);
}

export const session = {
    get: () => saved.get('session'),
    set: id => saved.set('session', id),
};

/** The admin's sign-in token, and the reason she gave for opening a didi's view (kept for this tab only). */
export const adminAuth = {
    get: () => saved.get('admin'),
    set: token => saved.set('admin', token),
    reason(didiId, value) {
        const key = `playground.adminReason.${didiId}`;
        try {
            if (value === undefined) return sessionStorage.getItem(key) || '';
            sessionStorage.setItem(key, value);
        } catch { /* storage blocked */ }
        return value || '';
    },
};

// --- conversation history ------------------------------------------------------------------

/** Her past questions and answers, newest first: {backend, turns: [{turn_id, session_id, question, answer, agent, at}]}. */
export function getHistory(sessionId, { limit = 50 } = {}) {
    return api(`/v1/sessions/${encodeURIComponent(sessionId)}/history?limit=${encodeURIComponent(limit)}`);
}

/** Delete her remembered conversation: {cleared: n}. */
export function clearHistory(sessionId) {
    return api(`/v1/sessions/${encodeURIComponent(sessionId)}/history`, { method: 'DELETE' });
}
