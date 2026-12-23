(() => {
  // Expose CSRF-aware fetch helper globally
  window.getCsrfToken = () => {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute('content') : '';
  };

  window.apiFetch = (url, options = {}) => {
    const opts = { ...options };
    const headers = new Headers(opts.headers || {});
    const method = (opts.method || 'GET').toUpperCase();
    if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
      const token = window.getCsrfToken();
      if (token && !headers.has('X-CSRF-Token')) {
        headers.set('X-CSRF-Token', token);
      }
    }
    opts.headers = headers;
    return fetch(url, opts);
  };

  // Theme toggle (persisted in localStorage)
  const root = document.documentElement;
  const savedTheme = localStorage.getItem('aeromap_theme');
  if (savedTheme === 'dark' || savedTheme === 'light') {
    root.setAttribute('data-theme', savedTheme);
  }
  const themeBtn = document.getElementById('theme-toggle');
  if (themeBtn) {
    const syncLabel = () => {
      themeBtn.textContent = root.getAttribute('data-theme') === 'dark' ? 'Light' : 'Dark';
    };
    syncLabel();
    themeBtn.addEventListener('click', () => {
      const next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      root.setAttribute('data-theme', next);
      localStorage.setItem('aeromap_theme', next);
      syncLabel();
    });
  }

  // Collapsible sidebar toggle
  const sidebar = document.getElementById('sidebar');
  const sbBtn = document.getElementById('sidebar-toggle');
  if (sidebar && sbBtn) {
    if (window.innerWidth > 820 && localStorage.getItem('aeromap_sb_collapsed') === '1') {
      sidebar.classList.add('collapsed');
    }
    sbBtn.addEventListener('click', () => {
      if (window.innerWidth <= 820) {
        sidebar.classList.toggle('mobile-open');
      } else {
        sidebar.classList.toggle('collapsed');
        localStorage.setItem('aeromap_sb_collapsed', sidebar.classList.contains('collapsed') ? '1' : '0');
      }
    });
  }
})();
