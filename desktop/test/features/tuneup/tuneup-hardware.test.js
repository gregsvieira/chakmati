const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { makeHome, write, age, fakeExec, deps, NOW, DAY } = require('./tuneup-helpers');
const { scan } = require('../../../src/features/tuneup/scan');
const { apply, undo, undoable } = require('../../../src/features/tuneup/apply');
const { diskKind, swapUsedGb, diagnose } = require('../../../src/features/tuneup/diagnose');
const { parseCsvApps, OPEN_TARGETS } = require('../../../src/features/tuneup/apps');
const effects = require('../../../src/features/tuneup/effects');
const { estimate } = require('../../../src/features/tuneup/estimate');
const M = require('../../../src/features/tuneup/model');

const idOf = (items, label) => items.find((i) => i.label === label).id;
const journalDeps = (home, over = {}) => deps(home, { journalFile: path.join(home, 'journal.json'), trashItem: async () => {}, ...over });

// A computer's settings as a small state machine: `defaults`, `reg` and `gsettings` read what was written, so the read-back check is real.
function settingsExec(initial = {}, { blocked = [] } = {}) {
  const store = { ...initial };
  const calls = [];
  const exec = async (file, args) => {
    calls.push([file, ...args]);
    if (file === 'defaults') {
      const k = `${args[1]} ${args[2]}`;
      if (args[0] === 'read') { if (!(k in store)) throw new Error('missing'); return { stdout: `${store[k]}\n` }; }
      if (args[0] === 'write') { if (!blocked.includes(args[2])) store[k] = args[4] === 'true' ? '1' : '0'; return { stdout: '' }; }
      if (args[0] === 'delete') { delete store[k]; return { stdout: '' }; }
    }
    if (file === 'gsettings') {
      const k = `${args[1]} ${args[2]}`;
      if (args[0] === 'get') { if (!(k in store)) throw new Error('no schema'); return { stdout: `${store[k]}\n` }; }
      if (args[0] === 'set') { store[k] = args[3]; return { stdout: '' }; }
    }
    if (file === 'reg') {
      const k = `${args[1]}|${args[3]}`;
      if (args[0] === 'query') { if (!(k in store)) throw new Error('missing'); const [type, data] = store[k]; return { stdout: `\r\n${args[1]}\r\n    ${args[3]}    ${type}    ${data}\r\n` }; }
      if (args[0] === 'add') { store[k] = [args[5], args[7]]; return { stdout: '' }; }
      if (args[0] === 'delete') { delete store[k]; return { stdout: '' }; }
    }
    return { stdout: '' };
  };
  exec.calls = calls; exec.store = store;
  return exec;
}

test('macOS effects: listed while on, turned off with a read-back, and undone to the previous value', async () => {
  const home = makeHome();
  const exec = settingsExec({ 'NSGlobalDomain NSAutomaticWindowAnimationsEnabled': '1' });
  const d = journalDeps(home, { exec });
  const items = (await scan(d)).filter((i) => i.group === 'effects');
  assert.deepEqual(items.map((i) => i.label), ['Reduzir movimento do sistema', 'Reduzir transparência', 'Sem animação ao abrir e fechar janelas']);
  const report = await apply([idOf(items, 'Sem animação ao abrir e fechar janelas')], d);
  assert.equal(report.results[0].status, 'done');
  assert.equal(exec.store['NSGlobalDomain NSAutomaticWindowAnimationsEnabled'], '0');
  assert.equal((await scan(d)).some((i) => i.label === 'Sem animação ao abrir e fechar janelas'), false);   // already off: not offered again
  const [entry] = await undoable(d);
  assert.equal((await undo(entry.id, d)).ok, true);
  assert.equal(exec.store['NSGlobalDomain NSAutomaticWindowAnimationsEnabled'], '1');
});

test('macOS effects: when the system does not keep the change, it says so and nothing is journaled', async () => {
  const home = makeHome();
  const exec = settingsExec({}, { blocked: ['reduceTransparency'] });
  const d = journalDeps(home, { exec });
  const id = idOf(await scan(d), 'Reduzir transparência');
  const report = await apply([id], d);
  assert.equal(report.results[0].status, 'skipped');
  assert.match(report.results[0].note, /Acessibilidade/);
  assert.deepEqual(await undoable(d), []);
});

