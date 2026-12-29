/* Progressive enhancement only. No analytics, fingerprinting, storage or network calls. */
(() => {
  const message = document.querySelector('#id_message');
  const counter = document.querySelector('#message-count');
  if (message && counter) {
    counter.hidden = false;
    const count = () => { counter.textContent = `${message.value.length.toLocaleString()} / 1,500`; };
    message.addEventListener('input', count);
    count();
  }
  const errors = document.querySelector('.form-errors');
  if (errors) errors.focus();
  const menu = document.querySelector('.mobile-nav');
  if (menu) {
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && menu.open) {
        menu.open = false;
        menu.querySelector('summary').focus();
      }
    });
    document.addEventListener("focusin", event => {
      if (!menu.contains(event.target)) menu.open = false;
    });
    document.addEventListener('click', event => {
      if (menu.open && (!menu.contains(event.target) || event.target.closest("a"))) menu.open = false;
    });
  }
  const form = document.querySelector('.enquiry-form');
  if (form) form.addEventListener('submit', () => {
    const button = form.querySelector('[type="submit"]');
    button.disabled = true;
    button.textContent = 'Sending your enquiry…';
  });
  window.addEventListener('pageshow', () => {
    const button = document.querySelector('.form-submit');
    if (button) { button.disabled = false; button.textContent = 'Send enquiry'; }
  });
})();
