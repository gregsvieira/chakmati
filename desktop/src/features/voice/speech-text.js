'use strict';
// What is worth saying aloud: no links, no list of sources, no markdown marks, and not a whole essay.
(function (root) {
  const MAX = 600;


  const EMOJI = /[\p{Extended_Pictographic}\p{Emoji_Modifier}\u200d\ufe0f\u20e3\u{1F1E6}-\u{1F1FF}\u{E0020}-\u{E007F}]/gu;

  // A phone number (a contact with no name shows as its number) is not read digit by digit: it takes ages and is useless to hear.
  const PHONE = /(?<!\d)\+?\(?\d[\d\s().-]{8,16}\d(?!\d)/g;
  const isPhone = (m) => {
    const digits = m.replace(/\D/g, '');
    if (digits.length < 10 || digits.length > 13) return false;
    return !/^\d{3}\.\d{3}\.\d{3}-\d{2}$/.test(m.trim()); // a CPF is not a phone
  };

  // `emojis`: say what the emojis are ("rosto sorrindo"). Off by default: they are simply skipped.
  function speakable(text, { emojis = false } = {}) {
    let t = String(text || '');
    t = t.replace(/^\s*Plano:\s*\n(?:\s*\d+\.[^\n]*\n?)+\s*/i, ''); // the list of steps shown before a job is for reading: only the answer is said
    if (!emojis) t = t.replace(EMOJI, ' ');
    t = t.replace(PHONE, (m) => (isPhone(m) ? 'um número desconhecido' : m));
    t = t.replace(/(^|\n+)\s*(Fontes?|Sources?)\s*:[\s\S]*$/i, '$1'); // the list of links that follows an answer
    t = t.replace(/\[\s*\d+(?:\s*[-–—,;]\s*\d+)*\s*\]/g, ' '); // citation marks such as [2], [1-4] or [1, 3]: they are for reading, not for hearing
    t = t.replace(/\[\[[^\]]*\]\]/g, ''); // markers for the interface, not for the ears
    t = t.replace(/https?:\/\/\S+/g, '');
    t = t.replace(/[*_`#>]+/g, '');
    t = t.replace(/^\s*[-•]\s+/gm, '');
    t = t.replace(/\s+/g, ' ').replace(/\s+([.,;:!?])/g, '$1').trim(); // closing the gap a removed mark leaves before punctuation
    if (!/[\p{L}\p{N}]/u.test(t)) return ''; // "(...)" and the like are shown, not spoken
    if (t.length > MAX) {
      const cut = t.slice(0, MAX);
      const stop = Math.max(cut.lastIndexOf('. '), cut.lastIndexOf('! '), cut.lastIndexOf('? '));
      t = (stop > 200 ? cut.slice(0, stop + 1) : cut).trim();
    }
    return t;
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = { speakable };
  else root.SpeechText = { speakable };
})(typeof window !== 'undefined' ? window : globalThis);
