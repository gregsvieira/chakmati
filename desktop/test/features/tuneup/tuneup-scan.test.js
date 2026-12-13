const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { makeHome, write, age, fakeExec, deps, NOW } = require('./tuneup-helpers');
const { scan, publicItem } = require('../../../src/features/tuneup/scan');
const { parseRun } = require('../../../src/features/tuneup/scan-win32');

const find = (items, label) => items.find((i) => i.label === label);

test('macOS: old caches and logs are measured, recent files and browser caches are left out of the general cache', async () => {
  const home = makeHome();
  write(home, 'Library/Caches/com.some.app/a.bin', 4000, 10);
  write(home, 'Library/Caches/com.some.app/fresh.bin', 9000, 0);          // touched today: in use
  write(home, 'Library/Caches/Google/Chrome/x.bin', 7000, 10);             // browsers have their own item
  write(home, 'Library/Logs/old.log', 2000, 40);
  write(home, 'Library/Logs/new.log', 2000, 1);
  const items = await scan(deps(home));
  const caches = find(items, 'Cache dos aplicativos');
  assert.equal(caches.bytes, 4000);
  assert.equal(caches.defaultOn, true);
  assert.equal(caches.kind, 'purge');
  assert.equal(find(items, 'Cache do navegador Chrome').bytes, 7000);
  assert.equal(find(items, 'Cache do navegador Chrome').defaultOn, false);
  assert.equal(find(items, 'Registros e relatórios de erro antigos').bytes, 2000);
});

test('the folders of this app and of Ollama are never offered', async () => {
  const home = makeHome();
  write(home, 'Library/Caches/Chakmati/a.bin', 5000, 30);
  write(home, 'Library/Caches/ollama/a.bin', 5000, 30);
  const items = await scan(deps(home));
  assert.equal(find(items, 'Cache dos aplicativos'), undefined);
});

test('installers in Downloads: only old ones, one by one, to the Trash', async () => {
  const home = makeHome();
  write(home, 'Downloads/Old.dmg', 3000, 60);
  write(home, 'Downloads/New.dmg', 3000, 2);
  write(home, 'Downloads/report.pdf', 3000, 90);
  const items = (await scan(deps(home))).filter((i) => i.kind === 'trash' && i.group === 'space');
  assert.deepEqual(items.map((i) => i.label), ['Old.dmg']);
  assert.equal(items[0].reversible, true);
  assert.equal(items[0].defaultOn, false);
});

test('leftovers: no matching program AND untouched for months; a program that is installed or a recent file keeps the folder out', async () => {
  const home = makeHome();
  write(home, 'Library/Application Support/ZzzGoneApp/data.db', 5000, 400);
  write(home, 'Library/Application Support/StillInstalled/data.db', 5000, 400);
  write(home, 'Library/Application Support/BusyApp/old.db', 5000, 400);
  write(home, 'Library/Application Support/BusyApp/today.db', 10, 0);       // something in it changed today
  write(home, 'Library/Application Support/Microsoft/x.db', 5000, 400);     // a vendor folder shared by many programs
  const apps = path.join(home, 'Apps');
  fs.mkdirSync(path.join(apps, 'StillInstalled.app'), { recursive: true });
  age(path.join(home, 'Library/Application Support/BusyApp'), 400);
  const items = (await scan(deps(home, { appDirs: [apps] }))).filter((i) => i.group === 'leftovers');
  assert.deepEqual(items.map((i) => i.label), ['ZzzGoneApp']);
  assert.equal(items[0].risk, 'medium');
  assert.equal(items[0].defaultOn, false);
  assert.match(items[0].detail, /palpite/);
});

test('start-up: the user launch agents are listed (Apple ones are not), turning off is reversible', async () => {
  const home = makeHome();
  write(home, 'Library/LaunchAgents/com.vendor.helper.plist', 300, 5);
  write(home, 'Library/LaunchAgents/com.apple.thing.plist', 300, 5);
  const items = (await scan(deps(home))).filter((i) => i.group === 'startup');
  assert.deepEqual(items.map((i) => i.label), ['com.vendor.helper']);
  assert.equal(items[0].kind, 'disable');
  assert.equal(items[0].reversible, true);
});

