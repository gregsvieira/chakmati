const test = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const { ensureOllama, ollamaCandidates } = require('../../../src/features/engine/ollama');

const up = async () => ({ ok: true });
const down = async () => { throw new Error('ECONNREFUSED'); };
const noWait = () => new Promise((resolve) => setImmediate(resolve)); // like a timer, it lets events (a failed spawn) happen, without really waiting

// A fetch that answers "down" the first `downFor` times and "up" afterwards (Ollama taking a moment to start).
function fetchUpAfter(downFor) { let calls = 0; return async () => { calls += 1; if (calls <= downFor) throw new Error('ECONNREFUSED'); return { ok: true }; }; }

function fakeSpawn({ fail } = {}) {
  const calls = [];
  const fn = (command, args, options) => {
    calls.push({ command, args, options });
    const child = new EventEmitter();
    child.unref = () => { child.unrefed = true; };
    if (fail) setImmediate(() => child.emit('error', Object.assign(new Error('spawn ollama ENOENT'), { code: 'ENOENT' })));
    return child;
  };
  fn.calls = calls;
  return fn;
}

test('already running: nothing is started', async () => {
  const spawnFn = fakeSpawn();
  assert.equal(await ensureOllama({ fetchFn: up, spawnFn, sleep: noWait }), 'running');
  assert.equal(spawnFn.calls.length, 0);
});

test('installed but not running: it is started detached, hidden, and the app waits until it answers', async () => {
  const spawnFn = fakeSpawn();
  const result = await ensureOllama({
    fetchFn: fetchUpAfter(3), spawnFn, sleep: noWait, platform: 'win32', env: { LOCALAPPDATA: 'C:\\Users\\a\\AppData\\Local' },
    exists: (p) => p === 'C:\\Users\\a\\AppData\\Local\\Programs\\Ollama\\ollama.exe',
  });
  assert.equal(result, 'started');
  assert.equal(spawnFn.calls.length, 1);
  assert.equal(spawnFn.calls[0].command, 'C:\\Users\\a\\AppData\\Local\\Programs\\Ollama\\ollama.exe');
  assert.deepEqual(spawnFn.calls[0].args, ['serve']);
  assert.equal(spawnFn.calls[0].options.detached, true);
  assert.equal(spawnFn.calls[0].options.windowsHide, true);
  assert.equal(spawnFn.calls[0].options.stdio, 'ignore');
});

test('not at a known place: the "ollama" on the PATH is tried', async () => {
  const spawnFn = fakeSpawn();
  await ensureOllama({ fetchFn: fetchUpAfter(1), spawnFn, sleep: noWait, platform: 'linux', exists: () => false });
  assert.equal(spawnFn.calls[0].command, 'ollama');
});

test('not installed: it says so instead of waiting for nothing', async () => {
  const spawnFn = fakeSpawn({ fail: true });
  assert.equal(await ensureOllama({ fetchFn: down, spawnFn, sleep: noWait, platform: 'linux', exists: () => false }), 'missing');
});

test('started but never answers: not-ready, after a bounded wait', async () => {
  let waits = 0;
  const result = await ensureOllama({ fetchFn: down, spawnFn: fakeSpawn(), sleep: async () => { waits += 1; }, tries: 4, exists: () => true });
  assert.equal(result, 'not-ready');
  assert.equal(waits, 4);
});

test('known places per system', () => {
  assert.deepEqual(ollamaCandidates({ platform: 'win32', env: { LOCALAPPDATA: 'C:\\L' } }), ['C:\\L\\Programs\\Ollama\\ollama.exe']);
  assert.deepEqual(ollamaCandidates({ platform: 'win32', env: {} }), []);
  assert.ok(ollamaCandidates({ platform: 'darwin', env: {} }).includes('/Applications/Ollama.app/Contents/Resources/ollama'));
  assert.ok(ollamaCandidates({ platform: 'linux', env: {} }).includes('/usr/local/bin/ollama'));
});

test('only the local Ollama is ever contacted', async () => {
  await assert.rejects(() => ensureOllama({ fetchFn: up, baseUrl: 'http://example.com:11434' }), /local|loopback/i);
});
