'use strict';
// Does what the person approved, and only that. The page sends ids; the list is read again here and only items found in it are acted on.
// Every path is checked again against the allowed roots right before it is changed.
const nodePath = require('node:path');
const nodeCrypto = require('node:crypto');
const fsp = require('node:fs/promises');
const { scan, defaults } = require('./scan');
const { purgeDir, skipNames } = require('./fsutil');
const { allowed } = require('./guards');
const effects = require('./effects');
const { OPEN_TARGETS } = require('./apps');

const MAX_IDS = 200;
const SAFE_APP_NAME = /^[\w .+()-]{1,80}$/;
const OUTSIDE = 'Fora do que o Chakmati pode mexer.';

async function readJournal(file, fs = fsp) {
  try { const data = JSON.parse(await fs.readFile(file, 'utf8')); return Array.isArray(data) ? data : []; } catch { return []; }
}
async function writeJournal(file, list, fs = fsp) {
  await fs.mkdir(nodePath.dirname(file), { recursive: true });
  await fs.writeFile(file, JSON.stringify(list.slice(-200), null, 2), 'utf8');
}

// What can still be undone: the start-up entries that were turned off.
async function undoable({ journalFile, fs = fsp }) {
  return (await readJournal(journalFile, fs)).filter((e) => !e.undone).map(({ id, type, label, at }) => ({ id, type, label, at }));
}

function hiddenDesktop(text) {
  if (/^Hidden\s*=/mi.test(text)) return text.replace(/^Hidden\s*=.*$/mi, 'Hidden=true');
  return /^\[Desktop Entry\]\s*$/m.test(text) ? text.replace(/^\[Desktop Entry\]\s*$/m, '[Desktop Entry]\nHidden=true') : `${text}\nHidden=true\n`;
}

async function disable(it, deps, fs) {
  const t = it.target;
  const entry = { id: nodeCrypto.randomUUID(), type: t.type, label: it.label, at: deps.now };
  if (t.type === 'plist') {
    if (!(await allowed('startup', t.path, deps))) return { status: 'skipped', note: OUTSIDE };
    const to = nodePath.join(nodePath.dirname(nodePath.dirname(t.path)), 'LaunchAgents.disabled-by-chakmati', nodePath.basename(t.path));
    await fs.mkdir(nodePath.dirname(to), { recursive: true });
    await fs.rename(t.path, to);
    Object.assign(entry, { from: t.path, to });
  } else if (t.type === 'desktop') {
    if (!(await allowed('startup', t.path, deps))) return { status: 'skipped', note: OUTSIDE };
    const original = await fs.readFile(t.path, 'utf8');
    await fs.writeFile(t.path, hiddenDesktop(original), 'utf8');
    Object.assign(entry, { path: t.path, original });
  } else if (t.type === 'reg') {
    if (t.key !== 'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run') return { status: 'skipped', note: OUTSIDE };
    await deps.exec('reg', ['delete', t.key, '/v', t.name, '/f']);
    Object.assign(entry, { key: t.key, name: t.name, regType: t.regType, data: t.data });
  } else return { status: 'skipped', note: 'Tipo desconhecido.' };
  const list = await readJournal(deps.journalFile, fs);
  list.push(entry);
  await writeJournal(deps.journalFile, list, fs);
  return { status: 'done', note: 'Desativado a partir da próxima inicialização. Dá para desfazer.' };
}

async function undo(entryId, over) {
  const deps = { ...defaults(), ...over };
  const fs = deps.fs || fsp;
  const list = await readJournal(deps.journalFile, fs);
  const e = list.find((x) => x.id === entryId && !x.undone);
  if (!e) return { ok: false, error: 'Não há mais o que desfazer aqui.' };
  try {
    if (e.type === 'plist') await fs.rename(e.to, e.from);
    else if (e.type === 'desktop') await fs.writeFile(e.path, e.original, 'utf8');
    else if (e.type === 'reg') await deps.exec('reg', ['add', e.key, '/v', e.name, '/t', e.regType, '/d', e.data, '/f']);
    else if (e.type === 'setting') { if (!(await effects.restore(e.def, e.prev, deps))) return { ok: false, error: 'Não consegui desfazer.' }; }
    else return { ok: false, error: 'Não consegui desfazer.' };
  } catch { return { ok: false, error: 'Não consegui desfazer: o arquivo mudou de lugar.' }; }
  e.undone = true;
  await writeJournal(deps.journalFile, list, fs);
  return { ok: true };
}

