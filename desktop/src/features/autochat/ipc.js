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
      let topics = {};
      try {
        const contacts = (await ctx.engine.autochatList()).contacts.filter((c) => c.enabled);
        selected = contacts.map((c) => c.chat_id);
        topics = Object.fromEntries(contacts.map((c) => [c.chat_id, (c.topics || []).join('; ')]));
      } catch (e) {
        if (!(e && e.status === 404) && !(e && e.status === 503)) throw e;   // the engine runs without the feature (switched off, or started by hand): the list is only not ticked
        return { chats, selected, engineOff: true };
      }
      return { chats, selected, topics };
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

  // The subject to deal with one person: up to 5 short texts separated by ";" (nothing = none).
  const cleanTopics = (text) => String(text).replace(/[\x00-\x1f\x7f]/g, ' ').split(';').map((t) => t.trim().slice(0, 200)).filter(Boolean).slice(0, 5);
  ipcMain.handle('panel:autochat-topics', async (_e, chatId, text) => {
    const why = blocked();
    if (why) return { error: why };
    if (typeof chatId !== 'string' || !PERSON.test(chatId) || typeof text !== 'string' || text.length > 1200) return { error: 'Assunto inválido.' };
    if (!ctx.settings.autochat) return { error: 'Ligue a conversa automática primeiro.' };
    try {
      const res = await ctx.engine.autochatTopics(chatId, cleanTopics(text));
      return res.ok ? { ok: true } : { error: 'Marque o contato primeiro.' };
    } catch (e) { return { error: friendlyError(e) }; }
  });

  // "Falar agora": the Chakmati writes to this one at once, without waiting for any hour or quiet time.
  const WHY = { pausado: 'A conversa automática está pausada.', desligado: 'Marque o contato primeiro.', 'limite do dia': 'O limite de mensagens de hoje para esta pessoa acabou.',
    'muito rápido': 'Espere alguns segundos entre uma mensagem e outra.', pulou: 'O Chakmati achou que não havia o que dizer. Tente de novo.', falhou: 'Não consegui enviar agora. Veja os avisos recentes.' };
  ipcMain.handle('panel:autochat-start', async (_e, chatId) => {
    const why = blocked();
    if (why) return { error: why };
    if (typeof chatId !== 'string' || !PERSON.test(chatId)) return { error: 'Contato inválido.' };
    if (!ctx.settings.autochat) return { error: 'Ligue a conversa automática primeiro.' };
    try {
      const res = await ctx.engine.autochatStart(chatId);
      return res.ok ? { ok: true } : { error: WHY[res.outcome] || 'Não consegui enviar agora.' };
    } catch (e) { return { error: friendlyError(e) }; }
  });
}

Object.assign(module.exports, { register });
