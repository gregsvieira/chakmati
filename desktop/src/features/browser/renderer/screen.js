// The browser the Chakmati drives: the screenshots in the conversation, the screen on the right, questions it asks the person.

(function () {
  const P = window.Panel;
  const { api, $, thread } = P;

  // The browser at work: the screenshot of the latest step, replaced as each new one arrives, with what it was doing.
  function shotNode(turn) {
    if (!turn.shot || !turn.shot.image) return null;
    return P.h('figure', { class: 'shot' },
      P.h('img', { src: turn.shot.image, alt: turn.shot.title || 'navegador' }),
      P.h('figcaption', {}, turn.shot.note, P.h('span', {}, turn.shot.url)));
  }

  // The question of the browser ("qual é o seu usuário?", the password): an input in the conversation. The node is made once and kept
  // across redraws, so what is being typed is not lost; a password input is masked, and what is typed is cleared as soon as it is sent.
  function askNode(turn) {
    if (turn.askSent) return P.h('p', { class: 'hint' }, 'Resposta enviada.');
    if (!turn.ask) return null;
    if (!turn.askEl) {
      const ask = turn.ask;
      const input = P.h('input', { type: ask.secret ? 'password' : 'text', class: 'ask-input', autocomplete: ask.secret ? 'new-password' : 'off', spellcheck: 'false',
        maxlength: 500, 'aria-label': ask.prompt, placeholder: ask.secret ? 'Digite a senha (ela fica oculta)' : 'Digite aqui' });
      const send = P.h('button', { type: 'submit', class: 'primary small' }, ask.confirm ? 'Já resolvi' : 'Enviar');
      const fail = ask.confirm ? P.h('button', { type: 'button', class: 'small', onclick: () => { value = 'nao'; form.requestSubmit(); } }, 'Não consegui') : null;
      let value = null;
      const problem = P.h('p', { class: 'warn', hidden: true }, 'Não consegui enviar. Tente de novo.');
      const form = turn.askEl = P.h('form', { class: 'ask', autocomplete: 'off', onsubmit: async (e) => {
        e.preventDefault();
        const answer = ask.confirm ? (value || 'ok') : input.value;   // a confirmation has nothing to type: "Já resolvi" is ok, "Não consegui" is nao
        value = null;
        if (!answer) return;
        input.disabled = true; send.disabled = true; if (fail) fail.disabled = true;
        const res = await api.answerInput(ask.job_id, ask.request_id, answer);
        input.value = '';
        if (res && res.ok) { turn.ask = null; turn.askEl = null; turn.askInput = null; turn.askSent = true; } else { input.disabled = false; send.disabled = false; if (fail) fail.disabled = false; problem.hidden = false; }
        P.renderThread(false);
      } }, P.h('label', { class: 'ask-label' }, ask.prompt), P.h('div', { class: 'ask-row' }, input, send, fail), problem);
      if (ask.confirm) input.hidden = true;
      if (!ask.secret && !ask.confirm && P.state && P.state.settings && P.state.settings.talk) form.insertBefore(P.h('p', { class: 'hint' }, 'Você também pode responder falando: o que você disser aparece aqui, e depois diga “enviar”.'), problem);
      turn.askInput = input;
    }
    return turn.askEl;
  }

  // the screen: the browser as it is right now. Each new picture fades in over the last one: nothing says it is a sequence of pictures.
  // "Abrir no Chrome": the browser of the running job in a window of its own; closing that window does not stop the job.
  const openBtn = $('screen-open');
  openBtn.addEventListener('click', async () => {
    const jobId = openBtn.dataset.job;
    if (!jobId) return;
    openBtn.disabled = true;
    const res = await api.openBrowser(jobId);
    openBtn.disabled = false;
    if (!res || !res.ok) $('screen-note').textContent = (res && res.error) || 'Não consegui abrir o navegador agora.';
  });
  // "Fechar navegação": the only thing that deletes the pictures of a session. A finished one only, and the person is asked first.
  const closeBtn = $('screen-close');
  const closeModal = $('close-nav-modal');
  const closeError = $('close-nav-error');
  const hideClose = () => { closeModal.hidden = true; closeError.hidden = true; closeBtn.focus(); };
  closeBtn.addEventListener('click', () => { if (!closeBtn.dataset.job) return; closeError.hidden = true; closeModal.hidden = false; $('close-nav-cancel').focus(); });
  $('close-nav-cancel').addEventListener('click', hideClose);
  closeModal.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); hideClose(); } });
  $('close-nav-confirm').addEventListener('click', async () => {
    const jobId = closeBtn.dataset.job;
    if (!jobId) return hideClose();
    const confirm = $('close-nav-confirm');
    confirm.disabled = true;
    const res = await api.closeNavigation(jobId);
    confirm.disabled = false;
    if (!res || !res.ok) { closeError.textContent = (res && res.error) || 'Não consegui fechar a navegação agora.'; closeError.hidden = false; return; }
    thread.forEach((turn) => { if (turn.shots && turn.shots.some((s) => s.jobId === jobId)) Shots.clearShots(turn); });
    P.stageWanted = false;
    closeModal.hidden = true;
    P.renderThread(false);
  });
  // the screen in the middle of the window with the conversation under it: click the picture (or Enter), Esc to go back
  const viewport = $('screen-viewport');
  P.stageWanted = false;
  const toggleStage = () => { P.stageWanted = !P.stageWanted; renderScreen(); };
  viewport.addEventListener('click', toggleStage);
  viewport.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggleStage(); } });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && P.stageWanted) { P.stageWanted = false; renderScreen(); } });
  let frontImg = $('screen-img-a');
  let backImg = $('screen-img-b');
  let shownSrc = '';
  function renderScreen() {
    const view = Shots.screenView(thread, null);
    $('panel').dataset.stage = Shots.stageFor($('panel').dataset.layout, P.stageWanted, !!view);
    viewport.setAttribute('aria-label', P.stageWanted ? 'Voltar ao tamanho normal' : 'Expandir a tela');
    $('screen-empty').hidden = !!view;
    $('screen-view').hidden = !view;
    $('screen-live').hidden = !(view && view.live);
    $('fold-right-live').hidden = !(view && view.live);
    openBtn.hidden = !(view && view.jobId);   // also after the job: it then opens Chrome on the same profile at the last page
    openBtn.dataset.job = (view && view.jobId) || '';
    closeBtn.hidden = !(view && view.jobId && !view.live);   // a session that still works is stopped with Parar, not closed
    closeBtn.dataset.job = closeBtn.hidden ? '' : view.jobId;
    if (!view) { shownSrc = ''; return; }
    const cur = view.current;
    $('screen-url').textContent = cur.url;
    $('screen-note').textContent = cur.plan ? `${cur.plan} · ${cur.note}` : cur.note;
    if (cur.image && cur.image !== shownSrc) {
      shownSrc = cur.image;
      const next = backImg;
      next.setAttribute('src', cur.image);
      const show = () => { next.classList.add('on'); frontImg.classList.remove('on'); [frontImg, backImg] = [next, frontImg]; };
      if (typeof next.decode === 'function') next.decode().then(show, show); else show();
    }
  }

  // A question that a voice may answer (never a secret one): what is heard goes into its box, and "enviar" sends it.
  const awaitingVoiceAnswer = () => !!window.VoiceAnswer.target(thread);
  function tryVoiceAnswer(text) {
    const turn = window.VoiceAnswer.target(thread);
    if (!turn) return false;
    const move = window.VoiceAnswer.decide({ text, boxValue: turn.askInput.value });
    if (move.kind === 'fill') turn.askInput.value = move.text;
    else if (move.kind === 'send' && turn.askEl) turn.askEl.requestSubmit();
    return true;
  }

  Object.assign(P, { shotNode, askNode, renderScreen, awaitingVoiceAnswer, tryVoiceAnswer });

})();
