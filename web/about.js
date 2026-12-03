// The "About" window: how the chatbot works, end to end. Opened from the top bar on every page.
import { h } from '/api.js';

const FLOW = [
    ['Hears her', 'Bhashini speech-to-text turns her voice into text in her own language (ASR language from her login). She can also type.'],
    ['Plans', 'A planner decides whether the question needs her records, and exactly which fields. It is the chat model, or Laya on this computer when chosen in the operator panel.'],
    ['Asks consent', 'She is asked once, aloud and in her language, for just those fields and why. A yes or no is understood from her words (custom words first, then the model), read back, and anything unclear counts as no.'],
    ['Reads through the gateway', 'Every read goes through one gateway: consent for this question, the owner department\'s policy, her rows only (the filter comes from her login), group data for office bearers only. Each read is logged for the department.'],
    ['Works it out', 'Code adds up the figures. Lakhpati status and bank-loan readiness come from official decision tables (DMN), not from the model. Business plans are Excel files with live formulas and mock JEEViKA unit costs.'],
    ['Answers and forgets', 'The chat model writes a short spoken answer; a self-check withholds any figure that does not come from her records or the scheme notes. Bhashini speaks it. The fetched records are deleted when the answer is done; only the question and answer text are kept as conversation history.'],
];

const PARTS = [
    ['Chat model', 'NVIDIA API (build.nvidia.com), Nemotron by default. Chosen in the operator panel; reasoning is switched off for speed.'],
    ['Planning model', 'Optional: Laya (convaiinnovations/laya), a 322M-parameter multilingual classifier that runs locally. It answers typed questions about her message (what she wants, which register) instead of writing a plan, so it is fast and cheap, but its zero-shot labels can be wrong; unsure decisions fall back to the register. Not available on Vercel.'],
    ['Agents', 'Plan-and-Execute (default: one consent card per question), native tool calling, ReAct, ReWOO and Direct. Compare runs two side by side on the same consent.'],
    ['Voice', 'Bhashini ASR, TTS and translation (bhashini_kit). Pivot mode translates to English for the model and back, protecting names and amounts.'],
    ['Data', 'Excel uploads, Google Sheet links and SQL databases, read-only. Sample LokOS, VB–G RAM G and AgriStack registers with eight invented didis.'],
    ['Runs', 'Each run records its steps so it can pause for her consent (or Vercel\'s 60-second limit) and resume by replaying them. The record is purged at the end.'],
];

const COLOURS = [
    ['Indigo 900', '#1B2559', 'Brand, primary buttons, headings. White text 14:1.'],
    ['Marigold', '#E8A317', 'Accent and consent. Use ink text on it, never white.'],
    ['Amber text', '#8A5A00', 'Eyebrows and Hindi accents on paper. 5.4:1.'],
    ['Teal 600', '#0E7A6B', 'Confirmed and safe. White text 5.3:1.'],
    ['Paper', '#FBF6EC', 'Page ground.'],
    ['Consent tint', '#FFF1D6', 'Consent cards and active nav.'],
    ['Ink', '#1B1F2A', 'Body text on paper and white.'],
    ['Muted', '#55596A', 'Secondary text. 6.4:1 on paper.'],
];

const LOCKUP = [
    ['1 · Fixed order', 'Funder, grant recipient, anchor, technology, pilot partner. Same order on every screen and document.'],
    ['2 · Equal size', 'Each logo sits in a 240 × 56 box on white, with the same clear space. No partner is larger or sits on a coloured ground.'],
    ['3 · Supplied files only', 'Use each partner\'s approved logo. Never redraw, recolour or crop. Get brand-use approval before publishing.'],
    ['4 · Prototype notice', 'Always show that this is a prototype with mock data, not an official government service.'],
];

let dialog;

export function openAbout() {
    if (!dialog) {
        dialog = h('dialog', { class: 'about-dialog', 'aria-labelledby': 'about-title' },
            h('span', { class: 'eyebrow' }, 'How the chatbot works'),
            h('div', { class: 'row between' },
                h('h2', { id: 'about-title' }, 'About & brand'),
                h('button', { class: 'btn small', type: 'button', onclick: () => dialog.close() }, 'Close')),
            h('p', { class: 'muted' }, 'A simulation of the GramStack shared layer: a didi asks in her own language, the assistant asks her permission before reading her records, reads only what the answer needs, answers, and forgets the data.'),
            h('p', { class: 'hi muted' }, 'दीदी अपनी भाषा में पूछती हैं; रिकॉर्ड देखने से पहले उनकी अनुमति ली जाती है, सिर्फ़ ज़रूरी जानकारी पढ़ी जाती है, और जवाब के बाद वह मिटा दी जाती है।'),
            h('ol', { class: 'about-flow' }, ...FLOW.map(([title, text]) => h('li', {}, h('b', {}, title), h('span', {}, text)))),
            h('h3', {}, 'What it is made of'),
            h('dl', { class: 'about-parts' }, ...PARTS.flatMap(([term, text]) => [h('dt', {}, term), h('dd', {}, text)])),
            h('p', { class: 'muted small' }, 'Everything here is mock data. The operator panel on the chat page shows each step, each model call with its request and response, and the consent ledger. The department view shows the access log.'),
            h('span', { class: 'eyebrow' }, 'Brand kit'),
            h('h3', {}, 'A shared look for a shared stack'),
            h('p', { class: 'muted' }, 'The theme is neutral on purpose. It does not copy any partner\'s colours or marks. Partners appear through a fixed logo lockup, so no single organisation\'s identity takes over the tool. Warm paper and deep indigo carry trust; marigold marks consent; teal marks safe and confirmed.'),
            h('div', { class: 'swatches' }, ...COLOURS.map(([name, hex, use]) => h('div', { class: 'swatch' },
                h('div', { class: 'sw', style: `background:${hex}` }), h('div', {}, h('b', {}, name), h('code', { class: 'muted' }, hex), h('small', {}, use))))),
            h('h3', {}, 'Partner lockup rules'),
            h('div', { class: 'tiles' }, ...LOCKUP.map(([title, text]) => h('div', { class: 'tile' }, h('b', {}, title), h('p', {}, text)))));
        document.body.append(dialog);
    }
    dialog.showModal();
}