test('Windows effects: registry values are written with a fixed command, hex values are read, undo restores the old value or removes the key', async () => {
  const home = makeHome();
  const P = 'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize';
  const exec = settingsExec({ [`${P}|EnableTransparency`]: ['REG_DWORD', '0x1'] });
  const d = journalDeps(home, { platform: 'win32', exec, env: { TEMP: path.join(home, 'T'), SystemDrive: path.join(home, 'C') } });
  const items = (await scan(d)).filter((i) => i.group === 'effects');
  assert.equal(items.length, 3);
  const report = await apply(items.map((i) => i.id), d);
  assert.deepEqual(report.results.map((r) => r.status), ['done', 'done', 'done']);
  assert.deepEqual(exec.calls.find((c) => c[0] === 'reg' && c[1] === 'add' && c[2] === P), ['reg', 'add', P, '/v', 'EnableTransparency', '/t', 'REG_DWORD', '/d', '0', '/f']);
  for (const e of await undoable(d)) await undo(e.id, d);
  assert.deepEqual(exec.store[`${P}|EnableTransparency`], ['REG_DWORD', '1']);                  // back to what it was
  assert.equal(`HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\Advanced|TaskbarAnimations` in exec.store, false);   // it did not exist before: removed again
});

test('Linux effects: only where GNOME answers', async () => {
  const home = makeHome();
  const none = await effects.list({ platform: 'linux', exec: settingsExec() });
  assert.deepEqual(none, []);
  const exec = settingsExec({ 'org.gnome.desktop.interface enable-animations': 'true' });
  const d = journalDeps(home, { platform: 'linux', exec });
  const items = (await scan(d)).filter((i) => i.group === 'effects');
  assert.equal(items.length, 1);
  await apply([items[0].id], d);
  assert.equal(exec.store['org.gnome.desktop.interface enable-animations'], 'false');
});

test('a forged setting id from the page does nothing: the definition comes from a fixed table', async () => {
  const home = makeHome();
  const exec = settingsExec();
  const forged = { id: 'setting:x', kind: 'setting', label: 'x', target: { def: '../../etc; rm -rf /' } };
  const report = await apply(['setting:x'], { ...journalDeps(home, { exec }), scan: async () => [forged] });
  assert.equal(report.results[0].status, 'skipped');
  assert.deepEqual(exec.calls.filter((c) => c[0] !== 'defaults' || c[1] === 'write'), []);
});

test('diagnosis: HD on macOS, SSD on Linux, HD on Windows; memory and swap', async () => {
  const mac = (solid) => fakeExec({ 'diskutil info /': `   Device Node: /dev/disk1\n   Solid State:              ${solid}\n` });
  assert.equal(await diskKind({ platform: 'darwin', exec: mac('No') }), 'hdd');
  assert.equal(await diskKind({ platform: 'darwin', exec: mac('Yes') }), 'ssd');
  assert.equal(await diskKind({ platform: 'win32', exec: fakeExec({ powershell: 'SSD\r\nHDD\r\n' }) }), 'hdd');
  const sys = makeHome();
  for (const [n, v] of [['sda', '1'], ['loop0', '1'], ['nvme0n1', '0']]) { fs.mkdirSync(path.join(sys, n, 'queue'), { recursive: true }); fs.writeFileSync(path.join(sys, n, 'queue', 'rotational'), v); }
  assert.equal(await diskKind({ platform: 'linux', exec: fakeExec(), fs: require('node:fs/promises'), sysBlock: sys }), 'hdd');
  fs.writeFileSync(path.join(sys, 'sda', 'queue', 'rotational'), '0');
  assert.equal(await diskKind({ platform: 'linux', exec: fakeExec(), fs: require('node:fs/promises'), sysBlock: sys }), 'ssd');
  assert.equal(await swapUsedGb({ platform: 'darwin', exec: fakeExec({ 'sysctl -n vm.swapusage': 'total = 5120.00M  used = 3687.25M  free = 1432.75M  (encrypted)' }) }) > 3.5, true);
  const meminfo = path.join(sys, 'meminfo');
  fs.writeFileSync(meminfo, 'SwapTotal:  4194304 kB\nSwapFree:   1048576 kB\n');
  assert.equal(await swapUsedGb({ platform: 'linux', exec: fakeExec(), fs: require('node:fs/promises'), procMeminfo: meminfo }), 3);
});