async function setting(it, deps, fs) {
  const defId = it.target.def;
  const done = await effects.turnOff(defId, deps);
  if (!done.ok) return { status: 'skipped', note: 'O sistema não aceitou a mudança por aqui. Faça pelas configurações do próprio sistema (Acessibilidade ou Personalização).' };
  const list = await readJournal(deps.journalFile, fs);
  list.push({ id: nodeCrypto.randomUUID(), type: 'setting', def: defId, prev: done.prev, label: it.label, at: deps.now });
  await writeJournal(deps.journalFile, list, fs);
  return { status: 'done', note: 'Desligado. Dá para desfazer.' };
}

async function openScreen(it, deps) {
  const t = OPEN_TARGETS[it.target.open];
  if (!t || t.os !== deps.platform || typeof deps.openExternal !== 'function') return { status: 'skipped', note: OUTSIDE };
  await deps.openExternal(t.url);
  return { status: 'done', note: 'Abri a tela do sistema: o resto é com você, por lá.' };
}

async function quit(it, deps) {
  const t = it.target;
  if (deps.platform === 'win32') { await deps.exec('taskkill', ['/PID', String(t.pid)]); return { status: 'done', note: 'Pedi para fechar.' }; }
  let same = false;
  try { same = (await deps.exec('ps', ['-p', String(t.pid), '-o', 'comm='])).stdout.trim() === t.command; } catch { /* already gone */ }
  if (!same) return { status: 'skipped', note: 'Esse programa já fechou ou mudou.' };
  const app = deps.platform === 'darwin' ? (t.command.match(/\/([^/]+)\.app\/Contents\/MacOS\//) || [])[1] : '';
  if (app && SAFE_APP_NAME.test(app)) {
    await deps.exec('osascript', ['-e', `tell application "${app}" to quit`]);
    return { status: 'done', note: 'Pedi para o programa fechar (ele pergunta antes se houver algo sem salvar).' };
  }
  (deps.kill || process.kill)(t.pid, 'SIGTERM');
  return { status: 'done', note: 'Pedi para fechar.' };
}

// -> { results: [{ id, label, status, freedBytes, movedBytes, note }], freedBytes, movedBytes }
async function apply(ids, over = {}) {
  const deps = { ...defaults(), ...over };   // the same defaults the scan uses: platform, home, exec, clock
  const fs = deps.fs || fsp;
  const wanted = [...new Set((Array.isArray(ids) ? ids : []).filter((x) => typeof x === 'string'))].slice(0, MAX_IDS);
  const items = new Map((await (deps.scan || scan)(deps)).map((i) => [i.id, i]));
  const results = [];
  let freedBytes = 0, movedBytes = 0;
  for (const id of wanted) {
    const it = items.get(id);
    const base = { id, label: it ? it.label : '', freedBytes: 0, movedBytes: 0 };
    if (!it || it.kind === 'tip') { results.push({ ...base, status: 'skipped', note: 'Esse item não existe mais.' }); continue; }
    deps.onProgress?.({ label: it.label, done: results.length, total: wanted.length });
    try {
      let r;
      if (it.kind === 'purge') {
        if (!(await allowed('purge', it.target.path, deps))) r = { status: 'skipped', note: OUTSIDE };
        else {
          const out = await purgeDir(it.target.path, { fs, now: deps.now, olderThanDays: it.target.olderThanDays, skipTop: skipNames(it.target.skipTop || []) });
          r = { status: 'done', freedBytes: out.bytes, note: out.skipped ? `Apaguei o que pôde; ${out.skipped} itens estavam em uso.` : 'Apagado.' };
        }
      } else if (it.kind === 'trash') {
        if (!(await allowed('trash', it.target.path, deps))) r = { status: 'skipped', note: OUTSIDE };
        else { await deps.trashItem(it.target.path); r = { status: 'done', movedBytes: it.bytes || 0, note: 'Está na Lixeira: o espaço volta quando você esvaziá-la.' }; }
      } else if (it.kind === 'setting') r = await setting(it, deps, fs);
      else if (it.kind === 'open') r = await openScreen(it, deps);
      else if (it.kind === 'disable') r = await disable(it, deps, fs);
      else if (it.kind === 'quit') r = await quit(it, deps);
      else r = { status: 'skipped', note: 'Tipo desconhecido.' };
      const done = { ...base, ...r };
      freedBytes += done.freedBytes; movedBytes += done.movedBytes;
      results.push(done);
    } catch (e) {
      results.push({ ...base, status: 'error', note: `Não consegui: ${String((e && e.message) || e).slice(0, 120)}` });
    }
  }
  return { results, freedBytes, movedBytes };
}

module.exports = { apply, undo, undoable, hiddenDesktop };
