const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { makeHome, write, fakeExec, deps } = require('./tuneup-helpers');
const { scan } = require('../../../src/features/tuneup/scan');
const { apply, undo, undoable, hiddenDesktop } = require('../../../src/features/tuneup/apply');
const { estimate } = require('../../../src/features/tuneup/estimate');
const { isIds } = require('../../../src/features/tuneup/ipc');
const M = require('../../../src/features/tuneup/model');

const idOf = (items, label) => items.find((i) => i.label === label).id;
const withJournal = (home, over = {}) => deps(home, { journalFile: path.join(home, 'journal.json'), trashItem: async () => {}, ...over });

test('purging a cache deletes what is old, keeps what is recent, reports the bytes really freed', async () => {
  const home = makeHome();
  const old = write(home, 'Library/Caches/com.x/old.bin', 4000, 10);
  const fresh = write(home, 'Library/Caches/com.x/fresh.bin', 900, 0);
  const d = withJournal(home);
  const id = idOf(await scan(d), 'Cache dos aplicativos');
  const report = await apply([id], d);
  assert.equal(report.freedBytes, 4000);
  assert.equal(fs.existsSync(old), false);
  assert.equal(fs.existsSync(fresh), true);
  assert.equal(report.results[0].status, 'done');
});

test('a link inside a cache is never followed: what it points to survives', async () => {
  const home = makeHome();
  const outside = fs.mkdtempSync(path.join(os.tmpdir(), 'outside-'));
  const precious = path.join(outside, 'precious.txt');
  fs.writeFileSync(precious, 'keep me');
  write(home, 'Library/Caches/com.x/old.bin', 4000, 10);
  fs.symlinkSync(outside, path.join(home, 'Library/Caches/com.x/link'));
  const d = withJournal(home);
  await apply([idOf(await scan(d), 'Cache dos aplicativos')], d);
  assert.equal(fs.readFileSync(precious, 'utf8'), 'keep me');
});

test('a cache folder that is itself a link to somewhere else is refused', async () => {
  const home = makeHome();
  const outside = fs.mkdtempSync(path.join(os.tmpdir(), 'outside-'));
  const precious = path.join(outside, 'precious.txt');
  fs.writeFileSync(precious, 'keep me', 'utf8');
  fs.utimesSync(precious, new Date(2020, 1, 1), new Date(2020, 1, 1));
  fs.mkdirSync(path.join(home, 'Library'), { recursive: true });
  fs.symlinkSync(outside, path.join(home, 'Library', 'Caches'));
  const d = withJournal(home);
  assert.equal((await scan(d)).some((i) => i.label === 'Cache dos aplicativos'), false);   // not even listed
  const forged = { id: 'purge:forged', kind: 'purge', label: 'x', target: { path: path.join(home, 'Library', 'Caches'), olderThanDays: 0 } };
  const report = await apply(['purge:forged'], { ...d, scan: async () => [forged] });
  assert.equal(report.results[0].status, 'skipped');
  assert.equal(fs.existsSync(precious), true);
});

test('an id that the fresh scan does not know is refused, and a path outside the roots is never touched', async () => {
  const home = makeHome();
  const victim = write(home, 'Documents/thesis.docx', 5000, 400);
  const d = withJournal(home);
  const forged = { id: 'trash:forged', kind: 'trash', label: 'thesis', target: { path: victim } };
  const r1 = await apply(['purge:nothing'], d);
  assert.equal(r1.results[0].status, 'skipped');
  const trashed = [];
  const r2 = await apply(['trash:forged'], { ...d, scan: async () => [forged], trashItem: async (p) => trashed.push(p) });
  assert.equal(r2.results[0].status, 'skipped');
  assert.deepEqual(trashed, []);
  assert.equal(fs.existsSync(victim), true);
});

test('installers go to the Trash (not deleted) and their size is reported as moved, not freed', async () => {
  const home = makeHome();
  const dmg = write(home, 'Downloads/Old.dmg', 3000, 60);
  const trashed = [];
  const d = withJournal(home, { trashItem: async (p) => trashed.push(p) });
  const report = await apply([idOf(await scan(d), 'Old.dmg')], d);
  assert.deepEqual(trashed, [dmg]);
  assert.equal(report.movedBytes, 3000);
  assert.equal(report.freedBytes, 0);
});