test('diagnosis items: an HD, little memory and swap in use are said plainly; a healthy computer gets none', async () => {
  const home = makeHome();
  const slow = await diagnose(deps(home, { ramGb: 3.7, exec: fakeExec({ 'diskutil info /': 'Solid State: No', 'sysctl -n vm.swapusage': 'total = 4096.00M  used = 2048.00M  free = 2048.00M' }) }));
  assert.deepEqual(slow.items.map((i) => i.id), ['tip:hdd', 'tip:ram', 'tip:memory']);
  assert.equal(slow.lowEnd, true);
  const fine = await diagnose(deps(home, { ramGb: 16, exec: fakeExec({ 'diskutil info /': 'Solid State: Yes', 'sysctl -n vm.swapusage': 'total = 1024.00M  used = 10.00M  free = 1014.00M' }) }));
  assert.deepEqual(fine.items, []);
  assert.equal(fine.lowEnd, false);
});

test('macOS apps: the free Apple apps and the big ones not opened for months go to the Trash, with their size; recent ones stay', async () => {
  const home = makeHome();
  const apps = path.join(home, 'Applications');
  write(home, 'Applications/GarageBand.app/Contents/big.bin', 5000, 10);
  write(home, 'Applications/OldBig.app/Contents/big.bin', 120 * 1048576, 10);
  write(home, 'Applications/RecentBig.app/Contents/big.bin', 120 * 1048576, 10);
  write(home, 'Applications/OldSmall.app/Contents/small.bin', 5000, 10);
  const exec = fakeExec({
    [`mdls -name kMDItemLastUsedDate -raw ${path.join(apps, 'OldBig.app')}`]: '2024-01-02 10:00:00 +0000',
    [`mdls -name kMDItemLastUsedDate -raw ${path.join(apps, 'RecentBig.app')}`]: new Date(NOW - 3 * DAY).toISOString().replace('T', ' ').replace(/\.\d+Z/, ' +0000'),
    [`mdls -name kMDItemLastUsedDate -raw ${path.join(apps, 'OldSmall.app')}`]: '2024-01-02 10:00:00 +0000',
  });
  const d = journalDeps(home, { exec, appsDir: apps, env: { APPLICATIONS_DIR: apps } });
  const items = (await scan(d)).filter((i) => i.group === 'apps');
  assert.deepEqual(items.map((i) => i.label).sort(), ['GarageBand', 'OldBig']);
  assert.equal(items.find((i) => i.label === 'OldBig').reversible, true);
  const trashed = [];
  const report = await apply(items.map((i) => i.id), { ...d, trashItem: async (p) => trashed.push(p) });
  assert.deepEqual(report.results.map((r) => r.status), ['done', 'done']);
  assert.deepEqual(trashed.map((p) => path.basename(p)).sort(), ['GarageBand.app', 'OldBig.app']);
});

test('Windows apps: the biggest installed programs are listed as information, and the way out is the system screen, never a script', async () => {
  assert.deepEqual(parseCsvApps('"DisplayName","EstimatedSize"\r\n"Big App","2097152"\r\n"Tiny","0"\r\n'), [{ name: 'Big App', bytes: 2097152 * 1024 }]);
  const home = makeHome();
  const csv = '"DisplayName","EstimatedSize"\r\n"Big App","2097152"\r\n"Other","524288"\r\n';
  const opened = [];
  const d = journalDeps(home, { platform: 'win32', env: { TEMP: path.join(home, 'T'), SystemDrive: path.join(home, 'C') }, exec: fakeExec({ powershell: csv, 'reg query': '', tasklist: '' }), openExternal: async (u) => opened.push(u) });
  const items = await scan(d);
  const apps = items.filter((i) => i.group === 'apps');
  assert.deepEqual(apps.map((i) => i.kind), ['tip', 'tip', 'open']);
  assert.match(apps[0].detail, /2,1 GB|2,0 GB/);
  await apply([apps[2].id], { ...d, scan: async () => items });
  assert.deepEqual(opened, ['ms-settings:appsfeatures']);
});

test('Windows system cache: Windows.old and hibernation are explained with their size; the open button goes to Storage Sense', async () => {
  const home = makeHome();
  const drive = path.join(home, 'C');
  write(home, 'C/Windows.old/Windows/a.bin', 3 * 1048576, 20);
  write(home, 'C/hiberfil.sys', 6 * 1048576, 1);
  const d = journalDeps(home, { platform: 'win32', env: { TEMP: path.join(home, 'T'), SystemDrive: drive }, exec: fakeExec({ powershell: '', 'reg query': '', tasklist: '' }), openExternal: async () => {} });
  const items = (await scan(d)).filter((i) => i.group === 'space');
  assert.ok(items.some((i) => i.id === 'tip:windows-old' && /3 MB/.test(i.label)));
  assert.ok(items.some((i) => i.id === 'tip:hiberfil' && /powercfg \/hibernate off/.test(i.detail)));
  assert.ok(items.some((i) => i.kind === 'open' && /Armazenamento/.test(i.label)));
  assert.equal(items.some((i) => i.kind === 'purge' && /Windows\.old/.test(i.label)), false);   // nothing here is deleted by the app
});

