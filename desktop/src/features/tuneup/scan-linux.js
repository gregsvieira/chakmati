'use strict';
// Ubuntu and other Linux: ~/.cache, thumbnails, forgotten installers, folders of programs that are gone, autostart entries.
const nodePath = require('node:path');
const fsp = require('node:fs/promises');
const { skipNames } = require('./fsutil');
const { MIN_CACHE_AGE_DAYS, idFor, item, purgeItem, installerItems, leftoverItems, heavyProcessItems } = require('./scan-common');

const BROWSERS = ['google-chrome', 'chromium', 'mozilla', 'BraveSoftware', 'microsoft-edge'];

async function installedNames({ fs, home, binDirs }) {
  const names = new Set();
  const dirs = binDirs || ['/usr/share/applications', nodePath.join(home, '.local', 'share', 'applications'), '/usr/bin', '/usr/local/bin', '/snap/bin', '/var/lib/flatpak/app', nodePath.join(home, '.var', 'app'), nodePath.join(home, '.local', 'bin')];
  for (const dir of dirs) {
    try { for (const e of await fs.readdir(dir)) names.add(e); } catch { /* not there */ }
  }
  return names;
}

async function autostart({ fs, home }) {
  const dir = nodePath.join(home, '.config', 'autostart');
  let entries;
  try { entries = await fs.readdir(dir, { withFileTypes: true }); } catch { return []; }
  const out = [];
  for (const e of entries) {
    if (!e.isFile() || !e.name.endsWith('.desktop')) continue;
    const full = nodePath.join(dir, e.name);
    let text = '';
    try { text = await fs.readFile(full, 'utf8'); } catch { continue; }
    if (/^Hidden\s*=\s*true/mi.test(text)) continue;   // already off
    const name = (text.match(/^Name\s*=\s*(.+)$/m) || [])[1] || e.name.replace(/\.desktop$/, '');
    out.push(item({
      id: idFor('disable', full), kind: 'disable', group: 'startup', label: name.trim(), detail: 'Abre sozinho quando você entra no computador. Desativar vale a partir da próxima vez; dá para desfazer.',
      reversible: true, risk: 'medium', target: { type: 'desktop', path: full },
    }));
  }
  return out;
}

async function processes({ exec }) {
  let out;
  try { out = (await exec('ps', ['-eo', 'pid=,rss=,user=,comm='])).stdout; } catch { return []; }
  return out.split('\n').map((line) => line.trim().match(/^(\d+)\s+(\d+)\s+(\S+)\s+(.+)$/)).filter(Boolean)
    .map((m) => ({ pid: Number(m[1]), rssMb: Number(m[2]) / 1024, user: m[3], command: m[4], name: m[4], label: m[4] }));
}

async function scanLinux(deps) {
  const { home, fs = fsp, now } = deps;
  const items = [];
  const add = (x) => { if (x) items.push(x); };
  const cache = nodePath.join(home, '.cache');
  add(await purgeItem({ key: 'cache', label: 'Cache dos aplicativos', detail: '~/.cache: arquivos que os programas refazem sozinhos (só os parados há mais de 2 dias)', dir: cache, olderThanDays: MIN_CACHE_AGE_DAYS, defaultOn: true, skipTop: skipNames([...BROWSERS, 'chakmati', 'ollama']), fs, now }));
  for (const b of BROWSERS) {
    add(await purgeItem({ key: `browser:${b}`, label: `Cache do navegador ${b}`, detail: 'Só o cache: senhas, histórico e login ficam. Feche o navegador antes.', dir: nodePath.join(cache, b), olderThanDays: MIN_CACHE_AGE_DAYS, fs, now }));
  }
  add(await purgeItem({ key: 'npm', label: 'Cache do npm', detail: '~/.npm/_cacache: o npm baixa de novo quando precisar', dir: nodePath.join(home, '.npm', '_cacache'), fs, now }));
  add(await purgeItem({ key: 'trash', label: 'Esvaziar a Lixeira', detail: 'Apaga de vez o que está na Lixeira. Não dá para desfazer.', dir: nodePath.join(home, '.local', 'share', 'Trash'), note: 'Irreversível.', fs, now }));
  items.push(...await installerItems({ home, fs, now }));
  items.push(...await leftoverItems({ dirs: [nodePath.join(home, '.config'), nodePath.join(home, '.local', 'share')], installed: await installedNames({ fs, home, binDirs: deps.binDirs }), now, fs }));
  items.push(...await autostart({ fs, home }));
  items.push(...heavyProcessItems(await processes(deps), { selfPids: deps.selfPids || [], username: deps.username, now }));
  return items;
}

module.exports = { scanLinux };
