// Apply the saved preference before rendering. Only a deliberate choice writes to storage.
(() => {
  const key = 'firm-appearance';
  const root = document.documentElement;
  const system = window.matchMedia('(prefers-color-scheme: dark)');
  let preference;
  let button;

  function display() {
    const dark = preference ? preference === 'dark' : system.matches;
    root.dataset.theme = dark ? 'dark' : 'light';
    document.querySelector('meta[name="theme-color"]').content = dark ? '#191223' : '#ffffff';
    if (button) {
      button.setAttribute('aria-pressed', String(dark));
      button.title = dark ? 'Switch to light mode' : 'Switch to dark mode';
    }
  }

  function readPreference() {
    try {
      const saved = localStorage.getItem(key);
      preference = ['light', 'dark'].includes(saved) ? saved : null;
    } catch { /* Private browsing can block storage. */ }
    display();
  }

  readPreference();
  document.addEventListener('DOMContentLoaded', () => {
    button = document.querySelector('.appearance-toggle');
    if (!button) return;
    display();
    button.hidden = false;
    button.addEventListener('click', () => {
      preference = root.dataset.theme === 'dark' ? 'light' : 'dark';
      display();
      try { localStorage.setItem(key, preference); } catch { /* Keep this page's choice. */ }
    });
  });
  system.addEventListener('change', display);
  window.addEventListener('storage', event => {
    if (event.key === key || event.key === null) readPreference();
  });
  window.addEventListener('pageshow', event => { if (event.persisted) readPreference(); });
})();
