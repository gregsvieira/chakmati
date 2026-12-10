const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { target, decide } = require('../../../src/features/browser/voice-answer');

const ask = (over = {}) => ({ ask: { secret: false, confirm: false, ...over.ask }, askSent: false, askInput: {}, ...over, ask2: undefined });

test('only an open question that is neither secret nor a confirmation can be answered by voice', () => {
  const open = ask();
  assert.equal(target([open]), open);
  assert.equal(target([ask({ ask: { secret: true } })]), null);          // a password or a code: keyboard only
  assert.equal(target([ask({ ask: { confirm: true } })]), null);         // "Já resolvi": a button
  assert.equal(target([{ ...open, askSent: true }]), null);              // already answered
  assert.equal(target([{ role: 'assistant' }, { ask: null }]), null);
  assert.equal(target([]), null);
});

test('the newest open question is the one answered', () => {
  const old = ask(); const recent = ask();
  assert.equal(target([old, recent]), recent);
});

test('what is heard fills the box; it is sent only when the person says so', () => {
  assert.deepEqual(decide({ text: 'onze nove nove nove nove zero zero zero zero', boxValue: '' }), { kind: 'fill', text: 'onze nove nove nove nove zero zero zero zero' });
  assert.deepEqual(decide({ text: 'enviar', boxValue: '11 99999-0000' }), { kind: 'send' });
  assert.deepEqual(decide({ text: 'Pode enviar!', boxValue: '11 99999-0000' }), { kind: 'send' });
  assert.deepEqual(decide({ text: 'isso mesmo', boxValue: 'x' }), { kind: 'send' });
});

test('saying send with an empty box sends nothing and is not taken as the answer', () => {
  assert.deepEqual(decide({ text: 'enviar', boxValue: '' }), { kind: 'ignore' });
  assert.deepEqual(decide({ text: '   ', boxValue: 'x' }), { kind: 'ignore' });
});

test('a long utterance is cut to what the input accepts', () => {
  assert.equal(decide({ text: 'a'.repeat(900), boxValue: '' }).text.length, 500);
});

test('the microphone gives the answer to the open question before anything else, even while the job is busy, and never to a secret one', () => {
  const root = path.join(__dirname, '..', '..', '..', 'src', 'features');
  const ambient = fs.readFileSync(path.join(root, 'voice', 'renderer', 'ambient.js'), 'utf8');
  const screen = fs.readFileSync(path.join(root, 'browser', 'renderer', 'screen.js'), 'utf8');
  assert.ok(ambient.indexOf('P.tryVoiceAnswer(text)') > -1 && ambient.indexOf('P.tryVoiceAnswer(text)') < ambient.indexOf('P.state.busy) { queued'));
  assert.match(ambient, /const waiting = !!res\.awake \|\| awaitingSetting\(\) \|\| P\.awaitingRead\(\) \|\| P\.awaitingVoiceAnswer\(\)/);
  assert.match(screen, /VoiceAnswer\.target\(thread\)/);                   // the choice of the question is the tested one
  assert.ok(fs.readFileSync(path.join(root, 'panel', 'renderer', 'panel.html'), 'utf8').includes('../../browser/voice-answer.js'));
});
