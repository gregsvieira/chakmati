'use strict';
// A fake home on disk (a real temporary folder, so the code under test uses the real file system) and a fake command runner.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const DAY = 24 * 3600 * 1000;
const NOW = Date.UTC(2026, 11, 10, 12);

function makeHome() { return fs.mkdtempSync(path.join(os.tmpdir(), 'tuneup-')); }

// write(home, 'Library/Caches/x/a.bin', 5000, ageDays)
function write(home, rel, size = 1000, ageDays = 10) {
  const full = path.join(home, rel);
  fs.mkdirSync(path.dirname(full), { recursive: true });
  fs.writeFileSync(full, Buffer.alloc(size, 1));
  const t = new Date(NOW - ageDays * DAY);
  fs.utimesSync(full, t, t);
  // the folders it sits in get the same age (a folder made just now would look recently used)
  for (let d = path.dirname(full); d !== home && d.startsWith(home); d = path.dirname(d)) if (fs.statSync(d).mtimeMs > t.getTime()) fs.utimesSync(d, t, t);
  return full;
}

function age(p, ageDays) { const t = new Date(NOW - ageDays * DAY); fs.utimesSync(p, t, t); }

// exec(file, args) answers from a table of "file arg arg" -> stdout; every call is recorded
function fakeExec(table = {}) {
  const calls = [];
  const exec = async (file, args) => {
    calls.push([file, ...args]);
    const key = [file, ...args].join(' ');
    const hit = Object.keys(table).find((k) => key === k || key.startsWith(k));
    if (hit === undefined) throw new Error(`no answer for ${key}`);
    return { stdout: table[hit] };
  };
  exec.calls = calls;
  return exec;
}

const deps = (home, over = {}) => ({
  platform: 'darwin', home, env: {}, fs: require('node:fs/promises'), exec: fakeExec(), now: NOW, username: 'ana', selfPids: [1], uptimeSec: 3600,
  disk: () => ({ totalGb: 500, freeGb: 300 }), appDirs: [], binDirs: [], ramGb: 16,
  appsDir: path.join(home, 'NoApplications'), sysBlock: path.join(home, 'no-sys'), procMeminfo: path.join(home, 'no-meminfo'), ...over,
});

module.exports = { DAY, NOW, makeHome, write, age, fakeExec, deps };