test('one item failing does not stop the others', async () => {
  const home = makeHome();
  write(home, 'Downloads/A.dmg', 3000, 60);
  write(home, 'Downloads/B.dmg', 2000, 60);
  const d = withJournal(home, { trashItem: async (p) => { if (p.endsWith('A.dmg')) throw new Error('locked'); } });
  const items = await scan(d);
  const report = await apply([idOf(items, 'A.dmg'), idOf(items, 'B.dmg')], d);
  assert.deepEqual(report.results.map((r) => r.status), ['error', 'done']);
});

test('macOS launch agent: moved aside, listed as undoable, and put back by undo', async () => {
  const home = makeHome();
  const plist = write(home, 'Library/LaunchAgents/com.vendor.helper.plist', 300, 5);
  const d = withJournal(home);
  const report = await apply([idOf(await scan(d), 'com.vendor.helper')], d);
  assert.equal(report.results[0].status, 'done');
  assert.equal(fs.existsSync(plist), false);
  const list = await undoable(d);
  assert.equal(list.length, 1);
  assert.deepEqual((await undo(list[0].id, d)).ok, true);
  assert.equal(fs.existsSync(plist), true);
  assert.deepEqual(await undoable(d), []);
  assert.equal((await undo(list[0].id, d)).ok, false);   // only once
});

test('Linux autostart: Hidden=true is written, and undo restores the original text', async () => {
  const home = makeHome();
  const file = path.join(home, '.config/autostart/a.desktop');
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const original = '[Desktop Entry]\nName=Alpha\nExec=alpha\n';
  fs.writeFileSync(file, original);
  const d = withJournal(home, { platform: 'linux', exec: fakeExec({ 'ps -eo pid=,rss=,user=,comm=': '' }) });
  await apply([idOf(await scan(d), 'Alpha')], d);
  assert.match(fs.readFileSync(file, 'utf8'), /Hidden=true/);
  await undo((await undoable(d))[0].id, d);
  assert.equal(fs.readFileSync(file, 'utf8'), original);
  assert.equal(hiddenDesktop('[Desktop Entry]\nHidden=false\n'), '[Desktop Entry]\nHidden=true\n');
});

test('Windows Run entry: removed with a fixed command, and restored by undo with the saved value', async () => {
  const home = makeHome();
  const out = '    OneDrive    REG_SZ    C:\\od.exe /background\r\n';
  const exec = fakeExec({ 'reg query HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run': out, tasklist: '', 'reg delete': '', 'reg add': '' });
  const d = withJournal(home, { platform: 'win32', exec, env: { TEMP: path.join(home, 'T') } });
  await apply([idOf(await scan(d), 'OneDrive')], d);
  assert.deepEqual(exec.calls.find((c) => c[1] === 'delete'), ['reg', 'delete', 'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run', '/v', 'OneDrive', '/f']);
  await undo((await undoable(d))[0].id, d);
  assert.deepEqual(exec.calls.find((c) => c[1] === 'add'), ['reg', 'add', 'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run', '/v', 'OneDrive', '/t', 'REG_SZ', '/d', 'C:\\od.exe /background', '/f']);
});

test('closing a program asks politely: osascript quit, never a forced kill; a changed process is skipped', async () => {
  const home = makeHome();
  const cmd = '/Applications/Slack.app/Contents/MacOS/Slack';
  const ps = `  100 900000 ana ${cmd}`;
  const exec = fakeExec({ 'ps -axo pid=,rss=,user=,comm=': ps, 'ps -p 100 -o comm=': `${cmd}\n`, osascript: '' });
  const kills = [];
  const d = withJournal(home, { exec, kill: (...a) => kills.push(a) });
  const id = idOf(await scan(d), 'Slack');
  const report = await apply([id], d);
  assert.equal(report.results[0].status, 'done');
  assert.deepEqual(exec.calls.find((c) => c[0] === 'osascript'), ['osascript', '-e', 'tell application "Slack" to quit']);
  assert.deepEqual(kills, []);

  const exec2 = fakeExec({ 'ps -axo pid=,rss=,user=,comm=': ps, 'ps -p 100 -o comm=': '/usr/bin/other\n' });
  const d2 = withJournal(home, { exec: exec2, kill: (...a) => kills.push(a) });
  const r2 = await apply([idOf(await scan(d2), 'Slack')], d2);
  assert.equal(r2.results[0].status, 'skipped');
  assert.deepEqual(kills, []);
});

