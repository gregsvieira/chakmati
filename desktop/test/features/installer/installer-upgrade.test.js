const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { needsEngineSync, readSetup, writeSetupDone } = require('../../../src/features/installer/first-run');
const { syncCommand } = require('../../../src/features/engine/launch');
const { updateEngineIfNeeded } = require('../../../src/features/installer/upgrade');

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'chk-upgrade-'));

test('the setup marker remembers the version of the app that prepared the engine', () => {
  const dir = tmp();
  writeSetupDone({ dataDir: dir, extras: ['voice'], appVersion: '0.2.7' });
  assert.deepEqual(readSetup({ dataDir: dir }), { done: true, extras: ['voice'], appVersion: '0.2.7' });
});

test('the engine is refreshed when the app is a different version than the one that prepared it', () => {
  const dir = tmp();
  writeSetupDone({ dataDir: dir, extras: [], appVersion: '0.2.6' });
  assert.equal(needsEngineSync({ dataDir: dir, appVersion: '0.2.7' }), true);
  assert.equal(needsEngineSync({ dataDir: dir, appVersion: '0.2.6' }), false);
});

test('an install made before the version was recorded is refreshed once', () => {
  const dir = tmp();
  writeSetupDone({ dataDir: dir, extras: [] });                      // the old marker: no version
  assert.equal(needsEngineSync({ dataDir: dir, appVersion: '0.2.7' }), true);
});

test('no marker, or an unfinished one: nothing to refresh (the setup wizard handles that)', () => {
  assert.equal(needsEngineSync({ dataDir: tmp(), appVersion: '0.2.7' }), false);
  const dir = tmp();
  fs.writeFileSync(path.join(dir, 'setup.json'), '{ not json');
  assert.equal(needsEngineSync({ dataDir: dir, appVersion: '0.2.7' }), false);
});

test('the sync can be told to reinstall the engine package, so new engine code is really copied', () => {
  const plain = syncCommand({ resourcesPath: '/r', dataDir: '/d', platform: 'darwin', extras: [] });
  const again = syncCommand({ resourcesPath: '/r', dataDir: '/d', platform: 'darwin', extras: ['voice'], reinstall: true });
  assert.equal(plain.args.includes('--reinstall-package'), false);
  const i = again.args.indexOf('--reinstall-package');
  assert.ok(i >= 0 && again.args[i + 1] === 'chakmati');
});

function harness({ packaged = true, engineUp = false, syncFails = false, marker = { extras: ['voice', 'listen'], appVersion: '0.2.6' } } = {}) {
  const dir = tmp();
  if (marker) writeSetupDone({ dataDir: dir, ...marker });
  const log = { sync: [], notes: [] };
  const sync = async (extras, _p, opts) => { log.sync.push({ extras, opts }); if (syncFails) throw new Error('uv failed'); };
  const run = () => updateEngineIfNeeded({ packaged, dataDir: dir, appVersion: '0.2.7', engineUp, sync, notify: (t) => log.notes.push(t) });
  return { dir, log, run };
}

test('a new version: the engine is synced with the same extras, reinstalled, and the marker records the new version', async () => {
  const { dir, log, run } = harness();
  assert.equal(await run(), 'updated');
  assert.deepEqual(log.sync, [{ extras: ['voice', 'listen'], opts: { reinstall: true } }]);
  assert.equal(readSetup({ dataDir: dir }).appVersion, '0.2.7');
  assert.deepEqual(readSetup({ dataDir: dir }).extras, ['voice', 'listen']);
  assert.equal(log.notes.length, 2);                                   // "updating" and "done"
});

test('the same version: nothing is done', async () => {
  const { log, run } = harness({ marker: { extras: [], appVersion: '0.2.7' } });
  assert.equal(await run(), 'skipped');
  assert.deepEqual(log.sync, []);
});

test('not touched when an engine is already running (it cannot be replaced under it), or in development', async () => {
  let h = harness({ engineUp: true });
  assert.equal(await h.run(), 'skipped');
  assert.deepEqual(h.log.sync, []);
  h = harness({ packaged: false });
  assert.equal(await h.run(), 'skipped');
});

test('a failed sync is said, the old engine is used, and the marker keeps the old version so it is tried again', async () => {
  const { dir, log, run } = harness({ syncFails: true });
  assert.equal(await run(), 'failed');
  assert.equal(readSetup({ dataDir: dir }).appVersion, '0.2.6');
  assert.match(log.notes[log.notes.length - 1], /não consegui/i);
});
