const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

// The service reaches the panel and the floating window only through their public index.js: both are replaced by fakes here.
const src = (...p) => path.join(__dirname, '..', '..', '..', 'src', ...p);
const calls = { panelState: 0, hidden: 0 };
require.cache[require.resolve(src('features', 'panel', 'index.js'))] = { id: 'p', filename: 'p', loaded: true, exports: { window: { sendPanelState: () => { calls.panelState += 1; } } } };
require.cache[require.resolve(src('features', 'widget', 'index.js'))] = { id: 'w', filename: 'w', loaded: true, exports: { mood: { hideBubble: () => { calls.hidden += 1; } } } };

const ctx = require(src('shared', 'context.js'));
const service = require(src('features', 'whatsapp', 'read-service.js'));

const note = { id: 7, kind: 'whatsapp', text: 'Você recebeu 2 novas mensagens de Maria', masked: 'x', chat: '1@lid', count: 2 };

function setup({ masked = false, engineUp = true, messages = [], audio = null } = {}) {
  const sent = [];
  ctx.widgetWin = { isDestroyed: () => false, webContents: { isDestroyed: () => false, send: (channel, payload) => sent.push({ channel, payload }) } };
  ctx.settings = { masked, whatsapp: true };
  ctx.state = { engineUp };
  const asked = [];
  ctx.engine = {
    messages: async (chat, last) => { asked.push(['messages', chat, last]); return messages; },
    audio: async (chat, id) => { asked.push(['audio', chat, id]); if (!audio) throw new Error('no'); return audio; },
  };
  calls.panelState = 0; calls.hidden = 0;
  return { sent, asked };
}

const MSGS = [
  { id: 'old', sender: 'Maria', kind: 'chat', text: 'antiga', from_me: false, audio: false },
  { id: 'me', sender: 'Você', kind: 'chat', text: 'eu', from_me: true, audio: false },
  { id: 'm1', sender: 'Maria', kind: 'chat', text: 'Chego às 8', from_me: false, audio: false },
  { id: 'm2', sender: 'Maria', kind: 'ptt', text: '', from_me: false, audio: true },
];

test('a notice from one person opens an offer, and the panel is told', () => {
  setup();
  const offer = service.noteOffer(note);
  assert.deepEqual(offer, { chat: '1@lid', count: 2 });
  assert.ok(service.currentOffer());
  assert.ok(calls.panelState >= 1);
});

test('a notice with no chat, or in discreet mode, closes any offer', () => {
  setup();
  service.noteOffer(note);
  assert.equal(service.noteOffer({ ...note, chat: '' }), null);
  assert.equal(service.currentOffer(), null);
  setup({ masked: true });
  assert.equal(service.noteOffer(note), null);
});

test('yes: the last new messages are read, text and voice note, in order; the bubble question is closed', async () => {
  const { sent, asked } = setup({ messages: MSGS, audio: { mime: 'audio/ogg', base64: 'QUJD' } });
  service.noteOffer(note);
  const res = await service.answer(true);
  assert.deepEqual(res, { ok: true });
  assert.equal(service.currentOffer(), null);
  assert.equal(calls.hidden, 1);
  assert.deepEqual(asked, [['messages', '1@lid', 40], ['audio', '1@lid', 'm2']]);
  const read = sent.find((s) => s.channel === 'widget:read').payload;
  assert.deepEqual(read, [
    { kind: 'say', text: 'Maria disse: Chego às 8' },
    { kind: 'say', text: 'Depois, um áudio de Maria:' },
    { kind: 'audio', dataUrl: 'data:audio/ogg;base64,QUJD' },
  ]);
});

test('a voice note that cannot be fetched is said, not skipped silently', async () => {
  const { sent } = setup({ messages: MSGS, audio: null });
  service.noteOffer(note);
  await service.answer(true);
  const read = sent.find((s) => s.channel === 'widget:read').payload;
  assert.deepEqual(read[2], { kind: 'say', text: 'Não consegui baixar esse áudio.' });
});

test('no: nothing is read or fetched', async () => {
  const { sent, asked } = setup({ messages: MSGS });
  service.noteOffer(note);
  await service.answer(false);
  assert.deepEqual(asked, []);
  assert.equal(sent.some((s) => s.channel === 'widget:read'), false);
  assert.equal(service.currentOffer(), null);
});

test('an answer with no open offer does nothing', async () => {
  const { sent } = setup({ messages: MSGS });
  ctx.state.readOffer = null;
  assert.deepEqual(await service.answer(true), { ok: false });
  assert.equal(sent.length, 0);
});

test('an offer that expired is gone', async () => {
  setup({ messages: MSGS });
  service.noteOffer(note);
  ctx.state.readOffer.until = Date.now() - 1;
  assert.equal(service.currentOffer(), null);
  assert.deepEqual(await service.answer(true), { ok: false });
});

test('the engine being down, or discreet mode turned on meanwhile, is said instead of reading', async () => {
  let { sent } = setup({ messages: MSGS, engineUp: false });
  service.noteOffer(note);
  await service.answer(true);
  assert.match(sent.find((s) => s.channel === 'widget:read').payload[0].text, /motor/);
  ({ sent } = setup({ messages: MSGS }));
  service.noteOffer(note);
  ctx.settings.masked = true;
  await service.answer(true);
  assert.match(sent.find((s) => s.channel === 'widget:read').payload[0].text, /discreto/);
});

test('a failure to fetch the messages is said, not thrown', async () => {
  const { sent } = setup();
  ctx.engine.messages = async () => { throw new Error('boom'); };
  service.noteOffer(note);
  await service.answer(true);
  assert.match(sent.find((s) => s.channel === 'widget:read').payload[0].text, /Não consegui ler/);
});
