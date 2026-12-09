const test = require('node:test');
const assert = require('node:assert/strict');
const { QUESTION, offerOf, spokenText, answerOf, pickIncoming, readingPlan, OFFER_SECONDS } = require('../../../src/features/whatsapp/read-offer');

const note = { id: 1, kind: 'whatsapp', text: 'Você recebeu uma nova mensagem de Maria', masked: 'Você recebeu uma nova mensagem no WhatsApp', chat: '1@lid', count: 2 };

test('an offer exists for a notice that carries a chat, when WhatsApp is on and discreet mode is off', () => {
  assert.deepEqual(offerOf(note, { masked: false, whatsapp: true }), { chat: '1@lid', count: 2 });
  assert.equal(offerOf(note, { masked: true, whatsapp: true }), null);            // discreet mode: no reading of conversations
  assert.equal(offerOf(note, { masked: false, whatsapp: false }), null);
  assert.equal(offerOf({ ...note, chat: '' }, { masked: false, whatsapp: true }), null);
  assert.equal(offerOf({ ...note, count: 0 }, { masked: false, whatsapp: true }), null);
  assert.equal(offerOf({ ...note, kind: 'calendar' }, { masked: false, whatsapp: true }), null);
  assert.equal(offerOf({ ...note, chat: 'lixo; rm -rf' }, { masked: false, whatsapp: true }), null);   // only a real chat id
});

test('the question is added to what is said and shown, only when there is an offer', () => {
  assert.equal(QUESTION, 'Deseja que eu leia?');
  assert.equal(spokenText('Você recebeu uma nova mensagem de Maria', { chat: '1@lid', count: 1 }), 'Você recebeu uma nova mensagem de Maria. Deseja que eu leia?');
  assert.equal(spokenText('Você recebeu 2 novas mensagens de Maria.', { chat: '1@lid', count: 2 }), 'Você recebeu 2 novas mensagens de Maria. Deseja que eu leia?');
  assert.equal(spokenText('Nova mensagem no grupo Família', null), 'Nova mensagem no grupo Família');
});

test('yes and no, as a person says them', () => {
  for (const t of ['Sim', 'sim!', 'Sim, pode ler.', 'pode ler', 'leia', 'Lê aí', 'quero', 'claro', 'por favor', 'ok', 'bora']) assert.equal(answerOf(t), 'yes', t);
  for (const t of ['Não', 'nao', 'agora não', 'Não, obrigado', 'depois', 'deixa', 'não precisa', 'pode deixar', 'cancela']) assert.equal(answerOf(t), 'no', t);
  for (const t of ['', 'que horas são', 'toca uma música', 'Chakmati', 'o tempo está bom hoje e eu quero sim sair']) assert.equal(answerOf(t), null, t);
});

test('the last N messages from the other person, oldest first, never my own and never more than the cap', () => {
  const msgs = [
    { id: 'a', from_me: false, text: 'um' }, { id: 'b', from_me: true, text: 'eu' }, { id: 'c', from_me: false, text: 'dois' },
    { id: 'd', from_me: false, text: 'três' }, { id: 'e', from_me: true, text: 'eu de novo' },
  ];
  assert.deepEqual(pickIncoming(msgs, 2).map((m) => m.id), ['c', 'd']);
  assert.deepEqual(pickIncoming(msgs, 10).map((m) => m.id), ['a', 'c', 'd']);
  assert.deepEqual(pickIncoming(msgs, 0), []);
  const many = Array.from({ length: 12 }, (_, i) => ({ id: `m${i}`, from_me: false, text: `t${i}` }));
  assert.equal(pickIncoming(many, 12).length, 5);   // the cap: a long conversation is not read out in full
  assert.deepEqual(pickIncoming(many, 12).map((m) => m.id), ['m7', 'm8', 'm9', 'm10', 'm11']);
});

test('the reading plan: text is said with the name, audio is announced and then played', () => {
  const plan = readingPlan([
    { id: 'a', sender: 'Maria', kind: 'chat', text: 'Chego às 8', audio: false },
    { id: 'b', sender: 'Maria', kind: 'ptt', text: '', audio: true },
    { id: 'c', sender: 'Maria', kind: 'image', text: '', audio: false },
  ]);
  assert.deepEqual(plan, [
    { kind: 'say', text: 'Maria disse: Chego às 8' },
    { kind: 'say', text: 'Depois, um áudio de Maria:' },
    { kind: 'audio', id: 'b' },
    { kind: 'say', text: 'Depois, uma imagem.' },
  ]);
});

test('a long text is cut, and an empty plan says so', () => {
  const [one] = readingPlan([{ id: 'a', sender: 'Maria', kind: 'chat', text: 'x'.repeat(2000), audio: false }]);
  assert.ok(one.text.length < 700);
  assert.deepEqual(readingPlan([]), [{ kind: 'say', text: 'Não achei mensagens novas para ler.' }]);
  assert.ok(OFFER_SECONDS >= 30);
});
