'use strict';
// "Deseja que eu leia?": the open offer (one at a time) and what happens when it is answered, by the button on the bubble or by voice.
// Reading: the last new messages of that person, in order; text is said, a voice note is played. Everything is fetched here and sent
// to the floating window, which speaks and plays (it is the one that already speaks the notices).
const ctx = require('../../shared/context');
const { sendTo } = require('../../shared/util');
const { offerOf, answerOf, pickIncoming, readingPlan, OFFER_SECONDS } = require('./read-offer');

// A notice is about to be shown: open (or close) the offer that goes with it. Returns the offer, or null.
function noteOffer(notice) {
  const offer = offerOf(notice, { masked: !!ctx.settings.masked, whatsapp: !!ctx.settings.whatsapp });
  ctx.state.readOffer = offer ? { ...offer, until: Date.now() + OFFER_SECONDS * 1000, noticeId: notice.id } : null;
  require('../panel').window.sendPanelState();   // the microphone (panel window) needs to know a "sim" is expected
  return offer;
}

function currentOffer() {
  const o = ctx.state.readOffer;
  if (o && Date.now() > o.until) ctx.state.readOffer = null;
  return ctx.state.readOffer || null;
}

async function readMessages(offer) {
  const say = (text) => sendTo(ctx.widgetWin, 'widget:read', [{ kind: 'say', text }]);
  if (ctx.settings.masked) return say('O modo discreto está ligado: desligue em Ajustes para eu ler as mensagens.');
  if (!ctx.state.engineUp) return say('O motor não está rodando.');
  try {
    const all = await ctx.engine.messages(offer.chat, 40);
    const plan = readingPlan(pickIncoming(Array.isArray(all) ? all : [], offer.count));
    for (let i = 0; i < plan.length; i += 1) {
      if (plan[i].kind !== 'audio') continue;
      try { const a = await ctx.engine.audio(offer.chat, plan[i].id); plan[i] = { kind: 'audio', dataUrl: `data:${a.mime};base64,${a.base64}` }; }
      catch { plan[i] = { kind: 'say', text: 'Não consegui baixar esse áudio.' }; }
    }
    sendTo(ctx.widgetWin, 'widget:read', plan);
  } catch {
    say('Não consegui ler as mensagens agora.');
  }
}

// yes: read. no: nothing. Either way the question is over and the bubble goes.
async function answer(yes) {
  const offer = currentOffer();
  ctx.state.readOffer = null;
  require('../panel').window.sendPanelState();
  if (!offer) return { ok: false };
  require('../widget').mood.hideBubble();
  if (yes) await readMessages(offer);
  return { ok: true };
}

module.exports = { noteOffer, currentOffer, answer, answerOf };
