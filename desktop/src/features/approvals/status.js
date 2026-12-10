'use strict';
// What the person is told about a proposal, in one short line that follows the action instead of a sentence frozen in the conversation.
// The engine proposes with "Aguardando sua aprovação - nada foi enviado ainda." and a marker; if the send is pre-approved ("Aprovar sempre")
// it runs by itself within seconds, and that sentence would stay on screen saying it is waiting for something nobody is going to ask.
(function (root) {
  const WAITING = /^\s*Aguardando sua aprovação\s*[-–—]\s*nada foi [^.\n]*\.?\s*/i;

  // The engine's fixed sentence, removed: the status line says it better.
  const withoutWaitingSentence = (text) => String(text || '').replace(WAITING, '').trim();

  // 'waiting' (the person has to decide), 'preapproved' (it will go by itself: "Aprovar sempre" is on), 'done' (no longer pending).
  function stateOf({ pending, autoSend, kind, preApproved }) {
    if (!pending) return preApproved ? 'preapproved-done' : 'done';
    if (autoSend && kind === 'whatsapp.send') return 'preapproved';
    return 'waiting';
  }

  const LABEL = {
    waiting: 'Aguardando sua aprovação',
    preapproved: 'Pré-aprovado. Enviando…',
    'preapproved-done': 'Pré-aprovado e concluído.',
    done: 'Concluído.',
  };

  const api = { withoutWaitingSentence, stateOf, LABEL };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.ApprovalStatus = api;
})(typeof window !== 'undefined' ? window : globalThis);
