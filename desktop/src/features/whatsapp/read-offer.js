'use strict';
// "You received a message from Maria. Do you want me to read it?" The rules of that exchange, with no Electron in them so they
// can be tested: when an offer exists, what is asked, how a spoken yes or no is told, which messages are read and in what order.
(function (root) {
const QUESTION = 'Deseja que eu leia?';
const OFFER_SECONDS = 90;        // how long the question stays open after it appears
const MAX_MESSAGES = 5;          // a long conversation is not read out in full
const MAX_TEXT = 600;
const CHAT_ID = /^[0-9A-Za-z._-]+@(?:c\.us|lid)$/;   // a person, never a group

// The notice carries the chat and the number of new messages (the engine only sets them for one person). No offer in discreet mode:
// reading a conversation aloud is exactly what that mode refuses.
function offerOf(notice, { masked, whatsapp }) {
  if (!notice || notice.kind !== 'whatsapp' || masked || !whatsapp) return null;
  if (typeof notice.chat !== 'string' || !CHAT_ID.test(notice.chat)) return null;
  const count = Number(notice.count);
  if (!Number.isInteger(count) || count < 1) return null;
  return { chat: notice.chat, count };
}

function spokenText(text, offer) {
  if (!offer) return text;
  return `${String(text).replace(/[.!?\s]+$/, '')}. ${QUESTION}`;
}

const plain = (s) => String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[^\p{L}\p{N}\s]/gu, ' ').replace(/\s+/g, ' ').trim();
const NO = new Set(['nao', 'depois', 'deixa', 'deixar', 'cancela', 'cancelar', 'dispenso', 'nem', 'nunca', 'agora_nao']);
const YES = new Set(['sim', 'pode', 'leia', 'ler', 'le', 'quero', 'claro', 'ok', 'okay', 'isso', 'bora', 'vai', 'aham', 'uhum', 'favor', 'manda']);

// 'yes', 'no' or null (something else: not an answer). Short sentences only: a long one is talk, not an answer. A no wins over a yes ("sim, não").
function answerOf(text) {
  const words = plain(text).split(' ').filter(Boolean);
  if (!words.length || words.length > 5) return null;
  if (words.some((w) => NO.has(w))) return 'no';
  if (words.some((w) => YES.has(w))) return 'yes';
  return null;
}

// The last `count` messages from the other person, oldest first.
function pickIncoming(messages, count, max = MAX_MESSAGES) {
  const n = Math.min(Math.max(Number(count) || 0, 0), max);
  if (!n) return [];
  return (Array.isArray(messages) ? messages : []).filter((m) => m && !m.from_me).slice(-n);
}

const KIND_LABEL = { image: 'uma imagem', video: 'um vídeo', sticker: 'uma figurinha', document: 'um documento', location: 'uma localização', vcard: 'um contato' };

// What is said and played, in order: { kind: 'say', text } and { kind: 'audio', id }.
function readingPlan(incoming) {
  if (!incoming.length) return [{ kind: 'say', text: 'Não achei mensagens novas para ler.' }];
  const plan = [];
  incoming.forEach((m, i) => {
    const first = i === 0;
    const from = m.sender || 'A pessoa';
    if (m.audio) {
      plan.push({ kind: 'say', text: first ? `${from} mandou um áudio:` : `Depois, um áudio de ${from}:` });
      plan.push({ kind: 'audio', id: m.id });
    } else if (m.kind === 'chat' && m.text) {
      const text = String(m.text).trim().slice(0, MAX_TEXT);
      plan.push({ kind: 'say', text: first ? `${from} disse: ${text}` : `Depois: ${text}` });
    } else {
      const what = KIND_LABEL[m.kind] || 'uma mídia';
      plan.push({ kind: 'say', text: first ? `${from} mandou ${what}.` : `Depois, ${what}.` });
    }
  });
  return plan;
}

  const api = { QUESTION, OFFER_SECONDS, MAX_MESSAGES, offerOf, spokenText, answerOf, pickIncoming, readingPlan };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.ReadOffer = api;
})(typeof window !== 'undefined' ? window : globalThis);
