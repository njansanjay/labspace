(() => {
  const root = document.documentElement;
  const storageKey = 'labspace-theme';
  let theme = 'light';
  try {
    if (localStorage.getItem(storageKey) === 'dark') theme = 'dark';
  } catch { /* Theme switching also works when browser storage is blocked. */ }

  function applyTheme(value) {
    theme = value;
    root.dataset.theme = theme;
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'dark' ? '#292b2e' : '#dedede');
    const button = document.getElementById('themeToggle');
    if (button) {
      const label = theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode';
      button.setAttribute('aria-label', label);
      button.setAttribute('title', label);
      button.setAttribute('aria-pressed', String(theme === 'dark'));
    }
  }

  // Apply the saved choice before the stylesheet paints the page.
  applyTheme(theme);
  document.addEventListener('DOMContentLoaded', () => {
    const button = document.getElementById('themeToggle');
    applyTheme(theme);
    button.hidden = false;
    button.addEventListener('click', () => {
      applyTheme(theme === 'dark' ? 'light' : 'dark');
      try { localStorage.setItem(storageKey, theme); } catch { /* Keep the current choice for this page. */ }
    });
  });
  window.addEventListener('storage', event => {
    if (event.key === storageKey || event.key === null) applyTheme(event.newValue === 'dark' ? 'dark' : 'light');
  });
})();
