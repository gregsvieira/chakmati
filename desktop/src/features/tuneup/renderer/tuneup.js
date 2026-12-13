'use strict';
// The clean-up screen, shared by the installer and by Ajustes: TuneUp.mount(container, { onClose }).
// It shows what the main process found and sends back only the ids that were ticked; the main process reads everything again before it does anything.
(function () {
  const api = window.assistant.tuneup;
  const M = window.TuneUpModel;

  function el(tag, props, ...kids) {
    const node = document.createElement(tag);
    Object.assign(node, props || {});
    node.append(...kids);
    return node;
  }

  function mount(box, { onClose } = {}) {
    let data = null;
    let selected = new Set();
    let off = null;

    const stop = () => { if (off) { off(); off = null; } };
    const close = onClose ? el('button', { type: 'button', className: 'ghost', textContent: 'Voltar', onclick: () => { stop(); onClose(); } }) : null;

    function view(...nodes) { box.replaceChildren(el('div', { className: 'tuneup' }, ...nodes)); }

    async function analyse() {
      view(el('p', { className: 'tu-status', textContent: 'Analisando o computador… (só leitura: nada é mudado agora)' }));
      data = await api.scan();
      if (!data || !data.ok) { view(el('p', { className: 'tu-error', role: 'alert', textContent: (data && data.error) || 'Não consegui analisar.' }), ...(close ? [close] : [])); return; }
      selected = M.defaultSelection(data.items);
      renderList();
    }

    function itemRow(it) {
      const label = el('label', { className: 'tu-item' });
      if (M.selectable(it)) {
        const box1 = el('input', { type: 'checkbox', checked: selected.has(it.id) });
        box1.addEventListener('change', () => { if (box1.checked) selected.add(it.id); else selected.delete(it.id); refresh(); });
        label.append(box1);
      }
      const text = el('span', { className: 'tu-text' }, el('strong', { textContent: it.label }), el('small', { textContent: it.detail + (it.note ? ` ${it.note}` : '') }));
      label.append(text);
      const tags = el('span', { className: 'tu-tags' });
      if (it.bytes != null) tags.append(el('b', { textContent: M.sizeText(it.bytes) }));
      if (it.kind === 'purge' && it.note && it.note.includes('Irreversível')) tags.append(el('em', { className: 'tu-warn', textContent: 'irreversível' }));
      else if (it.kind === 'purge') tags.append(el('em', { textContent: 'apaga de vez' }));
      else if (it.reversible) tags.append(el('em', { textContent: 'reversível' }));
      if (it.risk === 'medium') tags.append(el('em', { className: 'tu-warn', textContent: 'confira' }));
      label.append(tags);
      return label;
    }

    let applyBtn;
    function refresh() { if (applyBtn) { applyBtn.disabled = !selected.size; applyBtn.textContent = selected.size ? `Aplicar o que marquei (${selected.size})` : 'Marque algo para aplicar'; } }

    function renderList() {
      applyBtn = el('button', { type: 'button', className: 'primary', onclick: confirmStep });
      const groups = M.groupItems(data.items).map((g) => el('section', { className: 'tu-group' },
        el('h3', { textContent: g.title }), g.hint ? el('p', { className: 'muted', textContent: g.hint }) : '', ...g.items.map(itemRow)));
      view(
        el('p', { className: 'tu-estimate', textContent: data.estimate.text }),
        el('p', { className: 'muted', textContent: 'Isso é o que foi medido neste computador agora, não uma promessa de velocidade. Nada é feito sem você marcar e confirmar.' }),
        ...(groups.length ? groups : [el('p', { textContent: 'Não encontrei nada para melhorar.' })]),
        el('div', { className: 'actions' }, ...(close ? [close] : []), el('button', { type: 'button', className: 'ghost', textContent: 'Analisar de novo', onclick: analyse }), applyBtn),
      );
      refresh();
    }

    function confirmStep() {
      const groups = M.confirmGroups(data.items, selected);
      const go = el('button', { type: 'button', className: 'primary', textContent: 'Confirmar e aplicar', onclick: run });
      const back = el('button', { type: 'button', className: 'ghost', textContent: 'Voltar', onclick: renderList });
      view(
        el('h3', { textContent: 'Confirme o que será feito' }),
        ...groups.map((g) => el('div', { className: 'tu-confirm' }, el('strong', { textContent: g.effect }), el('ul', {}, ...g.items.map((i) => el('li', { textContent: `${i.label}${i.bytes != null ? ` (${M.sizeText(i.bytes)})` : ''}` }))))),
        el('div', { className: 'actions' }, back, go),
      );
      go.focus();
    }

    async function run() {
      const status = el('p', { className: 'tu-status', role: 'status', textContent: 'Aplicando…' });
      view(status);
      off = api.onProgress((p) => { status.textContent = `Aplicando ${p.done + 1} de ${p.total}: ${p.label}`; });
      const report = await api.apply([...selected]);
      stop();
      if (!report || !report.ok) { view(el('p', { className: 'tu-error', role: 'alert', textContent: (report && report.error) || 'A limpeza não terminou.' }), el('button', { type: 'button', className: 'ghost', textContent: 'Analisar de novo', onclick: analyse })); return; }
      renderReport(report);
    }

    function renderReport(report) {
      const undoRows = (report.undo || []).map((u) => {
        const b = el('button', { type: 'button', className: 'ghost small', textContent: `Desfazer: ${u.label}` });
        b.onclick = async () => { b.disabled = true; const r = await api.undo(u.id); b.textContent = r && r.ok ? `Desfeito: ${u.label}` : (r && r.error) || 'Não consegui desfazer.'; };
        return b;
      });
      view(
        el('h3', { textContent: 'Pronto' }),
        el('p', { className: 'tu-estimate', textContent: M.reportText(report) }),
        el('ul', { className: 'tu-report' }, ...report.results.map((r) => el('li', { className: `tu-${r.status}`, textContent: `${r.label}: ${r.note || r.status}` }))),
        ...(undoRows.length ? [el('div', { className: 'tu-undo' }, ...undoRows)] : []),
        el('div', { className: 'actions' }, ...(close ? [close] : []), el('button', { type: 'button', className: 'ghost', textContent: 'Analisar de novo', onclick: analyse })),
      );
    }

    analyse();
    return { reload: analyse, stop };
  }

  window.TuneUp = { mount };
}());