test('Windows close uses taskkill without /F', async () => {
  const home = makeHome();
  const exec = fakeExec({ 'reg query': '', tasklist: '"Big.exe","200","Console","1","900,000 K"\r\n', taskkill: '' });
  const d = withJournal(home, { platform: 'win32', exec, env: { TEMP: path.join(home, 'T') } });
  await apply([idOf(await scan(d), 'Big')], d);
  assert.deepEqual(exec.calls.find((c) => c[0] === 'taskkill'), ['taskkill', '/PID', '200']);
});

test('the estimate counts only what was measured and says so in words', async () => {
  const home = makeHome();
  write(home, 'Library/Caches/a/b.bin', 3 * 1048576, 10);
  write(home, 'Downloads/Old.dmg', 2 * 1048576, 60);
  write(home, 'Library/LaunchAgents/com.v.h.plist', 100, 5);
  const items = await scan(deps(home));
  const e = estimate(items);
  assert.equal(e.freeNowBytes, 3 * 1048576);
  assert.equal(e.toTrashBytes, 0);                      // nothing to the Trash is ticked by default
  assert.equal(e.maxFreeBytes, 5 * 1048576);
  assert.equal(e.startupCount, 1);
  assert.match(e.text, /até 5 MB para liberar/);
  assert.equal(/%/.test(e.text), false);                // no made-up percentage of speed
  assert.equal(estimate([]).text, 'Não encontrei nada que valha a pena limpar agora.');
});

test('the IPC accepts only a short list of short strings', () => {
  assert.equal(isIds(['purge:abc']), true);
  assert.equal(isIds('purge:abc'), false);
  assert.equal(isIds([1]), false);
  assert.equal(isIds(new Array(201).fill('a')), false);
  assert.equal(isIds(['x'.repeat(65)]), false);   // an id is short
});

test('screen model: groups in order, default selection, exact confirmation lines, report text', async () => {
  const home = makeHome();
  write(home, 'Library/Caches/a/b.bin', 3 * 1048576, 10);
  write(home, 'Downloads/Old.dmg', 2 * 1048576, 60);
  const items = await scan(deps(home));
  assert.deepEqual(M.groupItems(items).map((g) => g.id).slice(0, 1), ['space']);
  const sel = M.defaultSelection(items);
  assert.equal(sel.size, 1);
  const trashId = idOf(items, 'Old.dmg');
  sel.add(trashId);
  const groups = M.confirmGroups(items, sel);
  assert.deepEqual(groups.map((g) => g.kind), ['purge', 'trash']);
  assert.equal(groups[0].effect, 'Apagar de vez (não vai para a Lixeira)');
  assert.equal(M.reportText({ freedBytes: 3 * 1048576, movedBytes: 0, results: [{ status: 'done' }, { status: 'skipped' }] }), '3 MB liberados agora · 1 de 2 itens feitos');
  assert.equal(M.selectable({ kind: 'tip' }), false);
});

test('apply and undo work with only what the IPC gives them (journal, trash): platform, home and the rest come from the defaults', async () => {
  const home = makeHome();
  const dmg = write(home, 'Downloads/Old.dmg', 3000, 60);
  const trashed = [];
  const real = require('../../../src/features/tuneup/scan');
  const seen = [];
  const item = { id: 'trash:x', kind: 'trash', label: 'Old.dmg', bytes: 3000, target: { path: dmg } };
  // what ipc.js passes: no platform, no home, no now
  const report = await apply(['trash:x'], { journalFile: path.join(home, 'j.json'), trashItem: async (p) => trashed.push(p), scan: async (d) => { seen.push(d); return [item]; } });
  assert.equal(typeof seen[0].home, 'string');
  assert.equal(typeof seen[0].platform, 'string');
  assert.ok(real.defaults().exec);
  assert.notEqual(report.results[0].status, 'error', report.results[0].note);
  assert.equal(report.results[0].note.includes('path'), false);
  assert.equal((await undo('nothing', { journalFile: path.join(home, 'j.json') })).ok, false);   // does not throw
});
