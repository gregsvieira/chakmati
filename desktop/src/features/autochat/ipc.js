'use strict';
// IPC of Ajustes > Conversa automática: the WhatsApp contacts (people only) with the ones ticked, and ticking or unticking one. The list lives in the engine;
// names are hidden in discreet mode, so these refuse to run then (like the conversations do).
const { ipcMain } = require('electron');
const ctx = require('../../shared/context');
const { friendlyError } = require('../engine').errors;

const PERSON = /^[0-9A-Za-z._-]+@(?:c\.us|lid)$/;

const blocked = () => (ctx.settings.masked ? 'Modo discreto ligado: desligue em Ajustes para ver os contatos.' : ctx.state.engineUp ? null : 'O motor não está rodando.');

function register() {
  ipcMain.handle('panel:autochat-state', async () => {
    const why = blocked();
    if (why) return { error: why };
    try {
      const chats = (await ctx.engine.chats(200)).filter((c) => !c.is_group && PERSON.test(c.id)).map((c) => ({ id: c.id, name: String(c.name || c.phone || c.id).slice(0, 80) }));
      let selected = [];
      try { selected = (await ctx.engine.autochatList()).contacts.filter((c) => c.enabled).map((c) => c.chat_id); } catch (e) {
        if (!(e && e.status === 404) && !(e && e.status === 503)) throw e;   // the engine runs without the feature (switched off, or started by hand): the list is only not ticked
        return { chats, selected, engineOff: true };
      }
      return { chats, selected };
    } catch (e) { return { error: friendlyError(e) }; }
  });

  ipcMain.handle('panel:autochat-contact', async (_e, chatId, name, on) => {
    const why = blocked();
    if (why) return { error: why };
    if (typeof chatId !== 'string' || !PERSON.test(chatId) || typeof name !== 'string') return { error: 'Contato inválido.' };
    if (!ctx.settings.autochat) return { error: 'Ligue a conversa automática primeiro.' };
    try {
      await ctx.engine.autochatContact(chatId, name.trim().slice(0, 80) || chatId, on === true, { persona: ctx.settings.autochatPersona, initiate: ctx.settings.autochatInitiate });
      return { ok: true };
    } catch (e) { return { error: friendlyError(e) }; }
  });
}

Object.assign(module.exports, { register });
