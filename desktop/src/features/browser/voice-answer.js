'use strict';
// Answering a question of the browser agent ("Qual é o seu telefone?") by voice. Never for a secret: a password or a code would be said out loud and
// shown as text in the conversation, so those stay on the keyboard (the question's input is a hidden one). What is heard FILLS the box and is sent only
// when the person says so ("enviar"), so a number the recogniser got wrong is seen before it leaves.
(function (root) {
  const SEND = /^\W*(?:(?:pode|j[áa])\s+)?(?:enviar|envia|enviado|manda|mandar|confirma\w*|isso\s+mesmo|est[áa]\s+certo|t[áa]\s+certo)\W*$/i;
  const MAX = 500;

  // The question of the conversation that a voice may answer: open, not sent, and neither secret nor a confirmation button.
  function target(thread) {
    return (thread || []).slice().reverse().find((t) => t && t.ask && !t.ask.secret && !t.ask.confirm && !t.askSent && t.askInput) || null;
  }

  // What to do with what was heard: nothing, put it in the box, or send what is in the box.
  function decide({ text, boxValue }) {
    const said = String(text || '').trim();
    if (!said) return { kind: 'ignore' };
    if (SEND.test(said)) return String(boxValue || '').trim() ? { kind: 'send' } : { kind: 'ignore' };
    return { kind: 'fill', text: said.slice(0, MAX) };
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = { target, decide };
  else root.VoiceAnswer = { target, decide };
})(typeof window !== 'undefined' ? window : globalThis);
