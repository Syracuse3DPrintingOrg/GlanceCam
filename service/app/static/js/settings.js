(function () {
  const { api, problem, h, toast, busy } = GC;

  async function save(button, body, done, failed) {
    const r = await busy(button, 'Saving', () => api('POST', '/api/settings', body));
    if (r) toast(r.ok ? done : problem(r, failed));
    return r && r.ok;
  }

  const display = document.getElementById('display-form');
  display.addEventListener('submit', (e) => {
    e.preventDefault();
    save(display.querySelector('[type=submit]'), {
      fullscreen_uses_main: display.elements.fullscreen_uses_main.checked,
      snapshot_refresh_seconds: display.elements.snapshot_refresh_seconds.value,
    }, 'Display settings saved.', 'The settings were not saved.');
  });

  const access = document.getElementById('access-form');
  access.addEventListener('submit', async (e) => {
    e.preventDefault();
    const ok = await save(access.querySelector('[type=submit]'),
      { settings_password: access.elements.settings_password.value },
      'Password saved.', 'The password was not saved.');
    if (ok) location.reload();
  });
  const clear = document.getElementById('clear-password');
  if (clear) clear.addEventListener('click', async () => {
    if (await save(clear, { settings_password_clear: true }, 'Password removed.', 'The password was not removed.')) location.reload();
  });

  const logins = document.getElementById('logins');
  async function loadLogins() {
    const r = await api('GET', '/api/credentials');
    const list = r.ok && Array.isArray(r.data) ? r.data : [];
    logins.hidden = !list.length;
    logins.querySelector('tbody').replaceChildren(...list.map((entry) => h('tr', {},
      h('td', {}, entry.name),
      h('td', { class: 'mono' }, entry.username || '-'),
      h('td', { class: 'actions-cell' }, h('div', { class: 'actions' },
        h('details', { class: 'confirm' },
          h('summary', { class: 'btn btn-sm btn-ghost' }, 'Remove'),
          h('button', { class: 'btn btn-sm btn-danger', type: 'button', onclick: async () => {
            const gone = await api('DELETE', `/api/credentials/${entry.id}`);
            if (!gone.ok) toast(problem(gone, 'The login was not removed.'));
            loadLogins();
          } }, 'Remove Login')))))));
  }
  loadLogins();

  const form = document.getElementById('login-form');
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(form));
    const r = await busy(form.querySelector('[type=submit]'), 'Saving', () => api('POST', '/api/credentials', body));
    if (!r) return;
    if (r.ok) { form.reset(); loadLogins(); } else toast(problem(r, 'The login was not saved.'));
  });
})();
