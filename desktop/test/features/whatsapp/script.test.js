const test = require('node:test');
const assert = require('node:assert/strict');
const { openwaScriptPath, canOpenWa } = require('../../../src/features/whatsapp/script');

const has = (...files) => (p) => files.includes(p);

test('installed app: the script that ships in the app resources', () => {
  const opts = { packaged: true, resourcesPath: '/Applications/Chakmati.app/Contents/Resources', repoRoot: null, platform: 'darwin' };
  assert.equal(openwaScriptPath(opts), '/Applications/Chakmati.app/Contents/Resources/scripts/openwa.sh');
});

test('development: the script in the checkout', () => {
  const opts = { packaged: false, resourcesPath: '/x', repoRoot: '/repo', platform: 'darwin' };
  assert.equal(openwaScriptPath(opts), '/repo/scripts/openwa.sh');
});

test('development without the checkout: no script', () => {
  assert.equal(openwaScriptPath({ packaged: false, resourcesPath: '/x', repoRoot: null, platform: 'darwin' }), null);
});

test('the button is offered when the script exists (installed app on a Mac)', () => {
  const opts = { packaged: true, resourcesPath: '/R', repoRoot: null, platform: 'darwin', exists: has('/R/scripts/openwa.sh') };
  assert.equal(canOpenWa(opts), true);
});

test('not offered when the script is missing from the install', () => {
  assert.equal(canOpenWa({ packaged: true, resourcesPath: '/R', repoRoot: null, platform: 'darwin', exists: () => false }), false);
});

test('not offered on Windows: the script is bash and drives macOS Chrome', () => {
  assert.equal(canOpenWa({ packaged: true, resourcesPath: 'C:\\R', repoRoot: null, platform: 'win32', exists: () => true }), false);
});
