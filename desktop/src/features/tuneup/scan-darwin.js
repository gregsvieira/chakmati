'use strict';
// macOS: caches, logs, forgotten installers, folders of programs that are gone, and the user's launch agents.
const nodePath = require('node:path');
const fsp = require('node:fs/promises');
const { skipNames } = require('./fsutil');
const { MIN_CACHE_AGE_DAYS, MIN_LOG_AGE_DAYS, idFor, item, purgeItem, installerItems, leftoverItems, heavyProcessItems } = require('./scan-common');

const BROWSER_CACHES = [['Google', 'Chrome'], ['Google', 'Chrome Canary'], ['Firefox'], ['com.apple.Safari'], ['Microsoft Edge'], ['BraveSoftware'], ['company.thebrowser.Browser']];
const BROWSER_NAMES = ['Google', 'Firefox', 'com.apple.Safari', 'Microsoft Edge', 'BraveSoftware', 'company.thebrowser.Browser'];

async function installedApps({ fs, home, appDirs }) {
  const names = new Set();
  for (const dir of appDirs || ['/Applications', '/Applications/Utilities', nodePath.join(home, 'Applications'), '/System/Applications']) {
    try { for (const e of await fs.readdir(dir)) names.add(e); } catch { /* not there */ }
  }
  return names;
}

async function launchAgents({ fs, home }) {
  const dir = nodePath.join(home, 'Library', 'LaunchAgents');
  let entries;
  try { entries = await fs.readdir(dir, { withFileTypes: true }); } catch { return []; }
  return entries.filter((e) => e.isFile() && e.name.endsWith('.plist') && !e.name.startsWith('com.apple.')).map((e) => item({
    id: idFor('disable', nodePath.join(dir, e.name)), kind: 'disable', group: 'startup', label: e.name.replace(/\.plist$/, ''),
    detail: 'Abre sozinho quando você entra no Mac. Desativar vale a partir da próxima vez; dá para desfazer.', reversible: true, risk: 'medium',
    target: { type: 'plist', path: nodePath.join(dir, e.name) },
  }));
}

async function processes({ exec }) {
  let out;
  try { out = (await exec('ps', ['-axo', 'pid=,rss=,user=,comm='])).stdout; } catch { return []; }
  return out.split('\n').map((line) => line.trim().match(/^(\d+)\s+(\d+)\s+(\S+)\s+(.+)$/)).filter(Boolean).map((m) => {
    const command = m[4];
    const app = command.match(/\/([^/]+)\.app\/Contents\/MacOS\//);
    return { pid: Number(m[1]), rssMb: Number(m[2]) / 1024, user: m[3], command, name: app ? app[1] : nodePath.basename(command), label: app ? app[1] : nodePath.basename(command), app: app ? app[1] : '' };
  });
}

async function scanDarwin(deps) {
  const { home, fs = fsp, now } = deps;
  const lib = (...p) => nodePath.join(home, 'Library', ...p);
  const items = [];
  const add = (x) => { if (x) items.push(x); };
  add(await purgeItem({ key: 'caches', label: 'Cache dos aplicativos', detail: '~/Library/Caches: arquivos que os programas refazem sozinhos (só os parados há mais de 2 dias)', dir: lib('Caches'), olderThanDays: MIN_CACHE_AGE_DAYS, defaultOn: true, skipTop: skipNames([...BROWSER_NAMES, 'chakmati', 'ollama']), fs, now }));
  for (const parts of BROWSER_CACHES) {
    add(await purgeItem({ key: `browser:${parts.join('/')}`, label: `Cache do navegador ${parts[parts.length - 1]}`, detail: 'Só o cache (páginas e imagens guardadas): senhas, histórico e login ficam. Feche o navegador antes.', dir: lib('Caches', ...parts), olderThanDays: MIN_CACHE_AGE_DAYS, fs, now }));
  }
  add(await purgeItem({ key: 'logs', label: 'Registros e relatórios de erro antigos', detail: '~/Library/Logs com mais de 30 dias', dir: lib('Logs'), olderThanDays: MIN_LOG_AGE_DAYS, defaultOn: true, fs, now }));
  add(await purgeItem({ key: 'npm', label: 'Cache do npm', detail: '~/.npm/_cacache: o npm baixa de novo quando precisar', dir: nodePath.join(home, '.npm', '_cacache'), fs, now }));
  add(await purgeItem({ key: 'trash', label: 'Esvaziar a Lixeira', detail: 'Apaga de vez o que está na Lixeira. Não dá para desfazer.', dir: nodePath.join(home, '.Trash'), note: 'Irreversível.', fs, now }));
  items.push(...await installerItems({ home, fs, now }));
  const installed = await installedApps({ fs, home, appDirs: deps.appDirs });
  items.push(...await leftoverItems({ dirs: [lib('Application Support'), lib('Saved Application State')], installed, now, fs }));
  items.push(...await launchAgents({ fs, home }));
  items.push(...heavyProcessItems(await processes(deps), { selfPids: deps.selfPids || [], username: deps.username, now }));
  return items;
}

module.exports = { scanDarwin };
