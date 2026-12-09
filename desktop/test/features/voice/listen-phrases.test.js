const test = require('node:test');
const assert = require('node:assert/strict');
const { notHeardPhrase, listeningPhrase, mayAnnounce, NOT_HEARD, LISTENING } = require('../../../src/features/voice/listen-phrases');

const first = (list) => list[0];
const last = (list) => list[list.length - 1];

test('"I did not get that" is said in his own words, in the feminine for "ela"', () => {
  assert.ok(NOT_HEARD.length >= 3);
  assert.equal(notHeardPhrase('ele', first), NOT_HEARD[0]);
  assert.ok(NOT_HEARD.includes(notHeardPhrase('none', last)));
  const ela = NOT_HEARD.map((p) => notHeardPhrase('ela', () => p));
  assert.ok(ela.some((p) => /mãezôna/.test(p)));
  assert.ok(ela.every((p) => !/paizão/.test(p)));
});

test('"I am listening" are the same phrases he says when called, and the one with gender follows the pronouns', () => {
  assert.deepEqual(LISTENING, ['Fala paizão!', 'Fala que te escuto!', 'Fala aê!', 'Chora!']);
  assert.equal(listeningPhrase('ele', first), 'Fala paizão!');
  assert.equal(listeningPhrase('ela', first), 'Fala mãezôna!');
  assert.equal(listeningPhrase('ela', last), 'Chora!');
});

test('he does not nag: a gap between announcements, and a limit in a row', () => {
  assert.equal(mayAnnounce({ lastAt: 0, now: 100000, inARow: 0 }), true);
  assert.equal(mayAnnounce({ lastAt: 99000, now: 100000, inARow: 0 }), false);   // said one a moment ago
  assert.equal(mayAnnounce({ lastAt: 0, now: 100000, inARow: 2 }), false);       // twice without being understood: enough
  assert.equal(mayAnnounce({ lastAt: 0, now: 100000, inARow: 1 }), true);
});
