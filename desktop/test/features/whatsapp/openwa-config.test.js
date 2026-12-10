const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

// The browser options OpenWA is started with (scripts/openwa.sh `config`, the first thing `start` does). Real runs of the script, in a temporary folder.
const SCRIPT = path.join(__dirname, '..', '..', '..', '..', 'scripts', 'openwa.sh');
const FLAG = '--disable-features=OmniboxEverywhere';
const runnable = process.platform !== 'win32' && spawnSync('python3', ['--version']).status === 0;

function withHome(fn) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'openwa-config-'));
  try { return fn(home, path.join(home, 'run', 'wa.config.json')); } finally { fs.rmSync(home, { recursive: true, force: true }); }
}
const config = (home) => spawnSync('bash', [SCRIPT, 'config'], { env: { ...process.env, CHAKMATI_OPENWA_HOME: home }, encoding: 'utf8' });
const read = (file) => JSON.parse(fs.readFileSync(file, 'utf8'));

test('a first start writes the window options and turns off the menu bar search icon of Chrome', { skip: !runnable }, () => {
  withHome((home, file) => {
    assert.equal(config(home).status, 0);
    const c = read(file);
    assert.deepEqual(c.chromiumArgs, ['--window-size=470,760', '--window-position=80,60', FLAG]);
    assert.equal(c.authTimeout, 900);
    assert.equal(c.qrTimeout, 900);
  });
});

test('an install made before keeps its options and gets the missing one', { skip: !runnable }, () => {
  withHome((home, file) => {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, JSON.stringify({ authTimeout: 900, qrTimeout: 900, custom: 'kept', chromiumArgs: ['--window-size=470,760', '--window-position=80,60'] }));
    assert.equal(config(home).status, 0);
    const c = read(file);
    assert.equal(c.custom, 'kept');
    assert.deepEqual(c.chromiumArgs, ['--window-size=470,760', '--window-position=80,60', FLAG]);
  });
});

test('running it again does not repeat the option', { skip: !runnable }, () => {
  withHome((home, file) => {
    config(home); config(home); config(home);
    assert.equal(read(file).chromiumArgs.filter((a) => a === FLAG).length, 1);
  });
});

test('a config that is not valid JSON is left exactly as it is, with a warning', { skip: !runnable }, () => {
  withHome((home, file) => {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, '{ not json');
    const out = config(home);
    assert.equal(out.status, 0);
    assert.match(out.stderr, /not valid JSON/);
    assert.equal(fs.readFileSync(file, 'utf8'), '{ not json');
  });
});

test('start goes through the same function, so a restart is enough for an old install', () => {
  const sh = fs.readFileSync(SCRIPT, 'utf8').replace(/\r\n/g, '\n');   // a Windows checkout has CRLF
  assert.match(sh, /run_cmd\(\) \{[\s\S]*?\n  ensure_config\n/);
  assert.doesNotMatch(sh, /\[ -f wa\.config\.json \] \|\| printf/);   // the old "only when the file is missing" write is gone
});
