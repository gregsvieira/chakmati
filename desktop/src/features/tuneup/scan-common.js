'use strict';
// The parts of the scan that are the same on every system. A scan only READS: nothing here changes the computer.
const nodePath = require('node:path');
const nodeCrypto = require('node:crypto');
const fsp = require('node:fs/promises');
const { DAY, dirStats, lstatOrNull } = require('./fsutil');
const { INSTALLER_EXT, isProtectedProcess } = require('./guards');

const MIN_CACHE_AGE_DAYS = 2;     // a cache touched in the last two days is in use
const MIN_LOG_AGE_DAYS = 30;
const MIN_INSTALLER_AGE_DAYS = 30;
const MIN_IDLE_DAYS = 180;        // a folder of a "program that is gone" must also have been untouched this long (every file in it, not only the folder)
// Folders that belong to the system or to a vendor shared by many programs: never offered, whatever their age.
const SHARED = /^(microsoft|google|adobe|apple|icloud|clouddocs|syncservices|addressbook|mobilesync|knowledge|callhistory\w*|cef|default\.store|networkserviceproxy|audioanalyticsd|animoji|crashreporter|mobiledevice|com\.apple\..*|group containers|containers|fileprovider|pkd|dock|quicklook|siri|homebrew|mozilla|firefox|chrome|code|cursor|jetbrains|slack|zoom\.us|discord|spotify|steam|docker|orbstack|node|npm|python|pip|diskimages|icdd|sesstorage)$/i;
const HEAVY_PROCESS_MB = 500;
const OWN = /chakmati|ollama/i;   // this app's own folders are never offered

const idFor = (kind, key) => `${kind}:${nodeCrypto.createHash('sha1').update(String(key)).digest('hex').slice(0, 12)}`;
const norm = (s) => String(s).toLowerCase().replace(/\.(app|desktop|exe)$/i, '').replace(/[^a-z0-9]/g, '');

function item(over) {
  return { risk: 'low', reversible: false, defaultOn: false, bytes: null, count: null, note: '', ...over };
}

// A folder of regenerable files that is cleaned in place (the files go for real: moving them to the Trash would not free the space).
async function purgeItem({ key, group = 'space', label, detail, dir, olderThanDays = 0, defaultOn = false, skipTop = () => false, note = '', fs = fsp, now }) {
  const st = await lstatOrNull(fs, dir);
  if (!st || !st.isDirectory() || st.isSymbolicLink()) return null;
  const { bytes, files, partial } = await dirStats(dir, { fs, now, olderThanDays, skipTop });
  if (!bytes) return null;
  return item({ id: idFor('purge', key), kind: 'purge', group, label, detail, bytes, count: files, defaultOn, note: note + (partial ? ' (medido só em parte: a pasta é enorme)' : ''), target: { path: dir, olderThanDays, skipTop: skipTop.names || [] } });
}

// Installers left in Downloads (a program that is already installed does not need them): one item each, to the Trash.
async function installerItems({ home, fs = fsp, now }) {
  const dir = nodePath.join(home, 'Downloads');
  let entries;
  try { entries = await fs.readdir(dir, { withFileTypes: true }); } catch { return []; }
  const out = [];
  for (const e of entries) {
    if (!e.isFile() || !INSTALLER_EXT.has(nodePath.extname(e.name).toLowerCase())) continue;
    const full = nodePath.join(dir, e.name);
    const st = await lstatOrNull(fs, full);
    if (!st || !st.isFile() || now - st.mtimeMs < MIN_INSTALLER_AGE_DAYS * DAY) continue;
    out.push(item({
      id: idFor('trash', full), kind: 'trash', group: 'space', label: e.name, detail: `Instalador em Downloads, parado há ${Math.floor((now - st.mtimeMs) / DAY)} dias`,
      bytes: st.size, count: 1, reversible: true, target: { path: full },
    }));
  }
  return out.sort((a, b) => b.bytes - a.bytes);
}

// Folders of programs that look gone: no installed program has that name AND nothing touched the folder for MIN_IDLE_DAYS.
// A guess, not a fact: they go to the Trash, one by one, never ticked by default.
async function leftoverItems({ dirs, installed, now, fs = fsp, label = 'Sobra de programa' }) {
  const known = [...installed].map(norm).filter((n) => n.length >= 3);
  const out = [];
  for (const dir of dirs) {
    let entries;
    try { entries = await fs.readdir(dir, { withFileTypes: true }); } catch { continue; }
    for (const e of entries) {
      if (e.isSymbolicLink() || e.name.startsWith('.') || OWN.test(e.name) || SHARED.test(e.name.replace(/\.(plist|savedState)$/i, ''))) continue;
      const n = norm(e.name.replace(/\.(plist|savedState)$/i, ''));
      if (n.length < 3 || known.some((k) => k === n || k.includes(n) || n.includes(k))) continue;
      const full = nodePath.join(dir, e.name);
      const st = await lstatOrNull(fs, full);
      if (!st || now - st.mtimeMs < MIN_IDLE_DAYS * DAY) continue;
      const stats = st.isDirectory() ? await dirStats(full, { fs, now }) : { bytes: st.size, newestMs: st.mtimeMs };
      const bytes = stats.bytes;
      if (!bytes || now - Math.max(st.mtimeMs, stats.newestMs || 0) < MIN_IDLE_DAYS * DAY) continue;   // a file touched lately: the program is still around
      out.push(item({
        id: idFor('trash', full), kind: 'trash', group: 'leftovers', label: e.name, detail: `${label} (${nodePath.basename(dir)}), sem uso há ${Math.floor((now - Math.max(st.mtimeMs, stats.newestMs || 0)) / DAY)} dias. É um palpite: confira o nome antes`,
        bytes, count: null, risk: 'medium', reversible: true, target: { path: full },
      }));
    }
  }
  return out.sort((a, b) => b.bytes - a.bytes).slice(0, 25);
}

// Programs of the person's own that hold a lot of memory right now. Closing one is asked politely, one by one; the app never forces anything.
function heavyProcessItems(rows, { selfPids = [], username = '', now }) {
  const out = [];
  for (const r of rows) {
    if (!r.pid || selfPids.includes(r.pid) || r.rssMb < HEAVY_PROCESS_MB || isProtectedProcess(r.name)) continue;
    if (r.user && username && r.user !== username) continue;
    out.push(item({
      id: idFor('quit', `${r.pid}:${r.name}`), kind: 'quit', group: 'background', label: r.label || r.name, detail: `Usando cerca de ${Math.round(r.rssMb)} MB de memória agora. Pede para fechar; salve o que estiver aberto nele antes.`,
      bytes: null, count: 1, risk: 'medium', target: { pid: r.pid, name: r.name, command: r.command || '', rssMb: r.rssMb, at: now },
    }));
  }
  return out.sort((a, b) => b.target.rssMb - a.target.rssMb).slice(0, 12);
}

module.exports = { MIN_CACHE_AGE_DAYS, MIN_LOG_AGE_DAYS, MIN_IDLE_DAYS, HEAVY_PROCESS_MB, idFor, norm, item, purgeItem, installerItems, leftoverItems, heavyProcessItems };
