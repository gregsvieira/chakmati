'use strict';
// The promise shown before anything is done: only what was MEASURED (bytes found, items counted). No percentage of speed: that would be made up.
const { sizeText } = require('./model');

function estimate(items, selectedIds = null) {
  const chosen = selectedIds ? items.filter((i) => selectedIds.includes(i.id)) : items.filter((i) => i.defaultOn);
  const sum = (list, kind) => list.filter((i) => i.kind === kind).reduce((n, i) => n + (i.bytes || 0), 0);
  const out = {
    freeNowBytes: sum(chosen, 'purge'),                 // deleted for real: space back at once
    toTrashBytes: sum(chosen, 'trash'),                 // moved to the Trash: space back when the Trash is emptied
    maxFreeBytes: sum(items, 'purge') + sum(items, 'trash'),   // everything on the list, if the person ticked it all
    startupCount: items.filter((i) => i.kind === 'disable').length,
    heavyCount: items.filter((i) => i.kind === 'quit').length,
    effectCount: items.filter((i) => i.kind === 'setting').length,
    itemCount: items.filter((i) => i.kind !== 'tip').length,
  };
  const parts = [];
  if (out.maxFreeBytes) parts.push(`até ${sizeText(out.maxFreeBytes)} para liberar`);
  if (out.startupCount) parts.push(`${out.startupCount} ${out.startupCount === 1 ? 'programa abre sozinho' : 'programas abrem sozinhos'} com o sistema`);
  if (out.effectCount) parts.push(`${out.effectCount} efeitos visuais que dá para desligar`);
  if (out.heavyCount) parts.push(`${out.heavyCount} em segundo plano usando muita memória`);
  out.text = parts.length ? parts.join(' · ') : 'Não encontrei nada que valha a pena limpar agora.';
  return out;
}

module.exports = { estimate };
