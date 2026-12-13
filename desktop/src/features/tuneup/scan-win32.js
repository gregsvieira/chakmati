'use strict';
// Windows: temporary files, crash dumps, browser caches, forgotten installers, folders of programs that are gone, the user's Run entries.
const nodePath = require('node:path');
const fsp = require('node:fs/promises');
const { MIN_CACHE_AGE_DAYS, MIN_LOG_AGE_DAYS, idFor, item, purgeItem, installerItems, leftoverItems, heavyProcessItems } = require('./scan-common');

const RUN_KEY = 'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run';

// reg query output: "    Name    REG_SZ    C:\path\app.exe"
function parseRun(stdout) {
  const rows = [];
  for (const line of String(stdout).split(/\r?\n/)) {
    const m = line.match(/^\s+(.+?)\s{2,}(REG_SZ|REG_EXPAND_SZ)\s{2,}(.*)$/);
    if (m) rows.push({ name: m[1], type: m[2], data: m[3] });
  }
  return rows;
}

async function installedNames({ exec, fs }) {
  const names = new Set();
  for (const key of ['HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall', 'HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall', 'HKLM\\Software\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall']) {
    try {
      const out = (await exec('reg', ['query', key, '/s', '/v', 'DisplayName'])).stdout;
      for (const m of out.matchAll(/DisplayName\s+REG_SZ\s+(.+)/g)) names.add(m[1].trim());
    } catch { /* key not there */ }
  }
  for (const dir of ['C:\\Program Files', 'C:\\Program Files (x86)']) {
    try { for (const e of await fs.readdir(dir)) names.add(e); } catch { /* not there */ }
  }
  return names;
}

async function runEntries({ exec }) {
  let out;
  try { out = (await exec('reg', ['query', RUN_KEY])).stdout; } catch { return []; }
  return parseRun(out).map((r) => item({
    id: idFor('disable', `${RUN_KEY}\\${r.name}`), kind: 'disable', group: 'startup', label: r.name,
    detail: `Abre sozinho quando você entra no Windows (${r.data.slice(0, 80)}). Desativar vale a partir da próxima vez; dá para desfazer.`, reversible: true, risk: 'medium',
    target: { type: 'reg', key: RUN_KEY, name: r.name, regType: r.type, data: r.data },
  }));
}

async function processes({ exec, username }) {
  let out;
  try { out = (await exec('tasklist', ['/FO', 'CSV', '/NH', ...(username ? ['/FI', `USERNAME eq ${username}`] : [])])).stdout; } catch { return []; }
  const rows = [];
  for (const line of String(out).split(/\r?\n/)) {
    const m = line.match(/^"([^"]+)","(\d+)","[^"]*","[^"]*","([\d.,\s]+) K"/);
    if (m) rows.push({ pid: Number(m[2]), rssMb: Number(m[3].replace(/[^\d]/g, '')) / 1024, user: '', command: m[1], name: m[1], label: m[1].replace(/\.exe$/i, '') });
  }
  return rows;
}

async function scanWin32(deps) {
  const { home, env = {}, fs = fsp, now } = deps;
  const local = env.LOCALAPPDATA || nodePath.join(home, 'AppData', 'Local');
  const roaming = env.APPDATA || nodePath.join(home, 'AppData', 'Roaming');
  const items = [];
  const add = (x) => { if (x) items.push(x); };
  add(await purgeItem({ key: 'temp', label: 'Arquivos temporários', detail: 'Pasta Temp do seu usuário (só os parados há mais de 2 dias)', dir: env.TEMP || nodePath.join(local, 'Temp'), olderThanDays: MIN_CACHE_AGE_DAYS, defaultOn: true, fs, now }));
  add(await purgeItem({ key: 'dumps', label: 'Relatórios de falha antigos', detail: 'CrashDumps com mais de 30 dias', dir: nodePath.join(local, 'CrashDumps'), olderThanDays: MIN_LOG_AGE_DAYS, defaultOn: true, fs, now }));
  add(await purgeItem({ key: 'chrome', label: 'Cache do Chrome', detail: 'Só o cache: senhas, histórico e login ficam. Feche o navegador antes.', dir: nodePath.join(local, 'Google', 'Chrome', 'User Data', 'Default', 'Cache'), olderThanDays: MIN_CACHE_AGE_DAYS, fs, now }));
  add(await purgeItem({ key: 'edge', label: 'Cache do Edge', detail: 'Só o cache: senhas, histórico e login ficam. Feche o navegador antes.', dir: nodePath.join(local, 'Microsoft', 'Edge', 'User Data', 'Default', 'Cache'), olderThanDays: MIN_CACHE_AGE_DAYS, fs, now }));
  add(await purgeItem({ key: 'npm', label: 'Cache do npm', detail: 'O npm baixa de novo quando precisar', dir: nodePath.join(home, '.npm', '_cacache'), fs, now }));
  items.push(...await installerItems({ home, fs, now }));
  items.push(...await leftoverItems({ dirs: [roaming, local], installed: await installedNames({ exec: deps.exec, fs }), now, fs }));
  items.push(...await runEntries(deps));
  items.push(...heavyProcessItems(await processes(deps), { selfPids: deps.selfPids || [], username: '', now }));
  return items;
}

module.exports = { scanWin32, parseRun };
