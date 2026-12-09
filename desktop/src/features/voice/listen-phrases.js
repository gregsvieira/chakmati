'use strict';
// What he says about listening, in his own words. (The "I am listening" phrases are the ones the engine says when he is called,
// src/chakmati/shared/persona.py: LISTENING_PROMPTS and FEMININE_LISTENING. Keep the two in step.)
(function (root) {
  const LISTENING = ['Fala paizão!', 'Fala que te escuto!', 'Fala aê!', 'Chora!'];
  const FEMININE = { 'Fala paizão!': 'Fala mãezôna!' };

  // Said when he was waiting for something and what he heard was nothing he could use.
  const NOT_HEARD = ['Não entendi, fala de novo!', 'Hã? Repete aí, paizão!', 'Não peguei essa, repete?', 'Opa, não ouvi direito. Fala de novo!'];
  const NOT_HEARD_FEMININE = { 'Hã? Repete aí, paizão!': 'Hã? Repete aí, mãezôna!' };

  function phrase(list, feminineMap, pronouns, choose) {
    const chosen = choose(list);
    return pronouns === 'ela' ? (feminineMap[chosen] || chosen) : chosen;
  }

  const listeningPhrase = (pronouns, choose = (l) => l[Math.floor(Math.random() * l.length)]) => phrase(LISTENING, FEMININE, pronouns, choose);
  const notHeardPhrase = (pronouns, choose = (l) => l[Math.floor(Math.random() * l.length)]) => phrase(NOT_HEARD, NOT_HEARD_FEMININE, pronouns, choose);

  // He does not nag: not twice within a few seconds, and not more than twice in a row without being understood once.
  const MIN_GAP_MS = 6000;
  const MAX_IN_A_ROW = 2;
  function mayAnnounce({ lastAt, now, inARow }) {
    return now - lastAt >= MIN_GAP_MS && inARow < MAX_IN_A_ROW;
  }

  const api = { LISTENING, NOT_HEARD, listeningPhrase, notHeardPhrase, mayAnnounce, MIN_GAP_MS, MAX_IN_A_ROW };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.ListenPhrases = api;
})(typeof window !== 'undefined' ? window : globalThis);
