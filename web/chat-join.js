// A new member joins in the chat: Didi asks for her member number, she signs in to GRAMStack with the one-time code,
// Didi reads GRAMStack's exact notice aloud and takes her yes or no in the chat (twice for a yes), then shows her
// membership status. Consent goes to GRAMStack as a structured decision bound to that notice (its planned VOICE
// channel, implemented only by the local mock: scripts/gramstack_mock.py). Nothing here is saved or reaches Didi's answers.

const WORDS = {
    hi: {
        title: 'GRAMStack अनुमति', listen: '▶ सुनें', yes: 'हाँ', no: 'नहीं', again: 'फिर से शुरू करें', newMember: 'नई सदस्य',
        hello: 'नमस्ते! मैं दीदी हूँ। बात शुरू करने से पहले GRAMStack से आपकी SHG सदस्यता देखनी होगी। अपना मेंबर नंबर बोलिए या लिखिए।',
        helloNote: 'माइक दबाकर बोलिए या नीचे लिखिए। टेस्ट मेंबर: 12345 (सक्रिय), 67890 (सक्रिय नहीं)।',
        memberAgain: 'मेंबर नंबर समझ नहीं आया। अंक एक-एक करके बोलिए, जैसे एक दो तीन चार पाँच।',
        otp: ref => `धन्यवाद। ${ref} के लिए GRAMStack ने आपके फ़ोन पर छह अंकों का कोड भेजा है। वह कोड बोलिए।`,
        otpNote: 'मॉक GRAMStack: कोड 111111 है।',
        otpAgain: 'कोड छह अंकों का होना चाहिए। फिर से बोलिए।',
        otpWrong: left => `यह कोड सही नहीं है। फिर से बोलिए। ${left} बार और कोशिश कर सकती हैं।`,
        locked: 'कई बार गलत कोड आया, इसलिए GRAMStack ने यह अनुरोध बंद कर दिया। फिर से शुरू कीजिए।',
        unknown: 'यह मेंबर नंबर GRAMStack में नहीं मिला। अपना मेंबर नंबर फिर से बोलिए।',
        noticeNote: 'ये शब्द GRAMStack के हैं, दीदी के नहीं।',
        unclear: 'माफ़ कीजिए, समझ नहीं आया। हाँ या नहीं बोलिए।',
        confirm: 'पक्का करने के लिए: आप अपनी SHG सदस्यता की स्थिति एक बार दीदी का प्लेग्राउंड को देने की अनुमति दे रही हैं। सही है तो फिर से हाँ बोलिए।',
        refused: 'ठीक है। आपकी कोई जानकारी नहीं ली गई।',
        active: 'धन्यवाद! GRAMStack के अनुसार आप SHG की सक्रिय सदस्य हैं।',
        inactive: 'GRAMStack के अनुसार आपकी SHG सदस्यता अभी सक्रिय नहीं है।',
        shownOnly: 'यह जानकारी सिर्फ़ यहाँ दिखाई गई है, कहीं सहेजी नहीं गई।',
        over: 'यह बातचीत पूरी हो गई। फिर से शुरू करने के लिए नीचे का बटन दबाइए।',
        trouble: 'माफ़ कीजिए, GRAMStack से बात नहीं हो पाई।',
        status: 'सदस्यता', receipt: 'रसीद',
    },
    en: {
        title: 'GRAMStack permission', listen: '▶ Listen', yes: 'Yes', no: 'No', again: 'Start again', newMember: 'New member',
        hello: "Hello! I'm Didi. Before we start, I need to check your SHG membership through GRAMStack. Say or type your member number.",
        helloNote: 'Press the mic and speak, or type below. Test members: 12345 (active), 67890 (inactive).',
        memberAgain: 'I did not catch the member number. Say the digits one by one, like one two three four five.',
        otp: ref => `Thank you. GRAMStack has sent a six digit code to your phone for ${ref}. Please say the code.`,
        otpNote: 'Mock GRAMStack: the code is 111111.',
        otpAgain: 'The code has six digits. Please say it again.',
        otpWrong: left => `That code is not right. Please say it again. ${left} more tries.`,
        locked: 'Too many wrong codes, so GRAMStack closed this request. Please start again.',
        unknown: 'GRAMStack has no member with this number. Please say your member number again.',
        noticeNote: "These are GRAMStack's words, not Didi's.",
        unclear: 'Sorry, I did not understand. Please say yes or no.',
        confirm: 'To be sure: you allow Didi ka Playground to read your SHG membership status once. If that is right, say yes again.',
        refused: 'All right. None of your information was taken.',
        active: 'Thank you! GRAMStack says you are an active SHG member.',
        inactive: 'GRAMStack says your SHG membership is not active right now.',
        shownOnly: 'This is shown here only and not saved anywhere.',
        over: 'This conversation is finished. Press the button below to start again.',
        trouble: 'Sorry, I could not reach GRAMStack.',
        status: 'Membership', receipt: 'Receipt',
    },
};

