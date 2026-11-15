/* The control token is kept in this tab, never in a URL. */
(() => {
  const key = 'control-plane-tab-token';
  let token = '';
  try { token = sessionStorage.getItem(key) || ''; } catch (_) { /* in-memory fallback */ }

  const form = document.getElementById('dashboardAccessForm');
  const field = document.getElementById('dashboardAccessToken');
  const state = document.getElementById('dashboardAccessState');
  const lock = document.getElementById('dashboardAccessLock');

  function describe() {
    state.textContent = token
      ? 'Token available in this tab; status requires a successful authenticated request.'
      : 'Status is locked. Enter the process token shown in the server terminal.';
  }
  async function startSession(candidate) {
    const response = await fetch('/api/session', {
      method: 'POST', cache: 'no-store', headers: { 'X-Control-Token': candidate },
    });
    if (!response.ok) throw new Error('session refused');
  }
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const candidate = field.value.trim();
    field.value = '';
    if (!candidate) { state.textContent = 'Enter the process token first.'; return; }
    try {
      await startSession(candidate);
      token = candidate;
      try { sessionStorage.setItem(key, token); } catch (_) {}
      describe();
      window.dispatchEvent(new Event('dashboard-token-change'));
    } catch (_) {
      state.textContent = 'Token was not accepted or the server is unavailable.';
    }
  });
  lock.addEventListener('click', async () => {
    lock.disabled = true;
    try {
      const response = await fetch('/api/session/clear', { method: 'POST', cache: 'no-store' });
      if (!response.ok) throw new Error('session clear failed');
      token = '';
      try { sessionStorage.removeItem(key); } catch (_) {}
      // Clear already-rendered information as well as the tab's token.
      window.location.reload();
    } catch (_) {
      state.textContent = 'Could not clear the page session; keep this tab private and try again.';
      lock.disabled = false;
    }
  });
  window.dashboardAccess = {
    hasToken: () => Boolean(token),
    headers: () => token ? { 'X-Control-Token': token } : {},
  };
  describe();
  // Restore the navigation cookie after a same-tab reload if still authorized.
  if (token) startSession(token).catch(() => { state.textContent = 'Session expired; enter the current process token.'; });
})();
