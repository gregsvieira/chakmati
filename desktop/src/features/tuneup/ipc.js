'use strict';
// IPC of the performance clean-up. The page only gets the list (without paths) and sends back ids; everything is read and checked again here.
const path = require('node:path');
const { ipcMain, app, shell } = require('electron');
const { scan, publicItem } = require('./scan');
const { estimate } = require('./estimate');
const { apply, undo, undoable } = require('./apply');

const MAX_ID = 64;
const isIds = (v) => Array.isArray(v) && v.length <= 200 && v.every((x) => typeof x === 'string' && x.length <= MAX_ID);
const journalFile = () => path.join(app.getPath('userData'), 'tuneup-journal.json');
let busy = false;   // one clean-up at a time

function register({ deps = () => ({}) } = {}) {
  ipcMain.handle('tuneup:scan', async () => {
    try {
      const items = await scan(deps());
      return { ok: true, platform: process.platform, items: items.map(publicItem), estimate: estimate(items) };
    } catch { return { ok: false, error: 'Não consegui analisar o computador agora.' }; }
  });

  ipcMain.handle('tuneup:apply', async (e, ids) => {
    if (!isIds(ids) || !ids.length) return { ok: false, error: 'Nada foi selecionado.' };
    if (busy) return { ok: false, error: 'Já existe uma limpeza em andamento.' };
    busy = true;
    try {
      const report = await apply(ids, {
        ...deps(), journalFile: journalFile(), trashItem: (p) => shell.trashItem(p), openExternal: (u) => shell.openExternal(u),
        onProgress: (p) => { if (!e.sender.isDestroyed()) e.sender.send('tuneup:progress', p); },
      });
      return { ok: true, ...report, undo: await undoable({ journalFile: journalFile() }) };
    } catch { return { ok: false, error: 'A limpeza parou no meio. Analise de novo para ver o que sobrou.' }; } finally { busy = false; }
  });

  ipcMain.handle('tuneup:undo-list', async () => ({ ok: true, undo: await undoable({ journalFile: journalFile() }) }));
  ipcMain.handle('tuneup:undo', async (_e, id) => {
    if (typeof id !== 'string' || id.length > MAX_ID) return { ok: false, error: 'Pedido inválido.' };
    return undo(id, { ...deps(), platform: process.platform, journalFile: journalFile() });
  });
}

module.exports = { register, isIds };