const DIGIT_WORDS = {
    zero: 0, oh: 0, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9,
    'शून्य': 0, 'ज़ीरो': 0, 'जीरो': 0, 'एक': 1, 'दो': 2, 'तीन': 3, 'चार': 4, 'पाँच': 5, 'पांच': 5,
    'छह': 6, 'छः': 6, 'छे': 6, 'छै': 6, 'सात': 7, 'आठ': 8, 'नौ': 9,
};
const WORD = /[^\p{L}\p{M}\p{N}]+/u;  // Devanagari vowel signs are marks (\p{M}), not letters

/** The digits she said or typed: "१२३", "1 2 3", "एक दो तीन" and "one two three" all give "123". */
export function spokenDigits(text) {
    const plain = String(text).toLowerCase().replace(/[०-९]/g, d => String('०१२३४५६७८९'.indexOf(d)));
    return plain.split(WORD).map(token => (/^\d+$/.test(token) ? token : token in DIGIT_WORDS ? String(DIGIT_WORDS[token]) : '')).join('');
}

export function memberReference(text) {
    const typed = String(text).trim().match(/^member-[A-Za-z0-9._-]{1,57}$/i);
    if (typed) return typed[0].toLowerCase();
    const digits = spokenDigits(text);
    return digits.length >= 4 && digits.length <= 10 ? `member-${digits}` : null;
}

const B = '(?:^|[^\\p{L}\\p{M}])', E = '(?=$|[^\\p{L}\\p{M}])';
const NO = new RegExp(`${B}(no|nope|not|don't|dont|nahi|nahin|nai|mat|नहीं|नही|ना|मत|मना)${E}`, 'iu');
const YES = new RegExp(`${B}(yes|yeah|yep|ok|okay|sure|allow|haan|han|haa|ha|ji|hanji|theek|thik|हाँ|हां|हा|हाँजी|हांजी|जी|ठीक|ज़रूर|जरूर|मंज़ूर|मंजूर|पक्का|बिल्कुल)${E}`, 'iu');

/** 'yes', 'no', or null when unclear. A refusal word anywhere wins over nothing, but both together are unclear. */
const UNSURE = /पता नहीं|पता नही|pata nahi|don'?t know|not sure|maybe|शायद/iu;

export function yesOrNo(text) {
    if (UNSURE.test(text)) return null;
    const no = NO.test(text), yes = YES.test(text);
    if (no && yes) return null;
    return no ? 'no' : yes ? 'yes' : null;
}

/**
 * deps: { api, h, language: 'hi'|'en', say(text, {note}), me(text, mode), show(node), restart() }
 * Returns { answer(text, mode), begin(), words }.
 */
