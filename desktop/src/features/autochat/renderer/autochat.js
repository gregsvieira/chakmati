// Ajustes > Conversa automática: the switch, how the person writes, and the WhatsApp contacts the Chakmati may chat with (a tick per person).
// The list of people is read when the section is opened with the switch on, or with "Atualizar lista"; ticking one tells the engine at once.

(function () {
  const P = window.Panel;
  const { $, api, h, fill } = P;
  let chats = null;          // [{ id, name }] once loaded
  let selected = new Set();  // chat ids ticked
  let topics = {};           // chat id -> the subject to deal with that person (text)
  let loading = false;

  const settings = () => (P.state && P.state.settings) || {};
  const note = (text) => { $('autochat-note').textContent = text || ''; $('autochat-note').hidden = !text; };

  function renderList() {
    const q = $('autochat-filter').value.trim().toLowerCase();
    const shown = (chats || []).filter((c) => !q || c.name.toLowerCase().includes(q));
    fill($('autochat-list'), shown.map((c) => {
      const box = h('input', { type: 'checkbox', 'data-id': c.id });
      box.checked = selected.has(c.id);
      box.addEventListener('change', () => toggle(c, box));
      const now = h('button', { type: 'button', class: 'ghost', 'aria-label': 'Falar agora com ' + c.name }, 'Falar agora');
      now.hidden = !box.checked;
      now.addEventListener('click', () => speak(c, now));
      const topic = h('input', { type: 'text', maxlength: 400, autocomplete: 'off', spellcheck: 'false', placeholder: 'Assunto a tratar com ' + c.name + ' (separe vários com ;)', 'aria-label': 'Assunto a tratar com ' + c.name });
      topic.value = topics[c.id] || '';
      topic.hidden = !box.checked;
      topic.addEventListener('change', async () => {
        topics[c.id] = topic.value;
        const res = await api.autochatTopics(c.id, topic.value);
        note(res.error ? res.error : topic.value.trim() ? `Assunto salvo para ${c.name}.` : `Sem assunto específico para ${c.name}.`);
      });
      box.addEventListener('change', () => { now.hidden = !box.checked; topic.hidden = !box.checked; });
      return h('div', { class: 'autochat-contact' }, h('div', { class: 'row' }, h('label', { class: 'switch' }, box, h('span', { class: 'track' }), h('span', { class: 'switch-text' }, c.name)), now), topic);
    }));
    if (chats && !shown.length) note(chats.length ? 'Ninguém com esse nome.' : 'Nenhum contato encontrado no WhatsApp.');
  }

  async function load() {
    if (loading) return;
    loading = true;
    note('Carregando os contatos…');
    const res = await api.autochatState();
    loading = false;
    if (res.error) { chats = null; fill($('autochat-list')); return note(res.error + ' Toque em “Atualizar lista” para tentar de novo.'); }
    chats = res.chats;
    selected = new Set(res.selected);
    topics = res.topics || {};
    note(res.engineOff ? 'O motor ainda não ligou a conversa automática. Reinicie o Chakmati e atualize a lista.' : '');
    renderList();
  }

  // The Chakmati writes to this person at once (no quiet hours, no waiting for the conversation to go quiet).
  async function speak(chat, button) {
    button.disabled = true;
    note(`Escrevendo para ${chat.name}…`);
    const res = await api.autochatStart(chat.id);
    button.disabled = false;
    note(res.error ? res.error : `Mensagem enviada para ${chat.name}.`);
  }

  async function toggle(chat, box) {
    box.disabled = true;
    const res = await api.autochatContact(chat.id, chat.name, box.checked);
    box.disabled = false;
    if (res.error) { box.checked = !box.checked; return note(res.error); }
    if (box.checked) selected.add(chat.id); else selected.delete(chat.id);
    note('');
    if (box.checked && settings().autochatInitiate) speak(chat, box.closest('.autochat-contact').querySelector('button'));   // "Puxar assunto" is on: it writes as soon as the person is ticked
  }

  function renderAutochat() {
    const s = settings();
    const on = !!s.autochat;
    $('set-autochat').checked = on;
    $('autochat-body').hidden = !on;
    $('autochat-status').textContent = !s.whatsapp
      ? 'Ligue o WhatsApp em Integrações para usar. O Chakmati responde e puxa assunto sozinho, em seu nome, com os contatos marcados.'
      : 'O Chakmati responde e puxa assunto sozinho, em seu nome, com os contatos marcados abaixo.';
    if (document.activeElement !== $('autochat-persona')) $('autochat-persona').value = s.autochatPersona || '';
    $('autochat-initiate').checked = !!s.autochatInitiate;
    if (on && s.whatsapp && chats === null && !loading) load();
    if (!on) { chats = null; selected = new Set(); topics = {}; }
  }

  P.inits.push(function () {
    $('set-autochat').addEventListener('change', (e) => {
      const box = e.target;
      if (box.checked && !settings().whatsapp) { box.checked = false; $('autochat-status').textContent = 'Ligue o WhatsApp em Integrações primeiro.'; return; }
      api.setSetting('autochat', box.checked);   // the engine restarts to apply it; the list loads once the panel state comes back
      if (box.checked) setTimeout(load, 4000);
    });
    $('autochat-persona').addEventListener('change', (e) => { api.setSetting('autochatPersona', e.target.value); });
    $('autochat-initiate').addEventListener('change', (e) => { api.setSetting('autochatInitiate', e.target.checked); });
    $('autochat-filter').addEventListener('input', renderList);
    $('autochat-refresh').addEventListener('click', load);
  });

  Object.assign(P, { renderAutochat });
})();