test('the screen to open comes from a fixed table; an unknown one, or one for another system, is refused', async () => {
  const home = makeHome();
  const opened = [];
  const d = journalDeps(home, { platform: 'darwin', openExternal: async (u) => opened.push(u) });
  const forged = [{ id: 'open:a', kind: 'open', label: 'a', target: { open: 'win-apps' } }, { id: 'open:b', kind: 'open', label: 'b', target: { open: 'https://evil.example' } }];
  const report = await apply(['open:a', 'open:b'], { ...d, scan: async () => forged });
  assert.deepEqual(report.results.map((r) => r.status), ['skipped', 'skipped']);
  assert.deepEqual(opened, []);
  assert.deepEqual(Object.values(OPEN_TARGETS).map((t) => t.url), ['ms-settings:appsfeatures', 'ms-settings:storagesense']);
});

test('Linux: Snap is flagged only on a weak computer, the biggest packages are listed with the command to run yourself', async () => {
  const home = makeHome();
  const dpkg = '2048\tbig-pkg\n10\tsmall\n';
  const mk = (ramGb) => deps(home, { platform: 'linux', ramGb, exec: fakeExec({ 'snap list': 'Name Version\nfoo 1', 'dpkg-query': dpkg, 'ps -eo': '' }) });
  const weak = (await scan(mk(3.7))).filter((i) => i.group === 'apps').map((i) => i.id);
  assert.deepEqual(weak, ['tip:snap', 'tip:big-packages']);
  const strong = (await scan(mk(16))).filter((i) => i.group === 'apps').map((i) => i.id);
  assert.deepEqual(strong, ['tip:big-packages']);
});

test('the estimate counts the effects, the screen groups put the diagnosis first, and the confirmation names each effect', async () => {
  const items = [{ id: 's1', kind: 'setting', group: 'effects', label: 'a' }, { id: 't1', kind: 'tip', group: 'diagnosis', label: 'b' }, { id: 'o1', kind: 'open', group: 'apps', label: 'c' }];
  assert.match(estimate(items).text, /1 efeitos visuais que dá para desligar/);
  assert.deepEqual(M.groupItems(items).map((g) => g.id), ['diagnosis', 'effects', 'apps']);
  const sel = new Set(['s1', 'o1']);
  assert.deepEqual(M.confirmGroups(items, sel).map((g) => g.kind), ['setting', 'open']);
});

test('swap in use is not a alarm by itself: with plenty of memory free it is explained as old leftovers; when memory is tight it names who uses it', async () => {
  const home = makeHome();
  const swap = 'total = 5120.00M  used = 4578.50M  free = 541.50M  (encrypted)';
  const ps = '  800000 /Applications/Big.app/Contents/MacOS/Big\n  500000 /Applications/Big.app/Contents/Helpers/Big Helper\n  300000 /usr/bin/other\n  10000 /bin/x\n';
  const calm = await diagnose(deps(home, { ramGb: 24, exec: fakeExec({ 'diskutil info /': 'Solid State: Yes', 'sysctl -n vm.swapusage': swap, memory_pressure: 'System-wide memory free percentage: 35%', 'ps -axo': ps }) }));
  assert.deepEqual(calm.items.map((i) => i.id), ['tip:swap-old']);
  assert.match(calm.items[0].detail, /não é a causa de lentidão|Não é a causa/);
  assert.match(calm.items[0].detail, /35%/);
  const tight = await diagnose(deps(home, { ramGb: 24, exec: fakeExec({ 'diskutil info /': 'Solid State: Yes', 'sysctl -n vm.swapusage': swap, memory_pressure: 'System-wide memory free percentage: 8%', 'ps -axo': ps }) }));
  assert.deepEqual(tight.items.map((i) => i.id), ['tip:memory']);
  assert.match(tight.items[0].detail, /Big \(1270 MB\), other \(293 MB\), x \(10 MB\)/);
});
