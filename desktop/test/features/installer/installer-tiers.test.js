const test = require('node:test');
const assert = require('node:assert/strict');
const { verdict, suggestions, notes, speechModel, MODEL_BY_LEVEL, LIMITS } = require('../../../src/features/installer/tiers');

const pc = (over = {}) => ({ platform: 'darwin', arch: 'arm64', osRelease: '25.0', ramGb: 15.6, freeDiskGb: 50, cores: 8, ...over });

test('the model ladder is the measured one', () => {
  assert.deepEqual(MODEL_BY_LEVEL, { light: 'qwen3.5:0.8b', compact: 'granite4:3b', standard: 'qwen3.5:4b', full: 'qwen3.5:latest' });
});

test('RAM as the system reports it picks the level (a "4 GB" PC reports about 3.7)', () => {
  assert.equal(verdict(pc({ ramGb: 3.7 })).level, 'light');
  assert.equal(verdict(pc({ ramGb: 3.7 })).model, 'qwen3.5:0.8b');
  assert.equal(verdict(pc({ ramGb: 5.7 })).level, 'compact');
  assert.equal(verdict(pc({ ramGb: 5.7 })).model, 'granite4:3b');
  assert.equal(verdict(pc({ ramGb: 5.4 })).level, 'light');
  assert.equal(verdict(pc({ ramGb: 7.7 })).level, 'standard');
  assert.equal(verdict(pc({ ramGb: 7.7 })).model, 'qwen3.5:4b');
  assert.equal(verdict(pc({ ramGb: 15.6 })).level, 'full');
  assert.equal(verdict(pc({ ramGb: 64 })).model, 'qwen3.5:latest');
});

test('the light level warns that computer commands are weak', () => {
  const v = verdict(pc({ ramGb: 3.7 }));
  assert.ok(v.notes.some((n) => /pedidos no computador/.test(n)));
  assert.deepEqual(verdict(pc({ ramGb: 15.6 })).notes, []);
});

test('below the minimum it says what is missing and picks no model', () => {
  const v = verdict(pc({ ramGb: 2 }));
  assert.equal(v.level, 'unsupported');
  assert.equal(v.model, null);
  assert.ok(v.reasons.some((r) => /RAM/.test(r)));
  assert.ok(verdict(pc({ freeDiskGb: 5 })).reasons.some((r) => /espaço/i.test(r)));
  assert.ok(verdict(pc({ arch: 'ia32' })).reasons.some((r) => /32 bits/.test(r)));
  assert.ok(verdict(pc({ platform: 'freebsd' })).reasons.some((r) => /Sistema operacional/.test(r)));
});

test('little free disk steps the model down; it never picks one that does not fit', () => {
  assert.equal(verdict(pc({ ramGb: 15.6, freeDiskGb: 12 })).level, 'standard');
  assert.equal(verdict(pc({ ramGb: 15.6, freeDiskGb: 8 })).level, 'compact');
  assert.equal(verdict(pc({ ramGb: 15.6, freeDiskGb: 7 })).level, 'light');
  assert.ok(verdict(pc({ ramGb: 15.6, freeDiskGb: 12 })).notes.some((n) => /espaço/i.test(n)));
});

test('an unmeasurable disk does not block, but says so', () => {
  const v = verdict(pc({ freeDiskGb: null }));
  assert.equal(v.level, 'full');
  assert.ok(v.notes.some((n) => /não consegui medir/i.test(n)));
});

test('suggestions follow RAM, cores and free disk; nothing is suggested when unsupported', () => {
  const big = suggestions(pc({ cores: 8 }), 'full');
  assert.deepEqual(big, { files: true, reasoning: true, voice: true, talk: true, browser: true, whatsapp: true, animations: true, glass: true, hideShare: true });
  const mid = suggestions(pc({ ramGb: 7.7, cores: 4, freeDiskGb: 30 }), 'standard');
  assert.deepEqual(mid, { files: true, reasoning: false, voice: true, talk: true, browser: true, whatsapp: false, animations: true, glass: true, hideShare: true });
  const small = suggestions(pc({ ramGb: 3.7 }), 'light');
  assert.deepEqual(small, { files: false, reasoning: false, voice: false, talk: false, browser: false, whatsapp: false, animations: false, glass: false, hideShare: true });
  assert.deepEqual(suggestions(pc({ ramGb: 2 }), 'unsupported'), { files: false, reasoning: false, voice: false, talk: false, browser: false, whatsapp: false, animations: false, glass: false, hideShare: false });
  assert.equal(suggestions(pc({ freeDiskGb: 15 }), 'full').whatsapp, false);
  assert.equal(suggestions(pc({ freeDiskGb: null }), 'full').whatsapp, false);
});

test('limits are frozen', () => {
  assert.throws(() => { 'use strict'; LIMITS.minRamGb = 1; });
});

test('the files option says in a sentence whether it is recommended on this computer, and why', () => {
  const { notes } = require('../../../src/features/installer/tiers');
  assert.match(notes(pc(), 'full').files, /^Recomendado/);
  assert.match(notes(pc({ ramGb: 3.7 }), 'light').files, /^Neste computador é opcional/);
  assert.deepEqual(notes(pc({ ramGb: 2 }), 'unsupported'), {});
});

test('the speech model follows the computer: small where there is plenty, base on a standard one, none on a weak one', () => {
  assert.equal(speechModel(pc({ ramGb: 24, cores: 14 })), 'small');
  assert.equal(speechModel(pc({ ramGb: 15.6, cores: 8 })), 'small');
  assert.equal(speechModel(pc({ ramGb: 15.6, cores: 4 })), 'base');     // plenty of memory but few cores: the better model would be slow
  assert.equal(speechModel(pc({ ramGb: 7.7, cores: 8 })), 'base');
  assert.equal(speechModel(pc({ ramGb: 5.7, cores: 8 })), null);        // the microphone is not suggested here
  assert.equal(speechModel(pc({ ramGb: 3.7 })), null);
});

test('the microphone is suggested exactly where a speech model is, and says which one', () => {
  assert.equal(suggestions(pc({ ramGb: 5.7 }), 'compact').talk, false);
  assert.equal(suggestions(pc({ ramGb: 7.7 }), 'standard').talk, true);
  assert.match(notes(pc({ ramGb: 24, cores: 14 }), 'full').talk, /"small"/);
  assert.match(notes(pc({ ramGb: 7.7, cores: 4 }), 'standard').talk, /"base"/);
  assert.equal(notes(pc({ ramGb: 5.7 }), 'compact').talk, undefined);
  assert.equal(speechModel(pc({ ramGb: 24 })) !== null, suggestions(pc({ ramGb: 24 }), 'full').talk);
});

test('the automatic browser is suggested only where there is memory for a Chrome window of its own, and the note says it needs Chrome', () => {
  assert.equal(suggestions(pc({ ramGb: 5.7 }), 'compact').browser, false);
  assert.equal(suggestions(pc({ ramGb: 7.7 }), 'standard').browser, true);
  assert.equal(suggestions(pc({ ramGb: 15.6 }), 'full').browser, true);
});