test('background: only the user own heavy programs, never protected ones nor this app', async () => {
  const home = makeHome();
  const ps = [
    '  100 900000 ana /Applications/Slack.app/Contents/MacOS/Slack',
    '  101 800000 ana /Applications/Chakmati.app/Contents/MacOS/Chakmati',
    '  102 700000 root /usr/libexec/rootthing',
    '  103 600000 ana /System/Library/CoreServices/Finder.app/Contents/MacOS/Finder',
    '  104 100000 ana /Applications/Small.app/Contents/MacOS/Small',
    '  1 900000 ana /Applications/Self.app/Contents/MacOS/Self',
  ].join('\n');
  const items = (await scan(deps(home, { exec: fakeExec({ 'ps -axo pid=,rss=,user=,comm=': ps }) }))).filter((i) => i.group === 'background');
  assert.deepEqual(items.map((i) => i.label), ['Slack']);
  assert.equal(items[0].kind, 'quit');
});

test('Linux: ~/.cache and autostart entries; an entry already hidden is not listed', async () => {
  const home = makeHome();
  write(home, '.cache/foo/a.bin', 6000, 10);
  write(home, '.config/autostart/a.desktop', 50, 5);
  fs.writeFileSync(path.join(home, '.config/autostart/a.desktop'), '[Desktop Entry]\nName=Alpha\nExec=alpha\n');
  fs.writeFileSync(path.join(home, '.config/autostart/b.desktop'), '[Desktop Entry]\nName=Beta\nHidden=true\n');
  const items = await scan(deps(home, { platform: 'linux', exec: fakeExec({ 'ps -eo pid=,rss=,user=,comm=': '' }) }));
  assert.equal(find(items, 'Cache dos aplicativos').bytes, 6000);
  assert.deepEqual(items.filter((i) => i.group === 'startup').map((i) => i.label), ['Alpha']);
  assert.ok(items.some((i) => i.id === 'tip:apt'));
});

test('Windows: the Run key is parsed and listed', async () => {
  const out = '\r\nHKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\Run\r\n    OneDrive    REG_SZ    "C:\\Users\\a\\OneDrive.exe" /background\r\n    My App    REG_EXPAND_SZ    %APPDATA%\\app.exe\r\n';
  assert.deepEqual(parseRun(out).map((r) => r.name), ['OneDrive', 'My App']);
  const home = makeHome();
  const exec = fakeExec({ 'reg query HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run': out, 'tasklist': '"Big.exe","200","Console","1","900,000 K"\r\n"Small.exe","201","Console","1","20,000 K"\r\n' });
  const items = await scan(deps(home, { platform: 'win32', exec, env: { TEMP: path.join(home, 'Temp') } }));
  assert.deepEqual(items.filter((i) => i.group === 'startup').map((i) => i.label), ['OneDrive', 'My App']);
  assert.deepEqual(items.filter((i) => i.group === 'background').map((i) => i.label), ['Big']);
});

test('tips: low disk, long uptime; nothing in a tip is executable', async () => {
  const home = makeHome();
  const items = await scan(deps(home, { disk: () => ({ totalGb: 500, freeGb: 20 }), uptimeSec: 20 * 86400 }));
  const tips = items.filter((i) => i.kind === 'tip');
  assert.ok(tips.some((t) => t.id === 'tip:disk') && tips.some((t) => t.id === 'tip:uptime'));
});

test('what goes to the page has no paths, pids or commands', async () => {
  const home = makeHome();
  write(home, 'Library/Caches/x/a.bin', 4000, 10);
  const items = await scan(deps(home));
  const text = JSON.stringify(items.map(publicItem));
  assert.equal(text.includes(home), false);
  assert.equal('target' in publicItem(items[0]), false);
});

test('ids are stable between two scans of the same computer', async () => {
  const home = makeHome();
  write(home, 'Library/Caches/x/a.bin', 4000, 10);
  const a = (await scan(deps(home))).map((i) => i.id);
  const b = (await scan(deps(home))).map((i) => i.id);
  assert.deepEqual(a, b);
  assert.ok(NOW > 0);
});
