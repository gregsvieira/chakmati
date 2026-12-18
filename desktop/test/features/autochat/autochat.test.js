const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { normalize, engineEnv, DEFAULTS } = require('../../../src/features/settings/settings');
const { EngineClient } = require('../../../src/features/engine/client');

const read = (...p) => fs.readFileSync(path.join(__dirname, '..', '..', '..', 'src', ...p), 'utf8');

test('the automatic chat is off by default, needs WhatsApp to reach the engine, and keeps only a sane style', () => {
  assert.equal(DEFAULTS.autochat, false);
  assert.equal(engineEnv(DEFAULTS).CHAKMATI_AUTOCHAT, '0');
  assert.equal(engineEnv({ ...DEFAULTS, autochat: true, whatsapp: false }).CHAKMATI_AUTOCHAT, '0');
  assert.equal(engineEnv({ ...DEFAULTS, autochat: true, whatsapp: true }).CHAKMATI_AUTOCHAT, '1');
  assert.equal(normalize({ autochat: 'yes' }).autochat, false);
  assert.equal(normalize({ autochatPersona: '  seco e direto  ' }).autochatPersona, 'seco e direto');
  for (const bad of ['', '   ', 'x'.repeat(1501), 'a\u0000b']) assert.equal(normalize({ autochatPersona: bad }).autochatPersona, DEFAULTS.autochatPersona);
});

test('ticking a contact adds it with the style, turns an existing one on or off, and never takes a group', async () => {
  const calls = [];
  const fetchImpl = async (url, init = {}) => {
    calls.push([init.method || 'GET', url.replace('http://127.0.0.1:8765', ''), init.body && JSON.parse(init.body)]);
    const body = url.endsWith('/autochat') ? { paused: false, contacts: [{ id: 'abc', chat_id: '111@lid', enabled: false }] } : { ok: true };
    return { ok: true, status: 200, json: async () => body };
  };
  const c = new EngineClient({ fetchImpl });
  await c.autochatContact('111@lid', 'Maria', true);
  assert.deepEqual(calls.at(-1).slice(0, 2), ['POST', '/autochat/contacts/abc/enable']);
  await c.autochatContact('111@lid', 'Maria', false);
  assert.equal(calls.at(-1)[1], '/autochat/contacts/abc/disable');
  await c.autochatContact('222@lid', 'João', true, { persona: 'curto', initiate: true });
  assert.deepEqual(calls.at(-1), ['POST', '/autochat/contacts', { chat_id: '222@lid', name: 'João', persona: 'curto', initiate: true }]);
  assert.deepEqual(await c.autochatStart('222@lid'), { ok: false, outcome: 'desligado' });   // not ticked: nothing is sent
  const before = calls.length;
  await c.autochatContact('333@lid', 'Ninguém', false);   // never added, nothing to turn off
  assert.equal(calls.length, before + 1);
  await assert.rejects(() => c.autochatContact('333@g.us', 'Família', true), /invalid chat id/);
});

test('the section is wired: switch, list, ipc and panel state; the list refuses discreet mode and groups', () => {
  const html = read('features', 'panel', 'renderer', 'panel.html');
  for (const id of ['set-autochat', 'autochat-persona', 'autochat-initiate', 'autochat-list', 'autochat-filter', 'autochat-refresh']) assert.ok(html.includes(`id="${id}"`), id);
  assert.ok(html.includes('autochat/renderer/autochat.js'));
  const ipc = read('features', 'autochat', 'ipc.js');
  assert.match(ipc, /ctx\.settings\.masked \?/);
  assert.match(ipc, /!c\.is_group && PERSON\.test\(c\.id\)/);
  assert.match(read('app', 'ipc.js'), /autochatIpc\.register\(\)/);
  const preload = read('preload.js');
  for (const c of ['panel:autochat-state', 'panel:autochat-contact', 'panel:autochat-start', 'panel:autochat-topics']) assert.ok(preload.includes(`'${c}'`), c);
  assert.match(read('features', 'panel', 'window.js'), /autochat: ctx\.settings\.autochat/);
  assert.equal(/api[_-]?key/i.test(read('features', 'autochat', 'renderer', 'autochat.js')), false);
});

test('the new style is the default, the old default moves to it, and a changed style reaches the contacts already ticked', async () => {
  assert.match(DEFAULTS.autochatPersona, /minúsculo.*sem pontuação.*dia da pessoa.*por que ela gostou.*único e raro.*só se for verdade/s);
  assert.equal(normalize({ autochatPersona: 'curto, informal e simpático, como numa conversa entre amigos' }).autochatPersona, DEFAULTS.autochatPersona);
  assert.equal(normalize({ autochatPersona: 'seco e direto' }).autochatPersona, 'seco e direto');
  const calls = [];
  const fetchImpl = async (url, init = {}) => {
    calls.push([init.method || 'GET', url.replace('http://127.0.0.1:8765', ''), init.body && JSON.parse(init.body)]);
    return { ok: true, status: 200, json: async () => (url.endsWith('/autochat') ? { contacts: [{ id: 'a' }, { id: 'b' }] } : { ok: true }) };
  };
  await new EngineClient({ fetchImpl }).autochatSync({ persona: 'novo', initiate: true });
  assert.deepEqual(calls.slice(1), [['PATCH', '/autochat/contacts/a', { persona: 'novo', initiate: true }], ['PATCH', '/autochat/contacts/b', { persona: 'novo', initiate: true }]]);
  assert.match(read('features', 'settings', 'service.js'), /syncAutochat\(\);/);
});

test('a subject for one person: sent to the engine as a short list, never for a person not ticked or a group', async () => {
  const calls = [];
  const fetchImpl = async (url, init = {}) => {
    calls.push([init.method || 'GET', url.replace('http://127.0.0.1:8765', ''), init.body && JSON.parse(init.body)]);
    return { ok: true, status: 200, json: async () => (url.endsWith('/autochat') ? { contacts: [{ id: 'a', chat_id: '111@lid', enabled: true }, { id: 'b', chat_id: '222@lid', enabled: false }] } : { ok: true }) };
  };
  const c = new EngineClient({ fetchImpl });
  assert.deepEqual(await c.autochatTopics('111@lid', ['churrasco de sábado']), { ok: true });
  assert.deepEqual(calls.at(-1), ['PATCH', '/autochat/contacts/a', { topics: ['churrasco de sábado'] }]);
  assert.deepEqual(await c.autochatTopics('222@lid', ['x']), { ok: false, outcome: 'desligado' });
  await assert.rejects(() => c.autochatTopics('333@g.us', ['x']), /invalid chat id/);
  const ipc = read('features', 'autochat', 'ipc.js');
  assert.match(ipc, /split\(';'\)\.map\(\(t\) => t\.trim\(\)\.slice\(0, 200\)\)\.filter\(Boolean\)\.slice\(0, 5\)/);
});
