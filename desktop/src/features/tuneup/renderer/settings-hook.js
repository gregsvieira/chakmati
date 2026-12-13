'use strict';
// Ajustes: the clean-up opens in place of its button, and the scan only runs when the person asks.
(function () {
  const open = document.getElementById('tuneup-open');
  const box = document.getElementById('tuneup-box');
  if (!open || !box) return;
  open.addEventListener('click', () => {
    open.hidden = true;
    window.TuneUp.mount(box, { onClose: () => { box.replaceChildren(); open.hidden = false; } });
  });
}());