export function createJoin({ api, h, language, say, me, show, restart }) {
    const w = WORDS[language] || WORDS.en;
    const base = '/v1/gramstack/trial';
    let step = 'member', rid = null, notice = null, heard = [], modes = [], busy = false, noticeCard = null;

    const post = (path, body) => api(`${base}${path}`, { method: 'POST', body });

    function begin() {
        step = 'member';
        say(w.hello, { note: w.helloNote });
    }

    async function answer(text, mode) {
        if (busy) return;
        me(text, mode);
        busy = true;
        try {
            await handle(text, mode);
        } catch (error) {
            failed(error);
        } finally {
            busy = false;
        }
    }

    function failed(error) {
        say(w.trouble, { note: error.message });
        finish();
    }

    async function handle(text, mode) {
        if (step === 'member') {
            const ref = memberReference(text);
            if (!ref) return say(w.memberAgain);
            const started = await post('/start', { member_reference: ref });
            rid = started.request_id;
            step = 'otp';
            return say(w.otp(ref.replace('member-', '')), { note: w.otpNote });
        }
        if (step === 'otp') {
            const code = spokenDigits(text);
            if (code.length !== 6) return say(w.otpAgain);
            try {
                await post(`/${rid}/voice/authenticate`, { otp: code });
            } catch (error) {
                if (error.code === 'otp_wrong') return say(w.otpWrong(Number((error.message.match(/(\d+)\.$/) || [])[1] || 1)));
                if (error.code === 'otp_locked') { say(w.locked); return finish(); }
                if (error.code === 'unknown_member') { step = 'member'; rid = null; return say(w.unknown); }
                throw error;
            }
            notice = await post(`/${rid}/voice/notice`, { language: w === WORDS.hi ? 'hi' : 'en' });
            heard = []; modes = [];
            step = 'consent';
            showNotice();
            return say(notice.text, { bubble: false });
        }
        if (step === 'consent' || step === 'confirm') {
            const said = yesOrNo(text);
            if (!said) return say(w.unclear);
            heard.push(text); modes.push(mode);
            if (said === 'no') return decide('reject');
            if (step === 'consent') { step = 'confirm'; return say(w.confirm); }
            return decide('approve');
        }
        say(w.over);
    }

    async function decide(decision) {
        const channel = modes.includes('voice') ? 'VOICE' : 'TEXT';
        await post(`/${rid}/voice/decision`, {
            decision, confirmation: decision === 'approve' ? 'yes' : '', channel, heard: heard.slice(-4),
            presentation_id: notice.presentation_id, notice_digest: notice.notice_digest,
        });
        noticeCard?.querySelector('.btns')?.replaceChildren();
        if (decision === 'reject') { say(w.refused); return finish(); }
        const got = await post(`/${rid}/fetch`);
        const value = got.rows?.[0]?.membership_status;
        say(value === 'active' ? w.active : w.inactive, { note: w.shownOnly });
        show(h('section', { class: 'consent', 'aria-label': w.status },
            h('div', { class: 'consent-h' }, h('span', { class: 'hi' }, w.status)),
            h('p', { class: 'hi' }, h('b', {}, value || '—')),
            h('p', { class: 'small muted' }, `${w.receipt}: `, h('span', { class: 'mono' }, got.receipt_id || '—'),
                ` · GRAMStack ${rid}`)));
        finish();
    }

    function showNotice() {
        const tap = word => answer(word, 'text');
        noticeCard = h('section', { class: 'consent', 'aria-label': w.title },
            h('div', { class: 'consent-h' }, h('span', { class: 'hi' }, w.title),
                h('button', { class: 'linklike', type: 'button', onclick: () => say(notice.text, { bubble: false }) }, w.listen)),
            h('p', { class: 'hi' }, notice.text),
            h('p', { class: 'small muted' }, w.noticeNote, ' ', h('span', { class: 'mono' }, notice.notice_digest.slice(0, 19) + '…')),
            h('div', { class: 'btns hi' },
                h('button', { class: 'btn primary', type: 'button', onclick: () => tap(w.yes) }, w.yes),
                h('button', { class: 'btn', type: 'button', onclick: () => tap(w.no) }, w.no)));
        show(noticeCard);
    }

    function finish() {
        step = 'done';
        show(h('div', { class: 'row' }, h('button', { class: 'btn', type: 'button', onclick: restart }, w.again)));
    }

    return { begin, answer, words: w };
}
