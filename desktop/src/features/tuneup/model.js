'use strict';
// What the clean-up screen shows, as plain functions (no page needed): the groups, the sizes, and the exact list the person confirms.
(function (root) {
  const GROUPS = [
    ['diagnosis', 'O que mais pesa neste computador', 'Medido agora. Nada aqui é mudado automaticamente.'],
    ['space', 'Espaço em disco', 'Arquivos que só ocupam espaço.'],
    ['effects', 'Efeitos visuais que pesam', 'Animações e transparência gastam processador e placa de vídeo. Desligar deixa o sistema mais seco, e dá para desfazer.'],
    ['apps', 'Programas que ocupam espaço', 'Você decide o que sai. No Mac vão para a Lixeira; no Windows e no Linux o Chakmati só mostra e leva você à tela do sistema.'],
    ['leftovers', 'Sobras de programas que parecem ter saído', 'É um palpite: confira o nome de cada um. Vão para a Lixeira.'],
    ['startup', 'Abrem sozinhos com o sistema', 'Desativar faz o computador ligar mais leve. Dá para desfazer.'],
    ['background', 'Em segundo plano, usando muita memória', 'O Chakmati só pede para o programa fechar; ele não força nada.'],
    ['tips', 'Dicas (nada é feito automaticamente)', ''],
  ];

  function sizeText(bytes) {
    if (bytes == null) return '';
    const mb = bytes / 1048576;
    if (mb >= 1000) return `${(mb / 1024).toFixed(1).replace('.', ',')} GB`;
    return mb >= 1 ? `${Math.round(mb)} MB` : '< 1 MB';
  }

  function groupItems(items) {
    return GROUPS.map(([id, title, hint]) => ({ id, title, hint, items: items.filter((i) => i.group === id) })).filter((g) => g.items.length);
  }

  const EFFECTS = {
    purge: 'Apagar de vez (não vai para a Lixeira)',
    trash: 'Mover para a Lixeira',
    disable: 'Desativar na inicialização (dá para desfazer)',
    setting: 'Desligar um efeito visual (dá para desfazer)',
    open: 'Abrir uma tela do sistema (a decisão é sua, por lá)',
    quit: 'Pedir para o programa fechar',
  };

  // The lines of the confirmation: every item, under what will happen to it.
  function confirmGroups(items, selected) {
    const chosen = items.filter((i) => selected.has(i.id) && EFFECTS[i.kind]);
    return Object.keys(EFFECTS).map((kind) => ({ kind, effect: EFFECTS[kind], items: chosen.filter((i) => i.kind === kind) })).filter((g) => g.items.length);
  }

  function selectable(item) { return item.kind !== 'tip'; }
  function defaultSelection(items) { return new Set(items.filter((i) => i.defaultOn && selectable(i)).map((i) => i.id)); }

  function reportText(report) {
    const parts = [];
    if (report.freedBytes) parts.push(`${sizeText(report.freedBytes)} liberados agora`);
    if (report.movedBytes) parts.push(`${sizeText(report.movedBytes)} na Lixeira (o espaço volta quando você esvaziar)`);
    const done = report.results.filter((r) => r.status === 'done').length;
    parts.push(`${done} de ${report.results.length} itens feitos`);
    return parts.join(' · ');
  }

  const api = { GROUPS, EFFECTS, sizeText, groupItems, confirmGroups, selectable, defaultSelection, reportText };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.TuneUpModel = api;
}(typeof window !== 'undefined' ? window : globalThis));
