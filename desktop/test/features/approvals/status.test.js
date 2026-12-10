const test = require('node:test');
const assert = require('node:assert/strict');
const { withoutWaitingSentence, stateOf, LABEL } = require('../../../src/features/approvals/status');

test('the engine\'s fixed sentence is removed, any other text stays', () => {
  assert.equal(withoutWaitingSentence('Aguardando sua aprovação - nada foi enviado ainda.'), '');
  assert.equal(withoutWaitingSentence('Aguardando sua aprovação - nada foi criado ainda.'), '');
  assert.equal(withoutWaitingSentence('Aguardando sua aprovação – nada foi enviado ainda.\n'), '');
  assert.equal(withoutWaitingSentence('Posso enviar? Aguardando sua aprovação - nada foi enviado ainda.'), 'Posso enviar? Aguardando sua aprovação - nada foi enviado ainda.');
  assert.equal(withoutWaitingSentence(''), '');
  assert.equal(withoutWaitingSentence(undefined), '');
});

test('the state follows the action, not a sentence written once', () => {
  assert.equal(stateOf({ pending: true, autoSend: false, kind: 'whatsapp.send' }), 'waiting');
  assert.equal(stateOf({ pending: true, autoSend: true, kind: 'whatsapp.send' }), 'preapproved');
  assert.equal(stateOf({ pending: true, autoSend: true, kind: 'calendar.create' }), 'waiting');   // "Aprovar sempre" is for WhatsApp sends
  assert.equal(stateOf({ pending: false, autoSend: true, kind: 'whatsapp.send', preApproved: true }), 'preapproved-done');
  assert.equal(stateOf({ pending: false, autoSend: false, kind: 'whatsapp.send' }), 'done');
});

test('the words shown', () => {
  assert.equal(LABEL.waiting, 'Aguardando sua aprovação');
  assert.equal(LABEL.preapproved, 'Pré-aprovado. Enviando…');
  assert.equal(LABEL['preapproved-done'], 'Pré-aprovado e concluído.');
  assert.equal(LABEL.done, 'Concluído.');
});
