import { test } from 'node:test';
import assert from 'node:assert/strict';
const { createVoiceActivityDetector } = await import('../web/bhashini.js');

// 1 s of room noise, 1.5 s of "speech" (a 200 Hz tone), then room noise; returns when speech and its end were detected.
function run(noise, speechLevel = 0.15, rate = 16000) {
    const vad = createVoiceActivityDetector(rate);
    let seed = 1;
    const rand = () => (seed = (seed * 16807) % 2147483647) / 2147483647 * 2 - 1;
    let spoke = null;
    for (let i = 0; i < rate * 8; i += 128) {
        const frame = new Float32Array(128).map((_, j) => {
            const t = (i + j) / rate;
            return rand() * noise * Math.sqrt(3) + (t >= 1 && t < 2.5 ? speechLevel * Math.SQRT2 * Math.sin(2 * Math.PI * 200 * t) : 0);
        });
        const s = vad.push(frame), t = (i + 128) / rate;
        if (s.speech && spoke === null) spoke = t;
        if (s.finished) return { spoke, ended: t };
    }
    return { spoke, ended: null };
}

test('speech in a quiet room is detected and its end found', () => {
    const { spoke, ended } = run(0.002);
    assert.ok(spoke > 1 && spoke < 1.5);
    assert.ok(ended > 3.6 && ended < 4.2);
});

test('steady background noise above the old fixed threshold is not endless speech', () => {
    for (const noise of [0.02, 0.04]) {
        const { spoke, ended } = run(noise);
        assert.ok(spoke > 1, `noise ${noise} read as speech at ${spoke}s`);
        assert.ok(ended > 3.6 && ended < 4.2, `noise ${noise}: end at ${ended}`);
    }
});
